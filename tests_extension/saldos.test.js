// «Casas y saldos» → «Leer» in 888sport, on its real markup: the balance and its open bets.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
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
let ctx, dir, sw, id, now = {};
before(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_sa_'));
  fs.cpSync(EXT, path.join(dir, 'ext'), { recursive: true });
  const b = path.join(dir, 'ext/bookie.js'), src = fs.readFileSync(b, 'utf8'), a = "const root = host.attachShadow({ mode: 'closed' });\n      root.innerHTML = '<style>:host{all:initial}.b{";
  assert.ok(src.includes(a));
  fs.writeFileSync(b, src.replace(a, a.replace("'closed'", "'open'").replace(';\n', "; host.id = 'osc-sum';\n")));
  ctx = await chromium.launchPersistentContext(path.join(dir, 'p'), { channel: 'chromium', headless: true, viewport: { width: 1000, height: 760 },
    args: ['--disable-extensions-except=' + dir + '/ext', '--load-extension=' + dir + '/ext', '--no-proxy-server'] });
  sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  id = new URL(sw.url()).host;
  await ctx.route(/^https?:\/\//, (r) => (new URL(r.request().url()).host === 'www.888sport.es' ? r.fulfill({ contentType: 'text/html; charset=utf-8', body: page(now) }) : r.fulfill({ status: 404, body: '' })));
});
after(async () => { if (ctx) await ctx.close(); if (dir) fs.rmSync(dir, { recursive: true, force: true }); });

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
