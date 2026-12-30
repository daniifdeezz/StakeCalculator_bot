// How much OddsHub is asked by all of the extension together (ohlookup.js and pinnhook.js in its
// page), with a made-up OddsHub and the clock running fast.
const { test, before, after } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

const EXT = path.join(__dirname, '../oddshub-stake-extension/');
let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { if (browser) await browser.close(); });

async function oddshub() {
  const page = await browser.newPage();
  await page.route('**/*', (r) => r.fulfill({ contentType: 'text/html', body: '<title>OddsHub</title>' }));
  await page.clock.install();
  await page.goto('https://oddshub.io/');
  await page.evaluate(() => {
    window.asked = []; window.fail = 0;
    window.fetch = async (url) => {
      asked.push({ url: String(url), at: Date.now() });
      if (window.fail) return new Response('{}', { status: window.fail });
      const id = (String(url).match(/odds\/(\d+)/) || [])[1];
      return new Response(JSON.stringify(id ? { id, home: 'A', away: 'B', status: 'live', bookmakers: {} } : {}), { status: 200 });
    };
    window.answers = [];
    addEventListener('message', (e) => { if (e.data && e.data.type === 'answer') answers.push(e.data); });
    window.pinn = () => postMessage({ __oscPinn: 1, type: 'ask', id: Math.random(), url: '/api/realtime/detail?x=' + Math.random() }, location.origin);
    window.log = [];
    window.look = (id, req) => __oscLookup(req || null, [], id, []).then((r) => log.push({ id, at: Date.now(), ok: !r.error, own: r.own, limited: r.limited, until: r.until }));
  });
  for (const f of ['pinnhook.js', 'ohlookup.js']) await page.addScriptTag({ path: EXT + f });
  return page;
}
const run = async (page, s) => { for (let i = 0; i < s; i++) await page.clock.runFor(1000); };

test('Entre las alertas, la apuesta abierta y el terminal no pasan de 40 por minuto, sin parones', async () => {
  const page = await oddshub();
  await page.evaluate(() => {
    setInterval(() => look(1, { prio: true }), 2000);
    for (const id of [2, 3, 4]) setInterval(() => look(id), 8000);
    setInterval(pinn, 1500);
  });
  await run(page, 200);
  const { asked, log } = await page.evaluate(() => ({ asked, log }));
  for (let i = 0; i < asked.length; i++) {
    const n = asked.filter((x) => x.at >= asked[i].at && x.at < asked[i].at + 60e3).length;
    assert.ok(n <= 40, n + ' en un minuto');
  }
  assert.ok(asked.length > 90, asked.length + ' en total');
  const gap = (id) => { const t = log.filter((x) => x.id === id && x.ok).map((x) => x.at); return Math.max(...t.slice(1).map((x, i) => x - t[i])) / 1000; };
  assert.ok(gap(1) <= 8, 'la apuesta abierta, hasta ' + gap(1) + ' s sin leer');
  for (const id of [2, 3, 4]) assert.ok(gap(id) <= 25, 'una alerta, hasta ' + gap(id) + ' s sin leer');
  await page.close();
});

test('Si OddsHub dice basta, callan los dos; si solo es nuestra cola, no se le echa la culpa', async () => {
  const page = await oddshub();
  await page.evaluate(() => { fail = 429; look(1); });
  await run(page, 2);
  let r = await page.evaluate(() => { asked.length = 0; pinn(); look(2); return { log, now: Date.now() }; });
  assert.ok(r.log[0].limited && !r.log[0].own && r.log[0].until > r.now + 10e3);
  await run(page, 2);
  r = await page.evaluate(() => ({ n: asked.length, a: answers.map((x) => x.error) }));
  assert.deepEqual(r, { n: 0, a: ['pausa (OddsHub)'] });
  await run(page, 20);
  await page.evaluate(() => { fail = 0; log.length = 0; for (let i = 10; i < 80; i++) look(i); });
  await run(page, 60);
  r = await page.evaluate(() => log.filter((x) => !x.ok));
  assert.ok(r.length > 10 && r.every((x) => x.limited && x.own), JSON.stringify(r.slice(0, 3)));
  await page.close();
});
