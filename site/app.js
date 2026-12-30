/* Bangladesh Fund Monitor: draws every page from data.json (fund reports) and live.json (latest DSE prices). */
(async () => {
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const main = $('#main');
let D;
try {
  D = await (await fetch('data.json', { cache: 'no-cache' })).json();
} catch (e) {
  main.innerHTML = '<p class="loading">The fund data could not be loaded. Please check your connection and refresh the page.</p>';
  return;
}
// Unit prices and returns. The site works without them if this file cannot be loaded.
const U = await fetch('nav.json', { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null) || { funds: {} };

/* ---------- formatting ---------- */
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = (n, d = 1) => Number(n).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const sign = (n, d = 1) => { const a = fmt(Math.abs(n), d); return (Number(a.replace(/,/g, '')) === 0 ? '' : n > 0 ? '+' : '−') + a; };
const pct = (f, d = 1) => fmt(f * 100, d) + '%';
const spct = (f, d = 1) => sign(f * 100, d) + '%';
const tone = n => (n >= 0 ? 'up' : 'down');
const sum = (list, f = x => x) => list.reduce((t, x) => t + f(x), 0);
const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const tip = text => ` data-tip="${esc(text)}" tabindex="0"`;
const short = f => f.replace(/ Fund$/, '');

/* ---------- quarters and periods ---------- */
const Q = D.quarters, NQ = Q.length, L = NQ - 1;
const QL = Q.map(q => q.label);
const PERIODS = [...Array(L).keys()].map(i => [i, i + 1]);
if (L > 1) PERIODS.push([0, L]);
const PL = PERIODS.map(([a, b]) => `${QL[a]} → ${QL[b]}`);
const FULL = `${QL[0]} → ${QL[L]}`, LASTP = PERIODS.length - 1;
const YEARS = [...new Set(Q.map(q => q.date.slice(-4)))].join('–');

/* ---------- asset types ---------- */
const ASSETS = ['Equity', 'Govt Securities', 'Corporate Bond', 'Term Deposit', 'Mutual Fund', 'Preference Share'];
const OWED = 'Receivables', ALL = [...ASSETS, 'Cash', OWED];
const COL = { Equity: 'equity', 'Govt Securities': 'govt', 'Corporate Bond': 'corp', 'Term Deposit': 'deposit', 'Mutual Fund': 'fund', 'Preference Share': 'pref', Cash: 'cash', Receivables: 'owed' };
const col = c => `var(--${COL[c]})`;
const darkText = c => c === 'Term Deposit' || c === 'Cash';

/* ---------- data ---------- */
const FUNDS = D.funds.map(f => f.name), N = FUNDS.length;
const INFO = Object.fromEntries(D.funds.map(f => [f.name, f]));
const POS = D.rows.map(([f, s, u, cost, mv]) => ({ f: FUNDS[f], s: D.securities[s][0], c: D.securities[s][1], sec: D.securities[s][2] || 'Sector not stated', code: D.securities[s][3], u, cost, mv }));
const byFund = Object.fromEntries(FUNDS.map(f => [f, POS.filter(p => p.f === f)]));
const zero = 0.001, SMALL = 0.5;
const total = (f, q, key, cls) => sum(byFund[f], p => (!cls || p.c === cls ? p[key][q] : 0));
const cache = {};
const memo = (k, f) => (k in cache ? cache[k] : (cache[k] = f()));
const costOf = (f, q, cls) => memo(`c|${f}|${q}|${cls}`, () => total(f, q, 'cost', cls));
const valueOf = (f, q, cls) => memo(`m|${f}|${q}|${cls}`, () => (cls === 'Cash' ? INFO[f].cash[q] : cls === OWED ? INFO[f].owed[q] : total(f, q, 'mv', cls)));
const uninvested = (f, q) => INFO[f].cash[q] + INFO[f].owed[q];
const portfolio = (f, q) => valueOf(f, q) + uninvested(f, q);
const every = (q, cls) => sum(FUNDS, f => valueOf(f, q, cls));
const whole = q => sum(FUNDS, f => portfolio(f, q));
const delta = (p, a, b) => p.cost[b] - p.cost[a];

// What a fund did with one holding. Judged by units when both quarters report them, otherwise by cost.
const unitsAt = (p, q) => (p.u[q] != null ? p.u[q] : p.cost[q] <= zero ? 0 : null);
const hasUnits = (p, a, b) => unitsAt(p, a) != null && unitsAt(p, b) != null && (p.u[a] != null || p.u[b] != null);
function byCost(p, a, b) {
  if (p.cost[a] <= zero && p.cost[b] > zero) return 'New';
  if (p.cost[a] > zero && p.cost[b] <= zero) return 'Exited';
  const d = delta(p, a, b);
  return d >= SMALL ? 'Increased' : d <= -SMALL ? 'Decreased' : 'Little change';
}
function action(p, a, b) {
  if (!hasUnits(p, a, b)) return byCost(p, a, b);
  const x = unitsAt(p, a), y = unitsAt(p, b);
  return x <= 0 && y > 0 ? 'New' : x > 0 && y <= 0 ? 'Exited' : y > x ? 'Increased' : y < x ? 'Decreased' : 'Little change';
}
const chip = a => `<span class="chip ${a.split(' ')[0]}">${a}</span>`;

const TYPES = [['growth', 'Growth'], ['shariah', 'Shariah'], ['balanced', 'Balanced'], ['income', 'Income'], ['other', 'Type not stated'], ['all', 'All funds']];
const fundsOf = t => (t === 'all' ? FUNDS : FUNDS.filter(f => INFO[f].type === t));
const typeName = t => TYPES.find(x => x[0] === t)[1];

/* ---------- live prices ---------- */
let V = null; // {label, open, dsex, moves, prices: {code: [now, yesterday's close]}}
const RELAY = $('meta[name=live-source]').content.trim();
async function pull() {
  for (const url of D.live ? [RELAY, 'live.json'].filter(Boolean) : []) {
    try {
      const r = await fetch(url + (url.includes('?') ? '&' : '?') + 't=' + Math.floor(Date.now() / 15000), { cache: 'no-store' });
      if (!r.ok) continue;
      const next = await r.json();
      if (!next.prices || !next.dsex) continue;
      const fresh = !V || next.asOf !== V.asOf || next.dsex.value !== V.dsex.value || next.open !== V.open;
      V = next;
      return fresh;
    } catch (e) { /* try the next source */ }
  }
  return false;
}
// Official DSE closing price on the day of the latest reports.
const REF = Object.fromEntries(D.securities.map(x => [x[0], x[5] || 0]));
const priceOf = p => (V && p.code && V.prices[p.code]) || null;
// A reported holding at today's price. A price that has halved or doubled usually means a split or big bonus, so the reported value is kept.
function nowValue(p) {
  const q = priceOf(p), ref = REF[p.s] || (p.u[L] > 0 ? p.mv[L] * 1e6 / p.u[L] : 0), k = q && ref ? q[0] / ref : 0;
  return k > 0.5 && k < 2 ? p.mv[L] * k : p.mv[L];
}
const dayMove = p => { const q = priceOf(p), v = nowValue(p); return q && v !== p.mv[L] ? v * (1 - q[1] / q[0]) : 0; };
const fundNow = f => sum(byFund[f], nowValue) + uninvested(f, L);
const fundDay = f => sum(byFund[f], dayMove);
const arrow = d => (d > 0 ? '▲' : d < 0 ? '▼' : '•');
const pill = d => `<span class="pill ${tone(d)}">${sign(d * 100, 2)}%</span>`;

/* ---------- state ---------- */
const S = { fund: FUNDS[0], period: LASTP, hold: L, vs: ['', ''], type: 'growth', off: new Set(), secP: LASTP, agreeP: LASTP, sort: 'port', dir: -1, q: '', pick: null, actP: LASTP,
  f: { type: '', sector: '', fund: '', chg: '', sort: 'held' } };

/* ---------- small pieces ---------- */
const ic = name => `<svg class="ic" aria-hidden="true"><use href="icons.svg#${name}"/></svg>`;
const ICON = { Bank: 'landmark', 'Financial Institutions': 'building-2', Insurance: 'shield', 'Life Insurance': 'heart-pulse', 'Pharmaceuticals & Chemicals': 'pill', 'Fuel & Power': 'zap', Engineering: 'factory', Cement: 'blocks', 'Ceramics Sector': 'amphora', 'Food & Allied': 'wheat', 'IT Sector': 'cpu', Telecommunication: 'radio-tower', Textile: 'shirt', 'Tannery Industries': 'footprints', 'Services & Real Estate': 'building-2', 'Travel & Leisure': 'hotel', 'Govt Securities': 'landmark', 'Corporate Bond': 'file-text', 'Term Deposit': 'piggy-bank', 'Mutual Fund': 'chart-pie', 'Preference Share': 'star', Miscellaneous: 'layers', Other: 'layers' };
const LOGO = {};
D.securities.forEach(([name, cls, sector, , logo]) => { LOGO[name] = [logo, ICON[sector || cls] || 'layers']; });
D.funds.forEach(f => { LOGO[f.name] = [f.logo, 'chart-pie']; });
const mark = (s, big) => { const [file, icon] = LOGO[s] || [null, 'layers'], c = `logo${big ? ' big' : ''}`; return file ? `<img class="${c}" src="logos/${file}.png" alt="" loading="lazy" decoding="async">` : `<span class="${c} none">${ic(icon)}</span>`; };
const named = (s, label = s) => `<span class="nm">${mark(s)}<span>${esc(label)}</span></span>`;
const legend = () => `<div class="legend">${ALL.map(c => `<span><i class="dot" style="background:${col(c)}"></i>${c}</span>`).join('')}</div>`;
const stat = (big, small, cls = '', style = '') => `<div class="stat"><b class="${cls}" style="${style}">${big}</b><small>${small}</small></div>`;
const seg = (key, items, on, label) => `<div class="seg" role="group" aria-label="${label}">${items.map(([v, l, n]) => `<button type="button" data-set="${key}" data-v="${v}" aria-pressed="${String(v) === String(on)}">${l}${n != null ? `<small>${n}</small>` : ''}</button>`).join('')}</div>`;
const periodSeg = (key, on, label) => seg(key, PL.map((l, i) => [i, l]), on, label);
const typeSeg = () => seg('type', TYPES.filter(([t]) => fundsOf(t).length).map(([t, l]) => [t, l, fundsOf(t).length]), S.type, 'Fund type');
const more = html => `<details class="more"><summary>Show as table</summary>${html}</details>`;
function table(heads, rows, cls = '') { // heads: [text, isNumber, sortKey]; rows: {go, c:[html]}
  return `<div class="tw"><table class="${heads.length > 5 ? 'wide ' : ''}${cls}"><thead><tr>${heads.map(([t, n, k]) => `<th class="${n ? 'n' : ''}"${k ? ` data-sort="${k}" tabindex="0"` : ''}>${t}${k === S.sort && k ? (S.dir < 0 ? ' ▾' : ' ▴') : ''}</th>`).join('')}</tr></thead><tbody>${
    rows.map(r => `<tr${r.go ? ` data-go="${esc(r.go)}" tabindex="0"` : ''}>${r.c.map((c, i) => `<td class="${heads[i][1] ? 'n' : ''}">${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}
function mix(f, q, small) {
  const all = portfolio(f, q) || 1;
  return `<div class="mix${small ? ' small' : ''}">${ALL.map(c => [c, valueOf(f, q, c) / all]).filter(x => x[1] > 0.0005).map(([c, w]) =>
    `<i class="${darkText(c) ? 'dark' : ''}" style="flex:${w} 1 0;background:${col(c)}"${tip(`${c}\n${fmt(valueOf(f, q, c))} mn · ${pct(w)} of ${short(f)} (${QL[q]})`)}>${!small && w >= 0.07 ? Math.round(w * 100) + '%' : ''}</i>`).join('')}</div>`;
}
function twoSided(items, left, right, wraps) { // items: {name, label, neg, pos, negT, posT, tip, go}
  const top = Math.max(...items.map(i => Math.max(i.neg, i.pos)), 1e-9);
  return `<div class="div${wraps ? ' wraps' : ''}"><div class="dhead"><span></span><span>${left}</span><span>${right}</span></div>${items.map(i =>
    `<div${i.go ? ` data-go="${esc(i.go)}"` : ''}${tip(i.tip)}><span class="name">${i.icon ? named(i.name, i.label) : esc(i.name)}</span><span class="l">${i.neg > 0 ? `${i.negT}<i style="width:${i.neg / top * 78}%"></i>` : ''}</span><span class="r">${i.pos > 0 ? `<i style="width:${i.pos / top * 78}%"></i>${i.posT}` : ''}</span></div>`).join('')}</div>`;
}
const flowsOf = (list, a, b) => ({ in: sum(list, p => Math.max(delta(p, a, b), 0)), out: sum(list, p => Math.max(-delta(p, a, b), 0)) });

/* ---------- overview ---------- */
function stacked() {
  const W = 640, H = 330, left = 48, top = 26, base = H - 34, room = (W - left - 10) / NQ, bw = Math.min(84, room * 0.56);
  const totals = Q.map((_, q) => whole(q)), max = Math.ceil(Math.max(...totals) / 1000) * 1000, y = v => base - (base - top) * v / max;
  const step = max > 12000 ? 2000 : 1000;
  let s = '';
  for (let v = 0; v <= max; v += step) s += `<line x1="${left}" x2="${W - 8}" y1="${y(v)}" y2="${y(v)}" stroke="var(--${v ? 'grid' : 'axis'})"/><text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v, 0)}</text>`;
  Q.forEach((quarter, q) => {
    const x = left + room * q + (room - bw) / 2;
    let below = 0;
    ALL.forEach(c => {
      const v = every(q, c);
      if (v <= 0) return;
      const y1 = y(below + v), h = Math.max(y(below) - y1 - 2, 1), share = v / totals[q];
      s += `<rect x="${x}" y="${y1}" width="${bw}" height="${h}" fill="${col(c)}"${tip(`${c} · ${QL[q]}\n${fmt(v)} mn BDT\n${pct(share)} of all fund portfolios`)}/>`;
      if (share >= 0.09) s += `<text class="in${darkText(c) ? ' dark' : ''}" x="${x + bw / 2}" y="${y1 + h / 2 + 4}" text-anchor="middle" pointer-events="none">${Math.round(share * 100)}%</text>`;
      below += v;
    });
    s += `<text class="total" x="${x + bw / 2}" y="${y(totals[q]) - 7}" text-anchor="middle">${fmt(totals[q], 0)}</text><text x="${x + bw / 2}" y="${H - 12}" text-anchor="middle">${QL[q]} · ${quarter.date}</text>`;
  });
  return `<div class="cols"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Total portfolio by type of asset at each quarter-end">${s}</svg></div>`;
}
function growthRows() {
  const items = FUNDS.map(f => ({ f, g: costOf(f, 0) ? costOf(f, L) / costOf(f, 0) - 1 : 0 })).sort((a, b) => b.g - a.g);
  return twoSided(items.map(({ f, g }) => ({ name: f, label: short(f), icon: 1, go: 'fund:' + f, neg: Math.max(-g, 0), pos: Math.max(g, 0), negT: spct(g), posT: spct(g),
    tip: `${f}\n${QL[0]}: ${fmt(costOf(f, 0))} mn\n${QL[L]}: ${fmt(costOf(f, L))} mn\nChange: ${sign(costOf(f, L) - costOf(f, 0))} mn (${spct(g)})` })), 'Shrank', 'Grew');
}
function fundTable() {
  const rows = FUNDS.map(f => {
    const port = portfolio(f, L) || 1, c = costOf(f, L) || 1, share = k => valueOf(f, L, k) / port;
    return { f, name: f, port, grew: costOf(f, 0) ? c / costOf(f, 0) - 1 : 0, eq: share('Equity'), debt: share('Govt Securities') + share('Corporate Bond') + share('Term Deposit'), cash: share('Cash'), gain: valueOf(f, L) / c - 1, now: V ? fundNow(f) : 0, day: V ? fundDay(f) / fundNow(f) : 0, nav: navOf(f).price ? navOf(f).price[1] : 0, year: gained(f, '1y') };
  }).sort((a, b) => (S.sort === 'name' ? a.f.localeCompare(b.f) * S.dir : a[S.sort] == null || b[S.sort] == null ? (a[S.sort] == null) - (b[S.sort] == null) : (a[S.sort] - b[S.sort]) * S.dir));
  return table([['Fund', 0, 'name'], ['Unit price', 1, 'nav'], ['1-year return', 1, 'year'], [`Reported ${QL[L]} (mn)`, 1, 'port'], ...(V ? [['Est. now (mn)', 1, 'now'], ['Today', 1, 'day']] : []), [`Invested ${QL[0]}→${QL[L]}`, 1, 'grew'], ['Equity share', 1, 'eq'], ['Bonds &amp; deposits', 1, 'debt'], ['Cash share', 1, 'cash'], ['Gain over cost', 1, 'gain'], [`Mix at ${QL[L]}`]],
    rows.map(r => ({ go: 'fund:' + r.f, c: [named(r.f), r.nav ? '৳' + fmt(r.nav, 2) : '–', r.year == null ? '–' : `<span class="${tone(r.year)}">${sign(r.year)}%</span>`, fmt(r.port, 0), ...(V ? [`<b>${fmt(r.now, 0)}</b>`, `<span class="${tone(r.day)}">${spct(r.day, 2)}</span>`] : []), `<span class="${tone(r.grew)}">${spct(r.grew)}</span>`, pct(r.eq, 0), pct(r.debt, 0), pct(r.cash, 0), `<span class="${tone(r.gain)}">${spct(r.gain)}</span>`, mix(r.f, L, true)] })));
}
function strip() {
  if (!V) { $('#strip').innerHTML = `<span>Fund figures as at ${Q[L].date}</span>`; return; }
  const d = V.dsex, held = SECS.filter(x => x.code && V.prices[x.code] && x.n[L]).map(x => ({ x, v: sum(x.rows, nowValue), d: V.prices[x.code][0] / V.prices[x.code][1] - 1, p: V.prices[x.code][0] })).sort((a, b) => b.v - a.v).slice(0, 24);
  const belt = held.map(h => `<span>${mark(h.x.s)}${esc(h.x.s)} <b>${fmt(h.p, h.p < 1000 ? 1 : 0)}</b><i class="${tone(h.d)}">${sign(h.d * 100, 2)}%</i></span>`).join('');
  $('#strip').innerHTML = `<div class="strip-main"><span>DSEX <b>${fmt(d.value, 2)}</b> <span class="${tone(d.change)}">${sign(d.change, 2)} (${sign(d.pct, 2)}%)</span></span><span class="opt">${V.open ? 'Market open' : 'Market closed'}, ${V.label}</span></div><div class="belt-box" title="The shares funds hold most of, at the latest DSE price, with today’s change"><div class="belt" aria-hidden="true">${belt}${belt}</div></div>`;
}
// The front page leads with what the latest quarter shows, worked out from the data each time it changes.
function lead() {
  const a = Math.max(L - 1, 0), b = L, { net } = shareFlow(FUNDS, a, b), start = sum(FUNDS, f => costOf(f, a, 'Equity')), flat = !start || Math.abs(net / start) < 0.02, ch = indexMove(a, b);
  const beside = word => (ch === null ? '' : ` ${word} the market ${ch >= 0 ? 'rose' : 'fell'} ${pct(Math.abs(ch))}`), head = flat ? `Funds barely changed their shareholdings${beside('as')}` : `Funds ${net > 0 ? 'added' : 'cut'} ${fmt(Math.abs(net), 0)} million taka of shares${beside(net > 0 === ch > 0 ? 'as' : 'while')}`;
  const g = {};
  POS.filter(p => p.c === 'Equity').forEach(p => { const d = delta(p, a, b), o = g[p.s] || (g[p.s] = { s: p.s, sec: p.sec, net: 0, up: 0, down: 0 }), act = action(p, a, b); o.net += d; if (/New|Incr/.test(act)) o.up++; if (/Exit|Decr/.test(act)) o.down++; });
  const rank = dir => Object.values(g).filter(x => x.net * dir > 0).sort((x, y) => (y.net - x.net) * dir).slice(0, 5);
  const list = (title, dir) => `<div class="rank"><h2>${title}, ${QL[a]} to ${QL[b]}</h2><ul>${rank(dir).map(x => `<li data-go="${esc('stock:' + x.s)}" tabindex="0">${mark(x.s)}<span><b>${esc(x.s)}</b><small>${esc(x.sec)}</small></span><span class="${dir > 0 ? 'up' : 'down'}">${sign(x.net, 0)} mn<small style="color:var(--soft)">${dir > 0 ? `${plural(x.up, 'fund')} added` : `${plural(x.down, 'fund')} cut`}</small></span></li>`).join('')}</ul></div>`;
  const now = sum(FUNDS, fundNow), day = sum(FUNDS, fundDay), then = whole(L);
  const live = V ? `<div class="now-line"><b>${fmt(now, 0)}<small>million taka</small></b><span><b class="${tone(day)}">${sign(day, 0)} mn (${sign(day / (now - day) * 100, 2)}%)</b> today</span><span><b class="${tone(now - then)}">${spct(now / then - 1)}</b> since ${dayName(Q[L])}</span></div><p class="cap" style="margin:4px 0 14px">Estimated value of all ${N} funds: holdings reported at ${Q[L].date}, at the latest DSE price, assuming no trades since.</p><div class="chart" id="today"></div><p class="cap"><b>DSEX on ${V.label.split(',')[0]}</b>, minute by minute. The dashed line is the previous close. Source: Dhaka Stock Exchange, ${V.label}.</p>`
    : `<div class="now-line"><b>${fmt(then, 0)}<small>million taka</small></b><span>held by all ${N} funds at ${Q[L].date}</span></div><p class="cap" style="margin:4px 0 18px">Market value of everything the funds reported, including cash. This is how it was split at each quarter-end:</p>${legend()}${Q.map((q, i) => { const t = whole(i); return `<div class="mixrow tall"><span>${QL[i]}<small>${fmt(t, 0)} mn</small></span><div class="mix">${ALL.map(c => [c, every(i, c) / t]).filter(x => x[1] > 0.0005).map(([c, w]) => `<i class="${darkText(c) ? 'dark' : ''}" style="flex:${w} 1 0;background:${col(c)}"${tip(`${c}\n${fmt(every(i, c), 0)} mn, ${pct(w)} of all portfolios (${QL[i]})`)}>${w >= 0.07 ? Math.round(w * 100) + '%' : ''}</i>`).join('')}</div></div>`; }).join('')}`;
  return `<div class="lead"><div><h1>${head}</h1><p class="lede">Between ${dayName(Q[a])} and ${Q[b].date}, at cost, across ${N} Bangladeshi mutual funds. Their holdings are read straight from the reports each fund manager publishes every quarter.</p>${live}</div><div>${list('Shares funds bought most', 1)}${list('Shares funds sold most', -1)}</div></div>`;
}
function movers() {
  if (!V) return '';
  const all = SECS.filter(x => x.c === 'Equity' && x.n[L] && x.code && V.prices[x.code]).map(x => ({ x, d: V.prices[x.code][0] / V.prices[x.code][1] - 1, p: V.prices[x.code][0], mn: sum(x.rows, dayMove) }));
  const side = (title, dir) => `<div><h3>${title}</h3><ul>${all.filter(m => m.mn * dir > 0.005).sort((a, b) => (b.mn - a.mn) * dir).slice(0, 5).map(m => `<li data-go="${esc('stock:' + m.x.s)}" tabindex="0">${mark(m.x.s)}<span><b>${esc(m.x.s)}</b><small>৳${fmt(m.p, m.p < 1000 ? 1 : 0)}, held by ${plural(m.x.n[L], 'fund')}</small></span><b>${sign(m.mn)} mn</b>${pill(m.d)}</li>`).join('') || '<li class="empty">None today.</li>'}</ul></div>`;
  return `<div class="panel"><h2>What moved fund portfolios ${V.open ? 'today' : 'on ' + V.label.split(',')[0]}</h2><p class="sub">The shares that added or took away the most value, using holdings reported at ${QL[L]} and the latest DSE price.</p><div class="moves">${side('Added value', 1)}${side('Took away value', -1)}</div></div>`;
}
function overview() {
  const c0 = sum(FUNDS, f => costOf(f, 0)), c1 = sum(FUNDS, f => costOf(f, L)), m = every(L);
  const late = D.funds.filter(f => f.status[L] !== 'read');
  return `${lead()}
  <div class="stats">${stat(fmt(m, 0) + ' mn', `invested by the ${N} funds at ${Q[L].date}, at market value`)}${stat(spct(c1 / c0 - 1), `change in money invested (at cost) from ${QL[0]} to ${QL[L]}`, tone(c1 - c0))}${stat(pct(Math.abs(m / c1 - 1)), 'holdings are worth ' + (m >= c1 ? 'more' : 'less') + ' than their purchase cost (unrealised ' + (m >= c1 ? 'gain' : 'loss') + ')')}${stat(pct(every(L, 'Cash') / whole(L)), 'of all fund portfolios is held as cash')}</div>
  ${late.length ? `<div class="note" style="margin:0 0 20px"><b>${plural(late.length, 'fund')}</b> had no ${QL[L]} report that could be read yet, so ${late.length === 1 ? 'its' : 'their'} last known holdings are shown: ${late.map(f => esc(short(f.name))).join(', ')}.</div>` : ''}
  ${movers()}
  <div class="two"><div class="panel"><h2>How portfolios are divided</h2><p class="sub">The ${N} funds combined, cash included, in million BDT. Hover over a block for its figures.</p>${legend()}${stacked()}
    ${more(table([['Asset type'], ...QL.map(q => [q + ' (mn)', 1])], ALL.map(c => ({ c: [c, ...Q.map((_, q) => fmt(every(q, c)))] }))))}
    <p class="note"><b>In short:</b> ${biggest()} A taller column means more was invested, prices rose, or both.</p></div>
  <div class="panel"><h2>Funds that put more to work, and less</h2><p class="sub">How the amount invested, at cost, changed between ${QL[0]} and ${QL[L]}. Each row opens that fund.</p>${growthRows()}
    <p class="note"><b>What it tells you:</b> growth here means the manager spent more on investments, whether that came from new unit holders or idle cash. A fall means investments were sold or matured and not replaced.</p></div></div>
  <div class="panel"><h2>All ${N} funds side by side</h2><p class="sub">Press a heading to sort or a fund to open it. “1-year return” is what an investor earned over the last year, with dividends. “Gain over cost” sets market value at ${QL[L]} against the purchase cost.${V ? ' “Est. now” values the reported holdings at the latest DSE price.' : ''}</p>${legend()}${fundTable()}</div>`;
}
function biggest() {
  const names = { Equity: 'shares (equity)', 'Govt Securities': 'government bonds and bills', 'Corporate Bond': 'company bonds', 'Term Deposit': 'bank deposits', 'Mutual Fund': 'units of other funds', 'Preference Share': 'preference shares' };
  const [a, b] = ASSETS.map(c => [c, every(L, c)]).sort((x, y) => y[1] - x[1]).map(x => names[x[0]]);
  return `${a} are the largest holding, followed by ${b}.`;
}

/* ---------- unit prices and returns ---------- */
const navOf = f => U.funds[f] || { status: 'none' };
const gained = (f, k) => { const r = navOf(f).returns; return r && r[k] ? r[k][0] : null; };
const longDay = d => `${+d.slice(8)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}`;
const SPANS = [['1m', '1 month'], ['3m', '3 months'], ['6m', '6 months'], ['ytd', 'This year'], ['1y', '1 year'], ['3y', '3 years'], ['5y', '5 years'], ['all', '']];
function unitPrice(f) {
  const n = navOf(f), wrap = (sub, body) => `<div class="panel"><h2>Unit price and returns</h2>${sub ? `<p class="sub">${sub}</p>` : ''}${body}</div>`;
  if (n.status === 'none') return wrap('', `<p class="empty">${esc(n.note || 'The manager does not publish a unit price for this fund on its website.')}</p>`);
  const [d, p] = n.price, b = n.before, r = n.returns || {}, spans = SPANS.filter(([k]) => r[k]);
  const price = `<div class="now-line"><b>৳${fmt(p, 2)}<small>a unit</small></b><span>net asset value on ${longDay(d)}</span>${b ? `<span><b class="${tone(p - b[1])}">${spct(p / b[1] - 1, 2)}</b> since ${dayLabel(b[0])}</span>` : ''}</div>`;
  const years = k => (Date.parse(d) - Date.parse(r[k][2])) / 31557600000, yearly = k => (years(k) > 1.5 ? `<small>${sign((Math.pow(1 + r[k][0] / 100, 1 / years(k)) - 1) * 100)}% a year</small>` : '');
  const rows = spans.map(([k, l]) => ({ c: [l || `Since ${MON[+r[k][2].slice(5, 7) - 1]} ${r[k][2].slice(0, 4)}`, `<b class="${tone(r[k][0])}">${sign(r[k][0])}%</b>${yearly(k)}`, r[k][1] == null ? '–' : `<span class="${tone(r[k][1])}">${sign(r[k][1])}%</span>`, r[k][1] == null ? '–' : `${sign(r[k][0] - r[k][1])}`] }));
  const paid = (n.dividends || []).slice(0, 6);
  const body = spans.length ? `<div class="two" style="margin-top:18px"><div>${table([['Period'], ['This fund', 1], ['DSEX', 1], ['Difference', 1]], rows, 'returns')}</div>
    <div><p class="key"><span><i class="dot" style="background:var(--equity)"></i>This fund, with dividends</span><span><i class="dot" style="background:var(--axis)"></i>DSEX</span></p><div class="chart" id="growth"></div><p class="cap">What 100 taka put in on ${longDay(n.line[0])} became.</p></div></div>
    ${paid.length ? `<p class="sub" style="margin:14px 0 0"><b>Dividends per unit:</b> ${paid.map(([k, a]) => `৳${fmt(a, a * 100 % 1 > 0.01 && a * 100 % 1 < 0.99 ? 3 : 2)} (${MON[+k.slice(5, 7) - 1]} ${k.slice(0, 4)})`).join(', ')}${n.dividends.length > 6 ? `, and ${n.dividends.length - 6} earlier` : ''}.</p>` : ''}` : '';
  const why = n.held ? `<p class="note">Returns that reach back before ${longDay(n.held)} are held back: the price fell that day and the reason has not been confirmed yet.</p>` : '';
  return wrap(spans.length ? 'Returns count every dividend as if it had been put back into the fund. The DSEX leaves dividends out, so the comparison slightly favours the fund. The difference is in percentage points; a dash means the index is not known that far back. Fees to buy or sell units and tax are not included.' : '', price + body + (n.note ? `<p class="note">${esc(n.note)}</p>` : '') + why);
}
function drawGrowth() {
  const host = $('#growth'), n = navOf(S.fund);
  if (!host || !n.line) return;
  const [start, steps, vals] = n.line, t0 = Date.parse(start), days = [t0], X2 = U.dsex;
  steps.forEach(k => days.push(days[days.length - 1] + k * 864e5));
  const span = days[days.length - 1] - t0 || 1;
  let m = [];
  if (X2) { const at = [Date.parse(X2[0])]; X2[1].forEach(k => at.push(at[at.length - 1] + k * 864e5)); let i = 0; const on = ms => { while (i < at.length - 1 && at[i + 1] <= ms) i++; return at[i] <= ms && ms - at[i] < 21 * 864e5 ? X2[2][i] : null; }; m = days.map(on); if (m[0]) { const k = m[0]; m = m.map(v => (v ? v / k * 100 : null)); } else m = []; }
  const all = vals.concat(m.filter(Boolean)), top = Math.max(...all) - Math.min(...all), step = [5, 10, 20, 50, 100, 200].find(k => top / k <= 6) || 200;
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(days[days.length - 1]).getUTCFullYear(), labels = [];
  for (let y = y0 + 1; y <= y1; y++) if ((y1 - y) % Math.ceil((y1 - y0) / 6 || 1) === 0) labels.push({ t: (Date.UTC(y, 0, 1) - t0) / span, text: y });
  linePlot(host, days.map((ms, i) => { const d = new Date(ms).toISOString().slice(0, 10); return { t: (ms - t0) / span, v: vals[i], tip: `${longDay(d)}\nThis fund: ${fmt(vals[i], 1)}${m[i] ? `\nDSEX: ${fmt(m[i], 1)}` : ''}` }; }),
    { h: 260, color: 'var(--equity)', ticks: true, step, second: m.map((v, i) => ({ t: (days[i] - t0) / span, v })).filter(p => p.v), labels, aria: `Growth of 100 taka in ${S.fund} from ${longDay(start)}, now ${fmt(vals[vals.length - 1], 0)}${m.length ? `, against ${fmt(m[m.length - 1], 0)} for the DSEX` : ''}. Use the arrow keys to read each point.` });
}

/* ---------- funds ---------- */
// Links from a holding to the reports it was read from.
const report = (f, q, text) => (INFO[f].source[q] ? `<a href="${esc(INFO[f].source[q])}" target="_blank" rel="noopener" title="Open the ${QL[q]} report of ${esc(f)}">${text}</a>` : '');
const badge = t => `<span class="tag">${ic(ICON[t] || 'layers')}${esc(t === 'Bank' ? 'Banking' : t.replace(/ Sector$/, ''))}</span>`;
function moved(f, a, b, act, title) {
  const list = byFund[f].filter(p => action(p, a, b) === act).sort((x, y) => Math.abs(delta(y, a, b)) - Math.abs(delta(x, a, b)));
  const right = p => {
    if (act === 'New') return fmt(p.cost[b]);
    if (act === 'Exited') return '−' + fmt(p.cost[a]);
    return hasUnits(p, a, b) ? `${sign(unitsAt(p, b) - unitsAt(p, a), 0)} units<small>cost ${sign(delta(p, a, b))}</small>` : sign(delta(p, a, b));
  };
  return `<div><h3>${title} <span class="chip">${list.length}</span></h3>${list.length ? `<ul>${list.slice(0, 8).map(p => `<li data-go="${esc('stock:' + p.s)}"><span>${named(p.s)}<small>${p.c}</small></span><span>${right(p)}</span></li>`).join('')}${list.length > 8 ? `<li class="rest">+ ${list.length - 8} more</li>` : ''}</ul>` : '<p class="empty">None in this period.</p>'}</div>`;
}
function funds() {
  const f = S.fund, [a, b] = PERIODS[S.period], port = portfolio(f, L), held = byFund[f].filter(p => p.mv[L] > zero), grew = costOf(f, 0) ? costOf(f, L) / costOf(f, 0) - 1 : 0, now = fundNow(f), day = fundDay(f), H = S.hold;
  const base = costOf(f, H) + uninvested(f, H), list = byFund[f].filter(p => p.cost[H] > zero).sort((x, y) => y.cost[H] - x.cost[H]), top = list.slice(0, 10), max = top.length ? top[0].cost[H] : 1;
  const price = p => { const q = priceOf(p); return q ? `৳${fmt(q[0], q[0] < 1000 ? 1 : 0)} <span class="${tone(q[0] - q[1])}">${spct(q[0] / q[1] - 1, 2)}</span>` : '–'; };
  return `<div class="controls"><label>Fund <select data-pick="fund">${fundOptions(f)}</select></label>${periodSeg('period', S.period, 'Period')}</div>
  <div class="title">${mark(f, 1)}<div><h1>${esc(f)}</h1><p>${typeName(INFO[f].type)} fund, managed by ${esc(MANAGERS[INFO[f].manager] || INFO[f].manager)}</p></div></div>
  <div class="stats${V ? ' five' : ''}">${V ? stat(fmt(now, 0) + ' mn', `estimated value now, <span class="${tone(day)}">${sign(day / (now - day || 1) * 100, 2)}%</span> today`) : ''}${stat(fmt(port, 0) + ' mn', `total portfolio reported at ${QL[L]}, including cash${INFO[f].owed[L] ? ' and receivables' : ''}`)}${stat(spct(grew), `change in money invested, ${FULL}`, tone(grew))}${stat(held.length, `investments held at ${QL[L]}`)}${stat(pct(INFO[f].cash[L] / (port || 1), 0), 'of the portfolio in cash')}</div>
  ${unitPrice(f)}
  <div class="panel"><h2>Asset mix by quarter</h2><p class="sub">Each asset type as a share of the whole fund, cash included, at market value.</p>${legend()}${Q.map((_, q) => `<div class="mixrow"><span>${QL[q]}</span>${mix(f, q)}</div>`).join('')}</div>
  <div class="panel"><h2>Changes in holdings, ${PL[S.period]}</h2><p class="sub">A holding counts as bought or sold when its number of units goes up or down. The figures beside it are purchase cost in million BDT, which does not always follow the units. If a report leaves out units, cost decides instead, ignoring moves below ${SMALL} mn. Bonus and rights issues raise the unit count without any purchase.</p>
    <div class="four">${moved(f, a, b, 'New', 'Newly added')}${moved(f, a, b, 'Increased', 'Increased')}${moved(f, a, b, 'Decreased', 'Reduced')}${moved(f, a, b, 'Exited', 'Sold out')}</div></div>
  <div class="panel"><h2>Largest holdings</h2><p class="sub">The ${top.length} largest positions on the ${QL[H]} (${Q[H].date}), by cost. Weight is each position’s cost divided by the cost of everything held plus cash and receivables. One crore (Cr) is 10 million.</p>${seg('hold', QL.map((l, i) => [i, l]), H, 'Quarter for top holdings')}
    <div class="tw" style="margin-top:10px"><table class="holds"><thead><tr><th>Name</th><th class="n">Cost (BDT)</th><th>Weight</th>${V ? '<th class="n">Price now</th>' : ''}<th>Sector</th></tr></thead><tbody>${top.map((p, i) => `<tr data-go="${esc('stock:' + p.s)}" tabindex="0" style="--i:${i}"><td><span class="who">${mark(p.s, 1)}<b>${esc(p.s)}</b></span></td><td class="n">৳${fmt(p.cost[H] / 10, 2)} Cr</td><td><span class="weight"><b>${pct(p.cost[H] / base, 2)}</b><span><i style="width:${p.cost[H] / max * 100}%"></i></span></span></td>${V ? `<td class="n">${price(p)}</td>` : ''}<td>${badge(p.c === 'Equity' ? p.sec : p.c)}</td></tr>`).join('')}</tbody></table></div>
    <details class="more"><summary>Show all ${list.length} holdings at ${QL[H]}</summary>${table([['Investment'], ['Type'], ['Units', 1], ['Cost (mn)', 1], ['Value (mn)', 1], ['Gain', 1], ['Weight', 1], ['Source']], list.map(p => ({ go: 'stock:' + p.s, c: [named(p.s), p.c, p.u[H] == null ? '–' : fmt(p.u[H], 0), fmt(p.cost[H], 2), fmt(p.mv[H], 2), `<span class="${tone(p.mv[H] - p.cost[H])}">${spct(p.mv[H] / p.cost[H] - 1)}</span>`, pct(p.cost[H] / base), report(f, H, 'Report')] })))}</details></div>
  <div id="versus">${versus()}</div>
  <div class="panel"><p class="src"><b>Read from:</b> ${Q.map((q, i) => (INFO[f].source[i] ? `<a href="${esc(INFO[f].source[i])}" target="_blank" rel="noopener">${QL[i]} (${q.date})</a>${INFO[f].status[i] === 'read' ? '' : ' (being checked)'}` : `${QL[i]}: not found`)).join(' · ')}</p>${INFO[f].typeNote ? `<p class="src" style="margin-top:8px"><b>Fund type:</b> the manager does not state one, so this follows ${esc(INFO[f].typeNote)}.</p>` : ''}${INFO[f].notes.map((t, i) => (t ? `<p class="src" style="margin-top:8px"><b>Note on ${QL[i]}:</b> ${esc(t)}</p>` : '')).join('')}</div>`;
}
const MANAGERS = { Ekush: 'Ekush Wealth Management', IDLC: 'IDLC Asset Management', VIPB: 'VIPB Asset Management', EDGE: 'EDGE AMC', Investit: 'Investit Asset Management', UCB: 'UCB Asset Management', Shanta: 'Shanta Asset Management', LankaBangla: 'LankaBangla Asset Management', CWT: 'CWT Asset Management', ICL: 'Impress Capital (ICL)', Shahjalal: 'Shahjalal Asset Management' };
// Every list of funds is grouped by manager: the managers with most funds first, and each one's funds from A to Z.
const HOUSES = [...new Set(FUNDS.map(f => INFO[f].manager))].map(m => [MANAGERS[m] || m, FUNDS.filter(f => INFO[f].manager === m).sort((a, b) => a.localeCompare(b))]).sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
const fundOptions = (on, skip) => HOUSES.map(([house, list]) => [house, list.filter(f => f !== skip)]).filter(([, list]) => list.length).map(([house, list]) => `<optgroup label="${esc(house)}">${list.map(f => `<option${f === on ? ' selected' : ''}>${esc(f)}</option>`).join('')}</optgroup>`).join('');
function versus() {
  const others = S.vs.map(f => (f === S.fund ? '' : f)), list = [...new Set([S.fund, ...others].filter(Boolean))];
  const pick = (i, label, none) => `<label>${label} <select data-vs="${i}"><option value="">${none}</option>${fundOptions(others[i], S.fund)}</select></label>`;
  let body = '<p class="sub" style="margin:0">Pick another fund to begin.</p>';
  if (list.length > 1) {
    const shares = f => byFund[f].filter(p => p.c === 'Equity' && p.cost[L] > zero), tot = list.map(f => sum(shares(f), p => p.cost[L]));
    const w = {};
    list.forEach((f, i) => shares(f).forEach(p => { (w[p.s] || (w[p.s] = list.map(() => 0)))[i] = p.cost[L] / tot[i]; }));
    const both = Object.entries(w).filter(([, x]) => x.every(v => v > 0)).sort((x, y) => Math.min(...y[1]) - Math.min(...x[1]));
    const over = sum(both, ([, x]) => Math.min(...x)), max = Math.max(...both.flatMap(([, x]) => x), 1e-9), who = list.length === 2 ? 'both' : 'all three';
    body = `<div class="vs">${list.map((f, i) => `<div class="f${i}"><header>${mark(f, 1)}<b>${esc(f)}</b></header><p><span><b>${fmt(tot[i], 0)} mn</b>in shares, at cost</span><span><b>${shares(f).length}</b>shares held</span></p></div>`).join('')}</div>
      <div class="overlap"><b class="ring" style="--p:${(over * 100).toFixed(1)}">${pct(over, 0)}</b><div><h3>Overlap</h3><p class="sub" style="margin:4px 0 0">${both.length === 1 ? '1 share is' : both.length + ' shares are'} held by ${who}. For every share they have in common, the smaller of the weights is counted, and the total is the overlap. At 100% the share portfolios would be identical.</p></div></div>
      ${both.length ? `<h3>Shares held by ${who}</h3><p class="sub">Bars show how much of a fund’s equity money is in that share.</p>${both.map(([s, x]) => `<div class="common" data-go="${esc('stock:' + s)}" tabindex="0"><span>${named(s)}</span><div>${x.map((v, i) => `<div class="f${i}" title="${esc(list[i])}"><span><i style="width:${v / max * 100}%"></i></span><b>${pct(v)}</b></div>`).join('')}</div></div>`).join('')}` : ''}`;
  }
  return `<div class="panel"><h2>Set side by side</h2><p class="sub">Compare ${esc(S.fund)} against up to two more funds, by the shares each held at the end of ${QL[L]}.</p><div class="controls">${pick(0, 'Second fund', 'Choose a fund')}${pick(1, 'Third fund (optional)', 'None')}</div>${body}</div>`;
}

/* ---------- buying and selling ---------- */
function pie(parts, key) { // parts: {c, in, out}
  const all = sum(parts, p => p[key]), taken = key === 'out';
  const head = `<div class="pie" style="--side:var(--${taken ? 'out' : 'in'})"><h3>${taken ? 'Reduced' : 'Added'}</h3>`;
  if (all <= 0) return head + '<p class="empty">Nothing in this direction for the period.</p></div>';
  const R = 100, r = 66, at = (t, q) => [110 + q * Math.sin(t * 2 * Math.PI), 110 - q * Math.cos(t * 2 * Math.PI)].map(v => v.toFixed(2)).join(' ');
  const live = parts.filter(p => p[key] > 0), gap = live.length > 1 ? 0.0035 : 0;
  let from = 0, arcs = '';
  live.forEach(p => {
    const w = p[key] / all, a = from + Math.min(gap, w / 4), b = from + w - Math.min(gap, w / 4), text = `${p.c}\n${taken ? 'Reduced' : 'Added'}: ${fmt(p[key])} mn · ${pct(w, 0)} of the total\nNet: ${sign(p.in - p.out)} mn`, big = b - a > 0.5 ? 1 : 0;
    arcs += live.length === 1 ? `<circle class="arc" cx="110" cy="110" r="${(R + r) / 2}" fill="none" stroke="${col(p.c)}" stroke-width="${R - r}"${tip(text)}/>` : `<path fill="${col(p.c)}" d="M${at(a, R)}A${R} ${R} 0 ${big} 1 ${at(b, R)}L${at(b, r)}A${r} ${r} 0 ${big} 0 ${at(a, r)}Z"${tip(text)}/>`;
    from += w;
  });
  return `${head}<div class="pie-row"><svg viewBox="0 0 220 220" role="img" aria-label="Share of money ${taken ? 'reduced' : 'added'} by type of asset">${arcs}<text class="mid" x="110" y="112" text-anchor="middle">${fmt(all, 0)}</text><text x="110" y="132" text-anchor="middle">mn BDT</text></svg><ul>${parts.map(p => `<li class="${p[key] > 0 ? '' : 'none'}"><i class="dot" style="background:${col(p.c)}"></i>${p.c}<b>${p[key] > 0 ? fmt(p[key], 0) : '–'}</b><small>${p[key] > 0 ? pct(p[key] / all, 0) : ''}</small></li>`).join('')}</ul></div></div>`;
}
function pairs(items) { // items: {f, in, out}
  const max = Math.max(...items.flatMap(i => [i.in, i.out]), 1), raw = max / 5, p10 = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(k => k * p10).find(v => v >= raw), n = Math.ceil(max / step - 1e-9), top = n * step;
  const bar = (v, c) => `<div><i style="width:${v / top * 100}%;background:var(--${c})"></i>${fmt(v, 0)}</div>`;
  return `<div class="pairs-key"><span><i class="dot" style="background:var(--in)"></i>Added (total ${fmt(sum(items, i => i.in), 0)} mn)</span><span><i class="dot" style="background:var(--out)"></i>Reduced (total ${fmt(sum(items, i => i.out), 0)} mn)</span></div>
    <div class="pairs" style="--ticks:${n}">${items.map(i => `<div data-go="${esc('fund:' + i.f)}"${tip(`${i.f}\nAdded: ${fmt(i.in)} mn\nReduced: ${fmt(i.out)} mn\nNet: ${sign(i.in - i.out)} mn`)}><span class="name"><span>${named(i.f, short(i.f))}</span></span><div class="plot">${bar(i.in, 'in')}${bar(i.out, 'out')}</div></div>`).join('')}<div><span></span><div class="plot axis">${[...Array(n + 1).keys()].map(k => `<em style="left:${k / n * 100}%">${fmt(k * step, step % 1 ? 1 : 0)}${k === n ? ' mn' : ''}</em>`).join('')}</div></div></div>`;
}
function sectors(list) {
  const [a, b] = PERIODS[S.secP], g = {};
  list.filter(p => p.c === 'Equity').forEach(p => { const o = g[p.sec] || (g[p.sec] = { s: p.sec, in: 0, out: 0 }), d = delta(p, a, b); if (d > 0) o.in += d; else o.out -= d; });
  const all = Object.values(g).filter(x => x.in + x.out > 0).sort((x, y) => y.in + y.out - x.in - x.out);
  return `<div class="panel" id="sectors"><h2>By sector, ${PL[S.secP]}</h2>${periodSeg('secP', S.secP, 'Period for sectors')}<p class="sub" style="margin-top:12px">Equity only, sorted into the exchange’s own sectors and measured at cost in million BDT. Reductions run left, additions run right.</p>
    ${twoSided(all.filter(x => x.in >= 0.5 || x.out >= 0.5).map(x => ({ name: x.s, neg: x.out, pos: x.in, negT: fmt(x.out, 0), posT: fmt(x.in, 0), tip: `${x.s}\nAdded: ${fmt(x.in)} mn\nReduced: ${fmt(x.out)} mn\nNet: ${sign(x.in - x.out)} mn` })), 'Reduced', 'Added', true)}
    ${more(table([['Sector'], ['Added (mn)', 1], ['Reduced (mn)', 1], ['Net (mn)', 1]], all.map(x => ({ c: [esc(x.s), fmt(x.in), fmt(x.out), sign(x.in - x.out)] }))))}</div>`;
}
function agreed(list) {
  const [a, b] = PERIODS[S.agreeP], g = {};
  list.filter(p => p.c === 'Equity').forEach(p => { const x = action(p, a, b), i = /New|Incr/.test(x) ? 0 : /Exit|Decr/.test(x) ? 1 : -1; if (i >= 0) (g[p.s] || (g[p.s] = [[], []]))[i].push(short(p.f)); });
  const side = (title, i) => {
    const top = Object.entries(g).filter(([, x]) => x[i].length).sort((x, y) => y[1][i].length - x[1][i].length || x[1][1 - i].length - y[1][1 - i].length || x[0].localeCompare(y[0])).slice(0, 10);
    return `<div><h3>${title}</h3>${top.length ? top.map(([s, x]) => `<details><summary><span>${named(s)}</span><b>${plural(x[i].length, 'fund')}</b><i><i style="width:${x[i].length / top[0][1][i].length * 100}%;background:var(--${i ? 'out' : 'in'})"></i></i></summary><p>${x[i].map(esc).join(', ')}<br>${i ? 'Added' : 'Cut'} by ${x[1 - i].length} over those months.</p><button type="button" class="plain" data-go="${esc('stock:' + s)}">See this share</button></details>`).join('') : '<p class="empty">No shares moved this way.</p>'}</div>`;
  };
  return `<div class="panel" id="agreed"><h2>Where funds acted alike, ${PL[S.agreeP]}</h2>${periodSeg('agreeP', S.agreeP, 'Period for what funds agreed on')}<p class="sub" style="margin-top:12px">This counts funds, not money: a share climbs the list when many managers moved the same way. Open a row to see which ones.</p><div class="agree">${side('Added by the most funds', 0)}${side('Reduced by the most funds', 1)}</div></div>`;
}
const typeFunds = () => fundsOf(S.type), typeRows = () => { const s = new Set(typeFunds()); return POS.filter(p => s.has(p.f)); };
function activity() {
  const [a, b] = PERIODS[S.period], fl = typeFunds(), list = typeRows();
  const cls = ASSETS.map(c => ({ c, ...flowsOf(list.filter(p => p.c === c), a, b) })), tin = sum(cls, x => x.in), tout = sum(cls, x => x.out);
  const g = {};
  list.forEach(p => { const d = delta(p, a, b), o = g[p.s] || (g[p.s] = { s: p.s, c: p.c, net: 0, buy: 0, sell: 0 }); o.net += d; if (byCost(p, a, b) !== 'Little change') { if (d > 0) o.buy++; else if (d < 0) o.sell++; } });
  const rank = dir => Object.values(g).filter(x => x.net * dir > 0.005).sort((x, y) => (y.net - x.net) * dir).slice(0, 10);
  return `<div class="head"><h1>Fund activity</h1><p class="lede">Compare two quarterly reports from the same fund and the differences show what its manager did. Here those differences are added together across funds.</p></div>
  <div class="controls" style="margin-bottom:10px">${typeSeg()}</div><div class="controls">${periodSeg('period', S.period, 'Period')}<span class="sub" style="margin:0">Comparing quarter-end holdings: ${PL[S.period]}</span></div>
  <div class="note"><b>How to read this:</b> funds do not publish their trades, so everything here is worked out from two snapshots three months apart, in million BDT at purchase cost. Not every change is a trade. A treasury bill may simply have matured, and a bonus issue adds shares nobody bought.</div>
  <div class="warn" role="note">${ic('triangle-alert')}<b>All amounts are purchase cost. They are not the proceeds of a sale.</b></div>
  <div class="stats three">${stat(fmt(tin, 0) + ' mn', 'added to new or existing holdings', '', 'color:var(--in)')}${stat(fmt(tout, 0) + ' mn', 'reduced or sold out, at cost', '', 'color:var(--out)')}${stat(sign(tin - tout, 0) + ' mn', `net movement across ${S.type === 'all' ? `all ${fl.length} funds` : `the ${fl.length} ${typeName(S.type)} funds`}`)}</div>
  <div class="panel"><h2>By type of asset</h2><p class="sub">Additions and reductions at cost, in million BDT, for each kind of asset.</p><div class="pies">${pie(cls, 'in')}${pie(cls, 'out')}</div>
    ${more(table([['Asset type'], ['Added (mn)', 1], ['Reduced (mn)', 1], ['Net (mn)', 1]], cls.map(x => ({ c: [x.c, fmt(x.in), fmt(x.out), sign(x.in - x.out)] }))))}</div>
  ${market()}${sectors(list)}
  <div class="panel"><h2>By fund</h2><p class="sub">Additions and reductions for each manager’s fund, at cost in million BDT.</p>${pairs(fl.map(f => ({ f, ...flowsOf(byFund[f], a, b) })).sort((x, y) => y.in - y.out - x.in + x.out))}</div>
  ${agreed(list)}
  <div class="two"><div class="panel"><h2>Largest net additions</h2><p class="sub">Additions minus reductions over the chosen funds, for every kind of asset.</p>${table([['Investment'], ['Type'], ['Net added (mn)', 1], ['Funds buying', 1]], rank(1).map(x => ({ go: 'stock:' + x.s, c: [named(x.s), x.c, `<span class="up">${sign(x.net)}</span>`, x.buy] })))}</div>
  <div class="panel"><h2>Largest net reductions</h2><p class="sub">Matured bonds and bills appear here as well as sales.</p>${table([['Investment'], ['Type'], ['Net removed (mn)', 1], ['Funds selling', 1]], rank(-1).map(x => ({ go: 'stock:' + x.s, c: [named(x.s), x.c, `<span class="down">${sign(x.net)}</span>`, x.sell] })))}</div></div>`;
}

/* ---------- the market ---------- */
const X = D.dsex; // {months:[{label, year, close, date, final, quarter}], bands:[{label, months}], atQuarter:[close], latest}
// How far the DSEX moved between two reports, or null when it is not known for one of them.
const indexMove = (a, b) => (X.atQuarter[a] && X.atQuarter[b] ? X.atQuarter[b] / X.atQuarter[a] - 1 : null);
const MON = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' '), dayLabel = d => `${+d.slice(8)} ${MON[+d.slice(5, 7) - 1]}`;
const dayName = q => q.date.replace(/ \d{4}$/, '');
function market() {
  const days = X.days, last = V && V.dsex.value ? V.dsex.value : days[days.length - 1][1], hi = days.reduce((a, b) => (b[1] > a[1] ? b : a)), lo = days.reduce((a, b) => (b[1] < a[1] ? b : a)), ch = indexMove(0, L), known = X.months.filter(m => m.close);
  return `<div class="panel"><h2>DSEX over the same period, ${YEARS}</h2><p class="sub">Dhaka’s benchmark share index at its close ${X.monthly ? 'at the end of each month' : 'on every trading day'}. Rings mark the days the fund reports describe: ${Q.map((q, i) => `${QL[i]} on ${dayName(q)}`).join(', ')}.</p>
  <div class="dx-key"><span><i></i>${X.monthly ? 'Month-end' : 'Daily'} close</span><span><i class="ring2"></i>Fund reporting date (quarter-end)</span></div><div class="chart" id="dsex"></div>
  <div class="dx-stats"><div><b>${fmt(last, 2)}</b><small>Latest (${V ? V.label : X.latest})</small></div><div><b>${fmt(hi[1], 2)}</b><small>Highest ${X.monthly ? 'month-end ' : ''}close, ${dayLabel(hi[0])}</small></div><div><b>${fmt(lo[1], 2)}</b><small>Lowest ${X.monthly ? 'month-end ' : ''}close, ${dayLabel(lo[0])}</small></div>${ch === null ? '' : `<div><b class="${tone(ch)}">${spct(ch)}</b><small>Change from ${dayName(Q[0])} to ${dayName(Q[L])}</small></div>`}</div>
  ${more(table([['Month'], ['Close', 1], ['Change', 1]], known.map((m, i) => ({ c: [`${m.label} ${m.year}${m.final ? '' : ' (so far)'}`, fmt(m.close, 2), i ? `<span class="${tone(m.close - known[i - 1].close)}">${spct(m.close / known[i - 1].close - 1)}</span>` : '–'] }))))}
  <h3 class="dx-h">Fund activity against the index</h3>${typeSeg()}<div id="flows" aria-live="polite">${flows()}</div>
  <p class="fine">The two lines of evidence sit next to each other; neither explains the other. A purchase reversed within the quarter leaves no trace, and managers sometimes trade only because unit holders came or went. A net change below 2% of the opening equity is described as roughly unchanged. None of this is a suggestion to follow any fund.</p></div>`;
}
const shareFlow = (fl, a, b) => { let buy = 0, sell = 0; fl.forEach(f => byFund[f].forEach(p => { if (p.c !== 'Equity' || byCost(p, a, b) === 'Little change') return; const d = delta(p, a, b); if (d > 0) buy += d; else sell -= d; })); return { buy, sell, net: buy - sell }; };
function flows() {
  const pool = typeFunds(), fl = pool.filter(f => !S.off.has(f)), n = fl.length, one = n === 1;
  const picker = `<div class="picker"><p><span>Include or leave out a fund · <b>${n} of ${pool.length}</b> selected</span><button type="button" data-all="1"${n === pool.length ? ' disabled' : ''}>Select all</button><button type="button" data-all="0"${n ? '' : ' disabled'}>Clear all</button></p>${pool.map(f => `<button type="button" data-chip="${esc(f)}" aria-pressed="${!S.off.has(f)}">${esc(short(f))}</button>`).join('')}</div>`;
  if (!n) return picker + '<p class="empty">Include at least one fund.</p>';
  const weight = q => { const t = sum(fl, f => costOf(f, q)); return t ? Math.round(sum(fl, f => costOf(f, q, 'Equity')) / t * 100) : 0; };
  const cards = PERIODS.map(([a, b], i) => {
    const { buy, sell, net } = shareFlow(fl, a, b), start = sum(fl, f => costOf(f, a, 'Equity')), rel = start ? net / start : 0, flat = Math.abs(rel) < 0.02, ch = indexMove(a, b), w0 = weight(a), w1 = weight(b), it = one ? 'it' : 'they';
    const moves = fl.map(f => costOf(f, b, 'Equity') - costOf(f, a, 'Equity')), add = moves.filter(d => d >= SMALL), cut = moves.filter(d => d <= -SMALL);
    return `<div class="flow"><h4>${PL[i]} (${dayName(Q[a])} to ${dayName(Q[b])})</h4><div class="verdict ${flat ? '' : tone(net)}">${flat ? 'Roughly unchanged: additions and reductions balanced out' : net > 0 ? `Net buyer${one ? '' : 's'}, at cost: bought more than ${it} sold` : `Net seller${one ? '' : 's'}, at cost: sold more than ${it} bought`}<small>Net ${sign(net, 0)} mn at cost (${spct(rel)} of starting share holdings)</small></div>
      <p>${ch === null ? 'The DSEX is not available for this period.' : `DSEX <b>${fmt(X.atQuarter[a], 0)} → ${fmt(X.atQuarter[b], 0)}</b> <b class="${tone(ch)}">(${spct(ch)})</b>`}</p>
      <div class="flowbar"><i style="width:${buy + sell ? buy / (buy + sell) * 100 : 50}%;background:var(--in)"></i><i style="flex:1;background:var(--out)"></i></div><div class="ends"><span>Bought ${fmt(buy, 0)} mn</span><span>Sold (at cost) ${fmt(sell, 0)} mn</span></div>
      <p class="share">${w0}% → ${w1}%<small>Shares as % of invested</small></p><p>${w1 > w0 ? 'Equity gained weight. ' : w1 < w0 ? 'Equity lost weight. ' : ''}The weighting can shift without any trading in shares.</p>
      <ul><li>Bought (new + more)<b>${fmt(buy, 0)} mn</b></li><li>Sold, at cost (less + exited)<b>${fmt(sell, 0)} mn</b></li><li>Net, at cost<b class="${flat ? '' : tone(net)}">${sign(net, 0)} mn</b></li><li>Funds adding shares<b>${add.length} of ${n} (${sign(sum(add), 0)} mn)</b></li><li>Funds cutting shares<b>${cut.length} of ${n} (${sign(sum(cut), 0)} mn)</b></li></ul></div>`;
  }).join('');
  const who = one ? `${esc(short(fl[0]))} only` : n < pool.length ? `${n} selected funds added together` : `${S.type === 'all' ? `All ${n}` : `The ${n} ${typeName(S.type)}`} funds added together`;
  return `${picker}<p class="sub" style="margin:10px 0 0">${who}, counting equity at purchase cost. Cash is not part of the amount invested.</p><div class="warn" role="note">${ic('triangle-alert')}<span><b>Sales are counted at what the shares originally cost.</b> The money actually received was different, so treat small net figures with care.</span></div><div class="flows">${cards}</div>${gist(fl, one)}`;
}
function gist(fl, one) {
  const steps = PERIODS.filter(([a, b]) => b === a + 1).map(([a, b]) => { const net = shareFlow(fl, a, b).net, start = sum(fl, f => costOf(f, a, 'Equity')); return { a, b, net, ch: indexMove(a, b), flat: !start || Math.abs(net / start) < 0.02 }; });
  const subject = one ? 'The fund' : 'Funds', same = steps.every(s => !s.flat && s.ch !== null && s.net > 0 === s.ch > 0), opposite = steps.every(s => !s.flat && s.ch !== null && s.net > 0 !== s.ch > 0), span = steps.length === 2 ? 'both quarters' : steps.length === 1 ? 'this quarter' : 'every quarter';
  const line = s => {
    let t = `<b>${dayName(Q[s.a])} to ${dayName(Q[s.b])}:</b> ${s.ch === null ? '' : `the DSEX ${s.ch >= 0 ? 'rose' : 'fell'} ${pct(Math.abs(s.ch))} and `}${one ? esc(short(fl[0])) : 'these funds'} ${s.flat ? `bought about as much as ${one ? 'it' : 'they'} sold.` : `${s.net > 0 ? 'bought' : 'sold'} a net ${fmt(Math.abs(s.net), 0)} mn of shares, at cost.`}`;
    if (!s.flat && fl.length > 3) {
      const dir = Math.sign(s.net), rank = fl.map(f => ({ f, n: shareFlow([f], s.a, s.b).net * dir })).sort((x, y) => y.n - x.n), need = Math.abs(s.net);
      const k = rank[0].n >= need ? 1 : rank[0].n + rank[1].n >= need ? 2 : rank[0].n >= need / 2 ? 1 : rank[0].n + rank[1].n >= need / 2 ? 2 : 0, got = sum(rank.slice(0, k), x => x.n);
      if (k) t += ` ${rank.slice(0, k).map(x => esc(short(x.f))).join(' and ')} ${got > need + 0.5 ? `outweighed everyone else in this ${dir > 0 ? 'buying' : 'selling'}. The other ${fl.length - k} funds were net ${dir > 0 ? 'sellers' : 'buyers'}.` : `made up most of this ${dir > 0 ? 'buying' : 'selling'}.`}`;
    }
    return `<li>${t}</li>`;
  };
  return `<div class="gist"><h4>${opposite ? `${subject} and the index went opposite ways in ${span}` : same ? `${subject} and the index went the same way in ${span}` : `No clear pattern between ${one ? 'the fund' : 'the funds'} and the market`}</h4><ul>${steps.map(line).join('')}</ul><p>So few quarters cannot establish a pattern, and the reports give neither dates nor reasons.</p></div>`;
}
// One line chart for both the index's year and its day: crosshair, tooltip and arrow keys.
function linePlot(host, pts, o) { // pts: [{t: 0..1, v, tip}], o: {h, color, ticks, marks, bands, labels, base}
  if (!host || pts.length < 2) return;
  const W = Math.max(260, host.clientWidth), H = o.h, l = o.ticks ? 46 : 0, r = o.ticks ? 12 : 6, t = o.bands ? 26 : 12, b = 24, vs = pts.map(p => p.v).concat(o.base || [], (o.second || []).map(p => p.v)), gap = o.step || 200;
  let lo = Math.min(...vs), hi = Math.max(...vs);
  if (o.ticks) { lo = Math.floor((lo - gap * 0.15) / gap) * gap; hi = Math.ceil((hi + gap * 0.15) / gap) * gap; } else { const pad = (hi - lo) * 0.12 || 1; lo -= pad; hi += pad; }
  const x = p => l + (W - l - r) * p, y = v => t + (H - t - b) * (1 - (v - lo) / (hi - lo)), base = H - b, id = 'g' + host.id;
  let s = `<defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${o.color}" stop-opacity=".10"/><stop offset="1" stop-color="${o.color}" stop-opacity=".10"/></linearGradient></defs>`;
  (o.bands || []).forEach((k, i) => { s += `${i ? `<line x1="${x(k.from)}" x2="${x(k.from)}" y1="${t}" y2="${base}" stroke="var(--grid)"/>` : ''}<text x="${x((k.from + k.to) / 2)}" y="12" text-anchor="middle" style="font-weight:600">${k.label}</text>`; });
  if (o.ticks) for (let v = lo; v <= hi; v += gap) s += `<line x1="${l}" x2="${W - r}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${l - 8}" y="${y(v) + 4}" text-anchor="end">${fmt(v, 0)}</text>`;
  (o.labels || []).forEach(k => { s += `<text x="${x(k.t)}" y="${H - 6}" text-anchor="${k.anchor || 'middle'}">${k.text}</text>`; });
  if (o.base) s += `<line x1="${l}" x2="${W - r}" y1="${y(o.base)}" y2="${y(o.base)}" stroke="currentColor" stroke-opacity=".45" stroke-width="1.5" stroke-dasharray="6 4"/>`;
  if (o.second && o.second.length > 1) s += `<path d="${o.second.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`).join('')}" fill="none" stroke="var(--axis)" stroke-width="2" stroke-linejoin="round"/>`;
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`).join(''), end = pts[pts.length - 1];
  s += `<path d="${line}L${x(end.t)} ${base}L${x(pts[0].t)} ${base}Z" fill="url(#${id})"/><path d="${line}" fill="none" stroke="${o.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  (o.marks || []).forEach(m => { s += `<circle cx="${x(m.t)}" cy="${y(m.v)}" r="8.5" fill="none" stroke="${o.color}" stroke-width="2"/><circle cx="${x(m.t)}" cy="${y(m.v)}" r="4" fill="${o.color}"/>`; });
  s += `<circle cx="${x(end.t)}" cy="${y(end.v)}" r="4.5" fill="${o.color}" stroke="${o.ring || 'var(--card)'}" stroke-width="2"/><g class="cross"><line y1="${t}" y2="${base}" stroke="currentColor" stroke-opacity=".5"/><circle r="5" fill="${o.color}" stroke="${o.ring || 'var(--card)'}" stroke-width="2"/></g>`;
  host.innerHTML = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" tabindex="0" aria-label="${esc(o.aria)}">${s}</svg>`;
  const svg = $('svg', host), cross = $('.cross', host);
  let at = pts.length - 1;
  const point = i => {
    at = Math.max(0, Math.min(pts.length - 1, i));
    const p = pts[at], k = svg.getBoundingClientRect(), px = x(p.t), py = y(p.v);
    $('line', cross).setAttribute('x1', px); $('line', cross).setAttribute('x2', px); $('circle', cross).setAttribute('cx', px); $('circle', cross).setAttribute('cy', py);
    host.classList.add('hover'); say(p.tip, k.left + px * k.width / W, k.top + py * k.height / H);
  };
  svg.onpointermove = e => { const k = svg.getBoundingClientRect(), g = ((e.clientX - k.left) * W / k.width - l) / (W - l - r); let i = 0; while (i < pts.length - 1 && Math.abs(pts[i + 1].t - g) <= Math.abs(pts[i].t - g)) i++; point(i); };
  svg.onkeydown = e => { const d = { ArrowLeft: -1, ArrowRight: 1, PageUp: -20, PageDown: 20 }[e.key]; if (d) { e.preventDefault(); point(at + d); } };
  svg.onpointerleave = svg.onblur = () => { host.classList.remove('hover'); hush(); };
}
function drawIndex() {
  const time = d => Date.parse(d + 'T00:00Z'), M = X.months, first = Date.UTC(M[0].year, MON.indexOf(M[0].label), 1), end = M[M.length - 1], stop = Date.UTC(end.year, MON.indexOf(end.label) + 1, 1), frac = ms => (ms - first) / (stop - first);
  const days = X.days, monthAt = i => frac(Date.UTC(M[0].year, MON.indexOf(M[0].label) + i, 1)), narrow = ($('#dsex') || {}).clientWidth < 560;
  const pts = days.map(([d, v], i) => ({ d, t: frac(time(d)), v, tip: `${dayLabel(d)} ${d.slice(0, 4)}\nDSEX ${fmt(v, 2)}${i ? `\n${spct(v / days[i - 1][1] - 1, 2)} ${X.monthly ? 'since the month before' : 'on the day'}` : ''}` }));
  const marks = Q.filter((_, i) => X.atQuarter[i]).map((q, i) => { const p = pts.filter(k => k.d <= q.key).pop(); p.tip += `\nFunds report their ${QL[i]} holdings`; return p; });
  let m = 0;
  const bands = X.bands.map(k => { const from = monthAt(m); m += k.months; return { label: narrow ? k.label.replace(' (pending)', '*') : k.label, from, to: monthAt(m) }; });
  linePlot($('#dsex'), pts, { h: innerWidth < 640 ? 270 : 360, color: 'var(--index)', ticks: true, marks, bands, labels: M.map((k, i) => ({ t: (monthAt(i) + monthAt(i + 1)) / 2, text: narrow ? k.label[0] : k.label })), aria: `DSEX ${X.monthly ? 'month-end' : 'daily'} closing value. ${marks.map((p, i) => `${QL[i]}: ${fmt(p.v, 0)}`).join(', ')}. Use the arrow keys to read each day.` });
}
function drawToday() {
  if (!V || !$('#today') || V.dsex.minutes.length < 2) return;
  const mins = t => +t.slice(0, 2) * 60 + +t.slice(3), from = 600, to = Math.max(870, mins(V.dsex.minutes[V.dsex.minutes.length - 1][0])), prev = V.dsex.value - V.dsex.change, clock = t => { const h = +t.slice(0, 2); return `${h > 12 ? h - 12 : h}:${t.slice(3)} ${h > 11 ? 'PM' : 'AM'}`; };
  linePlot($('#today'), V.dsex.minutes.map(([t, v]) => ({ t: (mins(t) - from) / (to - from), v, tip: `${clock(t)}\nDSEX ${fmt(v, 2)}\n${spct(v / prev - 1, 2)} on the day` })), { h: innerWidth < 820 ? 180 : 236, color: `var(--${V.dsex.change >= 0 ? 'up' : 'down'})`, base: prev, labels: [{ t: 0, text: '10 AM', anchor: 'start' }, { t: (720 - from) / (to - from), text: '12 PM' }, { t: 1, text: to > 870 ? 'Close' : '2:30 PM', anchor: 'end' }], aria: `DSEX today, minute by minute, now ${fmt(V.dsex.value, 2)}. The dashed line is yesterday’s close.` });
}

/* ---------- look up ---------- */
const SECS = Object.values(POS.reduce((g, p) => { const o = g[p.s] || (g[p.s] = { s: p.s, c: p.c, sec: p.sec, code: p.code, n: Q.map(() => 0), rows: [] }); o.rows.push(p); p.cost.forEach((c, q) => { if (c > zero) o.n[q]++; }); return g; }, {}));
const filtering = () => ['type', 'sector', 'fund', 'chg'].some(k => S.f[k]);
function matches() {
  const q = S.q.trim().toLowerCase(), F = S.f;
  const list = SECS.map(x => { const r = x.rows.filter(p => !F.fund || p.f === F.fund), c0 = sum(r, p => p.cost[0]), c1 = sum(r, p => p.cost[L]); return { ...x, c0, c1, net: c1 - c0, any: r.length }; })
    .filter(x => x.any && (!q || x.s.toLowerCase().includes(q) || x.c.toLowerCase().includes(q)) && (!F.type || x.c === F.type) && (!F.sector || (x.c === 'Equity' && x.sec === F.sector))
      && (!F.chg || { up: x.net >= SMALL, down: x.net <= -SMALL, new: x.c0 <= zero && x.c1 > zero, exit: x.c0 > zero && x.c1 <= zero }[F.chg]));
  const by = { held: (a, b) => b.n[L] - a.n[L] || b.n[0] - a.n[0], value: (a, b) => b.c1 - a.c1, up: (a, b) => b.net - a.net, down: (a, b) => a.net - b.net, az: () => 0 }[F.sort];
  return list.sort((a, b) => by(a, b) || a.s.localeCompare(b.s));
}
function stocks() {
  const list = matches(), shown = list.slice(0, S.q.trim() || filtering() ? 200 : 40);
  if (!shown.some(x => x.s === S.pick)) S.pick = shown.length ? shown[0].s : null;
  const sel = (k, label, opts) => `<label>${label}<select data-filter="${k}">${opts.map(([v, t]) => `<option value="${esc(v)}"${S.f[k] === v ? ' selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`;
  return `<div class="head"><h1>Stock search</h1><p class="lede">Type a company, bond or bill to find every fund that has held it, how much, and what changed.</p></div>
  <div class="look"><div class="panel"><label for="find"><b>Search</b></label><input id="find" type="search" placeholder="Try brac, square, T-Bond, bank…" value="${esc(S.q)}" autocomplete="off">
    <div class="filters">${sel('type', 'Asset type', [['', 'All types'], ...ASSETS.filter(c => SECS.some(x => x.c === c)).map(c => [c, c])])}${sel('sector', 'Sector (shares only)', [['', 'All sectors'], ...[...new Set(SECS.filter(x => x.c === 'Equity').map(x => x.sec))].sort().map(c => [c, c])])}<label>Held by fund<select data-filter="fund"><option value="">All funds</option>${fundOptions(S.f.fund)}</select></label>${sel('chg', `Change ${FULL}`, [['', 'Any change'], ['up', 'Increased'], ['down', 'Reduced'], ['new', `New since ${QL[0]}`], ['exit', 'Fully exited']])}${sel('sort', 'Sort by', [['held', 'Held by most funds'], ['value', `Largest cost at ${QL[L]}`], ['up', 'Largest increase'], ['down', 'Largest reduction'], ['az', 'Alphabetical']])}</div>
    ${filtering() ? '<button type="button" class="plain" data-clear="1">Clear filters</button>' : ''}<p class="sub" style="margin:8px 0 0">${S.q.trim() || filtering() ? `${list.length} match${list.length === 1 ? '' : 'es'}` : `Showing ${shown.length} of ${list.length}`}</p>
    <div class="found">${shown.map(x => `<button type="button" data-stock="${esc(x.s)}" aria-pressed="${x.s === S.pick}"><span>${named(x.s)}</span><small>${plural(x.n[L], 'fund')}</small></button>`).join('') || '<p class="empty">No match. Check the spelling or remove a filter.</p>'}</div></div><div id="detail">${detail()}</div></div>`;
}
function detail() {
  const x = SECS.find(s => s.s === S.pick);
  if (!x) return '';
  const rows = [...x.rows].sort((a, b) => b.cost[L] - a.cost[L]), [a, b] = PERIODS[S.actP], anyUnits = rows.some(p => p.u.some(u => u != null));
  const share = (p, q) => (portfolio(p.f, q) ? p.mv[q] / portfolio(p.f, q) * 100 : 0), dShare = sum(rows, p => share(p, L) - share(p, 0)), dUnits = sum(rows, p => (p.u[L] || 0) - (p.u[0] || 0)), dCost = sum(rows, p => delta(p, 0, L));
  const tint = (v, before, text) => (v == null || before == null || v === before ? text : `<span class="${v > before ? 'up' : 'down'}">${text}</span>`), r1 = v => Math.round(v * 10) / 10;
  const notes = [];
  if (rows.some(p => INFO[p.f].manager === 'ICL')) notes.push('Impress Capital prints units in millions to two decimal places, which rounds them to 10,000. Its smallest positions appear as 0.00 and are shown here with a dash and compared by cost.');
  if (rows.some(p => INFO[p.f].manager === 'UCB' && p.u.some((u, q) => u == null && p.cost[q] > zero))) notes.push('UCB leaves out units for bonds and sukuk, so those are compared by cost.');
  const q = V && x.code && V.prices[x.code], worth = sum(rows, nowValue);
  return `<div class="panel"><div class="title" style="margin-bottom:14px">${mark(x.s, 1)}<div><h2 style="font-size:26px">${esc(x.s)}</h2><p>${[x.c === 'Equity' ? x.sec : x.c, x.code && `DSE code ${x.code}`].filter(Boolean).map(esc).join(', ')}</p></div></div>
    ${q ? `<div class="now"><b>৳${fmt(q[0], 2)}</b>${pill(q[0] / q[1] - 1)}<small>${V.label}. Funds’ reported holdings are worth about ${fmt(worth, 0)} mn at this price.</small></div>` : ''}
    <div class="trio"><div><b>${x.n.join(' → ')}</b><small>funds holding it at ${QL.join(' → ')}</small></div><div><b class="${Math.abs(dShare) < 0.005 ? '' : tone(dShare)}">${sign(dShare, 2)} pp</b><small>change in share of fund’s portfolio, ${FULL}</small></div>${anyUnits && ['Equity', 'Mutual Fund', 'Preference Share'].includes(x.c) ? `<div><b class="${tone(dUnits)}">${sign(dUnits, 0)}</b><small>net change in share units, ${FULL}</small></div>` : ''}<div><b class="${tone(dCost)}">${sign(dCost)} mn</b><small>net change in cost, ${FULL}</small></div></div>
    ${table([['Fund'], ...QL.map(q => ['Units ' + q, 1]), ...QL.map(q => ['Cost ' + q, 1]), [`<select data-pick="actP" aria-label="Period for the Action column">${PL.map((l, i) => `<option value="${i}"${i === S.actP ? ' selected' : ''}>Action ${l}</option>`).join('')}</select>`], ['Reports']],
      rows.map(p => ({ go: 'fund:' + p.f, c: [named(p.f), ...Q.map((_, q) => tint(q ? unitsAt(p, q) : null, q ? unitsAt(p, q - 1) : null, p.u[q] == null ? '–' : fmt(p.u[q], 0))), ...Q.map((_, q) => tint(q ? r1(p.cost[q]) : null, q ? r1(p.cost[q - 1]) : null, fmt(p.cost[q]))), p.cost[a] <= zero && p.cost[b] <= zero ? '–' : chip(action(p, a, b)), Q.map((_, q) => (p.cost[q] > zero || p.u[q] ? report(p.f, q, QL[q]) : '')).filter(Boolean).join(' ')] })), 'dense')}
    <p class="sub" style="margin:10px 0 0">Cost is in million BDT. Figures turn green when they rise from the previous quarter and red when they fall. A dash means nothing was held, or the report gives no units. The action compares units when both reports state them, and cost when they do not. The links open the reports the figures were read from.</p>
    <p class="sub" style="margin:8px 0 0"><b>Change in share of fund’s portfolio</b> is how much this holding’s part of each fund moved from ${QL[0]} to ${QL[L]}, in percentage points (pp), added up across funds. A rising price lifts it even if nothing was bought.</p>${notes.map(t => `<p class="sub" style="margin:8px 0 0"><b>Note:</b> ${t}</p>`).join('')}</div>`;
}

/* ---------- learn and about ---------- */
function learn() {
  const card = (t, name, level, risk, what, how, best, label = 'How it makes money') => `<article><header><h4>${name}</h4>${fundsOf(t).length ? `<span>${plural(fundsOf(t).length, 'fund')} on this site</span>` : ''}</header><p>${what}</p><div class="risk">${level ? `<span aria-hidden="true">${[1, 2, 3].map(i => `<i class="${i <= level ? 'on' : ''}"></i>`).join('')}</span>` : ''}<span>${risk}</span></div><dl><dt>${label}</dt><dd>${how}</dd><dt>Often suits</dt><dd>${best}</dd></dl></article>`;
  const asset = (c, name, text) => `<dt><i class="dot" style="background:${col(c)}"></i>${name}</dt><dd>${text}</dd>`;
  return `<div class="head"><h1>Guide</h1><p class="lede">A short introduction to the funds and assets on this site, and an account of how its figures are produced and checked.</p></div><div class="learn">
  <div class="panel full"><h3>Types of funds</h3><p>The labels below describe a fund’s aim. What it really owns can differ, and its page here shows that. Six funds have no type in their name or on their manager’s website; those follow independent comparison sites, and their pages say so.</p><div class="types">
    ${card('income', 'Fixed income fund', 1, '<b>Low to moderate risk.</b> Returns are usually steadier, but not guaranteed.', 'Puts most of its money into debt rather than shares: treasury bonds and bills, company bonds and fixed deposits.', 'Mainly from regular interest paid by the government, companies or banks that borrowed the money.', 'Cautious savers who want to protect their money and earn a regular income.')}
    ${card('balanced', 'Balanced fund', 2, '<b>Moderate risk and return.</b> The bonds soften a market fall.', 'Holds shares and fixed income together, often around a target split such as 60/40 or 50/50.', 'Growth from shares plus steady interest from bonds, topping up whichever side has fallen behind.', 'People who want one spread-out fund between safety and growth.')}
    ${card('growth', 'Growth fund', 3, '<b>High risk, high possible return.</b> Values can swing sharply when the market falls.', 'Buys mainly shares of companies expected to grow faster than the overall market.', 'Mostly from share prices rising over time, since such companies tend to reinvest profits rather than pay large dividends.', 'People investing for five years or more who can sit through ups and downs.')}
    ${card('shariah', 'Shariah fund', 0, '<b>Risk depends on what it holds.</b> Share-heavy funds behave like growth funds, sukuk-heavy ones like fixed income.', 'Run under Islamic finance principles. This is a screening rule rather than an asset type, so it can be growth, balanced or income.', 'It avoids businesses such as alcohol, gambling, tobacco and interest-based banking, and companies with too much debt. Small amounts of non-compliant income are given to charity.', 'People who want managed investing that follows Islamic guidelines.', 'How it works')}</div>
    <dl><dt>Open-end and closed-end</dt><dd>With an <b>open-end</b> fund you deal with the manager, who issues and redeems units at a price based on net asset value. A <b>closed-end</b> fund issues its units once; after that they change hands on the exchange, often above or below net asset value.</dd></dl></div>
  <div class="panel"><h3>Types of assets</h3><dl>${asset('Equity', 'Equity', 'Shares of companies. The fund owns a small part of each one. These usually move the most in price.')}${asset('Govt Securities', 'Government securities', 'Treasury bonds, treasury bills and government sukuk. The government borrows from the fund and pays it back with a return.')}${asset('Corporate Bond', 'Corporate bonds', 'The same idea, with a company or bank as the borrower.')}${asset('Term Deposit', 'Term deposits', 'Money placed with a bank for a fixed period.')}${asset('Mutual Fund', 'Mutual funds', 'Some funds hold units of other funds.')}${asset('Preference Share', 'Preference shares', 'Shares that pay a set dividend before ordinary shareholders are paid.')}${asset('Cash', 'Cash', 'Money at the bank, ready to invest or to pay investors who leave.')}${asset(OWED, 'Receivables', 'Money owed to the fund, such as dividends or the proceeds of a sale not yet received, and advances it has paid. Shown for the managers whose reports count it in the fund’s total.')}</dl></div>
  <div class="panel"><h3>About this site</h3><p>Bangladesh Fund Monitor follows where ${N} Bangladeshi mutual funds put their money, and how that changes from one quarter to the next. It is built for everyday investors and students.</p><p>It runs by itself. A scheduled job checks each fund manager’s website for new reports, reads them, checks every total and rebuilds these pages.${V ? ' Share prices and the DSEX are refreshed through each trading day, usually with a delay of some minutes.' : ''}</p><p>Use it to learn and to look things up, not as advice on what to buy.</p></div>
  <div class="panel"><h3>Where the numbers come from</h3><dl><dt>Fund holdings</dt><dd>Quarterly portfolio statements published by the managers of these ${N} funds, as at ${Q.map(q => q.date).join(', ')}. Every fund’s page links to its original reports.</dd><dt>Amounts</dt><dd>Million BDT (mn). Activity is the difference in cost between two reports. Moves smaller than ${SMALL} mn are ignored where only cost is available.</dd><dt>Unit prices and returns</dt><dd>Net asset value per unit as each manager publishes it. Returns count dividends as reinvested on the day the price fell for them. They come from the manager’s own running figure where there is one, and otherwise from its dividend notices and accounts. If a price falls sharply and no known dividend explains it, the returns that cover that day are held back. Past returns say nothing certain about future ones.</dd><dt>Term deposits</dt><dd>Shown the way each fund’s own report counts them in its total: some managers use the amount deposited, others add the interest.</dd><dt>Market index, closing prices and sectors</dt><dd>The Dhaka Stock Exchange’s own market archive and sector lists. The index here runs to ${X.latest}. That archive covers two years, so older index closes, used only to compare returns, are the weekly ones LankaBangla prints beside its unit prices. They equal the exchange’s on every day the two share.</dd>${V ? `<dt>“Estimated now” figures</dt><dd>Reported holdings at the latest DSE price. Bonds, deposits, unlisted funds, cash and receivables stay at their reported value. Trades, bonus shares and dividends since the report are not known, so treat it as a guide.</dd>` : ''}</dl></div>
  <div class="panel"><h3>What is not covered</h3><p>Fees and charges are not collected, and no report reveals when a trade took place.</p><p>Choosing a fund needs that information too, so read the manager’s own documents before deciding.</p></div>
  <div class="panel full"><h3>Report check</h3><p>What the last update found for each fund. “Read” means the report was found and read, its rows and the whole fund added up to the totals printed in it, and each share’s value agreed with the official DSE closing price that day. Exceptions are noted on the fund’s page. ICL’s funds round their units, so theirs are checked against the totals only. A report waits here until every check can be made.</p>${table([['Fund'], ['Manager'], ...QL.map(q => [q])], D.funds.map(f => ({ c: [named(f.name), esc(f.manager), ...Q.map((_, q) => { const t = f.status[q] === 'read' ? '<span class="ok">Read</span>' : f.status[q] === 'check' ? '<span class="wait">Held for checking</span>' : '<span class="wait">Not found yet</span>'; return f.source[q] ? `<a href="${esc(f.source[q])}" target="_blank" rel="noopener">${t}</a>` : t; })] })))}</div></div>`;
}

/* ---------- pages and clicks ---------- */
const NAV = { overview: ['Home', 'house'], funds: ['Funds', 'briefcase-business'], activity: ['Activity', 'arrow-left-right'], stocks: ['Search', 'search'], learn: ['Guide', 'book-open'] };
const PAGES = { overview: ['Overview', overview], funds: ['Funds', funds], activity: ['Fund Activity', activity], stocks: ['Stock Search', stocks], learn: ['Guide', learn] };
let page = 'overview';
function show(next, keep) {
  page = PAGES[next] ? next : 'overview';
  $('#nav').innerHTML = Object.entries(PAGES).map(([k, [l]]) => `<button type="button" data-page="${k}"${k === page ? ' aria-current="page"' : ''}>${ic(NAV[k][1])}<span>${esc(l)}</span><small>${NAV[k][0]}</small></button>`).join('');
  const y = scrollY, el = document.createElement('section');
  el.innerHTML = PAGES[page][1]();
  main.replaceChildren(el);
  document.title = `${page === 'overview' ? '' : PAGES[page][0] + ' · '}Bangladesh Fund Monitor`;
  charts();
  if (keep) scrollTo({ top: y, behavior: 'instant' }); else { scrollTo({ top: 0, behavior: 'instant' }); }
  if (location.hash.slice(1) !== page) history.pushState(null, '', '#' + page);
}
const charts = () => { drawToday(); drawIndex(); drawGrowth(); };
let width = innerWidth;
addEventListener('resize', () => { if (innerWidth !== width) { width = innerWidth; charts(); } });
const refocus = sel => { const el = $(sel); if (el) el.focus({ preventScroll: true }); };
const swap = (id, html) => { $(id).outerHTML = html; };
function open(target) {
  const i = target.indexOf(':'), kind = target.slice(0, i), name = target.slice(i + 1);
  if (kind === 'fund') { S.fund = name; show('funds'); }
  else { S.q = ''; S.f = { type: '', sector: '', fund: '', chg: '', sort: 'held' }; S.pick = name; if (!matches().slice(0, 40).some(x => x.s === name)) S.q = name; show('stocks'); }
}
document.addEventListener('click', e => {
  const on = k => e.target.closest(`[data-${k}]`);
  let t;
  if (e.target.closest('#brand')) { e.preventDefault(); show('overview'); }
  else if (e.target.closest('#theme')) setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  else if ((t = on('page'))) show(t.dataset.page);
  else if ((t = on('set'))) {
    const k = t.dataset.set, v = k === 'type' ? t.dataset.v : +t.dataset.v;
    S[k] = v;
    if (k === 'type') S.off.clear();
    if (k === 'secP') swap('#sectors', sectors(typeRows())); else if (k === 'agreeP') swap('#agreed', agreed(typeRows())); else show(page, true);
    refocus(`[data-set="${k}"][data-v="${t.dataset.v}"]`);
  }
  else if ((t = on('chip'))) { const f = t.dataset.chip; if (!S.off.delete(f)) S.off.add(f); $('#flows').innerHTML = flows(); refocus(`[data-chip="${CSS.escape(f)}"]`); }
  else if ((t = on('all'))) { S.off = t.dataset.all === '1' ? new Set() : new Set(typeFunds()); $('#flows').innerHTML = flows(); }
  else if ((t = on('sort'))) { const k = t.dataset.sort; S.dir = S.sort === k ? -S.dir : k === 'name' ? 1 : -1; S.sort = k; show(page, true); refocus(`[data-sort="${k}"]`); }
  else if ((t = on('stock'))) { S.pick = t.dataset.stock; main.querySelectorAll('[data-stock]').forEach(b => b.setAttribute('aria-pressed', b === t)); $('#detail').innerHTML = detail(); if (innerWidth <= 860) $('#detail').scrollIntoView({ behavior: 'smooth' }); }
  else if (on('clear')) { S.f = { ...S.f, type: '', sector: '', fund: '', chg: '' }; show('stocks', true); }
  else if (!e.target.closest('a,select,summary') && (t = on('go'))) open(t.dataset.go);
});
document.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('[data-go]:not(button),[data-sort]')) e.target.click(); });
document.addEventListener('change', e => {
  const d = e.target.dataset, v = e.target.value;
  if (d.pick === 'fund') { S.fund = v; show('funds', true); refocus('[data-pick=fund]'); }
  else if (d.pick === 'actP') { S.actP = +v; $('#detail').innerHTML = detail(); refocus('[data-pick=actP]'); }
  else if (d.vs) { S.vs[+d.vs] = v; $('#versus').innerHTML = versus(); refocus(`[data-vs="${d.vs}"]`); }
  else if (d.filter) { S.f[d.filter] = v; show('stocks', true); refocus(`[data-filter="${d.filter}"]`); }
});
let typing;
document.addEventListener('input', e => { if (e.target.id !== 'find') return; S.q = e.target.value; clearTimeout(typing); typing = setTimeout(() => { const at = $('#find').selectionStart; show('stocks', true); const el = $('#find'); el.focus({ preventScroll: true }); el.setSelectionRange(at, at); }, 160); });
addEventListener('popstate', () => show(location.hash.slice(1)));

/* ---------- tooltip and theme ---------- */
const box = $('#tip');
function say(text, x, y) {
  const [head, ...rest] = text.split('\n');
  box.innerHTML = `<b>${esc(head)}</b>${rest.map(r => `<span>${esc(r)}</span>`).join('')}`; box.classList.add('on');
  const w = box.offsetWidth, h = box.offsetHeight;
  box.style.transform = `translate(${Math.max(8, x + 16 + w > innerWidth - 8 ? x - w - 14 : x + 16)}px,${Math.max(8, y + 16 + h > innerHeight - 8 ? y - h - 12 : y + 16)}px)`;
}
const hush = () => box.classList.remove('on');
const hint = (el, x, y) => say(el.dataset.tip, x, y);
document.addEventListener('pointermove', e => { const el = e.target.closest && e.target.closest('[data-tip]'); if (el) hint(el, e.clientX, e.clientY); else if (!(e.target.closest && e.target.closest('.chart'))) hush(); });
document.addEventListener('focusin', e => { const el = e.target.closest('[data-tip]'); if (el && el.matches(':focus-visible')) { const r = el.getBoundingClientRect(); hint(el, r.left + r.width / 2, r.bottom - 8); } });
['focusout', 'pointerleave'].forEach(n => document.addEventListener(n, hush));
addEventListener('scroll', hush, { passive: true });
function setTheme(t, save = true) {
  document.documentElement.dataset.theme = t;
  $('#theme').innerHTML = ic(t === 'dark' ? 'sun' : 'moon');
  $('#theme').setAttribute('aria-label', `Switch to ${t === 'dark' ? 'light' : 'dark'} mode`); $('#theme').title = `Switch to ${t === 'dark' ? 'light' : 'dark'} mode`;
  if (save) { try { localStorage.setItem('theme', t); } catch (e) { /* private browsing */ } }
}
setTheme(document.documentElement.dataset.theme || 'light', false);
$('#foot').innerHTML = `<p><b>For learning only.</b> Bangladesh Fund Monitor reports what funds disclose. It gives no investment advice and recommends no fund, share or bond.</p><p>Source: quarterly portfolio statements of ${N} funds, as at ${Q.map(q => q.date).join(', ')}. All amounts are in million BDT (mn). Buying and selling are estimates; see “How to read this” under Fund Activity.</p><p>Company names and logos belong to their owners and are used only to identify them. This site is independent and is not connected with any fund, company or the exchange. Icons by Lucide.</p><p><b>Last updated:</b> ${D.updated}. Fund figures are as at ${Q[L].date}; DSEX closes to ${X.latest}.</p>`;
await pull();
strip();
show(location.hash.slice(1) || 'overview');
// New prices are picked up while the page is open. The page is redrawn only when nobody is typing or choosing.
async function renew() {
  if (document.hidden || !(await pull())) return;
  strip();
  if (!main.contains(document.activeElement) && !box.classList.contains('on')) show(page, true);
}
setInterval(renew, RELAY ? 30000 : 60000);
document.addEventListener('visibilitychange', renew); // a tab left in the background catches up as soon as it is looked at
})();
