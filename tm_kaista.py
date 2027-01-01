#!/usr/bin/env python3
# tk1 (19.12.2026, Samuli: "Joo molemmat"): oman tienpintamallin varjo Pirkkolan (1034) kaistalle 3.
# Pirkkolassa ei ole kaistojen 1–2 tienpintaa, joten tm ei ennusta sitä ja kelisivu käyttää Pirkkolassa varaketjua. Kaistan 3
# tienpinta arkistoituu 8.12. alkaen (ta5, tr3). Tässä tm:n tuotantomalli (.tm_model/model.pkl, opetettu koko maan kaistan 1
# mittauksilla) ennustaa Pirkkolan, kun kaistan 1 tienpinnan paikalla on kaista 3. Tulokset omaan kansioon (tm/kaista/), EI
# tm/latest.json:iin: kelisivu ottaisi Pirkkolan heti käyttöön, jos se olisi siellä.
#
#   python3 tm_kaista.py predict    arkisto.yml tm:n ennusteen jälkeen → tm/kaista/latest.json, verif-YYYY-MM-kaista.csv, verif.json
#   python3 tm_kaista.py testi PVM  takautuva testi: opetus koko maan kaista 1 ennen PVM:ää, testi Pirkkola kaista 3 PVM:stä (tulostaa)
#
# Varjo: kelisivu ei lue tm/kaista/-kansiota. Palautus: tämä tiedosto ja tm/kaista/ pois, arkisto.yml:stä tk1-rivit pois.
import sys, os, glob, json, pickle
import numpy as np, pandas as pd
import tm_varjo as T

ST = {1034: 'tr3'}   # asema: kaista, jonka tienpinta korvaa kaistan 1 (sama kaista kuin kelisivun keruussa, ka1)
OUT = 'tm/kaista'
TV = 'tk1'


def kaista(df):
    """Asemien ST rivit, kaistan tienpinta tr1:n paikalle. keli1 = 0 (ei tietoa) → puuttuva, muuten prep_obs pudottaa rivit."""
    if not len(df):
        return df
    x = df[pd.to_numeric(df.st, errors='coerce').isin(ST)].copy()
    for st, c in ST.items():
        m = pd.to_numeric(x.st, errors='coerce') == st
        x.loc[m, 'tr1'] = pd.to_numeric(x.loc[m, c], errors='coerce') if c in x else np.nan
    if 'keli1' in x:
        k = pd.to_numeric(x.keli1, errors='coerce'); x['keli1'] = k.where(k != 0)
    return x


def predict(now=None):
    # tm_varjo.predict_step/latest/summary sellaisinaan omaan kansioon: vain ST-asemat (VANTAA), oma versiotunnus (TV).
    T.VANTAA = set(ST); T.TV = TV
    S = json.load(open('meta/stations.json'))
    M = None
    if os.path.exists(T.MODEL):
        with open(T.MODEL, 'rb') as f:
            M = pickle.load(f)
    else:
        print('Mallia ei ole (välimuisti tyhjä) – vain historia ja tarkistus päivittyvät')
    now = pd.Timestamp(now, tz='UTC') if now else pd.Timestamp.now(tz='UTC')   # now: vain paikalliseen kokeiluun
    # ko1 (30.12.2026, Samuli: "joo"): oma nimi. Samannimisenä tm/verif-YYYY-MM.csv:n kanssa git tallensi versiot lähes kokonaan.
    # Vanha nimi vaihtuu kerran, sisältö ei muutu. summary() lukee molemmat (verif-*.csv).
    for vanha in glob.glob(f'{OUT}/verif-????-??.csv'):
        if not os.path.exists(vanha[:-4] + '-kaista.csv'):
            os.replace(vanha, vanha[:-4] + '-kaista.csv')
    new, ver = T.predict_step(M, S, kaista(T.read_kind('obs', archive=False, today_only=True)),
                              T.read_kind('fmi-fc', archive=False, today_only=True), now, out=OUT, loppu='-kaista')
    T.latest(M, S, new, now, out=OUT)
    res = T.summary(M, now, out=OUT)
    res['note'] = ('Varjo (tk1): kelisivu ei lue tätä. Pirkkola 1034 kaista 3 (ei kaistojen 1–2 tienpintaa), tm:n tuotantomalli. '
                   'sivu = Digitrafficin tiekohtaennuste kiinnitettynä kaistan 3 mittaukseen (kiinnitys laimenee 12 h:ssa), malli = sivu + opittu korjaus. '
                   'Virhe = ennuste − mitattu kaista 3 (°C), + = liian lämmin. zero = osuuko ennuste samalle puolelle nollaa, kun tie on −2…+2 °C (%).')
    json.dump(res, open(f'{OUT}/verif.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    print(f'Kaistavarjo (tk1): {len(new)} riviä, tarkistettu {len(ver)}; malli opetettu {M["info"]["trained"] if M else "–"}')


def testi(pvm):
    """Takautuva testi: opetus koko maan kaista 1 ennen pvm:ää (kohdehetki), testi ST-asemat kaistalla PVM:stä alkaen.
    Vertailuksi samalla mallilla muut Vantaan asemat (kaista 1) samalta jaksolta."""
    from sklearn.ensemble import HistGradientBoostingRegressor as HGB
    cut = pd.Timestamp(pvm, tz='Europe/Helsinki').tz_convert('UTC')
    S = json.load(open('meta/stations.json'))
    F = T.prep_fc(T.read_kind('fmi-fc'))
    cols = {'st', 'mt', 'ta', 'td', 'fp', 'tg1', 'ws', 'water1', 'ice1', 'snow1', 'rain', 'light', 'keli1', 'surf1', 'fo_tr', 'tr1', *ST.values(),
            *[f'f{h}_{v}' for h in T.H for v in ['tr', 'ta', 'ws']]}   # vain mallin tarvitsemat sarakkeet (muisti)
    o = pd.concat([pd.read_csv(x, usecols=lambda c: c in cols, low_memory=False) for x in sorted(glob.glob('archive/*/obs-*.csv.gz'))
                   + sorted(glob.glob('data/current/obs-*/*.csv')) + sorted(glob.glob('data/current/obs-*.csv'))], ignore_index=True)
    mt = pd.to_datetime(o.mt, utc=True, format='ISO8601'); st = pd.to_numeric(o.st, errors='coerce')
    tr = T.add_fmi(T.prep_obs(o[mt < cut], S), F)
    va = T.add_fmi(T.prep_obs(o[(mt >= cut - pd.Timedelta(hours=4)) & st.isin(T.VANTAA - set(ST))], S), F)
    ka = T.add_fmi(T.prep_obs(kaista(o[mt >= cut - pd.Timedelta(hours=4)]), S), F)
    del o
    tgt = lambda d: d[['st', 'mt', 'tr1']].rename(columns={'mt': 'tt', 'tr1': 'y'}).sort_values('tt')
    rows = lambda d, h: pd.merge_asof(T.hframe(d, h).reset_index(drop=True).sort_values('tt'), tgt(d), on='tt', by='st',
                                      tolerance=pd.Timedelta(minutes=15), direction='nearest').dropna(subset=['y'])
    out = {'kaista': [], 'vantaa': []}
    for h in T.H:
        a = rows(tr, h); a = a[a.tt < cut]
        g = HGB(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=50, l2_regularization=1.0, random_state=0)
        g.fit(a[T.feats(h)], a.y - T.sivu(a, h))
        for k, d in [('kaista', ka), ('vantaa', va)]:
            b = rows(d, h); b = b[b.mt >= cut].copy()
            b['h'] = h; b['dig'] = b.fh; b['sivu'] = T.sivu(b, h); b['malli'] = b.sivu + g.predict(b[T.feats(h)]); b['tr0'] = b.tr1
            out[k].append(b[['st', 'mt', 'tt', 'h', 'tr0', 'dig', 'sivu', 'malli', 'y']])
        print(f'+{h} h: opetus {len(a)}, testi kaista {len(out["kaista"][-1])}, Vantaa {len(out["vantaa"][-1])}', flush=True)
    res = {}
    for k, v in out.items():
        v = pd.concat(v, ignore_index=True); lh = T.loc(v.tt).dt.hour; night = (lh >= 18) | (lh < 8)
        res[k] = {'kaikki': T.stats(v), 'yo': T.stats(v[night]), 'yo_kylma': T.stats(v[night & v.tr0.between(-4, 4)])}
        out[k] = v
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return out


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'testi':
        v = testi(sys.argv[2])
        if len(sys.argv) > 3:
            pd.concat([x.assign(ryhma=k) for k, x in v.items()]).to_csv(sys.argv[3], index=False)
    else:
        predict()
