// Runs on the bookmakers (Retabet, PokerStars, Betfair, Luckia). Only READS the page: when you arrive from
// an OddsHub link, it finds the odds in the bet slip, works out the stake and
// hands it to the extension, which copies the amount to the clipboard and
// fills OddsHub's Track bet. It never types, clicks or changes anything here.
(() => {
  'use strict';

  const parseNum = (s) => parseFloat(String(s).replace(',', '.'));
  const eventIdOf = (href) => ((href || '').match(/\/(\d{5,})\/?(?:[?#]|$)/) || [])[1] || null;
  // Last path segment of a link, e.g. ".../suecia-division-2-femenina/ifk-goteborg-umea-ik"
  // -> "ifk-goteborg-umea-ik".
  function slugOf(href) {
    if (!href) return null;
    try {
      const segs = new URL(href, location.origin).pathname.toLowerCase().split('/').filter(Boolean);
      return segs.length ? decodeURIComponent(segs[segs.length - 1]) : null;
    } catch (e) {
      return null;
    }
  }

  // Retabet bet slip (real markup):
  //   li.ticket__item.jsl
  //     a.jt_bcEvento[href=".../<event id>"]
  //     li.ticket__option.jop[data-odd="1,27"][data-st="Active"]
  //     input.form__field_amount
  function retabetSelections() {
    const items = [...document.querySelectorAll('li.ticket__item.jsl, li.ticket__item--simple')];
    const sels = [];
    for (const it of items) {
      const opt = it.querySelector('.ticket__option[data-odd], [data-odd]');
      if (!opt) continue;
      const odds = parseNum(opt.getAttribute('data-odd') || opt.getAttribute('data-pr'));
      if (!(odds > 1)) continue;
      const link = it.querySelector('a[href*="/deportes/"], a.jt_bcEvento, a[href]');
      const eventId = eventIdOf(link && link.getAttribute('href'));
      sels.push({
        id: opt.getAttribute('data-i') || eventId + '|' + it.textContent.replace(/\s+/g, ' ').trim().slice(0, 80),
        odds,
        eventKey: eventId,
        event: link ? (link.title || link.textContent).trim() : '',
        active: !opt.getAttribute('data-st') || /active/i.test(opt.getAttribute('data-st')),
      });
    }
    return sels;
  }

  // PokerStars bet slip (real markup):
  //   div.ticket-card-item-theme
  //     a[href="/apuestas-deportivas/eventos-deportivos/<sport>/<league>/<event slug>"]
  //       div "Home"  div "Away"  span date
  //     span "3.00 "  button[data-qa="ticket-delete-<selection id>"]
  function pokerstarsSelections() {
    const sels = [];
    for (const del of document.querySelectorAll('button[data-qa^="ticket-delete-"]')) {
      const id = del.getAttribute('data-qa').slice('ticket-delete-'.length);
      // Odds: the figure right before the delete button.
      let odds = NaN;
      const cands = [del.previousElementSibling, ...(del.parentElement ? del.parentElement.querySelectorAll('span') : [])];
      for (const c of cands) {
        const m = c && c.textContent.trim().match(/^(\d{1,4}[.,]\d{1,3})$/);
        if (m) { odds = parseNum(m[1]); break; }
      }
      if (!(odds > 1)) continue;
      let card = del.closest('.ticket-card-item-theme');
      for (let el = del.parentElement, i = 0; !card && el && i < 8; i++, el = el.parentElement) {
        if (el.querySelector('a[href*="/apuestas-deportivas/"]')) card = el;
      }
      const link = card && card.querySelector('a[href*="/apuestas-deportivas/"], a[href]');
      const names = link ? [...link.querySelectorAll('div')].filter((d) => !d.querySelector('div'))
        .map((d) => d.textContent.trim()).filter(Boolean) : [];
      sels.push({
        id,
        odds,
        eventKey: slugOf(link && link.getAttribute('href')),
        event: names.join(' - ') || (link ? link.textContent.trim() : ''),
        active: !del.disabled,
      });
    }
    return sels;
  }

  // Betfair Sportsbook bet slip (real markup; class names are hashed, so it
  // goes by the inputs' labels):
  //   article ...-single
  //     span ...-title "Menos 3,5 Goles"   span ...-subtitle "... - Odense BK (W) - Koge (W)"
  //     input[aria-label="Cuotas"][value="1.90"]           (read-only)
  //     input#SIMPLE_SELECTION:[<market>-<selection>][aria-label="Cantidad apostada"]
  // OddsHub links Betfair to its home page only, so there is no event key.
  function betfairSelections() {
    const sels = [];
    for (const stake of document.querySelectorAll('input[aria-label="Cantidad apostada"], input[id^="SIMPLE_SELECTION"]')) {
      let box = stake.parentElement;
      for (let i = 0; box && i < 14 && !box.querySelector('input[aria-label="Cuotas"]'); i++) box = box.parentElement;
      const oddsIn = box && box.querySelector('input[aria-label="Cuotas"]');
      if (!oddsIn) continue;
      const odds = parseNum(oddsIn.value);
      if (!(odds > 1)) continue;
      // The selection's card: the outer <article> (title and odds live in it).
      const card = stake.closest('article') || box;
      const txt = (sel) => { const el = card.querySelector(sel); return el ? el.textContent.trim() : ''; };
      const event = [txt('[class*="-title"]'), txt('[class*="-subtitle"]')].filter(Boolean).join(' · ');
      sels.push({ id: stake.id || event, odds, eventKey: null, event, active: !oddsIn.disabled });
    }
    return sels;
  }

  // Luckia bet slip (real markup):
  //   div.lp-bs-pic
  //     a.lp-bs-pic__content[href=".../<event id>/"][title="Home vs Away"]
  //       .lp-bs-pic__market-name "Hándicap 0.5"   .lp-bs-pic__pic-name "América de Cali (-0.5)"
  //       span.lp-bs-pic__pic-value "1,57"
  //     span.lp-bs-pic__denied (hidden unless the pick is refused)
  //   input.lp-field_input_amount (one amount for the ticket)
  function luckiaSelections() {
    const sels = [];
    for (const pic of document.querySelectorAll('.lp-bs-pic')) {
      const val = pic.querySelector('.lp-bs-pic__pic-value');
      const odds = val ? parseNum(val.textContent.trim()) : NaN;
      if (!(odds > 1)) continue;
      const link = pic.querySelector('a.lp-bs-pic__content, a[href]');
      const eventId = eventIdOf(link && link.getAttribute('href'));
      const txt = (sel) => { const el = pic.querySelector(sel); return el ? el.textContent.trim() : ''; };
      const market = txt('.lp-bs-pic__market-name');
      const pick = txt('.lp-bs-pic__pic-name');
      const denied = pic.querySelector('.lp-bs-pic__denied');
      sels.push({
        id: eventId + '|' + market + '|' + pick,
        odds,
        eventKey: eventId,
        event: [link ? link.title || txt('.lp-bs-pic__team-name') : '', market, pick].filter(Boolean).join(' · '),
        active: !(denied && !denied.classList.contains('hidden')),
      });
    }
    return sels;
  }

  // sels: slip selections; old: ids that were already in the slip when the
  // OddsHub link was opened (leftovers, never copied).
  function pickSelection(p, sels, old) {
    if (!sels.length) return { none: true };
    const fresh = sels.filter((s) => !old.has(s.id));
    const key = bookie.eventKey(p);
    const ofEvent = (list) => (key ? list.filter((s) => s.eventKey === key) : list);
    // The selection of the event OddsHub linked to; if the link had no id,
    // the one whose odds are closest to OddsHub's price.
    const pool = ofEvent(fresh);
    if (!pool.length) {
      const left = ofEvent(sels);
      if (left.length) return { leftover: left[0].event || 'selección sin nombre' };
      return { mismatch: sels.map((s) => s.event + ' @ ' + s.odds).join(' | ') };
    }
    const best = p.price
      ? pool.reduce((a, b) => (Math.abs(b.odds - p.price) < Math.abs(a.odds - p.price) ? b : a))
      : pool[0];
    // Odds far from OddsHub's price mean another bet (without an event to
    // match) or another market of the same event.
    if (p.price && Math.abs(best.odds - p.price) / p.price > 0.35) {
      return { mismatch: best.event + ' @ ' + best.odds + ' (OddsHub ' + p.price + ')' };
    }
    if (!best.active) return { suspended: best.event };
    return { odds: best.odds, event: best.event };
  }

  // integer: the stake field takes no decimals. decimal: separator to copy.
  // eventKey(pending): how the OddsHub link identifies the event, comparable
  // with each slip selection's eventKey.
  const BOOKIES = {
    retabet: {
      host: /(^|\.)retabet\.es$/i, name: 'Retabet', integer: true,
      selections: retabetSelections,
      eventKey: (p) => p.eventId || eventIdOf(p.href),
      slipWidget: '.betslip__main, [data-sn="Betslip"], article.ticket',
    },
    pokerstars: {
      host: /(^|\.)pokerstars\.es$/i, name: 'PokerStars', integer: false, decimal: '.',
      selections: pokerstarsSelections,
      eventKey: (p) => slugOf(p.href),
      slipWidget: '[data-qa="biglietto_singola"], .ticket-card-item-theme',
    },
    luckia: {
      host: /(^|\.)luckia\.es$/i, name: 'Luckia', integer: false, decimal: ',',
      selections: luckiaSelections,
      eventKey: (p) => p.eventId || eventIdOf(p.href),
      slipWidget: '.lp-betslip__content, .lp-bs-pics',
    },
    betfair: {
      host: /(^|\.)betfair\.es$/i, name: 'Betfair', integer: false, decimal: '.',
      selections: betfairSelections,
      eventKey: () => null,
      slipWidget: 'input[aria-label="Cantidad apostada"], [class*="singlesScrollable"], [class*="betslip" i]',
      noGeneric: true, // the page gives nothing to tell the right figure apart
    },
  };
  // OddsHub's staking plan, as read by content.js from its settings panel.
  const PLAN_DEFAULTS = { bankroll: 100, kelly: 25, maxUnits: 2, unitValue: 0, currency: '' };
  let plan = { ...PLAN_DEFAULTS };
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

  // ---- Leftovers: what was already in the slip when the link was opened.
  // Collected during the first seconds the slip is visible after a new link
  // (shared across page loads through storage), then ignored. A leftover
  // that is removed from the slip stops being one, so re-adding it counts.
  const BASELINE_MS = 2500;
  let base = null; // { pendingTs, ids: Set, start, loaded, missing: Map }

  function ensureBase() {
    if (base && base.pendingTs === pending.ts) return base.loaded;
    const pts = pending.ts;
    base = { pendingTs: pts, ids: new Set(), start: null, loaded: false, missing: new Map(), created: Date.now() };
    chrome.storage.local.get('slipBaseline', (o) => {
      if (!base || base.pendingTs !== pts) return;
      const sb = o.slipBaseline;
      if (sb && sb.pendingTs === pts) {
        sb.ids.forEach((i) => base.ids.add(i));
        base.start = sb.start;
      }
      base.loaded = true;
    });
    return false;
  }

  function saveBase() {
    chrome.storage.local.set({ slipBaseline: { pendingTs: base.pendingTs, start: base.start, ids: [...base.ids] } });
  }

  // Returns true while still collecting (nothing is copied meanwhile).
  function updateBase(sels) {
    if (base.start == null) {
      if (!sels.length && !document.querySelector(bookie.slipWidget)) {
        // Slip not loaded yet; after a while assume an unknown layout and let
        // the generic search run.
        return Date.now() - base.created < 5000;
      }
      base.start = Date.now();
      saveBase();
    }
    const present = new Set(sels.map((s) => s.id));
    if (Date.now() - base.start <= BASELINE_MS) {
      const before = base.ids.size;
      present.forEach((i) => base.ids.add(i));
      if (base.ids.size !== before) saveBase();
      return true;
    }
    // Removed from the slip (missing twice in a row): no longer a leftover.
    let changed = false;
    for (const i of [...base.ids]) {
      if (present.has(i)) { base.missing.delete(i); continue; }
      const n = (base.missing.get(i) || 0) + 1;
      base.missing.set(i, n);
      if (n >= 2) { base.ids.delete(i); base.missing.delete(i); changed = true; }
    }
    if (changed) saveBase();
    return false;
  }

  function computeStake(odds) {
    const ev = odds / pending.fair - 1;
    const evCap = cfg.evCap > 0 ? cfg.evCap / 100 : Infinity;
    const kellyUnits = (plan.bankroll * plan.kelly) / 100;
    let units = ev > 0 ? (kellyUnits * Math.min(ev, evCap)) / (odds - 1) : 0;
    units = parseFloat(Math.min(units, plan.maxUnits).toFixed(2));
    // Unit value: OddsHub's "1 unit is worth", else the popup's (fallback).
    const uv = plan.unitValue > 0 ? plan.unitValue : cfg.unitValue;
    let euros = null;
    if (units > 0 && uv > 0) {
      const raw = units * uv;
      euros = bookie.integer
        ? Math.min(Math.round(raw), Math.floor(plan.maxUnits * uv + 1e-9))
        : parseFloat(raw.toFixed(2));
    }
    // Text to paste in the stake field.
    const copyText = euros == null ? null
      : bookie.integer ? String(euros) : euros.toFixed(2).replace('.', bookie.decimal || ',');
    return { ev, units, euros, copyText };
  }

  function tick() {
    if (!cfg || !cfg.enabled || !cfg.bookieCopy || document.hidden) return;
    if (!pending || pending.bookie !== bookieKey || Date.now() - pending.ts > PENDING_MAX_AGE) {
      status('sin-enlace', pending ? 'enlace de hace más de 30 min o de otra casa' : 'no se ha pulsado ningún enlace de ' + bookie.name + ' en OddsHub');
      return;
    }
    let odds = null;
    let known = { none: true };
    if (bookie.selections) {
      if (!ensureBase()) return;
      const sels = bookie.selections();
      if (updateBase(sels)) {
        status('esperando', 'mirando qué había ya en el boleto');
        return;
      }
      known = pickSelection(pending, sels, base.ids);
      if (known.none && (bookie.noGeneric || document.querySelector(bookie.slipWidget))) known = { empty: true };
    }
    if (known.odds) {
      odds = known.odds;
    } else if (known.leftover) {
      status('previa', 'ya estaba en el boleto antes de abrir el enlace: quítala y añádela de nuevo para copiar (' + known.leftover + ')');
      return;
    } else if (known.empty) {
      status('buscando', 'boleto vacío');
      return;
    } else if (known.mismatch) {
      status('otro-evento', 'el boleto no tiene la apuesta del enlace: ' + known.mismatch);
      return;
    } else if (known.suspended) {
      status('suspendida', 'selección suspendida en el boleto: ' + known.suspended);
      return;
    } else if (!bookie.noGeneric) {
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
        ev: s.ev, units: s.units, euros: s.euros, copyText: s.copyText,
        currency: plan.unitValue > 0 ? plan.currency || '€' : cfg.currency,
        ts: Date.now(), pendingTs: pending.ts,
      },
    });
  }

  const DEFAULTS = { unitValue: 0, currency: '€', enabled: true, evCap: 20, bookieCopy: true };
  const setPlan = (p) => { plan = { ...PLAN_DEFAULTS, ...(p || {}) }; };
  chrome.storage.sync.get(DEFAULTS, (c) => { cfg = c; });
  chrome.storage.local.get(['pendingBet', 'ohPlan'], (o) => { pending = o.pendingBet || null; setPlan(o.ohPlan); });
  chrome.storage.onChanged.addListener((ch, area) => {
    if (area === 'sync') for (const k of Object.keys(ch)) cfg && (cfg[k] = ch[k].newValue);
    if (area === 'local' && ch.ohPlan) { setPlan(ch.ohPlan.newValue); lastSent = ''; }
    if (area === 'local' && ch.pendingBet) { pending = ch.pendingBet.newValue || null; lastSent = ''; }
  });
  setInterval(tick, 700);
  // Copying needs a focused window: send the figure again when it gets focus.
  window.addEventListener('focus', () => { lastSent = ''; tick(); });
})();
