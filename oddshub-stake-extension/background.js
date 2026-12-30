importScripts('evmath.js', 'alertcore.js', 'split.js', 'comprobar.js');      // coreOf, ohLookup and Pinnacle's chances, as in the pages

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
  chrome.action.setTitle({ title: 'Apostar\n' + title });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg) return;
  // OddsHub's table asks whether its bets' odds still stand (comprobar.js).
  if (msg.type === 'checkOdds') {
    OHCheck.check(msg.rows || []).then((results) => sendResponse({ results }), (e) => sendResponse({ error: String((e && e.message) || e) }));
    return true; // async response
  }
  if (msg.type === 'bookieReading') handleReading(msg.reading);
  // The stake typed in the slip, for the reading of the same link.
  if (msg.type === 'bookieStake') {
    chrome.storage.local.get('bookieReading', ({ bookieReading: r }) => {
      if (!r || r.pendingTs !== msg.pendingTs || r.betEuros === msg.euros) return;
      chrome.storage.local.set({ bookieReading: { ...r, betEuros: msg.euros, ts: Date.now() } });
    });
  }
  // a bet's parts at several casas (split.js)
  if (msg.type === 'splitAdd' && msg.part) { editParts((l) => SPLIT.add(l, msg.part)); return; }
  if (msg.type === 'splitSaved') { editParts((l) => l.map((x) => ((msg.ids || []).includes(x.id) ? { ...x, saved: !!msg.saved } : x))); return; }
  if (msg.type === 'splitForget') { editParts((l) => l.filter((x) => !(msg.ids || []).includes(x.id))); editParts((l) => l.filter((x) => !(msg.ts || []).includes(x.pendingTs)), 'slipTyped'); return; }
  // the stake typed in a casa's slip, one per link opened there: its receipt may never be seen
  if (msg.type === 'slipTyped' && msg.slip) { editParts((l) => [...l.filter((x) => Date.now() - x.ts < 2 * 3600e3 && !(x.pendingTs === msg.slip.pendingTs && x.book === msg.slip.book)), msg.slip], 'slipTyped'); return; }
  if (msg.type === 'saveBet' && msg.id && msg.body) { logBet(msg.id, msg.body); return; }
  if (msg.type === 'dropBets') { editLog((log) => { for (const e of log) if ((msg.ids || []).includes(e.id)) Object.assign(e, { state: 'drop', err: '' }); }).then(sendBets); return; }
  // "Leer todas" in Casas y saldos: tabs opened here, closed once read.
  if (msg.type === 'readOpen') { inTurn(() => readOpen(msg.urls || [], sender.tab ? sender.tab.id : 0)); return; }
  if ((msg.type === 'readSaved' || msg.type === 'readLogin') && sender.tab) { inTurn(() => readDone(sender.tab.id, msg.domain, msg.type === 'readLogin' ? 'login' : msg.part ? 'part' : 'ok')); return; }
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

let partsTurn = Promise.resolve();
function editParts(fn, key = 'splitParts') {
  partsTurn = partsTurn.then(async () => {
    const was = (await chrome.storage.local.get(key))[key] || [], next = fn(was);
    if (JSON.stringify(next) !== JSON.stringify(was)) await chrome.storage.local.set({ [key]: next });
  }).catch(() => {});
  return partsTurn;
}

async function handleReading(r) {
  const evTxt = (r.ev * 100).toFixed(1) + '%';
  // (the part first: OddsHub's page fills Track as soon as it sees the reading)
  if (r.placed && r.part) await editParts((l) => SPLIT.add(l, r.part));
  chrome.storage.local.set({ bookieReading: r });
  // Read from the receipt of a bet already placed: the stake goes to OddsHub
  // as it is, nothing is copied.
  if (r.placed) {
    if (r.alert && r.live && r.betId && r.betEuros > 0) logBet(r.betId, betBody(r.live, r.alert, { hdp: r.slipHdp, book: r.book || r.name, odds: r.odds, stake: r.betEuros, at: r.ts }));
    badge('✓', '#1a8f3c', `${r.name}: apuesta hecha a ${r.odds}` + (r.betEuros > 0 ? `, ${r.betEuros} ${r.currency}` : ''));
    return;
  }
  // What happened with the automatic copy, shown on the bet card.
  const copyNote = (state, text) => chrome.storage.local.set({ lastCopy: { state, text: text || null, odds: r.odds, pendingTs: r.pendingTs, ts: Date.now() } });
  if (r.covered && !(r.units > 0)) {
    badge('✓', '#1a8f3c', `${r.name} ${r.odds}: ya la tienes puesta en otra casa`);
    copyNote('novalue');
  } else if (!(r.units > 0)) {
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

// ---- Bets placed from an alert, to the tracker: kept here until it says it has them (the
// network, the bot being updated…). betLog: [{ id, body, at, state, err, tipster }], state:
// wait | ok | bad (it can't be saved) | drop (mark taken off: to be removed) | gone (removed)
const LOG_KEEP = 7 * 86400e3;
let logTurn = Promise.resolve(), sending = false;
function editLog(fn) {
  logTurn = logTurn.then(async () => {
    const { betLog = [] } = await chrome.storage.local.get('betLog'), was = JSON.stringify(betLog);
    const log = betLog.filter((e) => Date.now() - e.at < LOG_KEEP);
    fn(log);
    if (JSON.stringify(log) !== was) await chrome.storage.local.set({ betLog: log });
  }).catch(() => {});
  return logTurn;
}
const sameNumbers = (a, b) => ['odds', 'stake', 'hdp', 'book', 'market', 'side'].every((k) => a[k] === b[k]);
function logBet(id, body) {
  return editLog((log) => {
    const e = log.find((x) => x.id === id);
    if (!e) log.push({ id, body, at: Date.now(), state: 'wait', err: '' });
    else if (e.state !== 'drop' && e.state !== 'gone' && !sameNumbers(e.body, body)) Object.assign(e, { body: { ...body, at: e.body.at }, state: 'wait', err: '' });
  }).then(sendBets);
}
async function sendBets() {
  if (sending) return;
  sending = true;
  try {
    const tried = new Set();
    for (;;) {
      const { betLog = [], botCode = '' } = await chrome.storage.local.get(['betLog', 'botCode']);
      const e = betLog.find((x) => (x.state === 'wait' || x.state === 'drop') && !tried.has(x.id + x.state + JSON.stringify(x.body)));
      if (!e) break;
      tried.add(e.id + e.state + JSON.stringify(e.body));
      const out = await postBet(e, String(botCode));
      await editLog((log) => {
        const x = log.find((y) => y.id === e.id);
        if (x && x.state === e.state && sameNumbers(x.body, e.body)) Object.assign(x, out);      // changed meanwhile: again
      });
    }
  } finally { sending = false; }
}
async function postBet(e, botCode) {
  if (!botCode.includes('#')) return { err: 'falta el código del bot (Ajustes)' };
  const [url, token] = botCode.split('#');
  try {
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/bet', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify(e.state === 'drop' ? { id: e.id, remove: true } : { ...e.body, id: e.id }) });
    const d = await res.json().catch(() => ({}));
    if (res.ok) return e.state === 'drop' ? { state: 'gone', err: '' } : { state: 'ok', err: '', tipster: d.tipster || '', was: d.state || '' };
    if (res.status === 400) return e.state === 'drop' ? { state: 'gone' } : { state: 'bad', err: String(d.detail || 'el tracker no la acepta').slice(0, 200) };
    return { err: res.status === 401 ? 'el bot no acepta el código (Ajustes)' : res.status === 404 ? 'el tracker de Railway no está actualizado' : 'el tracker ha respondido ' + res.status };
  } catch (x) { return { err: 'sin conexión con el tracker' }; }
}
chrome.alarms.onAlarm.addListener((a) => { if (a.name === 'inbox') sendBets(); });

// ---- «Leer todas» (Casas y saldos): one casa after another, each in its tab, which stays
// open. On to the next when its balance is saved, when it asks to log in (it is read when you
// do) or when nothing comes out of it. Kept in storage: this worker may restart in between.
const domainOf = (u) => { try { return new URL(u).hostname.split('.').slice(-2).join('.'); } catch (e) { return ''; } };
const READ_WAIT = 0.75;                                  // minutes for a casa that shows nothing
let reading = Promise.resolve();
const inTurn = (fn) => (reading = reading.then(fn, fn).catch(() => {}));
const readState = () => chrome.storage.local.get({ readRun: null, readTabs: {}, readStatus: {}, readRequest: {} });
const isFront = async (id) => { const t = await chrome.tabs.get(id).catch(() => null); return !!t && t.active; };
async function readOpen(urls, home) {
  const { readStatus } = await readState();
  for (const u of urls) readStatus[domainOf(u)] = { state: 'wait', ts: Date.now() };
  await chrome.storage.local.set({ readStatus, readRun: { queue: urls, tab: 0, home } });
  await readNext();
}
async function readNext() {
  const { readRun: run, readTabs, readStatus, readRequest } = await readState();
  if (!run) return;
  const front = await isFront(run.tab || run.home);      // you went to another tab: not taken from it
  const url = run.queue.shift();
  if (!url) {
    chrome.alarms.clear('readNext');
    await chrome.storage.local.remove('readRun');
    if (front && run.home) chrome.tabs.update(run.home, { active: true }).catch(() => {});
    return;
  }
  const domain = domainOf(url), now = Date.now();
  readRequest[domain] = now;
  readStatus[domain] = { state: 'reading', ts: now };
  await chrome.storage.local.set({ readRequest, readStatus });
  // its tab from the last time, if it's still there
  const old = +Object.keys(readTabs).find((id) => readTabs[id].domain === domain) || 0;
  let tab = old && await chrome.tabs.update(old, front ? { url, active: true } : { url }).catch(() => null);
  if (tab && url.includes('#')) await chrome.tabs.reload(old).catch(() => {});      // (only what follows the # may differ)
  if (!tab) tab = await chrome.tabs.create({ url, active: front });
  if (old && old !== tab.id) delete readTabs[old];
  readTabs[tab.id] = { domain, ts: now };
  run.tab = tab.id;
  await chrome.storage.local.set({ readTabs, readRun: run });
  chrome.alarms.create('readNext', { delayInMinutes: READ_WAIT });
}
async function readDone(tabId, domain, state) {
  const { readRun, readTabs, readStatus } = await readState();
  if (!readTabs[tabId] && state !== 'ok') return;        // a tab you opened yourself: nothing to report
  readStatus[domain] = { state, ts: Date.now() };
  await chrome.storage.local.set({ readStatus });
  if (readRun && readRun.tab === tabId) await readNext();
}
chrome.alarms.onAlarm.addListener((a) => {
  if (a.name === 'readNext') inTurn(async () => { const { readRun } = await readState(); if (readRun) await readDone(readRun.tab, (await readState()).readTabs[readRun.tab]?.domain || '', 'none'); });
});
chrome.tabs.onRemoved.addListener((tabId) => inTurn(async () => {
  const { readRun, readTabs, readStatus } = await readState(), t = readTabs[tabId];
  if (!t) return;
  delete readTabs[tabId];
  if ((readStatus[t.domain] || {}).state === 'reading') readStatus[t.domain] = { state: 'none', ts: Date.now() };
  await chrome.storage.local.set({ readTabs, readStatus });
  if (readRun && readRun.tab === tabId) await readNext();
}));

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
  if (ch.pendingBet) {
    chrome.action.setBadgeText({ text: '' });
    // each casa keeps its own bet (bookie.js: slotOf), so its card stays when another is opened
    const p = ch.pendingBet.newValue, k = p && betSlot(p);
    if (k) chrome.storage.local.set({ [k]: p });
  }
  // Slip without the linked event, or with it suspended: the last figure no
  // longer applies.
  const st = ch.bookieStatus && ch.bookieStatus.newValue;
  if (st && (st.state === 'otro-evento' || st.state === 'suspendida' || st.state === 'previa')) badge('?', '#f5a623', st.detail);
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
    return routeAlert(msg.text, +msg.at || Date.now(), false, String(msg.channel || ''));
  })().then((did) => reply({ did }), (e) => reply({ did: '⚠️ ' + (e.message || e) }));
  return true;
});

// An alert (read in Telegram, or sent to the alerts bot): to «📡 Alertas» if open, else a search tab of its own
async function routeAlert(text, at, manual, channel) {
  {
    const msg = { text, at };
    const now = Date.now();
    const s = await chrome.storage.session.get({ tgSeen: {}, tgTabs: [] });
    for (const [k, at] of Object.entries(s.tgSeen)) if (now - at > 30 * 60e3) delete s.tgSeen[k];
    const k = coreOf(msg.text).slice(0, 400);   // an edit of the alert (clock, «for 2m») isn't a new one
    if (Object.keys(s.tgSeen).some((x) => sameAlert(x, k))) return 'repetida (ya abierta)';
    s.tgSeen[k] = now;
    // «📡 Alertas» open: the alert goes there (no tab of its own)
    const page = await chrome.runtime.sendMessage({ type: 'tgAlertPage', text: msg.text, at: +msg.at || now, manual: !!manual, channel: channel || '' }).catch(() => null);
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
  const res = await fetch(url.replace(/\/$/, '') + '/api/ext/inbox', { method: 'POST', headers: { Authorization: 'Bearer ' + token }, body: '{"for":"alerts"}' });
  if (!res.ok) return [];
  const body = await res.json();
  keepPlan(body.stake);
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

// a reloaded / updated extension: Telegram tabs already open get the reader again
// (Chrome doesn't put content scripts back into open tabs)
chrome.runtime.onInstalled.addListener(async () => {
  for (const t of await chrome.tabs.query({ url: 'https://web.telegram.org/*' })) {
    chrome.scripting.executeScript({ target: { tabId: t.id }, files: ['tgwatch.js'] }).catch(() => {});
  }
});

// ---- the bet of an alert, open at a casa: its card asks here every 2 s while you look
// at it (a tab in front is never slowed down by the browser; «📡 Alertas» behind it is).
const SCORE_EVERY = 8000;
const liveScore = new Map();             // OddsHub's event -> { at, scores, clock, own }
async function liveBet(m) {
  const id = m.id, was = liveScore.get(id), now = Date.now();
  if (liveScore.size > 50) liveScore.delete(liveScore.keys().next().value);
  let asking = null;
  // the score comes in the search, not with the odds: on its own, never holding the odds back
  if (m.on && !(was && was.own) && now - (was ? was.asked : 0) >= SCORE_EVERY) {
    liveScore.set(id, { ...(was || { at: 0, scores: null, clock: null }), asked: now });
    asking = ohLookup({ prio: true, score: true, q: m.home }, id, [], []).then((r) => {
      if (r && r.state && r.state.scores) liveScore.set(id, { at: Date.now(), asked: now, scores: r.state.scores, clock: r.state.clock });
    }).catch(() => {});
  }
  const r = await ohLookup({ prio: true }, id, [bookKey(m.book)], []);
  if (r.error) return { error: r.error, limited: !!r.limited };
  const ev = r.event;
  if (ev.scores && ev.scores.home != null) liveScore.set(id, { at: r.at, asked: now, scores: ev.scores, clock: ev.clock, own: true });
  // without a score the points left can't be known: the first time it is waited for
  else if (asking && !(liveScore.get(id) || {}).scores) await Promise.race([asking, new Promise((ok) => setTimeout(ok, 4000))]);
  const sc = liveScore.get(id);
  if (sc && sc.scores) { ev.scores = sc.scores; ev.clock = sc.clock || ev.clock; } else if (m.scores) ev.scores = m.scores;
  const bet = { market: m.market, side: m.side, hdp: m.hdp };
  const x = (lineMarkets(r, true).find(([n]) => n === m.market) || [])[1];
  const casa = x && x.casas.find((c) => bookKey(c.book) === bookKey(m.book));
  const pin = x && (x.pin || []).filter((l) => l.hdp != null && l.a > 1 && l.b > 1).sort((p, q) => Math.abs(p.a - p.b) - Math.abs(q.a - q.b))[0];
  return { at: r.at, on: ev.status === 'live', status: ev.status, scores: ev.scores || null, scoreAt: (sc && sc.at) || 0, clock: clockTxt(ev), chances: chancesOf(r, bet),
    casa: casa ? casa.lines.filter((l) => l.hdp != null && l[m.side] > 1).map((l) => ({ hdp: l.hdp, odds: l[m.side] })) : [],
    pinAt: (x && Date.parse(x.pinAt)) || 0, pin: pin ? pin.hdp : null };
}
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || !sender.tab) return;
  if (msg.type === 'liveBet' && msg.bet && msg.bet.id != null) {
    liveBet(msg.bet).then(reply, (e) => reply({ error: String((e && e.message) || e), limited: /→ 429/.test(String(e)) }));
    return true;
  }
  // lines read inside a frame of the casa: to the page's card; and which one to mark, back to the frames
  if (msg.type === 'linesFrame' && sender.frameId) chrome.tabs.sendMessage(sender.tab.id, { type: 'linesTop', rows: msg.rows, ts: msg.ts, frame: sender.frameId }, { frameId: 0 }, () => void chrome.runtime.lastError);
  if (msg.type === 'linesMark' && !sender.frameId) chrome.tabs.sendMessage(sender.tab.id, { type: 'linesMark', key: msg.key == null ? null : msg.key, scroll: !!msg.scroll, fairs: msg.fairs || null }, () => void chrome.runtime.lastError);
});
