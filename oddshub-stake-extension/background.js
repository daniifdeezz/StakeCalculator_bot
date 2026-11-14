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

chrome.runtime.onMessage.addListener((msg) => {
  if (!msg || msg.type !== 'bookieReading') return;
  handleReading(msg.reading);
});

async function handleReading(r) {
  const evTxt = (r.ev * 100).toFixed(1) + '%';
  chrome.storage.local.set({ bookieReading: r });
  if (!(r.units > 0)) {
    badge('NO', '#d93025', `${r.name} ${r.odds}: sin valor (EV ${evTxt}, fair ${r.fair})`);
  } else if (r.euros == null) {
    badge(r.units + 'u', '#f5a623', `${r.name} ${r.odds}: ${r.units}u. Pon el valor de la unidad para copiar el importe.`);
  } else if (r.euros < 1) {
    badge('<1', '#f5a623', `${r.name} ${r.odds}: ${r.units}u, menos de 1 ${r.currency}`);
  } else {
    const copied = await copyToClipboard(String(r.euros));
    badge(r.euros + r.currency, copied ? '#1a8f3c' : '#f5a623',
      `${r.name} ${r.odds} (EV ${evTxt}): ${r.units}u → ${r.euros} ${r.currency}` +
      (copied ? ' copiado' : ' (no se pudo copiar: haz clic en la página de la casa)'));
  }
}

// A new bookmaker link was opened from OddsHub: clear the previous figure.
chrome.storage.onChanged.addListener((ch, area) => {
  if (area !== 'local') return;
  if (ch.pendingBet) chrome.action.setBadgeText({ text: '' });
  // Slip without the linked event, or with it suspended: the last figure no
  // longer applies.
  const st = ch.bookieStatus && ch.bookieStatus.newValue;
  if (st && (st.state === 'otro-evento' || st.state === 'suspendida')) badge('?', '#f5a623', st.detail);
});
