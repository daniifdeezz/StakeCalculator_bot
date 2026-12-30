// The live card of an alert's bet, on made-up casa pages: the lines read, the best one,
// the page changing, the score, old data, a market closed.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension');
const SHOTS = process.env.SHOTS;
let ctx, id, dir, sw;
const oh = { scores: { home: 54, away: 51 }, clock: { statusDetail: '3rd Quarter' }, pin: [[180.5, 1.8, 2.0], [181.5, 1.9, 1.9], [182.5, 2.0, 1.8]], fail: 0, asked: [] };
// real pages of a live match, and what each casa shows there: over, under, home's and away's handicap
const REAL = {
  Betfair: { host: 'www.betfair.es', file: 'betfair_partido.html', path: '/apuestas/baloncesto/lmkl-femenina/partido', key: 'betfair', book: 'Betfair ES', id: 88, home: 'Kauno Aistes-LSMU W', away: 'Rokiskis W',
    ev: '36459361', pin: [143.5, -17.5], total: 146.5, hcp: -14.5, want: ['Más 146,5 1,80', 'Menos 146,5 1,90', '-14,5 1,85', '+14,5 1,80'] },
  Retabet: { host: 'madrid.retabet.es', file: 'retabet_partido.html', path: '/deportes/baloncesto/europa/fiba-europe-cup/partido/39267715/live', key: 'retabet', book: 'Retabet ES', id: 89, home: 'BC Vienna', away: 'Nitra',
    ev: '39267715', pin: [163.5, -10.5], total: 166.5, hcp: -8.5, want: ['Más 166,5 1,80', 'Menos 166,5 1,86', '-8,5 1,80', '+8,5 1,86'] },
  Paf: { host: 'www.paf.es', file: 'kambi_partido.html', path: '/betting#event/1028562685', key: 'kambi', book: 'Paf ES', id: 90, home: 'Dubai', away: 'Panathinaikos',
    ev: '1028562685', pin: [170.5, -5.5], total: 173.5, hcp: -3.5, want: ['Más 173,5 1,77', 'Menos 173,5 1,83', '-3,5 1,80', '+3,5 1,82'] },
  Speedybet: { host: 'www.speedybet.es', file: 'kambi_partido.html', path: '/es/apuestas#event/1028562685', key: 'kambi', book: 'SpeedyBet ES', id: 91, home: 'Dubai', away: 'Panathinaikos',
    ev: '1028562685', pin: [170.5, -5.5], total: 173.5, hcp: -3.5, want: ['Más 173,5 1,77', 'Menos 173,5 1,83', '-3,5 1,80', '+3,5 1,82'] },
};
// Winamax's page of a match, as copied from it (its own test: the lines are behind a button)
const WINA = { host: 'www.winamax.es', file: 'winamax_partido.html', path: '/apuestas-deportivas/match/72902340', key: 'winamax', book: 'Winamax ES', id: 92, home: 'London Lions', away: 'U-BT Cluj-Napoca', ev: '72902340', pin: [156.5, -6.5], total: 148.5, hcp: -4.5 };
const kambi = { asked: [], data: null, html: '', fail: 0 };      // Paf's and Speedybet's own source of odds
const PAGE = { html: '', title: 'Lakers - Celtics' };
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_ov_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  // the card's shadow root open, to look inside
  const b = path.join(dir, 'ext/bookie.js');
  fs.writeFileSync(b, fs.readFileSync(b, 'utf8').replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  // and the green frame's
  const src = fs.readFileSync(b, 'utf8'), fr = "const root = host.attachShadow({ mode: 'closed' });\n      root.innerHTML = '<style>div{";
  assert.ok(src.includes(fr));
  fs.writeFileSync(b, src.replace(fr, "const root = host.attachShadow({ mode: 'open' }); host.id = 'osc-mark';\n      root.innerHTML = '<style>div{"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 }, deviceScaleFactor: SHOTS ? 2 : 1,
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url());
    const json = (d, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(d) });
    if (u.host === 'oddshub.io') {
      if (u.pathname.startsWith('/api/')) oh.asked.push({ p: u.pathname, at: Date.now() });
      if (oh.fail) return json({}, oh.fail);
      const L = (l) => l.map(([hdp, over, under]) => ({ hdp, over, under }));
      const g = [...Object.values(REAL), WINA].find((x) => u.pathname === '/api/odds/' + x.id);
      if (g) return json({ id: g.id, home: g.home, away: g.away, status: 'live', sport: { slug: 'basketball' }, bookmakers: {      // (OddsHub without this casa's handicap: the page's is read all the same)
        Pinnacle: [{ name: 'Totals', updatedAt: new Date().toISOString(), odds: L([[g.pin[0], 1.9, 1.9]]) }, { name: 'Spread', updatedAt: new Date().toISOString(), odds: [{ hdp: g.pin[1], home: 1.9, away: 1.9 }] }],
        [g.book]: [{ name: 'Totals', odds: L([[g.pin[0], 1.8, 1.9]]) }] } });
      if (u.pathname.startsWith('/api/odds/')) return json({ id: 77, home: 'Los Angeles Lakers', away: 'Boston Celtics', status: 'live', sport: { slug: 'basketball' },
        bookmakers: { Pinnacle: [{ name: 'Totals', updatedAt: new Date().toISOString(), odds: L(oh.pin) }], 'Winamax ES': [{ name: 'Totals', odds: L([[177.5, 1.85, 1.85], [178.5, 1.9, 1.8]]) }] } });
      if (u.pathname === '/api/events') return json([{ id: 77, home: 'Los Angeles Lakers', away: 'Boston Celtics', status: 'live', scores: oh.scores, clock: oh.clock }]);
      if (u.pathname.startsWith('/api/')) return json({});
      return r.fulfill({ contentType: 'text/html', body: '<title>OddsHub</title>' });
    }
    if (u.host === 'eu-offering-api.kambicdn.com') {
      kambi.asked.push({ at: Date.now(), path: u.pathname, cookie: r.request().headers().cookie });
      return kambi.data && !kambi.fail ? r.fulfill({ headers: { 'access-control-allow-origin': '*' }, contentType: 'application/json', body: JSON.stringify(kambi.data) }) : r.fulfill({ status: kambi.fail || 404, body: '{}' });
    }
    if (kambi.html && /^www\.(paf|speedybet)\.es$/.test(u.host)) return r.fulfill({ contentType: 'text/html; charset=utf-8', body: kambi.html });
    const real = Object.values(REAL).find((x) => x.host === u.host) || (u.host === WINA.host && u.pathname === WINA.path && WINA);
    if (real) return r.fulfill({ contentType: 'text/html; charset=utf-8', body: fs.readFileSync(path.join(__dirname, real.file), 'utf8') });
    if (u.host === 'www.winamax.es') return r.fulfill({ contentType: 'text/html; charset=utf-8', body: u.pathname === '/marco' ? PAGE.frame : '<title>' + PAGE.title + '</title><body style="font:14px sans-serif">' + PAGE.html });
    return r.fulfill({ status: 404, body: '' });
  });
  const o = await ctx.newPage(); await o.goto('https://oddshub.io/');
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const row = (n, over, under) => `<div class="l"><button>Más de ${n}<b>${over}</b></button><button>Menos de ${n}<b>${under}</b></button></div>`;
const MARKET = '<h3>Total de puntos</h3><div id="t">' + row('177,5', '1,85', '1,85') + row('178,5', '1,92', '1,78') + row('179,5', '1,99', '1,72') + '</div>';
async function open(html, extra = {}) {
  oh.fail = 0; PAGE.html = html; PAGE.title = 'Lakers - Celtics';
  Object.assign(PAGE, extra.page);
  await sw.evaluate(async ([ev]) => {
    await chrome.storage.local.remove(['cardPos', 'overlayMin', 'overlayDismissed']);
    const live = { id: 77, home: 'Los Angeles Lakers', away: 'Boston Celtics', sport: 'basketball', on: true, market: ev.market || 'Totals', side: ev.side || 'a', hdp: 177.5, scores: null, clock: 'Q3' };
    const fairs = {}; for (let h = 162; h < 193; h += 0.5) fairs[h] = 1.7;
    await chrome.storage.local.set({ pendingBet: { bookie: 'winamax', live, fair: 1.6, price: 1.85, eventId: '555666', href: 'https://www.winamax.es/apuestas-deportivas/match/555666', host: 'www.winamax.es', bookName: 'Winamax ES',
      match: 'Los Angeles Lakers v Boston Celtics', bet: 'Over 177.5', ts: Date.now(), line: { kind: 'total', side: ev.side || 'a', hdp: 177.5, goals: false, fairs },
      rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 8, unit: 10, push: 0 } } });
  }, [extra]);
  const page = await ctx.newPage(); page.errs = [];
  page.on('pageerror', (e) => page.errs.push(e.message));
  await page.goto('https://www.winamax.es' + (extra.path || '/apuestas-deportivas/match/555666'));
  return page;
}
const card = (p) => p.evaluate(() => { const r = document.querySelector('#osc-card')?.shadowRoot; if (!r) return null; const t = (s) => r.querySelector(s)?.textContent;
  return { score: [t('.pt.h'), t('.pt.a')], clock: t('.ck'), ago: t('.ag'), say: t('.say'), res: t('.res'), dim: !!r.querySelector('.ls.dim'), copy: !r.querySelector('.copy').disabled && !r.querySelector('.copy').hasAttribute('disabled'), src: t('.src'), hint: t('.hint'),
    rows: [...r.querySelectorAll('.ln')].map((x) => ({ n: x.querySelector('.nm').textContent, o: x.querySelector('.od').textContent, ev: x.querySelector('.ev').textContent, eu: x.querySelector('.eu').textContent, best: x.classList.contains('best'), tag: x.querySelector('.tg').textContent })) }; });
async function until(p, f, what, ms = 9000) { let c; for (const t = Date.now(); Date.now() - t < ms;) { c = await card(p); if (c && f(c)) return c; await p.waitForTimeout(100); } assert.fail(what + ': ' + JSON.stringify(c)); }
const best = (c) => (c.rows.find((r) => r.best) || {}).n;
const shot = async (p, n) => { if (SHOTS) { await p.waitForTimeout(1500); await p.screenshot({ path: SHOTS + '/' + n + '.png' }); } };

test('Lee las líneas de la página, marca la de más valor y sigue los cambios de la casa', async () => {
  const p = await open(MARKET + '<h3>1ª mitad - Total de puntos</h3>' + row('178,5', '4,00', '1,20') + '<h3>Lakers: total de puntos</h3>' + row('179,5', '3,00', '1,30'));
  let c = await until(p, (x) => x.rows.length === 3 && best(x), 'tres líneas');
  assert.deepEqual(c.rows.map((r) => r.n + ' ' + r.o), ['Más 177,5 1,85', 'Más 178,5 1,92', 'Más 179,5 1,99']);
  assert.deepEqual([c.score, c.clock], [['54', '51'], 'Q3']);
  assert.match(c.ago, /ahora mismo|hace \d s/);
  const ev = c.rows.map((r) => parseFloat(r.ev.replace(',', '.')));
  assert.equal(c.rows.findIndex((r) => r.best), ev.indexOf(Math.max(...ev)));
  assert.match(c.res, /€/); assert.ok(c.copy);
  await shot(p, 'lineas');
  // odds move: again at once, without waiting for OddsHub
  const first = best(c), other = first === 'Más 177,5' ? 1 : 0;
  await p.evaluate((i) => { document.querySelectorAll('#t .l')[i].querySelector('b').textContent = i ? '1,98' : '1,97'; }, other);
  c = await until(p, (x) => best(x) && best(x) !== first, 'cambia la mejor', 1200);
  assert.equal(best(c), other ? 'Más 178,5' : 'Más 177,5');
  // a new line
  await p.evaluate(() => { const d = document.createElement('div'); d.className = 'l'; d.innerHTML = '<button>Más de 176,5<b>1,80</b></button><button>Menos de 176,5<b>1,90</b></button>'; document.querySelector('#t').prepend(d); });
  await until(p, (x) => x.rows.length === 4, 'línea nueva', 1500);
  // the score moves
  oh.scores = { home: 57, away: 51 };
  await until(p, (x) => x.score[0] === '57', 'marcador', 14000);
  // the market closes: nothing recommended
  await p.evaluate(() => { document.querySelector('#t').innerHTML = '<p>Suspendido</p>'; });
  c = await until(p, (x) => /cerrado/.test(x.say), 'cerrado');
  assert.ok(c.dim && !best(c) && !c.copy);
  assert.deepEqual(p.errs, []);
  await p.close();
  oh.scores = { home: 54, away: 51 };
});

// the text in the green frame, and whether it is in view
const framed = (p) => p.evaluate(() => {
  const h = document.querySelector('#osc-mark'), d = h && h.style.display !== 'none' && h.shadowRoot.querySelector('div');
  if (!d || d.style.display === 'none') return null;
  const r = d.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return !e || r.top < 0 || r.bottom > innerHeight ? 'fuera de la vista' : (e.closest('button, .odd-button-wrapper') || e).innerText.replace(/\s+/g, ' ').trim();
});
async function frames(p, want, what) { let v; for (const t = Date.now(); Date.now() - t < 9000;) { v = await framed(p); if (want.test(String(v))) return; await p.waitForTimeout(100); } assert.fail(what + ': ' + v); }
test('Elegir una línea: su stake, y no toca nada en la casa', async () => {
  const p = await open(MARKET);
  await p.evaluate(() => { window.hits = 0; document.querySelector('#t').addEventListener('click', () => window.hits++); });
  await until(p, (x) => x.rows.length === 3 && best(x), 'líneas');
  await p.locator('#osc-card .ln', { hasText: '177,5' }).click();
  const c = await until(p, (x) => /177,5/.test(x.hint), 'elegida');
  assert.match(c.rows[0].tag, /Elegida por ti|Apuesta a esta/);
  assert.equal(await p.evaluate(() => window.hits), 0);
  await p.close();
});

test('Datos viejos: lo dice y deja de recomendar', async () => {
  const p = await open(MARKET);
  await until(p, (x) => best(x), 'líneas');
  oh.fail = 500;
  await until(p, (x) => /hace ([6-9]|1\d) s/.test(x.ago), 'cuenta los segundos', 12000);
  const c = await until(p, (x) => x.dim, 'viejos', 20000);
  assert.ok(!best(c) && !c.copy);
  oh.fail = 0;
  await until(p, (x) => best(x), 'vuelve', 12000);
  await p.close();
});

test('Una lista de partidos no se toma por el partido', async () => {
  const p = await open('<div>Los Angeles Lakers</div><div>Boston Celtics</div>' + MARKET, { path: '/apuestas-deportivas', page: { title: 'Winamax' } });
  const c = await until(p, (x) => x.rows.length === 2, 'las de OddsHub');
  assert.match(c.say, /Abre el partido/);
  assert.match(c.rows.find((r) => r.best).tag, /OddsHub/);
  await p.close();
});

test('Tabla, título con la línea, marco, y la línea del boleto por su cuota', async () => {
  let p = await open('<h3>Más/Menos puntos</h3><div><span>Más</span><span>Menos</span></div><div><i>177.5</i><b>1.85</b><b>1.85</b></div><div><i>178.5</i><b>1.92</b><b>1.78</b></div>');
  await until(p, (x) => x.rows.length === 2 && !x.say.includes('OddsHub'), 'tabla'); await p.close();
  p = await open('<div>MÁS/MENOS DE 177.5 PUNTOS</div><div>MÁS</div><div>1.85</div><div>MENOS</div><div>1.85</div><div>MÁS/MENOS DE 178.5 PUNTOS POR TARJETAS</div><div>MÁS</div><div>1.99</div><div>MENOS</div><div>1.78</div><div>MÁS/MENOS DE 179.5 PUNTOS</div><div>MÁS</div><div>1.99</div><div>MENOS</div><div>1.72</div>');
  let c = await until(p, (x) => x.rows.length && !x.say.includes('OddsHub'), 'título');
  assert.deepEqual(c.rows.map((r) => r.n), ['Más 177,5', 'Más 179,5']); await p.close();
  p = await open('<iframe src="/marco" width=600 height=400></iframe>', { page: { frame: '<meta charset=utf-8><body>' + MARKET } });
  await until(p, (x) => x.rows.length === 3, 'marco', 12000); await p.close();
  // the slip has no line in it: the page's at those odds
  p = await open(MARKET);
  await until(p, (x) => best(x), 'líneas');
  await p.evaluate(() => { const d = document.createElement('div'); d.innerHTML = '<div class="c"><p>Total</p><div><div><input data-testid="basket-stake-input" placeholder="Importe"></div><div><div><div>1,99</div></div></div></div></div>'; document.body.append(d); });
  c = await until(p, (x) => /En tu boleto/.test(x.src), 'boleto');
  assert.match(c.src, /179,5/); assert.match(c.hint, /179,5/);
  await shot(p, 'boleto');
  await p.close();
});

test('Hándicap: el lado y el signo', async () => {
  // lines.js on its own, in a page
  const p = await ctx.newPage(); await p.goto('https://www.winamax.es/x');
  await p.addScriptTag({ content: fs.readFileSync(path.join(EXT, 'lines.js'), 'utf8') });
  const scan = (html, w) => p.evaluate(([h, w]) => { document.body.innerHTML = h; const r = OHLines.scan(w); return { rows: r.rows.map((x) => [x.hdp, x.odds]), why: r.why }; }, [html, w]);
  const ch = {}; for (let h = -12; h <= 12; h += 0.5) ch[h] = [1 / (1 + Math.exp(-(h + 5.5) / 6)), 0];
  const chB = Object.fromEntries(Object.entries(ch).map(([k, v]) => [k, [1 - v[0], 0]]));
  const w = { kind: 'spread', side: 'a', hdp: -5.5, market: 'Spread', home: 'Los Angeles Lakers', away: 'Boston Celtics', chances: ch };
  const H = '<h3>Hándicap</h3><p>Lakers -5,5</p><b>1,90</b><p>Celtics +5,5</p><b>1,90</b><p>Lakers -6,5</p><b>2,00</b><p>Celtics +6,5</p><b>1,80</b><h3>1ª parte - Hándicap</h3><p>Lakers -4,5</p><b>1,70</b><p>Celtics +4,5</p><b>2,00</b>';
  assert.deepEqual((await scan(H, w)).rows, [[-6.5, 2], [-5.5, 1.9]]);
  assert.deepEqual((await scan(H, { ...w, side: 'b', chances: chB })).rows, [[-6.5, 1.8], [-5.5, 1.9]]);
  // a table with the teams on top: only if OddsHub's odds of the casa agree
  const T = '<h3>Hándicap</h3><p>Lakers</p><p>Celtics</p><i>-5,5</i><b>1,90</b><i>+5,5</i><b>1,90</b><i>-6,5</i><b>2,00</b><i>+6,5</i><b>1,80</b>';
  assert.deepEqual((await scan(T, w)).rows, []);
  assert.deepEqual((await scan(T, { ...w, casa: [{ hdp: -5.5, odds: 1.9 }] })).rows, [[-6.5, 2], [-5.5, 1.9]]);
  // football totals, as several casas write them
  const g = { kind: 'total', side: 'a', hdp: 2.5, market: 'Totals', home: 'Real Betis', away: 'Getafe', chances: { 1.5: [0.76, 0], 2.5: [0.52, 0], 3.5: [0.3, 0] } };
  const T3 = [[1.5, 1.3], [2.5, 1.9], [3.5, 3.2]];
  assert.deepEqual((await scan('<h3>Total de goles</h3><p>Más de 1,5 Goles</p><b>1,30</b><p>Menos de 1,5 Goles</p><b>3,40</b><p>Más de 2,5 Goles</p><b>1,90</b><p>Menos de 2,5 Goles</p><b>1,90</b><p>Más de 3,5 Goles</p><b>3,20</b><p>Menos de 3,5 Goles</p><b>1,33</b><h3>Total de córners</h3><p>Más de 3,5</p><b>3,00</b><p>Menos de 3,5</p><b>1,36</b>', g)).rows, T3);
  assert.deepEqual((await scan('<h3>Goles</h3><p>+ 1.5</p><b>1.30</b><p>- 1.5</p><b>3.40</b><p>+ 2.5</p><b>1.90</b><p>- 2.5</p><b>1.90</b><p>+ 3.5</p><b>3.20</b><p>- 3.5</p><b>1.33</b>', g)).rows, T3);
  // «ambos marcan y más de 2,5», a player's: not this market
  assert.deepEqual((await scan('<h3>Ambos marcan y total de goles</h3><p>Más de 2,5</p><b>2,20</b><p>Menos de 2,5</p><b>1,70</b><h3>Hándicap</h3><p>+2,5</p><b>1,90</b><p>-2,5</p><b>1,90</b>', g)).rows, []);
  // a big page is read quickly
  const big = await p.evaluate(([w]) => { document.body.innerHTML = Array.from({ length: 400 }, (_, i) => '<div><h4>Mercado ' + i + '</h4>' + Array.from({ length: 12 }, (_, j) => '<p>Jugador ' + j + ' Más de ' + (j + 0.5) + '</p><b>1,90</b><p>Menos de ' + (j + 0.5) + '</p><b>1,90</b>').join('') + '</div>').join(''); const t = performance.now(); OHLines.scan(w); return performance.now() - t; }, [g]);
  assert.ok(big < 400, big + ' ms');
  assert.deepEqual((await scan('<h3>Corners</h3><p>Lakers -5,5</p><b>1,90</b><p>Celtics +5,5</p><b>1,90</b>', w)).rows, []);
  await p.close();
});

test('OddsHub: cuántas veces pregunta, y se calla si dice que espere', async () => {
  const p = await open(MARKET);
  await until(p, (x) => best(x), 'líneas');
  oh.asked = [];
  await p.waitForTimeout(12000);
  const n = (re) => oh.asked.filter((x) => re.test(x.p)).length;
  assert.ok(n(/odds/) >= 5 && n(/odds/) <= 7, n(/odds/) + ' lecturas en 12 s');
  assert.ok(n(/events/) >= 1 && n(/events/) <= 2, n(/events/) + ' marcadores en 12 s');
  oh.fail = 429;
  await p.waitForTimeout(3000);
  oh.asked = [];
  await p.waitForTimeout(8000);
  assert.equal(oh.asked.length, 0);
  // the diagnostic says what it read
  await p.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.snap').click());
  await p.waitForFunction(() => /Copiado/.test(document.querySelector('#osc-card').shadowRoot.querySelector('.snap').textContent));
  oh.fail = 0;
  // OddsHub answers again: asked once the wait is over (and the tests after this one, without it)
  await until(p, (x) => oh.asked.length && best(x) && !/esperar/.test(x.say), 'vuelve a preguntar', 40000);
  assert.deepEqual(p.errs, []);
  await p.close();
});

test('«Apostar» en las alertas abre la tarjeta en directo', async () => {
  const p = await ctx.newPage(); await p.goto(`chrome-extension://${id}/alertas.html`);
  const b = await p.evaluate(async () => {
    const ans = { event: { id: 9, home: 'Lakers', away: 'Celtics', sport: 'basketball', status: 'live', scores: { home: 1, away: 2 }, clock: { statusDetail: 'End of 2nd Quarter' } },
      books: { Pinnacle: [{ name: 'Totals', lines: [{ hdp: 181.5, a: 1.9, b: 1.9 }] }], 'Winamax ES': [{ name: 'Totals', lines: [{ hdp: 178.5, a: 1.95, b: 1.8 }] }] } };
    const r = rowsFor(ans).find((x) => x.side === 'a');
    openBet(r, ans, 'https://www.winamax.es/apuestas-deportivas/match/123456', true, 10);
    await new Promise((ok) => setTimeout(ok, 200));
    return (await chrome.storage.local.get('pendingBet')).pendingBet;
  });
  assert.deepEqual(b.live, { id: 9, home: 'Lakers', away: 'Celtics', sport: 'basketball', on: true, market: 'Totals', side: 'a', hdp: 178.5, scores: { home: 1, away: 2 }, clock: 'Fin Q2', league: '' });
  await p.close();
});

async function real(g, market, side) {
  oh.fail = 0;
  await sw.evaluate(async ([g, market, side]) => {
    await chrome.storage.local.remove(['cardPos', 'overlayMin', 'overlayDismissed', 'betSeen']);
    const total = /Totals/.test(market), hdp = total ? g.total : g.hcp, fairs = {}; for (let h = hdp - 20; h <= hdp + 20; h += 0.5) fairs[h] = 1.7;
    await chrome.storage.local.set({ pendingBet: { bookie: g.key, live: { id: g.id, home: g.home, away: g.away, sport: 'basketball', on: true, market, side, hdp, scores: null, clock: 'Q1' }, fair: 1.6, price: 1.85, eventId: g.ev,
      href: 'https://' + g.host + g.path, host: g.host, bookName: g.book, match: g.home + ' v ' + g.away, bet: 'x', ts: Date.now(),
      line: { kind: total ? 'total' : 'spread', side, hdp, goals: false, fairs }, rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 2, unit: 10, push: 0 } } });
  }, [g, market, side]);
  const p = await ctx.newPage(); p.errs = [];
  p.on('pageerror', (e) => p.errs.push(e.message));
  await p.goto('https://' + g.host + g.path);
  return p;
}
for (const [name, g] of Object.entries(REAL)) test(name + ', su página: el total y el hándicap, cada lado con su cuota', async () => {
  for (const [i, [market, side]] of [['Totals', 'a'], ['Totals', 'b'], ['Spread', 'a'], ['Spread', 'b']].entries()) {
    const p = await real(g, market, side);
    const c = await until(p, (x) => x.rows.length && !/OddsHub|No veo|Abre/.test(x.say), market + ' ' + side);
    assert.deepEqual(c.rows.map((r) => r.n.replace(/^.* (?=[+-])/, '') + ' ' + r.o), [g.want[i]]);
    if (i === 1) { assert.match(best(c), /^Menos/); await shot(p, name); }
    assert.deepEqual(p.errs, []);
    await p.close();
  }
});
test('Winamax: abre la lista y «Más selecciones» una vez, y no pulsa ninguna cuota', async () => {
  for (const [market, side, n, sample] of [['Totals', 'a', 12, 'Más 154,5 2,10'], ['Spread', 'b', 5, '+5,5 1,80']]) {
    const p = await real(WINA, market, side);
    const c = await until(p, (x) => x.src && x.rows.length >= Math.min(n, 5), 'todas las líneas');
    assert.deepEqual(await p.evaluate(() => [pressed, bets]), [['lista', 'más'], 0]);
    const more = await p.evaluate(() => { const b = document.querySelector('#osc-card').shadowRoot.querySelector('.more'); if (b && !b.hidden && /líneas/.test(b.textContent)) b.click(); return true; });
    const all = await until(p, (x) => x.rows.some((r) => (r.n.replace(/^.* (?=[+-])/, '') + ' ' + r.o) === sample), sample);
    assert.equal(more && all.rows.length, n, JSON.stringify(all.rows));
    await shot(p, 'winamax-' + market);
    // back to the slider by you: it stays
    await p.evaluate((t) => { [...document.querySelectorAll('.IiKRJ')].find((r) => r.querySelector('.jLgdGi').textContent === t).querySelector('.tabs-wrapper').children[1].onclick(); }, market === 'Totals' ? 'Número total de puntos' : 'Hándicap de puntos (handicap)');
    await p.waitForTimeout(2000);
    assert.deepEqual(await p.evaluate(() => [pressed.length, bets]), [2, 0]);
    assert.deepEqual(p.errs, []);
    await p.close();
  }
});
test('Winamax: mientras cambia una cuota, la nueva y no la de antes', async () => {
  const p = await ctx.newPage(); await p.goto('https://www.winamax.es' + WINA.path);
  await p.addScriptTag({ content: fs.readFileSync(path.join(EXT, 'lines.js'), 'utf8') });
  const run = () => p.evaluate((w) => { const chances = {}; for (let h = -200; h <= 200; h += 0.5) chances[h] = [0.7, 0]; return OHLines.scan({ kind: 'total', side: 'a', market: 'Totals', home: w.home, away: w.away, hdp: 148.5, chances }).rows.map((r) => [r.hdp, r.odds]); }, WINA);
  assert.deepEqual(await run(), [[148.5, 1.23]]);          // the match's: neither a team's (75,5) nor a quarter's (35,5)
  await p.evaluate(() => { for (const v of document.querySelectorAll('.odd-button-value')) { const s = v.lastElementChild.cloneNode(true); if (s.textContent === '1,23') { s.textContent = '1,30'; v.prepend(s); } } });
  assert.deepEqual(await run(), [[148.5, 1.23]]);
  await p.close();
});
test('Betfair: cambia la cuota, la línea, la versión del mercado, y el boleto', async () => {
  const p = await real(REAL.Betfair, 'Totals', 'b');
  await until(p, (x) => best(x) === 'Menos 146,5', 'líneas');
  await p.locator('[data-testid="pebble-cardgroup"]:has(h3:text-is("Total de puntos")) button:has(span:text-is("Menos de")) [class*="labelContainer"] span').evaluate((e) => { e.textContent = '1.95'; });
  await until(p, (x) => x.rows[0] && x.rows[0].o === '1,95', 'la cuota', 1500);
  await p.evaluate(() => { for (const e of document.querySelectorAll('[class*="handicapLabel"]')) if (e.textContent === '+146.5') e.textContent = '+147.5'; });
  await until(p, (x) => x.rows[0] && x.rows[0].n === 'Menos 147,5', 'la línea', 1500);
  // another version of the card (a half) isn't the match's
  const chips = (on) => p.evaluate((on) => {
    const b = [...document.querySelectorAll('button[class*="pebbleContainer"]')].find((x) => /Puntos totales/.test(x.textContent)), base = '_73f692d46fddfae4-pebbleContainer', a = ' _73f692d46fddfae4-active';
    const h = b.parentElement.querySelector('.half') || Object.assign(b.cloneNode(true), { innerHTML: '<span>1.ª mitad</span>' });
    b.className = base + (on ? '' : a); h.className = 'half ' + base + (on ? a : ''); b.after(h);
  }, on);
  await chips(true);
  await until(p, (x) => /cerrado o no está a la vista/.test(x.say) && !best(x), 'la mitad no', 4000);
  await chips(false);
  await until(p, (x) => best(x) === 'Menos 147,5', 'otra vez el partido', 4000);
  // the slip, with its line written the same way
  await p.evaluate(() => { const d = document.createElement('article'); d.innerHTML = '<span class="x-title">Menos de +147.5</span><span class="x-subtitle">Total de puntos</span><input aria-label="Cuotas" value="1.95" readonly><input id="SIMPLE_SELECTION:[1-2]" aria-label="Cantidad apostada">'; document.body.append(d); });
  assert.match((await until(p, (x) => /En tu boleto/.test(x.src), 'boleto')).src, /147,5/);
  assert.deepEqual(p.errs, []);
  await p.close();
});

// Kambi's real answer (kambi_lineas.json): 14 totals and 13 handicaps; its page shows one of each
const LINES = () => JSON.parse(fs.readFileSync(path.join(__dirname, 'kambi_lineas.json'), 'utf8'));
for (const name of ['Paf', 'Speedybet']) test('Slider de ' + name + ': todas las líneas, sin moverlo', async () => {
  const g = { ...REAL[name], total: 167.5, hcp: -2.5 }, was = REAL[name].pin;
  REAL[name].pin = [172.5, -5.5];                         // Pinnacle higher: the overs have value
  Object.assign(kambi, { asked: [], fail: 0, data: LINES(), html: fs.readFileSync(path.join(__dirname, REAL.Paf.file), 'utf8').replaceAll('173.5', '167.5').replace('1.80</div></div></div></div></button></div><div class="KambiBC-outcomes-list__column"><button type="button" class="sc-aXZVg KambiBC-betty-outcome"><div class="sc-gEvEer"><div class="sc-eqUAAy"><div class="sc-fqkvVR">Panathinaikos</div><div class="sc-dcJsrY">+3.5', '1.85</div></div></div></div></button></div><div class="KambiBC-outcomes-list__column"><button type="button" class="sc-aXZVg KambiBC-betty-outcome"><div class="sc-gEvEer"><div class="sc-eqUAAy"><div class="sc-fqkvVR">Panathinaikos</div><div class="sc-dcJsrY">+2.5').replaceAll('>-3.5<', '>-2.5<').replaceAll('>+3.5<', '>+2.5<') });
  const more = (p) => p.evaluate(() => { const b = document.querySelector('#osc-card').shadowRoot.querySelector('.more'); if (!b.hidden && /líneas/.test(b.textContent)) b.click(); });
  const odds = (id, type) => Object.fromEntries(kambi.data.betOffers.filter((b) => b.criterion.id === id).map((b) => b.outcomes.find((o) => o.type === type)).map((o) => [o.line / 1000, o.odds / 1000]));
  const es = (n) => String(n).replace('.', ',');
  try {
    let p = await real(g, 'Totals', 'a');
    await until(p, (x) => x.rows.length > 1, 'las del slider');
    await more(p);
    const want = odds(1001159509, 'OT_OVER');
    let c = await until(p, (x) => x.rows.length > 6, 'todas');
    for (const x of c.rows) { const h = parseFloat(x.n.replace('Más ', '').replace(',', '.')); assert.equal(x.o, h === 167.5 ? '1,77' : want[h].toFixed(2).replace('.', ','), x.n); }
    assert.equal(c.rows.filter((x) => x.n === 'Más 167,5').length, 1);
    assert.match(c.rows.find((x) => x.best).tag, /muevo el slider/);
    assert.equal(kambi.asked[0].path, '/offering/v2018/' + (name === 'Paf' ? 'pafes' : 'pafspeedybetes') + '/betoffer/event/1028562685.json');
    await shot(p, 'slider-' + name);
    if (name === 'Paf') {
      // you move the slider to the best one: it is the page's now, once
      const top = c.rows.find((x) => x.best).n.replace('Más ', '').replace(',', '.'), n = c.rows.length;
      await p.evaluate(([h, o]) => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); for (let x = w.nextNode(); x; x = w.nextNode()) if (x.nodeValue === '167.5') x.nodeValue = h; else if (x.nodeValue === '1.77') x.nodeValue = o[0]; else if (x.nodeValue === '1.83') x.nodeValue = o[1]; },
        [top, [want[top].toFixed(2), odds(1001159509, 'OT_UNDER')[top].toFixed(2)]]);
      c = await until(p, (x) => (x.rows.find((r) => r.best) || {}).tag === 'Apuesta a esta', 'ya a la vista', 3000);
      assert.equal(c.rows.length, n);
      // asked every 3 s; told to wait, it waits
      kambi.asked = []; await p.waitForTimeout(6500);
      assert.ok(kambi.asked.length >= 2 && kambi.asked.length <= 3, kambi.asked.length + ' en 6,5 s');
      assert.ok(kambi.asked.every((x) => !x.cookie));
      kambi.fail = 429; await p.waitForTimeout(3500);
      kambi.asked = []; await p.waitForTimeout(5000);
      assert.equal(kambi.asked.length, 0);
      await until(p, (x) => x.rows.length === 1, 'viejas: fuera', 9000);
    } else {
      // the casa closes the market, here and there: nothing to bet
      for (const b of kambi.data.betOffers) b.suspended = true;
      await p.evaluate(() => { document.querySelectorAll('.KambiBC-bet-offer-category__subcategories').forEach((x) => { x.innerHTML = ''; }); });
      c = await until(p, (x) => /cerrado/.test(x.say), 'cerrado');
      assert.ok(!best(c) && !c.copy);
      kambi.data = LINES();
      await p.close();
      p = await real(g, 'Spread', 'b');
      await until(p, (x) => x.rows.length > 1, 'hándicap');
      await more(p);
      c = await until(p, (x) => x.rows.length > 6, 'hándicap, todas');
      const two = odds(1001159512, 'OT_TWO');
      for (const x of c.rows) { const h = parseFloat(x.n.replace(/^.* /, '').replace(',', '.')); assert.equal(x.o, h === 2.5 ? '1,82' : two[h].toFixed(2).replace('.', ','), x.n); }
    }
    assert.deepEqual(p.errs, []);
    await p.close();
  } finally { REAL[name].pin = was; Object.assign(kambi, { data: null, html: '', fail: 0 }); }
});
test('Slider: ni equipos, ni cuartos, ni mitades, ni el equipo cambiado', async () => {
  const p = await ctx.newPage(); await p.goto('https://www.winamax.es/x');
  await p.addScriptTag({ content: fs.readFileSync(path.join(EXT, 'lines.js'), 'utf8') });
  const run = (w, data = LINES()) => p.evaluate(([w, d]) => { const chances = {}; for (let h = -200; h <= 200; h += 0.5) chances[h] = [0.5, 0]; return OHLines.kambi(d, { chances, ...w }).map((x) => [x.hdp, x.odds]); }, [w, data]);
  const T = { kind: 'total', side: 'a', market: 'Totals', home: 'Dubai', away: 'Panathinaikos' }, H = { ...T, kind: 'spread', market: 'Spread' };
  assert.ok((await run(T)).every(([h]) => h > 160 && h < 175));
  assert.ok((await run({ ...T, market: 'Totals HT' })).every(([h]) => h > 75 && h < 95));
  assert.equal((await run({ ...T, market: 'Totals HT' })).length, 1);
  const a = await run(H), swapped = await run({ ...H, home: 'Panathinaikos', away: 'Dubai', side: 'b' });
  assert.ok(a.length > 5);
  assert.deepEqual(swapped.map(([h, o]) => [-h, o]).sort((x, y) => x[0] - y[0]), a);
  assert.deepEqual(await run({ ...H, home: 'Real Madrid', away: 'Barcelona' }), []);
  const shut = LINES(); shut.betOffers.forEach((b) => { b.outcomes[0].status = 'SUSPENDED'; });
  assert.deepEqual(await run(T, shut), []);
  await p.close();
});

test('Paf: abre «Partido» una vez, señala el slider, y no pulsa nada más', async () => {
  const g = { ...REAL.Paf, total: 167.5 }, was = REAL.Paf.pin;
  REAL.Paf.pin = [172.5, -5.5];
  Object.assign(kambi, { asked: [], fail: 0, data: LINES(), html: fs.readFileSync(path.join(__dirname, REAL.Paf.file), 'utf8').replaceAll('173.5', '167.5') });
  const state = (p) => p.evaluate(() => ({ pressed, open: [...document.querySelectorAll('[aria-expanded="true"] h2')].map((x) => x.textContent.trim()) }));
  try {
    let p = await real(g, 'Totals', 'a');
    await p.waitForFunction(() => document.querySelector('.KambiBC-slider'), null, { timeout: 9000 });
    const c = await until(p, (x) => /muevo el slider/.test((x.rows.find((r) => r.best) || {}).tag), 'la mejor, en el slider');
    assert.deepEqual((await state(p)).open, ['Partido']);
    // the slider's box is framed (the frame is in a closed shadow root: seen by where it is on a click)
    await p.locator('#osc-card .ln.best').click();
    await p.waitForTimeout(700);
    assert.ok(await p.evaluate(() => { const b = document.querySelector('.KambiBC-slider-container').getBoundingClientRect(); return b.top > 0 && b.bottom < innerHeight; }), 'a la vista');
    await shot(p, 'seccion');
    await until(p, (x) => /mueve tú el slider/.test((x.rows.find((r) => r.best) || {}).tag), 'esta página no lo mueve', 9000);
    // folded by you: it stays folded
    await p.locator('button:has(h2:text("Partido"))').click();
    await p.waitForTimeout(2500);
    const s = await state(p);
    assert.deepEqual(s.open, []);
    assert.equal(s.pressed.length, 2, s.pressed.join(' | '));   // the extension's, and yours
    assert.ok(c.rows.length > 1);
    assert.deepEqual(p.errs, []);
    await p.close();
    // the first half's: its own section
    p = await real(g, 'Totals HT', 'a');
    await p.waitForFunction(() => document.querySelector('.KambiBC-slider'), null, { timeout: 9000 });
    assert.deepEqual((await state(p)).open, ['Primer tiempo']);
    await p.close();
  } finally { REAL.Paf.pin = was; Object.assign(kambi, { data: null, html: '', fail: 0 }); }
});
test('Los números del slider no son líneas ni cuotas', async () => {
  const p = await ctx.newPage(); await p.goto('https://www.winamax.es/x');
  await p.setContent(fs.readFileSync(path.join(__dirname, REAL.Paf.file), 'utf8'));
  await p.addScriptTag({ content: fs.readFileSync(path.join(EXT, 'lines.js'), 'utf8') });
  const r = await p.evaluate(() => {
    document.querySelector('.KambiBC-bet-offer-category__subcategories').remove();       // only the slider's section
    OHLines.section({ kind: 'spread', market: 'Spread' }).button.click();
    const chances = {}; for (let h = -20; h <= 20; h += 0.5) chances[h] = [0.5, 0];
    const w = { market: 'Spread', kind: 'spread', home: 'Dubai', away: 'Panathinaikos', hdp: -3.5, chances };
    return ['a', 'b'].map((side) => { const x = OHLines.scan({ ...w, side }); return [x.rows.map((y) => [y.hdp, y.odds]), x.why.length]; }).concat([[!!OHLines.slider(w), !!OHLines.slider({ kind: 'total', market: 'Totals HT' })]]);
  });
  assert.deepEqual(r, [[[[-3.5, 1.8]], 0], [[[-3.5, 1.82]], 0], [true, false]]);
  await p.close();
});

for (const [name, market, side] of [['Paf', 'Totals', 'a'], ['Speedybet', 'Spread', 'a'], ['Speedybet', 'Spread', 'b']]) test('Mover el slider, ' + name + ' ' + market + ' ' + side + ': solo al pulsar la línea, y a esa', async () => {
  const g = { ...REAL[name], total: 167.5, hcp: -2.5 }, was = REAL[name].pin, data = LINES();
  REAL[name].pin = [172.5, side === 'a' ? -7.5 : 1.5];
  const ladder = { overunder: {}, handicap: {} };
  for (const b of data.betOffers) { const k = { 1001159509: 'overunder', 1001159512: 'handicap' }[b.criterion.id]; if (k) ladder[k][b.outcomes.find((o) => /OVER|ONE/.test(o.type)).line / 1000] = b.outcomes.map((o) => o.odds / 1000); }
  Object.assign(kambi, { asked: [], fail: 0, data, html: fs.readFileSync(path.join(__dirname, REAL.Paf.file), 'utf8').replaceAll('173.5', '167.5').replaceAll('>-3.5<', '>-2.5<').replaceAll('>+3.5<', '>+2.5<').replace('window.pressed = [];', 'window.pressed = []; window.LADDER = ' + JSON.stringify(ladder) + ';') });
  const kind = market === 'Totals' ? 'overunder' : 'handicap';
  const at = (p) => p.evaluate((k) => { const i = document.querySelector('input[aria-label^="' + k + '"]'); return i && { v: +i.value, txt: [...i.closest('li').querySelectorAll('.KambiBC-betty-outcome')].map((x) => x.textContent) }; }, kind);
  try {
    const p = await real(g, market, side);
    await p.waitForFunction(() => document.querySelector('.KambiBC-slider'), null, { timeout: 9000 });
    let c = await until(p, (x) => /muevo el slider/.test((x.rows.find((r) => r.best) || {}).tag), 'la mejor, en el slider');
    const start = await at(p);
    await p.waitForTimeout(1500);
    assert.deepEqual(await at(p), start, 'no se mueve solo');
    const top = c.rows.find((r) => r.best), line = parseFloat(top.n.replace(/^.* /, '').replace(',', '.')), goal = side === 'b' ? -line : line;
    await p.locator('#osc-card .ln.best').click();
    c = await until(p, (x) => x.rows.some((r) => r.n === top.n && /^(Apuesta a esta|Elegida por ti)$/.test(r.tag)), 'a la vista', 5000);
    const now = await at(p);
    assert.equal(now.v, goal);
    assert.ok(now.txt[side === 'a' ? 0 : 1].includes(top.o.replace(',', '.')), now.txt + ' / ' + top.o);
    assert.deepEqual(await p.evaluate(() => pressed.map((x) => x.replace(/\s*\d+$/, ''))), ['Partido'], 'ninguna cuota pulsada');
    if (market === 'Totals') {
      // you had folded the section: another line opens it again; a page that doesn't answer: it says so
      await p.locator('button:has(h2:text("Partido"))').click();
      await until(p, (x) => x.rows.some((r) => r.n === 'Más 169,5'), 'otra');
      await p.locator('#osc-card .ln', { hasText: '169,5' }).click();
      await p.waitForFunction(() => { const i = document.querySelector('input[aria-label^="overunder"]'); return i && i.value === '169.5'; }, null, { timeout: 5000 });
      await until(p, (x) => x.rows.some((r) => r.n === 'Más 169,5' && r.tag === 'Elegida por ti'), 'elegida');
      await p.evaluate(() => { window.STUCK = true; });
      await p.locator('#osc-card .ln', { hasText: '171,5' }).click();
      await until(p, (x) => x.rows.some((r) => r.n === 'Más 171,5' && /mueve tú el slider/.test(r.tag)), 'lo dice', 8000);
    }
    assert.deepEqual(p.errs, []);
    await p.close();
  } finally { REAL[name].pin = was; Object.assign(kambi, { data: null, html: '', fail: 0 }); }
});

test('OddsHub pide esperar desde el principio: dice qué apuesta es, y va con lo que traía la alerta', async () => {
  const name = (p) => p.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.bet').textContent), ref = (p) => p.evaluate(() => { const r = document.querySelector('#osc-card').shadowRoot.querySelector('.ref'); return r.style.display === 'none' ? '' : r.textContent; });
  const fail = async (p) => { oh.fail = 429; await until(p, (x) => /pide esperar/.test(x.say), 'espera', 30000); };
  // nothing read before: the bet, its odds and its fair, though there is no line
  let p = await open('<p>Sin mercados</p>');
  oh.fail = 429;
  await sw.evaluate(async () => { const { pendingBet: b } = await chrome.storage.local.get('pendingBet'); await chrome.storage.local.set({ pendingBet: { ...b, ts: Date.now() } }); });
  await p.reload();
  await fail(p);
  assert.equal(await name(p), 'OVER Más de 177,5 puntos');
  if (!(await card(p)).rows.length) assert.match(await ref(p), /Alerta 1[.,]85 · fair 1[.,]6/);
  await shot(p, 'espera');
  await p.close();
  for (const [market, side, want] of [['Totals', 'b', 'UNDER Menos de 177,5 puntos'], ['Spread', 'b', 'HÁNDICAP Boston Celtics -2,5']]) {
    p = await open('<p>Sin mercados</p>', { market, side });
    oh.fail = 429;
    await sw.evaluate(async ([m]) => { const { pendingBet: b } = await chrome.storage.local.get('pendingBet'); if (m === 'Spread') b.live.hdp = 2.5; await chrome.storage.local.set({ pendingBet: { ...b, ts: Date.now() } }); }, [market]);
    await until(p, () => true, 'la tarjeta');
    await p.waitForTimeout(600);
    assert.equal(await name(p), want);
    if (market === 'Spread') await shot(p, 'espera-handicap');
    await p.close();
  }
  // with what «📡 Alertas» had read: the page's lines, the best one and its stake; until it is old
  p = await open(MARKET);
  oh.fail = 429;
  await sw.evaluate(async () => {
    const { pendingBet: b } = await chrome.storage.local.get('pendingBet'), chances = {};
    for (let h = 165; h < 190; h += 0.5) chances[h] = [0.6, 0, 0];
    await chrome.storage.local.set({ pendingBet: { ...b, ts: Date.now(), line: { ...b.line, chances, at: Date.now() } } });
  });
  const c = await until(p, (x) => x.rows.length === 3 && best(x) === 'Más 179,5' && x.copy, 'las líneas de la casa', 4000);
  assert.match(c.res, /€/);
  assert.equal(await name(p), 'OVER Más de 179,5 puntos');
  await shot(p, 'espera-lineas');
  const old = await until(p, (x) => x.dim, 'viejos', 26000);
  assert.ok(!best(old) && !old.copy);
  assert.match(await name(p), /^OVER Más de 17\d,5 puntos$/);
  assert.deepEqual(p.errs, []);
  await p.close();
  oh.fail = 0;
  for (const o of ctx.pages()) if (/oddshub/.test(o.url())) await o.reload();
});

test('Los recuadros verdes: la mejor línea, a la vista; sin valor, la que abriste; y tu scroll es tuyo', async () => {
  let p = await open('<div style="height:1500px"></div>' + MARKET + '<div style="height:1500px"></div>');
  let c = await until(p, (x) => best(x), 'la mejor');
  await frames(p, new RegExp(best(c).replace('Más ', 'Más de ')), 'la mejor');
  await p.waitForTimeout(900);
  await p.evaluate(() => scrollTo(0, 0));
  // the odds move, none is worth it: the one opened (177,5), without moving the page
  await p.evaluate(() => { for (const [i, o] of ['1,60', '1,66', '1,72'].entries()) { const l = document.querySelectorAll('#t .l')[i].querySelectorAll('b'); l[0].textContent = o; l[1].textContent = '2,05'; } });
  c = await until(p, (x) => x.rows.length === 3 && !best(x), 'sin valor');
  await p.waitForTimeout(1000);
  assert.equal(await p.evaluate(() => scrollY), 0);
  await p.evaluate(() => document.querySelector('#t').scrollIntoView({ block: 'center' }));
  await frames(p, /Más de 177,5 ?1,60/, 'la que abriste');
  assert.deepEqual(p.errs, []); await p.close();
  // Winamax opens its list first: the page goes to the line after that
  p = await real(WINA, 'Totals', 'a');
  c = await until(p, (x) => x.rows.length >= 5 && best(x), 'la lista');
  await p.waitForTimeout(2500);
  c = await card(p);
  await frames(p, new RegExp(best(c).replace('Más ', '')), 'Winamax');
  assert.deepEqual(p.errs, []); await p.close();
});
