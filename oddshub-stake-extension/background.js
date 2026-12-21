// Receives the stake worked out on the bookmaker: stores it for OddsHub's
// Track bet, copies the amount to the clipboard and shows it on the icon.
async function copyToClipboard(text) {
  try {
    await chrome.offscreen.createDocument({
      url: 'offscreen.html',
      reasons: ['CLIPBOARD'],
      justification: 'Copiar el importe a apostar al portapapeles',
    });
  } catch (e) {
    // Already open: fine.
  }
  // The page may still be loading right after it is created: retry until
  // it confirms the copy.
  for (let i = 0; i < 20; i++) {
    try {
      const ok = await chrome.runtime.sendMessage({ target: 'offscreen', type: 'copy', text });
      if (ok) return true;
    } catch (e) {
      // No receiver yet.
    }
    await new Promise((r) => setTimeout(r, 100));
  }
  return false; // e.g. the browser window had no focus; bookie.js retries on focus
}

function badge(text, color, title) {
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color });
  chrome.action.setTitle({ title: 'OddsHub Stake Cap\n' + title });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  if (msg.type === 'bookieReading') handleReading(msg.reading);
  // The stake typed in the slip, for the reading of the same link.
  if (msg.type === 'bookieStake') {
    chrome.storage.local.get('bookieReading', ({ bookieReading: r }) => {
      if (!r || r.pendingTs !== msg.pendingTs || r.betEuros === msg.euros) return;
      chrome.storage.local.set({ bookieReading: { ...r, betEuros: msg.euros, ts: Date.now() } });
    });
  }
  // "Leer todas" in Casas y saldos: tabs opened here, closed once read.
  if (msg.type === 'readOpen') { readOpen(msg.urls || []); return; }
  if ((msg.type === 'readSaved' || msg.type === 'readLogin') && sender.tab) { readDone(sender.tab.id, msg.domain, msg.type === 'readSaved' ? 'ok' : 'login'); return; }
  // Open-bets sum read inside an iframe: hand it to the page's main frame.
  if (msg.type === 'cardsFound' && sender.tab && sender.frameId) {
    chrome.tabs.sendMessage(sender.tab.id, { type: 'cardsTop' }, { frameId: 0 }, () => void chrome.runtime.lastError);
  }
  if (msg.type === 'cardsPicked' && sender.tab && sender.frameId) {
    chrome.tabs.sendMessage(sender.tab.id, { type: 'cardsSlip' }, { frameId: 0 }, () => void chrome.runtime.lastError);
  }
  if (msg.type === 'pendFrame' && sender.tab && sender.frameId) {
    chrome.tabs.sendMessage(sender.tab.id, { type: 'pendTop', r: msg.r }, { frameId: 0 }, () => void chrome.runtime.lastError);
  }
  if (msg.type === 'copyText' && msg.text) {
    copyToClipboard(String(msg.text)).then((ok) => sendResponse(ok));
    return true; // async response
  }
});

async function handleReading(r) {
  const evTxt = (r.ev * 100).toFixed(1) + '%';
  chrome.storage.local.set({ bookieReading: r });
  // Read from the receipt of a bet already placed: the stake goes to OddsHub
  // as it is, nothing is copied.
  if (r.placed) {
    badge('✓', '#1a8f3c', `${r.name}: apuesta hecha a ${r.odds}` + (r.betEuros > 0 ? `, ${r.betEuros} ${r.currency}` : ''));
    return;
  }
  // What happened with the automatic copy, shown on the bet card.
  const copyNote = (state, text) => chrome.storage.local.set({ lastCopy: { state, text: text || null, odds: r.odds, pendingTs: r.pendingTs, ts: Date.now() } });
  if (!(r.units > 0)) {
    badge('NO', '#d93025', `${r.name} ${r.odds}: no apostar (EV ${evTxt}, fair ${r.fair})`);
    copyNote('novalue');
  } else if (r.euros == null) {
    badge(r.units + 'u', '#f5a623', `${r.name} ${r.odds}: ${r.units}u. Pon el valor de la unidad para copiar el importe.`);
    copyNote('nounit');
  } else if (r.euros < 1) {
    badge('<1', '#f5a623', `${r.name} ${r.odds}: ${r.units}u, menos de 1 ${r.currency}`);
    copyNote('tiny');
  } else {
    const copied = await copyToClipboard(r.copyText || String(r.euros));
    copyNote(copied ? 'ok' : 'failed', (r.copyText || String(r.euros)) + ' ' + r.currency);
    badge(String(r.euros >= 10 ? Math.round(r.euros) : parseFloat(r.euros.toFixed(1))) + r.currency, copied ? '#1a8f3c' : '#f5a623',
      `${r.name} ${r.odds} (EV ${evTxt}): ${r.units}u → ${r.euros} ${r.currency}` +
      (copied ? ' copiado' : ' (no se pudo copiar: haz clic en la página de la casa)'));
  }
}

// ---- Reading balances: one background tab per casa, closed when its cash
// and open bets are saved. A casa showing its login form keeps its tab (your
// password manager logs you in; then it reads and closes). Kept in storage:
// the service worker may restart in between.
const domainOf = (u) => { try { return new URL(u).hostname.split('.').slice(-2).join('.'); } catch (e) { return ''; } };
async function readOpen(urls) {
  const { readTabs = {}, readStatus = {} } = await chrome.storage.local.get(['readTabs', 'readStatus']);
  for (const url of urls) {
    const domain = domainOf(url);
    const tab = await chrome.tabs.create({ url, active: false });
    readTabs[tab.id] = { domain, ts: Date.now() };
    readStatus[domain] = { state: 'reading', ts: Date.now() };
  }
  await chrome.storage.local.set({ readTabs, readStatus });
}
async function readDone(tabId, domain, state) {
  const { readTabs = {}, readStatus = {} } = await chrome.storage.local.get(['readTabs', 'readStatus']);
  const mine = readTabs[tabId];
  if (!mine && state !== 'ok') return;           // a tab you opened yourself: nothing to report
  readStatus[domain] = { state, ts: Date.now() };
  if (state === 'ok' && mine) {
    delete readTabs[tabId];
    chrome.tabs.remove(tabId).catch(() => {});
  }
  await chrome.storage.local.set({ readTabs, readStatus });
}
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const { readTabs = {} } = await chrome.storage.local.get('readTabs');
  if (readTabs[tabId]) { delete readTabs[tabId]; chrome.storage.local.set({ readTabs }); }
});

// After an update (or a reload in chrome://extensions) the scripts in open
// OddsHub tabs are cut off from the extension. Each time the background
// starts, ping those tabs and reload the ones whose script does not answer
// (pinged twice, so a tab still loading is not reloaded by mistake).
function ping(tabId) {
  return new Promise((resolve) => {
    try {
      chrome.tabs.sendMessage(tabId, { type: 'osc-ping' }, (res) => {
        void chrome.runtime.lastError;
        resolve(res === 'pong');
      });
    } catch (e) {
      resolve(false);
    }
  });
}

async function reloadOrphanedTabs() {
  const tabs = await chrome.tabs.query({ url: ['*://oddshub.io/*', '*://*.oddshub.io/*'] });
  for (const t of tabs) {
    if (t.status !== 'complete' || t.discarded) continue;
    if (await ping(t.id)) continue;
    await new Promise((r) => setTimeout(r, 2500));
    if (!(await ping(t.id))) chrome.tabs.reload(t.id);
  }
}
reloadOrphanedTabs();
// Make sure the background is started on install/update so the check runs.
chrome.runtime.onInstalled.addListener(() => {});

// A new bookmaker link was opened from OddsHub: clear the previous figure.
chrome.storage.onChanged.addListener((ch, area) => {
  if (area !== 'local') return;
  if (ch.pendingBet) chrome.action.setBadgeText({ text: '' });
  // Slip without the linked event, or with it suspended: the last figure no
  // longer applies.
  const st = ch.bookieStatus && ch.bookieStatus.newValue;
  if (st && (st.state === 'otro-evento' || st.state === 'suspendida' || st.state === 'previa')) badge('?', '#f5a623', st.detail);
});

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
chrome.debugger.onDetach.addListener((src) => debugged.delete(src.tabId));
chrome.tabs.onRemoved.addListener((tabId) => {
  debugged.delete(tabId);
  chrome.storage.session.remove('armed_' + tabId).catch(() => {});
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
      const x = pt.x + dx, y = pt.y + dy;
      const send = (type, extra) => chrome.debugger.sendCommand({ tabId }, 'Input.dispatchMouseEvent',
        Object.assign({ type, x, y }, extra));
      await send('mouseMoved', {});
      if (msg.trustedWheel) {                     // a real mouse-wheel turn (lists that load more on scrolling)
        await send('mouseWheel', { deltaX: 0, deltaY: msg.trustedWheel.dy || 600 });
      } else {
        await send('mousePressed', { button: 'left', clickCount: 1 });
        await send('mouseReleased', { button: 'left', clickCount: 1 });
      }
      reply({ ok: true });
    } catch (e) {
      reply({ ok: false, error: String((e && e.message) || e) });
    }
  })();
  return true;            // reply asynchronously
});

// ---- 📡 Alerts read in Telegram Web (tgwatch.js, switched on in the popup):
// each new one opens «Buscar en OddsHub» behind (?auto=1&follow=1), which
// finds the match in your OddsHub tab and follows it in the bot, and closes
// itself when done. At most 8 at a time; the same alert only once.
const MAX_AUTO = 8;
// an alert without what changes while it's edited: the same as buscar.js's
// the same alert: equal but for what changes while it's edited; the list cuts
// them, at a place that moves when a number gets longer: compare up to near the cut
const sameAlert = (a, b) => { const n = Math.min(a.length, b.length) - 6; return n >= 15 && a.slice(0, n) === b.slice(0, n); };
const coreOf = (t) => String(t).replace(/[🔴🟢🟡\uFE0F]/gu, '').replace(/\d{1,3}\s*[:]\s*\d{1,3}/g, '')
    .replace(/⏱\s*(?:Q|P)?\d{0,2}\s*-?/g, '⏱').replace(/(?:\bfor|starts\s+in)\s+(?:\d+\s*[hms]\s*)+/gi, '')
    .replace(/about\s+to\s+start/gi, '').replace(/\s+/g, ' ').trim().replace(/\s*(?:…|\.\.\.)$/, '');
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === 'tgState' && sender.tab) {     // for the popup: is Telegram being read?
    chrome.storage.session.set({ tgState: { reading: !!msg.reading, folder: String(msg.folder || ''), at: Date.now(), tab: sender.tab.id } });
    return;
  }
  if (msg && msg.type === 'tgGone' && sender.tab && /^https:\/\/web\.telegram\.org\//.test(sender.tab.url || '')) {
    chrome.runtime.sendMessage({ type: 'tgGone', core: String(msg.core || '') }).catch(() => {});   // to the buscar tabs
    return;
  }
  if (!msg || msg.type !== 'tgAlert' || !sender.tab || !/^https:\/\/web\.telegram\.org\//.test(sender.tab.url || '')) return;
  (async () => {
    const { tgWatch } = await chrome.storage.local.get({ tgWatch: false });
    if (!tgWatch || typeof msg.text !== 'string') return 'interruptor apagado';
    return routeAlert(msg.text, +msg.at || Date.now());
  })().then((did) => reply({ did }), (e) => reply({ did: '⚠️ ' + (e.message || e) }));
  return true;
});

// An alert (read in Telegram, or sent to the alerts bot): to «📡 Alertas» if open, else a search tab of its own
async function routeAlert(text, at, manual) {
  {
    const msg = { text, at };
    const now = Date.now();
    const s = await chrome.storage.session.get({ tgSeen: {}, tgTabs: [] });
    for (const [k, at] of Object.entries(s.tgSeen)) if (now - at > 30 * 60e3) delete s.tgSeen[k];
    const k = coreOf(msg.text).slice(0, 400);   // an edit of the alert (clock, «for 2m») isn't a new one
    if (Object.keys(s.tgSeen).some((x) => sameAlert(x, k))) return 'repetida (ya abierta)';
    s.tgSeen[k] = now;
    // «📡 Alertas» open: the alert goes there (no tab of its own)
    const page = await chrome.runtime.sendMessage({ type: 'tgAlertPage', text: msg.text, at: +msg.at || now, manual: !!manual }).catch(() => null);
    if (page && page.ok) { await chrome.storage.session.set({ tgSeen: s.tgSeen }); return 'a la página de alertas'; }
    const alive = (await Promise.all(s.tgTabs.map((id) => chrome.tabs.get(id).then(() => id, () => null)))).filter((id) => id != null);
    if (alive.length >= MAX_AUTO) { await chrome.storage.session.set({ tgSeen: s.tgSeen, tgTabs: alive }); return 'ya hay ' + MAX_AUTO + ' pestañas de alertas abiertas'; }
    const [oh] = await chrome.tabs.query({ url: ['https://oddshub.io/*', 'https://*.oddshub.io/*'] });
    const tab = await chrome.tabs.create({ url: 'buscar.html?auto=1&follow=1' + (manual ? '&manual=1' : '') + '&t=' + (+msg.at || now) + '&q=' + encodeURIComponent(msg.text.slice(0, 1500)),
      active: false, windowId: oh ? oh.windowId : undefined });
    alive.push(tab.id);
    await chrome.storage.session.set({ tgSeen: s.tgSeen, tgTabs: alive });
    return oh ? 'pestaña de búsqueda abierta' : 'pestaña abierta, pero no tienes OddsHub abierto';
  }
}

// ---- alerts you send to the alerts bot (forwarded or pasted): the tracker keeps them for us.
//      «📡 Alertas» asks every few seconds while open; this, every 30 s otherwise.
async function takeInbox() {
  const { botCode } = await chrome.storage.local.get({ botCode: '' });
  if (!String(botCode).includes('#')) return [];
  const [url, token] = botCode.split('#');
  const res = await fetch(url.replace(/\/$/, '') + '/api/ext/inbox', { method: 'POST', headers: { Authorization: 'Bearer ' + token } });
  if (!res.ok) return [];
  const body = await res.json();
  if (body.read) openLeer();                           // «Leer apuestas» pressed in the web
  return (body.alerts || []).filter((a) => a && typeof a.text === 'string');
}
chrome.alarms.create('inbox', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(async (a) => {
  if (a.name !== 'inbox') return;
  const page = await chrome.runtime.sendMessage({ type: 'inboxPing' }).catch(() => null);
  if (page && page.ok) return;                         // «📡 Alertas» is open: it asks itself
  try { for (const x of await takeInbox()) await (x.follow === false ? whereIs(x.text) : routeAlert(x.text, x.at, true)); } catch (_) {}
});
// an alert from another channel: «¿Dónde está?», once — in «📡 Alertas» if open, else a tab that closes itself
async function whereIs(text) {
  const page = await chrome.runtime.sendMessage({ type: 'dondePage', text }).catch(() => null);
  if (page && page.ok) return;
  const [oh] = await chrome.tabs.query({ url: ['https://oddshub.io/*', 'https://*.oddshub.io/*'] });
  await chrome.tabs.create({ url: 'donde.html?close=1&q=' + encodeURIComponent(String(text).slice(0, 1500)), active: false,
    windowId: oh ? oh.windowId : undefined });
}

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
  histSrc[book] = { url, mode: String(msg.mode || old.mode || 'run'), at: Date.now(), off: !!old.off };
  await chrome.storage.local.set({ histSrc });
}
// the reading page, once (pressed in the web, or in «📡 Alertas»)
// or `tab`: only the casa in that tab, where it is (the popup's «Leer y guardar»)
async function openLeer(tab) {
  const url = chrome.runtime.getURL('leer.html');
  const [open] = await chrome.tabs.query({ url: url + '*' });
  if (tab) {                                           // that tab stays in front: its panel tells how it goes
    if (open) chrome.runtime.sendMessage({ type: 'leerGo', tab }).catch(() => {});
    else await chrome.tabs.create({ url: 'leer.html?tab=' + tab, active: false });
    return;
  }
  if (open) {
    await chrome.tabs.update(open.id, { active: true });
    chrome.runtime.sendMessage({ type: 'leerGo' }).catch(() => {});
    return;
  }
  await chrome.tabs.create({ url: 'leer.html?auto=1', active: true });
}
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === 'openLeer' && sender.id === chrome.runtime.id) { openLeer(msg.tab || 0).then(() => reply({ ok: true })); return true; }
});

// a reloaded / updated extension: Telegram tabs already open get the reader again
// (Chrome doesn't put content scripts back into open tabs)
chrome.runtime.onInstalled.addListener(async () => {
  for (const t of await chrome.tabs.query({ url: 'https://web.telegram.org/*' })) {
    chrome.scripting.executeScript({ target: { tabId: t.id }, files: ['tgwatch.js'] }).catch(() => {});
  }
});
