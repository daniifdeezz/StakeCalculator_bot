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
  // Open-bets sum read inside an iframe: hand it to the page's main frame.
  if (msg.type === 'cardsFound' && sender.tab && sender.frameId) {
    chrome.tabs.sendMessage(sender.tab.id, { type: 'cardsTop' }, { frameId: 0 }, () => void chrome.runtime.lastError);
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
