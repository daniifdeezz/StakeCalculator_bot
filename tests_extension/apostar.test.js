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
