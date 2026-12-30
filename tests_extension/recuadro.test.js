// A bet opened from OddsHub: its option gets the green frame on the casa's page, as the alerts' ones.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension'), SHOTS = process.env.SHOTS;
const PAGES = {
  betfair: { url: 'https://www.betfair.es/apuestas/baloncesto/lmkl-femenina/partido-36459361', book: 'Betfair ES', match: 'Kauno Aistes-LSMU W v Rokiskis W' },
  retabet: { url: 'https://madrid.retabet.es/deportes/baloncesto/europa/fiba-europe-cup/partido/39267715/live', book: 'Retabet ES', match: 'BC Vienna v Nitra' },
  kambi: { url: 'https://www.paf.es/betting#event/1028562685', book: 'PAF ES', match: 'Dubai v Panathinaikos' },
  winamax: { url: 'https://www.winamax.es/apuestas-deportivas/match/72902340', book: 'Winamax ES', match: 'London Lions v U-BT Cluj-Napoca' },
  sportium: { url: 'https://www.sportium.es/apuestas/inplay/events/20032103', book: 'Sportium ES', match: 'Dubai v Panathinaikos' },
  foot: { url: 'https://www.luckia.es/apuestas/futbol/slask-monaco', book: 'Luckia ES', match: 'Slask Wroclaw v AS Monaco' },
};
const b = (n, o) => `<button>${n} <b>${o}</b></button>`;
const FOOT = '<title>Slask Wroclaw - AS Monaco</title><h1>Slask Wroclaw - AS Monaco</h1><div style="height:900px"></div>' +
  '<h3>Resultado Final</h3>' + b('Slask Wroclaw', '2,38') + b('Empate', '3,65') + b('AS Monaco', '2,55') +
  '<h3>1ª Mitad - Resultado</h3>' + b('Slask Wroclaw', '2,80') + b('Empate', '2,50') + b('AS Monaco', '2,95') +
  '<h3>Empate no válido</h3>' + b('Slask Wroclaw', '1,80') + b('AS Monaco', '1,93') +
  '<h3>Más/Menos goles</h3>' + b('Más de 2,5', '1,90') + b('Menos de 2,5', '1,86') +
  '<h3>1ª Mitad - Más/Menos goles</h3>' + b('Más de 1,5', '2,60') + b('Menos de 1,5', '1,45') +
  '<h3>Total de goles AS Monaco</h3>' + b('Más de 1,5', '2,10') + b('Menos de 1,5', '1,70') +
  '<h3>Total de córners</h3>' + b('Más de 9,5', '1,95') + b('Menos de 9,5', '1,80') +
  '<h3>Hándicap asiático</h3>' + b('Slask Wroclaw (-0,5)', '2,30') + b('AS Monaco (+0,5)', '1,62');
let ctx, dir, sw;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_re_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const f = path.join(dir, 'ext/bookie.js'), s = fs.readFileSync(f, 'utf8'), a = "const root = host.attachShadow({ mode: 'closed' });\n      root.innerHTML = '<style>div{";
  assert.ok(s.includes(a));
  fs.writeFileSync(f, s.replace(a, "const root = host.attachShadow({ mode: 'open' }); host.id = 'osc-mark';\n      root.innerHTML = '<style>div{"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 }, deviceScaleFactor: SHOTS ? 2 : 1,
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url()), html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.host === 'oddshub.io') return u.pathname.startsWith('/api/') ? r.fulfill({ contentType: 'application/json', body: '[]' }) : html(OH);
    const k = Object.keys(PAGES).find((x) => new URL(PAGES[x].url).host === u.host && u.pathname === new URL(PAGES[x].url).pathname);
    return k ? html(k === 'foot' ? FOOT : fs.readFileSync(path.join(__dirname, k + '_partido.html'), 'utf8')) : r.fulfill({ status: 404, body: '' });
  });
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });
let OH = '';
const tr = (g, bet, mk, price, fair) => `<tr data-row="1|${mk}|${bet}|${g.book}" data-event-id="1"><td><button aria-label="Report price for ${g.match}">!</button>${g.match}</td><td><span title="${bet}">${bet}</span><span>${mk}</span></td>` +
  `<td><a data-testid="bet-at" target="_blank" href="${g.url}" aria-label="Open bet at ${g.book}, opens in new tab">${g.book} <b data-price="${price}">${price}</b></a></td><td>fair ${fair}</td><td><button aria-label="Track: ${bet} at ${g.book}">+</button></td></tr>`;

// what is inside the frame, or null
const framed = (p) => p.evaluate(() => {
  const h = document.querySelector('#osc-mark'), d = h && h.style.display !== 'none' && h.shadowRoot.querySelector('div');
  if (!d || d.style.display === 'none') return null;
  const r = d.getBoundingClientRect();
  const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2), b = e && (e.closest('button, a, li, label, .odd-button-wrapper, [role=button]') || e);
  return b && r.top >= 0 && r.bottom <= innerHeight ? b.innerText.replace(/\s+/g, ' ').trim() : 'fuera de la vista';
});
async function open(k, bet, market, price, fair, change, alert) {
  const g = PAGES[k], host = new URL(g.url).host;
  await sw.evaluate(async (p) => { await chrome.storage.local.clear(); await chrome.storage.local.set({ pendingBet: { ...p, ts: Date.now() } }); },
    { bookie: k === 'foot' ? 'luckia' : k, host, href: g.url, eventId: (g.url.match(/\d{7,}/) || [null])[0], bookName: g.book, match: g.match, bet, market, price, fair, ...alert });
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  if (change) await p.addInitScript(`addEventListener('DOMContentLoaded', () => (${change})())`);
  await p.goto(g.url);
  return p;
}
async function check(k, bet, market, price, fair, want) {
  const p = await open(k, bet, market, price, fair);
  let v = null;
  // (a wrong one or none: given time to appear)
  for (const t = Date.now(); Date.now() - t < (want ? 7000 : 2500);) { v = await framed(p); if (want ? v && want.test(v) : v) break; await p.waitForTimeout(100); }
  if (SHOTS && want && k !== 'foot') await p.screenshot({ path: SHOTS + '/recuadro-' + k + '.png' });
  const errs = p.errs; await p.close();
  if (want) assert.match(String(v), want, k + ' ' + bet + ' ' + market); else assert.equal(v, null, k + ' ' + bet + ' ' + market);
  assert.deepEqual(errs, []);
}
const all = async (list) => { for (const x of list) await check(...x); };

test('Páginas de verdad: totales, hándicaps y ganador', () => all([
  ['betfair', 'Over 146.5', 'Totals', 1.8, 1.85, /1\.80/],
  ['betfair', 'Rokiskis W +14.5', 'Spread', 1.8, 1.85, /1\.80/],
  ['retabet', 'Under 166.5', 'Totals', 1.86, 1.8, /1,86/],
  ['retabet', 'BC Vienna -8.5', 'Spread', 1.8, 1.8, /1,80/],
  ['retabet', 'Nitra to win', 'ML', 3.9, 4, /3,90/],
  ['kambi', 'Over 173.5', 'Totals', 1.77, 1.85, /1\.77/],
  ['kambi', 'Panathinaikos to win', 'ML', 2.3, 2.4, /2\.30/],
]));
test('Más páginas de verdad: Winamax, Sportium, un equipo y una parte', () => all([
  ['winamax', 'London Lions to win', 'ML', 1.22, 1.2, /1,22/],
  ['sportium', 'Under 156.5', 'Totals', 1.75, 1.8, /1\.75/],
  ['kambi', 'Dubai Over 174.5', 'Team Total', 1.9, 1.9, /1\.90/],
  ['kambi', 'Over 47.5 (1st quarter)', 'Totals', 1.93, 1.9, /1\.93/],
  ['sportium', 'Panathinaikos to win', 'ML 2nd Half', 1.22, 1.25, /1\.22/],
]));
test('Fútbol: cada apuesta en su mercado, y la página va hasta ella', () => all([
  ['foot', 'AS Monaco to win', 'ML', 2.55, 2.5, /AS Monaco 2,55/],
  ['foot', 'Draw', 'ML', 3.65, 3.5, /Empate 3,65/],
  ['foot', 'AS Monaco to win (Half Time)', 'ML HT', 2.95, 2.9, /2,95/],
  ['foot', 'AS Monaco (Draw No Bet)', 'Draw No Bet', 1.93, 1.9, /1,93/],
  ['foot', 'Over 2.5', 'Totals', 1.9, 1.85, /Más de 2,5 1,90/],
  ['foot', 'Under 1.5 (Half Time)', 'Totals HT', 1.45, 1.45, /Menos de 1,5 1,45/],
  ['foot', 'AS Monaco Over 1.5', 'Team Total Away', 2.1, 2, /Más de 1,5 2,10/],
  ['foot', 'Over 9.5', 'Corners Totals', 1.95, 1.9, /Más de 9,5 1,95/],
  ['foot', 'AS Monaco +0.5', 'Spread', 1.62, 1.6, /1,62/],
]));
test('Lo que no está o no es seguro, sin recuadro', () => all([
  ['foot', 'Over 3.5', 'Totals', 1.9, 1.85, null],                         // not that line
  ['foot', 'Over 1.5', 'Totals', 1.9, 1.85, null],                         // only of a half and of a team
  ['foot', 'Over 9.5', 'Totals', 1.95, 1.9, null],                         // corners
  ['foot', 'Slask Wroclaw to win', 'ML', 1.3, 1.3, null],                  // far from its fair odds
  ['foot', 'Slask Wroclaw to win (2nd half)', 'ML', 2.4, 2.4, null],
]));
test('Desde una alerta, sin valor y sin respuesta de OddsHub: la línea que abriste, a la vista', async () => {
  for (const [k, market, side, hdp, want] of [['betfair', 'Totals', 'a', 146.5, /1\.80/], ['retabet', 'Spread', 'b', -8.5, /1,86/], ['sportium', 'Totals', 'b', 156.5, /1\.75/], ['kambi', 'Totals', 'a', 173.5, /1\.77/]]) {
    const g = PAGES[k], [home, away] = g.match.split(' v '), kind = market === 'Totals' ? 'total' : 'spread', fairs = {}; for (let h = hdp - 5; h <= hdp + 5; h += 0.5) fairs[h] = 1.95;
    const p = await open(k, 'x', '', 1.8, 1.95, null, { live: { id: 5, home, away, sport: 'basketball', on: true, market, side, hdp, scores: null, clock: 'Q3' }, line: { kind, side, hdp, goals: false, fairs },
      rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 8, unit: 10, push: 0 } });
    let v; for (const t = Date.now(); Date.now() - t < 8000 && !want.test(String(v));) { v = await framed(p); await p.waitForTimeout(100); }
    assert.match(String(v), want, k);
    assert.deepEqual(p.errs, []);
    await p.close();
  }
});
test('Desde OddsHub: con un clic; sigue los cambios de la casa y se quita si la apuesta ya no está', async () => {
  OH = '<title>OddsHub</title><table>' + tr(PAGES.foot, 'AS Monaco to win', 'ML', 2.55, 2.4) + '</table>';
  await sw.evaluate(() => chrome.storage.local.clear());
  const oh = await ctx.newPage(); await oh.goto('https://oddshub.io/terminal'); await oh.waitForTimeout(700);
  const [tab] = await Promise.all([ctx.waitForEvent('page'), oh.locator('a[data-testid="bet-at"]').click()]);
  await tab.close();
  const p = await ctx.newPage(); await p.goto(PAGES.foot.url);
  const until = async (re, what) => { let v; for (const t = Date.now(); Date.now() - t < 7000;) { v = await framed(p); if (re.test(String(v))) return; await p.waitForTimeout(100); } assert.fail(what + ': ' + v); };
  await p.evaluate(() => { window.hits = 0; addEventListener('click', () => window.hits++, true); });
  await until(/AS Monaco 2,55/, 'marcada');
  if (SHOTS) await p.screenshot({ path: SHOTS + '/recuadro-futbol.png' });
  // the casa moves its odds, draws the market again, and takes it off
  await p.evaluate(() => { const h = document.querySelector('h3'), x = h.nextElementSibling.nextElementSibling.nextElementSibling, n = x.cloneNode(true); n.querySelector('b').textContent = '2,40'; x.replaceWith(n); });
  await until(/AS Monaco 2,40/, 'cuota nueva');
  // your scroll is yours: it isn't taken back there
  await p.waitForTimeout(1000);
  await p.evaluate(() => scrollTo(0, 0)); await p.waitForTimeout(1500);
  assert.equal(await p.evaluate(() => scrollY), 0);
  await p.evaluate(() => { document.querySelector('h3').scrollIntoView(); });
  await until(/2,40/, 'ahí sigue');
  const ts = await sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet);
  assert.equal(ts.market, 'ML');
  await p.evaluate(() => { document.querySelector('h3').nextElementSibling.nextElementSibling.nextElementSibling.remove(); });
  await until(/null/, 'fuera');
  assert.equal(await p.evaluate(() => window.hits), 0);
});
