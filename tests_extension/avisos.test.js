// Hiding a notice must not leave the page locked (banners.js), and a window of
// the casa's own keeps its lock.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const src = fs.readFileSync(path.join(__dirname, '../oddshub-stake-extension/banners.js'), 'utf8');
const bets = '<main>' + '<div style="height:120px">Apuesta</div>'.repeat(40) + '</main>';
const notice = '<div id="p" style="position:fixed;inset:0;background:#0008"><div style="margin:20vh auto;width:400px;background:#fff"><p>La ludopatía es un riesgo del juego</p><button>Cerrar</button></div></div>';
const own = '<div role="dialog" style="position:fixed;inset:10%;background:#fff">Confirmar cobro <input></div>';
const inline = 'document.body.style.overflow="hidden"';
const CASES = [
  ['sin aviso, baja', '0', bets, true],
  ['aviso y body bloqueado, baja', inline, bets + notice, true],
  ['aviso y bloqueo por clase, baja', 'document.documentElement.className=document.body.className="lock"', bets + notice, true],
  ['aviso y body fijo, baja', 'Object.assign(document.body.style,{position:"fixed",top:"0px",width:"100%",overflow:"hidden"})', bets + notice, true],
  ['aviso y otra ventana de la casa, sigue bloqueada', inline, bets + notice + own, false],
  ['solo otra ventana de la casa, sigue bloqueada', inline, bets + own, false],
];

let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

for (const [name, lock, html, moves] of CASES) {
  test('Avisos: ' + name, async () => {
    const page = await browser.newPage({ viewport: { width: 1200, height: 700 } });
    await page.setContent('<!doctype html><style>.lock{overflow:hidden;height:100%}body{margin:0}</style>' + html);
    await page.evaluate(lock);
    await page.evaluate(() => { window.chrome = { storage: { sync: { get: (d, f) => f(d) }, onChanged: { addListener() {} } } }; });
    await page.evaluate(src);
    await page.waitForTimeout(300);
    await page.mouse.move(20, 680);
    await page.mouse.wheel(0, 900);
    let y = 0;
    for (let i = 0; i < 15 && y < 100; i++) { await page.waitForTimeout(100); y = await page.evaluate(() => scrollY); }
    assert.equal(y > 100, moves);
    await page.close();
  });
}

// ---- the log-in window is never hidden with the notice in it ----
const LAW = '<p>La ludopatía es un riesgo del juego</p>', win = (id, inside, more = '') => `<div id="${id}" role="dialog" ${more} style="position:fixed;inset:10%;background:#fff">${inside}</div>`;
async function open(host, html) {
  const page = await browser.newPage({ viewport: { width: 1200, height: 700 } });
  await page.route('**/*', (r) => (r.request().resourceType() === 'document' ? r.fulfill({ contentType: 'text/html; charset=utf-8', body: '<!doctype html><body>' + html }) : r.fulfill({ body: '' })));
  await page.goto('https://' + host + '/');
  await page.evaluate(() => { window.chrome = { storage: { sync: { get: (d, f) => f(d) }, onChanged: { addListener() {} } } }; });
  await page.evaluate(src); await page.waitForTimeout(200);
  return { page, seen: async (id) => { await page.waitForTimeout(250); return page.evaluate((i) => document.getElementById(i).getClientRects().length > 0, id); } };
}
const add = (page, html) => page.evaluate((h) => document.body.insertAdjacentHTML('beforeend', h), html);

test('Avisos, login: Paf y Speedybet, ninguna ventana se oculta; el aviso de la página, sí', async () => {
  for (const host of ['www.paf.es', 'www.speedybet.es']) {
    const { page, seen } = await open(host, '<div id="bar">' + LAW + '</div>' + bets);
    assert.equal(await seen('bar'), false);
    await add(page, win('w', LAW + '<div id="later"></div>'));          // its form comes afterwards
    assert.equal(await seen('w'), true, host);
    await page.evaluate(() => { later.innerHTML = '<label>Usuario <input id="user"></label>'; });
    assert.ok(await seen('w') && await seen('user'));
    await page.close();
  }
});

test('Avisos, login: en otra casa, una ventana con un marco o un componente se queda; la que solo es el aviso se va', async () => {
  const { page, seen } = await open('www.casa.es', bets);
  await add(page, win('n', LAW + '<button>Cerrar</button>'));
  assert.equal(await seen('n'), false);
  await add(page, win('f', LAW + '<iframe src="/login"></iframe>'));
  assert.equal(await seen('f'), true);
  await page.evaluate((h) => { const t = document.createElement('div'); t.innerHTML = h; t.querySelector('#c').attachShadow({ mode: 'open' }).innerHTML = '<input type=password>'; document.body.append(t); }, win('s', LAW + '<x-login id="c"></x-login>'));
  assert.equal(await seen('s'), true);
  await page.close();
});

test('Avisos, login: al pulsar «Entrar» vuelve lo ocultado y no se oculta otra ventana', async () => {
  const { page, seen } = await open('www.casa.es', '<button id="go">Entrar</button><div id="layer" style="position:fixed;inset:0;pointer-events:none"></div>' + bets);
  await add(page, win('n', LAW + '<button>Cerrar</button>'));
  assert.deepEqual([await seen('n'), await seen('layer')], [false, false]);
  await page.click('#go');
  assert.deepEqual([await seen('n'), await seen('layer')], [true, true]);
  await add(page, win('gate', LAW + '<button>Continuar</button>'));
  assert.equal(await seen('gate'), true);
  await page.close();
});

// Paf's / Speedybet's notice (real markup): the log-in comes only once it is closed
const REAL = `<div id="_r_0_" class="css-16nshdj ecve7if0"><div class="css-ydhwcl"><div class="css-vi08pg"><div class="css-10xhhzs"><p>Las pérdidas del total de jugadores superan en 4 veces sus ganancias</p><p>Solo para mayores de 18 años</p><p><a href="https://www.juegoseguro.es/" target="_blank">www.juegoseguro.es</a></p></div></div></div></div>`;
const CLOSES = {
  'pulsando fuera del texto': "o.onclick = (e) => { if (e.target === o) done(); }",
  'pulsando en cualquier parte': "document.addEventListener('click', done)",
  'con pointerdown fuera de la caja': "document.addEventListener('pointerdown', (e) => { if (!o.querySelector('.css-vi08pg').contains(e.target)) done(); })",
  'con Escape': "document.addEventListener('keydown', (e) => { if (e.key === 'Escape') done(); })",
  'de ninguna manera sola': '0',
};
for (const [how, js] of Object.entries(CLOSES)) for (const css of ['#_r_0_{position:fixed;inset:0;background:#0008}', '#_r_0_{position:absolute;top:0;left:0;width:100%;height:100vh}', '.css-ydhwcl{position:fixed;inset:0}']) {
  if (css[0] === '.' && how !== 'de ninguna manera sola') continue;
  test('Avisos, login: el aviso de Speedybet se cierra ' + how + ' · ' + css.slice(0, 24), async () => {
    const { page, seen } = await open('www.speedybet.es', `<style>${css}.css-vi08pg{width:400px;margin:30vh auto}</style><a id="odds" href="#cuota" style="position:absolute;left:0;bottom:0">2.40</a>` + bets);
    await page.evaluate(([h, j]) => {
      const portal = document.createElement('div'); portal.innerHTML = h; document.body.append(portal);
      const o = portal.firstChild, done = () => { portal.remove(); document.body.insertAdjacentHTML('beforeend', '<div id="login" role="dialog" style="position:fixed;inset:20%">Usuario <input><input type="password"></div>'); };
      (0, eval)('(o, done) => { ' + j + ' }')(o, done);
    }, [REAL, js]);
    const stays = js === '0';
    if (stays) { await page.waitForTimeout(1800); assert.equal(await page.evaluate(() => document.querySelector('.css-10xhhzs').getClientRects().length > 0), true); }
    else { await page.waitForFunction(() => document.getElementById('login'), null, { timeout: 4000 }); await page.waitForTimeout(1600); assert.equal(await seen('login'), true); assert.equal(await page.evaluate(() => document.querySelectorAll('#login').length), 1); }
    assert.equal(new URL(page.url()).hash, '');                          // nothing of the page was pressed
    await page.close();
  });
}
