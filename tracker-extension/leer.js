// «📥 Leer apuestas»: each casa's «Mis apuestas» page is opened in turn (or the
// one you are on is read where it is: leer.html?tab=…). The tracker says which
// bets it has and down to which date to read (/api/ext/known); historial.js
// reads the ones it lacks and the ones that settled; and they go up in batches,
// each with its reference, so the tracker answers for every single bet.
// - A list in the order the bets were placed (Winamax, PokerStars, Paf…): its
//   open bets first, then the settled ones down to the oldest that could have
//   changed.
// - A list in the order they settled (Betfair): down to the last reading, and
//   the pending ones it should have found and didn't are said.
// A casa is only marked as read when its reading was whole and every bet got an
// answer: otherwise it is read again from the same place. Sending a bet twice
// changes nothing.
// «Comprobar que no falta ninguna»: every bet down to a date is opened just the
// same, but nothing is saved: the tracker only says which of them it has
// (/api/ext/check). The ones missing can then be saved from what was seen.
// «Buscar las que no sé leer»: the same way down, and the tracker says which bets no
// rule reads and why (/api/ext/odd). Nothing is saved; an example of each kind can be
// copied, without its number, to have the rules learn it.
// It never types anything in a casa: one with its session closed is left open for
// you and skipped. With «entrar solo» on in that casa (off unless you turn it on),
// it presses «Entrar» once when your password manager has filled the form in
// (signIn): the password itself never leaves the casa's page.
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const MODES = { run: 'abre cada apuesta', pages: 'pasa páginas', openPages: 'abre las apuestas y pasa páginas', flat: 'lee la lista' };
// how a casa is read when you add its page from a tab (the popup's own choice)
const MODE_BY_HOST = [[/winamax\./, 'pages'], [/pokerstars\./, 'openPages'], [/sportium\./, 'flat'], [/888sport\./, 'flat']];
const BET_FRAMES = '.c-tickets-betscontainer-content-card[data-pin], .c-tickets-menu__button, [data-testid^="ta-BetView-"], [data-testid="ta-BetHistoryView"] [data-testid="item"], .KambiBC-my-bets-summary__coupon';
const READ_MS = 16 * 60e3, CHECK_MS = 62 * 60e3;
const BATCH = 20;                                      // bets in one upload
// where a casa keeps its open bets when that is another page (not a tab beside the settled ones)
const OPEN_URL = [[/(^|\.)paf\./, (u) => u.origin + u.pathname + '#/bethistory/' + today() + '/open']];
// where a casa keeps its settled bets, for when the page kept shows none (888sport: its front page, with the slip)
const HISTORY_URL = [[/(^|\.)888sport\./, '/apuestas/b/']];
const today = () => { const d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };

let srcs = {}, results = {}, undos = {}, running = false, stopAll = false, reading = 0;
const leftOpen = {};                                   // casa -> the tab left open for you last time (used again)

async function api(path, body) {
  const { botCode } = await chrome.storage.local.get({ botCode: '' });
  if (!String(botCode).includes('#')) throw new Error('falta el código del bot (Configuración de Tracker)');
  const [url, token] = botCode.split('#');
  let res;
  try {
    res = await fetch(url.replace(/\/$/, '') + path, {
      method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
    });
  } catch (_) { throw Object.assign(new Error('no he podido conectar con el tracker'), { net: true }); }
  let j = null;
  try { j = await res.json(); } catch (_) { /* none */ }
  if (!res.ok) throw Object.assign(new Error((j && j.detail) || 'el tracker respondió ' + res.status), { net: res.status >= 500 });
  return j || {};
}
// The connection drops, the server restarts: tried again (the tracker has what
// already arrived, so a bet is never in twice).
async function apiAgain(path, body, waits = [3e3, 10e3]) {
  for (let k = 0; ; k++) {
    try { return await api(path, body); }
    catch (e) { if (!e.net || k >= waits.length || stopAll) throw e; await sleep(waits[k]); }
  }
}

const opened = new Set();                              // casas with their bets unfolded
const STATES = { new: 'nueva', updated: 'resuelta', dup: 'ya estaba', unread: 'sin leer', failed: 'no guardada', shut: 'no se abrió', missing: 'no la veo',
  trash: 'papelera', absent: 'falta', stale: 'ya resuelta', maybe: 'parecida', have: 'está' };
// A bet's line (headline) laid out: the match, what was bet, when and how it ended.
// («Ganador» is a market, never a result.)
const RESULT = /^(ganad[ao]|ganadora|perdid[ao]|perdedora|cancelad[ao]|anulad[ao]|nul[ao]|devuelt[ao]|cobrad[ao]|reembolsad[ao]|cerrad[ao]|cash ?out|pendiente|abiert[ao]|en curso|en juego)$/i;
function betRow(b) {
  let [what, like] = String(b.what || '').split(' ↔ '), odd = '';
  if (b.state === 'odd' && what.includes(' → ')) [odd, what] = [what.slice(0, what.indexOf(' → ') + 2), what.slice(what.indexOf(' → ') + 3)];
  const rest = what.split(' · ').filter(Boolean);
  const take = (re) => { const i = rest.findIndex((x) => re.test(x)); return i < 0 ? '' : rest.splice(i, 1)[0]; };
  const ref = /\d{5,}/.test(rest[0]) && /^\S+( ?\/ ?\S+)?$/.test(rest[0]) ? rest.shift() : '';   // («ABCD1234 / 3000000001» in Winamax)
  const day = take(/^\d{1,2}\/\d{1,2}(\/20\d\d.*)?$/), end = take(RESULT).replace(/^(en curso|en juego|abiert[ao])$/i, 'pendiente');
  const title = take(/[a-zá-ú]{2}.* (-|–|vs?\.?|@) .*[a-zá-ú]{2}/i) || rest.shift() || ref;
  return `<div class="bet"><span class="tag s-${b.state}">${esc(b.say || STATES[b.state] || b.state)}</span><div>${odd ? `<em>${esc(odd)}</em> ` : ''}<strong>${esc(title)}</strong>`
    + `<div class="sub">${esc(rest.join(' · '))}</div>${like ? `<div class="sub">Se parece a: ${esc(like)}</div>` : ''}<div class="ref">${esc(ref)}</div></div>`
    + `<span class="end"><span>${esc(day.replace(/\/20\d\d/, ''))}</span><span class="r-${/^(gana|cobr)/i.test(end) ? 'w' : /^perd/i.test(end) ? 'l' : ''}">${esc(end.toLowerCase())}</span></span></div>`;
}
// The ones to look at, in sight; the rest, folded
const LOOK = new Set(['failed', 'shut', 'missing', 'unread', 'absent', 'stale', 'maybe', 'odd']), LOOK_MAX = 12;
function details(bets, open, book) {
  if (!bets || !bets.length) return '';
  const look = bets.filter((b) => LOOK.has(b.state)).slice(0, LOOK_MAX), rest = bets.filter((b) => !look.includes(b));
  const have = rest.length && rest.every((b) => b.state === 'have' || b.state === 'dup');
  return `<div class="bets">${look.map(betRow).join('')}${rest.length ? `<details class="rest" data-book="${esc(book)}" ${open ? 'open' : ''}><summary>${
    have ? pl(rest.length, 'que ya está', 'que ya están') : (look.length ? 'Y ' : '') + pl(rest.length, 'apuesta', 'apuestas') + (look.length ? ' más' : ', una a una')}</summary>${rest.map(betRow).join('')}</details>` : ''}</div>`;
}
const dayMonth = (d) => (/^20\d\d-\d\d-\d\d$/.test(d) ? d.slice(8, 10) + '/' + d.slice(5, 7) : '…');
function render() {
  const books = Object.keys(srcs).sort((a, b) => a.localeCompare(b)), to = dayMonth($('checkTo').value);
  $('list').innerHTML = books.length ? books.map((b) => {
    const s = srcs[b], r = results[b], item = (what, text, title = '') => `<button type="button" data-${what}="${esc(b)}"${title ? ` title="${esc(title)}"` : ''}>${text}</button>`;
    let where = s.url;
    try { const u = new URL(s.url); where = u.hostname.replace(/^www\./, '') + u.pathname + u.hash; } catch (_) { /* as is */ }
    return `<div class="casa${s.off ? ' off' : ''}"><div class="head"><b>${esc(b)}</b><span class="when">${esc([r && r.when, s.off ? 'fuera de «Leer todas»' : ''].filter(Boolean).join(' · '))}</span>
        ${running ? '' : `<button type="button" data-read="${esc(b)}">Leer</button>
        <details class="menu"><summary title="Más opciones">⋯</summary><div>
          ${item('check', 'Comprobar que no falta ninguna desde el ' + to, 'Las mira todas y no guarda nada')}
          ${item('again', 'Releer los últimos 30 días')}
          ${item('odd', 'Buscar las que no sé leer desde el ' + to, 'No guarda nada')}
          ${undos[b] ? item('undo', 'Deshacer la última lectura') : ''}
          <hr>
          ${item('on', 'Leer con «Leer todas»: ' + (s.off ? 'no' : 'sí'))}
          ${item('login', 'Entrar solo: ' + (s.login ? (s.tried ? 'en pausa' : 'sí') : 'no'), 'Con la sesión cerrada: si tu gestor de contraseñas (Bitwarden) rellena el formulario, pulsa «Entrar» una vez')}
          ${item('forget', 'Quitar de la lista')}
          <p>${esc(where)}<br>${esc(MODES[s.mode] || s.mode)}</p></div></details>`}</div>
      ${r ? `<div class="st ${r.state}">${esc(r.text)}</div>${r.state === 'run' && r.detail ? `<div class="live">${esc(r.detail)}</div>` : ''}${
    !running && r.put && r.put.length ? `<div class="acts"><button class="primary" data-put="${esc(b)}" type="button">${r.put.length === 1 ? 'Guardarla en el tracker' : 'Guardar esas ' + r.put.length + ' en el tracker'}</button></div>` : ''}${details(r.bets, opened.has(b), b)}` : ''}</div>`;
  }).join('') : '<div class="empty">Abre «Mis apuestas» en una casa y pulsa «Leer esta página» en el menú de Tracker: se queda en esta lista.</div>';
  $('odd').disabled = $('check').disabled = running || !books.some((b) => !srcs[b].off);
  $('go').disabled = running || !books.some((b) => !srcs[b].off);
  $('stop').hidden = !running;
  $('go').hidden = running;
  $('oddCopy').hidden = running || !Object.values(results).some((r) => r && r.odd && r.odd.length);
}
async function load() {
  ({ histSrc: srcs, histUndo: undos } = await chrome.storage.local.get({ histSrc: {}, histUndo: {} }));
  render();
}
async function save() { await chrome.storage.local.set({ histSrc: srcs }); }

$('list').addEventListener('toggle', (e) => {
  const b = e.target.dataset && e.target.dataset.book;
  if (b) opened[e.target.open ? 'add' : 'delete'](b);
}, true);
$('list').addEventListener('click', async (e) => {
  if (e.target.dataset.read) { runAll({ only: e.target.dataset.read }); return; }
  if (e.target.dataset.on) {
    const s = srcs[e.target.dataset.on];
    s.off = !s.off;
    await save();
    render();
    return;
  }
  if (e.target.dataset.again) { runAll({ only: e.target.dataset.again, days: 30 }); return; }
  if (e.target.dataset.undo) { undoLast(e.target.dataset.undo); return; }
  if (e.target.dataset.check) { startCheck(e.target.dataset.check); return; }
  if (e.target.dataset.odd) { startCheck(e.target.dataset.odd, true); return; }
  if (e.target.dataset.put) { putMissing(e.target.dataset.put); return; }
  if (e.target.dataset.login) {
    const s = srcs[e.target.dataset.login];
    s.login = !s.login || !!s.tried;                   // paused: on again
    delete s.tried;
    await save();
    render();
    return;
  }
  const b = e.target.dataset.forget;
  if (!b) return;
  delete srcs[b];
  delete results[b];
  await save();
  render();
});
document.addEventListener('click', (e) => {              // a menu open closes when you press elsewhere
  for (const m of document.querySelectorAll('.menu[open]')) if (!m.contains(e.target)) m.open = false;
});
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.histSrc && !running) load(); });

// ---- the small box on the page you are at, the menu and the number on the icon (ahora.js)
let now = null, drawing = 0, tally = 0;
const touched = new Set();                             // casas this reading saved something in
async function draw() {
  drawing = 0;
  await chrome.storage.session.set({ now });
  await drawNowAll(now);
}
function tell(patch, soon = true) {
  now = { ...now, ...patch };
  if (!drawing) drawing = setTimeout(draw, soon ? 250 : 0);
}
const drawIn = (id) => { if (now) drawNow(id, now); };
chrome.tabs.onActivated.addListener(({ tabId }) => drawIn(tabId));
chrome.tabs.onUpdated.addListener((id, ch, t) => { if (ch.status && t.active) drawIn(id); });
let hiding = 0;
function finish(patch) {                               // all well: it goes away by itself
  tell({ on: false, show: true, detail: '', ...patch }, false);
  clearTimeout(hiding);
  if (patch.state === 'ok') hiding = setTimeout(() => tell({ show: false }), 15e3);
}

// ---- in the casa's tab ----
async function betFrame(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true }, func: (sel) => document.querySelectorAll(sel).length || (/(^|\.)888sport\./.test(location.hostname) ? (document.body.innerText.match(/Id\. de la apuesta/gi) || []).length : 0), args: [BET_FRAMES],
    });
    const hit = res.filter((r) => r.result > 0).sort((a, b) => b.result - a.result)[0];
    return hit ? hit.frameId : 0;
  } catch (_) { return 0; }
}
async function inPage(tabId, frameId, func, args = []) {
  const target = { tabId, frameIds: [frameId] };
  await chrome.scripting.executeScript({ target, files: ['historial.js'] });
  const [res] = await chrome.scripting.executeScript({ target, func, args });
  return res ? res.result : undefined;
}
// a login form on the page (password box): the session is closed
async function loginShown(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: () => [...document.querySelectorAll('input[type=password]')].some((el) => el.getClientRects().length > 0),
    });
    return res.some((r) => r.result);
  } catch (_) { return false; }
}
// The casa's login form, in its page. Only says what there is: whether the
// fields are filled in, never with what. `press`: its «Entrar», if it is ready.
function loginForm(base, press) {
  if (location.protocol !== 'https:' || !(location.hostname === base || location.hostname.endsWith('.' + base))) return null;
  const seen = (el) => { const r = el.getBoundingClientRect(); return r.width > 1 && r.height > 1 && getComputedStyle(el).visibility !== 'hidden'; };
  const inputs = [...document.querySelectorAll('input')].filter(seen);
  if (inputs.some((i) => i.autocomplete === 'one-time-code' || /(^|[^a-z])(otp|sms|2fa|mfa|totp)([^a-z]|$)/i.test(i.name + ' ' + i.id))) return { no: 'pide un código (SMS o similar)' };
  if ([...document.querySelectorAll('iframe')].some((f) => /recaptcha|hcaptcha|turnstile|challenges\.cloudflare|arkose|funcaptcha/i.test(f.src) && !f.closest('.grecaptcha-badge') && seen(f))) return { no: 'pide un captcha' };
  const pws = inputs.filter((i) => i.type === 'password');
  if (!pws.length) return null;
  if (pws.length > 1) return { no: 'no reconozco su formulario' };
  const pw = pws[0], NAME = /^(entrar|acceder|acceso|iniciar( la)? sesi[oó]n|inicia sesi[oó]n|identif[ií]cate|log ?in|sign ?in)$/i;
  const label = (b) => (b.innerText || b.value || b.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
  const named = (box) => [...box.querySelectorAll('button, input[type=submit], [role=button]')].filter((b) => seen(b) && NAME.test(label(b)));
  let box = pw.form || pw.parentElement;
  while (!pw.form && box !== document.body && !named(box).length) box = box.parentElement;
  let btn = named(box);
  if (!btn.length && pw.form) btn = [...box.querySelectorAll('button[type=submit], input[type=submit]')].filter((b) => seen(b) && !/regist|crea|olvid|recuper|google|apple|facebook/i.test(label(b)));
  if (btn.length !== 1) return { no: 'no reconozco su botón de entrar' };
  const user = inputs.filter((i) => box.contains(i) && /^(text|email|tel|number)$/.test(i.type) && (i.compareDocumentPosition(pw) & 4)).pop();
  const ready = pw.value !== '' && (!user || user.value !== '') && !btn[0].disabled && btn[0].getAttribute('aria-disabled') !== 'true';
  if (ready && press) btn[0].click();
  return { ready };
}
async function askLogin(tabId, base, press = false) {
  try {
    const res = await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: loginForm, args: [base, press] });
    const all = res.map((r) => r.result).filter(Boolean);
    return all.find((r) => r.no) || all.find((r) => r.ready) || all[0] || null;
  } catch (_) { return null; }                         // loading another page
}
// Session closed, in a casa with «entrar solo»: waits for the form to be filled
// in and presses «Entrar» once -> '' (it's in) or why not. If it didn't get in
// it isn't pressed again until you do: insisting could lock the account.
const FILL_MS = 12e3, ENTER_MS = 25e3;
async function signIn(tabId, s, set) {
  if (s.tried) return 'la última vez no conseguí entrar y no insisto';
  const base = new URL(s.url).hostname.split('.').slice(-2).join('.');
  set('🔑 Sesión cerrada: esperando a que se rellene la contraseña…');
  let f = null, ready = 0;
  for (const t0 = Date.now(); ready < 2; await sleep(600)) {
    if (stopAll) return 'parado';
    f = await askLogin(tabId, base);
    if (f && f.no) return f.no;
    ready = f && f.ready ? ready + 1 : 0;              // twice: it was still being filled in
    if (ready < 2 && Date.now() - t0 > FILL_MS) return 'la contraseña no se ha rellenado (¿Bitwarden bloqueado, o sin «autorrellenar al cargar la página»?)';
  }
  s.tried = Date.now();
  await save();
  f = await askLogin(tabId, base, true);
  if (!f || !f.ready) { delete s.tried; await save(); return 'el formulario ha cambiado antes de pulsar'; }
  set('🔑 He pulsado «Entrar»…');
  let gone = 0;
  for (const t0 = Date.now(); gone < 3 && Date.now() - t0 < ENTER_MS;) {
    await sleep(1000);
    if (stopAll) return 'parado';
    f = await askLogin(tabId, base);
    if (f && f.no) return f.no;
    gone = f || await loginShown(tabId) || (await chrome.tabs.get(tabId)).status !== 'complete' ? 0 : gone + 1;
  }
  return gone >= 3 ? '' : 'he pulsado «Entrar» una vez y sigue pidiendo la contraseña';
}
async function loaded(tabId, ms) {
  for (const t0 = Date.now(); Date.now() - t0 < ms && !stopAll;) {
    const t = await chrome.tabs.get(tabId);
    if (t.status === 'complete') return true;
    await sleep(500);
  }
  return false;
}
const brief = (r) => (r ? { state: r.state, text: r.text } : { state: 'wait', text: 'En cola' });
const withTimeout = (p, ms) => Promise.race([p, sleep(ms).then(() => { throw new Error('tardaba demasiado'); })]);
const pl = (n, one, many) => n + ' ' + (n === 1 ? one : many);


// a page's address to come back to, without anything in it like a token
function cleanUrl(url) {
  const u = new URL(url);
  for (const [k, v] of [...u.searchParams]) if (/tok|sess|auth|key|sig|code|jwt|pass|ticket/i.test(k) || v.length > 40) u.searchParams.delete(k);
  return u.toString();
}
// Paf writes today's date in its address
const srcUrl = (url) => url.replace(/(#\/bethistory\/)20\d{2}-\d{2}-\d{2}/, '$1' + today());
const sameRef = (a, b) => {
  const x = String(a || '').replace(/\s/g, '').toUpperCase(), y = String(b || '').replace(/\s/g, '').toUpperCase();
  return x && y && (x === y || (Math.min(x.length, y.length) >= 6 && (x.includes(y) || y.includes(x))));
};
// a bet in a line, for the list: its reference and its first words (not the page's buttons)
const headline = (c) => {
  let l = String(c.text || '').split('\n').map((x) => x.trim()).filter((x) => x && x !== c.ref && !/^((mostrar|ocultar|ver) |id de|volver$|simple$|uno o varios eventos han sido)/i.test(x));
  // Winamax's combined ones: «Combinada», «(6)», and once open each selection with its day
  const k = l.findIndex((x, i) => /^combinada$/i.test(x) && /^\(\d+\)$/.test(l[i + 1] || ''));
  if (k >= 0) {
    const n = +l[k + 1].slice(1, -1), legs = l.slice(k + 2).filter((x) => /^\d{1,2}\/\d{1,2}(?!\/)\b/.test(x)).length;
    const seen = legs >= n ? 'leídas sus ' + n + ' selecciones' : legs ? 'leídas ' + legs + ' de sus ' + n + ' selecciones' : 'no veo sus selecciones';
    l = [...l.slice(0, k), 'Combinada (' + n + ')', seen, ...l.slice(k + 2)];
  }
  // Winamax's: how it ended, the match's day, one team, the score or the time, the other team
  if (/^\d{1,2}\/\d{1,2}$/.test(l[1] || '')) {
    const vs = /^\d{1,2}:\d{2}$/.test(l[3] || '') ? 4 : 5, end = l.findIndex((x, i) => i > vs && /^(importe|apuesta )/i.test(x));
    if (l[vs]) l = [l[0].split(' - ')[0], l[1], l[2] + ' - ' + l[vs], ...l.slice(vs + 1, end < 0 ? undefined : end)];
  }
  const d = l.findIndex((x) => /^detalles$/i.test(x));     // Sportium's opened bets: what was bet comes last
  if (d > 3) l = [...l.slice(0, 3), ...l.filter((x, i) => i < d && /^apuesta:/i.test(x)), ...l.slice(d + 1, d + 5)];
  return ((c.ref ? c.ref + ' · ' : '') + l.slice(0, 8).join(' · ')).slice(0, 220);
};

// Its bets on the page -> { frame, n, empty }
// `menu`: the casa's lists are there to choose, though this one shows nothing: enough, if `lists`
async function waitBets(tabId, mode, ms, login = false, lists = false) {
  let frame = 0, n = 0, empty = false, menu = false;
  for (const t0 = Date.now(); Date.now() - t0 < ms && !stopAll;) {
    await sleep(1500);
    frame = await betFrame(tabId);
    const p = await inPage(tabId, frame, async (m) => ({ n: await window.__betTracker.probe(m), empty: window.__betTracker.empty(), menu: window.__betTracker.menu() }), [mode]).catch(() => null);
    n = p ? p.n : 0;
    if (n > 0) break;
    empty = !!(p && p.empty) && Date.now() - t0 > 4000;
    menu = !!(p && p.menu);
    if (empty || (lists && menu && Date.now() - t0 > 8000)) break;
    if (login && Date.now() - t0 > 5000 && await loginShown(tabId)) break;      // no need to wait for them
  }
  return { frame, n, empty, menu };
}
// To the tab of the open bets, or of the settled ones, if the page has them.
async function goTab(tabId, which) {
  const frame = await betFrame(tabId);
  const t = await withTimeout(inPage(tabId, frame, (w) => window.__betTracker.tab(w), [which]), 25e3).catch(() => ({ found: true, moved: true }));   // it loaded another page
  await loaded(tabId, 30e3);
  return t || { found: true, moved: true };
}
async function goUrl(tabId, url) {
  await chrome.tabs.update(tabId, { url });
  await sleep(1000);
  await loaded(tabId, 45e3);
}

// Down to where the settled ones are read. A pending bet of the tracker still
// open in the casa (seen in its open list) is no reason to go down to it, and
// one placed longer ago than this is said (`overdue`), not looked for.
const WAIT_DAYS = 45;
function narrowed(known, openSeen) {
  if (!known.base) return known;                      // a tracker of an earlier version, or a list by settlement
  const since = [new Date(Date.now() - WAIT_DAYS * 864e5).toISOString().slice(0, 10), known.since || ''].sort()[1];
  const waiting = (known.tickets || []).filter((t) => t.pending && t.placed && t.placed >= since && !openSeen.some((x) => sameRef(x, t.id)))
    .map((t) => ({ id: t.id, placed: (t.placed + ' 00:00').slice(0, 16) }));
  return { ...known, waiting };
}

// «No leer antes de»: nothing goes below that date.
const later = (a, b) => (a && a > b ? a : b);
async function limited(known) {
  const { histSince } = await chrome.storage.local.get({ histSince: '' });
  if (!/^\d{4}-\d\d-\d\d$/.test(histSince)) return known;
  const at = histSince + ' 00:00';
  return { ...known, since: at, floor: later(known.floor, at), base: known.base && later(known.base, at) };
}

// The bets of one casa. `here`: the tab you are on, read where it is.
// `check`: a date; everything placed since is looked at and nothing is saved.
// `odd`: with it, not to compare them but to say which ones no rule reads.
async function readOne(book, s, me, { here = 0, days = 0, check = '', odd = false } = {}) {
  const set = (text) => { results[book] = { state: 'run', text }; render(); tell({ text, detail: '' }); };
  const sum = { read: 0, new: 0, updated: 0, dups: 0, trashed: 0, unread: 0, failed: 0, shut: 0, bets: [], ask: new Set() };
  let tab = null, keep = !!here, frame = 0, mark = null;
  const run = crypto.randomUUID();
  // «Parar»: what was being read isn't saved; what already was can be undone
  const halted = () => {
    const out = finalText(sum, []);
    return { ...out, state: 'warn', text: '⏹ Parada. ' + (sum.read ? 'Guardado antes de parar: ' + out.text.replace(/^✅ /, '') : 'No se ha guardado nada.') };
  };

  // «Comprobar»: which of the ones seen the tracker lacks
  const all = [], notOpen = [];
  let casaName = book;
  const compare = async (why) => {
    const met = new Set(), cards = all.filter((c) => !c.ref || (!met.has(c.ref) && met.add(c.ref)));
    if (odd) return review(casaName, cards, notOpen, why, check, set);
    set('Comparando ' + pl(cards.length, 'apuesta', 'apuestas') + ' con el tracker…');
    const rows = cards.length ? (await apiAgain('/api/ext/check', { book: casaName,
      cards: cards.map(({ ref, text, open, placed }) => ({ ref, text: text.slice(0, 4000), open, placed })) })).results : [];
    if (!Array.isArray(rows) || rows.length !== cards.length) throw new Error('el tracker no ha respondido apuesta por apuesta');
    return { ...checkText(cards, rows, notOpen, why, check), book: casaName };
  };
  // stopped halfway: what was saved until then, or what was seen compared
  const ended = async () => (check ? compare(['la has parado antes de llegar']) : halted());

  // up to the tracker, a few at a time; each bet comes back with its answer
  const send = async (name, cards) => {
    if (check) return;                                 // (already in `all`)
    for (let i = 0; i < cards.length && !stopAll; i += BATCH) {
      const part = cards.slice(i, i + BATCH);
      const text = '📤 Guardando en el tracker ' + (i + 1) + '–' + (i + part.length) + ' de ' + cards.length + '…';
      set(text);
      let up;
      try {
        up = await apiAgain('/api/ext/history', { book: name, run, cards: part.map(({ ref, text, open }) => ({ ref, text, open })) });
        await undoable(name, up);
        if (!Array.isArray(up.results) || up.results.length !== part.length) throw new Error('el tracker no ha respondido apuesta por apuesta');
      } catch (e) {
        const left = cards.slice(i);                   // none of these is confirmed
        sum.failed += left.length;
        sum.bets.push(...left.map((c) => ({ state: 'failed', what: headline(c) })));
        sum.error = String(e.message || e);
        return;
      }
      sum.read += part.length;
      for (const k of ['new', 'updated', 'dups', 'trashed', 'unread', 'failed']) sum[k] += up[k] || 0;
      tell({ added: tally + sum.new });
      (up.ask_hcap || []).forEach((x) => sum.ask.add(x));
      sum.bets.push(...up.results.map((r, k) => ({ state: r.state, what: headline(part[k]) })));
      const ok = part.filter((_, k) => up.results[k].state !== 'failed').map((c) => c.key);
      await inPage(tab.id, frame, (k) => window.__betTracker.commit(k), [ok]).catch(() => {});
    }
  };

  const undoable = async (name, up) => {
    if (!up.undo) return;
    undos[name] = { run, mark };
    touched.add(name);
    await chrome.storage.local.set({ histUndo: undos });
  };

  set(here ? 'Leyendo la página en la que estás…' : 'Abriendo su página…');
  if (here) tab = await chrome.tabs.get(here);
  else {
    if (leftOpen[book]) tab = await chrome.tabs.update(leftOpen[book], { url: srcUrl(s.url), active: true }).catch(() => null);
    delete leftOpen[book];
    if (!tab) tab = await chrome.tabs.create({ url: srcUrl(s.url), active: true, windowId: me.windowId, index: me.index + 1 });
    await sleep(300);
  }
  reading = tab.id;
  try {
    await loaded(tab.id, 45e3);
    await chrome.runtime.sendMessage({ type: 'armTrusted', tabId: tab.id });
    set('Esperando a que salgan sus apuestas…');
    const past = here ? null : HISTORY_URL.find(([re, path]) => re.test(new URL(s.url).hostname) && !new URL(s.url).pathname.startsWith(path));
    let w = await waitBets(tab.id, s.mode, here || past ? 10e3 : 40e3, !here && s.login, true), no = '';
    if (past && !w.n && !stopAll && !(await loginShown(tab.id))) {
      const url = new URL(s.url).origin + past[1];
      set('Abriendo su historial…');
      await goUrl(tab.id, url);
      w = await waitBets(tab.id, s.mode, 40e3, s.login, true);
      if (w.n) { s.url = url; await save(); }
    }
    if (!here && s.login && !w.n && !w.empty && !w.menu && !stopAll && await loginShown(tab.id)) {
      no = await signIn(tab.id, s, set);
      if (!no) {
        set('🔑 Dentro. Esperando a que salgan sus apuestas…');
        w = await waitBets(tab.id, s.mode, 8e3, false, true);
        if (!w.n && !w.empty && !w.menu && !stopAll) {
          const f = await askLogin(tab.id, new URL(s.url).hostname.split('.').slice(-2).join('.'));
          if (f && f.no) no = f.no;
          else {                                       // it left us at another page
            await goUrl(tab.id, srcUrl(s.url));
            await chrome.tabs.reload(tab.id);          // (an address that only changes after its # doesn't load again)
            await sleep(1000);
            await loaded(tab.id, 45e3);
            w = await waitBets(tab.id, s.mode, 40e3, false, true);
          }
        }
      }
    }
    if (s.tried && (w.n || w.empty)) { delete s.tried; await save(); }         // you are in: next time, again
    frame = w.frame;
    if (stopAll) return { state: 'warn', text: 'Parado antes de leerla.' };
    if (!w.n && !w.empty && !w.menu) {
      keep = true;
      return no || await loginShown(tab.id)
        ? { state: 'bad', text: '🔒 Sesión cerrada' + (no ? ': ' + no + '. Te' : ': te') + ' dejo su pestaña abierta. Entra tú y vuelve a leerla.' }
        : { state: 'bad', text: '⚠️ No veo apuestas en su página' + (here ? '. Abre «Mis apuestas» y espera a que salgan.' : ' (te la dejo abierta). Si ha cambiado de sitio, ábrela tú y pulsa ahí «Leer esta página»: me acuerdo de la nueva.') };
    }
    const info = await inPage(tab.id, frame, () => window.__betTracker.info());
    const name = casaName = (info && info.book) || book;
    const key = 'copied:' + ((info && info.host) || '');
    mark = { key, old: (await chrome.storage.local.get(key))[key] || null };
    set(check ? 'Preguntando al tracker…' : 'Preguntando al tracker cuáles le faltan…');
    let known = await apiAgain('/api/ext/known', { book: name, days: days || undefined });
    if (!known.floor) throw new Error('el tracker al que apunta el código del bot es de una versión anterior: actualízalo (Railway) y vuelve a probar');
    known = check ? { ...known, check: true, odd, since: check + ' 00:00', floor: check + ' 00:00', base: null } : await limited(known);
    const seen = [];
    const read = async (opts) => {
      const r = await withTimeout(inPage(tab.id, frame, (m, o) => window.__betTracker.auto(m, o), [s.mode, opts]), check ? CHECK_MS : READ_MS);
      if (!r) throw new Error('la página se recargó mientras leía');
      if (r.stopped) stopAll = true;                   // «Parar» on the page stops it all
      seen.push(...(r.seen || []));
      if (check && !r.wrong) { all.push(...(r.cards || [])); notOpen.push(...(r.shut || []), ...(r.twins || [])); }
      return r;
    };

    // 1) the open bets, in the casas where a bet that settles stays where it was placed
    let openSeen = false, openWhy = '', moved = false, unmoved = false, stillOpen = [];
    if (known.order === 'placed') {
      const home = (await chrome.tabs.get(tab.id)).url;
      set('Abriendo sus apuestas abiertas…');
      const go = await goTab(tab.id, 'open');
      let there = go.found;
      const other = there ? null : OPEN_URL.find(([re]) => re.test(new URL(home).hostname));
      if (other) { await goUrl(tab.id, other[1](new URL(home))); there = true; }
      if (there) {
        if (stopAll) return ended();
        const o = go.wrong ? { frame, n: 0, empty: false } : await waitBets(tab.id, s.mode, 15e3, false, true);
        frame = o.frame;
        if (stopAll) return ended();
        if (o.n) {
          set((check ? 'Mirando' : 'Leyendo') + ' sus apuestas abiertas…');
          const r = await read({ known, all: true });
          if (stopAll) return ended();
          await send(name, r.cards || []);
          openSeen = !r.stopped && !r.error && !r.none && !r.wrong && (r.ended || r.reached) && !(r.shut || []).length && !(r.twins || []).length;
          if (!r.wrong) stillOpen = r.seen || [];
          const shut = (r.shut || []).length + (r.twins || []).length;
          openWhy = r.wrong ? 'la página no cambia a ellas' : r.error || (shut ? pl(shut, 'no se abrió', 'no se abrieron') : r.none ? 'no encuentro cómo abrirlas' : r.reason || '');
        } else {
          openSeen = o.empty;
          openWhy = go.wrong ? 'la página no cambia a ellas' : 'no salen, y no dice que no haya';
        }
        if (stopAll) return ended();
        moved = true;
        if (other) await goUrl(tab.id, /\/open$/.test(home) ? srcUrl(s.url) : home);
        else unmoved = (await goTab(tab.id, 'done')).wrong;
      } else if (go.done) {                             // no button for the open ones: to the settled ones all the same
        moved = true;
        unmoved = (await goTab(tab.id, 'done')).wrong;
      }
    } else if (here) {
      const t = await goTab(tab.id, 'done');
      moved = t.found;
      unmoved = t.wrong;
    }

    // 2) the settled ones, down to where nothing can have changed
    if (moved) {
      set('Pasando a las resueltas…');
      w = await waitBets(tab.id, s.mode, 25e3);
      frame = w.frame;
    }
    set(check ? 'Mirando las resueltas desde el ' + dayOf(check) + '…' : 'Leyendo las resueltas que le faltan…');
    let r = { cards: [], ended: true };
    if (unmoved) r = { cards: [], error: 'la página no cambia a las resueltas' };
    else if (w.n && !stopAll) r = await read({ known: narrowed(known, stillOpen) });
    else if (!w.empty) r = { cards: [], error: 'no veo sus apuestas resueltas' };
    if (stopAll) return ended();
    if (check && r.loose) r.error = 'esta casa no enseña la referencia ni dónde acaba cada apuesta: no puedo ' + (odd ? 'mirarlas una a una' : 'compararlas');
    else if (r.loose) {                                     // a casa that prints no references: its text, as before
      set('📤 Subiendo su texto al tracker…');
      const up = await apiAgain('/api/ext/history', { book: name, run, text: r.loose, whole: false });
      await undoable(name, up);
      for (const k of ['new', 'updated', 'dups', 'trashed', 'failed']) sum[k] += up[k] || 0;
      sum.read += (up.new || 0) + (up.updated || 0) + (up.dups || 0) + (up.trashed || 0);
      (up.ask_hcap || []).forEach((x) => sum.ask.add(x));
    } else await send(name, r.cards || []);
    const shut = r.shut || [];
    sum.shut = shut.length;
    sum.bets.push(...shut.map((t) => ({ state: 'shut', what: headline({ text: t }) })));

    // 3) was it whole?
    const why = [], cards = r.cards || [];
    if (!r.reached && cards.length && !seen.some((x) => !cards.some((c) => c.ref === x)) && cards.every((c) => c.open)) why.push('aquí solo veo abiertas: abre sus apuestas resueltas');
    if (stopAll) return ended();
    if (r.error) why.push(r.error);
    if (r.none) why.push('no encuentro apuestas que leer');
    if (!r.reached && !r.ended && !r.stopped && !r.error && !r.none) why.push('no he llegado hasta el ' + dayOf(known.floor) + ', que es hasta donde hay que mirar');
    if (known.order === 'placed' && !openSeen && moved) why.push('no he visto todas las abiertas' + (openWhy ? ' (' + openWhy + ')' : ''));
    if (check) {
      return await compare(why);
    }
    const gone = !r.stopped && !r.error ? (known.overdue || []).filter((o) => !seen.some((x) => sameRef(x, o.id))) : [];
    const whole = !why.length || (why.length === 1 && known.order === 'placed' && !openSeen && moved);
    if (whole && !shut.length && !sum.failed) await apiAgain('/api/ext/history', { book: name, cards: [], done: true, open_seen: openSeen });
    const out = finalText(sum, why, gone);
    if (here && out.state !== 'bad') {                 // from now on it is read from here
      const mode = s.mode, old = srcs[name] || {};
      srcs[name] = { ...old, url: cleanUrl(tab.url), mode, at: Date.now(), off: !!old.off };
      await save();
    }
    return out;
  } catch (e) {
    if (check && all.length && !/tracker/.test(String(e && e.message))) {      // what it had seen already still counts
      const out = await compare([String((e && e.message) || e)]).catch(() => null);
      if (out) return out;
    }
    const text = '❌ ' + String((e && e.message) || e) + (check ? '. Sin comprobar.' : '. No la marco como leída.');
    if (!sum.read && !sum.failed) return { state: 'bad', text };
    return { state: 'bad', text: finalText(sum, []).text + ' ' + text, bets: sum.bets };
  } finally {
    reading = 0;
    if (keep) { if (!here) leftOpen[book] = tab.id; }
    else chrome.tabs.remove(tab.id).catch(() => {});
  }
}
const clock = (at = Date.now()) => new Date(at).toLocaleString('es-ES', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
const dayOf = (at) => at.slice(8, 10) + '/' + at.slice(5, 7);

// «Comprobar»: what is missing, in one line; the ones that can be saved in `put`
function checkText(cards, rows, notOpen, why, since) {
  const n = (s) => rows.filter((r) => r.state === s).length;
  const absent = n('absent'), stale = n('stale'), maybe = n('maybe'), trash = n('trash');
  const from = ' desde el ' + dayOf(since);
  const parts = [cards.length ? pl(cards.length, 'vista', 'vistas') + from : 'No hay apuestas' + from];
  let state = 'ok';
  const warn = (t) => { state = 'warn'; parts.push('⚠️ ' + t); };
  if (absent) warn(pl(absent, 'falta', 'faltan') + ' en el tracker');
  if (stale) warn(pl(stale, 'está pendiente en el tracker y ya se resolvió', 'están pendientes en el tracker y ya se resolvieron'));
  if (maybe) warn(pl(maybe, 'se parece', 'se parecen') + ' a una guardada sin referencia: ' + (maybe === 1 ? 'mírala' : 'míralas') + ' en la lista');
  if (notOpen.length) warn(pl(notOpen.length, 'no se abrió', 'no se abrieron') + ' y no sé si ' + (notOpen.length === 1 ? 'está' : 'están'));
  if (why.length) warn('No están todas miradas: ' + why.join('; '));
  if (cards.length && !absent) parts.splice(1, 0, why.length || notOpen.length ? 'de esas no falta ninguna' : 'no falta ninguna');
  if (trash) parts.push(trash + ' en la Papelera');
  const rank = { absent: 0, stale: 1, shut: 2, maybe: 3, trash: 4, have: 5 };
  const bets = cards.map((c, i) => ({ state: rows[i].state, what: headline(c) + (rows[i].like ? ' ↔ ' + rows[i].like : '') }))
    .concat(notOpen.map((t) => ({ state: 'shut', what: headline({ text: t }) }))).sort((a, b) => rank[a.state] - rank[b.state]);
  return { state, text: (state === 'ok' ? '✅ ' : '') + parts.join(' · ') + '.', bets, check: true,
    put: cards.filter((_, i) => rows[i].state === 'absent' || rows[i].state === 'stale') };
}

// «Buscar las que no sé leer»: which ones, and what is odd about each
async function review(name, cards, notOpen, why, since, set) {
  const rows = [], texts = cards.map((c) => c.text.slice(0, 8000));
  let ruled = true;
  for (let i = 0; i < texts.length; i += 200) {
    set('Mirando cómo se leen ' + pl(cards.length, 'apuesta', 'apuestas') + '…');
    const up = await apiAgain('/api/ext/odd', { book: name, cards: texts.slice(i, i + 200) })
      .catch((e) => { throw /404|not found/i.test(e.message) ? new Error('el tracker es de una versión anterior: actualízalo (Railway) y vuelve a probar') : e; });
    ruled = up.ruled;
    rows.push(...(up.results || []));
  }
  if (rows.length !== cards.length) throw new Error('el tracker no ha respondido apuesta por apuesta');
  const odd = cards.map((c, i) => ({ ...c, ...rows[i], odd: !!rows[i] })).filter((c) => c.odd);
  const kinds = {};
  for (const c of odd) (kinds[c.kind] = kinds[c.kind] || []).push(c);
  const order = Object.entries(kinds).sort((a, b) => b[1].length - a[1].length);
  const from = ' desde el ' + dayOf(since), parts = [cards.length ? pl(cards.length, 'vista', 'vistas') + from : 'No hay apuestas' + from];
  if (cards.length && !ruled) parts.push('⚠️ aún no hay reglas para esta casa: las lee la IA');
  else if (odd.length) parts.push('⚠️ ' + pl(odd.length, 'no la entienden las reglas', 'no las entienden las reglas') + ': la' + (odd.length === 1 ? '' : 's') + ' lee la IA');
  else if (cards.length) parts.push('las reglas las leen todas');
  const count = order.filter(([k]) => k !== 'sin reglas').map(([k, l]) => k + ' ' + l.length).join(', ');
  if (count) parts.push(count);
  if (notOpen.length) parts.push('⚠️ ' + pl(notOpen.length, 'no se abrió', 'no se abrieron'));
  if (why.length) parts.push('⚠️ No están todas miradas: ' + why.join('; '));
  const ok = !odd.length && !notOpen.length && !why.length;
  return { state: ok ? 'ok' : 'warn', text: (ok ? '✅ ' : '') + parts.join(' · ') + '.', check: true, book: name, odd, seen: cards.length, ruled,
    bets: order.flatMap(([k, l]) => l.map((c) => ({ state: 'odd', say: k, what: (c.detail ? c.detail + ' → ' : '') + headline(c) })))
      .concat(notOpen.map((t) => ({ state: 'shut', what: headline({ text: t }) }))) };
}
// An example or two of each kind, to paste in the chat: without the bets' numbers.
const EXAMPLES = 2, EXAMPLES_NEW = 12;                 // (a casa without rules: more of them, to write its own)
function oddText() {
  const out = ['=== BetTracker · apuestas que las reglas no saben leer ==='];
  for (const [b, r] of Object.entries(results)) {
    if (!r || !r.odd || !r.odd.length) continue;
    out.push('', '## ' + (r.book || b) + ': ' + r.odd.length + ' de ' + r.seen + (r.ruled ? '' : ' (casa sin reglas)'));
    const groups = new Map();
    for (const c of r.odd) { const k = c.kind + (c.detail ? ': ' + c.detail : ''); groups.set(k, (groups.get(k) || []).concat(c)); }
    for (const [k, l] of [...groups].sort((x, y) => y[1].length - x[1].length)) {
      out.push('', '# ' + k + ' (' + l.length + ')');
      for (const c of l.slice(0, k === 'sin reglas' ? EXAMPLES_NEW : EXAMPLES)) out.push('---', noNumber(c).slice(0, 3000));
    }
  }
  return out.join('\n') + '\n=== fin ===\n';
}
function noNumber(c) {
  const zero = (x) => x.replace(/\d/g, '0');
  const t = c.ref ? c.text.split(c.ref).join(zero(c.ref)) : c.text;
  return t.replace(/\b[A-Z]\/\d{6,}\/\d+\b|\b\d{9,}\b/g, zero);
}
$('oddCopy').addEventListener('click', async () => {
  const text = oddText();
  try { await navigator.clipboard.writeText(text); $('oddCopy').textContent = '✓ Copiado: pégalo en el chat'; }
  catch (_) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    a.download = 'apuestas_sin_leer.txt';
    a.click();
    $('oddCopy').textContent = '✓ Descargado: súbelo al chat';
  }
  setTimeout(() => { $('oddCopy').textContent = '📋 Copiar para Claude'; }, 4000);
});

// what the reading left, in one line
function finalText(sum, why, gone = []) {
  const parts = [];
  if (sum.read) parts.push(pl(sum.read, 'leída', 'leídas'));
  if (sum.new) parts.push(pl(sum.new, 'nueva', 'nuevas'));
  if (sum.updated) parts.push(pl(sum.updated, 'resuelta', 'resueltas'));
  if (sum.dups) parts.push(pl(sum.dups, 'ya estaba', 'ya estaban'));
  if (sum.trashed) parts.push(sum.trashed + ' en la Papelera, sin volver a meter');
  let text = parts.length ? parts.join(' · ') + '.' : 'Nada nuevo desde la última vez.', state = 'ok';
  const warn = (t) => { state = 'warn'; text += ' ⚠️ ' + t; };
  if (sum.unread) warn(sum.unread + ' sin leer, en «Por guardar».');
  if (sum.shut) warn(pl(sum.shut, 'no se abrió', 'no se abrieron') + ': vuelve a pulsar.');
  if (sum.failed) warn(pl(sum.failed, 'no se guardó', 'no se guardaron') + (sum.error ? ' (' + sum.error + ')' : '') + ': vuelve a pulsar.');
  if (why.length) warn('Puede faltar alguna: ' + why.join('; ') + '.');
  if (gone.length) warn(pl(gone.length, 'pendiente que ya debería estar resuelta no sale', 'pendientes que ya deberían estar resueltas no salen') + ' en la casa: ' + gone.slice(0, 5).map((g) => g.label || g.id).join(', ') + (gone.length > 5 ? '…' : '') + '.');
  if (sum.ask.size) text += ' Falta saber cómo es el hándicap de ' + [...sum.ask].join(', ') + ': /handicap en el bot.';
  const bets = sum.bets.concat(gone.map((g) => ({ state: 'missing', what: (g.id || '') + ' · ' + (g.label || '') })));
  const rank = { failed: 0, shut: 1, missing: 2, unread: 3, new: 4, updated: 5, trash: 6, dup: 7 };
  bets.sort((a, b) => rank[a.state] - rank[b.state]);
  return { state, text: (state === 'ok' ? '✅ ' : '') + text, bets, fresh: sum.new };
}

// `only`: one casa; `days`: read again that far back; `here`: { tab, mode, book }
// `back`: the tab to return to
async function runAll({ only = '', days = 0, here = null, check = '', odd = false, back = 0 } = {}) {
  if (running) return;
  await load();
  if (here && !srcs[here.book]) {
    srcs[here.book] = { url: here.url, mode: here.mode, at: Date.now(), off: !!odd };
    if (odd) await save();                             // in the list to see how it went, but not read with the others
  }
  const list = here ? [here.book] : only ? [only] : Object.keys(srcs).filter((b) => !srcs[b].off).sort((a, b) => a.localeCompare(b));
  if (!list.length || !srcs[list[0]]) return;
  running = true;
  stopAll = false;
  tally = 0;
  touched.clear();
  clearTimeout(hiding);
  if (!only && !here) results = {};
  $('sum').textContent = (odd ? 'Mirando ' : check ? 'Comprobando ' : 'Leyendo ') + pl(list.length, 'casa', 'casas') + '…';
  render();
  const me = await chrome.tabs.getCurrent();
  const verb = odd ? 'Mirando ' : check ? 'Comprobando ' : 'Leyendo ';
  now = { tab: me.id, n: list.length };
  const report = (body) => { if (!check) api('/api/ext/read-report', body).catch(() => {}); };   // the web shows how the readings went
  report({ running: true, casas: list.map((b) => ({ book: b, state: 'wait', text: 'En cola' })) });
  for (const [i, book] of list.entries()) {
    if (!stopAll) tell({ show: true, on: true, i: i + 1, book, title: verb + book, text: 'Abriendo su página…', detail: '', added: tally }, false);
    if (stopAll) { results[book] = { state: 'warn', text: check ? 'Parado: sin mirar.' : 'Parado: sin leer.' }; continue; }
    try { results[book] = await readOne(book, here ? { ...srcs[book], mode: here.mode } : srcs[book], me, { here: here ? here.tab : 0, days, check, odd }); }
    catch (e) { results[book] = { state: 'bad', text: '❌ ' + String((e && e.message) || e) + '. No la marco como leída.' }; }
    tally += results[book].fresh || 0;
    results[book].when = clock();
    render();
    report({ running: true, casas: list.map((b) => ({ book: b, ...brief(results[b]) })) });
  }
  running = false;
  await chrome.storage.local.set({ histLast: Object.fromEntries(Object.entries(results).map(([b, r]) => [b, r.kept || { ...brief(r), at: Date.now() }])) });
  if (!here) await chrome.tabs.update(back || me.id, { active: true }).catch(() => {});   // (closed)
  const vals = list.map((b) => results[b]);
  const bad = vals.filter((r) => r && r.state !== 'ok').length;
  const strange = vals.reduce((n, r) => n + ((r && r.odd) || []).length, 0);
  if (odd) $('sum').textContent = strange ? '⚠️ ' + pl(strange, 'apuesta', 'apuestas') + ' que no sé leer.' : bad ? '⚠️ No he podido mirarlas todas.' : '✅ Las sé leer todas.';
  else $('sum').textContent = bad ? '⚠️ ' + pl(bad, 'casa necesita', 'casas necesitan') + ' que la mires.' : check ? '✅ No falta ninguna.' : '✅ Todas al día.';
  render();
  const off = list.filter((b) => (results[b] || {}).state !== 'ok'), one = list.length === 1;
  finish({ state: off.length ? 'warn' : 'ok', title: one ? list[0] : $('sum').textContent, undo: one && touched.size === 1 ? [...touched][0] : '',
    lines: (one ? list : off.slice(0, 4)).map((b) => ({ book: one ? '' : b, state: results[b].state, text: results[b].text }))
      .concat(one || check ? [] : [{ text: tally ? pl(tally, 'apuesta nueva', 'apuestas nuevas') + '.' : 'Ninguna apuesta nueva.' }]) });
  report({ running: false, casas: list.map((b) => ({ book: b, ...brief(results[b]) })) });
}
$('go').addEventListener('click', () => runAll());

// «Comprobar»: down to the date beside the button
function startCheck(only = '', odd = false) {
  const day = $('checkTo').value;
  if (!/^20\d\d-\d\d-\d\d$/.test(day)) { $('sum').textContent = 'Pon hasta qué fecha.'; $('checkTo').focus(); return; }
  runAll({ only, check: day, odd });
}
$('check').addEventListener('click', () => startCheck());
$('odd').addEventListener('click', () => startCheck('', true));
$('checkTo').addEventListener('change', () => { chrome.storage.local.set({ checkTo: $('checkTo').value }); render(); });
// the last one used; else the date the readings are limited to; else a month
chrome.storage.local.get({ checkTo: '', histSince: '' }, (o) => {
  $('checkTo').value = o.checkTo || o.histSince || new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10);
  render();
});
// The ones a check found missing, saved from what was read then
async function putMissing(book) {
  const r = results[book];
  if (running || !r || !r.put || !r.put.length) return;
  running = true;
  stopAll = false;
  const name = r.book || book, run = crypto.randomUUID(), cards = r.put, left = [];
  const sum = { read: 0, new: 0, updated: 0, dups: 0, trashed: 0, unread: 0, failed: 0, shut: 0, bets: [], ask: new Set() };
  for (let i = 0; i < cards.length; i += BATCH) {
    const part = cards.slice(i, i + BATCH);
    results[book] = { state: 'run', text: '📤 Guardando ' + (i + part.length) + ' de ' + cards.length + '…' };
    render();
    try {
      if (stopAll) throw new Error('la has parado');
      const up = await apiAgain('/api/ext/history', { book: name, run, cards: part.map(({ ref, text, open }) => ({ ref, text, open })) });
      if (up.undo) { undos[name] = { run, mark: null }; await chrome.storage.local.set({ histUndo: undos }); }
      if (!Array.isArray(up.results) || up.results.length !== part.length) throw new Error('el tracker no ha respondido apuesta por apuesta');
      sum.read += part.length;
      for (const k of ['new', 'updated', 'dups', 'trashed', 'unread', 'failed']) sum[k] += up[k] || 0;
      (up.ask_hcap || []).forEach((x) => sum.ask.add(x));
      sum.bets.push(...up.results.map((x, k) => ({ state: x.state, what: headline(part[k]) })));
      left.push(...part.filter((_, k) => up.results[k].state === 'failed'));
    } catch (e) {
      const rest = cards.slice(i);
      sum.failed += rest.length;
      sum.error = String((e && e.message) || e);
      sum.bets.push(...rest.map((c) => ({ state: 'failed', what: headline(c) })));
      left.push(...rest);
      break;
    }
  }
  results[book] = { ...finalText(sum, []), put: left, book: name };
  running = false;
  $('sum').textContent = left.length ? '⚠️ No se han guardado todas.' : '✅ Guardadas.';
  render();
}
function halt() {
  if (!running) return;
  stopAll = true;
  tell({ detail: 'Parando…' }, false);
  $('sum').textContent = 'Parando…';
  if (reading) chrome.scripting.executeScript({ target: { tabId: reading, allFrames: true }, func: () => window.__betTracker && window.__betTracker.stop && window.__betTracker.stop() }).catch(() => {});
}
$('stop').addEventListener('click', halt);

// Takes back everything the last reading of a casa saved; the next one reads it again.
async function undoLast(book) {
  const u = undos[book];
  if (running || !u) return { text: 'No hay ninguna lectura que deshacer.' };
  running = true;
  results[book] = { state: 'run', text: 'Deshaciendo…' };
  render();
  try {
    const r = await api('/api/ext/undo', { book, run: u.run });
    if (u.mark && u.mark.key) {
      if (u.mark.old) await chrome.storage.local.set({ [u.mark.key]: u.mark.old });
      else await chrome.storage.local.remove(u.mark.key);
    }
    delete undos[book];
    await chrome.storage.local.set({ histUndo: undos });
    results[book] = { state: 'ok', text: '↩️ Deshecha la última lectura (' + r.what + ').' };
  } catch (e) { results[book] = { state: 'bad', text: '❌ No se ha podido deshacer: ' + String((e && e.message) || e) + '.' }; }
  running = false;
  render();
  if (now && now.show) finish({ title: book, state: results[book].state, undo: '', lines: [{ state: results[book].state, text: results[book].text }] });
  return { text: results[book].text };
}
chrome.runtime.onMessage.addListener((msg, from, reply) => {
  if (msg && msg.type === 'leerStop') halt();           // from the box or the menu
  if (msg && msg.type === 'nowClose') tell({ show: false }, false);
  if (msg && msg.type === 'leerSay' && running && from.tab && from.tab.id === reading) {
    const r = results[now.book];
    if (r && r.state === 'run') { r.detail = String(msg.text || '').slice(0, 300); render(); tell({ detail: r.detail }); }
  }
  if (msg && msg.type === 'leerUndo') { undoLast(msg.book).then(reply); return true; }
  if (msg && msg.type === 'leerGo') { if (msg.tab) readHere(+msg.tab, msg.odd); else runAll({ only: msg.book || '', back: +msg.back || 0 }); }
});

// which casa a tab shows, and how it is read
async function hereOf(id) {
  const t = await chrome.tabs.get(id);
  const info = await inPage(id, await betFrame(id), () => window.__betTracker.info());
  if (!info || !info.book) throw new Error('no sé qué casa es');
  const host = new URL(t.url).hostname;
  const mode = (MODE_BY_HOST.find(([re]) => re.test(host)) || [null, (srcs[info.book] || {}).mode || 'run'])[1];
  return { tab: id, book: info.book, mode, url: cleanUrl(t.url) };
}
// «Leer esta página» in the popup: the page you are on
async function readHere(id, odd = '') {
  if (running) return;
  if (odd) $('checkTo').value = odd;
  try { await load(); await runAll({ here: await hereOf(id), check: odd || '', odd: !!odd }); }
  catch (e) { $('sum').textContent = '❌ ' + String((e && e.message) || e); }
}

// ---- a casa's page open in another tab: added as it is
async function listTabs() {
  const tabs = (await chrome.tabs.query({})).filter((t) => /^https:\/\//.test(t.url || '') && !/oddshub\.io|telegram\.org|up\.railway\.app/.test(t.url));
  $('tabs').innerHTML = '<option value="">Añadir una casa de una pestaña abierta…</option>'
    + tabs.map((t) => `<option value="${t.id}">${esc((t.title || '').slice(0, 60))} · ${esc(new URL(t.url).hostname.replace(/^www\./, ''))}</option>`).join('');
}
$('tabs').addEventListener('focus', listTabs);
$('addTab').addEventListener('click', async () => {
  const id = +$('tabs').value;
  if (!id) return;
  try {
    const h = await hereOf(id);
    srcs[h.book] = { ...srcs[h.book], url: h.url, mode: h.mode, at: Date.now(), off: false };
    await save();
    render();
  } catch (e) {
    $('sum').textContent = '❌ No he podido añadirla: ' + String((e && e.message) || e);
  }
});

bindSince($('since'));
load().then(async () => {
  // opened anew: how each casa's last reading ended
  const { histLast } = await chrome.storage.local.get({ histLast: {} });
  for (const [b, r] of Object.entries(histLast)) results[b] = { state: r.state, kept: r, when: clock(r.at), text: r.text };
  render();
  const q = new URLSearchParams(location.search);
  if (!q.get('tab') && !q.get('book') && q.get('auto') !== '1') return;
  history.replaceState(null, '', 'leer.html');          // a reload doesn't read again
  if (q.get('tab')) readHere(+q.get('tab'), /^20\d\d-\d\d-\d\d$/.test(q.get('odd') || '') ? q.get('odd') : ''); else runAll({ only: srcs[q.get('book')] ? q.get('book') : '', back: +q.get('back') || 0 });
});
listTabs();
