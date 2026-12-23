// Back to the bet after logging in, at Betfair: OddsHub's row is «Betfair ES» (a link to
// its home page) with the link of «Betfair Sportsbook» (betfair.com, which opens betfair.es).
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension');
let ctx, dir, sw;
const NET = { deep: '', to: '' };                        // Sportsbook's link, and where it ends up
const HOME = 'https://www.betfair.es/sport/';
const row = (book, href) => `<tr data-row="1|Totals|a|2.5|${book}" data-event-id="1"><td><button aria-label="Track: Over 2.5 at ${book}">Track</button>
  <span aria-label="Price for Deportivo Pereira v America de Cali">fair 1.80</span> stake 2.00u</td>
  <td><a data-testid="bet-at" data-price="1.95" aria-label="Bet at ${book}, opens in a new tab" href="${href}">${book} 1.95</a></td></tr>`;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_vo_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8');
  fs.writeFileSync(b, src.replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true,
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url());
    const html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.host === 'oddshub.io' && !u.pathname.startsWith('/api/')) return html(`<title>OddsHub</title><table>${row('Betfair ES', HOME)}${NET.deep ? row('Betfair Sportsbook', NET.deep) : ''}</table>`);
    if (u.host === 'www.betfair.com') return html(`<script>location.replace(${JSON.stringify(NET.to)})</script>`);
    if (u.host === 'www.betfair.es') return html('<title>Betfair</title><h1>' + (u.pathname === '/sport/' ? 'Apuestas deportivas' : 'Página') + '</h1>');
    return r.fulfill({ status: 404, body: '' });
  });
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const back = (p) => p.evaluate(() => { const r = document.querySelector('#osc-card')?.shadowRoot; return r ? { btn: [...r.querySelectorAll('button')].some((b) => /Volver a la apuesta/.test(b.textContent)), find: r.querySelector('.find')?.textContent || '' } : null; });
async function until(p, f, what, ms = 9000) { let c; for (const t = Date.now(); Date.now() - t < ms;) { c = await back(p).catch(() => null); if (c && f(c)) return c; await p.waitForTimeout(100); } assert.fail(what + ': ' + JSON.stringify(c) + ' ' + p.url()); }
// the row's link clicked in OddsHub -> the bet kept, and a tab where the link leads
async function click(deep, to) {
  Object.assign(NET, { deep, to });
  await sw.evaluate(() => chrome.storage.local.remove(['pendingBet', 'betSeen', 'betReturn', 'overlayDismissed']));
  const oh = await ctx.newPage();
  await oh.goto('https://oddshub.io/');
  await oh.waitForTimeout(1500);
  if (deep) assert.equal(await oh.locator('tr[data-osc-twin]').count(), 1, 'una sola fila');
  const [tab] = await Promise.all([ctx.waitForEvent('page'), oh.locator('a[data-testid="bet-at"]').first().click({ modifiers: ['Control'] })]);
  let pending; for (let i = 0; i < 30 && !pending; i++) { await oh.waitForTimeout(100); ({ pendingBet: pending } = await sw.evaluate(() => chrome.storage.local.get('pendingBet'))); }
  await tab.close();                                     // (its first request goes out before it can be answered here)
  await oh.close();
  assert.equal(pending.href, deep || HOME, 'el enlace que se abre');
  const casa = await ctx.newPage();
  await casa.goto(pending.href);
  return { tab: casa, pending };
}

const LINKS = {
  '/e-<nº>': ['https://www.betfair.com/betting/football/colombia/pereira-v-america/e-35012345', 'https://www.betfair.es/apuestas/futbol/colombia/pereira-america/e-35012345'],
  '?eventId=': ['https://www.betfair.com/sport/football/event?eventId=35012345', 'https://www.betfair.es/sport/football/event?eventId=35012345'],
  'sin su número en betfair.es': ['https://www.betfair.com/sport/football/35012345', 'https://www.betfair.es/apuestas/futbol/pereira-v-america-de-cali'],
};
for (const [name, [deep, to]] of Object.entries(LINKS)) {
  test('Betfair, enlace ' + name + ': no se trata como casa sin enlace, y se vuelve tras iniciar sesión', async () => {
    const { tab, pending } = await click(deep, to);
    assert.equal(pending.eventId, '35012345');
    assert.equal(pending.searchTerms, null, 'no copia el equipo para buscarlo');
    await tab.waitForURL(to);
    const c = await until(tab, (x) => !x.btn, 'ya está en la apuesta');
    assert.deepEqual([c.btn, c.find], [false, ''], 'ya está en la apuesta');
    await tab.waitForTimeout(1300);
    // the login ends on another page: the button; on the home page: back on its own
    await tab.goto('https://www.betfair.es/mi-cuenta/resumen');
    await until(tab, (x) => x.btn, 'el botón');
    await tab.evaluate(() => [...document.querySelector('#osc-card').shadowRoot.querySelectorAll('button')].find((b) => /Volver a la apuesta/.test(b.textContent)).click());
    await tab.waitForURL(to);
    await tab.goto(HOME);
    await tab.waitForURL(to, { timeout: 9000 });
    await tab.close();
  });
}

test('Betfair: si el enlace acaba en la portada, sale el botón pero no da vueltas', async () => {
  const { tab } = await click(LINKS['?eventId='][0], HOME);
  await tab.waitForURL(HOME);
  await until(tab, (x) => x.btn, 'el botón');
  let moves = 0;
  tab.on('framenavigated', () => moves++);
  await tab.waitForTimeout(4000);
  assert.equal(moves, 0);
  await tab.close();
});

test('Betfair ES sin la fila de Sportsbook: como antes, busca por el equipo y sin botón', async () => {
  const { tab, pending } = await click('', HOME);
  assert.ok(pending.searchTerms.length);
  const c = await until(tab, (x) => /Buscar/.test(x.find), 'buscar');
  assert.equal(c.btn, false);
  await tab.close();
});
