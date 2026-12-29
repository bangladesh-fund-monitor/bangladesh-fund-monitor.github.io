/* Optional live relay (free Cloudflare Worker).
 *
 * Browsers may not read the exchange's site directly, so this fetches the two public pages,
 * turns them into the same small file the website uses (live.json), and keeps each answer
 * for 30 seconds, so the exchange gets at most two visits a minute however many people are watching.
 */
const PRICES = 'https://old.dsebd.org/latest_share_price_scroll_l.php';
const HOME = 'https://old.dsebd.org/index.php';
const KEEP = 30; // seconds
const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const num = t => Number(String(t).replace(/,/g, '')) || 0;
const two = n => Math.round(n * 100) / 100;

export function readPrices(page, open) {
  const out = {};
  for (const m of page.matchAll(/displayCompany\.php\?name=([^"']+)["'][^>]*>\s*[^<]*<\/a>\s*<\/td>((?:\s*<td[^>]*>[^<]*<\/td>){6})/g)) {
    const [last, , , close, before] = [...m[2].matchAll(/<td[^>]*>\s*([^<]*?)\s*<\/td>/g)].map(x => num(x[1]));
    const price = (open ? last : close) || last || before;
    if (price) out[m[1].replace(/&amp;/g, '&').trim()] = [price, before || price];
  }
  return out;
}

export function readHome(page) {
  const status = page.match(/Market Status:\s*(?:<[^>]+>\s*)*([A-Za-z ]+)/);
  const when = page.match(/Last update on\s*(\w{3}) (\d{1,2}), (\d{4}) at (\d{1,2}):(\d{2}) ([AP]M)/);
  const index = page.match(/DSE<font[^>]*>X<\/font>\s*Index<\/div>\s*<div[^>]*>\s*([\d,.]+)\s*<\/div>\s*<div[^>]*>\s*(-?[\d,.]+)/);
  if (!when || !index) throw new Error('The exchange page has changed');
  const block = page.match(/var index_value_dsbi\s*=([\s\S]*?);/);
  const all = block ? [...block[1].matchAll(/\d{4}-\d\d-\d\d (\d\d:\d\d),([\d.]+)/g)].map(x => [x[1], two(Number(x[2]))]).filter(x => x[0] >= '10:00') : [];
  const minutes = all.filter((_, i) => i % 3 === 0);
  if (all.length && (all.length - 1) % 3) minutes.push(all[all.length - 1]);
  const [, mon, day, year, h, min, half] = when, hour = (Number(h) % 12) + (half === 'PM' ? 12 : 0), pad = n => String(n).padStart(2, '0');
  return { open: !!status && /^open/i.test(status[1].trim()), asOf: `${year}-${pad(MONTHS.indexOf(mon) + 1)}-${pad(day)}T${pad(hour)}:${min}`,
    label: `${Number(day)} ${mon} ${year}, ${Number(h)}:${min} ${half}`, value: two(num(index[1])), change: two(num(index[2])), minutes };
}

export function combine(pricesPage, homePage) {
  const home = readHome(homePage), prices = readPrices(pricesPage, home.open), list = Object.values(prices), before = home.value - home.change;
  if (list.length < 200) throw new Error('Too few prices');
  return { asOf: home.asOf, label: home.label, open: home.open, dsex: { value: home.value, change: home.change, pct: before ? two(home.change / before * 100) : 0, minutes: home.minutes },
    moves: [list.filter(p => p[0] > p[1]).length, list.filter(p => p[0] < p[1]).length, list.filter(p => p[0] === p[1]).length], prices };
}

export default {
  async fetch(request, env, ctx) {
    const headers = { 'content-type': 'application/json', 'access-control-allow-origin': '*', 'cache-control': `public, max-age=${KEEP}` };
    if (request.method !== 'GET') return new Response('{}', { status: 405, headers });
    const key = new Request(new URL('/live.json', request.url)), saved = await caches.default.match(key);
    if (saved) return saved;
    try {
      const pages = await Promise.all([PRICES, HOME].map(async u => { const r = await fetch(u, { headers: { 'user-agent': 'Mozilla/5.0' } }); if (!r.ok) throw new Error('Exchange answered ' + r.status); return r.text(); }));
      const answer = new Response(JSON.stringify(combine(...pages)), { headers });
      ctx.waitUntil(caches.default.put(key, answer.clone()));
      return answer;
    } catch (e) {
      return new Response(JSON.stringify({ error: String(e.message) }), { status: 502, headers: { ...headers, 'cache-control': 'no-store' } });
    }
  },
};
