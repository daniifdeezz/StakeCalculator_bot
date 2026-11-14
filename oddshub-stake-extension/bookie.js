// Runs on the bookmaker (Retabet). Only READS the page: when you arrive from
// an OddsHub link, it finds the odds in the bet slip, works out the stake and
// hands it to the extension, which copies the amount to the clipboard and
// fills OddsHub's Track bet. It never types, clicks or changes anything here.
(() => {
  'use strict';

  const parseNum = (s) => parseFloat(String(s).replace(',', '.'));
  const eventIdOf = (href) => ((href || '').match(/\/(\d{5,})\/?(?:[?#]|$)/) || [])[1] || null;

  // Retabet bet slip (real markup):
  //   li.ticket__item.jsl
  //     a.jt_bcEvento[href=".../<event id>"]
  //     li.ticket__option.jop[data-odd="1,27"][data-st="Active"]
  //     input.form__field_amount
  function readRetabet(p) {
    const items = [...document.querySelectorAll('li.ticket__item.jsl, li.ticket__item--simple')];
    const sels = [];
    for (const it of items) {
      const opt = it.querySelector('.ticket__option[data-odd], [data-odd]');
      if (!opt) continue;
      const odds = parseNum(opt.getAttribute('data-odd') || opt.getAttribute('data-pr'));
      if (!(odds > 1)) continue;
      const link = it.querySelector('a[href*="/deportes/"], a.jt_bcEvento, a[href]');
      sels.push({
        odds,
        eventId: eventIdOf(link && link.getAttribute('href')),
        event: link ? (link.title || link.textContent).trim() : '',
        active: !opt.getAttribute('data-st') || /active/i.test(opt.getAttribute('data-st')),
      });
    }
    if (!sels.length) return { none: true };
    // The selection of the event OddsHub linked to; if the link had no id,
    // the one whose odds are closest to OddsHub's price.
    let pool = p.eventId ? sels.filter((s) => s.eventId === p.eventId) : sels;
    if (!pool.length) return { mismatch: sels.map((s) => s.event + ' @ ' + s.odds).join(' | ') };
    const best = p.price
      ? pool.reduce((a, b) => (Math.abs(b.odds - p.price) < Math.abs(a.odds - p.price) ? b : a))
      : pool[0];
    if (!best.active) return { suspended: best.event };
    return { odds: best.odds, event: best.event };
  }

  const BOOKIES = {
    // No decimals in Retabet stakes.
    retabet: { host: /(^|\.)retabet\.es$/i, name: 'Retabet', integer: true, read: readRetabet },
  };
  const KELLY_UNITS = 25;               // OddsHub plan: Kelly 25 % of a 100u bank
  const PENDING_MAX_AGE = 30 * 60 * 1000;
  // Odds figure: a short text holding a decimal number ("2,62", "@ 2.62", "Cuota 2,62").
  const ODDS_IN_TEXT = /(?:^|[\s@x:(])(\d{1,3}[.,]\d{1,3})(?=\s|$|\))/g;
  const MONEY_RE = /€|eur|ganancia|importe|total|saldo|balance/i;
  const SKIP_INPUT = /buscar|search|usuario|user|email|correo|contrase|password|login|promo/i;

  const bookieKey = Object.keys(BOOKIES).find((k) => BOOKIES[k].host.test(location.hostname));
  if (!bookieKey) return;
  const bookie = BOOKIES[bookieKey];

  let cfg = null;
  let pending = null;
  let lastSent = '';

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
          const t = n.nodeValue;
          if (t.length > 24 || MONEY_RE.test(t) || !n.parentElement || !visible(n.parentElement)) continue;
          for (const m of t.matchAll(ODDS_IN_TEXT)) {
            const v = parseNum(m[1]);
            if (v > 1 && v >= lo && v <= hi) found.push({ v, two: /[.,]\d{2}$/.test(m[1]) });
          }
        }
        if (!found.length) continue;
        // Odds come with two decimals; "2.5" is more likely a line (Más de 2.5).
        const pool = found.some((f) => f.two) ? found.filter((f) => f.two).map((f) => f.v) : found.map((f) => f.v);
        const v = expected
          ? pool.reduce((a, b) => (Math.abs(b - expected) < Math.abs(a - expected) ? b : a))
          : pool[0];
        if (!best || level < best.level) best = { odds: v, level };
        break;
      }
    }
    return best && best.odds;
  }

  // What the extension sees here, for the popup's diagnostics.
  let lastStatus = '';
  function status(state, detail) {
    const s = JSON.stringify({ state, detail });
    if (s === lastStatus) return;
    lastStatus = s;
    chrome.storage.local.set({ bookieStatus: { state, detail, host: location.host, path: location.pathname, frame: window !== window.top, ts: Date.now() } });
  }

  // Short description of the page's inputs and odds-like figures near the
  // expected price, so a failure can be diagnosed without devtools.
  function survey(expected) {
    const inputs = [...document.querySelectorAll('input')].filter(visible).slice(0, 8).map((i) =>
      [i.type, i.placeholder, i.name, i.id, i.className].filter(Boolean).join(' / ').slice(0, 90));
    const odds = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode()) && odds.length < 8) {
      const t = n.nodeValue.trim();
      if (!t || t.length > 24 || !n.parentElement || !visible(n.parentElement)) continue;
      for (const m of t.matchAll(ODDS_IN_TEXT)) {
        const v = parseNum(m[1]);
        if (expected && Math.abs(v - expected) / expected < 0.4) {
          const p = n.parentElement;
          odds.push(t + '  <' + p.tagName.toLowerCase() + ' class="' + String(p.className).slice(0, 60) + '">');
          break;
        }
      }
    }
    return { inputs, odds };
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
    if (!pending || pending.bookie !== bookieKey || Date.now() - pending.ts > PENDING_MAX_AGE) {
      status('sin-enlace', pending ? 'enlace de hace más de 30 min o de otra casa' : 'no se ha pulsado ningún enlace de Retabet en OddsHub');
      return;
    }
    let odds = null;
    const known = bookie.read ? bookie.read(pending) : { none: true };
    if (known.odds) {
      odds = known.odds;
    } else if (known.mismatch) {
      status('otro-evento', 'el boleto no tiene el partido del enlace: ' + known.mismatch);
      return;
    } else if (known.suspended) {
      status('suspendida', 'selección suspendida en el boleto: ' + known.suspended);
      return;
    } else {
      odds = findSlipOdds(pending.price); // unknown layout: generic search
    }
    if (!odds) {
      if (window === window.top || document.querySelector('input')) status('buscando', survey(pending.price));
      return;
    }
    status('leida', 'cuota ' + odds + (known.event ? ' (' + known.event + ')' : ''));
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
