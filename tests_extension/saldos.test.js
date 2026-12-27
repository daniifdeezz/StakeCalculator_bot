// «Casas y saldos» → «Leer» in 888sport, on its real markup: the balance and its open bets.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const https = require('node:https');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension');
const page = ({ n = 0, cash = '28,72', late = 0 }) => `<!doctype html><meta charset="utf-8"><title>888sport</title>
${cash ? `<div class="aCbuttonsWrapper"><a data-testid="leftPanelaCcashierButton" id="leftPanelaCcashierButton"><span class="balance-value" data-testid="uc-current-balance-deposit-button">${cash}&nbsp;€</span></a></div>` : '<button>Entrar</button>'}
<aside class="l__sidebar"><div class="fullslip"><ul class="menu-tabs">
<li id="sel" class="menu-tabs__tab-item selected text-type betslip-button" data-spectate-product="new-betslip;tabs;betslip"><span class="betslip-count"><span class="counter">0</span></span>Selecciones</li>
<li id="mis" class="menu-tabs__tab-item text-type betslip-button" data-test-id="betslip;tabs-counter" data-spectate-product="new-betslip;tabs;my-bets"><span class="betslip-count"><span class="counter">${late ? 0 : n}</span></span>Mis apuestas</li></ul>
<div class="fullslip__content" id="c"></div></div></aside><script>
window.pressed = [];
document.addEventListener('click', (e) => { const b = e.target.closest('li,a,button,div[class*=button]'); pressed.push(b ? b.textContent.trim() : '?'); }, true);
mis.onclick = () => setTimeout(() => { sel.classList.remove('selected'); mis.classList.add('selected');
  c.innerHTML = '<ul class="menu-tabs with-padding"><li id="ab" class="menu-tabs__tab-item button-type betslip-button" data-test-id="bet-history;tab;open-bets">Apuestas abiertas</li><li class="menu-tabs__tab-item selected button-type betslip-button" data-test-id="bet-history;tab;settled-bets">Apuestas Liquidadas Recientemente</li></ul><div id="l"></div>';
  ab.onclick = () => { document.querySelector('[data-test-id="bet-history;tab;settled-bets"]').classList.remove('selected'); ab.classList.add('selected');
    const none = '<div class="betSlip-instruction-card" data-test-id="bet-history;instruction-card">Tus apuestas abiertas aparecerán aquí<div class="betSlip-instruction-card__content--buttonContainer__button">Cerrar Apuesta cuando esté disponible</div></div>';
    const draw = (n) => { mis.querySelector('.counter').textContent = n; l.innerHTML = '<div class="bet-history__open-bets">' + (n ? '<div>Apuesta 10,00 €</div>' : none) + '</div>'; };
    draw(${late ? 0 : n}); if (${late}) setTimeout(() => draw(${n}), ${late}); };
}, 200);</script>`;
let ctx, dir, sw, id, srv, now = {};
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_sa_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8'), a = "const root = host.attachShadow({ mode: 'closed' });\n      root.innerHTML = '<style>:host{all:initial}.b{";
  assert.ok(src.includes(a));
  fs.writeFileSync(b, src.replace(a, a.replace("'closed'", "'open'").replace(';\n', "; host.id = 'osc-sum';\n")));
  // every address goes to this server: a tab the extension opens would skip Playwright's routes
  const SP = fs.readFileSync(path.join(__dirname, 'sportium_partido.html'), 'utf8'), [key, cert] = [path.join(dir, 'k.pem'), path.join(dir, 'c.pem')];
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=casas', '-keyout', key, '-out', cert], { stdio: 'ignore' });
  srv = https.createServer({ key: fs.readFileSync(key), cert: fs.readFileSync(cert) }, (q, r) => {
    const body = q.headers['sec-fetch-dest'] !== 'document' ? '' : { 'www.888sport.es': page(now), 'www.sportium.es': SP, 'www.winamax.es': '<form>Entrar <input type="password"></form>' }[q.headers.host];
    r.writeHead(body ? 200 : 404, { 'content-type': 'text/html; charset=utf-8' }).end(body || '');
  });
  await new Promise((ok) => srv.listen(0, '127.0.0.1', ok));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 },
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server', '--ignore-certificate-errors',
      `--host-resolver-rules=MAP * 127.0.0.1:${srv.address().port}, EXCLUDE 127.0.0.1`] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
});
after(async () => { if (ctx) await ctx.close(); if (srv) srv.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

const get = (k) => sw.evaluate((k) => chrome.storage.local.get(k).then((o) => o[k]), k);
const said = (p) => p.evaluate(() => document.querySelector('#osc-sum')?.shadowRoot.querySelector('.c').textContent || '');
async function until(f, what, ms = 15000) { let v; for (const t = Date.now(); Date.now() - t < ms;) { v = await f().catch(() => null); if (v) return v; await new Promise((r) => setTimeout(r, 150)); } assert.fail(what); }
// «Leer», as «Casas y saldos» does: the address it opens is its own
async function read(o, ask = true) {
  now = o;
  await sw.evaluate((t) => chrome.storage.local.set({ inBets: { '888Sport ES': 7 }, balances: {}, readRequest: t ? { '888sport.es': Date.now() } : {} }), ask);
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', (e) => p.errs.push(e.message));
  await p.goto('https://www.888sport.es/');
  return p;
}
const cash = async () => ((await get('balances')) || {})['888Sport ES'];

test('888sport sin apuestas abiertas: va a su lista, y guarda el saldo y 0 € en juego', async () => {
  const p = await read({});
  await until(async () => (await cash()) === 28.72, 'saldo');
  assert.deepEqual(await get('inBets'), { '888Sport ES': 0 });
  assert.match(await said(p), /En juego 0,00 € \(0\) · Saldo 28,72 € · Total 28,72 €/);
  assert.deepEqual(await p.evaluate(() => pressed.map((x) => x.replace(/^\d/, ''))), ['Mis apuestas', 'Apuestas abiertas']);
  assert.deepEqual(p.errs, []);
  await p.close();
});

test('888sport con abiertas (también si tardan en salir): solo el saldo, y lo dice', async () => {
  for (const o of [{ n: 2 }, { n: 2, late: 2500 }]) {
    const p = await read(o);
    await until(async () => (await cash()) === 28.72, 'saldo');
    assert.match(await said(p), /Saldo 28,72 € 2 en juego: aún no sé leer su importe/);
    assert.deepEqual(await get('inBets'), { '888Sport ES': 7 }, 'no toca lo que había');
    await p.close();
  }
});

test('888sport sin haber entrado: no guarda nada; y sin pedirlo no pulsa nada', async () => {
  let p = await read({ cash: '' });
  await until(async () => /saldo no encontrado/.test(await said(p)), 'aviso');
  await p.waitForTimeout(3500);
  assert.deepEqual([await cash(), await get('inBets')], [undefined, { '888Sport ES': 7 }]);
  await p.close();
  p = await read({}, false);
  await p.waitForTimeout(3500);
  assert.deepEqual(await p.evaluate(() => pressed), []);
  assert.deepEqual([await said(p), await cash()], ['', undefined]);
  await p.close();
});

test('«Leer todas»: una detrás de otra, sin cerrar ninguna, y vuelve a «Casas y saldos»', async () => {
  now = {};
  await sw.evaluate(() => chrome.storage.local.set({ inBets: {}, balances: {}, readRequest: {} }));
  const c = await ctx.newPage(), seen = [], errs = [];
  c.on('pageerror', (e) => errs.push(e.message));
  await c.goto(`chrome-extension://${id}/casas.html`); await c.waitForTimeout(500);
  const casas = () => ctx.pages().filter((p) => /888sport|sportium|winamax/.test(p.url())).map((p) => new URL(p.url()).host.split('.')[1]);
  const front = () => c.evaluate(async () => (await chrome.tabs.getCurrent()).active);
  const all = () => c.evaluate(() => openToRead(['winamax', '888sport', 'sportium'], false));
  await all();
  await until(async () => { const s = (await get('readStatus')) || {}, k = Object.entries(s).filter(([, v]) => v.state === 'reading').map(([d]) => d).join(); if (k && seen[seen.length - 1] !== k) seen.push(k); return !(await get('readRun')) && seen.length; }, 'todas', 40000);
  assert.deepEqual(seen, ['winamax.es', '888sport.es', 'sportium.es'], 'de una en una');
  assert.deepEqual(await get('balances'), { '888Sport ES': 28.72, 'Sportium ES': 31.4 });
  assert.deepEqual(casas().sort(), ['888sport', 'sportium', 'winamax'], 'siguen abiertas');
  await until(front, 'vuelve');
  await until(async () => /✓ 888sport, Sportium · inicia sesión en: Winamax/.test(await c.textContent('#readStatus')), 'dice cuáles');
  // again: the same tabs
  await sw.evaluate(() => chrome.storage.local.set({ balances: {} }));
  await all(); await c.waitForTimeout(500);
  await until(async () => !(await get('readRun')) && Object.keys((await get('balances')) || {}).length === 2, 'otra vez', 40000);
  assert.equal(casas().length, 3);
  // you look at something else meanwhile: it goes on behind
  await sw.evaluate(() => chrome.storage.local.set({ balances: {} }));
  await all(); await c.waitForTimeout(300);
  const other = await ctx.newPage(); await other.bringToFront();
  const [me] = await sw.evaluate(() => chrome.tabs.query({ active: true }).then((t) => t.map((x) => x.id)));
  await until(async () => !(await get('readRun')) && Object.keys((await get('balances')) || {}).length === 2, 'detrás', 40000);
  assert.deepEqual(await sw.evaluate(() => chrome.tabs.query({ active: true }).then((t) => t.map((x) => x.id))), [me], 'no te quita la tuya');
  assert.deepEqual(errs, []);
});
