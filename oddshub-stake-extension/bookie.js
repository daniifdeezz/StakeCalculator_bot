// Runs on the bookmaker (Retabet). Only READS the page: when you arrive from
// an OddsHub link, it finds the odds in the bet slip, works out the stake and
// hands it to the extension, which copies the amount to the clipboard and
// fills OddsHub's Track bet. It never types, clicks or changes anything here.
(() => {
  'use strict';

  const BOOKIES = {
    retabet: { host: /(^|\.)retabet\.es$/i, name: 'Retabet', integer: true }, // no decimals in stakes
  };
  const KELLY_UNITS = 25;               // OddsHub plan: Kelly 25 % of a 100u bank
  const PENDING_MAX_AGE = 30 * 60 * 1000;
  const ODDS_TOKEN = /^\s*@?\s*(\d{1,3}[.,]\d{1,3})\s*$/;
  const SKIP_INPUT = /buscar|search|usuario|user|email|correo|contrase|password|login|promo/i;

  const bookieKey = Object.keys(BOOKIES).find((k) => BOOKIES[k].host.test(location.hostname));
  if (!bookieKey) return;
  const bookie = BOOKIES[bookieKey];

  let cfg = null;
  let pending = null;
  let lastSent = '';

  const parseNum = (s) => parseFloat(String(s).replace(',', '.'));

  function visible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  // Bet slip = a stake input plus a nearby odds figure. The expected price
  // from OddsHub picks the right figure (the market list around it shows many).
  function findSlipOdds(expected) {
    const lo = expected ? expected / 1.6 : 1.01;
    const hi = expected ? expected * 1.6 : 1000;
    let best = null;
    for (const input of document.querySelectorAll('input')) {
      if (!/^(text|number|tel|)$/i.test(input.type) || !visible(input)) continue;
      const tag = [input.placeholder, input.name, input.id, input.getAttribute('aria-label')].join(' ');
      if (SKIP_INPUT.test(tag)) continue;
      let el = input.parentElement;
      for (let level = 0; el && el !== document.body && level < 8; level++, el = el.parentElement) {
        const found = [];
        const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        let n;
        while ((n = w.nextNode())) {
          const m = n.nodeValue.match(ODDS_TOKEN);
          if (!m || !n.parentElement || !visible(n.parentElement)) continue;
          const v = parseNum(m[1]);
          if (v > 1 && v >= lo && v <= hi) found.push(v);
        }
        if (!found.length) continue;
        const v = expected
          ? found.reduce((a, b) => (Math.abs(b - expected) < Math.abs(a - expected) ? b : a))
          : found[0];
        if (!best || level < best.level) best = { odds: v, level };
        break;
      }
    }
    return best && best.odds;
  }

  function computeStake(odds) {
    const ev = odds / pending.fair - 1;
    const evCap = cfg.evCap > 0 ? cfg.evCap / 100 : Infinity;
    let units = ev > 0 ? (KELLY_UNITS * Math.min(ev, evCap)) / (odds - 1) : 0;
    units = parseFloat(Math.min(units, cfg.maxUnits).toFixed(2));
    let euros = null;
    if (units > 0 && cfg.unitValue > 0) {
      const raw = units * cfg.unitValue;
      euros = bookie.integer
        ? Math.min(Math.round(raw), Math.floor(cfg.maxUnits * cfg.unitValue + 1e-9))
        : parseFloat(raw.toFixed(2));
    }
    return { ev, units, euros };
  }

  function tick() {
    if (!cfg || !cfg.enabled || !cfg.bookieCopy || document.hidden) return;
    if (!pending || pending.bookie !== bookieKey || Date.now() - pending.ts > PENDING_MAX_AGE) return;
    const odds = findSlipOdds(pending.price);
    if (!odds) return;
    const s = computeStake(odds);
    const key = odds + '|' + s.units + '|' + s.euros + '|' + pending.ts;
    if (key === lastSent) return;
    lastSent = key;
    chrome.runtime.sendMessage({
      type: 'bookieReading',
      reading: {
        bookie: bookieKey, name: bookie.name, odds, fair: pending.fair,
        ev: s.ev, units: s.units, euros: s.euros, currency: cfg.currency,
        ts: Date.now(), pendingTs: pending.ts,
      },
    });
  }

  const DEFAULTS = { maxUnits: 2, unitValue: 0, currency: '€', enabled: true, evCap: 20, bookieCopy: true };
  chrome.storage.sync.get(DEFAULTS, (c) => { cfg = c; });
  chrome.storage.local.get('pendingBet', (o) => { pending = o.pendingBet || null; });
  chrome.storage.onChanged.addListener((ch, area) => {
    if (area === 'sync') for (const k of Object.keys(ch)) cfg && (cfg[k] = ch[k].newValue);
    if (area === 'local' && ch.pendingBet) { pending = ch.pendingBet.newValue || null; lastSent = ''; }
  });
  setInterval(tick, 700);
  // Copying needs a focused window: send the figure again when it gets focus.
  window.addEventListener('focus', () => { lastSent = ''; tick(); });
})();
