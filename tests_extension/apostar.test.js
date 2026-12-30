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
    // (by its context: Chrome 153 doesn't give the address of an extension's own tabs)
    const own = new Set((await chrome.runtime.getContexts({ contextTypes: ['TAB'] })).filter((c) => /buscar\.html/.test(c.documentUrl)).map((c) => c.tabId));
    return (await chrome.windows.getAll({ populate: true })).map((w) => ({ me: w.id === me, tabs: w.tabs.map((t) => [own.has(t.id) ? 'cuotas' : /winamax/.test(t.pendingUrl || t.url) ? 'casa' : 'otra', t.active]).filter((t) => t[0] !== 'otra') })); });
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
  // (`at once`: the ones before count as just arrived; without it, 10 minutes went by)
  const send = (channel, what, home = 'Lakers', once = false) => page.evaluate(async ([c, w, h, once]) => {
    rangAt = 0; if (!once) for (const x of cards) x.got -= 600e3;
    add(c + '\n🏀 NBA\n' + h + ' vs Celtics\n' + w, Date.now(), false, c);
    for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100));
    return { cards: cards.map((x) => x.from.map((s) => s.channel).join('+')), rings };
  }, [channel, what, home, once]);
  assert.deepEqual(await send('Canal A', 'Total Over (181.5) bet365'), { cards: ['Canal A'], rings: 1 });
  assert.match(await page.textContent('.card .target'), /^OVER Más puntos/);
  assert.match(await page.textContent('.card .bet .ln'), /^Más 181,5 @/);
  assert.deepEqual(await send('Canal B', 'Total Over (182.5) bet365'), { cards: ['Canal A+Canal B'], rings: 1 });
  assert.match(await page.textContent('.card .from'), /2 canales: Canal A · Canal B/);
  assert.deepEqual((await send('Canal B', 'Total Over (182.5) bet365')).cards, ['Canal A+Canal B'], 'la misma, repetida');
  assert.deepEqual((await send('Canal B', 'Total Under (182.5) bet365')).cards, ['Canal B', 'Canal A+Canal B'], 'el otro lado');
  assert.equal((await send('Canal A', 'Handicap 1 (-3.5) bet365')).cards.length, 3, 'otro mercado');
  assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll('.card .target')].map((x) => x.textContent)), ['HÁNDICAP Lakers', 'UNDER Menos puntos', 'OVER Más puntos']);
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
  // the match with a bet: below the other one, though its alert is newer
  assert.deepEqual(await page.locator('#feed .grp .match').allTextContents(), ['Bulls vs Celtics', 'Lakers vs Celtics']);
  assert.match(await page.locator('#feed .grp').nth(1).textContent(), /Ya tienes apuesta en este partido: Más/);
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

test('Alertas: juntas por partido; Soft y Medium a la vez son la misma, también ya apostada', async () => {
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  await page.evaluate(async () => {
    await chrome.storage.local.remove('alertBets'); bets = [];
    window.rings = 0; window.chime = () => { window.rings++; };
    window.ohLookup = async (q) => { const s = JSON.stringify(q || ''), n = /Bulls/.test(s) ? 82 : /Nets/.test(s) ? 83 : 81, at = new Date().toISOString();
      const k = (x) => [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: x, b: x }] }, { name: 'Spread', updatedAt: at, lines: [{ hdp: -3.5, a: x, b: x }] }];
      return { event: { id: n, home: { 81: 'Lakers', 82: 'Bulls', 83: 'Nets' }[n], away: 'Celtics', sport: 'basketball', status: 'live', date: at, scores: { home: 50, away: 40 } }, at: Date.now(), searched: [], others: [], books: { Pinnacle: k(1.9), 'Winamax ES': n === 83 ? [] : k(2.4) } }; };
  });
  const send = (c, w, h, ago = 0) => page.evaluate(async ([c, w, h, ago]) => { rangAt = 0; for (const x of cards) x.got -= ago;
    add('Divergence LIVE ' + c + '\n🏀 NBA\n' + h + ' vs Celtics\n' + w, Date.now(), false, c); for (let i = 0; i < 60 && cards.some((x) => !x.r); i++) await new Promise((r) => setTimeout(r, 100)); return rings; }, [c, w, h, ago]);
  const feed = () => page.evaluate(() => [...document.querySelectorAll('#feed .grp')].map((g) => [g.querySelector('.match').textContent, ...[...g.querySelectorAll('.card')].map((c) => c.querySelector('.bn').textContent + ((c.querySelector('.from') || {}).textContent || ''))]));
  await send('Soft', 'Total Over (181.5) bet365', 'Lakers');
  await send('Soft', 'Total Over (181.5) bet365', 'Bulls');
  await send('Soft', 'Handicap 1 (-3.5) bet365', 'Lakers');
  assert.deepEqual(await feed(), [['Lakers 50:40 Celtics', 'HÁNDICAP', 'OVER'], ['Bulls 50:40 Celtics', 'OVER']], 'por partido, el de la más nueva arriba');
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await page.setViewportSize({ width: w, height: 900 }); await page.screenshot({ path: process.env.SHOTS + '/partido-' + n + '.png' }); }
  let r = await send('Medium', 'Total Over (182.5) bet365', 'Lakers');
  assert.equal(r, 3, 'Medium a la vez: no suena otra vez');
  await send('Medium', 'Total Over (183.5) bet365', 'Lakers');                       // the same channel, at once
  assert.deepEqual((await feed())[0], ['Lakers 50:40 Celtics', 'OVER📣 2 canales: Soft · Medium', 'HÁNDICAP']);
  // bet: down, and the rest of its match with it, below the ones without a bet
  await page.locator('.grp', { hasText: 'Bulls' }).locator('[data-placed]').click();
  await send('Soft', 'Handicap 1 (-3.5) bet365', 'Bulls');
  assert.deepEqual((await feed()).map((g) => g[0].slice(0, 5)), ['Laker', 'Bulls']);
  r = await page.evaluate(() => rings);
  assert.equal(await send('Medium', 'Total Over (181.5) bet365', 'Bulls'), r, 'a la vez que la apostada: es ella');
  assert.deepEqual((await feed())[1], ['Bulls 50:40 Celtics', 'HÁNDICAP']);
  assert.match(await page.textContent('#placed'), /Bulls – Celtics📣 2✅ Apostada/);
  assert.equal(await send('Medium', 'Total Over (182.5) bet365', 'Bulls', 200e3), r + 1, 'más tarde: otra');
  assert.deepEqual((await feed())[1], ['Bulls 50:40 Celtics', 'OVER', 'HÁNDICAP']);
  // the bets of a match, together
  await page.locator('.grp', { hasText: 'Lakers' }).locator('[data-placed]').first().click();
  await page.locator('.grp', { hasText: 'Bulls' }).locator('[data-placed]').first().click();
  const list = (s) => page.evaluate((s) => [...document.querySelectorAll(s + ' .mini')].map((x) => x.querySelector('.mm').textContent.split(' ')[0] + (x.matches('.again') ? ' +' : '')), s);
  assert.deepEqual(await list('#placed'), ['Bulls', 'Bulls +', 'Lakers']);
  // without a line, too
  await send('Soft', 'Total Over (181.5) bet365', 'Nets'); await send('Soft', 'Handicap 1 (-3.5) bet365', 'Nets');
  assert.deepEqual(await list('#rest'), ['Nets', 'Nets +']);
  await page.evaluate(() => { document.getElementById('restBox').open = true; });
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await page.setViewportSize({ width: w, height: 1100 }); await page.screenshot({ path: process.env.SHOTS + '/apostadas-' + n + '.png' }); }
  // the score moves on in the match's heading
  await page.evaluate(async () => { const f = window.ohLookup; window.ohLookup = async (...a) => { const r = await f({ q: 'Lakers' }); r.event.scores = { home: 60, away: 41 }; return r; }; const c = cards.find((x) => x.where === 'feed' && x.r.event.id === 81); c.scoreAt = 0; await refresh(c); });
  assert.ok((await feed()).some((g) => g[0] === 'Lakers 60:41 Celtics'));
  assert.deepEqual(errs, []);
  await page.evaluate(() => chrome.storage.local.remove('alertBets'));
  await page.close();
});

test('Alertas: Paf, Speedybet y LeoVegas a la misma línea son una fila, con un botón por casa', async () => {
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.goto(`chrome-extension://${id}/alertas.html`);
  await page.waitForTimeout(400);
  const see = (paf, speedy, line = 181.5) => page.evaluate(async ([p, s, h]) => {
    cards.length = 0; bets = []; await chrome.storage.local.remove('alertBets');
    const at = new Date().toISOString(), k = (x, hdp = 181.5, link) => [{ name: 'Totals', updatedAt: at, link, lines: [{ hdp, a: x, b: 1.6 }] }];
    window.ohLookup = async () => ({ event: { id: 91, home: 'Lakers', away: 'Celtics', sport: 'basketball', status: 'live', date: at }, at: Date.now(), searched: [], others: [], books: {
      Pinnacle: [{ name: 'Totals', updatedAt: at, lines: [{ hdp: 181.5, a: 1.9, b: 1.9 }, { hdp: 182.5, a: 1.95, b: 1.85 }] }], 'PAF ES': k(p), 'Winamax ES': k(2.3), 'Speedybet ES': k(s, h) } });
    add('🏀 NBA\nLakers vs Celtics\nTotal Over 181.5', Date.now());
    const c = cards[0];
    for (let i = 0; i < 60 && !c.r; i++) await new Promise((r) => setTimeout(r, 100));
    const el = document.getElementById('c-' + c.id);
    return { rows: [...el.querySelectorAll('.bet')].map((b) => [b.querySelector('.bk').textContent, ...[...b.querySelectorAll('a.go')].map((a) => a.textContent + '>' + c.pick.best[+a.dataset.i].book)]),
      weak: [...el.querySelectorAll('.weak div')].map((d) => d.querySelector('b').textContent) };
  }, [paf, speedy, line]);
  assert.deepEqual((await see(2.4, 2.4)).rows, [['PAF · Speedybet', 'PAF>PAF ES', 'Speedybet>Speedybet ES'], ['Winamax', 'Apostar>Winamax ES']]);
  if (process.env.SHOTS) for (const [n, w] of [['ancha', 1000], ['movil', 390]]) { await page.setViewportSize({ width: w, height: 600 }); await page.screenshot({ path: process.env.SHOTS + '/kambi-' + n + '.png' }); }
  assert.deepEqual((await see(2.35, 2.4)).rows[0], ['Speedybet · PAF', 'Speedybet>Speedybet ES', 'PAF 2,35>PAF ES'], 'otra cuota: lo dice su botón');
  assert.equal((await see(2.4, 2.4, 182.5)).rows.length, 3, 'otra línea: otra fila');
  // opened, it takes the other casas along (for «Apostar en segunda casa»), each with its own bet
  await see(2.4, 2.35);
  const p = await page.evaluate(async () => { goWin = false; window.matchTab = () => {}; document.addEventListener('click', (e) => e.preventDefault());
    document.querySelector('.bet a.go').click(); await new Promise((r) => setTimeout(r, 200)); return (await chrome.storage.local.get('pendingBet')).pendingBet; });
  assert.deepEqual([p.bookName, p.group === p.ts, p.mates.map((m) => [m.bookName, m.price, !!m.rule, m.live.hdp, m.bet])], ['PAF ES', true, [['Speedybet ES', 2.35, true, 181.5, 'Over 181.5'], ['Winamax ES', 2.3, true, 181.5, 'Over 181.5']]]);
  assert.deepEqual((await see(1.8, 1.8)).weak, ['PAF · Speedybet']);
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

// «Buscar en OddsHub» with a match read: the same cards as «📡 Alertas»
async function buscar(q, odds = {}) {
  const page = await ctx.newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message));
  await page.setViewportSize({ width: 1000, height: 900 });
  await page.goto(`chrome-extension://${id}/buscar.html`);
  await page.waitForTimeout(300);
  await page.evaluate((o) => {
    const at = new Date().toISOString(), tot = (...l) => [{ name: 'Totals', at, lines: l.map(([hdp, a, b]) => ({ hdp, a, b })) }];
    unit = 10;
    window.ODDS = { win: 2.3, ...o };
    lookup = async () => ({ event: { id: 77, home: 'Lakers', away: 'Celtics', league: 'NBA', sport: 'basketball', status: 'live', date: at, scores: { home: 51, away: 48 }, clock: { statusDetail: '3rd Quarter' } },
      at: Date.now(), bookCount: 40, searched: [], fit: 100, others: [{ id: 78, home: 'Lakers B', away: 'Celtics B', status: 'pending', date: at }],
      books: { Pinnacle: tot([180.5, 1.85, 1.97], [181.5, 1.91, 1.91]), 'Winamax ES': tot([181.5, window.ODDS.win, 1.7], [180.5, 2.12, 1.75], [182.5, 2.32, 1.7]), 'Retabet ES': tot([181.5, 1.8, 1.9]), 'Paf ES': tot([181.5, window.ODDS.paf || 2.2, 1.7]) } });
  }, odds);
  await page.fill('#q', q);
  await page.press('#q', 'Enter');
  await page.waitForSelector('.card .match');
  return { page, errs };
}
const ALERT = '🏀 NBA\nLakers vs Celtics\nTotal Over 181.5';

test('Buscar en OddsHub: como «📡 Alertas»: una fila por casa con valor, y lo demás plegado', async () => {
  const { page, errs } = await buscar(ALERT);
  const see = () => page.evaluate(() => [...document.querySelectorAll('#out .bet')].filter((x) => x.checkVisibility()).map((x) => x.querySelector('.bk').textContent + ' ' + x.dataset.k.split('|')[2]));
  assert.deepEqual((await see()).map((x) => x.split(' ')[0]), ['Winamax', 'Paf']);
  assert.match(await page.textContent('.match'), /Lakers 51:48 Celtics/);
  assert.match(await page.textContent('.target'), /Más/);
  assert.match(await page.textContent('details[data-box="*"] > summary'), /Sin valor \(1\)/);
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/buscar.png', fullPage: true });

  // the odds you see at the casa, typed: EV and stake at once, and it stays in sight as OddsHub is read again
  const box = page.locator('.casa[data-book="Winamax ES"] input.od').first();
  const ev = () => page.textContent('.casa[data-book="Winamax ES"] .ev');
  const was = await ev();
  await box.fill('1,5');
  assert.notEqual(await ev(), was);
  assert.equal(await page.textContent('.casa[data-book="Winamax ES"] .st'), '0 €');
  await page.evaluate(() => search('', 77));
  assert.equal(await page.evaluate(() => document.activeElement.value), '1,50', 'sigues escribiendo ahí');
  assert.ok(await box.isVisible());

  // unfolded stays unfolded
  await page.click('details[data-box="*"] > summary');
  await page.click('.casa[data-book="Retabet ES"] details > summary');
  await page.evaluate(() => search('', 77));
  assert.ok((await see()).some((x) => /^Retabet/.test(x)));
  await page.fill('.other[data-book="Retabet ES"] .ol', '180,5');
  await page.fill('.other[data-book="Retabet ES"] .oo', '2,2');
  assert.match(await page.textContent('.other[data-book="Retabet ES"] .res'), /justa .*EV \+.*stake \d+ €/);
  await page.click('#allm > summary');
  assert.equal(await page.locator('#allm tr.pin').count(), 2);
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/buscar-abierto.png', fullPage: true });
  assert.deepEqual(errs, []);
  await page.close();
});

test('Buscar en OddsHub: sin valor en ninguna, se ven igual; y si lo pliegas, plegado se queda', async () => {
  const { page, errs } = await buscar(ALERT, { win: 1.9, paf: 1.95 });
  await page.evaluate(() => { window.L = lookup; lookup = async () => { const r = await window.L(); r.books['Winamax ES'][0].lines = [{ hdp: 181.5, a: 1.9, b: 1.7 }]; return r; }; return search('', 77); });
  assert.equal(await page.locator('.card.valor').count(), 0);
  assert.ok(await page.locator('.casa[data-book="Paf ES"] .bet').isVisible());
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/buscar-nada.png', fullPage: true });
  await page.click('details[data-box="*"] > summary');
  await page.evaluate(() => search('', 77));
  assert.equal(await page.locator('.casa[data-book="Paf ES"] .bet').isVisible(), false);
  assert.deepEqual(errs, []);
  await page.close();
});

test('Buscar en OddsHub: Paf y Speedybet, una fila; la que abres manda y su boleto sale en ella', async () => {
  const { page, errs } = await buscar(ALERT);
  await page.evaluate(() => { document.addEventListener('click', (e) => { if (e.target.closest('a.go')) e.preventDefault(); });
    window.L = lookup; lookup = async () => { const r = await window.L(); r.books['Speedybet ES'] = r.books['Paf ES']; return r; }; return search('', 77); });
  const casa = () => page.evaluate(() => [...document.querySelectorAll('#out .casa')].filter((x) => x.checkVisibility()).map((x) => [x.querySelector('.bk').textContent, ...[...x.querySelector('.bet').querySelectorAll('a.go')].map((a) => a.textContent)]));
  assert.deepEqual(await casa(), [['Winamax', 'Apostar'], ['Paf · Speedybet', 'Paf', 'Speedybet']]);
  await page.click('.casa[data-book="Paf ES"] a.go >> text=Speedybet');
  assert.match(await page.evaluate(() => lastOpen.key), /^Speedybet ES/);
  await page.evaluate(() => chrome.storage.local.set({ bookieReading: { pendingTs: lastOpen.ts, odds: 2.15, ev: 0.07, euros: 12 } }));
  await page.waitForSelector('.casa[data-book="Speedybet ES"] .slip');
  assert.deepEqual((await casa())[1], ['Speedybet · Paf', 'Speedybet', 'Paf 2,20']);
  assert.match(await page.textContent('.slip'), /En el boleto de Speedybet: @2,15 · stake 12 €/);
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/buscar-kambi.png', fullPage: true });
  await page.click('#allm > summary');
  assert.match(await page.textContent('#allm'), /Paf · Speedybet/);
  assert.deepEqual(errs, []);
  await page.close();
});

test('Buscar en OddsHub: la que abres queda señalada, con lo que dice su boleto', async () => {
  const { page, errs } = await buscar('Lakers');
  await page.evaluate(() => document.addEventListener('click', (e) => { if (e.target.closest('a.go')) e.preventDefault(); }));
  assert.match(await page.textContent('.casa[data-book="Winamax ES"] .ln'), /Más de 18\d,5/, 'sin alerta, el nombre entero');
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + '/buscar-mano.png', fullPage: true });
  await page.click('.casa[data-book="Winamax ES"] a.go');
  assert.equal(await page.locator('.bet.open').count(), 1);
  await page.evaluate(() => chrome.storage.local.set({ bookieReading: { pendingTs: lastOpen.ts, odds: 1.6, ev: -0.2, euros: 0 } }));
  await page.waitForSelector('.casa[data-book="Winamax ES"] .slip');
  assert.match(await page.textContent('.slip'), /En el boleto: @1,60 · sin valor/);
  assert.ok(await page.locator('.bet.open').isVisible(), 'aunque ya no tenga valor, no se esconde');
  if (process.env.SHOTS) { await page.setViewportSize({ width: 480, height: 900 }); await page.screenshot({ path: process.env.SHOTS + '/buscar-movil.png', fullPage: true }); }
  assert.deepEqual(errs, []);
  await page.close();
});
