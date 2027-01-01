#!/usr/bin/env python3
# ty1 (5.12.2026, Samuli: "aloita"): oman tienpintamallin yön pitkä ennuste +15 ja +18 h, varjona.
# Tavoite: klo 14 alkaen koko yö (klo 08 asti) omasta mallista. tm (tm_varjo.py) ennustaa enintään +12 h, koska
# Digitrafficin tiekohtaennuste loppuu 12 tuntiin. Tässä pohja = Digitrafficin 12 h ennuste + Ilmatieteen laitoksen
# ilman lämpötilan muutos 12 h → h, ja malli oppii pohjan virheen (sama HistGradientBoosting kuin tm:ssä).
# Oma malli (.tm_model/yo.pkl) ja omat tulokset (tm/yo/), joten tm:n tuotantoennuste (tm/latest.json) ei muutu.
#
#   python3 tm_yo.py train      tienpintamalli.yml tm:n opetuksen jälkeen (continue-on-error)
#   python3 tm_yo.py predict    arkisto.yml tm:n ennusteen jälkeen; käyttää tm:n historiaa (tm/hist-*.csv.gz)
#                               → tm/yo/latest.json, tm/yo/verif-YYYY-MM-yo.csv, tm/yo/verif.json
#   python3 tm_yo.py testi PVM  takautuva testi: opetus ennen PVM:ää, testi PVM:stä alkaen (tulostaa, ei tallenna)
#
# Varjo: kelisivu ei lue tm/yo/-kansiota. Palautus: tämä tiedosto ja tm/yo/ pois, työnkuluista ty1-rivit pois.
import sys, os, glob, json, pickle, time
import numpy as np, pandas as pd
from tm_varjo import read_kind, prep_obs, prep_fc, read_csv_safe, loc, VANTAA

H = [15, 18]
MODEL = '.tm_model/yo.pkl'
OUT = 'tm/yo'
TV = 'ty1'
P_COLS = ['t0', 'st', 'h', 'tt', 'tr0', 'dig12', 'pohja', 'malli']
V_COLS = P_COLS + ['y', 'ymt']
K = ['dig12', 'pohja', 'malli']


def feats(h):
    return ['tr1', 'ta', 'td', 'fp', 'tr_fp', 'tr_ta', 'tg1', 'ws', 'water1', 'ice1', 'snow1', 'rain', 'light', 'keli1', 'dtr1', 'dtr3', 'dta1', 'dta3',
            'fo_tr', 'off', 'f2_tr', 'f6_tr', 'f12_tr', 'f12_ta', 'f12_ws', 'f12_drop', 'fmi_t0', 'fmi_td0', 'fmi_cc0', 'fmi_t12', 'fmi_cc12',
            f'fmi_t{h}', f'fmi_td{h}', f'fmi_cc{h}', f'fmi_p{h}', f'fmi_ws{h}', 'fmi_dt', 'fmi_d12', 'hour_t', 'hour_n', 'lat', 'lon']


def add_fmi(d, F, hours=(0, 12) + tuple(H)):
    """Ilmatieteen laitoksen ennuste (viimeisin enintään 4 h vanha anto) aseman mittaushetkestä +hh h (anto ulottuu 24 h)."""
    cols = [f'fmi_{v}{hh}' for hh in hours for v in ['t', 'td', 'cc', 'p', 'ws']]
    if not len(F):
        for c in cols:
            d[c] = np.nan
        return d
    x = d[['st', 'mt']].reset_index().sort_values('mt')
    M = pd.merge_asof(x, F, left_on='mt', right_on='t', by='st', tolerance=pd.Timedelta(hours=4), direction='backward').set_index('index').sort_index()
    for hh in hours:
        k = np.round(((d.mt + pd.Timedelta(hours=hh)) - M.h0).dt.total_seconds() / 3600)
        for v in ['t', 'td', 'cc', 'p', 'ws']:
            out = np.full(len(d), np.nan)
            for kk in range(25):
                c = f'{v}{kk:02d}'
                if c in M:
                    sel = (k == kk).values; out[sel] = pd.to_numeric(M[c], errors='coerce').values[sel]
            d[f'fmi_{v}{hh}'] = out
    return d


def frame(d, h):
    """Ennustepituuden h piirteet; vain rivit, joilla on Digitrafficin 12 h ennuste ja mallitila."""
    m = d.copy(); m['tt'] = m.mt + pd.Timedelta(hours=h)
    m = m.dropna(subset=['f12_tr', 'fo_tr'])
    lt = loc(m.tt); m['hour_t'] = lt.dt.hour + lt.dt.minute / 60; m['hour_n'] = loc(m.mt).dt.hour
    m['off'] = m.tr1 - m.fo_tr; m['f12_drop'] = m.f12_tr - m.fo_tr
    m['fmi_dt'] = m[f'fmi_t{h}'] - m.fmi_t0; m['fmi_d12'] = m[f'fmi_t{h}'] - m.fmi_t12
    m['tr_fp'] = m.tr1 - m.fp; m['tr_ta'] = m.tr1 - m.ta
    for c in feats(h):
        if c not in m:
            m[c] = np.nan
    return m


pohja = lambda q: q.f12_tr + q.fmi_d12.fillna(0)


def data():
    S = json.load(open('meta/stations.json'))
    d = add_fmi(prep_obs(read_kind('obs'), S), prep_fc(read_kind('fmi-fc')))
    tg = d[['st', 'mt', 'tr1']].rename(columns={'mt': 'tt', 'tr1': 'y'}).sort_values('tt')
    return d, tg


def rows(d, tg, h):
    x = frame(d, h).reset_index(drop=True).sort_values('tt')
    return pd.merge_asof(x, tg, on='tt', by='st', tolerance=pd.Timedelta(minutes=15), direction='nearest').dropna(subset=['y'])


def model():
    from sklearn.ensemble import HistGradientBoostingRegressor as HGB
    return HGB(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=50, l2_regularization=1.0, random_state=0)


def train():
    import sklearn
    t0 = time.time(); d, tg = data(); models, n = {}, {}
    for h in H:
        m = rows(d, tg, h)
        g = model(); g.fit(m[feats(h)], m.y - pohja(m))
        models[h] = g; n[h] = int(len(m))
        print(f'+{h} h: {len(m)} opetusriviä')
    info = {'v': TV, 'trained': pd.Timestamp.now(tz='UTC').strftime('%Y-%m-%dT%H:%MZ'), 'from': d.mt.min().strftime('%Y-%m-%dT%H:%MZ'),
            'to': d.mt.max().strftime('%Y-%m-%dT%H:%MZ'), 'stations': int(d.st.nunique()), 'rows': n, 'sklearn': sklearn.__version__, 'sec': round(time.time() - t0)}
    os.makedirs(os.path.dirname(MODEL), exist_ok=True)
    with open(MODEL, 'wb') as f:
        pickle.dump({'info': info, 'models': models}, f)
    print('Yömalli tallennettu:', json.dumps(info, ensure_ascii=False))


def stats(v):
    out = {}
    for h in sorted(v.h.unique()):
        x = v[v.h == h]
        r = {'n': int(len(x))}
        for k in K:
            e = x[k] - x.y
            r[k] = {'mae': round(float(e.abs().mean()), 2), 'bias': round(float(e.mean()), 2)}
        z = x[x.y.between(-2, 2)]   # nollaraja: tie −2…+2 °C kohdehetkellä – osuuko ennuste samalle puolelle nollaa
        if len(z):
            r['zero'] = {'n': int(len(z)), **{k: round(float(((z[k] <= 0) == (z.y <= 0)).mean() * 100)) for k in K}}
        out[str(int(h))] = r
    return out


def groups(v):
    tt = pd.to_datetime(v.tt, utc=True, format='ISO8601'); lh = loc(tt).dt.hour
    night = ((lh >= 18) | (lh < 8)).values; cold = v.tr0.between(-4, 4).values
    van = v.st.astype(int).isin(VANTAA).values
    return {'kaikki': stats(v), 'yo': stats(v[night]), 'yo_kylma': stats(v[night & cold]), 'vantaa_yo': stats(v[night & van])}


def testi(pvm):
    """Takautuva testi: opetus ennen pvm:ää, testi pvm:stä alkaen (kohdehetki). Vertailuna tm:n +12 h samoilta riveiltä ei ole – katso tm/verif.json."""
    cut = pd.Timestamp(pvm, tz='Europe/Helsinki').tz_convert('UTC')
    d, tg = data(); res = []
    for h in H:
        m = rows(d, tg, h)
        a = m[m.tt < cut - pd.Timedelta(hours=h)]; b = m[m.mt >= cut].copy()   # ei päällekkäisyyttä: opetuksen kohdehetket ennen testin alkua
        g = model(); g.fit(a[feats(h)], a.y - pohja(a))
        b['dig12'] = b.f12_tr; b['pohja'] = pohja(b); b['malli'] = b.pohja + g.predict(b[feats(h)]); b['h'] = h
        b['tt'] = b.tt.dt.strftime('%Y-%m-%dT%H:%M:%SZ'); b['tr0'] = b.tr1
        res.append(b[['st', 'h', 'tt', 'tr0'] + K + ['y']])
        print(f'+{h} h: opetus {len(a)}, testi {len(b)} riviä')
    v = pd.concat(res, ignore_index=True)
    print(json.dumps(groups(v), ensure_ascii=False, indent=1))
    return v


def predict_step(M, S, now, out=OUT):
    """Yksi varjoajo tm:n historiasta: ennusteet ja vanhojen tarkistus. Palauttaa (uudet ennusteet, tarkistetut)."""
    os.makedirs(out, exist_ok=True)
    ho = read_csv_safe('tm/hist-obs.csv.gz', low_memory=False); hf = read_csv_safe('tm/hist-fc.csv.gz', low_memory=False)
    if not len(ho):
        return pd.DataFrame(columns=P_COLS), pd.DataFrame(columns=V_COLS)
    d = add_fmi(prep_obs(ho, S), prep_fc(hf) if len(hf) else hf)
    last = d[d.mt >= now - pd.Timedelta(minutes=45)].sort_values('mt').groupby('st').tail(1)
    new = []
    if M is not None and len(last):
        for h in H:
            q = frame(last, h)
            if not len(q):
                continue
            p = pohja(q)
            new.append(pd.DataFrame({'t0': q.mt.dt.strftime('%Y-%m-%dT%H:%M:%SZ'), 'st': q.st, 'h': h, 'tt': q.tt.dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
                                     'tr0': q.tr1, 'dig12': q.f12_tr, 'pohja': p.round(2), 'malli': (p + M['models'][h].predict(q[feats(h)])).round(2)}))
    new = pd.concat(new, ignore_index=True) if new else pd.DataFrame(columns=P_COLS)
    pend = read_csv_safe(f'{out}/pending.csv')
    pend = pd.concat([pend, new], ignore_index=True).drop_duplicates(['t0', 'st', 'h']) if len(pend) else new.copy()
    ver = pd.DataFrame(columns=V_COLS)
    if len(pend):
        pt = pd.to_datetime(pend.tt, utc=True, format='ISO8601')
        ripe = pt <= now - pd.Timedelta(minutes=15)
        if ripe.any():
            obs = d[['st', 'mt', 'tr1']].sort_values('mt')
            r = pend[ripe].copy(); r['_t'] = pt[ripe]; r['st'] = r.st.astype(int)
            r = pd.merge_asof(r.reset_index().sort_values('_t'), obs.rename(columns={'mt': '_t', 'tr1': 'y'}).assign(ymt=lambda o: o._t),
                              on='_t', by='st', tolerance=pd.Timedelta(minutes=15), direction='nearest').set_index('index')
            ok = r.y.notna()
            ver = r[ok].copy(); ver['ymt'] = ver.ymt.dt.strftime('%Y-%m-%dT%H:%M:%SZ'); ver = ver[V_COLS]
            gone = r.index[ok].tolist() + r.index[(~ok) & (r._t < now - pd.Timedelta(hours=2))].tolist()
            pend = pend.drop(index=gone)
    pend[P_COLS].to_csv(f'{out}/pending.csv', index=False)
    if len(ver):
        for mon, g in ver.groupby(ver.tt.str.slice(0, 7)):
            # ko1 (30.12.2026, Samuli: "joo"): oma nimi. Samannimisenä tm/verif-YYYY-MM.csv:n kanssa git tallensi jokaisen version
            # kokonaan (noin 20 MiB/vrk). Vanha nimi vaihtuu kerran, sisältö ei muutu. summary() lukee molemmat (verif-*.csv).
            p, vanha = f'{out}/verif-{mon}-yo.csv', f'{out}/verif-{mon}.csv'
            if os.path.exists(vanha) and not os.path.exists(p):
                os.replace(vanha, p)
            g.to_csv(p, mode='a', header=not os.path.exists(p), index=False)
    return new, ver


def summary(M, now, out=OUT):
    fs = sorted(glob.glob(f'{out}/verif-*.csv'))[-3:]
    v = pd.concat([read_csv_safe(f) for f in fs], ignore_index=True) if fs else pd.DataFrame(columns=V_COLS)
    res = {'v': TV, 'updated': now.strftime('%Y-%m-%dT%H:%MZ'), 'model': M['info'] if M else None, 'stations': sorted(VANTAA),
           'note': 'Varjo: kelisivu ei käytä. dig12 = Digitrafficin 12 h tienpintaennuste sellaisenaan, pohja = dig12 + ilman lämpötilan muutos 12 h → h '
                   '(Ilmatieteen laitos), malli = pohja + opittu korjaus. Virhe = ennuste − mitattu (°C), + = liian lämmin. '
                   'zero = osuuko ennuste samalle puolelle nollaa, kun tie on mitattuna −2…+2 °C (%).'}
    if len(v):
        v = v.dropna(subset=['y']).drop_duplicates(['t0', 'st', 'h'])
        tt = pd.to_datetime(v.tt, utc=True, format='ISO8601')
        res['since'] = tt.min().strftime('%Y-%m-%dT%H:%MZ')
        w7 = (tt >= now - pd.Timedelta(days=7)).values
        res['groups'] = {'7': groups(v[w7]), 'all': groups(v)}
    json.dump(res, open(f'{out}/verif.json', 'w'), ensure_ascii=False, separators=(',', ':'))


def latest(M, S, new, now, out=OUT):
    # kt5 (8.12.2026, Samuli: "jätetään edellinen"): jos ennusteita ei synny (malli puuttuu välimuistista tai mittaukset ovat
    # yli 45 min vanhoja), edellinen latest.json jää voimaan tyhjän st:{}:n sijaan, kuten tm_varjo.py:ssä. Kelisivu ei lue
    # tm/yo/-kansiota; käyttäjän on katsottava updated-kenttä. Palautus: poista tämä ehto.
    if not len(new) and os.path.exists(f'{out}/latest.json'):
        print('Ei uusia ennusteita – edellinen latest.json jää voimaan')
        return
    L = {'v': TV, 'updated': now.strftime('%Y-%m-%dT%H:%MZ'), 'trained': M['info']['trained'] if M else None, 'st': {}}
    for st, g in new.groupby('st'):
        L['st'][str(int(st))] = {'name': (S.get(str(int(st))) or {}).get('name'), 't0': g.t0.iloc[0], 'tr0': float(g.tr0.iloc[0]),
                                 'f': {str(int(r.h)): {'malli': float(r.malli), 'pohja': float(r.pohja), 'dig12': float(r.dig12)} for r in g.itertuples()}}
    json.dump(L, open(f'{out}/latest.json', 'w'), ensure_ascii=False, separators=(',', ':'))


def predict(now=None):
    S = json.load(open('meta/stations.json'))
    M = None
    if os.path.exists(MODEL):
        with open(MODEL, 'rb') as f:
            M = pickle.load(f)
    else:
        print('Yömallia ei ole (välimuisti tyhjä) – vain tarkistus päivittyy')
    now = pd.Timestamp.now(tz='UTC') if now is None else pd.Timestamp(now)
    new, ver = predict_step(M, S, now)
    latest(M, S, new, now); summary(M, now)
    print(f'Yöennuste (ty1): {len(new)} riviä {new.st.nunique() if len(new) else 0} asemalle, tarkistettu {len(ver)}')


if __name__ == '__main__':
    a = sys.argv[1:] or ['predict']
    {'train': train, 'predict': predict, 'testi': lambda: testi(a[1])}[a[0]]()
