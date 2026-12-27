// Sportium on its real markup (sportium_partido.html): the lines of the match's page, the slip's
// line, odds and stake, the receipt, the balance; and the alert marked «Ya apostada» by itself.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension'), HTML = fs.readFileSync(path.join(__dirname, 'sportium_partido.html'), 'utf8');
const URL_ = 'https://www.sportium.es/apuestas/inplay/events/20032103';
let ctx, dir, id, sw, body = HTML;
// OddsHub: Pinnacle's line of the match
function odds(r) {
  const u = new URL(r.request().url()), json = (d) => r.fulfill({ contentType: 'application/json', body: JSON.stringify(d) }), at = new Date().toISOString();
  if (u.host !== 'oddshub.io') return r.fulfill({ status: 404, body: '' });
  if (u.pathname === '/api/odds/90') return json({ id: 90, home: 'Dubai', away: 'Panathinaikos', status: 'live', sport: { slug: 'basketball' }, bookmakers: { Pinnacle: [
    { name: 'Totals', updatedAt: at, odds: [{ hdp: 155.5, over: 1.9, under: 1.9 }] }, { name: 'Spread', updatedAt: at, odds: [{ hdp: 1.5, home: 1.9, away: 1.9 }] }] } });
  return u.pathname.startsWith('/api/') ? json(u.pathname === '/api/events' ? [] : {}) : r.fulfill({ contentType: 'text/html', body: '<title>OddsHub</title>' });
}
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_sp_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8');
  fs.writeFileSync(b, src.replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 },
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
  await ctx.route(/^https?:\/\//, (r) => (/^www\.(sportium|versus)\.es$/.test(new URL(r.request().url()).host) ? r.fulfill({ contentType: 'text/html; charset=utf-8', body }) : odds(r)));
  await (await ctx.newPage()).goto('https://oddshub.io/');
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const get = (k) => sw.evaluate((k) => chrome.storage.local.get(k).then((o) => o[k]), k);
async function open(market = 'Spread', side = 'a', over = {}) {
  for (const x of ctx.pages()) if (/sportium|versus/.test(x.url())) await x.close();
  await sw.evaluate(async ([market, side, over]) => {
    await chrome.storage.local.remove(['cardPos', 'overlayMin', 'overlayDismissed', 'bookieReading', 'bookieStatus']);
    const total = market === 'Totals', hdp = total ? 155.5 : 2.5, fairs = {};
    for (let h = total ? 140 : -12; h <= (total ? 170 : 12); h += 0.5) fairs[h] = 1.6;
    await chrome.storage.local.set({ pendingBet: { bookie: 'sportium', live: { id: 90, home: 'Dubai', away: 'Panathinaikos', sport: 'basketball', on: true, market, side, hdp, scores: null, clock: 'Q3' }, fair: 1.6, price: 1.85, eventId: null,
      href: 'https://www.sportium.es/apuestas', host: 'www.sportium.es', bookName: 'Sportium ES', match: 'Dubai v Panathinaikos', bet: 'x', ts: Date.now(), line: { kind: total ? 'total' : 'spread', side, hdp, goals: false, fairs },
      rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 8, unit: 10, push: 0 }, ...over } });
  }, [market, side, over]);
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  await p.goto(over.at || URL_);
  return p;
}
const side = (p, t, edit) => p.evaluate(([t, edit]) => { const s = document.querySelector('#side'); let h = t ? document.querySelector('#' + t).innerHTML : ''; for (const [a, b] of edit || []) h = h.replaceAll(a, b); s.innerHTML = h; }, [t, edit]);
async function until(f, what, ms = 8000) { let v; for (const t = Date.now(); Date.now() - t < ms;) { v = await f(); if (v) return v; await new Promise((r) => setTimeout(r, 100)); } assert.fail(what + ' ' + JSON.stringify([await get('bookieStatus'), await get('bookieReading')])); }
const reading = (f, what) => until(async () => { const r = await get('bookieReading'); return r && f(r) ? r : null; }, what);
const src = (p) => p.evaluate(() => document.querySelector('#osc-card')?.shadowRoot.querySelector('.src')?.textContent || '');

test('Sportium: las líneas de su página', async () => {
  for (const [m, s, want] of [['Totals', 'a', ['Más 154,5 1,75', 'Más 155,5 1,87', 'Más 156,5 2,00']], ['Totals', 'b', ['Menos 154,5 2,00', 'Menos 155,5 1,87', 'Menos 156,5 1,75']], ['Spread', 'b', ['-1,5 1,75']]]) {
    const p = await open(m, s);
    const rows = await until(async () => { const r = await p.evaluate(() => [...(document.querySelector('#osc-card')?.shadowRoot.querySelectorAll('.ln') || [])].map((x) => x.querySelector('.nm').textContent.replace(/^.* (?=[+-])/, '') + ' ' + x.querySelector('.od').textContent)); return r.length ? r : null; }, m + s);
    assert.deepEqual(rows, want);
    assert.deepEqual(p.errs, []);
    await p.close();
  }
});

test('Sportium: la línea, la cuota y el importe del boleto', async () => {
  let p = await open();
  await until(async () => /boleto vac/.test(((await get('bookieStatus')) || {}).detail), 'boleto vacío');
  await side(p, 'slip');
  let r = await reading((x) => x.odds === 1.8, 'cuota');
  assert.deepEqual([r.bookie, r.slipHdp, !!r.placed], ['sportium', 2.5, false]);
  await until(async () => /En tu boleto: .*2,5/.test(await src(p)), 'tarjeta');
  await p.fill('#side input[data-testid="ta-StakeInput"]', '16,5');
  await reading((x) => x.betEuros === 16.5, 'importe');
  // the casa moves the line
  await side(p, 'slip', [['+2.5', '+3.5'], ['>1.80<', '>1.70<']]);
  await reading((x) => x.odds === 1.7 && x.slipHdp === 3.5, 'otra línea');
  if (process.env.SHOTS) await p.screenshot({ path: process.env.SHOTS + '/sportium.png' });
  // another match in the slip
  await side(p, 'slip', [['Dubai Basketball', 'KK Split'], ['Panathinaikos', 'BC Batumi']]);
  await until(async () => ((await get('bookieStatus')) || {}).state === 'otro-evento', 'otro partido');
  assert.deepEqual(p.errs, []);
  await p.close();
  // a total, as Sportium writes it («+de 153.5», with an invisible space in «-de»)
  for (const [s, txt] of [['a', '+de 155.5'], ['b', '-\u200bde 155.5']]) {
    p = await open('Totals', s);
    await until(async () => /boleto vac/.test(((await get('bookieStatus')) || {}).detail), 'boleto vacío');
    await side(p, 'slip', [['Dubai Basketball +2.5', txt]]);
    r = await reading((x) => x.odds === 1.8, txt);
    assert.equal(r.slipHdp, 155.5);
    await p.close();
  }
});

test('Sportium: el recibo, una vez y solo el de esta apuesta', async () => {
  const p = await open();
  const no = async (edit, what) => { await side(p, 'receipt', edit); await p.waitForTimeout(1300); assert.equal(await get('bookieReading'), undefined, what); };
  await p.waitForTimeout(500);
  await no([['Dubai Basketball v Panathinaikos', 'KK Split v BC Batumi'], ['Dubai Basketball +2.5', 'BC Batumi +2.5']], 'otro partido');
  await no([['BetInfoView-type-SGL', 'BetInfoView-type-DBL']], 'combinada');
  await no([['Dubai Basketball +2.5', '+de 155.5']], 'otro mercado');
  await no([['1.85', '3.10']], 'otra cuota');
  await side(p, 'receipt');
  const r = await reading((x) => x.placed, 'recibo');
  assert.deepEqual([r.odds, r.betEuros, r.pick], [1.85, 16, 'Dubai Basketball +2.5']);
  await p.waitForTimeout(1200);
  assert.equal((await get('bookieReading')).ts, r.ts, 'una vez');
  // left there, and another link opened: not that one's
  await sw.evaluate(async () => { const { pendingBet: b } = await chrome.storage.local.get('pendingBet'); await chrome.storage.local.remove('bookieReading'); await chrome.storage.local.set({ pendingBet: { ...b, ts: Date.now() } }); });
  await p.waitForTimeout(1500);
  assert.equal(await get('bookieReading'), undefined, 'el de antes');
  assert.deepEqual(p.errs, []);
  await p.close();
});

test('Sportium: el saldo, solo cuando se pide, sin tocar «En apuestas»', async () => {
  await sw.evaluate(() => chrome.storage.local.set({ inBets: { 'Sportium ES': 7 }, balances: {} }));
  let p = await ctx.newPage();
  await p.goto(URL_);
  await p.waitForTimeout(3500);
  assert.deepEqual(await get('balances'), {});
  await sw.evaluate(() => chrome.storage.local.set({ readRequest: { 'sportium.es': Date.now() } }));
  await until(async () => ((await get('balances')) || {})['Sportium ES'] === 31.4, 'saldo');
  assert.deepEqual(await get('inBets'), { 'Sportium ES': 7 });
  await p.close();
  await sw.evaluate(() => chrome.storage.local.remove('readRequest'));
});

test('La alerta se marca sola con el recibo, y las siguientes de ese mercado lo dicen, también al recargar', async () => {
  const a = await ctx.newPage(), errs = [];
  a.on('pageerror', (e) => errs.push(e.message));
  const start = async () => {
    await a.goto(`chrome-extension://${id}/alertas.html`);
    await a.waitForTimeout(400);
    await a.evaluate(() => {
      window.chime = () => {};
      window.ohLookup = async (q) => { const o = /Bulls/.test(JSON.stringify(q || '')), at = new Date().toISOString(), k = (name, h, x) => ({ name, updatedAt: at, lines: [{ hdp: h, a: x, b: x }] });
        return { event: { id: o ? 91 : 90, home: o ? 'Bulls' : 'Dubai', away: o ? 'Celtics' : 'Panathinaikos', sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
          books: { Pinnacle: [k('Totals', 155.5, 1.9), k('Spread', 2.5, 1.9)], 'Winamax ES': [k('Totals', 155.5, 2.4), k('Spread', 2.5, 2.4)] } }; };
    });
  };
  const send = (what, home = 'Dubai', away = 'Panathinaikos', ch = 'A') => a.evaluate(async ([w, h, v, c]) => { for (const x of cards) x.got -= 600e3; add('🏀 Euro\n' + h + ' vs ' + v + '\n' + w, Date.now(), false, c); for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100)); renderAll(); return document.getElementById('c-' + cards[0].id).closest('.grp').textContent; }, [what, home, away, ch]);
  await start();
  assert.doesNotMatch(await send('Handicap 1 (+2.5) bet365'), /Ya tienes apuesta/);
  // the bet, opened from the match's page: Sportium's receipt
  const p = await open();
  await p.waitForTimeout(500);
  await side(p, 'receipt');
  await a.waitForFunction(() => document.querySelector('#placedN').textContent === '1');
  assert.match(await a.textContent('#placed'), /Dubai – Panathinaikos.*Apostada: Sportium · Dubai Basketball \+2\.5 @1,85 · 16 €/);
  await p.close();
  const YA = /Ya tienes apuesta en este partido: Sportium · Dubai Basketball \+2\.5 @1,85 · 16 €/;
  assert.match(await send('Handicap 2 (-3.5) bet365'), YA, 'el otro lado');
  assert.match(await send('Handicap 1 (+4.5) bet365', undefined, undefined, 'B'), YA, 'otro canal');
  assert.match(await send('Total Over (155.5) bet365'), YA, 'otro mercado');
  assert.equal(await a.locator('#feed .card').count(), 3, 'todas siguen en la lista, con su valor');
  assert.doesNotMatch(await send('Handicap 1 (+2.5) bet365', 'Bulls', 'Celtics'), /Ya tienes apuesta/, 'otro partido');
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await a.setViewportSize({ width: w, height: 900 }); await a.screenshot({ path: process.env.SHOTS + '/ya-' + n + '.png' }); }
  // opened again: still known
  await start();
  assert.equal(await a.textContent('#placedN'), '1');
  assert.match(await send('Handicap 1 (+5.5) bet365'), YA, 'al recargar');
  // marked by hand, another bet on it: both
  await a.locator('.card [data-placed]').click();
  assert.match(await send('Handicap 2 (-5.5) bet365'), /en este partido: Dubai; Sportium/);
  // out of the list: the alerts still say it; the mark taken off: no more
  await a.locator('#placed [data-xbet]').first().click();
  assert.equal(await a.textContent('#placedN'), '1');
  assert.match(await a.textContent('.grp'), /en este partido: Dubai; Sportium/);
  await a.locator('#placed [data-unmark]').click();
  assert.doesNotMatch(await a.textContent('.grp'), /Sportium/);
  // one opened from OddsHub (no alert, no number of the match): said too, and gone with it
  const od = (l) => sw.evaluate((x) => chrome.storage.local.set({ splitParts: x }), l);
  await od([{ id: '5#1', ts: Date.now(), pendingTs: 5, match: 'Dubai v Panathinaikos', bet: 'Under 160.5', live: null, book: 'PAF', odds: 1.9, euros: 12, placed: true, alert: false },
    { id: '6#1', ts: Date.now(), pendingTs: 6, match: 'Bulls v Celtics', bet: 'Over 200.5', live: null, book: 'PAF', odds: 1.9, euros: 7, placed: true, alert: false }]);
  await a.waitForFunction(() => /en este partido: .*PAF · Under 160\.5 @1,90 · 12 €/.test(document.querySelector('.grp').textContent));
  assert.doesNotMatch(await a.textContent('.grp'), /200\.5/);
  await od([]);
  assert.deepEqual(errs, []);
  await a.close();
});

test('Sportium sale en las alertas, y «Apostar» abre su partido o, sin enlace, su página', async () => {
  const a = await ctx.newPage(), errs = [];
  a.on('pageerror', (e) => errs.push(e.message));
  await a.goto(`chrome-extension://${id}/alertas.html`);
  await a.waitForTimeout(400);
  const run = (link) => a.evaluate(async (link) => {
    const n = (window.n = (window.n || 100) + 1), at = new Date().toISOString(), k = (x) => [{ name: 'Totals', updatedAt: at, link, lines: [{ hdp: 155.5, a: x, b: 1.6, link }] }];
    window.chime = () => {};
    window.ohLookup = async (q, i, mine) => { window.asked = mine; return { event: { id: n, home: 'Dubai' + n, away: 'Panathinaikos' + n, sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
      books: { Pinnacle: k(1.9), 'Sportium ES': k(2.4) } }; };
    add('🏀 Euro\nDubai' + n + ' vs Panathinaikos' + n + '\nTotal Over (155.5) bet365', Date.now(), false, 'A');
    for (let t = 0; t < 40 && !cards[0].r; t++) await new Promise((r) => setTimeout(r, 100));
    const el = document.getElementById('c-' + cards[0].id), go = el.querySelector('a.go');
    return { asked: asked.includes('sportium'), book: el.querySelector('.bk').textContent, href: go.href, deep: go.dataset.deep };
  }, link);
  const ok = { asked: true, book: 'Sportium' };
  assert.deepEqual(await run(URL_), { ...ok, href: URL_, deep: '1' });
  for (const l of ['https://www.sportium.es/apuestas', 'https://www.sportium.es/', null]) assert.deepEqual(await run(l), { ...ok, href: 'https://www.sportium.es/apuestas', deep: '0' });
  assert.deepEqual(errs, []);
  await a.close();
});

// Versus is the same site: its slip and its receipt say a few things their own way
test('Versus: el boleto, el recibo, el saldo, y su fila en las alertas', async () => {
  const at = 'https://www.versus.es/apuestas/sports/basketball/events/36335454', over = { bookie: 'versus', at, host: 'www.versus.es', bookName: 'Versus ES', href: at };
  body = HTML.replace(/<span class="Balance__balance[^<]*<\/span>/, '') + '<span class="Balance__balance--20B cms-balance cms-balance-casino_gaming_balance">42,50 €</span>';
  let p = await open('Totals', 'a', over);
  await until(async () => /boleto vac/.test(((await get('bookieStatus')) || {}).detail), 'boleto vacío');
  await side(p, 'slip', [['Dubai Basketball +2.5', 'Más de 155.5'], ['Ganador con Handicap (Prórroga Incl.)', 'Total Puntos (incluida la prórroga)'], ['Simples', 'Sencillas']]);
  const r = await reading((x) => x.odds === 1.8, 'cuota');
  assert.deepEqual([r.bookie, r.name, r.slipHdp], ['versus', 'Versus', 155.5]);
  await side(p, 'receipt', [['Dubai Basketball +2.5', 'Más de 155.5'], ['Simple ', 'Sencilla '], ['Recibo Nº: ', 'Recibo: '], ['16,00', '0,25']]);
  const b = await reading((x) => x.placed, 'recibo');
  assert.deepEqual([b.odds, b.betEuros, b.pick], [1.85, 0.25, 'Más de 155.5']);
  await sw.evaluate(() => chrome.storage.local.set({ balances: {}, readRequest: { 'versus.es': Date.now() } }));
  await until(async () => ((await get('balances')) || {})['Versus ES'] === 42.5, 'saldo');
  await sw.evaluate(() => chrome.storage.local.remove(['readRequest', 'balances']));
  assert.deepEqual(p.errs, []);
  await p.close();
  body = HTML;
  const a = await ctx.newPage();
  await a.goto(`chrome-extension://${id}/alertas.html`);
  await a.waitForTimeout(300);
  const link = (book, href, live) => a.evaluate(([b, h, l]) => linkOf({ book: b, link: h }, [], l).href, [book, href, live]);
  assert.ok(await a.evaluate(() => books.includes('versus')));
  assert.equal(await link('Versus ES', at, true), at);
  assert.equal(await link('Versus ES', 'https://www.versus.es/', true), 'https://www.versus.es/apuestas');
  assert.equal(await link('Versus ES', at.replace('/apuestas', ''), false), at);
  // left at its home page: on to the match, once; without a match, to its bets
  for (const [href, end] of [[at.replace('/apuestas', ''), at], ['https://www.versus.es/', 'https://www.versus.es/apuestas']]) {
    p = await open('Totals', 'a', { ...over, at: 'https://www.versus.es/', href });
    await p.waitForURL(end);
    await p.goto('https://www.versus.es/'); await p.waitForTimeout(1500);
    assert.equal(p.url(), 'https://www.versus.es/', 'solo una vez');
    await p.close();
  }
  // PokerStars: «en-directo» only in play, and once
  const P = 'https://www.pokerstars.es/apuestas-deportivas/', E = 'eventos-deportivos/baloncesto/x/a-b';
  assert.deepEqual([await link('PokerStars ES', P + E, true), await link('PokerStars ES', P + E, false), await link('PokerStars ES', P + 'en-directo/' + E, true)], [P + 'en-directo/' + E, P + E, P + 'en-directo/' + E]);
  await a.close();
});
