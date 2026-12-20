// «📥 Leer apuestas»: each casa's «Mis apuestas» page (the one where you copied
// its history by hand) is opened in turn, historial.js reads the new and newly
// settled bets the way that casa is read («Copiar apuestas nuevas»), and they go
// to the tracker. Where to stop: the bets copied before in this browser and the
// tickets the tracker already has. A casa is only marked as read when its
// reading was whole (down to the bets read before, or the end of its list) and
// the tracker read every bet: otherwise it is read again next time.
// It never logs in nor types anything in a casa: a casa with its session closed
// is left open for you and skipped.
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const MODES = { run: 'abre cada apuesta', pages: 'pasa páginas', openPages: 'abre las apuestas y pasa páginas', flat: 'lee la lista' };
// how a casa is read when you add its page from a tab (the popup's own choice)
const MODE_BY_HOST = [[/winamax\./, 'pages'], [/pokerstars\./, 'openPages'], [/versus\./, 'flat']];
const BET_FRAMES = '.c-tickets-betscontainer-content-card[data-pin], [data-testid^="ta-BetView-"]';
const READ_MS = 16 * 60e3;

let srcs = {}, results = {}, running = false, stopAll = false;
const leftOpen = {};                                   // casa -> the tab left open for you last time (used again)

async function api(path, body) {
  const { botCode } = await chrome.storage.local.get({ botCode: '' });
  if (!String(botCode).includes('#')) throw new Error('falta el código del bot (⚙️ Configuración → BetTracker)');
  const [url, token] = botCode.split('#');
  const res = await fetch(url.replace(/\/$/, '') + path, {
    method: 'POST', headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
  });
  let j = null;
  try { j = await res.json(); } catch (_) { /* none */ }
  if (!res.ok) throw new Error((j && j.detail) || 'el tracker respondió ' + res.status);
  return j || {};
}

function render() {
  const books = Object.keys(srcs).sort((a, b) => a.localeCompare(b));
  $('list').innerHTML = books.length ? books.map((b) => {
    const s = srcs[b], r = results[b];
    let where = s.url;
    try { const u = new URL(s.url); where = u.hostname.replace(/^www\./, '') + u.pathname + u.hash; } catch (_) { /* as is */ }
    return `<div class="casa"><input type="checkbox" data-on="${esc(b)}" ${s.off ? '' : 'checked'} ${running ? 'disabled' : ''}>
      <div><b>${esc(b)}</b> <span class="where">· ${esc(where)} · ${esc(MODES[s.mode] || s.mode)}</span>
        ${running ? '' : `<button class="link" data-forget="${esc(b)}" type="button">olvidar</button>`}</div>
      ${r ? `<div class="st ${r.state}">${esc(r.text)}</div>` : ''}</div>`;
  }).join('') : '<div class="empty">Todavía ninguna. Copia una vez a mano cada casa (o añade su página abajo) y saldrá aquí.</div>';
  $('go').disabled = running || !books.some((b) => !srcs[b].off);
  $('stop').hidden = !running;
}
async function load() {
  srcs = (await chrome.storage.local.get({ histSrc: {} })).histSrc || {};
  render();
}
async function save() { await chrome.storage.local.set({ histSrc: srcs }); }

$('list').addEventListener('change', async (e) => {
  const b = e.target.dataset.on;
  if (!b || !srcs[b]) return;
  srcs[b].off = !e.target.checked;
  await save();
  render();
});
$('list').addEventListener('click', async (e) => {
  const b = e.target.dataset.forget;
  if (!b) return;
  delete srcs[b];
  delete results[b];
  await save();
  render();
});
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.histSrc && !running) load(); });

// ---- in the casa's tab ----
async function betFrame(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true }, func: (sel) => document.querySelectorAll(sel).length, args: [BET_FRAMES],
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
async function loaded(tabId, ms) {
  for (const t0 = Date.now(); Date.now() - t0 < ms;) {
    const t = await chrome.tabs.get(tabId);
    if (t.status === 'complete') return true;
    await sleep(500);
  }
  return false;
}
const withTimeout = (p, ms) => Promise.race([p, sleep(ms).then(() => { throw new Error('tardaba demasiado'); })]);
const pl = (n, one, many) => n + ' ' + (n === 1 ? one : many);

async function readOne(book, s, me) {
  const set = (text) => { results[book] = { state: 'run', text }; render(); };
  set('Abriendo su página…');
  let tab = null;
  if (leftOpen[book]) tab = await chrome.tabs.update(leftOpen[book], { url: s.url, active: true }).catch(() => null);
  delete leftOpen[book];
  if (!tab) tab = await chrome.tabs.create({ url: s.url, active: true, windowId: me.windowId, index: me.index + 1 });
  await sleep(300);
  let keep = false;
  try {
    await loaded(tab.id, 45e3);
    await chrome.runtime.sendMessage({ type: 'armTrusted', tabId: tab.id });
    set('Esperando a que salgan sus apuestas…');
    let frame = 0, n = 0;
    for (const t0 = Date.now(); Date.now() - t0 < 40e3 && !stopAll;) {
      await sleep(2000);
      frame = await betFrame(tab.id);
      n = await inPage(tab.id, frame, (m) => window.__betTracker.probe(m), [s.mode]).catch(() => 0);
      if (n > 0) break;
    }
    if (stopAll) return { state: 'warn', text: 'Parado antes de leerla.' };
    if (!n) {
      keep = true;
      return (await loginShown(tab.id))
        ? { state: 'bad', text: '🔒 Sesión cerrada: te dejo su pestaña abierta. Entra tú y vuelve a pulsar «Leer apuestas».' }
        : { state: 'bad', text: '⚠️ No veo apuestas en su página (te la dejo abierta). Si ha cambiado, cópiala una vez a mano y me acuerdo de la nueva.' };
    }
    const info = await inPage(tab.id, frame, () => window.__betTracker.info());
    const name = (info && info.book) || book;
    set('Pidiendo al tracker las que ya tiene…');
    const known = (await api('/api/ext/known', { book: name })).tickets || [];
    set('Leyendo las nuevas…');
    const r = await withTimeout(inPage(tab.id, frame, (m, k) => window.__betTracker.auto(m, { known: k }), [s.mode, known]), READ_MS);
    if (!r) throw new Error('la página se recargó mientras leía');
    if (r.none) { keep = true; return { state: 'bad', text: '⚠️ No encuentro apuestas que leer (te la dejo abierta).' }; }
    if (r.error && !r.n) throw new Error(r.error);
    set(r.n ? 'Subiendo ' + pl(r.n, 'apuesta', 'apuestas') + ' al tracker…' : 'Nada nuevo: lo apunto en el tracker…');
    // whole: down to the bets read before (or the end of the list), none left closed
    const whole = !r.stopped && !r.error && (r.reached || r.ended || r.first) && !(r.opened < r.n && s.mode !== 'pages');
    const up = await api('/api/ext/history', { book: name, text: r.text || '', whole });
    const allRead = !up.failed;
    if (whole && allRead) await inPage(tab.id, frame, () => window.__betTracker.commit()).catch(() => {});
    const parts = [];
    if (up.new) parts.push(pl(up.new, 'nueva', 'nuevas'));
    if (up.updated) parts.push(pl(up.updated, 'resuelta', 'resueltas'));
    if (up.dups) parts.push(pl(up.dups, 'ya estaba', 'ya estaban'));
    let text = r.n ? '✅ ' + (parts.join(' · ') || pl(r.n, 'leída', 'leídas')) : '✅ Nada nuevo desde la última vez.';
    let state = 'ok';
    if (r.first) text += ' Era la primera vez: he leído las más recientes; si había más antiguas sin subir, cópialas una vez a mano.';
    if (!allRead) { state = 'warn'; text += ' ⚠️ ' + pl(up.failed, 'no se pudo leer', 'no se pudieron leer') + ': la próxima vez la vuelvo a leer.'; }
    if (!whole) {
      state = 'warn';
      text += ' ⚠️ No he llegado a las que ya tenías' + (r.error ? ' (' + r.error + ')' : '')
        + ': puede haber más abajo. No la marco como leída; revísala a mano.';
    }
    if ((up.ask_hcap || []).length) text += ' Falta saber cómo es el hándicap de ' + up.ask_hcap.join(', ') + ': /handicap en el bot.';
    return { state, text };
  } finally {
    if (keep) leftOpen[book] = tab.id;
    else chrome.tabs.remove(tab.id).catch(() => {});
  }
}

async function runAll() {
  if (running) return;
  await load();
  const list = Object.keys(srcs).filter((b) => !srcs[b].off).sort((a, b) => a.localeCompare(b));
  if (!list.length) return;
  running = true;
  stopAll = false;
  results = {};
  $('sum').textContent = 'Leyendo ' + pl(list.length, 'casa', 'casas') + '…';
  render();
  const me = await chrome.tabs.getCurrent();
  api('/api/ext/read-report', { running: true, casas: list.map((b) => ({ book: b, state: 'wait', text: 'En cola' })) }).catch(() => {});
  for (const book of list) {
    if (stopAll) { results[book] = { state: 'warn', text: 'Parado: sin leer.' }; continue; }
    try { results[book] = await readOne(book, srcs[book], me); }
    catch (e) { results[book] = { state: 'bad', text: '❌ ' + String((e && e.message) || e) + '. No la marco como leída.' }; }
    render();
    api('/api/ext/read-report', { running: true, casas: list.map((b) => ({ book: b, ...(results[b] || { state: 'wait', text: 'En cola' }) })) }).catch(() => {});
  }
  running = false;
  try { await chrome.tabs.update(me.id, { active: true }); } catch (_) { /* closed */ }
  const vals = list.map((b) => results[b]);
  const bad = vals.filter((r) => r && r.state !== 'ok').length;
  $('sum').textContent = bad ? '⚠️ ' + pl(bad, 'casa necesita', 'casas necesitan') + ' que la mires.' : '✅ Todas al día.';
  render();
  api('/api/ext/read-report', { running: false, casas: list.map((b) => ({ book: b, ...results[b] })) }).catch(() => {});
}
$('go').addEventListener('click', runAll);
$('stop').addEventListener('click', () => { stopAll = true; $('sum').textContent = 'Parando después de esta casa…'; });
chrome.runtime.onMessage.addListener((msg) => { if (msg && msg.type === 'leerGo') runAll(); });

// ---- a casa's page open in another tab: added as it is
async function listTabs() {
  const tabs = (await chrome.tabs.query({})).filter((t) => /^https:\/\//.test(t.url || '') && !/oddshub\.io|telegram\.org|up\.railway\.app/.test(t.url));
  $('tabs').innerHTML = '<option value="">Añadir la página de «Mis apuestas» abierta en otra pestaña…</option>'
    + tabs.map((t) => `<option value="${t.id}">${esc((t.title || '').slice(0, 60))} · ${esc(new URL(t.url).hostname.replace(/^www\./, ''))}</option>`).join('');
}
$('tabs').addEventListener('focus', listTabs);
$('addTab').addEventListener('click', async () => {
  const id = +$('tabs').value;
  if (!id) return;
  try {
    const t = await chrome.tabs.get(id);
    const frame = await betFrame(id);
    const info = await inPage(id, frame, () => window.__betTracker.info());
    if (!info || !info.book) throw new Error('no sé qué casa es');
    const host = new URL(t.url).hostname;
    const mode = (MODE_BY_HOST.find(([re]) => re.test(host)) || [null, 'run'])[1];
    // the same as a copy made there (background.js keeps the address)
    srcs[info.book] = { url: t.url, mode, at: Date.now(), off: false };
    const u = new URL(t.url);
    for (const [k, v] of [...u.searchParams]) if (/tok|sess|auth|key|sig|code|jwt|pass|ticket/i.test(k) || v.length > 40) u.searchParams.delete(k);
    srcs[info.book].url = u.toString();
    await save();
    render();
  } catch (e) {
    $('sum').textContent = '❌ No he podido añadirla: ' + String((e && e.message) || e);
  }
});

load().then(() => {
  if (new URLSearchParams(location.search).get('auto') !== '1') return;
  history.replaceState(null, '', 'leer.html');          // a reload doesn't read again
  runAll();
});
listTabs();
