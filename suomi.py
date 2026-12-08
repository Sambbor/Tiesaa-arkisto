#!/usr/bin/env python3
"""Koko Suomen yökooste: urakoiden riski ja toimenpiteet samana yönä (su1, 6.11.2026, Samuli: "Koko Suomi, julkinen ilman nimiä").

su2: riskin rinnalle havaittu liukkaus optisesta kitkasta (riski liioittelee: 2026 loka–marraskuussa vain noin joka seitsemäs
riskiyö näkyi kitkassa), poikkeavat tienpinta- ja kitka-anturit pois laskuista.

Jokaiselle maanteiden hoitourakalle illan klo 18 – aamun klo 08 (Suomen aikaa) yhteenveto tämän arkiston aineistosta:
- riski urakan tiesääasemilta: alin tienpinta, kuura- ja jäätymisaskeleet (fysikaalinen ehto, ei anturin keli-koodia, koska
  keli-anturit hälyttävät turhaan), anturin liukashälytykset erikseen
- toimenpiteet: suolaus, auraus ja hiekoitus (toteumat.py: kirjaus enintään 1 km päässä urakan asemasta). Suolaus luetaan jo klo 15 alkaen,
  jotta illan ennakkosuolaus näkyy.
- ajoitus: ennakoiva (suolattu ennen riskin alkua), nopea (alle 2 h alusta), myöhäinen, ei suolausta, suolaus ilman riskiä

Urakka tunnistetaan Väyläviraston tiedosta Maanteiden hoitourakan tiet (aseman tieosoite urakan tieosuudella; muuten saman tien
viiva 400 m päässä). Digitrafficin aseman urakkatieto ei kelpaa (osa vanhoista urakoista, osa puuttuu, nimiä väärin).
Julkisessa tiedostossa urakat ovat urakkakoodeina (PR…) ja ELY-alueina, ei nimiä eikä urakoitsijoita.

Tulokset:
- meta/urakat.json      asema → urakkakoodi, urakoiden ELY (haetaan uudelleen 30 vrk välein tai hoitovuoden vaihtuessa)
- suomi/YYYY-MM-DD.json yksi yö (illan päivämäärä)
- data/suomi.json       kausi urakoittain + viimeisin yö
Käyttö: python3 suomi.py (arkiston ajo: valmis yö lasketaan uudelleen 6 h ajan myöhästyvien kirjausten takia)
        python3 suomi.py --yo 2026-11-03 | --alku 2026-10-12 [--loppu 2026-11-05]
Varaukset: toteuma näkyy vain asemien lähellä (1 km), rajan lähellä naapurin kone voi osua. Riski asemamittauksista, ei koko tieverkolta.
"""
import glob, gzip, json, math, os, statistics, sys, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from naapurit import read_day, f, ts, plaus, slippery

VERSION = 'su13'   # su13 (8.12.2026, kt4): SADE on koodi – sade = intensiteetti > 0 tai SADE 1–6, lumi myös kun PWD 7/puuttuu ja SADE 4–6; kitka-anturin vika omana joukkonaan, jumiutunut jakso ei kitkaMin, k18/k22 ilman mahdottomia/poikkeavia lukemia; su12 (2.12.2026, Samuli: "toteuta mediaani"): täysi suolausyö = kauden suolausöiden mediaani; su11 (2.12.2026, Samuli: "Tee vaihtoehto 1, 15 % raja molempiin"): pistemäinen suolaus (alle 15 % urakan täydestä suolausyöstä) ei ole urakan suolaus (laajuus()); su10 (1.12.2026, B): kitka-anturien yli 2 h ristiriitajakso ei ole havaittua liukkautta (jumi_askeleet); su9: illan joukon arvio (--ilta, data/joukko-ilta.json), tienpinta retron laskennasta; su8: su8: ennustevertailu kelikeskuksen toimenpidetasolla (retro rt6); su7: su7: toteumat koneen urakalle (urakkaverkko, toteumat.py ku); su6: su6: aukkovahti (aukot), --kausi; su5: su5: kollektiivinen päivystäjä (joukko(), data/joukko.json), klo 18 tila riveihin; su4: su4: kelikeskuksen ennuste vs. havaittu liukkaus (ennuste()), klo 22 tila riveihin; su2 (6.11.2026, Samuli: "Tee 1"): havaittu liukkaus optisesta kitkasta, poikkeavat anturit pois; su3: tuuliehto pois kuurasta
HEL = ZoneInfo('Europe/Helsinki')
WFS = 'https://avoinapi.vaylapilvi.fi/vaylatiedot/ows'
UA = {'User-Agent': 'tiesaa-arkisto/1'}
TOT_M = 1000          # toteuma enintään näin kaukana asemasta
RISK_MIN = 2          # riskiyö: vähintään 2 puolen tunnin askelta (1 h) riskissä
NOPEA_MIN = 120
RECOMPUTE_H = 6
KITKA_LIUKAS = 0.6    # optinen kitka: 0,82 kuiva, 0,6–0,75 märkä tai ohut kuura, alle 0,6 liukas
TR_POIKKEAMA = 4.0    # °C: aseman tienpinta yön mediaanina näin paljon urakan muiden asemien alle (tai 1,5 × yli) → viallinen


def layer(d):
    y = d.year if d.month >= 10 else d.year - 1
    return 'tiestotiedot:maanteiden_hoitourakat_0110%02d' % (y % 100)


def wfs(q, timeout=300):
    q = dict({'service': 'WFS', 'version': '2.0.0', 'request': 'GetFeature', 'outputFormat': 'application/json'}, **q)
    with urllib.request.urlopen(urllib.request.Request(WFS + '?' + urllib.parse.urlencode(q), headers=UA), timeout=timeout) as r:
        return json.loads(r.read())


def urakat(today, force=False):
    """Asema → urakkakoodi. Ensisijaisesti tieosoite (tie, osa, etäisyys) urakan tieosuudella, muuten saman tien viiva 400 m säteellä."""
    path = 'meta/urakat.json'
    old = None
    try:
        old = json.load(open(path, encoding='utf-8'))
    except Exception:
        pass
    lay = layer(today)
    if old and not force and old.get('layer') == lay and (today - date.fromisoformat(old['haettu'])).days < 30:
        if not os.path.exists(UV_PATH): urakkaverkko(lay)
        return old
    meta = json.load(open('meta/stations.json', encoding='utf-8'))
    try:
        j = wfs({'typeNames': lay, 'propertyName': 'nimi,urakkakoodi,ely,tie,aosa,aet,losa,let'})
    except Exception as e:
        print('Urakkatieto ei saatavilla (%s)' % e)
        return old
    by, U = {}, {}
    for ft in j.get('features', []):
        p = ft['properties']
        if not p.get('urakkakoodi'): continue
        by.setdefault(p['tie'], []).append(p)
        U.setdefault(p['urakkakoodi'], {'ely': (p.get('ely') or '').replace(' ELY', '').strip()})
    st, src = {}, {}
    for sid, m in meta.items():
        r, s, d = m.get('road'), m.get('sec'), m.get('dist')
        if r is None or s is None or d is None: continue
        hit = [p['urakkakoodi'] for p in by.get(r, []) if (p['aosa'], p['aet']) <= (s, d) <= (p['losa'], p['let'])]
        if hit:
            st[sid], src[sid] = hit[0], 'osoite'
    for sid, m in meta.items():   # tieosoite vanhentunut tai katuosuus: saman tien viiva lähellä
        if sid in st or m.get('lat') is None or not m.get('road'): continue
        lat, lon, dt, dl = m['lat'], m['lon'], 0.0036, 0.0072
        try:
            g = wfs({'typeNames': lay, 'propertyName': 'urakkakoodi,tie', 'count': '50',
                     'BBOX': '%f,%f,%f,%f,urn:ogc:def:crs:EPSG::4326' % (lat - dt, lon - dl, lat + dt, lon + dl)}, 60)
        except Exception:
            continue
        hit = [ft['properties']['urakkakoodi'] for ft in g.get('features', []) if ft['properties'].get('tie') == m['road']]
        if hit:
            st[sid], src[sid] = max(set(hit), key=hit.count), 'sijainti'
    for k in U: U[k]['asemia'] = sum(1 for v in st.values() if v == k)
    out = {'v': VERSION, 'layer': lay, 'haettu': today.isoformat(), 'st': st, 'lahde': src,
           'u': {k: {'ely': v['ely'], 'asemia': v['asemia']} for k, v in sorted(U.items())},
           'ilman_urakkaa': sorted(set(meta) - set(st)),
           'note': 'Lähde: Väylävirasto, Maanteiden hoitourakan tiet (CC BY 4.0). Asemat ilman urakkaa: kadut, Ahvenanmaa, elinkaariurakat.'}
    os.makedirs('meta', exist_ok=True)
    json.dump(out, open(path, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    urakkaverkko(lay)
    print('Urakat: %d asemaa %d urakkaan (%d sijainnista), %d ilman urakkaa' % (
        len(st), len(U), sum(1 for v in src.values() if v == 'sijainti'), len(out['ilman_urakkaa'])))
    return out


UV_PATH = 'meta/urakkaverkko.json.gz'
UV_G, UV_KX = 250.0, 111320 * 0.5


def urakkaverkko(lay):
    """su7 (7.11.2026): kaikkien hoitourakoiden tieverkko 250 m ruuduiksi (ruutu → urakkakoodi, eniten tiepisteitä). toteumat.py
    antaa sillä jokaiselle koneelle urakan sen mukaan, kenen teillä kone ajaa (Porvoon auto kääntyi Vantaan puolella 6.11.)."""
    try:
        j = wfs({'typeNames': lay, 'srsName': 'EPSG:4326', 'propertyName': 'urakkakoodi,geom'}, 600)
    except Exception as e:
        print('Urakkaverkko ei saatavilla (%s)' % e); return
    import collections
    cnt = collections.defaultdict(collections.Counter)
    for ft in j.get('features', []):
        c, g = ft['properties'].get('urakkakoodi'), ft.get('geometry')
        if not c or not g: continue
        for l in (g['coordinates'] if g['type'] == 'MultiLineString' else [g['coordinates']]):
            for q in l[::2]: cnt[(int(q[0] * UV_KX // UV_G), int(q[1] * 111320 // UV_G))][c] += 1
    U = sorted({v.most_common(1)[0][0] for v in cnt.values()}); ix = {u: i for i, u in enumerate(U)}
    out = {'v': 'uv1', 'layer': lay, 'g': UV_G, 'kx': UV_KX, 'u': U, 'c': {}}
    for (x, y), v in cnt.items(): out['c'].setdefault(str(ix[v.most_common(1)[0][0]]), []).append(x * 100000 + y)
    with gzip.open(UV_PATH, 'wt', encoding='utf-8', compresslevel=9) as f: json.dump(out, f, separators=(',', ':'))
    print('Urakkaverkko: %d ruutua, %d urakkaa' % (len(cnt), len(U)))


def window(ev):
    e = date.fromisoformat(ev)
    n = e + timedelta(days=1)
    return (datetime(e.year, e.month, e.day, 18, tzinfo=HEL).astimezone(timezone.utc),
            datetime(n.year, n.month, n.day, 8, tzinfo=HEL).astimezone(timezone.utc),
            datetime(e.year, e.month, e.day, 15, tzinfo=HEL).astimezone(timezone.utc))


def step(t):
    return t.replace(minute=30 if t.minute >= 30 else 0, second=0, microsecond=0)


def z(t):
    return t.strftime('%Y-%m-%dT%H:%MZ') if t else None


def kitka(r):
    v = [x for x in (f(r.get('fric1')), f(r.get('fric2'))) if x is not None and 0 < x <= 1]
    return min(v) if v else None


def jumi_askeleet(x):
    """B (1.12.2026, Samuli, säätökierros 3a): kahden kitka-anturin asema, jonka toinen anturi < 0,6 ja toinen ≥ 0,75 yhtäjaksoisesti yli 2 h
    (peräkkäiset ristiriitamittaukset enintään 60 min välein; mittaus ilman toista anturia ei katkaise): koko jakso ei ole havaittua liukkautta.
    Sama määritelmä kuin retro.mjs stuckSpans ja kelikeskuksen collect.mjs / Päivystyskirja. x: {askel: rivi} → jakson askeleet."""
    out, cur = set(), None
    def done(c):
        if c and (c[-1] - c[0]).total_seconds() > 7200: out.update(c)
    for s_ in sorted(x):
        a, b = f(x[s_].get('fric1')), f(x[s_].get('fric2'))
        if a is None or b is None: continue
        if 0 < a <= 1 and 0 < b <= 1 and min(a, b) < KITKA_LIUKAS and max(a, b) >= 0.75:
            if cur and (s_ - cur[-1]).total_seconds() <= 3600: cur.append(s_)
            else: done(cur); cur = [s_]
        else: done(cur); cur = None
    done(cur)
    return out


OFF_ST = {'1071', '1073'}   # po2: Vuosaari
PWD_LUMI = (11, 12, 13, 15, 16, 17)   # SATEEN_OLOMUOTO_PWDXX: Digitrafficin selitteet (tie.digitraffic.fi/api/weather/v1/sensors)


def risk_kind(r):
    """Fysikaalinen jäätymisriski yhdessä mittauksessa: 'kuura', 'marka' (märkä tai sade pakkasella), 'lumi' tai None.
    Tuulta ei käytetä (Samuli 6.11.: tuuli ei estä kuuraantumista; pohjoinen kuiva tuuli voi vain vähän auttaa)."""
    tr, ta, td = f(r.get('tr1')), f(r.get('ta')), f(r.get('td'))
    if not plaus(tr, ta) or tr > 0.5: return None
    ri, form, sade = f(r.get('rain_i')), f(r.get('rain_form')), f(r.get('rain'))
    water = f(r.get('water1')) or 0
    # kt1 (8.12.2026): olomuoto on Digitrafficin PWD-koodi 7–19 (ennen tarkistettiin 3–6, joita ei esiinny → lumi ei koskaan). Lumi = lumisade 11,
    # märkä räntä 12, räntä 13, jääkiteet 15, lumijyväset 16, lumirakeet 17.
    # kt4 (8.12.2026): SADE on koodi (0 pouta, 1–3 vesi, 4–6 lumi/räntä), ei sademäärä: sataa = intensiteetti > 0 tai SADE 1–6 (98 ym. ei).
    # PWD 7 (ei sadetta) tai puuttuva olomuoto ei kumoa SADE 4–6:ta → lumi (ennen SADE-koodi kelpasi sademääräksi ja rivi oli märkä).
    sade_on = sade is not None and 1 <= sade <= 6
    rain = (ri or 0) > 0 or sade_on
    snow = (form is not None and int(form) in PWD_LUMI) or ((form is None or int(form) == 7) and sade_on and sade >= 4)
    if rain and snow and (ta is None or ta <= 1): return 'lumi'
    if tr <= 0 and (rain or water >= 0.1): return 'marka'
    if td is not None and tr <= 0 and td >= tr: return 'kuura'
    return None


def analyse(a):
    """Aseman rivit → poikkeavat anturit, riski askelittain, havaittu liukkaus optisesta kitkasta."""
    R = a['rows']
    # tienpinta-anturi, joka on koko yön selvästi urakan muiden asemien alla tai yllä (esim. Keimola −9 °C muiden ollessa +1 °C)
    out = set()   # (asema, askel): yksittäinen mittaus selvästi muista poikkeava
    if len(R) >= 4:
        dev = {}
        for s in {k for v in R.values() for k in v}:
            v = [(st, f(rr.get('tr1'))) for st, x in R.items() for rr in [x.get(s)] if rr is not None]
            v = [(st, x) for st, x in v if x is not None and -45 < x < 65]
            if len(v) < 4: continue
            m = statistics.median(x for _, x in v)
            for st, x in v:
                dev.setdefault(st, []).append(x - m)
                if abs(x - m) > TR_POIKKEAMA: out.add((st, s))
        for st, d in dev.items():
            if len(d) >= 6:
                md = statistics.median(d)
                if md < -TR_POIKKEAMA or md > 1.5 * TR_POIKKEAMA: a['vika'][st] = 'tienpinta %+.1f °C' % md; a['trVika'].add(st)
        for st in {st for st, _ in out}:
            n = sum(1 for x, _ in out if x == st)
            if n >= 3 and st not in a['vika']: a['vika'][st] = 'tienpinta poikkeaa %d mittauksessa' % n
    for st, x in R.items():
        # optinen anturi, joka näyttää liukasta lämpimällä tiellä, on viallinen
        lammin = sum(1 for rr in x.values() if (kitka(rr) or 1) < KITKA_LIUKAS and (f(rr.get('tr1')) or -99) > 3)
        if lammin >= 4:   # kt4: oma joukko, jotta tienpintavika (setdefault) ei jätä viallista kitka-anturia käyttöön
            a['kitkaVika'].add(st); a['vika'][st] = a['vika'][st] + ', kitka-anturi' if st in a['vika'] else 'kitka-anturi'
    a['out'] = out
    for st, x in R.items():
        jumi = jumi_askeleet(x)   # B
        if jumi: a.setdefault('jumi', {})[st] = len(jumi); a.setdefault('jumi_s', {})[st] = jumi
        for s, r in x.items():
            tr, ta = f(r.get('tr1')), f(r.get('ta'))
            trvika = st in a['trVika'] or (st, s) in out
            if not trvika and plaus(tr, ta) and tr < a['trSt'].get(st, 99): a['trSt'][st] = tr
            k = None if trvika else risk_kind(r)
            if k:
                a['risk'].setdefault(s, set()).add(st); a['kind'][k] = a['kind'].get(k, 0) + 1
            if slippery(r): a['slip'].add(st)
            fr_ = kitka(r)
            if fr_ is None or st in a['kitkaVika']: continue
            a['opt'].add(st)
            if s in jumi: continue   # kt4: jumiutuneen anturin jakso ei ole kitkaMin eikä havaittu liukkaus
            if a['kitkaMin'] is None or fr_ < a['kitkaMin']: a['kitkaMin'] = fr_
            kylma = (tr is not None and tr <= 1) if not trvika else (ta is not None and ta <= 2)
            if fr_ < KITKA_LIUKAS and kylma: a['obs'].setdefault(st, []).append(s)


def havaittu(a, salt, riski):
    """Havaittu liukkaus: optinen kitka alle 0,6 kylmällä tiellä vähintään 1 h (2 peräkkäistä mittausta) yhdellä asemalla."""
    if not a['opt']:
        return {'opt': 0, 'havaittu': None, 'tulos': 'ei_optista' if riski else None, 'vika': a['vika'] or None}
    alut = []
    steps = set()
    for st, v in a['obs'].items():
        v = sorted(v)
        for x, y in zip(v, v[1:]):
            if (y - x).total_seconds() <= 1800: alut.append(x); break
        steps |= set(v)
    hav = bool(alut)
    alku = min(alut) if alut else None
    ehti = None
    if hav:
        ehti = 'ennen' if any(x <= alku for x in salt) else 'jalkeen' if any(x > alku for x in salt) else 'ei'
    tulos = ('liukasta' if hav else 'ei_liukasta') if riski else ('liukasta_ilman_riskia' if hav else None)
    return {'opt': len(a['opt']), 'havaittu': hav, 'havAlku': z(alku), 'havH': round(len(steps) / 2, 1) if hav else 0,
            'kitkaMin': None if a['kitkaMin'] is None else round(a['kitkaMin'], 2), 'suolaVsLiukas': ehti, 'tulos': tulos,
            'vika': a['vika'] or None}


def night(ev, U):
    fr, to, fr_tot = window(ev)
    days = sorted({fr_tot.date().isoformat(), fr.date().isoformat(), to.date().isoformat()})
    code = U['st']
    A, puuttuu = {}, []
    obsSteps, totT, naapuri = {}, [], {}   # aukkovahti (su6): asemia mittausaskelittain, toteumien keruuhetket
    def a_of(c):
        if c not in A:
            A[c] = {'st': set(), 'rows': {}, 'trSt': {}, 'risk': {}, 'kind': {}, 'slip': set(), 'obs': {}, 'opt': set(),
                    'kitkaMin': None, 'vika': {}, 'trVika': set(), 'kitkaVika': set(), 'w': {'salt': {}, 'plow': {}, 'sand': {}}}
        return A[c]
    for d in days:
        for r in read_day('obs', d):
            c = code.get(r.get('st'))
            if not c: continue
            t = ts(r.get('t'))
            if not t or t < fr or t > to: continue
            a = a_of(c); a['st'].add(r['st'])
            a['rows'].setdefault(r['st'], {})[step(t)] = r
            obsSteps.setdefault(step(t), set()).add(r['st'])
        T = read_day('toteumat', d)
        if not T: puuttuu.append(d)
        for r in T:
            tt = ts(r.get('t'))
            if tt and fr <= tt <= to + timedelta(minutes=45): totT.append(tt)
            c = code.get(r.get('st'))
            if not c or r.get('task') not in ('salt', 'plow', 'sand'): continue
            e, dd = ts(r.get('end')), f(r.get('d'))
            if not e or e > to or (dd is not None and dd > TOT_M): continue
            if e < (fr_tot if r['task'] == 'salt' else fr): continue
            if r.get('ku') and r['ku'] != c:   # su7: koneen urakka (toteumat.py tt2) on toinen → naapurin kone, ei tämän urakan työ
                naapuri[c] = naapuri.get(c, 0) + 1; continue
            a_of(c)['w'][r['task']][r.get('rid') or (r.get('start'), r.get('end'))] = e
    for a in A.values():
        analyse(a)
        for hh in (18, 22):   # päätöshetkellä tiedossa ollut tila (ehjät asemat): kelikeskuksen päätöksen ja joukon arvion piirteet
            dh = datetime(*map(int, ev.split('-')), hh, tzinfo=HEL).astimezone(timezone.utc)
            X = []
            jumi = a.get('jumi_s', {})
            for st, x in a['rows'].items():
                if st in a['trVika']: continue
                s_ = step(dh) if step(dh) in x else step(dh - timedelta(minutes=30))
                r = x.get(s_)
                # kt4: yksittäinen poikkeava tai mahdoton lukema (esim. −60 °C) ei ole urakan alin
                if r and plaus(f(r.get('tr1')), f(r.get('ta'))) and (st, s_) not in a['out']:
                    X.append((r, st not in a['kitkaVika'] and s_ not in jumi.get(st, ())))
            if X:
                ks = [kitka(r) for r, ok in X if ok and kitka(r) is not None]
                X = [r for r, _ in X]
                gaps = [f(r['tr1']) - f(r['td']) for r in X if f(r.get('td')) is not None]
                a['k%d' % hh] = {'tr': round(min(f(r['tr1']) for r in X), 1), 'gap': round(min(gaps), 1) if gaps else None,
                                 'kitka': round(min(ks), 2) if ks else None}
    rows = []
    for c, a in sorted(A.items()):
        n = len(a['st'])
        if not n: continue
        need = max(1, round(0.2 * n))
        mins = sorted(a['trSt'].values())
        trMin = (mins[1] if len(mins) >= 3 else mins[0]) if mins else None   # 2. kylmin asema: yksi viallinen anturi ei ratkaise
        rs = sorted(s for s, v in a['risk'].items() if len(v) >= need)
        riski = len(rs) >= RISK_MIN
        alku = rs[0] if riski else None
        w = {k: sorted(set(v.values())) for k, v in a['w'].items()}
        def kerrat(ts_):
            if not ts_: return 0
            return 1 + sum(1 for x, y in zip(ts_, ts_[1:]) if (y - x).total_seconds() > 1800)
        salt = w['salt']
        ens = salt[0] if salt else None
        if puuttuu:
            luokka, viive = ('tuntematon' if riski else 'ei_tarvetta'), None
        elif riski:
            pre = [x for x in salt if alku - timedelta(hours=6) <= x <= alku]
            post = [x for x in salt if x > alku]
            if pre: luokka, viive = 'ennakoiva', 0
            elif post:
                viive = round((post[0] - alku).total_seconds() / 60)
                luokka = 'nopea' if viive <= NOPEA_MIN else 'myohainen'
            else: luokka, viive = 'ei', None
        else:
            luokka, viive = ('ilman_riskia' if [x for x in salt if x >= fr] else 'ei_tarvetta'), None
        rows.append({'u': c, 'ely': U['u'].get(c, {}).get('ely'), 'as': n, 'trMin': None if trMin is None else round(trMin, 1),
                     'riskiH': round(len(rs) / 2, 1), 'riski': riski, 'alku': z(alku),
                     'laji': max(a['kind'], key=a['kind'].get) if a['kind'] else None, 'anturiLiukas': len(a['slip']),
                     'suola': kerrat(salt), 'suolaMin': len(a['w']['salt']), 'suolaEka': z(ens), 'aura': kerrat(w['plow']), 'hiekka': kerrat(w['sand']),
                     'luokka': luokka, 'viive': viive, 'k18': a.get('k18'), 'k22': a.get('k22'), **havaittu(a, salt, riski)})
    # aukkovahti: puuttuvat toteumapäivät, asemamittausten kattavuus (askel, jolla alle puolet asemista) ja yli 4 h katkot toteumakeruussa
    n_st = len(set(code))
    steps, s_ = [], fr
    while s_ < to: steps.append(s_); s_ += timedelta(minutes=30)
    vajaat = [z(s_) for s_ in steps if len(obsSteps.get(s_, ())) < 0.5 * n_st]
    tt = sorted(set(totT)); katkot = []
    for a_, b_ in zip([fr] + tt, tt + [to]):
        if (b_ - a_).total_seconds() > 4 * 3600: katkot.append([z(a_), z(b_)])
    riskissa = sum(1 for r in rows if r['riski'])
    aukot = {'toteumaPaivat': puuttuu, 'mittausVajaat': vajaat, 'asemiaPros': round(100 * len({s for v in obsSteps.values() for s in v}) / n_st) if n_st else None,
             'toteumaKatkot': katkot if riskissa >= 5 else []}
    aukot['ok'] = not (puuttuu or len(vajaat) >= 2 or aukot['toteumaKatkot'])
    for r in rows:   # su7: naapuriurakan koneiden kirjauksia, joita ei laskettu urakalle
        if naapuri.get(r['u']): r['naapuriPois'] = naapuri[r['u']]
    return {'v': VERSION, 'yo': ev, 'from': z(fr), 'to': z(to), 'laskettu': z(datetime.now(timezone.utc)),
            'toteumat': not puuttuu, 'aukot': aukot, 'urakat': rows}


SUOLA_LAAJA = 0.15   # su11: urakan suolaus = vähintään 15 % urakan täydestä suolausyöstä
RAAKA = ('suola', 'suolaEka', 'luokka', 'viive', 'suolaVsLiukas')


def laajuus():
    """su11 (2.12.2026, Samuli: "Tee vaihtoehto 1, 15 % raja molempiin"): pieni suolausajo ei ole urakan suolaus. Yön suolausminuutit
    (suolaMin = minuuttikirjaukset 1 km päässä urakan asemista) verrataan urakan omaan täyteen suolausyöhön = kauden kolmen suurimman
    yön keskiarvo (su12: suolausöiden mediaani). Alle 15 % = pistemäinen suolaus: suola 0, ensimmäinen suolaus ja ajoitusluokka kuin suolausta ei olisi ollut.
    Alkuperäiset arvot säilyvät kentässä suolaRaaka, joten merkintä lasketaan joka ajolla uudelleen kauden kertyessä."""
    P = sorted(glob.glob('suomi/????-??-??.json'))
    D = {}
    for p in P:
        try: D[p] = json.load(open(p, encoding='utf-8'))
        except Exception: continue
    mins = {}
    for N in D.values():
        for r in N.get('urakat', []):
            if r.get('suolaMin'): mins.setdefault(r['u'], []).append(r['suolaMin'])
    ref = {u: statistics.median(v) for u, v in mins.items()}   # su12: mediaani (ei kolmen suurimman keskiarvo): lumisadeyöt eivät nosta rajaa
    muutos = pist = 0
    for p, N in D.items():
        ch = False
        for r in N.get('urakat', []):
            if 'suolaMin' not in r: continue   # vanha yö ilman minuutteja (aja --alku uudelleen)
            raaka = r.get('suolaRaaka') or {k: r.get(k) for k in RAAKA}
            raja = math.ceil(SUOLA_LAAJA * ref[r['u']]) if r['u'] in ref else None
            p_ = bool(r['suolaMin']) and raja is not None and r['suolaMin'] < raja
            uusi = dict(raaka)
            if p_:
                uusi['suola'], uusi['suolaEka'] = 0, None
                if raaka.get('luokka') in ('ennakoiva', 'nopea', 'myohainen'): uusi['luokka'], uusi['viive'] = 'ei', None
                elif raaka.get('luokka') == 'ilman_riskia': uusi['luokka'] = 'ei_tarvetta'
                if raaka.get('suolaVsLiukas') in ('ennen', 'jalkeen'): uusi['suolaVsLiukas'] = 'ei'
            ent = {k: r.get(k) for k in RAAKA}
            if ent != uusi or r.get('suolaRaja') != raja or bool(r.get('pistemainen')) != p_ or 'suolaRaaka' not in r:
                r.update(uusi); r['suolaRaja'], r['pistemainen'], r['suolaRaaka'] = raja, p_, raaka; ch = True
            pist += p_
        if ch:
            json.dump(N, open(p, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':')); muutos += 1
    print('Suolauksen laajuus (su12): %d urakkayötä pistemäisiä, %d yön tiedosto päivitetty' % (pist, muutos))
    return pist


def kausi():
    K = {}
    nights = []
    for p in sorted(glob.glob('suomi/????-??-??.json')):
        try:
            N = json.load(open(p, encoding='utf-8'))
        except Exception:
            continue
        nights.append(N['yo'])
        if not N.get('toteumat', True): continue   # toteumakeruussa aukko: yö ei mukana kausiluvuissa
        for r in N['urakat']:
            k = K.setdefault(r['u'], {'u': r['u'], 'ely': r['ely'], 'yot': 0, 'riskiyot': 0, 'ennakoiva': 0, 'nopea': 0, 'myohainen': 0,
                                      'ei': 0, 'ilman_riskia': 0, 'suolauskerrat': 0, 'viiveet': [], 'trMin': None,
                                      'optYot': 0, 'liukasYot': 0, 'riskiEiLiukasta': 0, 'ehtiEnnen': 0, 'suolaJalkeen': 0, 'eiSuolaLiukas': 0})
            k['yot'] += 1; k['riskiyot'] += r['riski']; k['suolauskerrat'] += r['suola']
            if r['luokka'] in k: k[r['luokka']] += 1
            if r['viive']: k['viiveet'].append(r['viive'])
            if r.get('havaittu') is not None:
                k['optYot'] += 1; k['liukasYot'] += r['havaittu']; k['riskiEiLiukasta'] += r.get('tulos') == 'ei_liukasta'
                sv = r.get('suolaVsLiukas')
                k['ehtiEnnen'] += sv == 'ennen'; k['suolaJalkeen'] += sv == 'jalkeen'; k['eiSuolaLiukas'] += sv == 'ei'
            if r['trMin'] is not None and (k['trMin'] is None or r['trMin'] < k['trMin']): k['trMin'] = r['trMin']
    rows = []
    for k in K.values():
        v = k.pop('viiveet')
        k['viiveMed'] = round(statistics.median(v)) if v else None
        k['ennakoivaPros'] = round(100 * k['ennakoiva'] / k['riskiyot']) if k['riskiyot'] else None
        k['ehtiPros'] = round(100 * k['ehtiEnnen'] / k['liukasYot']) if k['liukasYot'] else None
        k['oikeaanAikaanPros'] = round(100 * (k['ennakoiva'] + k['nopea']) / k['riskiyot']) if k['riskiyot'] else None
        rows.append(k)
    rk = [r['ennakoivaPros'] for r in rows if r['riskiyot'] >= 3]
    rh = [r['ehtiPros'] for r in rows if r['liukasYot'] >= 2]
    return {'v': VERSION, 'yot': nights, 'mukana': sum(1 for p in nights if json.load(open('suomi/%s.json' % p)).get('toteumat', True)), 'urakat': sorted(rows, key=lambda r: r['u']),
            'maa': {'urakoita': len(rows), 'ennakoivaMed': round(statistics.median(rk)) if rk else None,
                    'ehtiMed': round(statistics.median(rh)) if rh else None}}


def ennuste(U):
    """Kelikeskuksen liukkausennuste (retro.mjs rt4/rt6: indeksi klo 18 ja 22, ≥ 50 ennen aamua klo 08) vs. havaittu liukkaus (kitka).
    su8: myös kelikeskuksen toimenpidetaso ('toimenpide'), ja syy-, alue-, urakka- ja piirre-erittelyt sillä.
    Urakka hälyttää, kun jollakin sen ehjällä asemalla tai vähintään 20 %:lla asemista indeksi nousee 50:een. Vain urakat, joilla on
    kitka-anturi. Lisäksi piirteet hälytysöiltä: mikä erottaa oikeat liukkaat yöt turhista."""
    by = {}
    for sid, c in U['st'].items(): by.setdefault(c, []).append(sid)
    C = lambda: {'hit': 0, 'miss': 0, 'fa': 0, 'cn': 0, 'ennakko': []}
    S = {sl: {'jokin': C(), 'osuus20': C(), 'toimenpide': C()} for sl in ('18', '22')}
    why, ely, urk, oma, pii, yot = {}, {}, {}, [], [], []
    for p in sorted(glob.glob('suomi/????-??-??.json')):
        N = json.load(open(p, encoding='utf-8'))
        try:
            Y = json.load(open('retro/yot/%s.json' % N['yo'], encoding='utf-8'))['st']
        except Exception:
            continue
        yot.append(N['yo'])
        dec = {sl: datetime(*map(int, N['yo'].split('-')), int(sl), tzinfo=HEL).astimezone(timezone.utc) for sl in ('18', '22')}
        for r in N['urakat']:
            if r.get('havaittu') is None: continue
            ok = [s for s in by.get(r['u'], []) if s in Y and s not in (r.get('vika') or {})]
            if not ok: continue
            hav = r['havaittu']; ha = ts(r['havAlku']) if r.get('havAlku') else None
            rec = {'yo': N['yo'], 'u': r['u'], 'hav': hav}
            for sl in ('18', '22'):
                al = [Y[s][sl] for s in ok if (Y[s].get(sl) or {}).get('alku')]
                # su8: kelikeskuksen toimenpidetaso (retro rt6: ei yli 12 h arviota, kuura vasta kertymän alettua)
                alT = [{'alku': Y[s][sl]['toim'], 'why': Y[s][sl].get('toimWhy')} for s in ok if (Y[s].get(sl) or {}).get('toim')]
                n_ok = sum(1 for s in ok if Y[s].get(sl))
                if not n_ok: continue
                osuus = len(al) / n_ok
                for rule, a in (('jokin', bool(al)), ('osuus20', osuus >= 0.2 and bool(al)), ('toimenpide', bool(alT))):
                    k = 'hit' if a and hav else 'miss' if hav else 'fa' if a else 'cn'
                    S[sl][rule][k] += 1
                    if k == 'hit' and ha:
                        S[sl][rule]['ennakko'].append(round((ha - dec[sl]).total_seconds() / 3600, 1))
                    if sl == '22' and rule == 'toimenpide':   # su8: erittelyt kelikeskuksen toimenpidetasolla (aiemmin raaka indeksi)
                        al = alT
                        rec.update({'k': k, 'osuus': round(osuus, 2), 'max': max(Y[s][sl]['max'] for s in ok if Y[s].get(sl))})
                        e = ely.setdefault(r['ely'] or '?', C()); e[k] += 1
                        u = urk.setdefault(r['u'], C()); u[k] += 1
                        if a:
                            ws = [x['why'] for x in al if x.get('why')]
                            w = max(set(ws), key=ws.count) if ws else '?'
                            why.setdefault(w, {'hit': 0, 'fa': 0})['hit' if hav else 'fa'] += 1
                            k22 = r.get('k22') or {}
                            pii.append({'hav': hav, 'osuus': osuus, 'max': rec['max'], 'laji': r.get('laji'),
                                        'alkuH': round(min((ts(x['alku']) - dec['22']).total_seconds() / 3600 for x in al), 1),
                                        'tr22': k22.get('tr'), 'gap22': k22.get('gap'), 'kit22': k22.get('kitka')})
            if r['u'] == 'PR00054053': oma.append({**rec, 'riski': r['riski'], 'kitkaMin': r.get('kitkaMin')})
    def fin(c):
        e = c.pop('ennakko'); n = c['hit'] + c['miss']; a = c['hit'] + c['fa']
        c['havaitsee'] = round(100 * c['hit'] / n) if n else None
        c['turhia'] = round(100 * c['fa'] / a) if a else None
        c['ennakkoMed'] = statistics.median(e) if e else None
        return c
    for sl in S:
        for rule in S[sl]: fin(S[sl][rule])
    for d in (ely, urk):
        for k in d: fin(d[k])
    # piirteet: hälytysöiden osuus, jolloin liukasta todella tuli, piirteen luokittain
    fn = lambda v: ('%g' % v).replace('.', ',').replace('-', '−')
    def bins(key, edges, fmt):
        out = []
        for lo, hi in edges:
            v = [x for x in pii if x.get(key) is not None and lo <= x[key] < hi]
            if v: out.append({'luokka': fmt(lo, hi), 'n': len(v), 'liukasta': sum(x['hav'] for x in v),
                              'pros': round(100 * sum(x['hav'] for x in v) / len(v))})
        return out
    inf = float('inf')
    lab = lambda u: lambda a, b: ('alle %s %s' % (fn(b), u)) if a == -inf else (('yli %s %s' % (fn(a), u)) if b == inf else '%s…%s %s' % (fn(a), fn(b), u))
    piirteet = {   # klo 22 tiedossa olleet: hälytysöiden osuus, jolloin liukasta todella tuli
        'alkuH': bins('alkuH', [(-inf, 2), (2, 5), (5, 8), (8, inf)], lab('h')),
        'tr22': bins('tr22', [(-inf, -2), (-2, 0), (0, 1), (1, 2), (2, inf)], lab('°C')),
        'gap22': bins('gap22', [(-inf, 0), (0, 1), (1, inf)], lab('°C')),
        'kit22': bins('kit22', [(0, 0.7), (0.7, 0.78), (0.78, 1.01)], lambda a, b: '%s–%s' % (fn(a), fn(min(b, 1)))),
        'laji': [{'luokka': l or 'ei riskiä', 'n': len(v), 'liukasta': sum(x['hav'] for x in v), 'pros': round(100 * sum(x['hav'] for x in v) / len(v))}
                 for l in sorted({x['laji'] for x in pii}, key=lambda q: q or '') for v in [[x for x in pii if x['laji'] == l]]],
    }
    ehd = []
    for nimi, cond in (('Riskin alku enintään 5 h päässä', lambda x: x['alkuH'] <= 5),
                       ('Tienpinta klo 22 alle +2 °C', lambda x: x['tr22'] is not None and x['tr22'] < 2),
                       ('Molemmat', lambda x: x['alkuH'] <= 5 and x['tr22'] is not None and x['tr22'] < 2),
                       ('Molemmat ja tie alle 1 °C kastepisteen yläpuolella', lambda x: x['alkuH'] <= 5 and x['tr22'] is not None and x['tr22'] < 2 and (x['gap22'] is None or x['gap22'] < 1))):
        k = [x for x in pii if cond(x)]
        ehd.append({'ehto': nimi, 'halytyksia': len(k), 'kaikki': len(pii), 'osumia': sum(x['hav'] for x in k), 'osumiaKaikki': sum(x['hav'] for x in pii)})
    return {'yot': yot, 'slots': S, 'why': why, 'ely': ely, 'urakat': urk, 'piirteet': piirteet, 'ehdokkaat': ehd, 'oma': oma,
            'note': 'Toimenpide = kelikeskuksen varjokomennon toimenpidetaso jälkikäteen (indeksi ≥ 50, ei yli 12 h arviota, ennustettu kuura vasta kun kuuraa on alkanut kertyä; mallien yhtäpitävyyttä ei arkistossa ole), syy-, alue- ja piirre-erittelyt tällä tasolla. Raaka indeksi = kelikeskuksen indeksi klo 18 ja 22 (Tiesää-arkiston jälkitarkistus, samat säännöt kuin sivulla) ≥ 50 jollakin urakan '
                    'ehjällä asemalla ennen aamua klo 08 vs. havaittu liukkaus (optinen kitka alle 0,6 vähintään 1 h). Vain urakat, joilla on '
                    'kitka-anturi. Ennakko = tunteja päätöshetkestä havaittuun liukkauteen. Jälkitarkistus valmistuu noin vuorokauden viiveellä.'}


IDX_B = [(0, 30, 'alle 30'), (30, 50, '30–49'), (50, 90, '50–89'), (90, 101, '90–100')]
TR_B = [(-99, -2, 'alle −2'), (-2, 0, '−2…0'), (0, 2, '0…+2'), (2, 4, '+2…+4'), (4, 99, 'yli +4')]
JOUKKO_MIN = 15       # solussa vähintään näin monta urakkayötä, muuten käytetään pelkkää indeksiluokkaa


def luokka(v, B):
    return next((l for a, b, l in B if v is not None and a <= v < b), None)


def joukko(U):
    """Kollektiivinen päivystäjä (su5, 6.11.2026, Samuli: "Tee 1–3"): mitä urakat tekivät, kun kelikeskuksen indeksi ja tienpinta
    päätöshetkellä (klo 18 / 22) olivat tietyt, ja tuliko liukasta. Indeksi = urakan ehjien asemien huippu päätöshetkestä aamuun
    (retro/yot, samat säännöt ja sama laskenta kuin kelikeskuksen varjokomennossa), tienpinta = urakan alin klo 18 / 22.
    Suolaus = urakan ensimmäinen suolauskirjaus klo 15–08 (1 km asemista). Liukasta = optinen kitka alle 0,6 vähintään 1 h."""
    by = {}
    for sid, c in U['st'].items(): by.setdefault(c, []).append(sid)
    T = {sl: {} for sl in ('18', '22')}
    nights = []
    for p in sorted(glob.glob('suomi/????-??-??.json')):
        N = json.load(open(p, encoding='utf-8'))
        if not N.get('toteumat', True): continue
        try:
            Y = json.load(open('retro/yot/%s.json' % N['yo'], encoding='utf-8'))['st']
        except Exception:
            continue
        nights.append(N['yo'])
        for sl in ('18', '22'):
            dec = datetime(*map(int, N['yo'].split('-')), int(sl), tzinfo=HEL).astimezone(timezone.utc)
            for r in N['urakat']:
                ok = [s for s in by.get(r['u'], []) if s in Y and Y[s].get(sl) and s not in (r.get('vika') or {})]
                if not ok: continue
                # su9: tienpinta samasta laskennasta kuin indeksi (retro rt7 'tr'), jotta illan arvio ja taulukko ovat yhteneväiset
                trs = [Y[s][sl]['tr'] for s in ok if Y[s][sl].get('tr') is not None and -45 < Y[s][sl]['tr'] < 65]
                k = {'tr': min(trs)} if trs else (r.get('k' + sl) or {})
                if k.get('tr') is None: continue
                ix = max(Y[s][sl]['max'] for s in ok)
                se = ts(r['suolaEka']) if r.get('suolaEka') else None
                for key in (luokka(ix, IDX_B) + '|' + luokka(k['tr'], TR_B), luokka(ix, IDX_B) + '|*'):
                    c = T[sl].setdefault(key, {'n': 0, 'suolasi': 0, 'jo': 0, 'ajat': [], 'opt': 0, 'liukas': 0, 'lS': 0, 'nS': 0, 'lE': 0, 'nE': 0})
                    c['n'] += 1
                    if se:
                        c['suolasi'] += 1; c['jo'] += se <= dec
                        c['ajat'].append((se - dec).total_seconds() / 3600)
                    if r.get('havaittu') is not None:
                        c['opt'] += 1; c['liukas'] += r['havaittu']
                        if se: c['nS'] += 1; c['lS'] += r['havaittu']
                        else: c['nE'] += 1; c['lE'] += r['havaittu']
    out = {}
    for sl, D in T.items():
        out[sl] = {}
        for key, c in D.items():
            a = c.pop('ajat')
            pc = lambda x, n: round(100 * x / n) if n else None
            out[sl][key] = {'n': c['n'], 'suolasiPros': pc(c['suolasi'], c['n']), 'joPros': pc(c['jo'], c['n']),
                            'suolaH': round(statistics.median(a), 1) if a else None, 'opt': c['opt'], 'liukasPros': pc(c['liukas'], c['opt']),
                            'liukasSuolatut': pc(c['lS'], c['nS']), 'liukasEi': pc(c['lE'], c['nE'])}
    return {'v': VERSION, 'yot': nights, 'min': JOUKKO_MIN, 'idx': [l for *_, l in IDX_B], 'tr': [l for *_, l in TR_B], 'taulu': out,
            'note': 'Urakkayöt, joilta on kelikeskuksen indeksi (jälkitarkistus) ja toteumat. Solu = indeksiluokka | tienpintaluokka päätöshetkellä; '
                    'pienissä soluissa (alle %d yötä) käytetään pelkkää indeksiluokkaa (|*). suolaH = ensimmäisen suolauksen mediaani tunteina '
                    'päätöshetkestä (negatiivinen = jo ennen). liukasPros = kitka-anturillisista öistä liukas.' % JOUKKO_MIN}


def arvio(J, slot, idx, tr):
    """Joukon arvio yhdelle urakalle: taulukon solu (riittävän suuri) tai pelkkä indeksiluokka."""
    if not J or idx is None: return None
    T = J['taulu'].get(slot) or {}
    i = luokka(idx, IDX_B)
    c = T.get('%s|%s' % (i, luokka(tr, TR_B))) if tr is not None else None
    key = '%s|%s' % (i, luokka(tr, TR_B))
    if not c or c['n'] < J['min']: c, key = T.get(i + '|*'), i + '|*'
    return dict(c, solu=key) if c else None


def ilta(U):
    """su9 (7.11.2026, Samuli: "Tee B"): illan joukon arvio heti päätöshetkellä kaikille urakoille. Retro --ilta laskee klo 18.23 ja
    22.23 kelikeskuksen indeksin ja tienpinnan asemittain (retro/yot/<ilta>.json); tästä urakan huippu ja alin tienpinta ja joukon
    taulukosta arvio → data/joukko-ilta.json. Kelikeskus näyttää Vantaan rivin tästä (sama laskenta kuin taulukossa)."""
    now = datetime.now(timezone.utc).astimezone(HEL)
    ev = (now - timedelta(hours=12)).date().isoformat() if now.hour < 8 else now.date().isoformat()
    try:
        Y = json.load(open('retro/yot/%s.json' % ev, encoding='utf-8'))['st']
        J = json.load(open('data/joukko.json', encoding='utf-8'))
    except Exception as e:
        print('Illan arvio: tiedot puuttuvat (%s)' % e); return
    sl = '22' if any(v.get('22') for v in Y.values()) else '18' if any(v.get('18') for v in Y.values()) else None
    if not sl: print('Illan arvio: päätöshetkeä ei vielä ole'); return
    by = {}
    for sid, c in U['st'].items(): by.setdefault(c, []).append(sid)
    out = {}
    for c, sts in by.items():
        ok = [s for s in sts if s in Y and Y[s].get(sl)]
        if not ok: continue
        ix = max(Y[s][sl]['max'] for s in ok)
        trs = [Y[s][sl]['tr'] for s in ok if Y[s][sl].get('tr') is not None and -45 < Y[s][sl]['tr'] < 65]
        tr = min(trs) if trs else None
        a = arvio(J, sl, ix, tr)
        out[c] = {'idx': ix, 'tr': tr, 'toim': any(Y[s][sl].get('toim') for s in ok), **({k: a[k] for k in ('solu', 'n', 'suolasiPros', 'joPros', 'suolaH', 'liukasPros', 'liukasSuolatut', 'liukasEi')} if a else {})}
    json.dump({'v': VERSION, 'yo': ev, 'slot': sl, 't': z(datetime.now(timezone.utc)), 'yot': len(J.get('yot') or []), 'urakat': out},
              open('data/joukko-ilta.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('Illan arvio %s klo %s: %d urakkaa' % (ev, sl, len(out)))


def write(ev, U):
    N = night(ev, U)
    os.makedirs('suomi', exist_ok=True)
    json.dump(N, open('suomi/%s.json' % ev, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    r = N['urakat']
    if not N['aukot']['ok']:
        print('::warning::Koko Suomen yö %s: aineistossa aukko %s' % (ev, json.dumps({k: v for k, v in N['aukot'].items() if v and k != 'ok'}, ensure_ascii=False)))
    print('Suomi yö %s: %d urakkaa, riskiyö %d, suolasi %d, ennakoiva %d, nopea %d, myöhäinen %d, ei %d' % (
        ev, len(r), sum(x['riski'] for x in r), sum(1 for x in r if x['suola']),
        *[sum(1 for x in r if x['luokka'] == l) for l in ('ennakoiva', 'nopea', 'myohainen', 'ei')]))
    return N


def main(argv):
    now = datetime.now(timezone.utc)
    U = urakat(now.astimezone(HEL).date(), force='--urakat' in argv)
    if not U: return
    # kt1 (8.12.2026): po2 (28.11., Samuli) – Vuosaaren asemat (tie 103, ei käytössä) pois kaikesta, myös koko Suomen yövertailusta ja joukosta
    # (Päivystyskirjan rakenna.py OFF_ST, kelikeskuksen URAKAT.vantaa.offSt). meta/urakat.json pysyy ennallaan.
    U = dict(U, st={k: v for k, v in U['st'].items() if k not in OFF_ST})
    if '--ilta' in argv:
        ilta(U); return
    evs = []
    if '--yo' in argv:
        evs = [argv[argv.index('--yo') + 1]]
    elif '--alku' in argv:
        a = date.fromisoformat(argv[argv.index('--alku') + 1])
        b = date.fromisoformat(argv[argv.index('--loppu') + 1]) if '--loppu' in argv else now.astimezone(HEL).date() - timedelta(days=1)
        while a <= b: evs.append(a.isoformat()); a += timedelta(days=1)
    else:
        ev = (now.astimezone(HEL) - timedelta(days=1)).date().isoformat()
        fr, to, _ = window(ev)
        if to <= now <= to + timedelta(hours=RECOMPUTE_H) or not os.path.exists('suomi/%s.json' % ev):
            if now >= to: evs = [ev]
    last = None
    for ev in evs:
        last = write(ev, U)
    if not evs and '--kausi' not in argv: return   # --kausi: vain kausi, ennustevertailu ja joukon taulukko (retro.yml, su6)
    try:
        laajuus()
    except Exception as e:
        print('Suolauksen laajuus epäonnistui: %s' % e)
    K = kausi()
    # kt4 (8.12.2026): viimeisin yö luetaan tiedostosta laajuus()-merkintöjen (pistemainen ym.) jälkeen, ei write()-paluuarvosta
    yo = last['yo'] if last else (K['yot'][-1] if K['yot'] else None)
    if yo and os.path.exists('suomi/%s.json' % yo):
        last = json.load(open('suomi/%s.json' % yo, encoding='utf-8'))
    K['viimeisin'] = last
    K['aukot'] = []   # aukkovahti: viimeiset 30 yötä, joilta puuttuu aineistoa
    for p in sorted(glob.glob('suomi/????-??-??.json'))[-30:]:
        try: a = json.load(open(p, encoding='utf-8')).get('aukot')
        except Exception: a = None
        if a and not a.get('ok', True): K['aukot'].append(dict(a, yo=os.path.basename(p)[:10]))
    try:
        J = joukko(U)
        json.dump(J, open('data/joukko.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    except Exception as e:
        print('Joukon taulukko epäonnistui: %s' % e)
    try:
        K['ennuste'] = ennuste(U)
    except Exception as e:
        print('Ennustevertailu epäonnistui: %s' % e)
    K['note'] = ('Urakat urakkakoodeina (Väylävirasto). Riski: tienpinta ≤ 0 °C ja kuura (kastepiste ≥ tienpinta), märkä tie tai sade, '
                 'tai lumisade, vähintään 1 h ja vähintään 20 %:lla urakan asemista. Toimenpiteet: kirjaukset 1 km päässä urakan asemista. '
                 'Ennakoiva = suolattu 0–6 h ennen riskin alkua (suolaus luetaan klo 15 alkaen), nopea = alle 2 h alusta. '
                 'Havaittu liukkaus = optinen kitka alle 0,6 kylmällä tiellä vähintään '
                 '1 h yhdellä asemalla (noin puolella asemista on optinen anturi). Poikkeavat anturit (tienpinta yli 4 °C muista, '
                 'kitka-anturi liukas lämpimällä tiellä) jätetään pois.')
    os.makedirs('data', exist_ok=True)
    K['note'] += ' Pistemäinen suolaus (alle 15 % urakan täydestä suolausyöstä = kauden suolausöiden suolausminuuttien mediaani) ei ole suolaus (su11, su12).'
    json.dump(K, open('data/suomi.json', 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main(sys.argv[1:])
