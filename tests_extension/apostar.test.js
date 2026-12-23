// Apostar on its own: every page opens without errors, nothing of Tracker's is
// left in it, and what it copies for Tracker is only what Tracker needs.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension');
let ctx, id, dir;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_ap_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, permissions: ['clipboard-read', 'clipboard-write'],
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server', '--host-resolver-rules=MAP * 127.0.0.1:9'] });
  id = new URL((ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker')).url()).host;
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

for (const p of ['popup', 'ajustes', 'casas', 'alertas', 'buscar', 'donde']) {
  test('Apostar: ' + p + ' abre sin errores', async () => {
    const page = await ctx.newPage(), errs = [];
    page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(`chrome-extension://${id}/${p}.html`);
    await page.waitForTimeout(500);
    assert.deepEqual(errs, []);
    assert.equal(await page.getByText(/Leer apuestas/).count(), 0);
    await page.close();
  });
}

test('Apostar: lo que copia para Tracker', async () => {
  const page = await ctx.newPage();
  await page.goto(`chrome-extension://${id}/ajustes.html`);
  await page.evaluate(() => chrome.storage.local.set({ botCode: 'https://x.up.railway.app#ext:1', histSrc: { Paf: {} }, 'next:winamax.es': {}, balances: { Paf: 9 } }));
  await page.evaluate(() => { navigator.clipboard.writeText = async (t) => { window.got = t; }; });
  await page.click('#toTracker');
  await page.waitForFunction(() => window.got);
  assert.deepEqual(Object.keys(JSON.parse(await page.evaluate(() => window.got))).sort(), ['botCode', 'histSrc', 'next:winamax.es', 'tracker']);
  await page.close();
});

test('Alertas: suena una vez al salir una con valor, no sin valor, y se puede quitar', async () => {
  const page = await ctx.newPage();
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  const run = (odds) => page.evaluate(async (o) => {
    window.rings = window.rings || 0;
    window.chime = () => { window.rings++; };
    const n = (window.n = (window.n || 0) + 1), at = new Date().toISOString();
    window.ohLookup = async () => ({ event: { id: n, home: 'Lakers' + n, away: 'Celtics' + n, sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
      books: { Pinnacle: [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 1.9, b: 1.9 }] }], 'Winamax ES': [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: o, b: 1.5 }] }] } });
    rangAt = 0;
    add('🏀 NBA\nLakers' + n + ' vs Celtics' + n + '\nTotal Over 181.5', Date.now());
    const c = cards[0];
    for (let i = 0; i < 40 && !c.r; i++) await new Promise((r) => setTimeout(r, 100));
    await refresh(c); await refresh(c);                    // read again: no second sound
    return { state: c.state, rings: window.rings };
  }, odds);
  assert.deepEqual(await run(2.4), { state: 'valor', rings: 1 });
  assert.equal((await run(1.8)).rings, 1, 'sin valor no suena');
  await page.click('#sound');
  assert.match(await page.textContent('#sound'), /Sin sonido/);
  assert.equal((await run(2.4)).rings, 1, 'quitado no suena');
  await page.reload();
  await page.waitForTimeout(300);
  assert.match(await page.textContent('#sound'), /Sin sonido/, 'se acuerda');
  await page.click('#sound');                              // on again: the real sound, heard as a test
  await page.waitForFunction(() => audio && audio.state === 'running');
  assert.equal(await page.textContent('#sound'), '🔔 Sonido');
  await page.close();
});

test('Alertas: «Apostar» abre la casa y la página de las cuotas en una ventana nueva, o en pestañas', async () => {
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  await page.evaluate(async () => {
    const at = new Date().toISOString();
    window.ohLookup = async () => ({ event: { id: 77, home: 'Lakers', away: 'Celtics', sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
      books: { Pinnacle: [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 1.9, b: 1.9 }] }], 'Winamax ES': [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 2.4, b: 1.5 }] }] } });
    add('🏀 NBA\nLakers vs Celtics\nTotal Over 181.5', Date.now());
    for (let i = 0; i < 40 && !cards[0].r; i++) await new Promise((r) => setTimeout(r, 100));
  });
  const wins = () => page.evaluate(async () => { const me = (await chrome.windows.getCurrent()).id;
    return (await chrome.windows.getAll({ populate: true })).map((w) => ({ me: w.id === me, tabs: w.tabs.map((t) => [/buscar\.html/.test(t.pendingUrl || t.url) ? 'cuotas' : /winamax/.test(t.pendingUrl || t.url) ? 'casa' : 'otra', t.active]).filter((t) => t[0] !== 'otra') })); });
  const other = (l) => l.filter((w) => !w.me).map((w) => w.tabs), mine = (l) => l.find((w) => w.me).tabs;
  await page.click('a.go');
  await page.waitForTimeout(1200);
  assert.deepEqual(other(await wins()), [[['casa', true], ['cuotas', false]]]);
  assert.deepEqual(mine(await wins()), []);
  assert.ok((await page.evaluate(() => chrome.storage.local.get('pendingBet'))).pendingBet.href.includes('winamax'));
  await page.click('a.go');                                // again: the same window
  await page.waitForTimeout(1200);
  assert.deepEqual(other(await wins()), [[['casa', false], ['cuotas', false], ['casa', true]]]);
  await page.evaluate(async () => { await chrome.windows.remove(cards[0].win); });
  await page.click('#goWin');
  assert.equal(await page.textContent('#goWin'), '🗗 En pestañas');
  await page.click('a.go');
  await page.waitForTimeout(1200);
  assert.deepEqual(other(await wins()), []);
  assert.deepEqual(mine(await wins()).map((t) => t[0]).sort(), ['casa', 'cuotas']);
  assert.deepEqual(errs, []);
  await page.evaluate(() => chrome.storage.local.remove('goWin'));
  for (const p of ctx.pages()) if (p !== page && /winamax|buscar|chrome-error/.test(p.url())) await p.close();
  await page.close();
});

test('Alertas: la misma apuesta de dos canales es una tarjeta; «Ya apostada» la aparta y se puede quitar', async () => {
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  await page.evaluate(() => {
    window.rings = 0; window.chime = () => { window.rings++; };
    window.ohLookup = async (q) => { const n = JSON.stringify(q || '').includes('Bulls') ? 78 : 77, at = new Date().toISOString();
      const k = (name, h) => ({ name, updatedAt: at, lines: [{ hdp: h, a: 1.9, b: 1.9 }] }), w = (name, h) => ({ name, updatedAt: at, lines: [{ hdp: h, a: 2.4, b: 2.4 }] });
      return { event: { id: n, home: n === 78 ? 'Bulls' : 'Lakers', away: 'Celtics', sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
        books: { Pinnacle: [k('Totals', 181.5), k('Spread', -3.5)], 'Winamax ES': [w('Totals', 181.5), w('Spread', -3.5)] } }; };
  });
  const send = (channel, what, home = 'Lakers') => page.evaluate(async ([c, w, h]) => {
    rangAt = 0;
    add(c + '\n🏀 NBA\n' + h + ' vs Celtics\n' + w, Date.now(), false, c);
    for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100));
    return { cards: cards.map((x) => x.from.map((s) => s.channel).join('+')), rings };
  }, [channel, what, home]);
  assert.deepEqual(await send('Canal A', 'Total Over (181.5) bet365'), { cards: ['Canal A'], rings: 1 });
  assert.deepEqual(await send('Canal B', 'Total Over (182.5) bet365'), { cards: ['Canal A+Canal B'], rings: 1 });
  assert.match(await page.textContent('.card .from'), /2 canales: Canal A · Canal B/);
  assert.deepEqual((await send('Canal B', 'Total Over (182.5) bet365')).cards, ['Canal A+Canal B'], 'la misma, repetida');
  assert.deepEqual((await send('Canal B', 'Total Under (182.5) bet365')).cards, ['Canal B', 'Canal A+Canal B'], 'el otro lado');
  assert.equal((await send('Canal A', 'Handicap 1 (-3.5) bet365')).cards.length, 3, 'otro mercado');
  assert.equal((await send('Canal C', 'Total Over (181.5) bet365', 'Bulls')).cards.length, 4, 'otro partido');
  assert.equal((await send('Canal A', 'Total Over (185.5) bet365')).cards.length, 5, 'el mismo canal, otra vez');
  assert.equal((await send('Canal A', 'Team total Over (90.5) bet365')).cards.length, 6, 'total de un equipo');
  // red in one channel only: still there
  const red = (core) => page.evaluate((x) => { for (const c of cards) for (const s of c.from) if (s.channel === x && c.from.length > 1) return coreOf(s.text); }, core);
  const sw = ctx.serviceWorkers()[0], gone = async (c) => { const core = await red(c); await sw.evaluate((k) => chrome.runtime.sendMessage({ type: 'tgGone', core: k }).catch(() => {}), core); await page.waitForTimeout(150);
    return page.evaluate(() => cards.find((x) => x.from.length > 1).gone); };
  assert.equal(await gone('Canal A'), false);
  assert.equal(await gone('Canal B'), true);
  // marked
  const card = page.locator('.card', { has: page.locator('.from') });
  if (process.env.SHOTS) { await page.setViewportSize({ width: 1000, height: 800 }); await page.screenshot({ path: process.env.SHOTS + '/alertas1.png' }); }
  await card.locator('[data-placed]').click();
  assert.equal(await page.locator('.card .from').count(), 0);
  assert.match(await page.textContent('#placed'), /Lakers – Celtics.*📣 2.*Apostada: Más.*Quitar marca/s);
  assert.equal(await page.textContent('#placedN'), '1');
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/alertas2.png' });
  const r = await send('Canal D', 'Total Over (181.5) bet365');
  assert.equal(await page.textContent('#placedN'), '1');
  assert.equal(r.cards.length, 6);
  assert.equal(r.cards[0], 'Canal A+Canal D', 'de otro canal, después: no con la ya apostada, con el aviso');
  assert.match(await page.textContent('#feed .card'), /Ya apostaste: Más/);
  const rang = await page.evaluate(() => rings);
  await page.evaluate(async () => { rangAt = 0; const c = cards.find((x) => x.placed); await refresh(c); });
  assert.equal(await page.evaluate(() => rings), rang);
  await page.click('#placed [data-unmark]');
  assert.equal(await page.locator('.card .from').count(), 2);
  assert.equal(await page.locator('.ya').count(), 0);
  assert.equal(await page.locator('#placedBox').isVisible(), false);
  assert.deepEqual(errs, []);
  await page.close();
});

test('Alertas: OddsHub pide esperar, o es nuestra cola: qué se para y qué dice', async () => {
  const page = await ctx.newPage();
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  const r = await page.evaluate(async () => {
    const at = new Date().toISOString(), out = {};
    let answer = null;
    window.chime = () => {};
    window.ohLookup = async () => answer || ({ event: { id: 5, home: 'Lakers', away: 'Celtics', sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [],
      books: { Pinnacle: [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 1.9, b: 1.9 }] }], 'Winamax ES': [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 2.4, b: 1.5 }] }] } });
    add('🏀 NBA\nLakers vs Celtics\nTotal Over 181.5', Date.now());
    const c = cards[0], text = () => document.getElementById('c-' + c.id).textContent;
    for (let i = 0; i < 40 && !c.r; i++) await new Promise((ok) => setTimeout(ok, 100));
    out.fresh = text();
    answer = { error: 'x', limited: true, own: true, until: Date.now() + 5e3 };
    await refresh(c);
    out.own = [text(), pauseUntil, c.next > Date.now() + 4e3];
    answer = { error: 'x', limited: true, own: false, until: Date.now() + 40e3 };
    await refresh(c);
    out.said = pauseUntil - answer.until;
    c.readAt = Date.now() - 35e3;                                     // 35 s without reading
    await new Promise((ok) => setTimeout(ok, 1300));
    out.old = text();
    pauseUntil = 0; answer = null;
    await refresh(c);
    out.again = text();
    markPlaced(c, 'x', { ids: ['1#1'] });
    await refresh(c);
    out.placed = c.next - Date.now();
    return out;
  });
  assert.ok(/Winamax/.test(r.fresh) && !/Cuotas de hace|esperar/.test(r.fresh));
  assert.deepEqual([/Cuotas de hace|frena|esperar/.test(r.own[0]), r.own[1], r.own[2]], [false, 0, true]);
  assert.equal(r.said, 0);
  assert.match(r.old, /⏳ Cuotas de hace 3\d s: OddsHub pide esperar hasta las \d/);
  assert.ok(!/Cuotas de hace/.test(r.again));
  assert.ok(r.placed > 50e3, 'ya apostada: ' + r.placed);
  await page.close();
});
