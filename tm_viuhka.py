#!/usr/bin/env python3
# vi1 (22.12.2026, Samuli: "Tehdään nämä 3"): oman tienpintamallin virhejakauma kelisivun uutta Tilanne-näkymää varten.
# Kertoo, kuinka paljon tm:n ennuste yleensä heittää. Siitä saadaan pakkasen mahdollisuus ja hetki ("katso klo X").
#
#   python3 tm_viuhka.py          arkisto.yml tm:n ennusteen jälkeen → tm/viuhka.json (kerran vuorokaudessa, klo 9 jälkeen)
#   python3 tm_viuhka.py pakota   laskee heti, vaikka tämän päivän taulukko on jo tehty
#
# Virhe = mitattu − ennuste (°C) tiedostoista tm/verif-YYYY-MM.csv. Mukana ennusteet, jotka on laadittu klo 17–08 (Suomen aika)
# ja joiden laadinnassa tie oli enintään +6 °C, enintään 60 viimeiseltä yöltä. q[h] = 50 arvoa pienimmästä suurimpaan.
# Pakkasen mahdollisuus h tunnin päähän = osuus arvoista, joilla ennuste + arvo <= 0. Ajat 2, 4, 6 ja 12 h, välit suoraan.
#
# Jos öitä on liian vähän tai jokin menee vikaan, edellinen tm/viuhka.json jää voimaan. Ei vaikuta tm/latest.json:iin, indeksiin
# eikä puhelimeen. Palautus: tämä tiedosto, tm/viuhka.json ja arkisto.yml:n kaksi vi1-kohtaa pois.
import sys, os, glob, json
import numpy as np, pandas as pd

H = [2, 4, 6, 12]
OUT = 'tm/viuhka.json'
YOT, YOT_MIN, N_MIN = 60, 20, 2000       # enintään näin monta yötä; vähintään näin monta yötä ja riviä jokaiselle ajalle
P = (np.arange(50) + 0.5) / 50


def lue():
    fs = sorted(glob.glob('tm/verif-????-??.csv'))[-3:]
    v = pd.concat([pd.read_csv(f, on_bad_lines='skip', usecols=['t0', 'st', 'h', 'tr0', 'malli', 'y']) for f in fs], ignore_index=True)
    for c in ['st', 'h', 'tr0', 'malli', 'y']:
        v[c] = pd.to_numeric(v[c], errors='coerce')
    t = pd.to_datetime(v.t0, utc=True, errors='coerce', format='ISO8601')
    v = v[t.notna()].copy(); t = t[t.notna()].dt.tz_convert('Europe/Helsinki')
    v['e'] = v.y - v.malli
    v['yo'] = (t.dt.tz_localize(None) - pd.Timedelta(hours=12)).dt.strftime('%Y-%m-%d')
    v = v[((t.dt.hour >= 17) | (t.dt.hour < 9)) & (v.tr0 <= 6) & v.h.isin(H) & (v.e.abs() < 15)]
    return v.dropna(subset=['e']).drop_duplicates(['t0', 'st', 'h'])


def taulu(v):
    return {h: np.quantile(v.e[v.h == h], P) for h in H}


def koe(v, yot):
    """Pitääkö taulukko: 7 viimeistä yötä arvioidaan taulukolla, joka on laskettu ilman niitä."""
    te, en = v[v.yo.isin(yot[-7:])], v[v.yo.isin(yot[:-7])]
    q = taulu(en); r = {}
    for h in H:
        z = te[te.h == h]
        if not len(z):
            continue
        p = (z.malli.values[:, None] + q[h][None] <= 0).mean(1); y = z.y.values <= 0; k = (p >= .2) & (p < .5)
        r[str(h)] = {'n': int(len(z)), 'valissa80': round(float(((z.e >= q[h][5]) & (z.e <= q[h][44])).mean() * 100)),
                     'sanoi': round(float(p.mean() * 100)), 'toteutui': round(float(y.mean() * 100)),
                     'raja': {'n': int(k.sum()), 'sanoi': round(float(p[k].mean() * 100)), 'toteutui': round(float(y[k].mean() * 100))} if k.sum() >= 30 else None}
    return r


def main(pakota=False, nyt=None):
    nyt = nyt or pd.Timestamp.now(tz='UTC'); fi = nyt.tz_convert('Europe/Helsinki'); pvm = fi.strftime('%Y-%m-%d')
    if not pakota:
        try:
            vanha = json.load(open(OUT)).get('pvm')
        except Exception:
            vanha = None
        if vanha == pvm or (vanha and fi.hour < 9):
            return print(f'Viuhka on jo tehty ({vanha})')
    v = lue(); yot = sorted(v.yo.unique())[-YOT:]; v = v[v.yo.isin(yot)]; n = {h: int((v.h == h).sum()) for h in H}
    if len(yot) < YOT_MIN or min(n.values()) < N_MIN:
        return print(f'Liian vähän öitä ({len(yot)}) tai rivejä ({n}) – edellinen viuhka jää voimaan')
    q = taulu(v)
    if any(not np.isfinite(q[h]).all() or q[h][0] > 0 or q[h][-1] < 0 or np.abs(q[h]).max() > 12 for h in H):
        return print('Jakauma ei ole uskottava – edellinen viuhka jää voimaan')
    d = {'v': 'vi1', 'updated': nyt.strftime('%Y-%m-%dT%H:%MZ'), 'pvm': pvm, 'alku': yot[0], 'loppu': yot[-1], 'oita': len(yot), 'n': {str(h): n[h] for h in H},
         'q': {str(h): [round(float(x), 2) for x in q[h]] for h in H}, 'koe7': koe(v, yot),
         'note': 'Virhe = mitattu − oman tienpintamallin ennuste (°C). q[h]: 50 yhtä todennäköistä arvoa h tunnin päähän. '
                 'Pakkasen mahdollisuus = osuus arvoista, joilla ennuste + arvo <= 0.'}
    with open(OUT + '.tmp', 'w') as f:
        json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(OUT + '.tmp', OUT)
    print(f'Viuhka: {len(yot)} yötä {yot[0]}–{yot[-1]}, 6 h väli 80 %: {d["q"]["6"][5]}…{d["q"]["6"][44]} °C, koe {d["koe7"].get("6")}')


if __name__ == '__main__':
    main('pakota' in sys.argv[1:])
