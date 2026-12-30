// A bet placed from an alert, in the (real) tracker by itself: from the casa's receipt, with «La he
// metido» on its card, or from «📡 Alertas»; and the bot's stake rule in the extension.
const { test, before, after, beforeEach } = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension'), HTML = fs.readFileSync(path.join(__dirname, 'sportium_partido.html'), 'utf8');
const ALERT = '🔴🏀 Euro\n⏱ 3 - 02:00 Dubai 60:58 Panathinaikos\nHome Handicap (+2.5) Bet365\nPinnacle (-1.5)\nΔ 4.0 for 30s';
const CODERE = '<title>Dubai - Panathinaikos</title><h1>Dubai - Panathinaikos</h1><h3>Hándicap</h3><button>Dubai (+2,5)<b>1,95</b></button><button>Panathinaikos (-2,5)<b>1,75</b></button>';
// the receipts of other casas, as their markup is (bookie.js)
const RECIBOS = {
  'www.speedybet.es': ['kambi', 'Speedybet', '/betting#event/100123', `<div class="mod-KambiBC-betslip__receipt"><ul><li class="mod-KambiBC-receipt__outcome"><a href="#/event/100123">Dubai - Panathinaikos</a><span class="mod-KambiBC-receipt-outcome-item__odds">1.85</span></li></ul><span class="mod-KambiBC-betslip-receipt__stake">5.00€</span></div>`],
  'www.betfair.es': ['betfair', 'Betfair', '/sport/baloncesto/e-100123', `<div><h2>Apuesta realizada con éxito</h2><p>Dubai +2.5</p><p>Dubai - Panathinaikos</p><dl><dt>Cuotas</dt><dd>1.85</dd><dt>Cantidad apostada</dt><dd>5,00 €</dd></dl></div>`],
  'madrid.retabet.es': ['retabet', 'Retabet', '/evento/100123', `<div class="ticket__content--receipt"><div class="userbets__bet-item"><a class="jt_rbEvento" href="/evento/100123" title="Dubai - Panathinaikos">x</a><ul><li class="jop userbets__option" data-pr="1,85">Dubai</li></ul></div><div class="userbets__footer-item"><span class="userbets__stake-type">Importe apostado</span><span class="userbets__stake-price">5,00 €</span></div></div>`],
};
let ctx, dir, id, sw, py, tracker, base;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_at_'));
  const ext = path.join(dir, 'ext');
  fs.cpSync(EXT, ext, { recursive: true });
  const b = path.join(ext, 'bookie.js'), src = fs.readFileSync(b, 'utf8');
  fs.writeFileSync(b, src.replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  const mf = JSON.parse(fs.readFileSync(path.join(ext, 'manifest.json'), 'utf8'));
  mf.host_permissions.push('http://127.0.0.1/*');
  fs.writeFileSync(path.join(ext, 'manifest.json'), JSON.stringify(mf));
  py = spawn(process.env.PYTHON || 'python3', [path.join(__dirname, 'tracker.py')], { stdio: ['ignore', 'pipe', 'inherit'] });
  tracker = await new Promise((ok, no) => { let s = ''; py.stdout.on('data', (d) => { s += d; if (s.includes('\n')) ok(JSON.parse(s.split('\n')[0])); }); py.on('exit', (c) => no(new Error('tracker.py: ' + c))); });
  base = 'http://127.0.0.1:' + tracker.port;
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 },
    args: ['--disable-extensions-except=' + ext, '--load-extension=' + ext, '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
  await (await ctx.newPage()).goto('about:blank');
  await ctx.route(/^https:\/\//, (r) => {
    const u = new URL(r.request().url()), html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.host === 'www.sportium.es') return html(HTML);
    if (u.host === 'www.codere.es') return html(CODERE);
    if (RECIBOS[u.host]) return html('<h1>Dubai - Panathinaikos</h1><div id="side"></div>');
    if (u.pathname === '/api/odds/90') { const at = new Date().toISOString(); return r.fulfill({ contentType: 'application/json', body: JSON.stringify({ id: 90, home: 'Dubai', away: 'Panathinaikos', status: 'live', sport: { slug: 'basketball' },
      bookmakers: { Pinnacle: [{ name: 'Spread', updatedAt: at, odds: [{ hdp: 2.5, home: 1.6, away: 2.4 }] }] } }) }); }
    if (u.host === 'oddshub.io') return u.pathname.startsWith('/api/') ? r.fulfill({ contentType: 'application/json', body: u.pathname === '/api/events' ? '[]' : '{}' }) : html('<title>OddsHub</title>');
    return r.fulfill({ status: 404, body: '' });
  });
});
after(async () => { if (ctx) await ctx.close(); if (py) py.kill(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const post = async (p, body) => (await fetch(base + p, { method: 'POST', body: JSON.stringify(body) })).json();
const full = async () => (await fetch(base + '/_test/full')).json();
const get = (k) => sw.evaluate((k) => chrome.storage.local.get(k).then((o) => o[k]), k);
const set = (o) => sw.evaluate((o) => chrome.storage.local.set(o), o);
beforeEach(async () => {
  for (const x of ctx.pages()) if (x.url() !== 'about:blank') await x.close();
  await post('/_test/reset', {});
  await sw.evaluate(() => chrome.storage.local.clear());
  await set({ botCode: tracker.code });
  await (await ctx.newPage()).goto('https://oddshub.io/');
});
async function until(f, what, ms = 9000) { let v; for (const t = Date.now(); Date.now() - t < ms;) { v = await f(); if (v) return v; await new Promise((r) => setTimeout(r, 100)); } assert.fail(what + ' ' + JSON.stringify([await get('bookieStatus'), await sw.evaluate(() => chrome.storage.local.get('puts:sportium')), await get('betLog')])); }
const saved = (n, what) => until(async () => { const b = await full(); return b.length === n ? b : null; }, what);
const brief = (b) => [b.bookmaker, b.selection, b.line, b.odds, b.stake, b.tipster, b.state];

async function casa(host, over = {}, url) {
  await sw.evaluate(async ([host, over, text]) => {
    const fairs = {}; for (let h = -12; h <= 12; h += 0.5) fairs[h] = 1.6;
    await chrome.storage.local.set({ pendingBet: { bookie: /sportium/.test(host) ? 'sportium' : null, live: { id: 90, home: 'Dubai', away: 'Panathinaikos', sport: 'basketball', league: 'Euro', on: true, market: 'Spread', side: 'a', hdp: 2.5, scores: null, clock: 'Q3' },
      alert: { text, channel: '', key: '90|x' }, fair: 1.6, price: 1.85, eventId: null, href: 'https://' + host + '/apuestas', host, bookName: /sportium/.test(host) ? 'Sportium ES' : 'Codere ES', match: 'Dubai v Panathinaikos', bet: 'x', ts: Date.now(),
      line: { kind: 'spread', side: 'a', hdp: 2.5, goals: false, fairs }, rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 8, unit: 10, push: 0 }, ...over } });
  }, [host, over, ALERT]);
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  await p.goto('https://' + host + (url || /sportium/.test(host) ? url || '/apuestas/inplay/events/20032103' : '/partido'));
  await p.waitForTimeout(500);
  return p;
}
const side = (p, t, edit) => p.evaluate(([t, edit]) => { const s = document.querySelector('#side'); let h = t ? document.querySelector('#' + t).innerHTML : ''; for (const [a, b] of edit || []) h = h.replaceAll(a, b); s.innerHTML = h; }, [t, edit]);
const card = (p) => p.locator('#osc-card');
const put = (p) => card(p).locator('.put');

test('El recibo: guardada sola, una vez, con su cuota, importe y tipster; otro recibo, otra apuesta', async () => {
  const p = await casa('www.sportium.es');
  await side(p, 'receipt');
  const [b] = await saved(1, 'el recibo');
  assert.deepEqual(brief(b), ['Sportium', 'Dubai +2.5', 2.5, 1.85, 16, 'BetAlert', 'saved']);
  await until(async () => /✓ En el tracker \(BetAlert\)/.test(await put(p).textContent()), 'lo dice');
  // the page loaded again with its receipt still there: the same bet
  await p.reload(); await p.waitForTimeout(400);
  await side(p, 'receipt'); await p.waitForTimeout(1500);
  assert.equal((await full()).length, 1);
  // the same bet in the slip again, and placed: another one, though the numbers are the same
  await side(p, 'slip'); await p.waitForTimeout(3500); await until(async () => (await get('puts:sportium')).st === 'closed', 'en el boleto otra vez');
  await side(p, 'receipt');
  const two = await saved(2, 'otra vez');
  assert.deepEqual([two[1].odds, two[1].stake], [1.85, 16]);
  assert.deepEqual(p.errs, []);
});

for (const [host, [key, name, url, recibo]] of Object.entries(RECIBOS)) test('El recibo de ' + name + ': guardada; el de una apuesta anterior no cuenta para la siguiente', async () => {
  const over = { bookie: key, bookName: name + ' ES', eventId: '100123', href: 'https://' + host + url }, p = await casa(host, over, url);
  const show = (h) => p.evaluate((h) => { document.querySelector('#side').innerHTML = h; }, h);
  await show(recibo);
  assert.deepEqual(brief((await saved(1, 'recibo'))[0]), [name, 'Dubai +2.5', 2.5, 1.85, 5, 'BetAlert', 'saved']);
  await sw.evaluate(async () => { const { pendingBet: b } = await chrome.storage.local.get('pendingBet'); await chrome.storage.local.set({ pendingBet: { ...b, ts: Date.now() } }); });
  await p.waitForTimeout(1800);
  assert.equal((await full()).length, 1, 'el de antes');
  await show(''); await p.waitForTimeout(700); await show(recibo);
  await saved(2, 'el nuevo');
  assert.deepEqual(p.errs, []);
});

test('Otra alerta del mismo partido y línea: lo recuerda y pide su stake entero; la misma en otra casa, lo que falta', async () => {
  const at = async (key) => { const p = await casa('www.codere.es', { alert: { text: ALERT, channel: '', key } }); await until(async () => /EV \+17%/.test(await card(p).locator('.res').textContent()), 'su stake, con la cuota ya leída en la página'); await p.waitForTimeout(400);
    const out = [await card(p).locator('.res').textContent(), await card(p).locator('.split').textContent()]; if (process.env.SHOTS) await p.screenshot({ path: process.env.SHOTS + '/otra-' + key.slice(3) + '.png' }); assert.deepEqual(p.errs, []); await p.close(); return out; };
  const [whole, none] = await at('90|y');
  assert.equal(none, '');
  const p = await casa('www.sportium.es');
  await side(p, 'receipt', [['16,00', '5,00']]);
  await saved(1, 'la primera');
  await p.close();
  const [other, said] = await at('90|y');
  assert.equal(other, whole, 'entero');
  assert.match(said, /^Ya tienes apuesta en este partido: x, \d+ € en Sportium a 1,85$/);
  assert.match((await at('90|x'))[1], /^Ya llevas \d+ € en Sportium a 1,85/);
});

test('Una apuesta de OddsHub no va al tracker', async () => {
  const p = await casa('www.sportium.es', { alert: undefined, rule: undefined });
  await side(p, 'receipt');
  await until(async () => ((await get('bookieReading')) || {}).placed, 'leído');
  await p.waitForTimeout(500);
  assert.equal(await get('betLog'), undefined);
  assert.equal(await put(p).textContent(), '');
});

test('«La he metido» en una casa sin recibo: línea, cuota e importe, corregibles', async () => {
  const p = await casa('www.codere.es');
  await until(async () => /\+2,5/.test(await card(p).locator('.live').textContent()) && /1[.,]95/.test(await card(p).locator('.row input').inputValue()), 'la tarjeta');
  await put(p).getByText('La he metido').click();
  const v = (n) => put(p).locator('[name=' + n + ']');
  assert.deepEqual([await v('line').inputValue(), await v('odds').inputValue()], ['2,5', '1,95']);
  assert.ok(+(await v('eur').inputValue()) > 0, 'el importe recomendado');
  if (process.env.SHOTS) await p.screenshot({ path: process.env.SHOTS + '/metido.png' });
  await v('eur').fill('');
  await put(p).getByText('Guardar').click();
  assert.match(await put(p).textContent(), /Falta el importe/);
  await v('line').fill('+3,5'); await v('odds').fill('1,87'); await v('eur').fill('12,5');
  await v('eur').press('Enter');
  const [b] = await saved(1, 'a mano');
  assert.deepEqual(brief(b), ['Codere', 'Dubai +3.5', 3.5, 1.87, 12.5, 'BetAlert', 'saved']);
  await until(async () => /✓ En el tracker/.test(await put(p).textContent()), 'lo dice');
  if (process.env.SHOTS) await p.screenshot({ path: process.env.SHOTS + '/metido-ok.png' });
  await p.waitForTimeout(1500);
  assert.equal((await full()).length, 1);
  await put(p).getByText('He metido otra').click();
  await v('eur').fill('5'); await v('eur').press('Enter');
  await saved(2, 'otra');
  // the away side: its own handicap
  await p.close();
  const q = await casa('www.codere.es', { live: { id: 90, home: 'Dubai', away: 'Panathinaikos', sport: 'basketball', on: true, market: 'Spread', side: 'b', hdp: 2.5 }, line: null });
  await put(q).getByText('La he metido').click();
  assert.equal(await put(q).locator('[name=line]').inputValue(), '-2,5');
  await put(q).locator('[name=odds]').fill('1.75'); await put(q).locator('[name=eur]').fill('7'); await put(q).locator('[name=eur]').press('Enter');
  const c = (await saved(3, 'visitante'))[2];
  assert.deepEqual([c.selection, c.line, c.team_side], ['Panathinaikos -2.5', -2.5, 'away']);
  assert.deepEqual([...p.errs, ...q.errs], []);
});

test('Tras «La he metido», el recibo la corrige en vez de repetirla', async () => {
  const p = await casa('www.sportium.es');
  await put(p).getByText('La he metido').click();
  await put(p).locator('[name=eur]').fill('10'); await put(p).locator('[name=eur]').press('Enter');
  await saved(1, 'a mano');
  await side(p, 'receipt');
  await until(async () => (await full())[0].stake === 16, 'corregida');
  assert.equal((await full()).length, 1);
});

test('Sin conexión se guarda después; un código malo o un dato imposible, lo dice', async () => {
  await set({ botCode: 'http://127.0.0.1:9#x' });
  const p = await casa('www.sportium.es');
  await side(p, 'receipt');
  await until(async () => /Sin guardar aún en el tracker: sin conexión/.test(await put(p).textContent()), 'sin conexión');
  await set({ botCode: base + '#malo' }); await sw.evaluate(() => sendBets());
  await until(async () => /no acepta el código/.test(await put(p).textContent()), 'código');
  await set({ botCode: tracker.code }); await sw.evaluate(() => sendBets());
  assert.equal((await saved(1, 'después'))[0].stake, 16);
  await sw.evaluate(() => logBet('zz', { market: 'Corners' }));
  await until(async () => (await get('betLog')).some((e) => e.id === 'zz' && e.state === 'bad'), 'mala');
});

test('«📡 Alertas»: marca lo guardado, «Quitar marca» lo quita del tracker, y guarda lo marcado a mano', async () => {
  const s = await casa('www.sportium.es');
  await side(s, 'receipt');
  await saved(1, 'recibo');
  const a = await ctx.newPage(), errs = [];
  a.on('pageerror', (e) => errs.push(e.message));
  await a.goto(`chrome-extension://${id}/alertas.html`);
  const placed = a.locator('#placed');
  await until(async () => /Sportium · Dubai \+2,5 @1,85 · 16 €.*✓ En el tracker \(BetAlert\)/.test(await placed.textContent()), 'metida con la página cerrada');
  await placed.locator('[data-unmark]').click();
  await saved(0, 'fuera');
  await s.bringToFront(); await s.waitForTimeout(1500);      // its receipt is still there
  assert.deepEqual([(await full()).length, await a.textContent('#placedN')], [0, '0']);
  // marked by hand: the form
  await a.bringToFront();
  await a.evaluate(async (t) => {
    window.chime = () => {};
    window.ohLookup = async () => { const at = new Date().toISOString(), k = (h, x) => ({ name: 'Spread', updatedAt: at, lines: [{ hdp: h, a: x, b: x }] });
      return { event: { id: 90, home: 'Dubai', away: 'Panathinaikos', sport: 'basketball', league: 'Euro', status: 'live', date: at }, at: Date.now(), searched: [], others: [], books: { Pinnacle: [k(2.5, 1.9)], 'Winamax ES': [k(2.5, 2.4)] } }; };
    add(t, Date.now(), false, 'BetAlert LIVE'); for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100)); renderAll();
  }, ALERT);
  await a.locator('[data-placed]').first().click();
  // its pick, as if the alert was forwarded to the tracker's bot
  const pick = async () => (await (await fetch(base + '/_test/picks')).json());
  const [k] = await until(async () => { const x = await pick(); return x.length === 1 ? x : null; }, 'el pick');
  assert.deepEqual([k.channel, k.tipster, k.home, k.away, k.market, k.line, k.text], ['BetAlert LIVE', 'BetAlert', 'Dubai', 'Panathinaikos', 'Home Handicap (+2.5)', 2.5, ALERT]);
  await until(async () => /✓ Pick en el tracker \(BetAlert\)/.test(await placed.textContent()), 'lo dice');
  assert.equal((await full()).length, 0);
  await placed.getByText('Poner cuota e importe').click();
  const f = placed.locator('form');
  assert.equal(await f.locator('[name=line]').inputValue(), '2,5');
  await f.locator('[name=book]').selectOption('Winamax'); await f.locator('[name=odds]').fill('2,4');
  await a.waitForTimeout(1500);                                // the page is drawn again meanwhile
  await f.locator('button').click();
  assert.match(await placed.textContent(), /Falta el importe/);
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await a.setViewportSize({ width: w, height: 700 }); await a.screenshot({ path: process.env.SHOTS + '/form-' + n + '.png' }); }
  assert.deepEqual([await f.locator('[name=book]').inputValue(), await f.locator('[name=odds]').inputValue()], ['Winamax', '2,4']);
  await f.locator('[name=eur]').fill('20'); await f.locator('[name=eur]').press('Enter');
  const [b] = await saved(1, 'del formulario');
  assert.deepEqual(brief(b), ['Winamax', 'Dubai +2.5', 2.5, 2.4, 20, 'BetAlert', 'saved']);
  await until(async () => /Winamax · Dubai \+2,5 @2,40 · 20 €.*✓ En el tracker/.test(await placed.textContent()), 'lo dice');
  assert.deepEqual([b.pick_id, (await pick()).length], [k.id, 1]);
  await placed.locator('[data-unmark]').click();
  await saved(0, 'fuera');
  await until(async () => (await pick()).length === 0, 'el pick, también');
  assert.deepEqual(errs, []);
});

test('«Ya no está» quita esa cuota de la alerta hasta que OddsHub da otra', async () => {
  const a = await ctx.newPage(), errs = [];
  a.on('pageerror', (e) => errs.push(e.message));
  await a.goto(`chrome-extension://${id}/alertas.html`);
  await a.evaluate(async (t) => {
    window.chime = () => {};
    window.sent = []; window.toBot = (c) => { sent.push(c.rows.filter((r) => r.side === 'a').map((r) => r.book).sort()); };
    window.casas = { 'Winamax ES': 2.4, 'PAF ES': 2.3, 'Speedybet ES': 2.3 };
    window.ohLookup = async () => { const at = new Date().toISOString(), k = (h, x) => ({ name: 'Spread', updatedAt: at, lines: [{ hdp: h, a: x, b: 1.5 }] });
      return { event: { id: 90, home: 'Dubai', away: 'Panathinaikos', sport: 'basketball', league: 'Euro', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
        books: { Pinnacle: [{ name: 'Spread', updatedAt: at, lines: [{ hdp: 2.5, a: 1.9, b: 1.9 }] }], ...Object.fromEntries(Object.entries(casas).map(([b, x]) => [b, [k(2.5, x)]])) } }; };
    window.again = async () => { const c = cards[0]; while (c.busy) await new Promise((r) => setTimeout(r, 20)); await refresh(c); };
    add(t, Date.now(), false, 'BetAlert LIVE'); for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100));
  }, ALERT);
  const casasOf = () => a.locator('#feed .bet .bk').allTextContents(), off = (b) => a.locator('#feed .bet', { hasText: b }).locator('[data-off]').click();
  const now = () => a.evaluate(() => [cards[0].state, cards[0].done, sent.at(-1)]);
  assert.deepEqual(await casasOf(), ['Winamax', 'PAF · Speedybet']);
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await a.setViewportSize({ width: w, height: 700 }); await a.screenshot({ path: process.env.SHOTS + '/off-' + n + '.png' }); }
  // Kambi's two casas go together, also out of the bot's message; read again with the same price: still out
  await off('PAF');
  assert.deepEqual([await casasOf(), await now()], [['Winamax'], ['valor', false, ['Winamax ES']]]);
  if (process.env.SHOTS) { await a.setViewportSize({ width: 1000, height: 700 }); await a.screenshot({ path: process.env.SHOTS + '/off-quitada.png' }); }
  await a.evaluate(() => again());
  assert.deepEqual(await casasOf(), ['Winamax']);
  assert.match(await a.textContent('#feed'), /Quitadas: PAF · Speedybet \+2,5 @2,30/);
  // the last one too: the alert is still followed
  await off('Winamax');
  assert.deepEqual([await casasOf(), await now()], [[], ['sinvalor-ya', false, []]]);
  // another price at OddsHub: back; the others, not
  await a.evaluate(() => { casas['Winamax ES'] = 2.5; return again(); });
  assert.deepEqual([await casasOf(), await now()], [['Winamax'], ['valor', false, ['Winamax ES']]]);
  await a.locator('[data-on]').click();
  assert.deepEqual([await casasOf(), await a.locator('[data-on]').count()], [['Winamax', 'PAF · Speedybet'], 0]);
  // OddsHub takes it off and gives it again: it's there again
  await off('Winamax');
  await a.evaluate(async () => { delete casas['Winamax ES']; await again(); casas['Winamax ES'] = 2.5; await again(); });
  assert.deepEqual(await casasOf(), ['Winamax', 'PAF · Speedybet']);
  assert.deepEqual(errs, []);
});

test('El stake, con la regla de /stake del bot', async () => {
  await post('/_test/stake', ['banca 500', 'live 30%', 'tramos live 8:4 15:9', 'min 5']);
  const a = await ctx.newPage();
  await a.goto(`chrome-extension://${id}/alertas.html`);
  await until(async () => (await get('stakePlan')) && a.evaluate(() => EVM.MIN_EV === 5), 'el plan');
  const r = await a.evaluate(() => { const r = { win: 0.6, lose: 0.4, push: 0 }; return [EVM.stake(r, 1.85, true, 0), EVM.stake(r, 1.7, true, 0), EVM.rule(true, 0, 0)]; });
  assert.deepEqual(r[0], { eur: 19, cap: 20, capped: false });       // 500 · 30 % · Kelly (12,9 %)
  assert.equal(r[1], null);
  assert.deepEqual(r[2], { kelly: 0.3, tiers: [[8, 4], [15, 9]], minEv: 5, bank: 500, unit: 5, push: 0 });
});
