// PokerStars' card markets: «tarjetas» copied every time, never over the stake, and the option
// framed whole (word and odds), apart from the title's frame.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension'), SHOTS = process.env.SHOTS;
const URL_ = 'https://www.pokerstars.es/apuestas-deportivas/eventos-deportivos/futbol/x/stoke-millwall';
const OH = `<title>OddsHub</title><table><tr data-row="1|Bookings|a|2.5|PokerStars ES" data-event-id="1"><td><button aria-label="Track: Millwall Under 2.5 Bookings at PokerStars ES">Track</button>
  <span aria-label="Price for Stoke v Millwall">fair <i>1.50</i></span></td>
  <td><a data-testid="bet-at" target="_blank" data-price="1.75" aria-label="Bet at PokerStars ES, opens in a new tab" href="${URL_}">PokerStars ES 1.75</a></td></tr></table>`;
// a market per row, as in the user's picture: its title, and each option with the word over the odds
const opt = (w, o) => `<div class="o"><div class="w"><span>${w}</span></div><div class="n"><span>${o}</span></div></div>`;
const row = (t, a, b) => `<div class="m"><div class="t"><b>${t}</b><p>Min - max: 1 - 30</p></div>${opt('MENOS', a)}${opt('MAS', b)}</div>`;
const CASA = `<title>Stoke - Millwall</title><style>body{font:12px sans-serif;margin:0}.m{display:flex;background:#f4f4f4;margin:8px 0;width:900px}.t{flex:1;min-width:0}.t b{display:block;padding:4px 0}.t p{margin:0}
  .o{width:46px;background:#ddd;text-align:center;margin-left:2px}.w{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}</style><div id="slip"></div><div id="find"></div><div id="list"></div><script>
  window.search = () => { list.innerHTML = ${JSON.stringify(row('EQUIPO 1: MAS/MENOS DE 2.5 PUNTOS POR TARJETAS (MAX. 2 POR JUGADOR)', '3.25', '1.30') + row('EQUIPO 2: MAS/MENOS DE 2.5 PUNTOS POR TARJETAS (MAX. 2 POR JUGADOR)', '1.75', '1.95'))}; };
  window.pick = () => { slip.innerHTML = '<div class="ticket-card-item-theme"><a href="/apuestas-deportivas/eventos-deportivos/futbol/x/stoke-millwall"><div>Stoke</div><div>Millwall</div></a><span>1.75 </span><button data-qa="ticket-delete-7">x</button></div>'; };</script>`;
let ctx, dir, sw, matchIs = 'pending';
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_ta_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const edit = (f, a, b) => { const p = path.join(dir, 'ext', f), s = fs.readFileSync(p, 'utf8'); assert.ok(s.includes(a), f); fs.writeFileSync(p, s.replace(a, b)); };
  edit('background.js', 'async function copyToClipboard(text) {', 'self.copied = []; self.fails = 0;\nasync function copyToClipboard(text) { if (self.fails > 0) { self.fails--; return false; } self.copied.push(text); return true;');
  edit('bookie.js', "const root = host.attachShadow({ mode: 'closed' });\n      root.innerHTML = '<style>.f{", "const root = host.attachShadow({ mode: 'open' }); host.id = 'osc-frames';\n      root.innerHTML = '<style>.f{");
  edit('bookie.js', "host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}");
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 600 }, deviceScaleFactor: SHOTS ? 2 : 1,
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url()), html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.pathname === '/api/odds/1') return r.fulfill({ contentType: 'application/json', body: JSON.stringify({ id: 1, status: matchIs }) });
    if (u.host === 'oddshub.io' && !u.pathname.startsWith('/api/')) return html(OH);
    if (u.host === 'www.pokerstars.es') return html(CASA);
    return r.fulfill({ status: 404, body: '' });
  });
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const copied = () => sw.evaluate(() => self.copied.splice(0));
async function until(f, ok, what, ms = 9000) { let v; for (const t = Date.now(); Date.now() - t < ms;) { v = await f().catch(() => null); if (v != null && ok(v)) return v; await new Promise((r) => setTimeout(r, 100)); } assert.fail(what + ': ' + JSON.stringify(v)); }
async function start() {
  for (const p of ctx.pages()) if (/^https/.test(p.url())) await p.close();
  await sw.evaluate(async () => { self.copied = []; self.fails = 0; await chrome.storage.local.clear(); await chrome.storage.local.set({ ohPlan: { bankroll: 100, kelly: 25, maxUnits: 5, unitValue: 10, currency: '€' } }); });
  const oh = await ctx.newPage();
  await oh.goto('https://oddshub.io/'); await oh.waitForTimeout(700);
  return oh;
}
async function press(oh) {
  await oh.bringToFront();
  const [tab] = await Promise.all([ctx.waitForEvent('page'), oh.locator('a[data-testid="bet-at"]').click()]);
  await tab.close();                                       // (its first request goes out before it can be answered here)
}
async function casa(fn, arg) {
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  if (fn) await p.addInitScript(`addEventListener('DOMContentLoaded', () => (${fn})(${JSON.stringify(arg)}))`);
  await p.goto(URL_); await p.waitForTimeout(1800);
  return p;
}

test('«tarjetas» se copia al pulsar el enlace y cada vez que se abre el partido', async () => {
  const oh = await start();
  await press(oh);
  assert.deepEqual(await copied(), ['tarjetas']);
  const p = await casa();
  assert.deepEqual(await copied(), ['tarjetas']);
  await p.reload(); await p.waitForTimeout(1800);
  assert.deepEqual(await copied(), ['tarjetas']);          // the same bet, opened again
  await p.waitForTimeout(1500);
  assert.deepEqual(await copied(), []);                    // once per visit, not all the time
  await press(oh);
  assert.ok((await copied()).includes('tarjetas'));
  // it couldn't be copied (the browser behind another window): tried again
  await sw.evaluate(() => { self.fails = 2; });
  await p.reload();
  assert.deepEqual(await until(copied, (c) => c.length, 'reintento'), ['tarjetas']);
  assert.deepEqual(p.errs, []);
});

test('Con la apuesta en el boleto queda copiado el stake, también al recargar', async () => {
  const oh = await start();
  await press(oh);
  const p = await casa();
  await copied();
  await p.evaluate(() => pick());
  const c = await until(copied, (x) => x.length, 'el stake');
  assert.match(c.at(-1), /^\d+([.,]\d+)?$/);
  await p.waitForTimeout(1500);
  await p.reload(); await p.waitForTimeout(2000);
  assert.ok(!(await copied()).includes('tarjetas'));
});

test('La opción se marca entera, con su cuota, y sin pisar el marco del título', async () => {
  const oh = await start();
  await press(oh);
  const p = await casa();
  await p.evaluate(() => search());
  const at = () => p.evaluate(() => {
    const r = document.querySelector('#osc-frames')?.shadowRoot, b = (e) => { const x = e.getBoundingClientRect(); return { l: x.left, t: x.top, r: x.right, b: x.bottom, w: x.width }; };
    if (!r) return null;
    return { h: b(r.querySelector('.h')), o: b(r.querySelector('.o')), opt: b(document.querySelectorAll('.m')[1].querySelector('.o')), title: b(document.querySelectorAll('.m')[1].querySelector('b')), min: b(document.querySelectorAll('.m')[1].querySelector('p')) };
  });
  const x = await until(at, (v) => v.o.w > 0, 'los marcos');
  if (SHOTS) await p.screenshot({ path: SHOTS + '/poker.png', clip: { x: 0, y: 0, width: 1000, height: 120 } });
  assert.ok(x.o.l < x.opt.l && x.o.r > x.opt.r && x.o.t < x.opt.t && x.o.b > x.opt.b, JSON.stringify(x));      // «MENOS» and 1.75
  assert.ok(x.o.r - x.o.l < 70, 'solo esa opción');
  assert.ok(x.h.t < x.title.t && x.h.b > x.min.b, '«Min - max» dentro, no tachado');
  assert.ok(x.h.l < x.title.l && x.h.r + 8 <= x.o.l + 0.5, JSON.stringify(x));                                     // the glows (4 + 4) don't touch
  assert.deepEqual(p.errs, []);
});

test('Con un buscador cerca de otras cuotas no cree que la apuesta esté en el boleto; y al ir a buscar se copia otra vez', async () => {
  const oh = await start();
  await press(oh);
  await copied();
  for (const box of ['<input type="text">', '<input type="text" placeholder="Encuentra un mercado">', '<input type="search" placeholder="Buscar">']) {
    const p = await casa((b) => { document.querySelector('#find').innerHTML = '<div>' + b + '</div><div><span>1.75</span><span>2.05</span></div>'; }, box);
    await p.waitForTimeout(2500);
    assert.deepEqual(await copied(), ['tarjetas'], box);
    // something else was copied meanwhile (another casa's stake): on the search box, the word again
    await p.click('#find input');
    assert.deepEqual(await until(copied, (c) => c.length, 'al pulsar el buscador'), ['tarjetas']);
    assert.equal(await p.evaluate(() => document.querySelector('#osc-card') ? 1 : 0), 1);
    const text = await p.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.rule').textContent);
    assert.ok(!/cuenta tarjetas|Pinnacle/.test(text), text);
    // the market already in sight: the search box is for something else
    await p.evaluate(() => { document.activeElement.blur(); search(); });
    await p.waitForTimeout(1800);
    await copied();
    await p.click('#find input'); await p.waitForTimeout(400);
    assert.deepEqual(await copied(), []);
    assert.deepEqual(p.errs, []);
    await p.close();
  }
});

test('En directo, el enlace de OddsHub pasa a «en-directo»; antes del partido, no', async () => {
  const LIVE = URL_.replace('/eventos-deportivos/', '/en-directo/eventos-deportivos/');
  for (const [is, want] of [['live', LIVE], ['pending', URL_]]) {
    matchIs = is;
    const oh = await start();
    await press(oh);
    await oh.waitForTimeout(500);
    const p = await casa();
    assert.equal(p.url(), want, is);
    await p.goto(URL_); await p.waitForTimeout(1500);
    assert.equal(p.url(), URL_, 'una sola vez');
    assert.deepEqual(p.errs, []);
  }
  matchIs = 'pending';
});
