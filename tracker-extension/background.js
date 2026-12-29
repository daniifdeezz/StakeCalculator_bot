// Tracker: real clicks for historial.js, where each casa's bets are read, and
// «Leer apuestas» pressed in the web.
importScripts('ahora.js');

// ---- Copiar historial (historial.js, from BetTracker): real mouse clicks for
// sites that ignore clicks made by scripts. The page script sends viewport
// coordinates and this clicks there through the browser's debugger (the
// browser shows a "being debugged" bar while it's attached, only during a
// copy the user started from the popup).
const debugged = new Set();
// A copy running inside a frame (Luckia's history) sends the frame's own
// coordinates: the click goes where that frame is on the page.
async function frameOffset(tabId, sender) {
  if (!sender.frameId) return { dx: 0, dy: 0 };
  try {
    const [res] = await chrome.scripting.executeScript({
      target: { tabId, frameIds: [0] },
      func: (url) => {
        const want = new URL(url);
        const frames = [...document.querySelectorAll('iframe')].map((f) => {
          let u = null;
          try { u = new URL(f.src, location.href); } catch (_) { /* none */ }
          const r = f.getBoundingClientRect();
          const cs = getComputedStyle(f);
          return { u, area: r.width * r.height, dx: r.left + (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.paddingLeft) || 0),
            dy: r.top + (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.paddingTop) || 0) };
        }).filter((f) => f.u && f.u.origin === want.origin && f.area > 0);
        const best = frames.find((f) => f.u.pathname === want.pathname) || frames.sort((a, b) => b.area - a.area)[0];
        return best ? { dx: best.dx, dy: best.dy } : null;
      },
      args: [sender.url || ''],
    });
    if (res && res.result) return res.result;
  } catch (_) { /* below */ }
  return { dx: 0, dy: 0 };
}
async function outerEnd(tabId, sender, y) {      // y: where the list ends in the frame, which may be taller than it
  if (!sender.frameId) return false;
  const res = await chrome.scripting.executeScript({
    target: { tabId, allFrames: true },
    func: async (url, y) => {
      const origin = new URL(url).origin, size = (f) => { const r = f.getBoundingClientRect(); return r.width * r.height; };
      const mine = [...document.querySelectorAll('iframe')].filter((f) => size(f) > 0)
        .map((f) => { let same = false; try { same = new URL(f.src, location.href).origin === origin; } catch (_) { /* none */ } return { f, same, s: size(f) }; })
        .sort((a, b) => b.same - a.same || b.s - a.s)[0];
      if (!mine) return false;
      mine.f.scrollIntoView({ block: 'start', behavior: 'instant' });
      await new Promise((ok) => setTimeout(ok, 500));   // the list has to notice that its end went out of sight
      if (y > 0) {
        const was = mine.f.style.scrollMarginTop;
        mine.f.style.scrollMarginTop = Math.round(innerHeight * 0.6 - y) + 'px';
        mine.f.scrollIntoView({ block: 'start', behavior: 'instant' });
        mine.f.style.scrollMarginTop = was;
        await new Promise((ok) => setTimeout(ok, 500));
      }
      mine.f.scrollIntoView({ block: 'end', behavior: 'instant' });
      return true;
    },
    args: [sender.url || '', y || 0],
  });
  return res.some((r) => r.result);
}
const veil = (tabId, v) => chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, args: [v],
  func: (v) => { const b = document.querySelector('[data-bt-now]'); if (b) b.style.visibility = v; } }).catch(() => {});
chrome.debugger.onDetach.addListener((src) => debugged.delete(src.tabId));
chrome.tabs.onRemoved.addListener((tabId) => {
  debugged.delete(tabId);
  chrome.storage.session.remove('armed_' + tabId).catch(() => {});
  // the page that was reading, closed halfway
  chrome.storage.session.get('now').then(({ now }) => {
    if (!now || now.tab !== tabId) return;
    chrome.storage.session.remove('now');
    drawNowAll(null);
  });
});
// Real clicks only in a tab where you started a copy from the popup: it arms
// that tab for ARM_MS, and every click made since keeps it armed (a long copy,
// or one continued from the panel in the page). A content script can't arm a
// tab, so a mistake in bookie.js or banners.js can never click on a casa.
const ARM_MS = 15 * 60 * 1000;
const armKey = (tabId) => 'armed_' + tabId;
async function arm(tabId) {
  await chrome.storage.session.set({ [armKey(tabId)]: Date.now() + ARM_MS });
}
async function isArmed(tabId) {
  const v = (await chrome.storage.session.get(armKey(tabId)))[armKey(tabId)];
  return !!v && v > Date.now();
}
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  // from the popup only (an extension page: no tab of its own), or «📥 Leer apuestas» (leer.html)
  if (msg && msg.type === 'armTrusted' && sender.id === chrome.runtime.id && msg.tabId
      && (!sender.tab || String(sender.url || '').startsWith(chrome.runtime.getURL('leer.html')))) {
    arm(msg.tabId).then(() => reply({ ok: true }), (e) => reply({ ok: false, error: String(e) }));
    return true;
  }
  const tabId = sender.tab && sender.tab.id;
  if (!msg || !tabId) return;
  if (msg.type === 'histDone') { rememberHistory(sender.tab, msg); return; }
  if (msg.trustedDone) {
    // Always: if Chrome restarted this worker during the copy, the list of
    // attached tabs is empty but the "being debugged" bar is still there.
    chrome.debugger.detach({ tabId }).catch(() => {});
    debugged.delete(tabId);
    return;
  }
  if (msg.outerEnd) {                              // a list in a frame: the page around it, down to where the frame ends
    outerEnd(tabId, sender, +msg.outerEnd).then((ok) => reply({ ok }), (e) => reply({ ok: false, error: String((e && e.message) || e) }));
    return true;
  }
  if (!msg.trustedClick && !msg.trustedWheel) return;
  (async () => {
    try {
      if (!(await isArmed(tabId))) {
        reply({ ok: false, error: 'Copia no iniciada desde la extensión: vuelve a pulsar el botón en el popup' });
        return;
      }
      await arm(tabId);                           // still copying: keep it armed
      if (!debugged.has(tabId)) {
        try { await chrome.debugger.attach({ tabId }, '1.3'); } catch (e) {
          // still attached from before this worker restarted: use it
          if (!/already attached/i.test(String((e && e.message) || e))) throw e;
        }
        debugged.add(tabId);
      }
      const pt = msg.trustedClick || msg.trustedWheel;
      const { dx, dy } = await frameOffset(tabId, sender);
      let x = pt.x + dx, y = pt.y + dy;
      if (msg.trustedWheel) {                     // over what is seen of the list, wherever its card is
        const [v] = await chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, func: () => [innerWidth, innerHeight] });
        const [w, h] = (v && v.result) || [800, 600];
        x = Math.min(Math.max(x, 20), w - 40); y = Math.min(Math.max(y, h * 0.3), h * 0.7);
      }
      const send = (type, extra) => chrome.debugger.sendCommand({ tabId }, 'Input.dispatchMouseEvent',
        Object.assign({ type, x, y }, extra));
      // (a list in a frame can't see the box drawn on the page around it)
      if (sender.frameId) await veil(tabId, 'hidden');
      await send('mouseMoved', {});
      if (msg.trustedWheel) {                     // a real mouse-wheel turn (lists that load more on scrolling)
        await send('mouseWheel', { deltaX: 0, deltaY: msg.trustedWheel.dy || 600 });
      } else {
        await send('mousePressed', { button: 'left', clickCount: 1 });
        await send('mouseReleased', { button: 'left', clickCount: 1 });
      }
      if (sender.frameId) await veil(tabId, '');
      reply({ ok: true });
    } catch (e) {
      reply({ ok: false, error: String((e && e.message) || e) });
    }
  })();
  return true;            // reply asynchronously
});

// ---- «📥 Leer apuestas»: where each casa's bets are read. A copy you made
// (Copiar / Descargar in the page's panel) says which page it was and how it
// was read; that page is opened again to read the new ones. The address is
// kept only here in the browser, without anything in it like a token.
async function rememberHistory(tab, msg) {
  const book = String(msg.book || '').slice(0, 40);
  if (!book || !/^https:\/\//.test(tab.url || '')) return;
  let url = tab.url;
  try {
    const u = new URL(tab.url);
    for (const [k, v] of [...u.searchParams]) if (/tok|sess|auth|key|sig|code|jwt|pass|ticket/i.test(k) || v.length > 40) u.searchParams.delete(k);
    url = u.toString();
  } catch (_) { return; }
  const { histSrc = {} } = await chrome.storage.local.get('histSrc');
  const old = histSrc[book] || {};
  histSrc[book] = { ...old, url, mode: String(msg.mode || old.mode || 'run'), at: Date.now(), off: !!old.off };
  await chrome.storage.local.set({ histSrc });
}
// the reading page, once (pressed in the web)
// or `tab`: only the casa in that tab, where it is (the menu's «Leer esta página»)
// The page that reads, if it is open. (Not by its tab's address: some versions of Chrome,
// the 153 among them, don't tell an extension that of its own pages.)
async function leerTab() {
  const url = chrome.runtime.getURL('leer.html');
  const c = (await chrome.runtime.getContexts({ contextTypes: ['TAB'] })).find((x) => (x.documentUrl || '').split(/[?#]/)[0] === url);
  return c ? { id: c.tabId, windowId: c.windowId } : null;
}
// or from the menu: `book`, one casa, or `all`; and `back`, the tab to return to
async function openLeer({ tab = 0, odd = '', book = '', all = false, back = 0 } = {}) {
  const open = await leerTab();
  if (tab || book || all) {                            // you stay where you are: the box says how it goes (ahora.js)
    if (open) chrome.runtime.sendMessage({ type: 'leerGo', tab, odd, book, all, back }).catch(() => {});
    else await chrome.tabs.create({ url: 'leer.html?' + new URLSearchParams(tab ? { tab, odd } : { book, back, auto: all ? 1 : '' }), active: false });
    return;
  }
  if (open) {
    await chrome.tabs.update(open.id, { active: true });
    chrome.runtime.sendMessage({ type: 'leerGo' }).catch(() => {});
    return;
  }
  await chrome.tabs.create({ url: 'leer.html?auto=1', active: true });
}
// How it goes, casa by casa: the page that is reading (another one would know nothing of it)
async function showLeer() {
  const open = await leerTab();
  if (!open) { await chrome.tabs.create({ url: 'leer.html', active: true }); return; }
  await chrome.tabs.update(open.id, { active: true });
  await chrome.windows.update(open.windowId, { focused: true });
}
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  // the menu opened: the mark of how it ended has been seen
  if (msg && msg.type === 'nowSeen') chrome.storage.session.get('now').then(({ now }) => { if (!now || !now.on) chrome.action.setBadgeText({ text: '' }); });
  if (msg && msg.type === 'showLeer' && sender.id === chrome.runtime.id) { showLeer().then(() => reply({ ok: true })); return true; }
  if (msg && msg.type === 'openLeer' && sender.id === chrome.runtime.id) { openLeer({ ...msg, odd: /^20\d\d-\d\d-\d\d$/.test(msg.odd) ? msg.odd : '' }).then(() => reply({ ok: true })); return true; }
});

// ---- «Leer apuestas» pressed in the web: asked every 30 s
// Versus isn't read any more: out of the list of casas
chrome.runtime.onInstalled.addListener(async () => {
  const { histSrc } = await chrome.storage.local.get('histSrc');
  if (histSrc && Object.keys(histSrc).some((b) => /^versus( es)?$/i.test(b))) await chrome.storage.local.set({ histSrc: Object.fromEntries(Object.entries(histSrc).filter(([b]) => !/^versus( es)?$/i.test(b))) });
});
chrome.alarms.create('inbox', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(async (a) => {
  if (a.name !== 'inbox') return;
  const { botCode } = await chrome.storage.local.get({ botCode: '' });
  if (!String(botCode).includes('#')) return;
  const [url, token] = botCode.split('#');
  try {
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/inbox', { method: 'POST', headers: { Authorization: 'Bearer ' + token }, body: '{"for":"read"}' });
    if (res.ok && (await res.json()).read) await openLeer();
  } catch (_) { /* the next time */ }
});
