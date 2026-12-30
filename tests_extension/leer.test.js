const { test: all, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { start } = require('./rig.js');
const { REF, PAGES } = require('./casas.js');

// SHARD=2/4: only the second of each four, so that CI runs them on four machines
const [SHARD, SHARDS] = (process.env.SHARD || '1/1').split('/').map(Number);
let count = 0;
const test = (...args) => (count++ % SHARDS === SHARD - 1 ? all(...args) : undefined);

let rig;
before(async () => { rig = await start(); });
after(async () => { if (rig) await rig.stop(); });

// n settled bets, the newest first, one every `step` days
const settled = (n, step = 0.5) => Array.from({ length: n }, (_, i) => ({ n: n - i, days: 0.2 + i * step, closed: 0.1 + i * step, won: i % 2 === 0 }));
const nums = (bets) => bets.map((b) => +/Local(\d+)/.exec(b.event || '')?.[1]).sort((a, b) => a - b);
const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);

for (const casa of ['betfair', 'winamax', 'pokerstars', 'paf']) {
  const book = PAGES[casa].book;
  test(`${book}: todas entran con su referencia, y repetir no duplica`, async () => {
    await rig.reset();
    rig.bets[casa] = settled(24);
    const a = (await rig.read(casa))[book];
    assert.equal(a.state, 'ok', a.text);
    const bets = await rig.tracker.bets();
    assert.deepEqual(nums(bets), range(1, 24));
    assert.deepEqual(new Set(bets.map((b) => b.ticket_id)), new Set(range(1, 24).map(REF[casa])));
    assert.ok((await rig.tracker.state())[book.toLowerCase()], 'queda apuntada la lectura');
    const b = (await rig.read(casa))[book];
    assert.match(b.text, /Nada nuevo/);
    assert.equal((await rig.tracker.bets()).length, 24);
  });
}

for (const casa of ['winamax', 'pokerstars', 'paf']) {
  const book = PAGES[casa].book;
  test(`${book}: las abiertas entran como pendientes y se resuelven aunque estén muy abajo`, async () => {
    await rig.reset();
    const all = settled(24, 0.2);
    const late = new Set([16, 4]);                       // puestos 9 y 21 de la lista
    rig.bets[casa] = all.map((b) => ({ ...b, open: late.has(b.n) }));
    const a = (await rig.read(casa))[book];
    assert.equal(a.state, 'ok', a.text);
    let bets = await rig.tracker.bets();
    assert.equal(bets.length, 24);
    assert.deepEqual(nums(bets.filter((b) => b.status === 'pending')), [4, 16]);
    rig.bets[casa] = all;
    const b = (await rig.read(casa))[book];
    assert.match(b.text, /2 leídas · 2 resueltas/);
    bets = await rig.tracker.bets();
    assert.equal(bets.length, 24);
    assert.equal(bets.filter((x) => x.status === 'pending').length, 0);
  });
}

test('Betfair: dos desplegables en la misma apuesta es una sola apuesta', async () => {
  await rig.reset();
  rig.bets.betfair = settled(8).map((b) => ({ ...b, dup: b.n % 2 === 0 }));
  const r = (await rig.read('betfair')).Betfair;
  assert.match(r.text, /8 leídas · 8 nuevas/);
  assert.equal((await rig.tracker.bets()).length, 8);
});

test('Betfair: la que no se abre no se guarda a medias, se avisa, y a la siguiente entra', async () => {
  await rig.reset();
  rig.bets.betfair = settled(8).map((b) => ({ ...b, noopen: b.n === 6 }));
  const r = (await rig.read('betfair')).Betfair;
  assert.equal(r.state, 'warn');
  assert.match(r.text, /1 no se abrió/);
  assert.deepEqual(nums(await rig.tracker.bets()), [1, 2, 3, 4, 5, 7, 8]);
  assert.equal((await rig.tracker.state()).betfair, undefined, 'la casa no queda al día');
  rig.bets.betfair = settled(8);
  const again = (await rig.read('betfair')).Betfair;
  assert.match(again.text, /1 leída · 1 nueva/);
  assert.deepEqual(nums(await rig.tracker.bets()), range(1, 8));
});

test('Betfair: una pendiente que ya debería estar resuelta y no sale, se dice', async () => {
  await rig.reset();
  rig.bets.paf = [];
  rig.bets.betfair = settled(5).map((b) => ({ ...b, word: b.n !== 1 }));       // la nº 1 no dice cómo acabó: queda pendiente
  await rig.read('betfair');
  assert.deepEqual(nums((await rig.tracker.bets()).filter((b) => b.status === 'pending')), [1]);
  rig.bets.betfair = settled(5).filter((b) => b.n !== 1);
  const r = (await rig.read('betfair')).Betfair;
  assert.equal(r.state, 'warn');
  assert.match(r.text, /1 pendiente que ya debería estar resuelta no sale en la casa: Local1/);
});

test('La IA se salta una entre varias: se relee sola', async () => {
  await rig.reset({ skip: [3] });
  rig.bets.winamax = settled(6);
  const r = (await rig.read('winamax')).Winamax;
  assert.equal(r.state, 'ok', r.text);
  assert.deepEqual(nums(await rig.tracker.bets()), range(1, 6));
});

test('La que la IA no entiende queda en «Por guardar» y se dice', async () => {
  await rig.reset({ never: [3] });
  rig.bets.winamax = settled(6);
  const r = (await rig.read('winamax')).Winamax;
  assert.equal(r.state, 'warn');
  assert.match(r.text, /1 sin leer/);
  const bets = await rig.tracker.bets();
  assert.equal(bets.length, 6);
  assert.equal(bets.find((b) => b.ticket_id === REF.winamax(3)).state, 'draft');
});

test('Si la IA se cae, nada se pierde: a la siguiente entran todas', async () => {
  await rig.reset({ down: 50 });
  rig.bets.winamax = settled(6);
  const r = (await rig.read('winamax')).Winamax;
  assert.equal(r.state, 'warn');
  assert.match(r.text, /6 no se guardaron/);
  assert.equal((await rig.tracker.state()).winamax, undefined);
  await fetch('http://127.0.0.1:' + new URL(rig.tracker.code.split('#')[0]).port + '/_test/reset', { method: 'POST', body: '{}' });
  assert.match((await rig.read('winamax')).Winamax.text, /6 leídas · 6 nuevas/);
});

test('Sin apuestas abiertas ni resueltas nuevas no se queja', async () => {
  await rig.reset();
  rig.bets.pokerstars = settled(3);
  const r = (await rig.read('pokerstars')).PokerStars;
  assert.equal(r.state, 'ok', r.text);
});

// the small box on the page: what it says, and where one of its buttons is
const now = (p) => p.evaluate(() => { const h = document.querySelector('[data-bt-now]'); return h ? [...h.shadowRoot.querySelectorAll('#t, #k, #msg, #n')].map((e) => e.textContent).join(' | ') : ''; });
const nowBtn = async (p, id) => { const r = await p.evaluate((id) => { const b = document.querySelector('[data-bt-now]').shadowRoot.getElementById(id).getBoundingClientRect(); return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; }, id); await p.mouse.click(r.x, r.y); };

test('Desde la extensión: lee la página en la que estás, la deja abierta y se acuerda', async () => {
  await rig.reset();
  rig.bets.winamax = settled(12).map((b) => ({ ...b, open: b.n === 12 }));
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.winamax.url);
  const tab = await rig.page.evaluate(async (u) => (await chrome.tabs.query({ url: u }))[0].id, PAGES.winamax.url);
  await rig.page.goto(rig.url('popup.html'));
  const [leer] = await Promise.all([rig.ctx.waitForEvent('page'), rig.page.evaluate((t) => chrome.runtime.sendMessage({ type: 'openLeer', tab: t }), tab)]);
  const r = (await rig.result(leer)).Winamax;
  assert.equal(r.state, 'ok', r.text);
  assert.equal((await rig.tracker.bets()).length, 12);
  assert.ok(!casa.isClosed());
  assert.match(await now(casa), /12 nuevas/);
  assert.equal((await rig.page.evaluate(() => chrome.storage.local.get('histSrc'))).histSrc.Winamax.mode, 'pages');
  await casa.close();
  await leer.close();
  await rig.page.goto(rig.url('leer.html'));
});

test('Copiar a mano no marca nada hasta «Ya está pegado»', async () => {
  await rig.reset();
  rig.bets.betfair = settled(5);
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.betfair.url);
  const tab = await rig.page.evaluate(async (u) => (await chrome.tabs.query({ url: u }))[0].id, PAGES.betfair.url);
  const run = () => rig.page.evaluate(async (t) => {
    await chrome.scripting.executeScript({ target: { tabId: t }, files: ['historial.js'] });
    const [r] = await chrome.scripting.executeScript({ target: { tabId: t }, func: async () => {
      navigator.clipboard.writeText = async () => {};
      await window.__betTracker.run({ newOnly: true, count: 20 });
      return (window.__betTracker.lastText.match(/ID de Apuesta/g) || []).length;
    } });
    return r.result;
  }, tab);
  const press = (re) => casa.evaluate((src) => {
    [...document.querySelector('[data-bt-panel]').shadowRoot.querySelectorAll('button')].find((b) => new RegExp(src).test(b.textContent)).click();
  }, re);
  assert.equal(await run(), 5);
  await press('^Copiar$');
  await casa.waitForTimeout(300);
  assert.equal(await run(), 5, 'copiadas sin pegar: siguen siendo nuevas');
  await press('^Copiar$');
  await casa.waitForTimeout(300);
  await press('Ya está pegado');
  await casa.waitForTimeout(300);
  assert.equal(await run(), 0);
  await casa.close();
});

// How many times the made-up Winamax drew a page (each page turn is one).
async function turns(run) {
  let last = 0;
  const on = async (p) => { const t = setInterval(async () => { try { last = Math.max(last, (await p.evaluate(() => window.turns)) || 0); } catch (_) { clearInterval(t); } }, 100); };
  rig.ctx.on('page', on);
  try { return [await run(), last]; } finally { rig.ctx.off('page', on); }
}

test('Winamax, dónde para: una antigua que sigue abierta no hace bajar hasta su fecha', async () => {
  await rig.reset();
  const all = settled(100, 1);                         // one a day
  rig.bets.winamax = all.map((b) => ({ ...b, open: b.n === 60 }));   // placed 40 days ago
  await rig.read('winamax');
  const [r, n] = await turns(() => rig.read('winamax'));
  assert.equal(r.Winamax.state, 'ok', r.Winamax.text);
  assert.ok(n <= 6, 'páginas: ' + n);
});

test('Winamax, dónde para: la última página repetida es el final', async () => {
  await rig.reset();
  rig.bets.winamax = Object.assign(settled(14, 0.5), { loop: true });
  const [r, n] = await turns(() => rig.read('winamax'));
  assert.equal(r.Winamax.state, 'ok', r.Winamax.text);
  assert.match(r.Winamax.text, /14 leídas · 14 nuevas/);
  assert.ok(n <= 10, 'páginas: ' + n);
});

test('Winamax, dónde para: si «En curso» enseña las finalizadas, no las lee como abiertas', async () => {
  await rig.reset();
  rig.bets.winamax = Object.assign(settled(100, 1), { stuckTab: true });
  const [r, n] = await turns(() => rig.read('winamax'));
  assert.ok(n <= 9, 'páginas: ' + n);
  assert.equal((await rig.tracker.bets()).filter((b) => b.status === 'pending').length, 0);
  assert.match(r.Winamax.text, /no he visto todas las abiertas/);
});

const ymd = (days) => { const d = new Date(Date.now() - days * 864e5); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
for (const casa of ['winamax', 'betfair']) {
  test(`No leer antes de: ${casa} no guarda las de antes, y repetir no trae nada`, async () => {
    await rig.reset();
    const all = settled(40, 1);                        // one a day
    rig.bets[casa] = all;
    await rig.store({ histSince: ymd(5) });
    const [r, n] = await turns(() => rig.read(casa));
    const a = r[PAGES[casa].book];
    assert.equal(a.state, 'ok', a.text);
    const got = nums(await rig.tracker.bets());
    assert.ok(got.length >= 5 && got.length <= 6 && got[0] >= 35, 'leídas: ' + got);
    if (casa === 'winamax') assert.ok(n <= 4, 'páginas: ' + n);
    assert.match((await rig.read(casa))[PAGES[casa].book].text, /Nada nuevo/);
  });
}

test('Tracker: lo que copia Apostar trae el código, las casas y nada más', async () => {
  await rig.reset();
  await rig.page.evaluate(() => chrome.storage.local.clear());
  await rig.page.goto(rig.url('ajustes.html'));
  const pack = { tracker: 1, botCode: 'https://x.up.railway.app#ext:1', histSrc: { Paf: { url: 'https://www.paf.es/a', mode: 'run', at: 1 }, Malo: { url: 'javascript:1' } }, 'sig:paf.es': { tag: 'div' }, otra: 1 };
  await rig.page.fill('#botCode', JSON.stringify(pack));
  await rig.page.dispatchEvent('#botCode', 'change');
  await rig.page.waitForFunction(() => /con 1 casa/.test(document.getElementById('botState').textContent));
  const all = await rig.page.evaluate(() => chrome.storage.local.get(null));
  assert.deepEqual(Object.keys(all).sort(), ['botCode', 'histSrc', 'sig:paf.es']);
  assert.deepEqual(Object.keys(all.histSrc), ['Paf']);
  assert.equal(all.botCode, pack.botCode);
  await rig.page.goto(rig.url('leer.html'));
});

// PokerStars, the tab «Abiertas»: slow, deaf to script clicks, or showing the settled ones
for (const [tab, what] of [['late', 'tarda en cambiar'], ['real', 'solo hace caso a clics reales']]) {
  test(`PokerStars, pestañas: ${what}, y cada lista se lee como lo que es`, async () => {
    await rig.reset();
    rig.bets.pokerstars = Object.assign(settled(8).map((b) => ({ ...b, open: b.n > 6 })), { tab });
    const r = (await rig.read('pokerstars')).PokerStars;
    assert.equal(r.state, 'ok', r.text);
    const bets = await rig.tracker.bets();
    assert.deepEqual(nums(bets), range(1, 8));
    assert.deepEqual(nums(bets.filter((b) => b.status === 'pending')), [7, 8]);
  });
}
for (const [what, bets, n] of [['ninguna abierta', settled(3), 3], ['ninguna cerrada', settled(2).map((b) => ({ ...b, open: true })), 2], ['ninguna de ninguna clase', [], 0]]) {
  test(`PokerStars con ${what}: no es un error`, async () => {
    await rig.reset();
    rig.bets.pokerstars = bets;
    const r = (await rig.read('pokerstars')).PokerStars;
    assert.equal(r.state, 'ok', r.text);
    assert.equal((await rig.tracker.bets()).length, n);
  });
}
test('PokerStars: un marcador en la página («1 2») no son números de página, ni su «›» la siguiente', async () => {
  await rig.reset();
  rig.bets.pokerstars = Object.assign(settled(5).map((b) => ({ ...b, open: b.n > 3 })), { live: true });
  const r = (await rig.read('pokerstars')).PokerStars;
  assert.equal(r.state, 'ok', r.text);
  assert.deepEqual(nums((await rig.tracker.bets()).filter((b) => b.status === 'pending')), [4, 5]);
});
test('PokerStars: si no ve todas las abiertas, dice por qué', async () => {
  await rig.reset();
  rig.bets.pokerstars = Object.assign(settled(6), { tab: 'stuck' });
  assert.match((await rig.read('pokerstars')).PokerStars.text, /no he visto todas las abiertas \(la página no cambia a ellas\)/);
});
for (const n of [0, 1, 14]) {
  test(`888sport con ${n}: va a su historial, y «Más información» no es una apuesta`, async () => {
    await rig.reset();
    rig.bets.sport888 = settled(n);
    const r = (await rig.read('sport888'))['888sport'];
    assert.deepEqual(nums(await rig.tracker.bets()), n ? range(1, n) : [], r.text);
    if (!n) { assert.match(r.text, /No veo apuestas/); return; }
    assert.equal(r.state, 'ok', r.text);
    assert.match(r.text, new RegExp(n + ' leídas?'));
    assert.match((await rig.read('sport888'))['888sport'].text, /Nada nuevo/);
    assert.equal((await rig.tracker.bets()).length, n);
  });
}
test('PokerStars, pestañas: si «Abiertas» enseña las cerradas, ninguna entra como pendiente', async () => {
  await rig.reset();
  rig.bets.pokerstars = Object.assign(settled(6), { tab: 'stuck' });
  const r = (await rig.read('pokerstars')).PokerStars;
  assert.match(r.text, /no he visto todas las abiertas/);
  const bets = await rig.tracker.bets();
  assert.deepEqual(nums(bets), range(1, 6));
  assert.equal(bets.filter((b) => b.status === 'pending').length, 0);
});

for (const where of ['Leer apuestas', 'la casa']) {
  test(`Parar desde ${where}: para enseguida y no guarda lo que leía`, async () => {
    await rig.reset();
    rig.bets.pokerstars = Object.assign(settled(10), { slow: 700 });
    await rig.store({ histSrc: { PokerStars: { url: PAGES.pokerstars.url, mode: 'openPages', at: 1 } } });
    const wait = rig.ctx.waitForEvent('page');
    await rig.page.goto('about:blank');
    await rig.page.goto(rig.url('leer.html?auto=1'));
    const casa = await wait;
    await casa.waitForFunction(() => window.clicks >= 2, null, { timeout: 40e3 });
    const t = Date.now();
    if (where === 'la casa') {
      assert.match(await now(casa), /^Leyendo PokerStars/);
      await nowBtn(casa, 'stop');
    } else await rig.page.evaluate(() => document.getElementById('stop').click());
    const r = (await rig.result()).PokerStars;
    assert.ok(Date.now() - t < 12e3, 'tarda ' + (Date.now() - t));
    assert.match(r.text, /Parada\. No se ha guardado nada/);
    assert.equal((await rig.tracker.bets()).length, 0);
    assert.deepEqual(await rig.tracker.state(), {});
  });
}

test('Deshacer: quita lo de la última lectura, y la siguiente lo vuelve a leer', async () => {
  await rig.reset();
  const all = settled(30, 0.2);
  rig.bets.winamax = all.filter((b) => b.n <= 4).map((b) => ({ ...b, open: b.n === 4 }));
  await rig.read('winamax');
  const was = await rig.tracker.state();
  rig.bets.winamax = all;
  assert.match((await rig.read('winamax')).Winamax.text, /26 nuevas · 1 resuelta/);
  await rig.page.click('.menu summary');
  await rig.page.click('[data-undo="Winamax"]');
  await rig.page.waitForFunction(() => /Deshecha/.test(document.querySelector('.st').textContent));
  const bets = await rig.tracker.bets();
  assert.deepEqual(nums(bets), range(1, 4));
  assert.deepEqual(nums(bets.filter((b) => b.status === 'pending')), [4]);
  assert.deepEqual(await rig.tracker.state(), was);
  assert.equal(await rig.page.locator('[data-undo]').count(), 0);
  assert.match((await rig.read('winamax')).Winamax.text, /26 nuevas · 1 resuelta/);
});

test('Ver estado: del cuadro de la casa a la página que está leyendo, sin abrir otra', async () => {
  await rig.reset();
  await rig.page.goto('about:blank');
  rig.bets.pokerstars = Object.assign(settled(4), { slow: 300 });
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.pokerstars.url);
  const menu = await rig.ctx.newPage();
  await menu.goto(rig.url('ajustes.html'));
  const wait = rig.ctx.waitForEvent('page');
  await menu.evaluate(async (u) => { const t = (await chrome.tabs.query({})).find((x) => (x.url || '').startsWith(u)); await chrome.runtime.sendMessage({ type: 'openLeer', tab: t.id }); }, PAGES.pokerstars.url);
  const leer = await wait;
  await casa.bringToFront();
  await casa.waitForFunction(() => window.clicks >= 1, null, { timeout: 40e3 });
  await nowBtn(casa, 'see');
  // (by its context: Chrome 153 doesn't give the address of an extension's own tabs)
  const front = () => menu.evaluate(async () => Promise.all((await chrome.runtime.getContexts({ contextTypes: ['TAB'] })).filter((c) => /leer\.html/.test(c.documentUrl))
    .map(async (c) => (await chrome.tabs.get(c.tabId)).active)));
  for (let i = 0; i < 20 && !(await front())[0]; i++) await new Promise((r) => setTimeout(r, 100));
  assert.deepEqual(await front(), [true]);
  assert.match(await leer.evaluate(() => document.getElementById('sum').textContent), /Leyendo/);
  assert.equal((await rig.result(leer)).PokerStars.state, 'ok');
  await leer.goto(rig.url('leer.html'));               // opened again: how it ended
  await leer.waitForFunction(() => /4 nuevas/.test((document.querySelector('.st') || {}).textContent || ''));
  for (const p of [casa, menu, leer]) await p.close();
});

// ── «Comprobar que no falta ninguna» ──
const dayAgo = (n) => { const d = new Date(Date.now() - n * 864e5); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const tally = (r) => r.bets.reduce((o, b) => { const s = /^(falta|papelera|está|ya resuelta|parecida|no se abrió)/.exec(b)[1]; o[s] = (o[s] || 0) + 1; return o; }, {});

for (const casa of ['betfair', 'winamax', 'pokerstars', 'paf']) {
  const book = PAGES[casa].book;
  test(`Comprobar ${book}: dice cuáles faltan hasta la fecha, no guarda nada, y se pueden guardar esas`, async () => {
    await rig.reset();
    const all = settled(24, 0.5);
    rig.bets[casa] = all.filter((b) => ![3, 15, 20].includes(b.n));
    await rig.read(casa);
    const kept = await rig.tracker.bets(), st = await rig.tracker.state();
    assert.equal(kept.length, 21);
    rig.bets[casa] = all;                                // the 3 is older than the date
    const r = (await rig.check(dayAgo(7), casa))[book];
    assert.equal(r.state, 'warn', r.text);
    assert.match(r.text, /2 faltan en el tracker/);
    const t = tally(r);
    assert.equal(t.falta, 2, JSON.stringify(t));
    assert.ok(t['está'] >= 10 && t['está'] <= 14, JSON.stringify(t));
    assert.deepEqual(r.bets.slice(0, 2).map((b) => b.includes(REF[casa](20)) || b.includes(REF[casa](15))), [true, true]);
    assert.deepEqual(await rig.tracker.bets(), kept, 'no guarda nada');
    assert.deepEqual(await rig.tracker.state(), st, 'no la marca como leída');
    await rig.page.click('[data-put]');
    await rig.page.waitForFunction(() => /✅ Guardadas/.test(document.getElementById('sum').textContent));
    assert.deepEqual(nums((await rig.tracker.bets()).slice(21)), [15, 20]);
    const again = (await rig.check(dayAgo(7), casa))[book];
    assert.equal(again.state, 'ok', again.text);
    assert.match(again.text, /no falta ninguna/);
  });
}

test('Comprobar: si la casa no enseña fechas, valen las que tiene el tracker', async () => {
  await rig.reset();
  const all = settled(30, 1);
  rig.bets.pokerstars = Object.assign(all.filter((b) => b.n !== 28), { nodate: true });
  await rig.read('pokerstars');
  rig.bets.pokerstars = Object.assign(all, { nodate: true });
  const r = (await rig.check(dayAgo(8), 'pokerstars')).PokerStars;
  const t = tally(r);
  assert.equal(t.falta, 1, r.text);
  assert.ok(t['está'] <= 9, JSON.stringify(t));
});

test('Comprobar: lo de la papelera no falta, no vuelve al leer, y una resuelta que aquí sigue pendiente se dice', async () => {
  await rig.reset();
  const all = settled(12, 0.5);
  rig.bets.winamax = all.map((b) => ({ ...b, open: b.n === 6 }));
  await rig.read('winamax');
  await rig.tracker.trash([REF.winamax(9), REF.winamax(4)]);
  rig.bets.winamax = all;
  let r = (await rig.check(dayAgo(20), 'winamax')).Winamax;
  assert.deepEqual(tally(r), { 'ya resuelta': 1, papelera: 2, 'está': 9 });
  assert.match(r.text, /no falta ninguna/);
  assert.match(r.text, /2 en la Papelera/);
  // read again as if for the first time: they stay deleted
  await rig.tracker.forget();
  r = (await rig.read('winamax')).Winamax;
  const bets = await rig.tracker.bets();
  assert.equal(bets.length, 12);
  assert.deepEqual(nums(bets.filter((b) => b.state === 'discarded')), [4, 9]);
});

test('Comprobar: «Parar» compara lo que había visto y no guarda nada', async () => {
  await rig.reset();
  rig.bets.pokerstars = Object.assign(settled(40, 0.2), { slow: 300 });
  await rig.store({ histSrc: { PokerStars: { url: PAGES.pokerstars.url, mode: 'openPages', at: 1 } } });
  await rig.page.goto('about:blank');
  await rig.page.goto(rig.url('leer.html'));
  await rig.page.waitForTimeout(300);
  await rig.page.click('#more > summary');
  await rig.page.fill('#checkTo', dayAgo(30));
  await rig.page.click('#check');
  await rig.page.waitForFunction(() => /Mirando las resueltas/.test(document.getElementById('list').textContent), null, { timeout: 60e3 });
  await rig.page.waitForTimeout(5000);
  await rig.page.evaluate(() => document.getElementById('stop').click());
  const r = (await rig.result()).PokerStars;
  assert.equal(r.state, 'warn');
  assert.match(r.text, /la has parado/);
  assert.equal((await rig.tracker.bets()).length, 0);
});

// «entrar solo»: the session is closed and the password manager fills the form in
const signed = (o = {}) => rig.store({ histSrc: { Winamax: { url: PAGES.winamax.url, mode: 'pages', at: 1, login: true, ...o } } });
const kept = async () => (await rig.page.evaluate(() => chrome.storage.local.get(null)));
const closeCasas = async () => { for (const p of rig.ctx.pages()) if (p !== rig.page) await p.close(); };
for (const away of [false, true]) test('Entrar solo: pulsa «Entrar» una vez y lee' + (away ? ', aunque la casa le lleve a su portada' : ''), async () => {
  await rig.reset();
  rig.bets.winamax = settled(5);
  rig.login.winamax = { away };
  await signed();
  const r = (await rig.again()).Winamax;
  assert.equal(r.state, 'ok', r.text);
  assert.deepEqual(rig.pressed, ['/entrar']);
  assert.deepEqual(nums(await rig.tracker.bets()), range(1, 5));
  const all = await kept();
  assert.equal(all.histSrc.Winamax.login, true);
  assert.equal(all.histSrc.Winamax.tried, undefined);
  assert.ok(!JSON.stringify(all).includes('secreta-123'), 'la contraseña no se guarda');
});
test('Entrar solo: apagado si no se activa, y se activa por casa', async () => {
  await rig.reset();
  rig.bets.winamax = settled(3);
  rig.login.winamax = {};
  const r = (await rig.read('winamax')).Winamax;
  assert.match(r.text, /Sesión cerrada: te dejo su pestaña/);
  assert.deepEqual(rig.pressed, []);
  await closeCasas();
  await rig.page.click('.menu summary');
  await rig.page.click('[data-login="Winamax"]');
  await rig.page.waitForFunction(() => /Entrar solo: sí/.test(document.querySelector('[data-login]').textContent));
  assert.equal((await rig.again()).Winamax.state, 'ok');
  assert.deepEqual(rig.pressed, ['/entrar']);
});
test('Entrar solo: si no entra, no insiste hasta que entres tú', async () => {
  await rig.reset();
  rig.bets.winamax = settled(3);
  rig.login.winamax = { wrong: true };
  await signed();
  let r = (await rig.again()).Winamax;
  assert.match(r.text, /he pulsado «Entrar» una vez y sigue pidiendo/);
  assert.deepEqual(rig.pressed, ['/entrar']);
  await closeCasas();
  r = (await rig.again()).Winamax;
  assert.match(r.text, /no insisto/);
  assert.deepEqual(rig.pressed, ['/entrar']);
  await closeCasas();
  rig.login.winamax = { in: true };                      // you did
  assert.equal((await rig.again()).Winamax.state, 'ok');
  assert.equal((await kept()).histSrc.Winamax.tried, undefined);
});
for (const [what, l, says, n] of [['pide un SMS', { sms: true }, /pide un código/, 1], ['hay un captcha', { captcha: true }, /captcha/, 0],
  ['nadie rellena la contraseña', { fill: false }, /no se ha rellenado/, 0], ['hay dos contraseñas', { two: true }, /no reconozco su formulario/, 0]]) test('Entrar solo: ' + what, async () => {
  await rig.reset();
  rig.bets.winamax = settled(3);
  rig.login.winamax = l;
  await signed();
  const r = (await rig.again()).Winamax;
  assert.equal(r.state, 'bad');
  assert.match(r.text, says);
  assert.equal(rig.pressed.length, n);
  assert.ok(rig.ctx.pages().some((p) => /winamax/.test(p.url())), 'su pestaña se queda abierta');
  assert.equal((await rig.tracker.bets()).length, 0);
  await closeCasas();
});

// ── Paf, Speedybet, Retabet as they show it all, and «Buscar las que no sé leer» ──
for (const [casa, ref] of [['pafhoy', 'paf'], ['speedybet', 'paf'], ['retabet', 'retabet']]) {
  const book = PAGES[casa].book;
  test(`Sin desplegar, ${casa}: copia la lista entera, y repetir no duplica`, async () => {
    await rig.reset();
    rig.bets[casa] = settled(23);
    const a = (await rig.read(casa))[book];
    assert.equal(a.state, 'ok', a.text);
    const bets = await rig.tracker.bets();
    assert.deepEqual(nums(bets), range(1, 23));
    assert.deepEqual(new Set(bets.map((b) => b.ticket_id)), new Set(range(1, 23).map(REF[ref])));
    assert.deepEqual(new Set(bets.map((b) => b.bookmaker)), new Set([book]));
    assert.match((await rig.read(casa))[book].text, /Nada nuevo/);
  });
}
for (const casa of ['pafhoy', 'speedybet']) {
  test(`Desplegando, ${casa}: el deporte de cada una, sin IA y sin tocar «Cobrar apuesta»`, async () => {
    await rig.reset({ rules: 1 });
    const own = { 1: 'Balonmano / Alemania / Bundesliga', 3: 'Fútbol / Inglaterra / National League', 4: 'Bandy / Suecia / Elitserien' };
    rig.bets[casa] = settled(14).map((b) => ({ ...b, open: b.n > 12 && casa === 'pafhoy', ...(own[b.n] ? { sport: own[b.n], legs: [['Resultado Final: Empate', `Local${b.n} - Visitante${b.n}`]] } : {}) }));
    const a = (await rig.read(casa))[PAGES[casa].book];
    assert.equal(a.state, 'ok', a.text);
    const bets = await rig.tracker.bets(), of = Object.fromEntries(bets.map((b) => [+/Local(\d+)/.exec(b.event)[1], b]));
    assert.deepEqual(nums(bets), range(1, 14));
    assert.deepEqual([1, 2, 3, 4].map((n) => of[n].sport), ['Handball', 'Football', 'Football', 'Other']);
    assert.equal(of[1].competition, 'Alemania / Bundesliga');
    assert.deepEqual(rig.pressed, []);
  });
}
for (const [casa, how] of [['speedyfin', 'la página de fuera'], ['speedyalto', 'la página de fuera, con un marco más alto que la lista'], ['speedyrueda', 'la rueda del ratón']]) {
  test('Speedybet carga más al bajar: ' + how, async () => {
    await rig.reset();
    rig.bets.speedybet = settled(34);
    const a = (await rig.read(casa)).Speedybet;
    assert.equal(a.state, 'ok', a.text);
    assert.deepEqual(nums(await rig.tracker.bets()), range(1, 34));
  });
}
// Sportium: the last seven settled are there whole; the rest, in the whole history, opened one by one
for (const [how, beside] of [['en el sitio de la lista', false], ['al lado de la lista', true]]) {
  test(`Sportium: las últimas y las del historial completo, una a una (se abren ${how})`, async () => {
    await rig.reset();
    rig.bets.sportium = Object.assign(settled(16, 0.4), { beside });
    const a = (await rig.read('sportium')).Sportium;
    assert.match(a.text, /16 leídas · 16 nuevas/);
    for (let n = 1; n <= 16; n++) assert.ok(a.bets.some((b) => b.includes(`Local${n} v Visitante${n}`)), 'se ve el partido ' + n + ': ' + a.bets.join('\n'));
    const bets = await rig.tracker.bets();
    assert.deepEqual(nums(bets), range(1, 16));
    assert.deepEqual(new Set(bets.map((b) => b.ticket_id)), new Set(range(1, 16).map(REF.sportium)));
    rig.bets.sportium = Object.assign(settled(18, 0.4), { beside });
    const b = (await rig.read('sportium')).Sportium;
    assert.match(b.text, /2 leídas · 2 nuevas/);
    assert.equal((await rig.tracker.bets()).length, 18);
  });
}
test('Sportium: si hay que mirar más atrás de lo que enseña su historial, elige un periodo más largo', async () => {
  await rig.reset();
  rig.bets.sportium = settled(12, 1.5);                  // 5 this week, 12 in 17 days
  const a = (await rig.read('sportium')).Sportium;
  assert.match(a.text, /12 leídas · 12 nuevas/);
  assert.equal(a.state, 'ok', a.text);
});
test('Sportium: sin manera de volver a la lista, guarda lo leído, lo dice y no la da por leída', async () => {
  await rig.reset();
  rig.bets.sportium = Object.assign(settled(10, 0.4), { lost: true });
  const a = (await rig.read('sportium')).Sportium;
  assert.equal(a.state, 'warn');
  assert.match(a.text, /8 leídas · 8 nuevas/);
  assert.match(a.text, /no sé volver a la lista/);
  assert.equal((await rig.tracker.state()).sportium, undefined);
});
test('Sportium, a mano: copia las recién saldadas y, en el historial, las que digas', async () => {
  await rig.reset();
  rig.bets.sportium = settled(12, 0.4);
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.sportium.url);
  await casa.waitForSelector('[data-testid="ta-BetList"]');
  const copy = (name, opts) => rig.page.evaluate(async ([u, n, o]) => {
    const [t] = await chrome.tabs.query({ url: u }), target = { tabId: t.id };
    await chrome.scripting.executeScript({ target, files: ['historial.js'] });
    return (await chrome.scripting.executeScript({ target, args: [n, o], func: async (f, a) => { await window.__betTracker[f](a); return window.__betTracker.lastText; } }))[0].result;
  }, [PAGES.sportium.url, name, opts]);
  const a = await copy('run', { start: 1, count: 20 });
  assert.match(a, /^BETTRACKER_CASA: Sportium\n/);
  assert.equal((a.match(/ID de la apuesta: 1873/g) || []).length, 7);
  await casa.click('[data-testid="ta-betHistoryButton"]');
  await casa.waitForSelector('[data-testid="item"]');
  const b = await copy('run', { start: 11, count: 2 });
  assert.deepEqual([...b.matchAll(/apuesta:\n(1873\d+)/g)].map((m) => m[1]), [2, 1].map(REF.sportium));
  assert.equal(await casa.evaluate(() => window.opens), 2, 'solo abre esas dos');
  await casa.close();
});
test('No sé leer: dice cuáles y por qué, hasta la fecha, sin guardar nada', async () => {
  await rig.reset();
  rig.bets.speedybet = settled(24).map((b) => ({ ...b,                       // the 24 is the newest; from the 9 down, older than a week
    ...(b.n === 22 ? { kind: 'Doble', legs: [['Total de goles: Más de 2.5', 'Local22 - Visitante22'], ['Total de puntos - Prórroga incluida: Más de 151.5', 'Otro - Partido']], mudo: true } : {}),
    ...(b.n === 20 ? { legs: [['Número de break points: Más de 6.5', 'Local20 - Visitante20']] } : {}),
    ...(b.n === 18 ? { legs: [['Total de goles: Más de 8.5', 'Local18 - Visitante18']], mudo: true } : {}),
    ...(b.n === 2 ? { legs: [['Mercado viejo: Sí', 'Local2 - Visitante2']] } : {}) }));
  rig.bets.retabet = settled(6).map((b) => ({ ...b, ...(b.n === 5 ? { sport: 'Hockey' } : {}) }));
  rig.bets.winamax = settled(5);
  const res = await rig.odd(dayAgo(7), 'speedybet', 'retabet', 'winamax');
  const s = res.Speedybet;
  assert.equal(s.state, 'warn');
  assert.match(s.text, /3 no las entienden las reglas/);
  assert.equal(s.bets.length, 3, s.bets.join('\n'));
  for (const [kind, n] of [['combinada', 22], ['mercado nuevo', 20], ['no dice el deporte', 18]]) {
    assert.ok(s.bets.some((b) => b.startsWith(kind) && b.includes(REF.paf(n))), kind + ': ' + s.bets.join('\n'));
  }
  assert.match(s.bets.find((b) => /^mercado/.test(b)), /Número de break points →/);
  assert.match(res.Retabet.bets.join('\n'), /^deporte nuevo.*Hockey/);
  assert.equal(res.Retabet.bets.length, 1);
  assert.equal(res.Winamax.bets.length, 5, res.Winamax.text);       // (the made-up page isn't written like the real one)
  assert.match(await rig.page.textContent('#sum'), /9 apuestas que no sé leer/);
  assert.equal((await rig.tracker.bets()).length, 0);
  assert.deepEqual(await rig.tracker.state(), {});
  // to paste in the chat: one of each, without its number
  await rig.page.evaluate(() => { navigator.clipboard.writeText = async (t) => { window.copied = t; }; });
  await rig.page.click('#oddCopy');
  const text = await rig.page.evaluate(() => window.copied);
  assert.match(text, /## Speedybet: 3 de \d+[\s\S]*# mercado nuevo: Número de break points \(1\)\n---\nSencilla/);
  assert.match(text, /## Winamax: \d de 5[\s\S]*# formato nuevo/);
  assert.ok(!/98765430|7450000|29677/.test(text), text);
});
test('No sé leer: desde el menú, en la página en la que estás, y no la mete en la lectura de todas', async () => {
  await rig.reset();
  rig.bets.retabet = settled(8);
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.retabet.url);
  const tab = await rig.page.evaluate(async (u) => (await chrome.tabs.query({ url: u }))[0].id, PAGES.retabet.url);
  await rig.page.goto(rig.url('popup.html'));
  await rig.page.click('#opts > summary');
  assert.ok(await rig.page.isVisible('#histOdd'));
  const [leer] = await Promise.all([rig.ctx.waitForEvent('page'), rig.page.evaluate(([t, day]) => chrome.runtime.sendMessage({ type: 'openLeer', tab: t, odd: day }), [tab, dayAgo(30)])]);
  const r = (await rig.result(leer)).Retabet;
  assert.equal(r.state, 'ok', r.text);
  assert.match(r.text, /8 vistas desde el .* las reglas las leen todas/);
  assert.equal((await rig.tracker.bets()).length, 0);
  assert.ok(!casa.isClosed());
  assert.equal((await rig.page.evaluate(() => chrome.storage.local.get('histSrc'))).histSrc.Retabet.off, true);
  await casa.close();
  await leer.close();
  await rig.page.goto(rig.url('leer.html'));
});
test('No sé leer: sin el código del bot el botón sale igual, y lleva a Configuración', async () => {
  await rig.reset();
  await rig.page.evaluate(() => chrome.storage.local.remove('botCode'));
  const menu = await rig.ctx.newPage();
  await menu.goto(rig.url('popup.html'));
  assert.ok(await menu.isVisible('#histOdd') && await menu.isVisible('#noCode') && !(await menu.isVisible('#histSave')));
  const [conf] = await Promise.all([rig.ctx.waitForEvent('page'), menu.click('#histOdd')]);
  await conf.waitForURL(/ajustes\.html/);
  await conf.close();
});

// Winamax: a combined bet comes shut, its selections behind an icon with no words
async function icons(run) {
  const out = [], on = (m) => { const t = /^icono (.+)/.exec(m.text()); if (t) out.push(t[1]); };
  rig.ctx.on('console', on);
  try { return [await run(), out]; } finally { rig.ctx.off('console', on); }
}

test('Winamax: abre las combinadas antes de copiarlas, y ninguna otra cosa', async () => {
  await rig.reset();
  const extra = { 24: { combi: true }, 21: { combi: true, under: true }, 20: { combi: true, shown: true }, 19: { icon: true }, 9: { combi: true, share: true } };
  rig.bets.winamax = settled(24).map((b) => ({ ...b, ...extra[b.n] }));
  const [r, pressed] = await icons(() => rig.read('winamax'));
  assert.equal(r.Winamax.state, 'ok', r.Winamax.text);
  const bets = await rig.tracker.bets();
  assert.deepEqual(nums(bets), range(1, 24));             // (what they are is only inside)
  assert.deepEqual(new Set(bets.map((b) => b.ticket_id)), new Set(range(1, 24).map(REF.winamax)));
  assert.deepEqual(pressed.filter((x) => x === 'tog').length, 5, pressed.join());     // the open one, twice
  // known already: nothing to open
  const [again, more] = await icons(() => rig.read('winamax'));
  assert.match(again.Winamax.text, /Nada nuevo/);
  assert.equal(more.length, 0);
});

test('Winamax: una combinada sola en su página, y una que no se abre', async () => {
  await rig.reset();
  rig.bets.winamax = settled(1).map((b) => ({ ...b, combi: true }));
  assert.equal((await rig.read('winamax')).Winamax.state, 'ok');
  assert.deepEqual(nums(await rig.tracker.bets()), [1]);
  await rig.reset();
  rig.bets.winamax = settled(12).map((b) => ({ ...b, combi: b.n > 6, dead: b.n > 6 }));
  const [, pressed] = await icons(() => rig.read('winamax'));
  assert.equal((await rig.tracker.bets()).length, 12);    // kept to be written by hand
  assert.equal(pressed.length, 2);                        // it doesn't insist
});

test('Winamax: «Comprobar» no abre las combinadas', async () => {
  await rig.reset();
  rig.bets.winamax = settled(10).map((b) => ({ ...b, combi: b.n % 2 === 0 }));
  await rig.read('winamax');
  const [r, pressed] = await icons(() => rig.check(dayAgo(2), 'winamax'));
  assert.equal(r.Winamax.state, 'ok', r.Winamax.text);
  assert.equal(pressed.length, 0);
});

// «Cerradas» (c-tickets-menu__closed): with open bets, with none, and whatever it calls the open ones
for (const [what, open, name] of [['con abiertas', [9, 10]], ['sin ninguna abierta', []], ['y las abiertas con otro nombre', [10], 'En juego'], ['sin botón de abiertas', [], '']]) {
  test('Luckia: pasa a «Cerradas» ' + what, async () => {
    await rig.reset();
    rig.bets.luckia = Object.assign(settled(10).map((b) => ({ ...b, open: open.includes(b.n) })), { name, first: true });
    const a = (await rig.read('luckia')).Luckia, bets = await rig.tracker.bets();
    assert.deepEqual(nums(bets), range(1, 10), a.text);
    assert.deepEqual(nums(bets.filter((b) => b.status === 'pending')), open, a.text);
    assert.deepEqual(new Set(bets.map((b) => b.ticket_id)), new Set(range(1, 10).map(REF.luckia)));
    if (open.length) {
      assert.equal(a.state, 'ok', a.text);
      rig.bets.luckia = Object.assign(settled(10), { name, first: true });
      const b = (await rig.again()).Luckia;
      assert.match(b.text, new RegExp(open.length + ' resuelta'));
    }
  });
}

// ── the menu and the box on the page ──
test('Menú: cada casa con su última lectura; se lee una o todas y vuelves a donde estabas', async () => {
  await rig.reset();
  rig.bets.winamax = settled(6); rig.bets.betfair = settled(4);
  await rig.store({ histSrc: Object.fromEntries(['winamax', 'betfair'].map((c) => [PAGES[c].book, { url: PAGES[c].url, mode: PAGES[c].mode, at: 1 }])) });
  await rig.page.goto('about:blank');
  const mine = await rig.ctx.newPage();                 // where you were: another casa's page
  await mine.goto(PAGES.retabet.url);
  const menu = await rig.ctx.newPage();
  await menu.goto(rig.url('popup.html'));
  await menu.waitForSelector('[data-read="Winamax"]');
  assert.match(await menu.textContent('[data-read="Winamax"]'), /sin leer aún/);
  assert.equal(await menu.textContent('#allN'), '(2)');
  assert.deepEqual(await menu.locator('#casas i').allTextContents(), ['Leer', 'Leer']);
  // the panel opens without reading anything
  const [panel] = await Promise.all([rig.ctx.waitForEvent('page'), menu.evaluate(() => { window.close = () => {}; document.getElementById('openLeer').click(); })]);
  await panel.waitForSelector('[data-read="Winamax"]');
  await panel.waitForTimeout(1200);
  assert.ok(await panel.isVisible('#go') && !(await panel.textContent('#sum')) && !rig.opened.includes('winamax') && !rig.opened.includes('betfair'), 'no lee');
  await panel.close();
  assert.deepEqual(await menu.evaluate(() => ['✅ 12 leídas · 3 nuevas · 9 resueltas.', '10 vistas desde el 23/11 · ⚠️ 2 faltan en el tracker.', '🔒 Sesión cerrada: te dejo…', '✅ Nada nuevo desde la última vez.', '❌ no he podido conectar con el tracker. No la marco como leída.'].map(short)),
    ['3 nuevas · 9 resueltas', '2 faltan en el tracker', 'sesión cerrada', 'nada nuevo', 'no he podido conectar con el tracker']);
  assert.ok(!(await menu.isVisible('#since')) && !(await menu.isVisible('#oddTo')), 'sin fechas a la vista');
  const back = (await menu.evaluate(async (u) => (await chrome.tabs.query({ url: u }))[0].id, PAGES.retabet.url));
  const go = async (what) => {
    const said = [], [leer] = await Promise.all([rig.ctx.pages().find((p) => /leer\.html/.test(p.url())) || rig.ctx.waitForEvent('page', (p) => /leer/.test(p.url())),
      menu.evaluate((m) => chrome.runtime.sendMessage({ type: 'openLeer', ...m }), { back, ...what })]);
    await leer.waitForFunction(() => /Leyendo/.test(document.getElementById('sum').textContent));
    for (const t0 = Date.now(); Date.now() - t0 < 80e3 && /Leyendo/.test(await leer.textContent('#sum'));) {
      for (const p of rig.ctx.pages()) if (/winamax|betfair/.test(p.url())) { const t = await now(p).catch(() => ''); if (t && !said.includes(t)) said.push(t); }
      if (await menu.isVisible('#now')) { const t = await menu.textContent('#now'); if (!said.includes('menú ' + t)) said.push('menú ' + t); }
      await leer.waitForTimeout(100);
    }
    return [leer, said];
  };
  let [leer, said] = await go({ book: 'Winamax' });
  assert.equal((await rig.result(leer)).Winamax.state, 'ok');
  assert.ok(said.some((t) => /^Leyendo Winamax/.test(t)) && said.some((t) => /^menú Leyendo Winamax/.test(t)), said.join('\n'));
  await mine.waitForFunction(() => (document.querySelector('[data-bt-now]') || {}).shadowRoot?.getElementById('t').textContent === 'Winamax');
  assert.match(await now(mine), /^Winamax \| {2}\| .*6 nuevas/);
  assert.equal(await menu.evaluate(async (id) => (await chrome.tabs.get(id)).active, back), true, 'vuelve');
  await menu.waitForFunction(() => /6 nuevas/.test(document.querySelector('[data-read="Winamax"]').textContent));
  // all of them: which one, and how many so far
  [leer, said] = await go({ all: true });
  assert.ok(said.some((t) => /^Leyendo Betfair \| 1 de 2/.test(t)) && said.some((t) => /^Leyendo Winamax \| 2 de 2 \| .* \| 4 nuevas$/.test(t)), said.join('\n'));
  await mine.waitForFunction(() => /Todas al día/.test((document.querySelector('[data-bt-now]') || {}).shadowRoot?.textContent || ''));
  assert.match(await now(mine), /4 apuestas nuevas/);
  if (process.env.SHOTS) for (const [p, n] of [[mine, 'recuadro'], [menu, 'menu'], [leer, 'leer']]) await p.screenshot({ path: process.env.SHOTS + '/' + n + '.png' });
  await nowBtn(mine, 'x');
  await leer.waitForTimeout(400);
  assert.equal(await now(mine), '');
  for (const p of [mine, menu, leer]) await p.close();
});
test('Recuadro: si cierras la página que lee, se va', async () => {
  await rig.reset();
  await rig.page.goto('about:blank');
  rig.bets.pokerstars = Object.assign(settled(10), { slow: 500 });
  const casa = await rig.ctx.newPage();
  await casa.goto(PAGES.pokerstars.url);
  const menu = await rig.ctx.newPage();
  await menu.goto(rig.url('ajustes.html'));
  const wait = rig.ctx.waitForEvent('page');
  await menu.evaluate(async (u) => { const t = (await chrome.tabs.query({})).find((x) => (x.url || '').startsWith(u)); await chrome.runtime.sendMessage({ type: 'openLeer', tab: t.id }); }, PAGES.pokerstars.url);
  const leer = await wait;
  await casa.bringToFront();
  await casa.waitForFunction(() => window.clicks >= 1, null, { timeout: 40e3 });
  assert.match(await now(casa), /^Leyendo PokerStars/);
  await leer.close();
  await casa.waitForFunction(() => !document.querySelector('[data-bt-now]'), null, { timeout: 5000 });
  for (const p of [casa, menu]) await p.close();
});

test('Winamax: la lista dice cuántas selecciones de una combinada ha leído', async () => {
  await rig.page.goto(rig.url('leer.html'));
  const leg = (t) => `26/12\n${t}\n0\nOtro\n1\nResultado\n${t}\n1,50\n`, card = (legs) => ({ ref: 'ABCD1234 / 3000000001', text: `Combinada\n(3)\nPerdida\n2\n1\n${legs}Cuota total 3,37\nABCD1234 / 3000000001\n16:33 - 26 diciembre 2026` });
  const say = (legs) => rig.page.evaluate((c) => { const d = document.createElement('div'); d.innerHTML = betRow({ state: 'new', what: headline(c) }); return [d.querySelector('strong').textContent, d.querySelector('.sub').textContent, d.querySelector('.end').textContent]; }, card(legs));
  const all = await say(leg('Uno') + leg('Dos') + leg('Tres'));
  assert.equal(all[0], 'Combinada (3)');
  assert.match(all[1], /^leídas sus 3 selecciones/);
  assert.match(all[2], /perdida/);
  assert.match((await say(leg('Uno')))[1], /^leídas 1 de sus 3 selecciones/);
  assert.match((await say(''))[1], /^no veo sus selecciones/);
  // a single: the match on top, whatever Winamax prints first
  const one = (state, mid, bet) => rig.page.evaluate((t) => { const d = document.createElement('div'); d.innerHTML = betRow({ state: 'dup', what: headline({ ref: 'ABCD1234 / 3000000002', text: t }) }); return ['strong', '.sub', '.end'].map((q) => d.querySelector(q).textContent); },
    `Simple\n\n${state}\n10/12\nShindeN\n${mid}\nDENDELE\n${bet}\nImporte\n5,00 €\nABCD1234 / 3000000002\n18:12 - 10 diciembre 2026`);
  assert.deepEqual(await one('Cashout', '22:59', 'Ganador\n\nShindeN\n\n1,72'), ['ShindeN - DENDELE', 'Ganador · ShindeN · 1,72', '10/12cashout']);
  assert.deepEqual(await one('Reembolsado - Has cancelado esta apuesta', '3\n0', 'Realiza 1 o más remates Uno\n2,00'), ['ShindeN - DENDELE', 'Realiza 1 o más remates Uno · 2,00', '10/12reembolsado']);
  // «Ganador» is its market, not how it ended
  assert.deepEqual(await one('En curso', '16:00', 'Ganador\n\nDENDELE\n\n12,50'), ['ShindeN - DENDELE', 'Ganador · DENDELE · 12,50', '10/12pendiente']);
  assert.deepEqual(await one('En curso', '16:00', 'Resultado\n\nEmpate\n\n3,10'), ['ShindeN - DENDELE', 'Resultado · Empate · 3,10', '10/12pendiente']);
  assert.deepEqual(await one('Perdida', '1\n0', 'Ganador\n\nDENDELE\n\n2,10'), ['ShindeN - DENDELE', 'Ganador · DENDELE · 2,10', '10/12perdida']);
  // the day missing (their row in the list as it came): still pending
  const row = await rig.page.evaluate(() => { const d = document.createElement('div'); d.innerHTML = betRow({ state: 'new', what: 'ABCD1234 / 3000000003 · En curso · Uno · 16:00 · Dos · Ganador · Uno · 12,50' }); return [d.querySelector('.end').textContent, !!d.querySelector('.r-w')]; });
  assert.deepEqual(row, ['pendiente', false]);
});
