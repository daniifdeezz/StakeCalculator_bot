// The same bet at two casas (Paf, then Speedybet): the second one's card says what is already on
// it, and OddsHub's Track gets one bet with the sum and the odds that pay the same.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension'), SHOTS = process.env.SHOTS;
const FAIR = { v: '2.00' };
const row = (book, href, odds) => `<tr data-row="1|Totals|a|2.5|${book}" data-event-id="1"><td><button aria-label="Track: Over 2.5 at ${book}" onclick="track('${book}')">Track</button>
  <span aria-label="Price for Lakers v Celtics">fair <i class="f"></i></span></td>
  <td><a data-testid="bet-at" target="_blank" data-price="${odds}" aria-label="Bet at ${book}, opens in a new tab" href="${href}">${book} ${odds}</a></td></tr>`;
// OddsHub's page: two rows, and its Track window (ids track-odds, track-stake), like the real one
const OH = () => `<title>OddsHub</title><body style="font:14px sans-serif"><table>${row('PAF ES', 'https://www.paf.es/apuestas#event/1001', '2.50')}${row('Speedybet ES', 'https://www.speedybet.es/betting#event/1001', '2.40')}
  ${row('Codere ES', 'https://www.codere.es/partido', '2.30')}</table><div id="d"></div><script>
  window.saved = []; const fair = '${FAIR.v}'; document.querySelectorAll('.f').forEach((x) => { x.textContent = fair; });
  function track(book) { d.innerHTML = '<div role="dialog" style="width:360px;padding:12px;border:1px solid #999"><div><p>Lakers v Celtics</p><p>NBA · 23 Dec</p><p>Over 2.5 <span>Totals</span></p><b>fair ' + fair + '</b></div>'
    + '<div><div><label for="track-odds">Odds taken</label><input id="track-odds" value="2.50"></div><div><label for="track-stake">Stake</label><input id="track-stake" value="1"></div></div><button id="save">Track bet</button><button id="close">Close</button></div>';
    save.onclick = () => { saved.push([book, +document.getElementById('track-odds').value, +document.getElementById('track-stake').value]); d.innerHTML = ''; }; close_(); }
  function close_() { document.getElementById('close').onclick = () => { d.innerHTML = ''; }; }</script>`;
// a Kambi casa: the slip with the bet, and its receipt once placed
const CASA = `<title>Lakers - Celtics</title><body style="font:14px sans-serif"><h1>Lakers - Celtics</h1><div id="s"></div><script>
  window.receipt = (odds, euros) => { s.innerHTML = '<div class="mod-KambiBC-betslip__receipt"><p>¡Tu apuesta se ha realizado!</p><ul><li class="mod-KambiBC-receipt__outcome"><a href="#/event/1001">Más de 2.5</a><span class="mod-KambiBC-receipt-outcome-item__odds">' + odds + '</span></li></ul><span class="mod-KambiBC-betslip-receipt__stake">' + euros + '€</span></div>'; };
  window.slip = (odds) => { s.innerHTML = '<div class="mod-KambiBC-betslip-outcome__stake-container"><span class="mod-KambiBC-betslip-outcome__odds">' + odds + '</span><input type="text" class="mod-KambiBC-stake-input" id="mod-KambiBC-betslip-stake-input-outcome-9" aria-label="Apuesta de entrada para Lakers - Celtics" placeholder="0.00€"></div>'; };</script>`;
let ctx, dir, sw;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_su_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8');
  // (a tab behind another counts as seen in this browser: [data-behind] says it isn't)
  fs.writeFileSync(b, src.replaceAll('document.hidden', "(document.hidden || document.documentElement.hasAttribute('data-behind'))").replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 700 }, deviceScaleFactor: SHOTS ? 2 : 1,
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url()), html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.host === 'oddshub.io' && !u.pathname.startsWith('/api/')) return html(OH());
    if (/^www\.(paf|speedybet|codere)\.es$/.test(u.host)) return html(CASA);
    return r.fulfill({ status: 404, body: '' });
  });
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

async function until(f, ok, what, ms = 9000) { let v; for (const t = Date.now(); Date.now() - t < ms;) { v = await f().catch(() => null); if (v != null && ok(v)) return v; await new Promise((r) => setTimeout(r, 100)); } assert.fail(what + ': ' + JSON.stringify(v)); }
const card = (p) => p.evaluate(() => { const r = document.querySelector('#osc-card')?.shadowRoot; return r ? { split: r.querySelector('.split').textContent, own: r.querySelector('.own').textContent, res: r.querySelector('.res').textContent } : null; });
const box = (oh) => oh.evaluate(() => { const o = document.getElementById('track-odds'); return o && { odds: +o.value, units: +document.getElementById('track-stake').value, note: document.querySelector('[data-osc="split"]')?.textContent || '' }; });
async function start() {
  for (const p of ctx.pages()) if (/^https/.test(p.url())) await p.close();
  FAIR.v = '2.00';
  await sw.evaluate(async () => { await chrome.storage.local.clear(); await chrome.storage.local.set({ ohPlan: { bankroll: 100, kelly: 25, maxUnits: 5, unitValue: 10, currency: '€' } }); });
  const oh = await ctx.newPage(); oh.errs = []; oh.on('pageerror', (e) => oh.errs.push(e.message));
  await oh.goto('https://oddshub.io/'); await oh.waitForTimeout(700);
  return oh;
}
// a row's link pressed (OddsHub opens its Track too), and that casa's page with its card
async function go(oh, book) {
  await oh.bringToFront();
  const link = oh.locator('a[data-testid="bet-at"]', { hasText: book }), href = await link.getAttribute('href');
  // (Speedybet is in Paf's row: its button there)
  const [tab] = await Promise.all([ctx.waitForEvent('page'), (await link.isVisible() ? link : oh.locator('button[title="Apostar en ' + book + '"]')).click()]);
  await tab.close();                                       // (its first request goes out before it can be answered here)
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  await p.goto(href);
  await until(() => card(p), () => true, 'la tarjeta de ' + book);
  await p.waitForTimeout(1200);
  return p;
}
const place = async (p, odds, euros) => { await p.evaluate(([o, e]) => receipt(o, e), [odds, euros]); return until(() => card(p), (c) => /Apuesta hecha/.test(c.own), 'el recibo'); };
const saved = (oh) => oh.evaluate(() => window.saved);

test('Paf y luego Speedybet: la tarjeta dice lo que llevas y OddsHub recibe una sola, sumada', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  assert.equal((await card(paf)).split, '');
  await place(paf, '2.50', '5.00');
  assert.match((await card(paf)).own, /pasará a OddsHub$/);
  const sp = await go(oh, 'Speedybet');
  const c = await until(() => card(sp), (x) => x.split, 'lo que llevas');
  assert.match(c.split, /^Ya llevas 5 € en PAF a 2,5\. /);
  if (SHOTS) await sp.screenshot({ path: SHOTS + '/speedy_antes.png' });
  // not placed here yet: Track keeps what is really on it
  await oh.bringToFront();
  assert.deepEqual(await until(() => box(oh), (b) => b.units === 0.5, 'solo Paf').then((b) => [b.odds, b.units]), [2.5, 0.5]);
  await sp.bringToFront();
  const own = (await place(sp, '2.40', '4.00')).own;
  assert.match(own, /4 € a 2[.,]4\. En total 9 € a 2,46 de media — pasará a OddsHub sumado/);
  if (SHOTS) await sp.screenshot({ path: SHOTS + '/speedy_despues.png' });
  await oh.bringToFront();
  const b = await until(() => box(oh), (x) => x.units === 0.9, 'sumada');
  assert.equal(b.odds, 2.456);                             // (5·2,5 + 4·2,4) / 9
  assert.equal(b.note, 'Suma: 5 € en PAF a 2,5 + 4 € en Speedybet a 2,4');
  await until(() => oh.textContent('label[for=track-stake]'), (t) => /0\.9u · 9€/.test(t), 'la etiqueta, al día');
  if (SHOTS) await oh.screenshot({ path: SHOTS + '/track.png' });
  await oh.click('#save');
  assert.deepEqual(await saved(oh), [['Speedybet ES', 2.456, 0.9]]);
  // the same window again: not filled twice, and it can be put in all the same
  await oh.waitForTimeout(400);
  await oh.evaluate(() => track('PAF ES'));
  const again = await until(() => box(oh), (x) => /Ya guardado en otro Track/.test(x.note), 'ya guardada');
  assert.notEqual(again.units, 0.9);
  await oh.click('button[data-osc="split"]');
  await until(() => box(oh), (x) => x.units === 0.9 && x.odds === 2.456, 'sumar igualmente');
  assert.deepEqual([...oh.errs, ...paf.errs, ...sp.errs], []);
});

test('Lo de Paf ya guardado en su Track: con Speedybet pasa solo lo nuevo', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  await place(paf, '2.50', '5.00');
  await oh.bringToFront();
  await until(() => box(oh), (x) => x.units === 0.5 && x.odds === 2.5, 'Paf');
  await oh.click('#save');
  const sp = await go(oh, 'Speedybet');
  await until(() => card(sp), (x) => /Ya llevas 5 €/.test(x.split), 'lo que llevas');
  assert.match((await place(sp, '2.40', '4.00')).own, /PAF ya está guardado: a OddsHub pasa el resto/);
  await oh.bringToFront();
  const b = await until(() => box(oh), (x) => x.units === 0.4 && x.odds === 2.4, 'solo lo nuevo');
  assert.match(b.note, /^Ya guardado en otro Track: 5 € en PAF a 2,5/);
});

test('El fair se mueve entre una y otra, y «No la metí» olvida lo anterior', async () => {
  let oh = await start();
  const paf = await go(oh, 'PAF');
  await place(paf, '2.50', '5.00');
  FAIR.v = '2.06';
  await oh.reload(); await oh.waitForTimeout(700);
  const sp = await go(oh, 'Speedybet');
  await until(() => card(sp), (x) => /Ya llevas 5 €/.test(x.split), 'lo que llevas');
  await place(sp, '2.50', '4.00');
  await oh.bringToFront();
  await until(() => box(oh), (x) => x.units === 0.9 && x.odds === 2.5, 'misma cuota, sumada');
  await sp.bringToFront();
  await sp.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.forget').click());
  await until(() => card(sp), (x) => x.split === '', 'olvidada');
  await oh.bringToFront();
  await until(() => box(oh), (x) => x.units === 0.4 && x.odds === 2.5, 'solo Speedybet');
});

test('Qué es la misma apuesta', async () => {
  require(path.join(EXT, 'split.js'));
  const a = { match: 'Lakers v Celtics', bet: 'Over 2.5', fair: 2 }, same = (x) => SPLIT.sameBet(a, { ...a, ...x });
  assert.ok(same({}) && same({ bet: 'Over 2.5 · Totals', fair: 2.03 }) && same({ match: 'Lakers vs Celtics' }));
  for (const x of [{ bet: 'Under 2.5' }, { bet: 'Over 3.5' }, { match: 'Lakers v Bulls' }, { bet: 'Over 2.5 1st half', fair: 5 }, { fair: 3 }]) assert.ok(!same(x), JSON.stringify(x));
  // «Arab v Abo» with no spaces, the market's name after the selection, and the match told by its number
  assert.ok(same({ match: 'LakersvCeltics' }) && same({ bet: 'Over 2.5 Total Goals', fair: 2.15 }) && !same({ bet: 'Over 2.5 Corners', fair: 2.15 }));
  const k = { ...a, bookie: 'kambi', eventId: '1028339557' };
  assert.ok(SPLIT.sameBet(k, { ...a, match: '', ev: '1028339557' }) && !SPLIT.sameBet(k, { ...a, match: '', ev: '1028339558' }) && !SPLIT.sameBet(k, { ...a, bet: 'Under 2.5', ev: '1028339557' }));
  assert.ok(SPLIT.sameBet({ ...a, bet: 'Celtics \u22125.5' }, { ...a, bet: 'Celtics -5.5' }));
  assert.ok(!SPLIT.sameBet({ ...a, bet: 'Celtics -5.5' }, { ...a, bet: 'Celtics +5.5' }) && !SPLIT.sameBet({ ...a, bet: 'Lakers +5.5' }, { ...a, bet: 'Celtics +5.5' }));
  // two alerts are two bets, though the line is the same; the same alert at two casas is one
  const L = { live: { id: 9, market: 'Totals', side: 'a' }, match: 'Lakers v Celtics' }, one = { ...L, alert: true, akey: '9|x' };
  assert.ok(SPLIT.sameBet(one, { ...L, alert: { key: '9|x' } }) && !SPLIT.sameBet(one, { ...L, alert: { key: '9|y' } }) && !SPLIT.sameBet(one, a) && SPLIT.sameMatch(one, { ...L, alert: { key: '9|y' } }) && SPLIT.sameMatch(one, a));
  assert.ok(!SPLIT.sameMatch(one, { live: { id: 8 }, match: 'Lakers v Bulls' }));
  const t = SPLIT.sum([{ euros: 5, odds: 2.5 }, { euros: 4, odds: 2.4 }]);
  assert.ok(Math.abs(t.euros * t.odds - (5 * 2.5 + 4 * 2.4)) < 1e-9);
});

test('El stake entero ya puesto en Speedybet: Paf no lo pide otra vez ni lo copia', async () => {
  const oh = await start(), sp = await go(oh, 'Speedybet');
  await place(sp, '2.40', '50.00');
  const paf = await go(oh, 'PAF');
  const c = await until(() => card(paf), (x) => /Ya la tienes puesta/.test(x.res), 'ya puesta');
  assert.match(c.split, /^Ya llevas 50 € en Speedybet a 2,4\./);
  await paf.evaluate(() => slip('2.50'));
  await until(() => sw.evaluate(async () => (await chrome.storage.local.get('bookieReading')).bookieReading), (r) => r.name === 'PAF' && r.units === 0 && !r.copyText, 'sin importe que copiar');
  assert.match((await card(paf)).res, /Ya la tienes puesta/);
  await paf.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.forget').click());
  await until(() => card(paf), (x) => x.split === '' && /→ [\d.,]+u/.test(x.res), 'el stake entero, si no entró');
});

test('Cambias a Paf antes de que salga el recibo de Speedybet: cuenta igual', async () => {
  const oh = await start(), sp = await go(oh, 'Speedybet');
  await sp.evaluate(() => document.documentElement.setAttribute('data-behind', ''));
  const paf = await go(oh, 'PAF');
  await sp.evaluate(() => receipt('2.40', '5.00'));
  await until(() => card(paf), (x) => /Ya llevas 5 € en Speedybet a 2,4/.test(x.split), 'lo de Speedybet');
});

test('El recibo de Speedybet no se ve: en Paf se pregunta, y no cuenta hasta que lo dices', async () => {
  const oh = await start(), sp = await go(oh, 'Speedybet');
  const type = async () => { await sp.bringToFront(); await sp.evaluate(() => slip('2.40')); await sp.waitForTimeout(1200); await sp.fill('.mod-KambiBC-stake-input', '5'); await sp.waitForTimeout(1200); };
  await type();
  const paf = await go(oh, 'PAF');
  const c = await until(() => card(paf), (x) => x.split, 'la pregunta'), whole = c.res;
  assert.match(c.split, /^Escribiste 5 € en Speedybet a 2,4 y no he visto el recibo\. La metí · No la metí$/);
  const parts = () => sw.evaluate(async () => (await chrome.storage.local.get('splitParts')).splitParts || []);
  assert.deepEqual(await parts(), []);
  await paf.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.yes').click());
  const d = await until(() => card(paf), (x) => /Ya llevas 5 € en Speedybet a 2,4/.test(x.split), 'contada');
  assert.notEqual(d.res, whole);
  // its receipt after all: the same one, with its real numbers
  await sp.evaluate(() => receipt('2.38', '6.00'));
  await until(parts, (l) => l.length === 1 && l[0].euros === 6 && l[0].odds === 2.38, 'el recibo la corrige');
  await paf.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.forget:not(.yes)').click());
  assert.equal((await until(() => card(paf), (x) => x.split === '', 'olvidada del todo')).res, whole);
});

test('Un recibo de Speedybet con otra forma: cuenta lo escrito en el boleto; uno que dice que no, no', async () => {
  const oh = await start(), sp = await go(oh, 'Speedybet');
  await sp.evaluate(() => slip('2.40')); await sp.waitForTimeout(1200);
  await sp.fill('.mod-KambiBC-stake-input', '5'); await sp.waitForTimeout(1500);
  await until(() => card(sp), (c) => /esto es lo que pasará a OddsHub/.test(c.own), 'lo escrito en el boleto');
  const says = (t) => sp.evaluate((x) => { s.innerHTML = '<div class="sb-BetslipReceipt"><h3>' + x + '</h3></div>'; }, t);
  for (const no of ['Tu apuesta no se ha realizado', 'Apuesta rechazada', 'Tu apuesta está siendo procesada']) { await says(no); await sp.waitForTimeout(900); assert.doesNotMatch((await card(sp)).own, /Apuesta hecha/, no); }
  await says('¡Tu apuesta se ha realizado!');
  assert.match((await until(() => card(sp), (c) => /Apuesta hecha/.test(c.own), 'hecha')).own, /5 € a 2[.,]4/);
  const paf = await go(oh, 'PAF');
  await until(() => card(paf), (x) => /^Ya llevas 5 € en Speedybet a 2,4/.test(x.split), 'lo de Speedybet');
});

// The way it is really done: the first casa from its row, back to OddsHub, and the second one chosen
// in the Track window that is open there («Open PAF ES»). Its header, drawn in several ways.
const HEADS = {
  'la «v» y el «Draw» en su etiqueta': '<div><p class="t">Al Mokawloon Al Arab<span>v</span>Abo Qair Semads</p><p>Egypt - Premier League · 28 dic, 16:00</p><p><span>Draw</span><span>Full Time Result</span></p><p>PAF ES 3.10 <span>fair 2.82</span></p></div>',
  'con un título en <p>': '<p>Track bet</p><div><p>Al Mokawloon Al Arab <span>v</span> Abo Qair Semads</p><p>Egypt - Premier League · 28 dic, 16:00</p><p>Draw <span>Full Time Result</span></p><p>PAF ES 3.10 <span>fair 2.82</span></p></div>',
  'sin <p>': '<div><h3>Al Mokawloon Al Arab <span>v</span> Abo Qair Semads</h3><div>Egypt - Premier League · 28 dic, 16:00</div><div><b>Draw</b> <span>Full Time Result</span></div><div>PAF ES 3.10 <span>fair 2.82</span></div></div>',
};
const TERMINAL = (head) => `<title>OddsHub</title><body style="font:14px sans-serif"><table><tr data-row="7|1X2|x||Speedybet ES" data-event-id="7"><td><button aria-label="Track: Draw at Speedybet ES">Track</button><span aria-label="Price for Al Mokawloon Al Arab v Abo Qair Semads">fair 2.80</span></td>
  <td><a data-testid="bet-at" target="_blank" data-price="3.10" aria-label="Bet at Speedybet ES, opens in a new tab" href="https://www.speedybet.es/betting#event/1001">Speedybet ES 3.10</a></td></tr></table>
  <div role="dialog" style="width:360px;padding:12px;border:1px solid #999">${head}<div>Bookmaker you placed it at</div><button id="paf">PAF ES 3.10</button>
  <div><div><label for="track-odds">Odds taken</label><input id="track-odds" value="3.10"><p>+10.0% vs fair price</p></div><div><label for="track-stake">Stake</label><input id="track-stake" value="1.2"><p>Kelly plan: sized for your +10.0% edge</p></div></div>
  <div><a id="open" target="_blank" href="https://www.paf.es/apuestas#event/1001">Open Speedybet ES</a><button id="save">Track bet · 1.2u</button></div></div>
  <script>document.getElementById('open').href = 'https://www.speedybet.es/betting#event/1001';
  paf.onclick = () => { const a = document.getElementById('open'); a.href = 'https://www.paf.es/apuestas#event/1001'; a.textContent = 'Open PAF ES';      // the casa's own odds and stake again
    for (const [id, v] of [['track-odds', '3.10'], ['track-stake', '1.2']]) { const i = document.getElementById(id); i.value = v; i.dispatchEvent(new Event('input', { bubbles: true })); } };</script>`;
for (const [how, head] of Object.entries(HEADS)) test('La segunda casa, desde «Open PAF ES» de la ventana de Track: ' + how, async () => {
  const oh = await start();
  await ctx.route('https://oddshub.io/terminal', (r) => r.fulfill({ contentType: 'text/html; charset=utf-8', body: TERMINAL(head) }));
  await oh.goto('https://oddshub.io/terminal'); await oh.waitForTimeout(700);
  const sp = await go(oh, 'Speedybet');
  await place(sp, '3.10', '5.00');
  await oh.bringToFront();
  await until(() => box(oh), (x) => x.units === 0.5, 'lo de Speedybet, en su Track');
  await oh.click('#paf');
  const [tab] = await Promise.all([ctx.waitForEvent('page'), oh.click('#open')]);
  await tab.close();
  const paf = await ctx.newPage();
  await paf.goto('https://www.paf.es/apuestas#event/1001');
  const c = await until(() => card(paf), (x) => x.split, 'lo de Speedybet, en Paf');
  assert.match(c.split, /^Ya llevas 5 € en Speedybet a 3,1\./);
  const p = await sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet);
  assert.deepEqual([p.host, p.fair, p.match, p.bet.replace(/ · /g, ' ')], ['www.paf.es', 2.82, 'Al Mokawloon Al Arab v Abo Qair Semads', 'Draw Full Time Result']);
  assert.match((await place(paf, '3.10', '4.00')).own, /En total 9 €/);
  await oh.bringToFront();
  const b = await until(() => box(oh), (x) => x.units === 0.9, 'sumada');
  assert.match(b.note, /Suma: 5 € en Speedybet a 3,1 \+ 4 € en PAF a 3,1/);
  await ctx.unroute('https://oddshub.io/terminal');
});

// ---- by hand: whatever was read of the casas or not
const rows = (oh) => oh.evaluate(() => [...document.querySelectorAll('[name="osc-book"]')].map((b) => [b, ...['euros', 'odds'].map((k) => b.parentElement.querySelector('[name="osc-' + k + '"]'))].map((i) => i.value)));
const cell = (oh, k, n) => oh.locator('[name="osc-' + k + '"]').nth(n);
const parts = () => sw.evaluate(async () => (await chrome.storage.local.get('splitParts')).splitParts || []);

test('Track, «Varias casas»: sin nada leído, se escriben y pasa una sola; luego consta como guardada', async () => {
  const oh = await start();
  await oh.evaluate(() => track('PAF ES'));
  await oh.click('text=Varias casas');
  assert.deepEqual((await rows(oh)).length, 2);
  await cell(oh, 'book', 0).fill('Paf'); await cell(oh, 'euros', 0).fill('5'); await cell(oh, 'odds', 0).fill('2,5');
  await cell(oh, 'book', 1).fill('Speedybet'); await cell(oh, 'euros', 1).fill('4');
  await until(() => oh.textContent('[role=dialog]'), (t) => /Total 5 € a 2,5 · falta importe o cuota/.test(t), 'a medias');
  await cell(oh, 'odds', 1).fill('2,40');
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'la suma');
  await until(() => oh.textContent('label[for=track-stake]'), (t) => /0\.9u · 9€/.test(t), 'la etiqueta, al día');
  await cell(oh, 'odds', 1).press('Enter');
  if (SHOTS) await oh.screenshot({ path: SHOTS + '/varias.png' });
  await oh.click('text=+ casa');
  await cell(oh, 'euros', 2).fill('1'); await cell(oh, 'odds', 2).fill('2');
  await until(() => box(oh), (b) => b.units === 1 && b.odds === 2.41, 'tres');
  await oh.locator('button[title="Quitar esta casa"]').nth(2).click();
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'otra vez dos');
  await oh.waitForTimeout(500);
  await oh.click('#save');
  assert.deepEqual(await saved(oh), [['PAF ES', 2.456, 0.9]]);
  const l = await until(parts, (x) => x.length === 2, 'apuntadas');
  assert.deepEqual(l.map((x) => [x.book, x.euros, x.odds, x.saved]), [['Paf', 5, 2.5, true], ['Speedybet', 4, 2.4, true]]);
  const sp = await go(oh, 'Speedybet');
  assert.match((await until(() => card(sp), (x) => x.split, 'lo que llevas')).split, /^Ya llevas 5 € en Paf a 2,5 \+ 4 € en Speedybet a 2,4\./);
  assert.deepEqual([...oh.errs, ...sp.errs], []);
});

test('Track: falta el recibo de la segunda; lo dice y «Sumar» lo pone; su recibo después lo corrige', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  await place(paf, '2.50', '5.00');
  const sp = await go(oh, 'Speedybet');
  await sp.evaluate(() => slip('2.40')); await sp.waitForTimeout(1200);
  await sp.fill('.mod-KambiBC-stake-input', '4'); await sp.waitForTimeout(1500);
  await oh.bringToFront();
  await until(() => oh.evaluate(() => document.querySelector('[data-osc="ask"]')?.textContent || ''), (t) => t === 'Falta 4 € en Speedybet a 2,4, sin recibo. Sumar', 'lo dice');
  if (SHOTS) await oh.screenshot({ path: SHOTS + '/falta.png' });
  await oh.click('text=Sumar');
  assert.deepEqual(await rows(oh), [['PAF', '5', '2,5'], ['Speedybet', '4', '2,4']]);
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'la suma');
  await sp.bringToFront();
  await sp.evaluate(() => receipt('2.50', '5.00'));
  await oh.bringToFront();
  await until(() => box(oh), (b) => b.units === 1 && b.odds === 2.5, 'el recibo');
  await oh.click('#save');
  await until(parts, (x) => x.length === 2 && x.every((p) => p.saved), 'guardadas las dos');
});

test('En la casa: «La he metido» sin recibo, corregible; OddsHub la suma, y el recibo no la repite', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  const put = (p, f, a) => p.evaluate(([f, a]) => { const r = document.querySelector('#osc-card').shadowRoot.querySelector('.put'); return (0, eval)('(' + f + ')')(r, a); }, [String(f), a]);
  const say = async (p, first, odds, eur) => { await put(p, (r, t) => [...r.querySelectorAll('button')].find((b) => b.textContent === t).click(), first);
    await put(p, (r, [o, e]) => { r.querySelector('[name=odds]').value = o; r.querySelector('[name=eur]').value = e; r.querySelector('form').requestSubmit(); }, [odds, eur]); };
  await paf.evaluate(() => slip('2.50')); await paf.waitForTimeout(1200);
  assert.equal(await put(paf, (r) => r.textContent), 'La he metido');
  await say(paf, 'La he metido', '2,5', '6');
  assert.match((await until(() => card(paf), (c) => /Apuesta hecha/.test(c.own), 'apuntada')).own, /6 € a 2[.,]5/);
  await say(paf, 'Corregir', '2,5', '5');
  await until(parts, (l) => l.length === 1 && l[0].euros === 5, 'corregida, no otra');
  await paf.waitForTimeout(1500);                                      // the slip is still there with it
  const sp = await go(oh, 'Speedybet');
  assert.match((await until(() => card(sp), (x) => x.split, 'lo de Paf')).split, /^Ya llevas 5 € en PAF a 2,5\./);
  await say(sp, 'La he metido', '2.4', '4');
  await oh.bringToFront();
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'sumadas');
  await sp.bringToFront();
  await sp.evaluate(() => receipt('2.40', '4.00'));
  await until(() => put(sp, (r) => r.textContent), (t) => t === '', 'el recibo');
  assert.equal((await parts()).length, 2);
  assert.deepEqual([...oh.errs, ...paf.errs, ...sp.errs], []);
});

test('Tabla de OddsHub: Paf y Speedybet son una fila, con el botón de la otra; sigue a las cuotas', async () => {
  const oh = await start();
  const seen = () => oh.evaluate(() => [...document.querySelectorAll('tr[data-row]')].filter((r) => r.checkVisibility()).map((r) => [r.dataset.row.split('|').pop(), ...[...r.querySelectorAll('button[data-osc-label]')].map((b) => b.dataset.oscLabel)]));
  assert.deepEqual(await until(seen, (x) => x.length === 2, 'dos filas'), [['PAF ES', 'Speedybet 2.4'], ['Codere ES']]);
  if (SHOTS) await oh.screenshot({ path: SHOTS + '/tabla.png' });
  const price = (book, v) => oh.evaluate(([b, v]) => { const a = document.querySelector('tr[data-row$="' + b + '"] a'); a.dataset.price = v; a.textContent = b + ' ' + v; }, [book, v]);
  await price('Speedybet ES', '2.60');
  assert.deepEqual((await until(seen, (x) => x[0][0] === 'Speedybet ES', 'la que más paga'))[0], ['Speedybet ES', 'PAF 2.5']);
  await price('Speedybet ES', '2.50');
  assert.deepEqual((await until(seen, (x) => x[0][0] === 'PAF ES', 'iguales'))[0], ['PAF ES', 'Speedybet']);
  await go(oh, 'Speedybet');
  const p = await sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet);
  assert.deepEqual([p.host, p.price, p.bookName, p.bet, p.mates.map((m) => m.bookName)], ['www.speedybet.es', 2.5, 'Speedybet ES', 'Over 2.5', ['PAF ES', 'Codere ES']]);
  assert.ok(await oh.locator('#track-odds').isVisible(), 'y su Track');
  await oh.evaluate(() => document.querySelector('tr[data-row$="Speedybet ES"]').remove());
  assert.deepEqual(await until(seen, (x) => x[0].length === 1, 'sin la otra, sin botón'), [['PAF ES'], ['Codere ES']]);
  assert.deepEqual(oh.errs, []);
});

test('Tabla de OddsHub: la misma apuesta repetida muchas veces, un botón por casa; en otro partido, es otra', async () => {
  const oh = await start();
  const seen = () => oh.evaluate(() => [...document.querySelectorAll('tr[data-row]')].filter((r) => r.checkVisibility()).map((r) => [(r.dataset.m || '') + r.dataset.row.split('|').pop(), ...[...r.querySelectorAll('button[data-osc-label]')].map((b) => b.dataset.oscLabel)]));
  await until(seen, (x) => x.length === 2, 'dos filas');
  // OddsHub piles copies up, one of them with an old price
  await oh.evaluate(() => {
    const body = document.querySelector('tr[data-row]').parentElement, kambi = [...document.querySelectorAll('tr[data-row]')].filter((r) => /PAF|Speedybet/.test(r.dataset.row));
    const copy = (r) => { const c = r.cloneNode(true); c.querySelectorAll('[data-osc]').forEach((e) => e.remove()); for (const k of ['data-osc-kin', 'data-osc-dup', 'data-osc-dupn']) c.removeAttribute(k); return c; };
    for (let i = 0; i < 20; i++) for (const r of kambi) { const c = copy(r); if (i === 9) { const a = c.querySelector('a'); a.dataset.price = '9.00'; a.textContent = a.textContent.replace(/[\d.]+$/, '9.00'); } body.append(c); }
    for (const r of kambi) { const c = copy(r); c.dataset.m = 'otro '; c.querySelector('[aria-label^="Price for"]').setAttribute('aria-label', 'Price for Otro v Rival'); c.insertCell(0).textContent = 'Otro v Rival'; body.append(c); }
  });
  await oh.waitForTimeout(1500);
  const rows = await seen();
  if (SHOTS) await oh.screenshot({ path: SHOTS + '/repetidas.png' });
  assert.deepEqual(rows, [['PAF ES', 'Speedybet 2.4'], ['Codere ES'], ['otro PAF ES', 'Speedybet 2.4']]);
  await Promise.all([ctx.waitForEvent('page'), oh.locator('button[title="Apostar en Speedybet"]').first().click()]);
  await until(() => sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet), (x) => x && x.bookName === 'Speedybet ES', 'la apuesta');
  const p = await sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet);
  assert.deepEqual([p.bookName, p.price, p.mates.map((m) => m.bookName)], ['Speedybet ES', 2.4, ['PAF ES', 'Codere ES']]);
  assert.deepEqual(oh.errs, []);
});

const next = (p) => p.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.next').innerText.split('\n').filter(Boolean));
async function second(p, name) {
  const [tab] = await Promise.all([ctx.waitForEvent('page'), p.evaluate((n) => [...document.querySelector('#osc-card').shadowRoot.querySelectorAll('.next button')].find((b) => b.textContent.startsWith(n)).click(), name)]);
  tab.errs = []; tab.on('pageerror', (e) => tab.errs.push(e.message));
  await tab.waitForLoadState().catch(() => {});
  if (!/^https/.test(tab.url()) || !(await tab.locator('h1').count())) await tab.goto(await sw.evaluate(async () => (await chrome.storage.local.get('pendingBet')).pendingBet.href));
  await until(() => card(tab), () => true, 'la tarjeta de ' + name);
  await tab.waitForTimeout(1200);
  return tab;
}

test('«Apostar en segunda casa»: sale al tener el recibo, abre la otra y OddsHub recibe la suma', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  assert.deepEqual(await next(paf), [], 'antes de apostar, no');
  await place(paf, '2.50', '5.00');
  assert.deepEqual(await until(() => next(paf), (x) => x.length, 'el botón'), ['Apostar en segunda casa:', 'Speedybet 2.4', 'Codere 2.3']);
  if (SHOTS) await paf.screenshot({ path: SHOTS + '/segunda.png' });
  const sp = await second(paf, 'Speedybet');
  assert.match(sp.url(), /speedybet\.es\/betting#event\/1001/);
  assert.match((await until(() => card(sp), (x) => x.split, 'lo de Paf')).split, /^Ya llevas 5 € en PAF a 2,5\./);
  assert.match((await place(sp, '2.40', '4.00')).own, /En total 9 €/);
  assert.deepEqual(await until(() => next(sp), (x) => x.length, 'una más'), ['Apostar en otra casa:', 'Codere 2.3']);
  await oh.bringToFront();
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'sumadas');
  assert.deepEqual([...oh.errs, ...paf.errs, ...sp.errs], []);
});

test('«Apostar en segunda casa» sin recibo: cuenta lo escrito en el boleto, y otro nombre de la apuesta da igual', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  await paf.evaluate(() => slip('2.50')); await paf.waitForTimeout(1200);
  await paf.fill('.mod-KambiBC-stake-input', '5');
  assert.equal((await until(() => next(paf), (x) => x.length, 'con lo escrito'))[0], 'Ya la he metido. Apostar en segunda casa:');
  const sp = await second(paf, 'Speedybet');
  assert.match((await until(() => card(sp), (x) => x.split, 'lo de Paf')).split, /^Ya llevas 5 € en PAF a 2,5\./);
  await place(sp, '2.40', '4.00');
  await oh.bringToFront();
  await until(() => box(oh), (b) => b.units === 0.9 && b.odds === 2.456, 'sumadas');
  assert.ok(SPLIT.sameBet({ group: 5, match: 'A v B', bet: 'x' }, { group: 5, match: 'C v D', bet: 'y' }) && !SPLIT.sameBet({ group: 5, match: 'A v B', bet: 'x' }, { group: 6, match: 'C v D', bet: 'y' }));
});

test('EV mínimo: 5 %, y 10 % con cuota mayor de 3; con más del 20 % el stake es el del 20 %. Una alerta, por su regla', async () => {
  const oh = await start(), paf = await go(oh, 'PAF');
  const put = (fair, rule) => sw.evaluate(async ([f, r]) => { const { pendingBet: p } = await chrome.storage.local.get('pendingBet'); await chrome.storage.local.set({ pendingBet: { ...p, fair: f, rule: r || undefined, ts: Date.now(), group: Date.now() } }); }, [fair, rule]);
  const hint = () => paf.evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.hint').textContent);
  const type = async (v) => { await paf.evaluate((x) => { const i = document.querySelector('#osc-card').shadowRoot.querySelector('input'); i.value = x; i.dispatchEvent(new Event('input', { bubbles: true })); }, v); await paf.waitForTimeout(150); return (await card(paf)).res; };
  assert.match(await hint(), /^Cuota mínima para apostar: 2[.,]1 \(EV 5 %\)\./);
  assert.match(await type('2.5'), /3[.,]33u/);                        // EV 25 %: Kelly (25 %) with 20 %
  await put(2.8); await paf.reload(); await until(() => hint(), (t) => /por encima de 3/.test(t), 'las dos mínimas');
  assert.match(await hint(), /2[.,]94 \(EV 5 %\); por encima de 3, 3[.,]08 \(EV 10 %\)/);
  assert.match(await type('2.95'), /^→/);
  assert.match(await type('3'), /^→/);
  assert.match(await type('3.05'), /No apuestes.*por debajo del 10 %/);
  assert.match(await type('3.1'), /^→/);
  await put(4); await paf.reload(); await until(() => hint(), (t) => /4[.,]4 \(EV 10 %\)\./.test(t), 'solo la de 10 %');
  assert.match(await type('4.3'), /por debajo del 10 %/);
  // an alert's: its rule, whatever the odds
  await put(4, { minEv: 6, tiers: [[0, 1], [10, 2]], kelly: 0.25, bank: 0, unit: 10 }); await paf.reload();
  await until(() => hint(), (t) => /4[.,]24 \(EV 6 %\)/.test(t), 'la de la alerta');
  assert.match(await type('4.3'), /^→/);
  assert.deepEqual([...oh.errs, ...paf.errs], []);
});

test('Tabla de OddsHub: «EV<10» con cuota mayor de 3, «EV<5» hasta 3', async () => {
  const oh = await start();
  await oh.evaluate(() => { const t = document.createElement('table'); t.id = 'q'; document.body.append(t);
    t.innerHTML = [['+8.0%', '3.00'], ['+12.0%', '3.00'], ['+8.0%', '2.00'], ['+4.0%', '2.00'], ['+30.0%', '4.00']].map(([ev, f]) => `<tr><td><b>${ev}</b> <i>fair ${f}</i></td><td><div><span>stake 0.80u</span></div></td></tr>`).join(''); });
  const warn = () => oh.evaluate(() => [...document.querySelectorAll('#q tr')].map((r) => [...r.querySelectorAll('[data-osc-warntext]')].map((x) => x.getAttribute('data-osc-warntext')).join('') || [...r.querySelectorAll('[data-osc-money]')].map((x) => x.getAttribute('data-osc-money')).join('')));
  const w = await until(warn, (x) => /EV/.test(x[0]), 'los avisos');
  assert.deepEqual(w.map((x) => (x.match(/EV[<>]\d+/) || [''])[0]), ['EV<10', '', '', 'EV<5', 'EV>20']);
});
