// Chromium with the real extension (a copy that may also talk to 127.0.0.1),
// the made-up casas and the tracker. Every address, whatever its name, goes to
// a server on this machine: a test can never reach a real casa.
const { execFileSync, spawn } = require('node:child_process');
const fs = require('node:fs');
const https = require('node:https');
const os = require('node:os');
const path = require('node:path');
const { chromium } = require('playwright');
const { PAGES, FRAMES } = require('./casas.js');

const SRC = path.join(__dirname, '..', 'tracker-extension');

// a casa's login page; `fill`: as Bitwarden does, a while after loading
const loginPage = (l) => `<!doctype html><meta charset="utf-8"><title>Entrar</title>
<input type="search" name="buscar"><button>Buscar</button>
<form onsubmit="return false"><input type="text" name="usuario"><input type="password" name="clave">${l.two ? '<input type="password" name="otra">' : ''}
${l.captcha ? '<iframe src="https://www.google.com/recaptcha/api2/anchor" width="304" height="78"></iframe>' : ''}
<button type="button" onclick="location.href='/olvido'">¿Has olvidado tu contraseña?</button>
<button type="button" id="e" onclick="location.href='/entrar'">Entrar</button></form><button onclick="location.href='/alta'">Registrarse</button>
${l.fill === false ? '' : `<script>setTimeout(() => { document.querySelector('[name=usuario]').value = 'yo'; }, 1200); setTimeout(() => { document.querySelector('[name=clave]').value = 'secreta-123'; }, 1800);</script>`}`;

async function start() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_ext_'));
  const ext = path.join(dir, 'ext');
  fs.cpSync(SRC, ext, { recursive: true });
  const mf = JSON.parse(fs.readFileSync(path.join(ext, 'manifest.json'), 'utf8'));
  mf.host_permissions.push('http://127.0.0.1/*');
  fs.writeFileSync(path.join(ext, 'manifest.json'), JSON.stringify(mf));

  const py = spawn(process.env.PYTHON || 'python3', [path.join(__dirname, 'tracker.py')], { stdio: ['ignore', 'pipe', 'inherit'] });
  const tracker = await new Promise((ok, no) => {
    let buf = '';
    py.stdout.on('data', (d) => { buf += d; if (buf.includes('\n')) ok(JSON.parse(buf.split('\n')[0])); });
    py.on('exit', (c) => no(new Error('tracker.py: ' + c)));
  });
  const base = 'http://127.0.0.1:' + tracker.port;

  const bets = {};                                       // casa -> its bets now
  const opened = [];                                     // casa pages asked for
  const login = {};                                      // casa -> { in, sms, wrong, away, … }: its session is closed
  const pressed = [];                                    // where its buttons took
  const [key, cert] = [path.join(dir, 'k.pem'), path.join(dir, 'c.pem')];
  execFileSync('openssl', ['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=casas', '-keyout', key, '-out', cert], { stdio: 'ignore' });
  const casas = https.createServer({ key: fs.readFileSync(key), cert: fs.readFileSync(cert) }, (req, res) => {
    if (FRAMES[req.headers.host] && req.headers['sec-fetch-dest'] === 'iframe') {
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(FRAMES[req.headers.host](bets, req.url));
      return;
    }
    if (req.url === '/cobrar') pressed.push(req.url);
    const casa = Object.keys(PAGES).find((k) => PAGES[k].host === req.headers.host && (!/^\/(fin|rueda)/.test(req.url) || PAGES[k].url.endsWith(req.url)));
    if (!casa || req.headers['sec-fetch-dest'] !== 'document') { res.writeHead(404).end(); return; }
    opened.push(casa);
    const l = login[casa], html = (h) => res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(h);
    if (l && !l.in) {
      if (/^\/(entrar|olvido|alta)$/.test(req.url)) {
        pressed.push(req.url);
        if (l.sms) return html('<!doctype html><p>Te hemos mandado un código</p><input autocomplete="one-time-code">');
        if (l.wrong) return html(loginPage(l));
        l.in = true;
        if (l.away) return html('<!doctype html><h1>Portada</h1>');
      } else return html(loginPage(l));
    }
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' }).end(PAGES[casa].html(bets[casa] || [], req.url));
  });
  await new Promise((ok) => casas.listen(0, '127.0.0.1', ok));

  const ctx = await chromium.launchPersistentContext(path.join(dir, 'profile'), {
    channel: 'chromium', headless: true,
    args: ['--disable-extensions-except=' + ext, '--load-extension=' + ext, '--no-proxy-server', '--ignore-certificate-errors',
      `--host-resolver-rules=MAP * 127.0.0.1:${casas.address().port}, EXCLUDE 127.0.0.1`],
  });
  const sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
  const id = new URL(sw.url()).host;
  const url = (p) => `chrome-extension://${id}/${p}`;

  const page = await ctx.newPage();
  await page.goto(url('leer.html'));
  const store = (o) => page.evaluate((v) => chrome.storage.local.set(v), o);
  const json = async (p, body) => (await fetch(base + p, body ? { method: 'POST', body: JSON.stringify(body) } : {})).json();

  return {
    ctx, page, url, bets, opened, login, pressed, store,
    tracker: { code: tracker.code, bets: () => json('/_test/bets'), state: () => json('/_test/state'),
      trash: (refs) => json('/_test/trash', refs), forget: () => json('/_test/forget', {}) },
    async reset(ai = {}) {
      await json('/_test/reset', ai);
      for (const k of Object.keys(bets)) delete bets[k];
      for (const k of Object.keys(login)) delete login[k];
      opened.length = pressed.length = 0;
      if (!page.url().startsWith(url(''))) await page.goto(url('leer.html'));
      await page.evaluate(() => chrome.storage.local.clear());
      await store({ botCode: tracker.code });
    },
    // «📥 Leer apuestas» on these casas -> { casa: { state, text, bets: [state…] } }
    async read(...casas) {
      await store({ histSrc: Object.fromEntries(casas.map((c) => [PAGES[c].book, { url: PAGES[c].url, mode: PAGES[c].mode, at: 1 }])) });
      return this.again();
    },
    async again() {                                      // the same casas, as they are kept
      await page.goto('about:blank');
      await page.goto(url('leer.html?auto=1'));
      return this.result();
    },
    // «Comprobar que no falta ninguna» down to `day` on these casas
    check(day, ...casas) { return this.down('#check', day, casas); },
    // «Buscar las que no sé leer»
    odd(day, ...casas) { return this.down('#odd', day, casas); },
    async down(button, day, casas) {
      await store({ histSrc: Object.fromEntries(casas.map((c) => [PAGES[c].book, { url: PAGES[c].url, mode: PAGES[c].mode, at: 1 }])) });
      await page.goto('about:blank');
      await page.goto(url('leer.html'));
      await page.waitForTimeout(300);
      await page.click('#more > summary');
      await page.fill('#checkTo', day);
      await page.click(button);
      return this.result();
    },
    async result(p = page) {
      await p.waitForFunction(() => /✅|⚠️|❌/.test(document.getElementById('sum').textContent) && document.getElementById('stop').hidden, null, { timeout: 90e3 });
      return p.evaluate(() => Object.fromEntries([...document.querySelectorAll('.casa')].map((c) => [c.querySelector('b').textContent, {
        state: ((c.querySelector('.st') || {}).className || '').replace('st ', ''), text: (c.querySelector('.st') || {}).textContent || '',
        bets: [...c.querySelectorAll('.bet')].map((b) => b.textContent),
      }])));
    },
    async stop() {
      await ctx.close();
      py.removeAllListeners('exit');
      py.kill();
      casas.close();
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}
module.exports = { start };
