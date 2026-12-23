// Several casas open for the same bet: the card in each one, with that casa's odds.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension');
const ODDS = { 'www.winamax.es': '1,95', 'www.codere.es': '2,05', 'www.speedybet.es': '2,10', 'www.paf.es': '2,00', 'www.sportium.es': '2,15' };
const M = (home, away, o) => `<title>${home} - ${away}</title><body style="font:14px sans-serif"><h1>${home} - ${away}</h1><h3>Total de puntos</h3><button>Más de 177,5<b>${o}</b></button><button>Menos de 177,5<b>1,75</b></button><div id="s"></div>`;
let ctx, dir, sw, id;
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_va_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8');
  fs.writeFileSync(b, src.replace("host.attachShadow({ mode: 'closed' });\n    root.innerHTML = `<style>${CSS}", "host.attachShadow({ mode: 'open' }); host.id = 'osc-card';\n    root.innerHTML = `<style>${CSS}"));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 },
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
  await ctx.route(/^https?:\/\//, (r) => {
    const u = new URL(r.request().url()), json = (d) => r.fulfill({ contentType: 'application/json', body: JSON.stringify(d) }), html = (body) => r.fulfill({ contentType: 'text/html; charset=utf-8', body });
    if (u.host === 'oddshub.io') {
      const at = new Date().toISOString();
      if (u.pathname === '/api/odds/77') return json({ id: 77, home: 'Los Angeles Lakers', away: 'Boston Celtics', status: 'live', sport: { slug: 'basketball' }, bookmakers: { Pinnacle: [{ name: 'Totals', updatedAt: at, odds: [{ hdp: 177.5, over: 1.8, under: 2.0 }] }] } });
      return u.pathname.startsWith('/api/') ? json(u.pathname === '/api/events' ? [] : {}) : html('<title>OddsHub</title>');
    }
    if (!ODDS[u.host]) return r.fulfill({ status: 404, body: '' });
    return html(/bulls/.test(u.pathname) ? M('Bulls', 'Knicks', '1,90') : /partido/.test(u.pathname) ? M('Lakers', 'Celtics', ODDS[u.host]) : '<title>Apuestas</title><h1>Baloncesto</h1><p>Lakers</p>');
  });
  await (await ctx.newPage()).goto('https://oddshub.io/');
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

// «Apostar»: the bet at a casa, and its tab
const bet = (host, bookie, price, match = 'partido') => sw.evaluate(async ([host, bookie, price, match]) => {
  const fairs = {}; for (let h = 162; h < 193; h += 0.5) fairs[h] = 1.7;
  const p = { bookie, live: { id: 77, home: 'Los Angeles Lakers', away: 'Boston Celtics', sport: 'basketball', on: true, market: 'Totals', side: 'a', hdp: 177.5, scores: null, clock: 'Q3' }, fair: 1.7, price, eventId: null,
    href: 'https://' + host + '/' + match, host, bookName: host.split('.')[1], match: 'Los Angeles Lakers v Boston Celtics', bet: 'Over 177.5', ts: Date.now(), line: { kind: 'total', side: 'a', hdp: 177.5, goals: false, fairs },
    rule: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]], minEv: 8, unit: 10, push: 0 } };
  await chrome.storage.local.set({ pendingBet: p });
  return p.ts;
}, [host, bookie, price, match]);
const tab = async (host, p = '/partido') => { const t = await ctx.newPage(); t.errs = []; t.on('pageerror', (e) => t.errs.push(e.message)); await t.goto('https://' + host + p); return t; };
const card = (t) => t.evaluate(() => { const r = document.querySelector('#osc-card')?.shadowRoot; return r ? { rows: [...r.querySelectorAll('.ln')].map((x) => x.querySelector('.nm').textContent + ' ' + x.querySelector('.od').textContent), odds: r.querySelector('input').value, all: r.textContent } : null; });
async function until(t, f, what, ms = 9000) { let c; for (const s = Date.now(); Date.now() - s < ms;) { c = await card(t); if (f(c)) return c; await t.waitForTimeout(100); } assert.fail(what + ' ' + JSON.stringify(c && { ...c, all: undefined })); }
const line = (o) => (c) => c && c.rows[0] === 'Más 177,5 ' + o;
const clean = async () => { for (const t of ctx.pages()) if (/https:\/\/www\./.test(t.url())) await t.close(); await sw.evaluate(async () => { const o = await chrome.storage.local.get(null); await chrome.storage.local.remove(Object.keys(o).filter((k) => /^(pendingBet|bookieReading|bet:|overlayDismissed)/.test(k))); }); };

test('Tres casas abiertas desde los enlaces: la tarjeta sigue en todas, también al recargar', async () => {
  await clean();
  const T = [];
  for (const [h, b] of [['www.winamax.es', 'winamax'], ['www.codere.es', null], ['www.speedybet.es', 'kambi'], ['www.paf.es', 'kambi']]) { await bet(h, b, 1.9); const t = await tab(h); await until(t, line(ODDS[h]), h); T.push([t, h]); }
  for (const [t, h] of T) { await t.bringToFront(); await until(t, line(ODDS[h]), h + ' al volver'); await t.reload(); await until(t, line(ODDS[h]), h + ' al recargar'); }
  // closed in one: the others stay, and closed there
  await T[0][0].bringToFront();
  await T[0][0].evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.x').click());
  await T[1][0].bringToFront(); await T[1][0].evaluate(() => document.querySelector('#osc-card').shadowRoot.querySelector('.x').click());
  await T[2][0].bringToFront(); await until(T[2][0], line(ODDS['www.speedybet.es']), 'las demás');
  await T[0][0].bringToFront(); await T[0][0].reload(); await T[0][0].waitForTimeout(2500);
  assert.equal(await card(T[0][0]), null, 'cerrada, sigue cerrada');
  for (const [t] of T) assert.deepEqual(t.errs, []);
});

test('Una casa abierta a mano: la tarjeta sale en la página del partido, con sus cuotas', async () => {
  await clean();
  await bet('www.winamax.es', 'winamax', 1.95);
  const w = await tab('www.winamax.es');
  await until(w, line('1,95'), 'la primera');
  const s = await tab('www.sportium.es', '/apuestas');
  await s.waitForTimeout(2500);
  assert.equal(await card(s), null, 'una lista: nada');
  await s.goto('https://www.sportium.es/bulls'); await s.waitForTimeout(2500);
  assert.equal(await card(s), null, 'otro partido: nada');
  await s.goto('https://www.sportium.es/partido');
  const c = await until(s, line('2,15'), 'el partido');
  assert.match(c.all, /Sportium/i);
  await until(s, (x) => /2[.,]15/.test(x.odds), 'su cuota, no la de Winamax');
  // its slip is read as this casa's, and the first one goes on as it was
  await s.evaluate(() => { document.querySelector('#s').innerHTML = '<div data-testid="ta-SingleBetContainer-1"><div data-testid="ta-DefaultBetContent-selectionName">+de 177.5</div><div data-testid="ta-DefaultBetContent-eventName">LA Lakers v Boston Celtics</div><div data-testid="ta-BetslipOdds-price">2.15</div><input data-testid="ta-StakeInput"></div>'; });
  let r; for (let i = 0; i < 80 && !(r && r.bookie === 'sportium'); i++) { await s.waitForTimeout(100); r = (await sw.evaluate(() => chrome.storage.local.get('bookieReading'))).bookieReading; }
  assert.deepEqual([r.bookie, r.odds, r.slipHdp], ['sportium', 2.15, 177.5]);
  await w.bringToFront(); await until(w, line('1,95'), 'la primera, igual');
  assert.deepEqual([...w.errs, ...s.errs], []);
});

test('La apuesta propia de una casa no se cambia por la de otra en ese partido', async () => {
  await clean();
  const a = await bet('www.winamax.es', 'winamax', 1.95), w = await tab('www.winamax.es');
  await until(w, line('1,95'), 'la primera');
  await sw.evaluate(async () => { const { pendingBet: p } = await chrome.storage.local.get('pendingBet'); await chrome.storage.local.set({ pendingBet: { ...p, ts: Date.now(), bookie: null, host: 'www.codere.es', live: { ...p.live, side: 'b' }, line: { ...p.line, side: 'b' } } }); });
  await w.waitForTimeout(2500);
  assert.deepEqual((await card(w)).rows, ['Más 177,5 1,95']);
  assert.equal((await sw.evaluate(() => chrome.storage.local.get('bet:winamax')))['bet:winamax'].ts, a);
});
