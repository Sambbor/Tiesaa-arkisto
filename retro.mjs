// Jälkitarkistus koko Suomen aineistolla: kelisivun liukkaussäännöt ajetaan jälkikäteen Tiesää-arkiston asemille.
// Säännöt haetaan kelisivun laskentasivulta (yksityinen säilö Sambbor/Vantaakeli-laskenta, laskenta.html, lohko LIUKKAUSSÄÄNNÖT; RULES_FILE),
// joten tarkistus käyttää aina samoja sääntöjä kuin sivu.
//
// Jokaiselle asemalle ja tunnille: liukkausindeksi +2/+6/+12 h (aseman mittaus, Fintrafficin tienpintaennuste ja
// Ilmatieteen laitoksen ennuste sillä hetkellä) verrataan aseman myöhempään mittaukseen (liukas havainto, obsSlippery).
// Lisäksi kalibrointitaulukot: kuuran havaitseminen kuurakertymän mukaan ja liukkaus suolatulla / suolaamattomalla
// märällä tiellä tienpinnan mukaan.
//
// Päivä käsitellään, kun seuraava päivä on kokonaan arkistossa (+12 h tarkistus). Tulokset: retro/days/YYYY-MM-DD.json,
// yhteenveto retro/summary.json ja retro/raportti.md. Sääntöversion vaihtuessa viimeiset 60 päivää lasketaan uudelleen.
import fs from 'node:fs';
import zlib from 'node:zlib';
import path from 'node:path';

const RULES_URL = 'https://raw.githubusercontent.com/Sambbor/Vantaakeli/main/collector/collect.mjs';
const VERSION = 'rt9';   // rt9 (1.12.2026, Samuli, säätökierros 3a, kohdat B ja D): osumat olosuhdetotuutta vastaan (kitkaliukas, kuurakertymä ≥ 4 °C·h, märkä tie pakkasella, lumi/jää anturilla); kitka-anturien yli 2 h ristiriita pois kitkatotuudesta
// rt8:   // rt8 (17.11.2026, Samuli: "Tee kohta 1"): osumat ensisijaisesti kitkatotuutta vastaan (optinen kitka < 0,6 kylmällä tiellä ≥ 1 h), vanha havaintomääritelmä vertailuna
// rt7: // rt7 (7.11.2026, Samuli: "Tee B"): mallien yhtäpitävyys (MEPS, EC) toimenpidetasoon, tienpinta päätöshetkellä, illan ajo (--ilta) klo 18.23 ja 22.23
// rt6:   // rt6 (7.11.2026): päätöshetkiin myös kelikeskuksen toimenpidetaso (strong: ei yli 12 h ennustetta, kuura vasta kertymän alettua)
// rt4:   // rt4 (6.11.2026): kelikeskuksen päätöshetket klo 18 ja 22 asemittain → retro/yot/ (koko Suomen yökooste vertaa havaittuun liukkauteen)   // 15.10.: tienpinta +0,5 °C mukaan suolataulukon ylimpään luokkaan; 16.10. (rt3): ennuste vs. urakoiden suolaukset (toteumat)
const LEADS = [2, 6, 12];
const MATCH_MIN = 40;          // myöhempi mittaus enintään näin kaukana tarkistushetkestä
const RECOMPUTE_DAYS = 60;
const H = 36e5;

// sj1 (16.11.2026): säännöt ovat yksityisen säilön tiedostossa saannot.js (RULES_FILE-polun vieressä tai RULES_FILE itse).
// Vanha muoto (laskenta.html, lohko LIUKKAUSSÄÄNNÖT) kelpaa edelleen, jos tiedostoa saannot.js ei ole.
const RULES_OUT = '\nreturn {RULES_VERSION, slipSeriesCore, obsSlippery, frostAccHist, frostPt, WET_KELI, WARN_RANK, FROST_SLIP, SALT_LIMIT, wetObs: typeof wetObs === "function" ? wetObs : null, slipExcl: typeof slipExcl === "function" ? slipExcl : null, nearWater: typeof nearWater === "function" ? nearWater : null, slipObs: typeof slipObs === "function" ? slipObs : null, fullObs: typeof fullObs === "function" ? fullObs : null, isFull: typeof isFull === "function" ? isFull : null, TILA_TO_KELI: typeof TILA_TO_KELI === "object" ? TILA_TO_KELI : null};';
async function loadRules(){
  const file = process.env.RULES_FILE;
  if(file){ const js = file.endsWith('.js') ? file : path.join(path.dirname(file), 'saannot.js');
    if(fs.existsSync(js)) return new Function("'use strict';" + fs.readFileSync(js, 'utf8') + RULES_OUT)(); }
  const src = file ? fs.readFileSync(file, 'utf8') : await (await fetch(RULES_URL)).text();   // RULES_FILE: paikallinen testaus
  const a = src.indexOf('// ===== LIUKKAUSSÄÄNNÖT'), b = src.indexOf('// ===== /LIUKKAUSSÄÄNNÖT');
  if(a < 0 || b < 0) throw new Error('sääntöjä ei löytynyt: saannot.js puuttuu eikä lohkoa LIUKKAUSSÄÄNNÖT ole');
  return new Function(src.slice(a, b) + RULES_OUT)();
}

function parseCsv(txt){
  const lines = txt.split('\n').filter(l => l.length);
  if(!lines.length) return [];
  const split = l => { const out = []; let cur = '', q = false;
    for(let i = 0; i < l.length; i++){ const ch = l[i];
      if(q){ if(ch === '"'){ if(l[i+1] === '"'){ cur += '"'; i++; } else q = false; } else cur += ch; }
      else if(ch === '"') q = true; else if(ch === ','){ out.push(cur); cur = ''; } else cur += ch; }
    out.push(cur); return out; };
  const h = split(lines[0]);
  return lines.slice(1).map(l => { const v = split(l), o = {}; h.forEach((k, i) => { o[k] = v[i] ?? ''; }); return o; });
}
function readDay(prefix, day){
  const cur = `data/current/${prefix}-${day}.csv`, arc = `archive/${day.slice(0, 7)}/${prefix}-${day}.csv.gz`;
  // ta3: päivän rivit paloina data/current/<nimi-päivä>/<HHMMSS>.csv (+ vanha yksi tiedosto)
  const dir = `data/current/${prefix}-${day}`, parts = [];
  try{ if(fs.existsSync(cur)) parts.push(...parseCsv(fs.readFileSync(cur, 'utf8'))); }catch(e){}
  try{ if(fs.existsSync(dir)) for(const f of fs.readdirSync(dir).filter(f => f.endsWith('.csv')).sort()) parts.push(...parseCsv(fs.readFileSync(dir + '/' + f, 'utf8'))); }catch(e){}
  if(parts.length) return parts;
  try{ if(fs.existsSync(arc)) return parseCsv(zlib.gunzipSync(fs.readFileSync(arc)).toString('utf8')); }catch(e){}
  return null;
}
const num = v => v === '' || v == null ? null : (isFinite(+v) ? +v : null);
const iso = t => new Date(t).toISOString().replace(/\.\d+Z$/, 'Z');
const dayStr = t => new Date(t).toISOString().slice(0, 10);
const addDay = (d, n) => dayStr(new Date(d + 'T00:00:00Z').getTime() + n * 864e5);
const load = (p, d) => { try{ return JSON.parse(fs.readFileSync(p, 'utf8')); }catch(e){ return d; } };
const save = (p, o, ind) => { fs.mkdirSync(p.split('/').slice(0, -1).join('/') || '.', {recursive: true}); fs.writeFileSync(p, JSON.stringify(o, null, ind)); };

function availableDays(){
  const days = new Set();
  const add = f => { const m = f.match(/^obs-(\d{4}-\d{2}-\d{2})(\.csv(\.gz)?)?$/); if(m) days.add(m[1]); };
  try{ fs.readdirSync('data/current').forEach(add); }catch(e){}
  try{ for(const m of fs.readdirSync('archive')) fs.readdirSync('archive/' + m).forEach(add); }catch(e){}
  return [...days].sort();
}

const SURF_TO_KELI = {1: 1, 2: 3, 3: 3, 10: 3, 11: 7};   // kl1: tienpinnan tila → keli (1 kuiva, 3 märkä, 7 kuura/lumi/jää); sj1: ensisijaisesti sääntötiedoston TILA_TO_KELI, tämä varalla
// asemarivi → säännöille sopiva havainto
function obsOf(r, R){
  // ka1 (26.11.2026, Samuli): tienpinta kaistalta 1, varalla kaista 2 (puuttuu tai epäuskottava: yli 10 °C ilmaa kylmempi tai rajojen ulkopuolella),
  // kuten kelikeskuksen keruu ja sivu. Ennen: kaistojen 1–2 kylmempi. RETRO_LANE=min palauttaa vanhan valinnan (vertailuajot).
  const ok = v => v != null && v > -45 && v < 65 && !(num(r.ta) != null && v < num(r.ta) - 10);
  const MIN = process.env.RETRO_LANE === 'min', lane2 = !MIN && !ok(num(r.tr1)) && ok(num(r.tr2));
  const tr = MIN ? [num(r.tr1), num(r.tr2)].filter(v => v != null) : [num(r.tr1), num(r.tr2)].filter(ok).slice(0, 1);
  // kl1 (12.11.2026): Digitraffic lopetti KELI_1–2 ja VAROITUS_1–2 6.11. klo 12.47 UTC. Arkisto täydentää keli1/warn1 ta4:stä alkaen
  // (12.11. klo 14.41 UTC); väliltä 6.–12.11. keli muunnetaan tässä tienpinnan tilasta (surf1, sama SURF_TO_KELI kuin arkisto.py:ssä ja
  // kelikeskuksessa). Optisen anturin varoitusta (owarn1) ei arkistoitu ennen ta4:ää, joten väliltä varoitus puuttuu. Sääntöihin ei muutosta.
  let k1 = num(r.keli1), k2 = num(r.keli2), ksrc = r.ksrc || (k1 > 0 || k2 > 0 ? 'keli' : null);
  if(!(k1 > 0) && !(k2 > 0)){ const sk = (R.TILA_TO_KELI || SURF_TO_KELI)[num(r.surf1)]; if(sk != null){ k1 = sk; ksrc = 'tila'; } }
  const w = [num(r.warn1), num(r.warn2)].filter(v => v != null);
  if(!w.length && num(r.owarn1) != null) w.push(num(r.owarn1));
  const fr = [num(r.fric1), num(r.fric2)].filter(v => v != null);
  const td = num(r.td);
  return {t: new Date(r.mt).getTime(), tr: tr.length ? Math.min(...tr) : null, ta: num(r.ta), td, fp: td != null ? R.frostPt(td) : null   /* v15 (21.10.2026): kuuran raja kastepisteestä, aseman KUURAPISTE-lukemaa ei käytetä (kuten keruu) */,
    keli: lane2 && k2 > 0 ? k2 : k1 > 0 ? k1 : (k2 > 0 ? k2 : k1),   // ka1: kaistan 2 keli, kun tienpinta on kaistalta 2 warn: w.length ? w.reduce((a, x) => (R.WARN_RANK[x] ?? 0) > (R.WARN_RANK[a] ?? -1) ? x : a, -1) : null,
    fric: fr.length ? Math.min(...fr) : null, water: num(r.water1), snow: num(r.snow1), ice: num(r.ice1), tf: lane2 ? num(r.tf2) ?? num(r.tf1) : num(r.tf1), salt: num(r.salt1),
    rain: num(r.rain), ksrc, st: r.st, raw: r};   // v18 (16.11.2026): st rajaa sääntöjen poikkeavat anturit (SLIP_EXCL: Keimola, Pirkkola)
}
// rt7: sama kuin kelikeskuksen collect.mjs modelRows: mallin lämpötila, kastepiste ja sade FMI-rivien tilalle
function modelRows(base, pts){
  if(!base.length || !pts || pts.length < 2) return null;
  const lin = (t, k) => { for(let i = 1; i < pts.length; i++){ const a = pts[i-1], b = pts[i]; if(t >= a.t && t <= b.t){ if(a[k] == null || b[k] == null) return a[k] ?? b[k]; return a[k] + (b[k] - a[k]) * (t - a.t) / (b.t - a.t || 1); } } return null; };
  const pAt = t => { for(let i = 0; i < pts.length; i++) if(pts[i].t >= t) return (i === 0 && pts[i].t - t > 36e5) ? null : pts[i].P; return null; };
  let used = 0;
  const rows = base.map(r => { const t = new Date(r.t).getTime(), T = lin(t, 'T'); if(T == null) return r; used++;
    const Td = lin(t, 'Td'), P = pAt(t);
    return {...r, Temperature: T, DewPoint: Td ?? (r.DewPoint != null && !isNaN(r.DewPoint) ? r.DewPoint + (T - r.Temperature) : r.DewPoint), Precipitation1h: P ?? r.Precipitation1h, WeatherSymbol3: NaN}; });
  return used >= Math.min(12, base.length - 1) ? rows : null;
}
function fcList(o){
  const r = o.raw, out = [], reason = p => ({roadCondition: r[p + '_rc'] || undefined, frictionCondition: r[p + '_fc'] || undefined,
    freezingRainCondition: r[p + '_fz'] === '1', winterSlipperiness: r[p + '_sl'] === '1', precipitationCondition: r[p + '_pc'] || undefined});   // v21 (dk1): sade-ennuste
  if(num(r.fo_tr) != null) out.push({type: 'OBSERVATION', time: iso(o.t), roadTemperature: num(r.fo_tr), forecastConditionReason: {roadCondition: r.fo_rc || undefined}});
  for(const [n, p, L] of [['2h', 'f2', 2], ['4h', 'f4', 4], ['6h', 'f6', 6], ['12h', 'f12', 12]])
    if(num(r[p + '_tr']) != null) out.push({type: 'FORECAST', forecastName: n, time: iso(o.t + L * H), roadTemperature: num(r[p + '_tr']), forecastConditionReason: reason(p)});
  return out;
}
function fmiRows(issue, T){
  const h0 = Math.floor(T / H) * H, rows = [];
  for(let L = 0; L <= 24; L++){
    const t = issue.h0 + L * H; if(t < h0) continue;
    const g = k => num(issue.r[k + String(L).padStart(2, '0')]);
    if(g('t') == null) continue;
    rows.push({t: iso(t), Temperature: g('t'), DewPoint: g('td'), Precipitation1h: g('p') ?? 0, WeatherSymbol3: g('sym'), TotalCloudCover: g('cc'), WindSpeedMS: g('ws')});
  }
  return rows;
}
const nearest = (arr, t) => { let lo = 0, hi = arr.length - 1, best = null;   // arr aikajärjestyksessä
  while(lo <= hi){ const m = (lo + hi) >> 1; if(arr[m].t < t) lo = m + 1; else hi = m - 1; }
  for(const i of [lo - 1, lo]) if(arr[i] && (!best || Math.abs(arr[i].t - t) < Math.abs(best.t - t))) best = arr[i];
  return best && Math.abs(best.t - t) <= MATCH_MIN * 6e4 ? best : null; };
function obsReason(o){
  if([5, 6, 7, 9].includes(o.keli)) return {5: 'keli kuura', 6: 'keli lumi', 7: 'keli jää', 9: 'keli sohjo'}[o.keli];
  if(o.warn === 2) return 'varoitus häly';
  if(o.fric != null && o.fric < 0.45) return 'kitka < 0,45';
  if((o.ice || 0) >= 0.1) return 'jäätä tiellä';
  if((o.snow || 0) > 0.2) return 'lunta tiellä';
  return 'muu';
}
// rt8: kitkatotuus – sama määritelmä kuin koko Suomen yökoosteessa (suomi.py su2) ja kelikeskuksen aamuvertailussa (collect.mjs kitkaTruth).
// Liukas = optinen kitka alle 0,6 kylmällä tiellä (tie ≤ +1 °C; jos aseman tienpinta on rajattu säännöissä, ilma ≤ +2 °C) kahdessa
// peräkkäisessä mittauksessa (≤ 35 min välein, eli vähintään noin 1 h). Asema ilman kitka-anturia jää pois vertailusta, samoin anturi, joka
// näyttää liukasta lämpimällä tiellä (≥ 4 mittausta, tie yli +3 °C). Keli- ja varoitusanturit eivät vaikuta: niiden tieto katkesi
// 6.–16.11.2026 ja korvattiin tienpinnan tilalla, joten vanha määritelmä ei ole vertailukelpoinen jaksojen välillä.
const KITKA_LIUKAS = 0.6;
// B (1.12.2026, Samuli, säätökierros 3a): jumiutuva kitka-anturi. Kahden anturin asemalla toinen < 0,6 ja toinen ≥ 0,75 yhtäjaksoisesti yli 2 h
// (peräkkäiset ristiriitamittaukset enintään 60 min välein, mittaus ilman toista anturia ei katkaise) → koko jakso pois kitkatotuudesta.
// Sama määritelmä: kelikeskuksen collect.mjs stuckSpans, suomi.py jumi_askeleet, Päivystyskirja rakenna.py stuck_spans.
const fricConflict = (a, b) => a != null && b != null && a > 0 && a <= 1 && b > 0 && b <= 1 && Math.min(a, b) < KITKA_LIUKAS && Math.max(a, b) >= 0.75;
function stuckSpans(arr){
  const out = []; let cur = null;
  for(const o of arr){ const a = num(o.raw && o.raw.fric1), b = num(o.raw && o.raw.fric2); if(a == null || b == null) continue;
    if(fricConflict(a, b)){ if(cur && o.t - cur[1] <= H) cur[1] = o.t; else { if(cur) out.push(cur); cur = [o.t, o.t]; } }
    else if(cur){ out.push(cur); cur = null; } }
  if(cur) out.push(cur);
  return out.filter(([a, b]) => b - a > 2 * H);
}
function kitkaTotuus(arr, st, R){   // arr: aseman havainnot aikajärjestyksessä → {has: mittaushetket, joilla kitka on, slip: liukkaat hetket} tai null
  const sp = stuckSpans(arr), inSp = t => sp.some(([a, b]) => t >= a && t <= b);   // B
  const f = arr.filter(o => o.fric != null && o.fric > 0 && o.fric <= 1 && !inSp(o.t));
  if(!f.length) return null;
  if(f.filter(o => o.fric < KITKA_LIUKAS && o.tr != null && o.tr > 3).length >= 4) return null;
  const excl = R.slipExcl && R.slipExcl(Number(st), 'tr');
  const low = o => o.fric < KITKA_LIUKAS && (excl ? (o.ta != null && o.ta <= 2) : (o.tr != null && o.tr <= 1));
  const slip = new Set();
  for(let i = 1; i < f.length; i++) if(low(f[i]) && low(f[i - 1]) && f[i].t - f[i - 1].t <= 35 * 6e4){ slip.add(f[i].t); slip.add(f[i - 1].t); }
  return {has: new Set(f.map(o => o.t)), slip};
}
// rt9 (D, 1.12.2026): ennusteen totuus = olosuhde. Hetkellä toteutui, jos jokin: kitkatotuuden liukas (yllä, B:n ristiriitajaksot pois),
// aseman kuurakertymä ≥ 4 °C·h (12 h historia, kaista 1, sama frostAccHist kuin säännöissä), märkä tie pakkasella (wetObs, tie ≤ 0 °C, ei
// suolaliuosta: jäätymispiste > −1 °C tai sataa) tai lunta/jäätä anturilla ≥ 0,05 mm tien ollessa ≤ +1 °C. Sama kuin kelikeskuksen
// aamuvertailun "olosuhde toteutui" (collect.mjs nightSummary need, condRow). Syy: ennakkosuolaus pitää kitkan hyvänä, joten kitkalla
// arvioituna oikea ennuste näkyy turhana. Kaikki asemat, joilla on tienpinta. Palautus: VERSION rt8, res.olo pois, raportin pääosio kitka.
const OLO_MM = 0.05;
function oloTotuus(arr, st, R, KT){   // → Set mittaushetkistä, joilla olosuhde toteutui
  const out = new Set(); let j = 0;
  for(let i = 0; i < arr.length; i++){ const o = arr[i];
    if(KT && KT.slip.has(o.t)){ out.add(o.t); continue; }
    if(o.tr == null) continue;
    if(o.tr <= 1 && ((o.snow || 0) >= OLO_MM || (o.ice || 0) >= OLO_MM)){ out.add(o.t); continue; }
    while(arr[j].t <= o.t - 12 * H) j++;
    const hist = []; for(let k = j; k <= i; k++) if(arr[k].tr != null) hist.push([arr[k].t, arr[k].tr, arr[k].fp]);
    if(hist.length >= 2 && R.frostAccHist(hist) >= R.FROST_SLIP){ out.add(o.t); continue; }
    if(o.tr <= 0){ const rain = (Number(o.raw && o.raw.rain_i) || 0) > 0 || (o.rain >= 1 && o.rain <= 6), brine = o.tf != null && o.tf <= -1 && !rain;
      const wet = R.wetObs ? R.wetObs({st, water: o.water, snow: o.snow, ice: o.ice, keli: o.keli, tr: o.tr, td: o.td, rain3h: rain}) : (o.water || 0) > 0.03;
      if(wet && !brine && ((o.water || 0) > 0.03 || [3, 4, 9].includes(o.keli))) out.add(o.t); }
  }
  return out;
}
const FROST_BINS = [[0, 0.5, '0–0,5'], [0.5, 2, '0,5–2'], [2, 4, '2–4'], [4, 8, '4–8'], [8, 1e9, 'yli 8']];
const TR_BINS = [[-2, 0.51, '−2…+0,5'], [-4, -2, '−4…−2'], [-6, -4, '−6…−4'], [-8, -6, '−8…−6'], [-1e9, -8, 'alle −8']];
const binOf = (bins, v) => (bins.find(([a, b]) => v >= a && v < b) || [])[2];
const C0 = () => ({hit: 0, miss: 0, fa: 0, cn: 0});
let META = {};

// ---- Ennuste vs. urakoiden suolaukset (rt3, 16.10.2026)
// Toteumat (toteumat.py): Harjan suolauskirjaukset 2 km säteellä asemasta. Kirjaukset (noin minuutin pätkiä) yhdistetään
// suolauskerroiksi, kun väli on alle 2 h. Asemavuorokausittain neljä luokkaa: ennuste hälytti (indeksi ≥ 50 jollakin
// ennustepituudella) ja/tai urakka suolasi (vuorokauden aikana tai 6 h sen jälkeen). Lisäksi jokaisesta suolauskerrasta:
// ennakoiko ennuste sen (hälytys 0–12 h ennen suolausta, kohdehetki suolauksen jälkeen) ja oliko asema mitannut liukasta jo ennen suolausta.
const EP_GAP = 2 * H, ALARM_WIN = 12 * H, SALT_AFTER = 6 * H;
const LEAD_BINS = [[0, 2, '0–2 h'], [2, 6, '2–6 h'], [6, 12.01, '6–12 h']];
function saltEpisodes(rows){   // rows: yhden aseman suolauskirjaukset → [{start, end}]
  const t = rows.map(r => ({s: new Date(r.start || r.t).getTime(), e: new Date(r.end || r.start || r.t).getTime()})).filter(x => isFinite(x.s)).sort((a, b) => a.s - b.s);
  const out = []; for(const x of t){ const l = out[out.length - 1]; if(l && x.s - l.end <= EP_GAP) l.end = Math.max(l.end, x.e); else out.push({start: x.s, end: x.e}); }
  return out;
}
// rt4: illan päätöshetket (Suomen aikaa klo 18 ja 22): indeksin huippu ja ensimmäinen hetki ≥ 50 ennen aamua klo 08
const HEL_PARTS = new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Helsinki', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23'});
function helParts(t){ const p = Object.fromEntries(HEL_PARTS.formatToParts(new Date(t)).map(x => [x.type, x.value])); return {day: `${p.year}-${p.month}-${p.day}`, hour: +p.hour}; }
function nightEnd(day){   // aamu klo 08 Suomen aikaa illan päivää seuraavana päivänä (UTC-aika: kokeillaan 05 ja 06 UTC)
  const n = addDay(day, 1); for(const h of [5, 6]){ const t = new Date(n + 'T0' + h + ':00:00Z').getTime(); if(helParts(t).hour === 8) return t; }
  return new Date(n + 'T06:00:00Z').getTime(); }
const T0 = () => ({days: 0, both: 0, salt: 0, alarm: 0, none: 0, slip: {both: 0, salt: 0, alarm: 0, none: 0}, ep: 0, epPred: 0, leadSum: 0, leadN: 0, leadBins: {}, epReactive: 0, slipDays: 0, slipSaltedBefore: 0, slipSaltedAfter: 0});
function processDay(day, R, prov){
  const obsRows = [addDay(day, -1), day, addDay(day, 1)].flatMap(d => readDay('obs', d) || []);
  const fcRows = [addDay(day, -1), day].flatMap(d => readDay('fmi-fc', d) || []);
  // rt7: mallien ennusteet asemittain (arkiston meps-fc ja ec-fc, sama rakenne kuin fmi-fc: h0 + tNN, tdNN, pNN)
  const mIss = {};
  for(const m of ['meps', 'ec']){ const M = mIss[m] = new Map();
    for(const r of [addDay(day, -1), day].flatMap(d => readDay(m + '-fc', d) || [])){ const h0 = new Date(r.h0).getTime(), t = new Date(r.t).getTime(); if(!isFinite(h0)) continue; (M.get(r.st) || M.set(r.st, []).get(r.st)).push({t, h0, r}); }
    for(const a of M.values()) a.sort((x, y) => x.t - y.t); }
  const byS = new Map();
  for(const r of obsRows){ if(!r.mt) continue; const o = obsOf(r, R); if(!isFinite(o.t)) continue; (byS.get(r.st) || byS.set(r.st, []).get(r.st)).push(o); }
  for(const a of byS.values()) a.sort((x, y) => x.t - y.t);
  // v22 (dk2): asemalle ilman vesianturia lähimmät vesianturin asemat (enintään 10 km, säännöt valitsevat lähimmän, jolla on lukema)
  const wSt = [...byS.entries()].filter(([s, a]) => META[s] && META[s].lon != null && a.some(o => o.water != null)).map(([s]) => s);
  const nearCand = st => { const m = META[st]; if(!m || m.lon == null) return [];
    const kx = 111320 * Math.cos(m.lat * Math.PI / 180);
    return wSt.filter(s => s !== st).map(s => ({s, d: Math.hypot((META[s].lon - m.lon) * kx, (META[s].lat - m.lat) * 111320)})).filter(q => q.d <= 10000).sort((a, b) => a.d - b.d).slice(0, 4); };
  const obsWAt = (st, o, cand) => { const own = {water: o.water, snow: o.snow, ice: o.ice}; if(o.water != null || !R.nearWater || !cand.length) return own;
    const list = []; for(const {s} of cand){ const q = nearest(byS.get(s), o.t); if(q && q.water != null) list.push({id: s, lon: META[s].lon, lat: META[s].lat, water: q.water, snow: q.snow, ice: q.ice}); }
    return R.nearWater(own, META[st], list); };
  // v23 (vh2): vajaalle asemalle (ei vesi- tai kitka-anturia) lähimmät täydet asemat (enintään 10 km); säännöt (fullObs) valitsevat lähimmän,
  // jolla on sillä hetkellä vesi- ja kitkalukema. Lainattu: vesi, tila, jää, lumi, kitka, varoitus (märkyys, havaittu liukkaus, dk1).
  const fullSt = [...byS.entries()].filter(([s, a]) => META[s] && META[s].lon != null && a.some(o => o.water != null && o.fric != null)).map(([s]) => s);
  const fullCand = st => { const m = META[st]; if(!m || m.lon == null) return [];
    const kx = 111320 * Math.cos(m.lat * Math.PI / 180);
    return fullSt.filter(s => s !== st).map(s => ({s, d: Math.hypot((META[s].lon - m.lon) * kx, (META[s].lat - m.lat) * 111320)})).filter(q => q.d <= 10000).sort((a, b) => a.d - b.d).slice(0, 6); };
  const lastWithin = (arr, o, k) => { if(o[k] != null) return o[k]; let p = null; for(const x of arr){ if(x.t > o.t) break; if(x.t >= o.t - 2 * H && x[k] != null) p = x[k]; } return p; };   // lukema enintään 2 h vanha
  const fullAt = (st, o, fc, arr) => { const own = {...o, st, water: lastWithin(arr, o, 'water'), fric: lastWithin(arr, o, 'fric')};
    if(R.isFull(own)) return R.fullObs(own, META[st] || null, null);
    const list = []; for(const {s} of fc){ const q = nearest(byS.get(s), o.t); if(q && q.water != null && q.fric != null && q.tr != null) list.push({...q, id: s, lon: META[s].lon, lat: META[s].lat}); }
    return R.fullObs(own, META[st] || null, list); };
  const issues = new Map();
  for(const r of fcRows){ const h0 = new Date(r.h0).getTime(), t = new Date(r.t).getTime(); if(!isFinite(h0)) continue; (issues.get(r.st) || issues.set(r.st, []).get(r.st)).push({t, h0, r}); }
  for(const a of issues.values()) a.sort((x, y) => x.t - y.t);
  const d0 = new Date(day + 'T00:00:00Z').getTime(), d1 = d0 + 864e5;
  const res = {day, rv: R.RULES_VERSION, v: VERSION, samples: 0, stations: 0, lead: {}, byProv: {}, byWhy: {}, missObs: {}, frost: {}, salt: {}};
  // urakoiden suolaukset: vertailu vain päiville, joilta toteumatiedosto on olemassa
  const totDay = readDay('toteumat', day);
  const totRows = totDay ? [addDay(day, -1), addDay(day, 1)].flatMap(d => readDay('toteumat', d) || []).concat(totDay) : null;
  const saltBy = new Map();
  if(totRows) for(const r of totRows){ if(r.task !== 'salt') continue; (saltBy.get(r.st) || saltBy.set(r.st, []).get(r.st)).push(r); }
  if(totRows){ res.toteu = T0(); res.toteuArea = {}; }
  for(const L of LEADS) res.lead[L] = C0();
  res.kitka = {st: 0, lead: {}, byProv: {}, byWhy: {}, miss: {}};   // rt8
  for(const L of LEADS) res.kitka.lead[L] = C0();
  res.olo = {st: 0, lead: {}, byProv: {}, byWhy: {}, miss: {}};   // rt9 (D)
  for(const L of LEADS) res.olo.lead[L] = C0();
  const yot = {}, tEnd = nightEnd(day);
  for(const [st, arr] of byS){
    const KT = kitkaTotuus(arr, st, R); let usedK = false, usedO = false;   // rt8
    const OT = oloTotuus(arr, st, R, KT);   // rt9 (D)
    const cand = arr.some(o => o.water != null) ? [] : nearCand(st);   // v22 (dk2)
    const fcand = fullCand(st);   // v23 (vh2): myös täydelle asemalle, jos sen vesi tai kitka puuttuu yli 2 h
    const iss = issues.get(st) || []; let used = false, lastHour = -1; const alarms = [];   // [{issue, target}] indeksi ≥ 50
    for(const o of arr){
      if(o.t < d0 || o.t >= d1 || o.tr == null) continue;
      const hour = Math.floor(o.t / H); if(hour === lastHour) continue; lastHour = hour;   // yksi laskenta tunnissa
      const is = [...iss].reverse().find(x => x.t <= o.t + 5 * 6e4); if(!is) continue;
      const rows = fmiRows(is, o.t); if(rows.length < 13) continue;
      const hist = arr.filter(x => x.t > o.t - 12 * H && x.t <= o.t && x.tr != null).map(x => [x.t, x.tr, x.fp]);
      const frAcc0 = hist.length >= 2 ? R.frostAccHist(hist) : 0;
      // v16: märkyys sääntöjen wetObs-funktiosta (vanhat säännöt: entinen ehto); sade 3 h sisällä aseman omista havainnoista
      const rain3h = arr.some(x => x.t > o.t - 3 * H && x.t <= o.t && ((Number(x.raw && x.raw.rain_i) || 0) > 0 || (x.rain >= 1 && x.rain <= 6)));
      let wetNow, slipNow, slipLow = false, obsW;
      if(R.fullObs){   // v23 (vh1, vh2): tienpinnan anturin tiedot täydeltä asemalta (oma tai lähin), havaittu liukkaus kitkasta. Totuus (obsSlippery, kitkatotuus) ennallaan
        const F = fullAt(st, o, fcand, arr), so = R.slipObs(F); slipNow = so.slip; slipLow = so.low;
        wetNow = R.wetObs({st, water: F.water, snow: F.snow, ice: F.ice, keli: F.keli, tr: o.tr, td: o.td, rain3h: F.full && rain3h});
        obsW = F.none ? null : {water: F.water, snow: F.snow, ice: F.ice};
      } else {
        wetNow = R.wetObs ? R.wetObs({st, water: o.water, snow: o.snow, ice: o.ice, keli: o.keli, tr: o.tr, td: o.td, rain3h})
          : (o.water != null && o.water > 0.03) || (o.snow || 0) > 0 || (o.ice || 0) > 0 || R.WET_KELI.includes(o.keli) ? 1 : 0;
        slipNow = R.obsSlippery(o); obsW = obsWAt(st, o, cand);
      }
      let ser;
      try{ ser = R.slipSeriesCore({now: o.t, st, rows, trNow: o.tr, fc: fcList(o), tf0: Math.min(0, o.tf ?? 0), wetNow, slipNow, slipLow, dewNow: o.td, bias: null, frAcc0, obsW}); }catch(e){ continue; }
      used = true; res.samples++;
      const hp = helParts(o.t);
      if(hp.day === day && (hp.hour === 18 || hp.hour === 22)){
        const k = String(hp.hour), Y = yot[st] = yot[st] || {};
        if(!Y[k]){
          // rt7: mallikohtaiset sarjat kuten kelikeskuksessa (collect.mjs: modelRows, k/n = indeksin ≥ 50 näkevät sarjat / kaikki)
          const mser = [];
          for(const m of ['meps', 'ec']){ const mi = [...(mIss[m].get(st) || [])].reverse().find(x => x.t <= o.t + 5 * 6e4); if(!mi) continue;
            const pts = []; for(let L = 0; L <= 24; L++){ const g = kk => num(mi.r[kk + String(L).padStart(2, '0')]); if(g('t') == null) continue; pts.push({t: mi.h0 + L * H, T: g('t'), Td: g('td'), P: g('p')}); }
            const mr = modelRows(rows.map(x => ({...x})), pts); if(!mr) continue;
            try{ mser.push(R.slipSeriesCore({now: o.t, st, rows: mr, trNow: o.tr, fc: fcList(o), tf0: Math.min(0, o.tf ?? 0), wetNow, slipNow, slipLow, dewNow: o.td, bias: null, frAcc0, obsW})); }catch(e){} }
          const w = ser.map((c, i) => ({c, i})).filter(({c}) => c.t >= o.t && c.t <= tEnd && c.idx != null);
          const kn = i => { const v2 = [ser[i], ...mser.map(a => a[i])].filter(x => x && x.idx != null); return {k: v2.filter(x => x.idx >= 50).length, n: v2.length}; };
          const on = w.map(x => x.c).find(c => c.idx >= 50), mx = w.reduce((a, x) => Math.max(a, x.c.idx), 0);
          // rt6: kelikeskuksen varjokomennon toimenpide (shadowCommand strong): indeksi ≥ 50, ei Digitrafficin 12 h ennusteen jälkeistä
          // arviota (ext), eikä pelkkää ennustettua kuuraa ennen kuin kuuraa on alkanut kertyä asemalla (kk1, kertymä < 0,05 °C·h).
          // Mallien yhtäpitävyyttä (MEPS, EC, MET) ei ole arkistossa, joten sitä ehtoa ei voi toistaa.
          const sx = w.find(({c, i}) => { const q = kn(i); return c.idx >= 50 && !c.ext && !(q.n >= 2 && q.k * 2 <= q.n) && !(c.why === 'kuura' && frAcc0 < 0.05); });
          const st_ = sx && sx.c;
          Y[k] = {max: mx, alku: on ? iso(on.t) : null, why: on ? (on.why || null) : null, toim: st_ ? iso(st_.t) : null, toimWhy: st_ ? (st_.why || null) : null,
                  tr: o.tr, mallit: mser.length + 1}; }
      }
      const p = prov[st] || 'tuntematon';
      for(const L of LEADS){
        const c = ser.find(c => Math.abs(c.lead - L) < 0.5); if(!c || c.idx == null) continue;
        const later = nearest(arr, o.t + L * H); if(!later) continue;
        const pr = c.idx >= 50, ob = R.obsSlippery(later), k = pr && ob ? 'hit' : !pr && ob ? 'miss' : pr ? 'fa' : 'cn';
        if(pr) alarms.push({issue: o.t, target: o.t + L * H});
        res.lead[L][k]++;
        if(L === 6){
          (res.byProv[p] = res.byProv[p] || C0())[k]++;
          if(pr){ const w = res.byWhy[c.why || '?'] = res.byWhy[c.why || '?'] || {hit: 0, fa: 0}; w[ob ? 'hit' : 'fa']++; }
          if(!pr && ob){ const why = obsReason(later); res.missObs[why] = (res.missObs[why] || 0) + 1; }
        }
        // rt9 (D): olosuhdetotuus (kaikki asemat, joilla tienpinta myöhemmällä hetkellä)
        if(later.tr != null){
          const obO = OT.has(later.t), ko = pr && obO ? 'hit' : !pr && obO ? 'miss' : pr ? 'fa' : 'cn';
          res.olo.lead[L][ko]++; usedO = true;
          if(L === 6){
            (res.olo.byProv[p] = res.olo.byProv[p] || C0())[ko]++;
            if(pr){ const w = res.olo.byWhy[c.why || '?'] = res.olo.byWhy[c.why || '?'] || {hit: 0, fa: 0}; w[obO ? 'hit' : 'fa']++; }
            if(!pr && obO){ const b = later.tr <= -4 ? 'tie alle −4 °C' : later.tr <= -1 ? 'tie −4…−1 °C' : 'tie −1…+1 °C'; res.olo.miss[b] = (res.olo.miss[b] || 0) + 1; }
          }
        }
        // rt8: sama vertailu kitkatotuutta vastaan (vain asemat ja hetket, joilla on kelvollinen kitkamittaus)
        if(KT && KT.has.has(later.t)){
          const obK = KT.slip.has(later.t), kk = pr && obK ? 'hit' : !pr && obK ? 'miss' : pr ? 'fa' : 'cn';
          res.kitka.lead[L][kk]++; usedK = true;
          if(L === 6){
            (res.kitka.byProv[p] = res.kitka.byProv[p] || C0())[kk]++;
            if(pr){ const w = res.kitka.byWhy[c.why || '?'] = res.kitka.byWhy[c.why || '?'] || {hit: 0, fa: 0}; w[obK ? 'hit' : 'fa']++; }
            if(!pr && obK){ const b = later.tr == null ? 'ei tienpintaa' : later.tr <= -4 ? 'tie alle −4 °C' : later.tr <= -1 ? 'tie −4…−1 °C' : 'tie −1…+1 °C'; res.kitka.miss[b] = (res.kitka.miss[b] || 0) + 1; }
          }
        }
      }
      // kuuran kalibrointi: tie ≤ +0,5 °C, ei suolan suojaa – havaitaanko kuura kertymän mukaan
      if(o.tr <= 0.5 && !(o.tf != null && o.tf <= -1 && o.tr > R.SALT_LIMIT)){
        const b = binOf(FROST_BINS, frAcc0); const f = res.frost[b] = res.frost[b] || {n: 0, frost: 0, warn: 0, slip: 0};
        if(KT && KT.has.has(o.t)){ f.nK = (f.nK || 0) + 1; if(KT.slip.has(o.t)) f.slipK = (f.slipK || 0) + 1; }   // rt8
        f.n++; if(o.keli === 5) f.frost++; if(o.warn === 3) f.warn++; if(slipNow) f.slip++;   // keli 5 = kuura tiellä; varoitus 3 = kuuraava tilanne
      }
      // suolan kalibrointi: märkä tie pakkasella – liukasta 0–6 h sisällä suolan kanssa / ilman, tienpinnan mukaan
      if(wetNow && o.tr <= 0.5 && o.tf != null){
        const b = binOf(TR_BINS, o.tr), sKey = o.tf <= -1 ? 'suolaa' : 'ei suolaa';
        const later6 = arr.some(x => x.t > o.t && x.t <= o.t + 6 * H && R.obsSlippery(x));
        const grp = res.salt[sKey] = res.salt[sKey] || {}, s = grp[b] = grp[b] || {n: 0, slip: 0};
        s.n++; if(later6) s.slip++;
        if(KT && KT.has.has(o.t)){ s.nK = (s.nK || 0) + 1; if(arr.some(x => x.t > o.t && x.t <= o.t + 6 * H && KT.slip.has(x.t))) s.slipK = (s.slipK || 0) + 1; }   // rt8
      }
    }
    if(used) res.stations++;
    if(usedK) res.kitka.st++;
    if(usedO) res.olo.st++;
    // ennuste vs. urakan suolaukset tällä asemalla
    if(res.toteu && used){
      const eps = saltEpisodes(saltBy.get(st) || []), area = (META[st] && META[st].area) || 'tuntematon';
      const A = res.toteuArea[area] = res.toteuArea[area] || T0(), add = (k, n = 1) => { res.toteu[k] += n; A[k] += n; };
      const slips = arr.filter(x => R.obsSlippery(x)).map(x => x.t);
      const alarmDay = alarms.length > 0, saltDay = eps.some(e => e.start >= d0 && e.start < d1 + SALT_AFTER);
      const slipDay = slips.some(t => t >= d0 && t < d1), cat = alarmDay && saltDay ? 'both' : saltDay ? 'salt' : alarmDay ? 'alarm' : 'none';
      add('days'); add(cat); if(slipDay){ res.toteu.slip[cat]++; A.slip[cat]++; add('slipDays');
        const fs_ = slips.find(t => t >= d0 && t < d1), before = eps.some(e => e.start <= fs_ && e.start >= fs_ - ALARM_WIN), after = eps.some(e => e.start > fs_ && e.start < fs_ + SALT_AFTER);
        if(before) add('slipSaltedBefore'); else if(after) add('slipSaltedAfter'); }
      for(const e of eps){ if(e.start < d0 || e.start >= d1) continue;
        add('ep');
        const pre = alarms.filter(a => a.issue <= e.start && a.issue >= e.start - ALARM_WIN && a.target >= e.start - H);
        if(pre.length){ add('epPred'); const lead = (e.start - Math.min(...pre.map(a => a.issue))) / H; add('leadSum', lead); add('leadN');
          const b = binOf(LEAD_BINS, lead); if(b){ res.toteu.leadBins[b] = (res.toteu.leadBins[b] || 0) + 1; A.leadBins[b] = (A.leadBins[b] || 0) + 1; } }
        if(slips.some(t => t < e.start && t >= e.start - ALARM_WIN)) add('epReactive');
      }
    }
  }
  if(res.toteu) res.toteu.leadSum = Math.round(res.toteu.leadSum * 10) / 10;
  res.yot = yot;
  return res;
}

function addInto(a, b){
  for(const [k, v] of Object.entries(b)){
    if(typeof v === 'number') a[k] = (a[k] || 0) + v;
    else if(v && typeof v === 'object') addInto(a[k] = a[k] || {}, v);
  }
  return a;
}
const pct = (a, b) => b ? Math.round(100 * a / b) : null;
const fmt = v => v == null ? '–' : String(v).replace('.', ',');

function report(S){
  const L = [];
  L.push('# Jälkitarkistus koko Suomen aineistolla', '');
  L.push(`Kelisivun liukkaussäännöt (${S.rv}) ajettuna jälkikäteen Tiesää-arkiston asemille. Päiviä ${S.days.length} (${S.days[0] || '–'} – ${S.days[S.days.length - 1] || '–'}), laskentoja ${S.samples}. Päivitetty ${S.updated}.`, '');
  const K = S.kitka || {lead: {}, byProv: {}, byWhy: {}, miss: {}, st: 0}, O = S.olo || {lead: {}, byProv: {}, byWhy: {}, miss: {}, st: 0};
  const rows3 = (lead) => { for(const k of LEADS){ const c = lead[k] || C0(); L.push(`| +${k} h | ${c.hit} | ${c.miss} | ${c.fa} | ${c.cn} | ${fmt(pct(c.hit, c.hit + c.miss))} % | ${fmt(pct(c.fa, c.hit + c.fa))} % |`); } };
  const HEAD3 = ['| Ennuste | Osumat | Ohi | Turhat | Oikein ei riskiä | Havaitsemisosuus | Turhien osuus |', '|---|---|---|---|---|---|---|'];
  L.push('Ennuste "liukas" = indeksi ≥ 50. Vertailukohta on **olosuhde** (rt9, 1.12.2026): hetkellä toteutui jokin seuraavista: kitkatotuuden liukas (alla), aseman kuurakertymä vähintään 4 °C·h, märkä tie pakkasella (ei suolaliuosta) tai lunta tai jäätä anturilla vähintään 0,05 mm tien ollessa enintään +1 °C. Ennakkosuolaus pitää kitkan hyvänä, joten pelkällä kitkalla arvioituna oikea ennuste näkyy turhana. Mukana kaikki asemat, joilla on tienpinta.', '');
  L.push(`## Osumatarkkuus (olosuhde)`, '', `Asemavuorokausia: ${O.st}.`, '', ...HEAD3); rows3(O.lead);
  L.push('', '## Hälytyksen syy (+6 h, olosuhde)', '', '| Syy | Osui | Turha | Osui % |', '|---|---|---|---|');
  for(const [w, c] of Object.entries(O.byWhy).sort((a, b) => (b[1].hit + b[1].fa) - (a[1].hit + a[1].fa))) L.push(`| ${w} | ${c.hit} | ${c.fa} | ${fmt(pct(c.hit, c.hit + c.fa))} % |`);
  L.push('', '## Ohi menneet: tienpinta (+6 h, olosuhde)', '', '| Tienpinta | Kpl |', '|---|---|');
  for(const [w, n] of Object.entries(O.miss).sort((a, b) => b[1] - a[1])) L.push(`| ${w} | ${n} |`);
  L.push('', '## Vertailu: kitkatotuus', '');
  L.push('Kitkatotuus: optinen kitka alle 0,6 kylmällä tiellä (enintään +1 °C) kahdessa peräkkäisessä mittauksessa eli vähintään noin tunnin. Mukana ovat vain asemat ja hetket, joilla on kelvollinen kitkamittaus (noin puolella asemista on optinen anturi); anturi, joka näyttää liukasta lämpimällä tiellä, jätetään pois. Sama määritelmä on koko Suomen yökoosteessa ja kelikeskuksen aamuvertailussa.', '');
  L.push(`### Osumatarkkuus (kitkatotuus)`, '', `Asemavuorokausia, joilla kitka-anturi: ${K.st}.`, '', ...HEAD3); rows3(K.lead);
  L.push('', '## Maakunnittain (+6 h, kitkatotuus)', '', '| Maakunta | Osumat | Ohi | Turhat | Havaitsemisosuus | Turhien osuus |', '|---|---|---|---|---|---|');
  for(const [p, c] of Object.entries(K.byProv).sort((a, b) => (b[1].hit + b[1].miss + b[1].fa) - (a[1].hit + a[1].miss + a[1].fa)))
    if(c.hit + c.miss + c.fa) L.push(`| ${p} | ${c.hit} | ${c.miss} | ${c.fa} | ${fmt(pct(c.hit, c.hit + c.miss))} % | ${fmt(pct(c.fa, c.hit + c.fa))} % |`);
  L.push('', '## Hälytyksen syy (+6 h, indeksi ≥ 50, kitkatotuus)', '', '| Syy | Osui | Turha | Osui % |', '|---|---|---|---|');
  for(const [w, c] of Object.entries(K.byWhy).sort((a, b) => (b[1].hit + b[1].fa) - (a[1].hit + a[1].fa))) L.push(`| ${w} | ${c.hit} | ${c.fa} | ${fmt(pct(c.hit, c.hit + c.fa))} % |`);
  L.push('', '## Ohi menneet: tienpinta liukkaalla hetkellä (+6 h, kitkatotuus)', '', '| Tienpinta | Kpl |', '|---|---|');
  for(const [w, n] of Object.entries(K.miss).sort((a, b) => b[1] - a[1])) L.push(`| ${w} | ${n} |`);
  L.push('', '## Vertailu: vanha havaintomääritelmä', '', 'Liukas havainto = aseman mittaus (keli kuura/lumi/jää/sohjo, varoitus häly, tai tienpinnan ollessa enintään +1 °C kitka < 0,45, jäätä tai lunta). Kaikki asemat. **Jaksot eivät ole keskenään vertailukelpoisia:** Digitrafficin keli- ja varoitustieto puuttui 6.–16.11.2026, ja sinä aikana keli on johdettu tienpinnan tilasta (kuura, lumi ja jää yhtenä luokkana), mikä lisäsi mitattuja liukkaita tunteja moninkertaisesti.', '', ...HEAD3); rows3(S.lead);
  L.push('', '### Maakunnittain (+6 h, vanha määritelmä)', '', '| Maakunta | Osumat | Ohi | Turhat | Havaitsemisosuus |', '|---|---|---|---|---|');
  for(const [p, c] of Object.entries(S.byProv).sort((a, b) => (b[1].hit + b[1].miss + b[1].fa) - (a[1].hit + a[1].miss + a[1].fa)))
    if(c.hit + c.miss + c.fa) L.push(`| ${p} | ${c.hit} | ${c.miss} | ${c.fa} | ${fmt(pct(c.hit, c.hit + c.miss))} % |`);
  L.push('', '### Hälytyksen syy (+6 h, vanha määritelmä)', '', '| Syy | Osui | Turha |', '|---|---|---|');
  for(const [w, c] of Object.entries(S.byWhy).sort((a, b) => (b[1].hit + b[1].fa) - (a[1].hit + a[1].fa))) L.push(`| ${w} | ${c.hit} | ${c.fa} |`);
  L.push('', '### Ohi menneet: mitä asema mittasi (+6 h, vanha määritelmä)', '', '| Havainto | Kpl |', '|---|---|');
  for(const [w, n] of Object.entries(S.missObs).sort((a, b) => b[1] - a[1])) L.push(`| ${w} | ${n} |`);
  L.push('', '## Kuura kuurakertymän mukaan', '', 'Tienpinta enintään +0,5 °C eikä suolan suojaa. Kitkatotuus = kuinka usein tie oli samalla hetkellä kitkan mukaan liukas (vain tunnit, joilla on kitkamittaus). Vertailuna aseman keli kuura, Kuura-varoitus (kuuraava tilanne: tie kastepisteen alapuolella) ja vanha havaintomääritelmä. Kertymä 4 °C·h = sääntöjen raja "mahdollisesti liukas".', '', '| Kertymä °C·h | Tunteja, joilla kitka | Liukasta (kitkatotuus) | Tunteja kaikkiaan | Kuura tiellä (keli) | Kuuraava tilanne (varoitus) | Liukasta (vanha) |', '|---|---|---|---|---|---|---|');
  for(const [, , b] of FROST_BINS){ const f = S.frost[b]; if(f) L.push(`| ${b} | ${f.nK ?? 0} | ${f.slipK ?? 0} (${fmt(pct(f.slipK ?? 0, f.nK ?? 0))} %) | ${f.n} | ${f.frost} (${fmt(pct(f.frost, f.n))} %) | ${f.warn ?? 0} (${fmt(pct(f.warn ?? 0, f.n))} %) | ${f.slip} (${fmt(pct(f.slip, f.n))} %) |`); }
  L.push('', '## Märkä tie pakkasella: suolan vaikutus', '', 'Liukasta 6 tunnin sisällä kitkatotuuden mukaan (suluissa vanha määritelmä, kaikki tunnit). "Suolaa" = jäätymispiste ≤ −1 °C. Sääntöjen oletus: suola pitää −6 °C:een asti.', '', '| Tienpinta °C | Suolaa: tunteja, joilla kitka | liukasta | Ei suolaa: tunteja, joilla kitka | liukasta |', '|---|---|---|---|---|');
  for(const [, , b] of TR_BINS){ const a = (S.salt['suolaa'] || {})[b], c = (S.salt['ei suolaa'] || {})[b]; if(a || c){
    const cell = x => x ? `${x.nK ?? 0} | ${x.nK ? fmt(pct(x.slipK ?? 0, x.nK)) + ' %' : '–'} (${fmt(pct(x.slip, x.n))} % / ${x.n})` : '0 | –';
    L.push(`| ${b} | ${cell(a)} | ${cell(c)} |`); } }
  const T = S.toteu;
  if(T && T.days){
    L.push('', '## Ennuste vs. urakoiden suolaukset', '', `Toteumat (Harjan suolauskirjaukset 2 km säteellä asemasta) ${S.toteuDays.length} päivältä, ${T.days} asemavuorokautta. Ennuste hälytti = indeksi ≥ 50 jollakin ennustepituudella vuorokauden aikana. Urakka suolasi = suolauskerta vuorokauden aikana tai 6 h sen jälkeen.`, '',
      '| | Asemavuorokausia | Joista asema mittasi liukasta |', '|---|---|---|');
    for(const [k, n] of [['both', 'Ennuste hälytti ja urakka suolasi'], ['salt', 'Vain urakka suolasi'], ['alarm', 'Vain ennuste hälytti'], ['none', 'Kumpikaan ei']]) L.push(`| ${n} | ${T[k]} | ${T.slip[k]} |`);
    L.push('', `Suolauskertoja ${T.ep}: ennuste hälytti 0–12 h ennen ${T.epPred} kertaa (${fmt(pct(T.epPred, T.ep))} %), keskimäärin ${T.leadN ? fmt(Math.round(T.leadSum / T.leadN * 10) / 10) : '–'} h ennen suolausta. Asema oli mitannut liukasta jo ennen suolausta (12 h sisällä) ${T.epReactive} kertaa (${fmt(pct(T.epReactive, T.ep))} %).`,
      `Liukkaista asemavuorokausista ${T.slipDays}: suolattu ennen ensimmäistä liukasta mittausta ${T.slipSaltedBefore}, vasta sen jälkeen (6 h sisällä) ${T.slipSaltedAfter}.`, '',
      '### Urakoittain', '', '| Urakka | Asemavrk | Molemmat | Vain suolaus | Vain ennuste | Suolauskertoja | Ennuste ennakoi | Liukasta jo ennen suolausta |', '|---|---|---|---|---|---|---|---|');
    for(const [a, c] of Object.entries(S.toteuArea).filter(([, c]) => c.ep || c.alarm).sort((x, y) => (y[1].ep + y[1].alarm) - (x[1].ep + x[1].alarm)))
      L.push(`| ${a} | ${c.days} | ${c.both} | ${c.salt} | ${c.alarm} | ${c.ep} | ${c.epPred} | ${c.epReactive} |`);
  }
  L.push('', 'Suolausvertailun "asema mittasi liukasta" käyttää vielä vanhaa havaintomääritelmää.', '', 'Lähde: Fintraffic / Digitraffic ja Ilmatieteen laitos (CC BY 4.0).');
  return L.join('\n') + '\n';
}

async function main(){
  const R = await loadRules();
  if(process.argv.includes('--ilta')){   // rt7: illan päätöshetki heti (Arkiston ajastin klo 18.23 ja 22.23 Suomen aikaa)
    const meta = load('meta/stations.json', {}); META = meta;
    const prov = Object.fromEntries(Object.entries(meta).map(([id, m]) => [id, m.prov || 'tuntematon']));
    const day = helParts(Date.now()).hour < 8 ? helParts(Date.now() - 12 * H).day : helParts(Date.now()).day, t0 = Date.now();
    const res = processDay(day, R, prov), old = load(`retro/yot/${day}.json`, {});
    const st = {}; for(const [s_, v] of Object.entries(res.yot)) st[s_] = {...((old.st || {})[s_] || {}), ...v};
    save(`retro/yot/${day}.json`, {day, rv: R.RULES_VERSION, v: VERSION, st, ilta: true, t: iso(Date.now())});
    console.log(`${day}: illan päätöshetket ${Object.keys(res.yot).length} asemaa (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
    return;
  }
  const state = load('retro/state.json', {rv: null, done: []});
  const meta = load('meta/stations.json', {}); META = meta;
  const prov = Object.fromEntries(Object.entries(meta).map(([id, m]) => [id, m.prov || 'tuntematon']));
  const days = availableDays(), today = dayStr(Date.now());
  // käsiteltävissä: päivä ja sitä seuraava päivä kokonaan menneitä (seuraavan päivän tiedosto on arkistossa)
  const ready = days.filter(d => addDay(d, 1) < today && days.includes(addDay(d, 1)));
  let todo;
  if(state.rv !== R.RULES_VERSION || state.v !== VERSION){ todo = ready.slice(-RECOMPUTE_DAYS); state.done = []; try{ fs.rmSync('retro/days', {recursive: true, force: true}); }catch(e){} }
  else todo = ready.filter(d => !state.done.includes(d));
  // kl1 (12.11.2026): kertaluonteinen uudelleenlaskenta 6.–11.11. (keli puuttui arkistosta, nyt tienpinnan tilasta). Merkitään state.kl1.
  if(!state.kl1){ const redo = ready.filter(d => d >= '2026-11-06' && d <= '2026-11-11' && !todo.includes(d)); todo = todo.concat(redo).sort();
    state.done = state.done.filter(d => !redo.includes(d)); state.kl1 = iso(Date.now()); if(redo.length) console.log('kl1: lasketaan uudelleen ' + redo.join(', ')); }
  for(const d of todo){
    const t0 = Date.now(), res = processDay(d, R, prov);
    save(`retro/yot/${d}.json`, {day: d, rv: R.RULES_VERSION, v: VERSION, st: res.yot}); delete res.yot;
    save(`retro/days/${d}.json`, res);
    state.done.push(d);
    console.log(`${d}: ${res.samples} laskentaa, ${res.stations} asemaa, +6 h olosuhde ${res.olo.lead[6].hit} / ${res.olo.lead[6].miss} / ${res.olo.lead[6].fa}, kitkatotuus osumat ${res.kitka.lead[6].hit} / ohi ${res.kitka.lead[6].miss} / turhat ${res.kitka.lead[6].fa} (${res.kitka.st} asemaa); vanha määritelmä ${res.lead[6].hit} / ${res.lead[6].miss} / ${res.lead[6].fa} (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
  }
  // rt5 (6.11.2026): illan päätöshetket heti aamulla. Täysi tarkistus odottaa seuraavaa vuorokautta (+12 h tarkistus), mutta
  // klo 18 ja 22 indeksi tarvitsee vain yön klo 08 asti: lasketaan ne heti, kun yö on ohi ja seuraavan päivän mittauksia on.
  // Ajastin käynnistää tarkistuksen klo 08.11 Suomen aikaa, joten Päivystyskirjan paketti (klo 8.27) saa tuoreen joukon taulukon.
  const early = days.filter(d => !todo.includes(d) && ((y => y.v !== VERSION || y.ilta)(load(`retro/yot/${d}.json`, {}))) && days.includes(addDay(d, 1)) && Date.now() > nightEnd(d) + 5 * 6e4);
  for(const d of early.slice(-3)){
    const t0 = Date.now(), res = processDay(d, R, prov);
    save(`retro/yot/${d}.json`, {day: d, rv: R.RULES_VERSION, v: VERSION, st: res.yot, ennakko: true});
    console.log(`${d}: illan päätöshetket ${Object.keys(res.yot).length} asemaa (${((Date.now() - t0) / 1000).toFixed(1)} s)`);
  }
  state.rv = R.RULES_VERSION; state.v = VERSION; state.done = [...new Set(state.done)].sort(); state.updated = iso(Date.now());
  save('retro/state.json', state, 1);
  // yhteenveto kaikista saman sääntöversion päivistä
  const S = {rv: R.RULES_VERSION, v: VERSION, updated: iso(Date.now()), days: [], samples: 0, lead: {}, byProv: {}, byWhy: {}, missObs: {}, frost: {}, salt: {}, weeks: {}, toteu: null, toteuArea: {}, toteuDays: [],
    kitka: {st: 0, lead: {}, byProv: {}, byWhy: {}, miss: {}}, olo: {st: 0, lead: {}, byProv: {}, byWhy: {}, miss: {}}};
  for(const d of state.done){ const r = load(`retro/days/${d}.json`, null); if(!r || r.rv !== R.RULES_VERSION) continue;
    S.days.push(d); addInto(S, {samples: r.samples, lead: r.lead, byProv: r.byProv, byWhy: r.byWhy, missObs: r.missObs, frost: r.frost, salt: r.salt});
    if(r.kitka) addInto(S.kitka, r.kitka);
    if(r.olo) addInto(S.olo, r.olo);
    if(r.toteu){ S.toteu = addInto(S.toteu || {}, r.toteu); addInto(S.toteuArea, r.toteuArea); S.toteuDays.push(d); }
    const dt = new Date(d + 'T00:00:00Z'), th = new Date(dt.getTime() + (3 - ((dt.getUTCDay() + 6) % 7)) * 864e5), y = th.getUTCFullYear();
    const wk = y + '-W' + String(1 + Math.round(((th - new Date(Date.UTC(y, 0, 4))) / 864e5 - 3 + ((new Date(Date.UTC(y, 0, 4)).getUTCDay() + 6) % 7)) / 7)).padStart(2, '0');
    addInto(S.weeks[wk] = S.weeks[wk] || {}, {lead6: r.lead[6], days: 1, ...(r.kitka ? {kitka6: r.kitka.lead[6]} : {}), ...(r.olo ? {olo6: r.olo.lead[6]} : {})}); }
  save('retro/summary.json', S, 1);
  fs.writeFileSync('retro/raportti.md', report(S));
  if(S.toteu) console.log(`Suolausvertailu: ${S.toteuDays.length} päivää, ${S.toteu.days} asemavuorokautta, suolauskertoja ${S.toteu.ep} (ennuste ennakoi ${S.toteu.epPred}), molemmat ${S.toteu.both} / vain suolaus ${S.toteu.salt} / vain ennuste ${S.toteu.alarm}`);
  console.log(`Yhteenveto: ${S.days.length} päivää, sääntöversio ${S.rv}, käsitelty nyt ${todo.length} päivää`);
}
main().catch(e => { console.error(e); process.exit(1); });
