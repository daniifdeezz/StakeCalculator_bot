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
