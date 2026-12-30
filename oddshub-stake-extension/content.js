// Apostar (OddsHub Stake Cap) — a watchdog on top of OddsHub's own staking plan.
//
// Everything OddsHub can do itself (max per bet, unit value, Kelly fraction)
// is left to OddsHub, so the site behaves the same on the phone without the
// extension. The extension only adds what OddsHub has no setting for:
//   - EV > evCap (20 %): the stake is recalculated as Kelly with EV set to the
//     cap, never above OddsHub's own stake (so its max per bet still holds);
//   - warnings for EV > evCap and odds > oddsWarn;
//   - Track bet: the same recalculation in the Stake input, and a money box.
// The staking plan (bankroll, Kelly fraction, max per bet, unit value) is read
// from OddsHub's Settings → Staking plan panel whenever it is open.
//
// Rows are handled through text nodes only, so nothing depends on the site's
// class names and no elements are inserted into the table.
(() => {
  'use strict';

  const DEFAULTS = { unitValue: 0, currency: '€', enabled: true, evCap: 20, evMin: 5, evMinHigh: 10, oddsWarn: 5, bookieCopy: true, autoTrack: true,
    cardsRule: true, cardsRuleStake: true, checkOdds: true, checkMins: 3 };
  let cfg = { ...DEFAULTS };

  // OddsHub's staking plan, read from its settings panel (see readPlanPanel).
  const PLAN_DEFAULTS = { bankroll: 100, kelly: 25, maxUnits: 2, unitValue: 0, currency: '' };
  let plan = { ...PLAN_DEFAULTS };
  const kellyUnits = () => (plan.bankroll * plan.kelly) / 100;
  // Unit value: OddsHub's "1 unit is worth", else the popup's (fallback).
  const unitValue = () => (plan.unitValue > 0 ? plan.unitValue : cfg.unitValue);
  const currency = () => (plan.unitValue > 0 ? plan.currency || '€' : cfg.currency);
  // The unit's money when a bet was placed: an open bet placed at 6 €/u is
  // still 6 € a unit after the unit goes up to 7 (as in "Casas y saldos":
  // the changes typed there, then the ones seen in OddsHub's staking plan).
  const DEFAULT_TIMELINE = [{ from: '2026-11-10 00:00', eur: 5 }, { from: '2026-11-21 08:00', eur: 6 }];
  const unitLog = { history: [], timeline: null };
  try {
    chrome.storage.local.get(['unitHistory', 'unitTimeline'], (o) => {
      unitLog.history = o.unitHistory || []; unitLog.timeline = o.unitTimeline || null;
    });
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area !== 'local') return;
      if (ch.unitHistory) unitLog.history = ch.unitHistory.newValue || [];
      if (ch.unitTimeline) unitLog.timeline = ch.unitTimeline.newValue || null;
    });
  } catch (e) { /* orphaned */ }
  const p2 = (n) => String(n).padStart(2, '0');
  const minuteOf = (d) => d.getFullYear() + '-' + p2(d.getMonth() + 1) + '-' + p2(d.getDate()) + ' ' + p2(d.getHours()) + ':' + p2(d.getMinutes());
  function unitAt(placed) {             // placed: "YYYY-MM-DD HH:MM"; unknown -> today's unit
    const now = unitValue();
    if (!placed || !(now > 0)) return now;
    const manual = [...(unitLog.timeline || DEFAULT_TIMELINE)].sort((a, b) => a.from.localeCompare(b.from));
    const lastFrom = manual.length ? manual[manual.length - 1].from : '';
    const seen = unitLog.history.slice(1)         // the first entry is the first read, not a change
      .map((x) => ({ from: minuteOf(new Date(x.ts)), eur: x.unit })).filter((x) => x.from > lastFrom);
    let v = now;
    for (const e of [...manual, ...seen]) if (e.from <= placed && e.eur > 0) v = e.eur;
    return v;
  }
  const placedOf = (cell) => {
    const el = cell ? [...cell.querySelectorAll('[title]')].find((e) => /placed/i.test(e.textContent)) : null;
    return placedKey(el && el.getAttribute('title'));
  };

  // text node -> { original, written, key }
  const touched = new Map();

  const STAKE_ONLY_RE = /^\s*stake\s*:?\s*$/i;                      // "stake"
  const STAKE_INLINE_RE = /(stake\s*:?\s*)(\d+(?:[.,]\d+)?)(\s*u\b)/i; // "stake 2.95u"
  const NUM_U_RE = /^(\s*)(\d+(?:[.,]\d+)?)(\s*u\s*)$/i;           // "2.95u"
  const NUM_RE = /^(\s*)(\d+(?:[.,]\d+)?)(\s*)$/;                    // "2.95" (+ "u" node)
  const U_RE = /^\s*u\s*$/i;
  const EV_RE = /([+-]\d+(?:[.,]\d+)?)\s*%/;                         // "+5.6%"
  const EV_VS_FAIR_RE = /([+-]?\d+(?:[.,]\d+)?)\s*%\s*vs\.?\s*fair/i; // "+6.5% vs fair price"
  const FAIR_RE = /fair\s*:?\s*(\d+(?:[.,]\d+)?)/i;                  // "fair 4.26"
  const ODDS_LABEL_RE = /^\s*odds(\s+taken)?\s*:?\s*$/i;
  const NUM_VALUE_RE = /^\s*\d+(?:[.,]\d+)?\s*$/;
  // NOTE: text written by this script must never contain "%" or "fair",
  // otherwise it would be read back as row context.

  function parseNum(s) {
    return parseFloat(String(s).replace(',', '.'));
  }

  function fmt(value, sample = '.', decimals = 2) {
    const out = String(parseFloat(value.toFixed(decimals)));
    return String(sample).includes(',') ? out.replace('.', ',') : out;
  }

  // Money next to the stake: OddsHub only shows it once a bet is tracked, so
  // the extension adds it in the rows and in Track bet (rounded to 0.1).
  function money(units, sample) {
    const uv = unitValue();
    return uv > 0 ? ' · ' + fmt(units * uv, sample, 2) + currency() : '';
  }

  // Decimals OddsHub used for a stake ("1.5" -> 1, "2.95" or "2" -> 2).
  function decimalsOf(numStr) {
    const d = (String(numStr).split(/[.,]/)[1] || '').length;
    return d === 1 ? 1 : 2;
  }

  // A money figure OddsHub may show next to the stake ("(€10)", "10 €").
  const MONEY_RE = /([€$£])\s?(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s?([€$£])/;
  function rescaleMoney(text, factor) {
    return text.replace(MONEY_RE, (all, s1, n1, n2, s2) => {
      const n = n1 || n2;
      const v = fmt(parseNum(n) * factor, n, 2);
      return s1 ? s1 + (all.includes(s1 + ' ') ? ' ' : '') + v : v + (all.includes(' ' + s2) ? ' ' : '') + s2;
    });
  }

  // ---------- sizing ----------

  // the minimum EV at these odds (%): long odds ask for more
  const evMinAt = (odds) => (odds > 3 + 1e-9 ? Math.max(cfg.evMin, cfg.evMinHigh) : cfg.evMin);
  function evCapFrac() {
    return cfg.evCap > 0 ? cfg.evCap / 100 : Infinity;
  }

  // site: stake in units as OddsHub computed it (its max per bet already
  // applied). ctx: { ev, odds } or null. Only EV above the cap changes it:
  // Kelly with EV set to the cap, computed from the odds (scaling OddsHub's
  // stake would be wrong once OddsHub has capped it), and never above
  // OddsHub's own stake, so its max per bet still holds.
  function sizeStake(site, ctx, decimals = 2) {
    let target = site;
    const evCapped = !!(ctx && ctx.ev > evCapFrac());
    if (evCapped) {
      const k = ctx.odds > 1 ? (kellyUnits() * evCapFrac()) / (ctx.odds - 1) : (site * evCapFrac()) / ctx.ev;
      target = Math.min(site, parseFloat(k.toFixed(decimals)));
    }
    // PokerStars' cards (ctx.siteEv: OddsHub's EV, ctx.ev: under PokerStars'
    // count): Kelly at the same odds goes with the EV, so the stake shrinks
    // with it, and to nothing without EV. Never raised.
    if (ctx && ctx.siteEv > 0 && cfg.cardsRuleStake !== false) {
      const k = ctx.ev <= 0 ? 0 : parseFloat((site * Math.min(ctx.ev, evCapFrac()) / ctx.siteEv).toFixed(decimals));
      target = Math.min(target, k);
    }
    return { site, target, evCapped, adjusted: target < site - 0.005 };
  }

  function warnings(ctx) {
    if (!ctx) return '';
    const w = [];
    if (ctx.cardsFair) w.push(ctx.ev <= 0 ? 'sin EV en PokerStars' : 'fair PokerStars ' + fmt(ctx.cardsFair, '.', 2));   // the EV itself: big, next to OddsHub's
    if (ctx.ev > evCapFrac()) w.push('EV>' + cfg.evCap);
    const evMin = evMinAt(ctx.odds);
    if (!ctx.cardsFair && evMin > 0 && ctx.ev < evMin / 100 - 1e-9) w.push('EV<' + evMin);
    if (cfg.oddsWarn > 0 && ctx.odds > cfg.oddsWarn + 0.005) w.push('cuota>' + cfg.oddsWarn);
    return w.length ? ' ⚠ ' + w.join(' ') : '';
  }

  function describe(s, ctx) {
    const parts = ['OddsHub: ' + fmt(s.site) + 'u'];
    if (ctx && ctx.cardsFair) parts.push('PokerStars cuenta las rojas una menos que Pinnacle: fair ≈ ' + fmt(ctx.cardsFair, '.', 3) +
      ', EV ' + fmt(ctx.ev * 100, '.', 1) + '% (OddsHub ' + fmt(ctx.siteEv * 100, '.', 1) + '%) → ' + fmt(s.target) + 'u');
    if (ctx && ctx.under) parts.push('«Menos» en PokerStars: fair ≈ ' + fmt(ctx.under.fair, '.', 3) + ', EV ' +
      fmt(ctx.under.ev * 100, '.', 1) + '%, más que el ' + fmt(ctx.ev * 100, '.', 1) + '% de OddsHub (el stake no se sube)');
    if (s.evCapped) parts.push('EV ' + fmt(ctx.ev * 100, '.', 1) + '% → stake calculado con EV ' + cfg.evCap + '%: ' + fmt(s.target) + 'u');
    if (ctx && cfg.oddsWarn > 0 && ctx.odds > cfg.oddsWarn + 0.005) parts.push('cuota ' + fmt(ctx.odds) + ' > ' + cfg.oddsWarn);
    if (ctx && evMinAt(ctx.odds) > 0 && ctx.ev < evMinAt(ctx.odds) / 100 - 1e-9) parts.push('EV por debajo del mínimo (' + evMinAt(ctx.odds) + ')');
    return 'Stake ' + parts.join(' · ');
  }

  function ctxKey(ctx) {
    return ctx ? ctx.ev.toFixed(4) + '|' + ctx.odds.toFixed(3) + (ctx.cardsFair ? '|c' + (cfg.cardsRuleStake !== false) : '') +
      (ctx.under ? '|u' + ctx.under.ev.toFixed(4) : '') + '|m' + evMinAt(ctx.odds) : '-';
  }

  // ---------- text-node bookkeeping ----------

  function nextTextNodes(walker, n) {
    const out = [];
    while (out.length < n) {
      const t = walker.nextNode();
      if (!t) break;
      if (t.nodeValue.trim() === '') continue;
      out.push(t);
    }
    return out;
  }

  function clearMarks(el) {
    el.removeAttribute('data-osc-capped');
    el.removeAttribute('data-osc-warn');
    el.removeAttribute('data-osc-money');
    el.removeAttribute('data-osc-warntext');
    if (el.parentElement) el.parentElement.removeAttribute('data-osc-warntext');
    if (el.title && el.title.startsWith('Stake OddsHub:')) el.removeAttribute('title');
  }

  function markParent(node, s, ctx) {
    const el = node.parentElement;
    if (!el) return;
    clearMarks(el);
    if (!s) return;
    if (s.adjusted) el.setAttribute('data-osc-capped', '1');
    if (warnings(ctx)) el.setAttribute('data-osc-warn', '1');
    if (s.adjusted || warnings(ctx)) el.title = describe(s, ctx);
  }

  // Terminal rows: the money to bet is shown bigger, and the warnings after it,
  // through CSS (::after with the text in an attribute), so no element is
  // added to OddsHub's table. Money on the stake's element, warnings on the
  // element around it (so they come after the money).
  function decorateRow(node, moneyStr, ctx) {
    const el = node.parentElement;
    if (!el) return;
    markCardsEv(el, ctx);
    const warn = warnings(ctx).replace(/^\s+/, '');
    const gp = el.parentElement;
    const host = gp && gp !== document.body && !/^(TR|TBODY|TABLE)$/.test(gp.tagName) ? gp : null;
    if (moneyStr || (warn && !host)) el.setAttribute('data-osc-money', [moneyStr, host ? '' : warn].filter(Boolean).join(' '));
    if (warn && host) host.setAttribute('data-osc-warntext', warn);
  }

  // PokerStars' cards, next to OddsHub's EV (the "+14.8%" the stake comes
  // from, not another figure of the row such as "sharp +2.8%"):
  // - "Más": OddsHub's EV crossed out in red and, after it, the EV with
  //   PokerStars' count and whether it reaches your minimum EV:
  //   "✓ EV en PokerStars +10.3% · llega al 7%" (green) or "✗ … no llega" (red);
  // - "Menos": a small green "▲ EV en PokerStars +18.2% (mayor)".
  // The explanation on hover. Through attributes and CSS, like the money.
  const EV_ONLY_RE = /^\s*[+-]\d+(?:[.,]\d+)?\s*%\s*$/;
  const PS_TIP = 'PokerStars cuenta las tarjetas distinto que Pinnacle (de donde sale el fair de OddsHub): ' +
    'allí una roja vale 1 (máx. 2 por jugador) y en Pinnacle 2.';
  function signed(v, d) {
    return (v > 0 ? '+' : v < 0 ? '−' : '') + fmt(Math.abs(v), '.', d) + '%';
  }
  function clearCardsEv(e) {
    e.removeAttribute('data-osc-psev'); e.removeAttribute('data-osc-pstone');
    e.removeAttribute('data-osc-fairps'); e.removeAttribute('data-osc-fairtone');
    if (e.hasAttribute('data-osc-fairtitle')) {           // the site's own title back
      const t = e.getAttribute('data-osc-fairtitle');
      if (t) e.title = t; else e.removeAttribute('title');
      e.removeAttribute('data-osc-fairtitle');
    } else if (e.title && e.title.startsWith('PokerStars cuenta')) e.removeAttribute('title');
  }
  // OddsHub's fair figures in the row ("fair 2.61" under the EV, the "2.61"
  // column): the real one shown instead, red ("Más") or green ("Menos"),
  // through CSS (the site's number stays in the page, hidden, so the row is
  // still read with OddsHub's fair).
  function markCardsFair(tr, siteFair, psFair, tone) {
    const out = [];
    const w = document.createTreeWalker(tr, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      const t = siteText(n).trim();
      if (!NUM_VALUE_RE.test(t) || Math.abs(parseNum(t) - siteFair) > 0.0051) continue;
      const el = n.parentElement;
      const prev = (n.previousSibling && n.previousSibling.textContent) || (el.previousSibling && el.previousSibling.textContent) || '';
      if (!el.hasAttribute('data-osc-fairtitle') && !el.closest('[title="Value above this price"]') && !/fair\s*$/i.test(prev)) continue;
      if (!el.hasAttribute('data-osc-fairtitle')) el.setAttribute('data-osc-fairtitle', el.title || '');
      el.setAttribute('data-osc-fairps', fmt(psFair, t, 2));
      el.setAttribute('data-osc-fairtone', tone);
      el.title = 'Fair con la regla de tarjetas de PokerStars: ' + fmt(psFair, t, 3) + ' (OddsHub/Pinnacle: ' + t + ')';
      out.push(el);
    }
    return out;
  }
  function markCardsEv(el, ctx) {
    const tr = el.closest('tr');
    if (!tr) return;
    const had = [...tr.querySelectorAll('[data-osc-psev],[data-osc-fairps]')];
    const ps = ctx && (ctx.cardsFair ? 'over' : ctx.under ? 'under' : null);
    if (!ps) { had.forEach(clearCardsEv); return; }
    const siteEv = (ps === 'over' ? ctx.siteEv : ctx.ev) * 100;
    let evEl = null;
    const w = document.createTreeWalker(tr, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n && !evEl; n = w.nextNode()) {
      const t = siteText(n);
      if (EV_ONLY_RE.test(t) && Math.abs(parseNum(t.replace('%', '').trim()) - siteEv) < 0.051) evEl = n.parentElement;
    }
    const siteFair = ctx.fair || ctx.odds / (1 + siteEv / 100);
    const fairEls = markCardsFair(tr, siteFair, ps === 'over' ? ctx.cardsFair : ctx.under.fair, ps === 'over' ? 'bad' : 'up');
    had.forEach((e) => { if (e !== evEl && !fairEls.includes(e)) clearCardsEv(e); });
    if (!evEl) return;
    const min = evMinAt(ctx.odds);
    let text, tone, tip;
    if (ps === 'over') {
      const v = ctx.ev * 100;
      const ok = v > 0 && v >= min - 1e-9;
      text = (ok ? '✓' : '✗') + ' EV en PokerStars ' + signed(v, 1) +
        (v <= 0 ? ' · sin EV' : min ? (ok ? ' · llega al ' : ' · no llega al ') + min + '%' : '') + ' ⓘ';
      tone = ok ? 'ok' : 'bad';
      tip = PS_TIP + ' Con su regla el «Más» sale menos veces: fair ≈ ' + fmt(ctx.cardsFair, '.', 3) +
        ' en vez de ' + fmt(ctx.odds / (1 + ctx.siteEv), '.', 3) + ', EV ' + signed(v, 1) + ' en vez de ' + signed(siteEv, 1) + '.' +
        (min ? ' Tu EV mínimo: ' + min + '% → ' + (ok ? 'sí llega.' : 'no llega.') : '') +
        (cfg.cardsRuleStake !== false ? ' El stake va con ese EV.' : '');
    } else {
      const v = ctx.under.ev * 100;
      text = '▲ EV en PokerStars ' + signed(v, 1) + ' (mayor) ⓘ';
      tone = 'up';
      tip = PS_TIP + ' Con su regla el «Menos» sale más veces: fair ≈ ' + fmt(ctx.under.fair, '.', 3) +
        ' en vez de ' + fmt(ctx.odds / (1 + ctx.ev), '.', 3) + ', EV ' + signed(v, 1) + ' en vez de ' + signed(siteEv, 1) +
        '. El stake es el de OddsHub (no se sube).';
    }
    evEl.setAttribute('data-osc-psev', text);
    evEl.setAttribute('data-osc-pstone', tone);
    evEl.title = tip;
  }

  // OddsHub redraws parts of a row (the EV, the fair) while the stake stays:
  // put the PokerStars marks back when they are gone.
  function keepCardsEv(node, ctx) {
    if (!ctx || !(ctx.cardsFair || ctx.under) || !node.parentElement) return;
    const tr = node.parentElement.closest('tr');
    if (tr && (!tr.querySelector('[data-osc-psev]') || !tr.querySelector('[data-osc-fairps]'))) markCardsEv(node.parentElement, ctx);
  }

  // Money to bet for a row ("7€"), or '' without a unit value.
  function moneyAttr(units, sample) {
    const uv = unitValue();
    return uv > 0 ? fmt(units * uv, sample, 1) + currency() : '';
  }

  function isOurs(node) {
    const rec = touched.get(node);
    return !!rec && rec.written === node.nodeValue;
  }

  // The site's own text for a node, even if we have rewritten it.
  function siteText(node) {
    return isOurs(node) ? touched.get(node).original : node.nodeValue;
  }

  function upToDate(node, key) {
    return isOurs(node) && touched.get(node).key === key;
  }

  function writeNode(node, newValue, key) {
    const original = siteText(node);
    if (newValue !== node.nodeValue) node.nodeValue = newValue;
    touched.set(node, { original, written: newValue, key });
  }

  // ---------- terminal rows ----------

  // EV and odds of the row a "stake" text belongs to: the closest ancestor
  // holding a single "stake" plus "+X%" and "fair Y". Odds = fair * (1 + EV).
  function rowContext(node) {
    let el = node.parentElement;
    for (let i = 0; el && el !== document.body && i < 6; i++, el = el.parentElement) {
      const t = el.textContent;
      if ((t.match(/stake/gi) || []).length > 1) return null;
      const e = t.match(EV_RE);
      const f = t.match(FAIR_RE);
      if (e && f) {
        const ev = parseNum(e[1]) / 100;
        const fair = parseNum(f[1]);
        if (!isFinite(ev) || !(fair > 1)) return null;
        const odds = fair * (1 + ev);
        return cardsContext(node, ev, odds, fair) || { ev, odds };
      }
    }
    return null;
  }

  // A PokerStars card points bet (OddsHub "Over 5.5 Bookings"): its EV under
  // PokerStars' count (cardsrule.js), so a bet with none there needs no
  // visit to PokerStars. From the row's Track button: "Track: <bet> at <casa>".
  // "Más": ev is PokerStars' (the stake goes with it). "Menos": ev stays
  // OddsHub's (nothing is raised) and under.ev is PokerStars', only shown.
  function cardsContext(node, ev, odds, fair) {
    if (cfg.cardsRule === false || typeof OHCards === 'undefined') return null;
    const tr = node.parentElement && node.parentElement.closest('tr');
    if (!tr) return null;
    const track = [...tr.querySelectorAll('[aria-label]')].map((b) => b.getAttribute('aria-label')).find((l) => /^track:/i.test(l));
    if (!track) return null;
    const t = track.replace(/^track:\s*/i, '');
    const at = t.toLowerCase().lastIndexOf(' at ');
    if (at < 0 || !/pokerstars/i.test(t.slice(at))) return null;
    const ct = OHCards.parse(t.slice(0, at));
    if (!ct) return null;
    const f = OHCards.fair(ct.side, ct.line, ct.team, fair);
    if (!f) return null;
    if (ct.side === 'under') return f < fair - 0.0005 ? { ev, odds, fair, under: { ev: odds / f - 1, fair: f } } : null;
    if (f <= fair) return null;
    return { ev: odds / f - 1, odds, fair, siteEv: ev, cardsFair: f };
  }

  // OddsHub lists 888Sport and Betfair twice: «888Sport ES» / «Betfair ES» (their link: the
  // casa's home page) and «888Sport» / «Betfair Sportsbook» (their link: the match). One row
  // per bet: the ES one stays, the other is hidden, and the ES link opens the other's match.
  const TWIN_OF = { '888Sport': '888Sport ES', 'Betfair Sportsbook': 'Betfair ES' };
  const twinLinks = new Map();      // the ES row's data-row -> its twin's match link
  function mergeTwins() {
    const rows = document.querySelectorAll('tr[data-row]');
    if (!rows.length) return;
    const ids = new Set([...rows].map((tr) => tr.getAttribute('data-row')));
    for (const tr of rows) {
      const id = tr.getAttribute('data-row');
      const cut = id.lastIndexOf('|');
      const es = TWIN_OF[id.slice(cut + 1)];
      let hide = false;
      if (es) {
        const twinId = id.slice(0, cut + 1) + es;
        const a = tr.querySelector('a[data-testid="bet-at"]');
        if (a && /^https?:/i.test(a.href)) twinLinks.set(twinId, a.href);
        hide = ids.has(twinId);
      }
      if (hide !== tr.hasAttribute('data-osc-twin')) {
        if (hide) tr.setAttribute('data-osc-twin', '1'); else tr.removeAttribute('data-osc-twin');
      }
    }
    while (twinLinks.size > 2000) twinLinks.delete(twinLinks.keys().next().value);
    mergeKambi(rows);
  }

  // Paf, Speedybet and LeoVegas are the same platform with the same prices: the same bet at them is
  // one row, the best price's, with a button for each of the others beside its link (it presses the
  // hidden row's own link). Their names are in attributes: this script reads the row's text.
  const KAMBI_BOOK = /^(paf|speedybet|leovegas)( es)?$/i;
  const rowLink = (tr) => tr.querySelector('a[data-testid="bet-at"]');
  const rowParts = (tr) => { const id = tr.getAttribute('data-row'), cut = id.lastIndexOf('|'); return { id, bet: id.slice(0, cut), book: id.slice(cut + 1) }; };
  const priceIn = (a) => parseNum(a.getAttribute('data-price') || (a.querySelector('[data-price]') || a).getAttribute('data-price') || (a.textContent.match(/\d+[.,]\d+/g) || []).pop() || '');
  // OddsHub may list the same bet at the same casa many times: its first row counts, the rest are
  // hidden (repeated). The same id in another match (two duels of one skier) is another bet.
  const casaOf = (book) => book.replace(/ ES$/i, '').toLowerCase();
  const matchIn = (tr) => { for (const e of tr.querySelectorAll('[aria-label]')) { const m = e.getAttribute('aria-label').match(/price for (.+)$/i); if (m) return m[1].trim(); } return ''; };
  let repeated = new Set(), kinButtons = new Map();        // rows not counted; merged row -> its casa's button
  function mergeKambi(rows) {
    const bets = new Map(), others = new Map(), hidden = new Set(), copies = new Set(), buttons = new Map();
    for (const tr of rows) {
      const p = rowParts(tr), a = !tr.hasAttribute('data-osc-twin') && KAMBI_BOOK.test(p.book) && rowLink(tr);
      if (!a) continue;
      const bet = p.bet + '\n' + matchIn(tr);
      if (!bets.has(bet)) bets.set(bet, []);
      const list = bets.get(bet);
      if (list.some((x) => casaOf(x.book) === casaOf(p.book))) { copies.add(tr); hidden.add(tr); continue; }
      list.push({ tr, a, ...p, price: priceIn(a) || 0 });
    }
    for (const list of bets.values()) {
      if (list.length < 2) continue;
      list.sort((x, y) => y.price - x.price);              // (the same price: as OddsHub orders them)
      others.set(list[0].tr, list);
      for (const x of list.slice(1)) hidden.add(x.tr);
    }
    for (const tr of rows) {
      if (hidden.has(tr) !== tr.hasAttribute('data-osc-kin')) tr.toggleAttribute('data-osc-kin', hidden.has(tr));
      const list = others.get(tr), was = tr.querySelector('span[data-osc="kambi"]');
      if (!list) { if (was) was.remove(); continue; }
      const key = list.map((x) => x.id + '@' + x.price).join('/');
      const known = (box) => [...box.children].forEach((b, i) => { b.oscRow = list[i + 1].tr; buttons.set(b.oscRow, b); });
      if (was && was.dataset.key === key && was.previousElementSibling === list[0].a) { known(was); continue; }
      if (was) was.remove();
      const box = document.createElement('span');
      box.setAttribute('data-osc', 'kambi');
      box.dataset.key = key;
      for (const x of list.slice(1)) {
        const b = document.createElement('button'), name = x.book.replace(/ ES$/, '');
        b.type = 'button';
        b.setAttribute('data-osc', 'kambi');
        b.dataset.row = x.id;
        b.setAttribute('data-osc-label', name + (x.price > 1 && x.price !== list[0].price ? ' ' + fmt(x.price) : ''));
        b.title = 'Apostar en ' + name;
        b.setAttribute('aria-label', b.title);
        b.addEventListener('click', (e) => {
          e.preventDefault(); e.stopPropagation();
          const there = b.oscRow && b.oscRow.isConnected ? b.oscRow : [...document.querySelectorAll('tr[data-row]')].find((r) => r.getAttribute('data-row') === x.id && matchIn(r) === matchIn(x.tr));
          const a = there && rowLink(there);
          if (a) a.click();
        });
        box.append(b);
      }
      known(box);
      list[0].a.insertAdjacentElement('afterend', box);
    }
    repeated = copies; kinButtons = buttons;
  }
  // the ES row's link: its twin's match (888sport.com is then sent to 888sport.es)
  function twinLink(el) {
    if (!el.matches('a[data-testid="bet-at"]')) return;
    const tr = el.closest('tr[data-row]');
    const deep = tr && twinLinks.get(tr.getAttribute('data-row'));
    if (deep) el.href = deep;
  }

  function scan() {
    if (!cfg.enabled || !document.body) return;
    try { mergeTwins(); } catch (e) { /* next time */ }
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) =>
        n.parentElement && /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/.test(n.parentElement.tagName)
          ? NodeFilter.FILTER_REJECT
          : NodeFilter.FILTER_ACCEPT,
    });

    let node;
    while ((node = walker.nextNode())) {
      const src = siteText(node);
      if (!/stake/i.test(src)) continue;

      // Case 1: "stake 2.95u" in a single text node.
      const m = src.match(STAKE_INLINE_RE);
      if (m) {
        const ctx = rowContext(node);
        const key = ctxKey(ctx) + '|' + m[2];
        if (upToDate(node, key)) { keepCardsEv(node, ctx); continue; }
        const s = sizeStake(parseNum(m[2]), ctx, decimalsOf(m[2]));
        if (!isFinite(s.site)) continue;
        const at = src.search(STAKE_INLINE_RE) + m[0].length;
        let rest = src.slice(at);
        if (s.adjusted && s.site > 0) rest = rescaleMoney(rest, s.target / s.site);
        const own = MONEY_RE.test(rest) ? '' : moneyAttr(s.target, m[2]); // only if OddsHub shows none
        const text = src.slice(0, at - m[0].length) + m[1] + fmt(s.target, m[2]) + m[3] + rest.replace(/\s+$/, '');
        writeNode(node, text, key);
        markParent(node, s, ctx);
        decorateRow(node, own, ctx);
        continue;
      }

      // The remaining cases start from a bare "stake" label.
      if (!STAKE_ONLY_RE.test(src)) continue;
      if (!isOurs(node) && rewriteAfterLabel(node)) continue;
      rewriteInputLabel(node);
    }
  }

  // Case 2: "stake" label followed by the number in later text node(s).
  function rewriteAfterLabel(node) {
    const probe = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    probe.currentNode = node;
    const [a, b, c] = nextTextNodes(probe, 3);
    if (!a) return false;
    const aSrc = siteText(a);

    let mm = aSrc.match(NUM_U_RE);
    const split = !mm && b && U_RE.test(siteText(b)) && (mm = aSrc.match(NUM_RE));
    if (!mm) return false;

    const ctx = rowContext(node);
    const key = ctxKey(ctx) + '|' + mm[2];
    if (upToDate(a, key)) { keepCardsEv(a, ctx); return true; }
    const s = sizeStake(parseNum(mm[2]), ctx, decimalsOf(mm[2]));
    if (!isFinite(s.site)) return false;
    // OddsHub's money figure, if it sits in the next text node: rescale it too.
    const moneyNode = split ? c : b;
    const siteMoney = !!(moneyNode && MONEY_RE.test(siteText(moneyNode)) && siteText(moneyNode).length < 24);
    const own = siteMoney ? '' : moneyAttr(s.target, mm[2]);
    if (siteMoney) {
      const src = siteText(moneyNode);
      writeNode(moneyNode, s.adjusted && s.site > 0 ? rescaleMoney(src, s.target / s.site) : src, key);
    }
    if (split) {
      // "2.95" + "u" in separate text nodes: extras go after the "u".
      writeNode(a, mm[1] + fmt(s.target, mm[2]) + mm[3], key);
      writeNode(b, siteText(b), key);
    } else {
      writeNode(a, mm[1] + fmt(s.target, mm[2]) + mm[3].replace(/\s+$/, ''), key);
    }
    markParent(a, s, ctx);
    decorateRow(a, own, ctx);
    return true;
  }

  // ---------- Track bet dialog ----------

  const INPUT_SEL = 'input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([data-osc])';

  // The <input> a text label belongs to (label above or beside its field).
  function findInputForLabel(labelNode) {
    let el = labelNode.parentElement;
    for (let i = 0; el && i < 4; i++, el = el.parentElement) {
      const inputs = [...el.querySelectorAll(INPUT_SEL)].filter(
        (inp) => labelNode.compareDocumentPosition(inp) & Node.DOCUMENT_POSITION_FOLLOWING
      );
      if (inputs.length === 1) return inputs[0];
      if (inputs.length > 1) {
        // Labels row + inputs row: pick the input at the label's position.
        const labels = el.querySelectorAll('label');
        const idx = [...labels].findIndex((l) => l.contains(labelNode));
        return labels.length === inputs.length && idx >= 0 ? inputs[idx] : inputs[0];
      }
    }
    return null;
  }

  function findLabelText(container, re) {
    const w = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) if (re.test(siteText(n))) return n;
    return null;
  }

  // EV and odds inside the dialog. EV: the site's "+X% vs fair price", or
  // odds taken / "fair Y". Odds: the "Odds taken" input.
  function dialogContext(stakeInput) {
    // OddsHub's Track bet uses fixed ids: track-odds / track-stake.
    const byId = stakeInput.id === 'track-stake' && document.getElementById('track-odds');
    if (byId) {
      const box = byId.closest('[role=dialog]') || byId.parentElement.parentElement.parentElement;
      const fair = dialogFair(byId.parentElement);
      const odds = parseNum(byId.value);
      const e = (box ? box.textContent : '').match(EV_VS_FAIR_RE);
      let ev = e ? parseNum(e[1]) / 100 : NaN;
      if (!isFinite(ev) && odds > 1 && fair > 1) ev = odds / fair - 1;
      if (isFinite(ev)) return { ev, odds: odds > 1 ? odds : fair * (1 + ev), fair, oddsInput: byId };
    }
    let el = stakeInput.parentElement;
    for (let i = 0; el && el !== document.body && i < 8; i++, el = el.parentElement) {
      const oddsLabel = findLabelText(el, ODDS_LABEL_RE);
      if (!oddsLabel) continue;
      const oddsInput = findInputForLabel(oddsLabel);
      const odds = oddsInput && oddsInput !== stakeInput ? parseNum(oddsInput.value) : NaN;
      const t = el.textContent;
      const e = t.match(EV_VS_FAIR_RE);
      const fair = dialogFair(el);
      let ev = e ? parseNum(e[1]) / 100 : NaN;
      if (!isFinite(ev) && odds > 1 && fair > 1) ev = odds / fair - 1;
      if (!isFinite(ev)) return null;
      return { ev, odds: odds > 1 ? odds : fair > 1 ? fair * (1 + ev) : 0, fair, oddsInput };
    }
    return null;
  }

  // "fair Y" of the dialog: usually in its header, above the fields block.
  function dialogFair(el) {
    for (let i = 0; el && el !== document.body && i < 8; i++, el = el.parentElement) {
      const t = el.textContent;
      if ((t.match(/stake/gi) || []).length > 1) break;
      const f = t.match(FAIR_RE);
      if (f) return parseNum(f[1]);
    }
    return NaN;
  }

  // stake input -> { ours, user, site, ev, sizing }
  //   ours: value this script wrote; user: value typed by the user (kept as is);
  //   site: OddsHub's own stake behind `ours`.
  const stakeRecs = new Map();

  function stakeRec(input) {
    let rec = stakeRecs.get(input);
    if (!rec) stakeRecs.set(input, (rec = { ours: null, user: null, site: null, ev: null, sizing: null }));
    return rec;
  }

  function setSiteInput(input, value) {
    // Native setter + input event, so the site's framework sees the change.
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }

  // Keep the Stake input at the EV-capped value whenever the value comes from
  // OddsHub. Values the user typed are left alone.
  function manageStakeInput(input, rec, ctx) {
    const cur = input.value.trim();
    if (!NUM_VALUE_RE.test(cur)) { rec.sizing = null; return; }
    if (rec.user !== null && cur === rec.user) { rec.sizing = null; return; }

    let site;
    if (rec.ours !== null && cur === rec.ours) {
      const sameEv = (ctx ? ctx.ev : null) === rec.ev ||
        (ctx && rec.ev !== null && Math.abs(ctx.ev - rec.ev) < 1e-4);
      if (sameEv) return;
      site = rec.site; // EV changed but OddsHub kept the stake: resize from it
    } else {
      site = parseNum(cur); // fresh value from OddsHub
    }

    const s = sizeStake(site, ctx, decimalsOf(cur));
    rec.user = null;
    rec.site = site;
    rec.ev = ctx ? ctx.ev : null;
    rec.sizing = s;
    if (s.adjusted) {
      rec.ours = String(s.target);
      if (parseNum(cur) !== s.target) setSiteInput(input, rec.ours);
      else rec.ours = cur;
    } else {
      rec.ours = null;
      if (parseNum(cur) !== site) setSiteInput(input, String(site));
    }
  }

  // Case 3: "Stake" label of the Track bet dialog.
  function rewriteInputLabel(node) {
    const input = findInputForLabel(node);
    if (!input) return;
    const ctx = dialogContext(input);
    const rec = stakeRec(input);
    syncMoneyField(input);
    const mf = moneyFields.get(input);
    if (mf && mf.many) joinMany(input, ctx);           // written by hand there: nothing else fills it
    else if (applyReading(input, ctx)) return; // odds just filled: finish on the next pass
    askMany(input, ctx);
    manageStakeInput(input, rec, ctx);

    const base = siteText(node).replace(/\s+$/, '');
    const cur = NUM_VALUE_RE.test(input.value) ? parseNum(input.value) : null;
    const s = rec.sizing;
    let suffix = '';
    if (cur !== null && ((s && s.adjusted) || unitValue() > 0)) suffix += ' → ' + fmt(cur) + 'u' + money(cur, '.');
    if (cur !== null && s && s.adjusted) suffix += ' (OddsHub ' + fmt(s.site) + 'u)';
    suffix += warnings(ctx);
    const next = suffix ? base + suffix : siteText(node);
    if (next !== node.nodeValue) writeNode(node, next, 'dialog');
    // A stake typed by the user is shown as is: only warnings, no sizing marks.
    const asIs = cur !== null ? { site: cur, target: cur, evCapped: false, adjusted: false } : null;
    markParent(node, s || asIs, ctx);
  }

  // Money box under the Track bet stake input: type what you actually bet
  // in money and the stake input is filled with the equivalent units.
  const moneyFields = new Map(); // stake input -> { wrap, field, unit, lastUnits }

  function removeMoneyField(input) {
    const rec = moneyFields.get(input);
    if (rec) { rec.wrap.remove(); for (const k of ['split', 'ask']) if (rec[k]) rec[k].remove(); if (rec.many) rec.many.el.remove(); }
    moneyFields.delete(input);
  }

  function syncMoneyField(input) {
    let rec = moneyFields.get(input);
    if (!(unitValue() > 0)) { if (rec) removeMoneyField(input); return; }
    if (rec && !rec.wrap.isConnected) { moneyFields.delete(input); rec = null; }

    if (!rec) {
      const wrap = document.createElement('div');
      wrap.setAttribute('data-osc', 'money');
      wrap.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:6px;font-size:12px;opacity:.9;';
      const field = document.createElement('input');
      field.setAttribute('data-osc', 'money');
      field.type = 'text';
      field.inputMode = 'decimal';
      field.autocomplete = 'off';
      field.style.cssText =
        'width:80px;padding:4px 6px;border:1px solid #f5a623;border-radius:4px;' +
        'background:transparent;color:inherit;font:inherit;';
      const unit = document.createElement('span');
      const many = linkButton('Varias casas', () => openMany(input));
      many.title = 'La misma apuesta en dos o más casas: escribe lo de cada una';
      wrap.append(field, unit, many);
      rec = { wrap, field, unit, lastUnits: null };
      field.addEventListener('input', () => {
        const amount = parseNum(field.value.trim());
        if (!(unitValue() > 0) || !isFinite(amount) || amount < 0) return;
        rec.lastUnits = unitsText(amount / unitValue());
        const sr = stakeRec(input);
        sr.user = rec.lastUnits; // what was really bet: never resized
        sr.ours = null;
        setSiteInput(input, rec.lastUnits);
        schedule();
      });
      input.insertAdjacentElement('afterend', wrap);
      moneyFields.set(input, rec);
    }

    rec.unit.textContent = currency() + ' apostados';
    rec.field.placeholder = 'dinero';
    // If the stake was changed by the site or by hand, the typed money is stale.
    // (OddsHub rounding 1.6667 to 1.67 is not a change: the note says what it keeps.)
    const kept = parseNum(input.value);
    if (document.activeElement !== rec.field && rec.lastUnits !== null && Math.abs(kept - parseNum(rec.lastUnits)) > 0.0051) {
      rec.field.value = '';
      rec.lastUnits = null;
    }
    const typed = parseNum(rec.field.value);
    if (rec.lastUnits !== null && isFinite(kept) && isFinite(typed) && Math.abs(kept * unitValue() - typed) >= 0.005) {
      rec.unit.textContent = currency() + ' apostados (OddsHub guarda ' + fmt(kept, '.', 4) + 'u = ' + fmt(kept * unitValue(), ',', 2) + currency() + ')';
    }
  }

  // A stake typed by the user (a real keystroke) is respected as is.
  document.addEventListener('input', (e) => {
    if (e.isTrusted && stakeRecs.has(e.target)) {
      const rec = stakeRecs.get(e.target);
      rec.user = e.target.value.trim();
      rec.ours = null;
    }
  }, true);

  // ---------- bookmaker link → odds read on the bookmaker → Track bet ----------

  // Bookmakers whose bet slip the extension reads (bookie.js).
  const BOOKIE_RE = { retabet: /retabet/i, pokerstars: /pokerstars/i, betfair: /betfair/i, luckia: /luckia/i, winamax: /winamax/i, kambi: /(^|\.)(paf|leovegas|speedybet)\.(es|com)$/i, sport888: /(^|\.)888sport\.(es|com)$/i, sportium: /(^|\.)sportium\.es$/i };
  const READING_MAX_AGE = 30 * 60 * 1000;
  let lastReading = null;   // { bookie, odds, fair, units, euros, ts }
  let appliedReading = '', appliedTo = null;  // a reading fills Track bet only once (re-sends included), and the field it filled

  // fair and price of the row (or Track bet dialog) a clicked element is in.
  function betContext(el) {
    const tr = el.closest('tr');
    const fr = tr && tr.textContent.match(FAIR_RE);
    if (fr) return { fair: parseNum(fr[1]) };
    // the Track window's «Open PAF ES»: the one fair it shows, at its top
    const win = el.closest('[role="dialog"], dialog'), fw = win && win.textContent.match(FAIR_RE);
    if (fw) return { fair: parseNum(fw[1]) };
    let a = el;
    for (let i = 0; a && a !== document.body && i < 12; i++, a = a.parentElement) {
      const t = a.textContent;
      if ((t.match(/stake/gi) || []).length > 1) return null;
      const f = t.match(FAIR_RE);
      if (f) return { fair: parseNum(f[1]) };
    }
    return null;
  }

  // Links OddsHub gives for a foreign version of a bookmaker, sent to the
  // Spanish site (same event id). LeoVegas without suffix links to
  // leovegas.com/de-at/sportwetten#event/<id>; the Spanish account lives on
  // leovegas.es/apuestas-deportivas#event/<id> (same Kambi event ids).
  const LINK_FIXES = [
    { re: /^https?:\/\/(?:www\.)?leovegas\.com\/[^#]*(?:#event\/(\d+))?/i,
      to: (m) => 'https://www.leovegas.es/apuestas-deportivas' + (m[1] ? '#event/' + m[1] : '') },
    // 888sport.com/sport/basketball/.../a-vs-b-e-8740250/ -> 888sport.es/basketball/.../a-vs-b-e-8740250/
    // (888sport.es opens the English path of the same event without "/sport").
    { re: /^https?:\/\/(?:www\.)?888sport\.com\/sport\/([^?#]*-e-\d+\/?)/i,
      to: (m) => 'https://www.888sport.es/' + m[1] },
  ];
  function fixLink(el) {
    for (const f of LINK_FIXES) {
      const m = el.href.match(f.re);
      if (m) { el.href = f.to(m); return true; }
    }
    return speedybetLink(el);
  }

  // Speedybet (Kambi) gets no event link from OddsHub, but the same bet is
  // offered at PAF / LeoVegas with the same Kambi event number:
  //   paf.es/apuestas#event/1028339557 -> speedybet.es/betting#event/1028339557
  // The PAF bet is another row of the table (same OddsHub match: same
  // data-event-id), so the number is taken from the Kambi links of the rows of
  // that match; rows scrolled out of view are remembered (kambiSeen). Outside
  // a table, from the boxes around the clicked link, while they name one event.
  const KAMBI_EVENT = /^https?:\/\/(?:[\w-]+\.)*(?:paf|leovegas|unibet|speedybet)\.[a-z.]+\/[^#]*#event\/(\d{6,})/i;
  const kambiSeen = new Map(); // OddsHub match id -> Kambi event id
  function kambiIds(root) {
    const ids = new Set();
    for (const a of root.querySelectorAll('a[href*="#event/"]')) {
      const m = (a.href || '').match(KAMBI_EVENT);
      if (m) ids.add(m[1]);
    }
    return ids;
  }
  function rememberKambi() {
    const byMatch = new Map();
    for (const row of document.querySelectorAll('[data-event-id]')) {
      const ids = kambiIds(row);
      if (!ids.size) continue;
      const k = row.getAttribute('data-event-id');
      const all = byMatch.get(k) || new Set();
      ids.forEach((x) => all.add(x));
      byMatch.set(k, all);
    }
    for (const [k, ids] of byMatch) if (ids.size === 1) kambiSeen.set(k, [...ids][0]);
    if (kambiSeen.size > 3000) kambiSeen.delete(kambiSeen.keys().next().value);
  }
  setInterval(() => { if (!document.hidden) try { rememberKambi(); } catch (e) { /* next time */ } }, 3000);
  function kambiEventNear(el) {
    const row = el.closest('[data-event-id]');
    if (row) {
      const own = kambiIds(row);
      if (own.size === 1) return [...own][0];
      rememberKambi();
      return kambiSeen.get(row.getAttribute('data-event-id')) || null;
    }
    let box = el.parentElement;
    for (let i = 0; box && box !== document.body && i < 10; i++, box = box.parentElement) {
      const ids = kambiIds(box);
      if (ids.size === 1) return [...ids][0];
      if (ids.size > 1) return null; // several events: not sure which one
    }
    return null;
  }
  function speedybetLink(el) {
    if (!/(^|\.)speedybet\.es$/i.test(el.host) || /#event\/\d+/.test(el.href)) return false;
    const id = kambiEventNear(el);
    if (!id) return false;
    el.href = 'https://www.speedybet.es/betting#event/' + id;
    return true;
  }

  // Clicking a bookmaker link remembers which bet is being placed.
  // (click covers left and Ctrl+click; auxclick covers the middle button.)
  function onBetClick(e) {
    if (dead || !cfg.enabled || !e.target.closest) return;
    if (e.type === 'auxclick' && e.button !== 1) return;
    // Only real links to a bookmaker count: the row's "Track" button also
    // names the bookmaker ("Track: … at PokerStars ES") and must not.
    const el = e.target.closest('a[href]');
    if (!el || !/^https?:/i.test(el.href) || el.host === location.host) return;
    try {
      twinLink(el);
      fixLink(el); // before the browser follows it
      handleBetClick(el);
    } catch (err) {
      note({ step: 'error', error: String(err) });
    }
  }
  document.addEventListener('click', onBetClick, true);
  document.addEventListener('auxclick', onBetClick, true);

  // Last bookmaker-link click, shown in the popup's diagnostics.
  function note(info) {
    try { chrome.storage.local.set({ lastClick: { ...info, ts: Date.now() } }); } catch (e) { /* orphaned */ }
  }

  // the row's price: its data-price, else its last number, else the row's odds
  function priceOf(el) {
    const priceEl = el.querySelector('[data-price]');
    const prices = (el.textContent.match(/\d+[.,]\d+/g) || []).map(parseNum).filter((x) => x > 1);
    let price = priceEl ? parseNum(priceEl.getAttribute('data-price'))
      : prices.length ? prices[prices.length - 1] : NaN;
    if (!(price > 1)) {
      const r = rowContext(el);
      price = r ? r.odds : NaN;
    }
    return price;
  }

  // The bet clicked: while its row is on OddsHub's page, its price and fair go to the
  // bookmaker's card as they change (the same bet: its ts is kept).
  function watchRow(el, ts, slot) {
    let last = null;
    const rowWatch = setInterval(() => {
      if (!el.isConnected || Date.now() - ts > 30 * 60e3) { clearInterval(rowWatch); return; }
      const bc = betContext(el);
      const price = priceOf(el);
      if (!bc || !(bc.fair > 1) || !(price > 1)) return;
      const sig = bc.fair + '|' + price;
      if (last === null) { last = sig; return; }
      if (sig === last) return;
      last = sig;
      try {
        // the last one clicked, or the one its casa keeps (several casas open)
        chrome.storage.local.get(['pendingBet', slot], (o) => {
          const k = ['pendingBet', slot].find((x) => o[x] && o[x].ts === ts), p = o[k];
          if (!p) { clearInterval(rowWatch); return; }      // another bet clicked for that casa since
          chrome.storage.local.set({ [k]: { ...p, fair: bc.fair, price: Math.round(price * 1000) / 1000, upd: Date.now() } });
        });
      } catch (e) { clearInterval(rowWatch); }      // the extension reloaded
    }, 1500);
  }

  // PokerStars opens a match in play only with «en-directo» in its link: asked to OddsHub on the
  // click, and the tab that opened goes there by itself (bookie.js)
  const PS_PLAIN = /(pokerstars\.es\/apuestas-deportivas\/)(?=eventos-deportivos\/)/i;
  async function pokerLive(el, ts) {
    const row = el.closest('[data-event-id]'), href = el.href;
    if (!row || !PS_PLAIN.test(href)) return;
    const r = await fetch('/api/odds/' + encodeURIComponent(row.getAttribute('data-event-id')));
    if (!r.ok || (await r.json()).status !== 'live') return;
    chrome.storage.local.get(['pendingBet', 'bet:pokerstars'], (o) => {
      const k = ['pendingBet', 'bet:pokerstars'].find((x) => o[x] && o[x].ts === ts);
      if (k) chrome.storage.local.set({ [k]: { ...o[k], href: href.replace(PS_PLAIN, '$1en-directo/') } });
    });
  }

  function linkInfo(el, match) {
    const bookie = Object.keys(BOOKIE_RE).find((k) => BOOKIE_RE[k].test(el.host)) || null, price = priceOf(el);
    // ".../12345678/" or 888's ".../avila-contra-real-madrid-e-8762105/"
    // or Betfair Sportsbook's ".../e-35012345", "...?eventId=35012345"
    const href = el.getAttribute('href') || '';
    const ev = href.match(/\/(\d{5,})\/?(?:[?#]|$)/) || href.match(/-e-(\d{5,})\/?(?:[?#]|$)/)
      || (bookie === 'betfair' ? href.match(/\/e-(\d{5,})(?!\d)/) || href.match(/[?&#]event_?id=(\d{5,})/i) || href.match(/(\d{7,})(?!.*\d{7})/) : null);
    // Betfair's opens the match (Sportsbook's link) unless it is just its home page
    const bfHome = bookie === 'betfair' && !ev && el.pathname.split('/').filter(Boolean).length < 3;
    // Betfair ES (links to its home page) and Luckia (its betting page has no
    // per-event links): copy a bit of a team's name to paste into the search.
    // Not when the link opens the event ("Betfair Sportsbook").
    // 888Sport ES too: OddsHub links its home page only.
    const searchTerms = (bfHome || bookie === 'luckia' || (/(^|\.)888sport\.es$/i.test(el.host) && !ev)) && match ? searchTermsFor(match) : null;
    return { bookie, price: price > 1 ? Math.round(price * 1000) / 1000 : null, eventId: ev ? ev[1] : null, href: el.getAttribute('href') || null, host: el.host, searchTerms };
  }
  // the same bet's rows at your other casas, for «Apostar en segunda casa» (bookie.js)
  function matesOf(el, match) {
    const tr = el.closest('tr[data-row]');
    if (!tr) return [];
    const me = rowParts(tr), here = matchIn(tr), out = [];
    for (const r of document.querySelectorAll('tr[data-row]')) {
      const p = rowParts(r), a = p.bet === me.bet && p.id !== me.id && !r.hasAttribute('data-osc-twin') && !repeated.has(r) && matchIn(r) === here && rowLink(r);
      if (!a || out.some((x) => x.bookName === p.book) || !/^https?:/i.test(a.href)) continue;
      twinLink(a); fixLink(a);
      out.push({ ...linkInfo(a, match), bookName: p.book });
    }
    return out;
  }
  function handleBetClick(el) {
    const isRowLink = el.matches('a[data-testid="bet-at"]');
    // Terminal row link: also press that row's "Track" button.
    const track = cfg.autoTrack && isRowLink ? pressTrack(el) : 'off';
    // Known bookmakers get their slip read; any bookmaker gets the bet card.
    const bookie = Object.keys(BOOKIE_RE).find((k) => BOOKIE_RE[k].test(el.host)) || null;
    const bc = betContext(el);
    const info = betInfo(el);
    // PokerStars' card markets: the word to paste in the match's search, copied on every click
    if (bookie === 'pokerstars' && /booking|card|tarjeta/i.test(info.bet || '')) {
      try { chrome.runtime.sendMessage({ type: 'copyText', text: 'tarjetas' }, () => void chrome.runtime.lastError); } catch (e) { /* orphaned */ }
    }
    if (!bc || !(bc.fair > 1)) {
      note({ step: 'sin fair en la fila', track, bookie });
      return;
    }
    const { searchTerms, ...link } = linkInfo(el, info.match);
    if (searchTerms && searchTerms.length) {
      try { chrome.runtime.sendMessage({ type: 'copyText', text: searchTerms[0] }, () => void chrome.runtime.lastError); } catch (e) { /* orphaned */ }
    }
    const ts = Date.now();
    chrome.storage.local.set({ pendingBet: {
      ...link, fair: bc.fair, ...info, market: el.closest('tr') ? marketOf(el.closest('tr'), info.bet) : '', searchTerms, ts, group: ts, mates: matesOf(el, info.match),
    } });
    watchRow(el, ts, 'bet:' + (bookie && bookie !== 'kambi' ? bookie : el.host.toLowerCase().split('.').slice(-2)[0]));
    if (bookie === 'pokerstars') pokerLive(el, ts).catch(() => {});
    note({ step: 'guardado', track, bookie: bookie || el.host, fair: bc.fair });
  }

  // "Deportivo Pereira FC SA v America de Cali" -> ["Perei", "Ameri"]: per team,
  // its first distinctive word (generic club words skipped, accents removed),
  // cut to 5 letters so a slightly different spelling at the bookmaker still
  // matches. Home team first.
  const GENERIC_WORDS = new Set(('fc sc cf cd ud sd ac as afc bk fk sk nk hk if ik bc kk hc rk cb vfl vfb tsv sv ssc us cs gd ca se ec sl ' +
    'club united utd city real deportivo sporting athletic atletico atletic women woman ladies femenino reserves reserve ' +
    'ii iii b u17 u18 u19 u20 u21 u23 de del la las los el the and team basket basketball volley handball hockey ' +
    'calcio fussball futbol football union olympique olympic dinamo dynamo').split(' '));
  function searchTermsFor(match) {
    const teams = String(match).split(/\s+(?:v|vs\.?|-)\s+/i);
    const out = [];
    for (const team of teams.slice(0, 2)) {
      const words = team.normalize('NFD').replace(/[\u0300-\u036f]/g, '').split(/[^A-Za-z0-9]+/)
        .filter((w) => w.length >= 3 && !GENERIC_WORDS.has(w.toLowerCase()) && !/^[A-Z0-9]{2,4}$/.test(w)); // no acronyms (IFK, HBW)
      if (!words.length) continue;
      // First distinctive word, preferring 4+ letters: "Real Sociedad San Sebastian B" -> Sociedad,
      // "Kks Lech Poznan" -> Lech.
      const best = words.find((w) => w.length >= 4) || words[0];
      out.push(best.length <= 6 ? best : best.slice(0, 5));
    }
    return out;
  }

  // What the bet is, for the card shown on the bookmaker: selection, match
  // and bookmaker name, from the row's own labels or the Track bet header.
  // an element's words, a space between tags («Arab<span>v</span>Abo»)
  function spaced(el) {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = [];
    for (let n, last = null; (n = w.nextNode()); last = n) out.push((last && last.nextSibling === n ? '' : ' ') + n.nodeValue);
    return out.join('').replace(/\s+/g, ' ').trim();
  }
  // its parts: the selection and, each in its tag, the market
  function partsOf(el) {
    const out = [];
    let text = '';
    for (const n of el.childNodes) {
      if (n.nodeType === 3) { text += n.nodeValue; continue; }
      if (text.trim()) out.push(text.trim());
      text = '';
      if (n.nodeType === 1 && spaced(n)) out.push(spaced(n));
    }
    if (text.trim()) out.push(text.trim());
    return out.map((t) => t.replace(/\s+/g, ' ')).join(' · ');
  }
  const VS_RE = /\S\s+vs?\.?\s+\S/i;
  function betInfo(el) {
    const info = {};
    const aria = el.getAttribute('aria-label') || '';
    const bm = aria.match(/\bat\s+(.+?),\s*opens/i);
    info.bookName = bm ? bm[1] : el.textContent.replace(/^\s*open\s+/i, '').replace(/[\d.,]+\s*$/, '').trim();
    const tr = el.closest('tr');
    if (tr) {
      const labels = [...tr.querySelectorAll('[aria-label]')].map((b) => b.getAttribute('aria-label'));
      const track = labels.find((l) => /^track:/i.test(l));
      if (track) {
        const t = track.replace(/^track:\s*/i, '');
        const at = t.toLowerCase().lastIndexOf(' at ');
        info.bet = at > 0 ? t.slice(0, at) : t;
      }
      const report = labels.map((l) => l.match(/price for (.+)$/i)).find(Boolean);
      const fav = labels.map((l) => l.match(/^favorite (.+)$/i)).find(Boolean);
      info.match = (report || fav || [])[1] || '';
      if (!info.bet) {
        const t = tr.querySelector('span[title][class*="line-clamp"]');
        if (t) info.bet = t.getAttribute('title');
      }
      return info;
    }
    // Track bet dialog: header card with "match", "league · date", "selection market".
    let box = el.parentElement;
    for (let i = 0; box && i < 10 && !FAIR_RE.test(box.textContent); i++) box = box.parentElement;
    const card = box && [...box.querySelectorAll('div')].find((d) => FAIR_RE.test(d.textContent) && d.querySelectorAll('p').length >= 3);
    if (card) {
      const ps = [...card.querySelectorAll('p')], at = Math.max(0, ps.findIndex((p) => VS_RE.test(spaced(p))));
      info.match = spaced(ps[at]);
      if (ps[at + 2]) info.bet = partsOf(ps[at + 2]);
    }
    if (box && (!info.bet || !VS_RE.test(info.match || ''))) {
      // drawn with other tags: the lines as they are seen: match, league and date, the bet, «… fair 2.82»
      const lines = box.innerText.split('\n').map((t) => t.replace(/\s+/g, ' ').trim()).filter(Boolean), m = lines.findIndex((t) => VS_RE.test(t) && t.length < 120);
      const bet = m < 0 ? null : lines.slice(m + 1, m + 5).find((t) => !/\d{1,2}:\d{2}|\s·\s/.test(t) && !FAIR_RE.test(t));
      if (bet) { info.match = lines[m]; info.bet = bet; }
    }
    return info;
  }

  // The "Track" button of the row a bet link belongs to (the "+" in the
  // terminal; its label is hidden on narrow screens but still in the DOM).
  function isTrackButton(b) {
    const label = [b.textContent, b.getAttribute('aria-label'), b.title].map((x) => (x || '').trim());
    return label.some((x) => /^track( (this )?bet)?$/i.test(x));
  }

  function pressTrack(link) {
    const tr = link.closest('tr');
    let row = tr || link.parentElement;
    for (let i = 0; row && row !== document.body && i < 10; i++, row = row.parentElement) {
      if (!tr && row.querySelectorAll('a[data-testid="bet-at"]').length > 1) return 'fila no encontrada';
      const btn = [...row.querySelectorAll('button')].find(isTrackButton);
      if (btn) {
        if (btn.disabled) return 'botón Track desactivado';
        setTimeout(() => btn.click(), 50);
        return 'pulsado';
      }
      if (tr) break;
    }
    return 'botón Track no encontrado';
  }

  // Fill Track bet with the odds read on the bookmaker and the stake really
  // bet (the amount copied to the clipboard). Returns true while it is still
  // filling, so the rest of the dialog logic waits for the next pass.
  // Why the last reading did (not) fill Track bet, for the diagnostics.
  let lastFillNote = '';
  function fillNote(state) {
    if (state === lastFillNote) return;
    lastFillNote = state;
    try { chrome.storage.local.set({ trackFill: { state, ts: Date.now() } }); } catch (e) { /* orphaned */ }
  }

  // The bet you come back with, and what else of it you put at other casas and isn't in a saved
  // Track yet: OddsHub gets it once, with all the money and the odds that pay the same.
  // -> { odds, euros, ids, parts, tentative, key } | null: nothing to fill
  function toFill(r, ctx) {
    const mine = SPLIT.of(splitParts, r).filter((x) => x.placed && !!x.alert === !!r.fromAlert);
    let parts = mine.filter((x) => !x.saved && (r.placed || !(x.pendingTs === r.pendingTs && x.book === r.name)));
    if (r.placed && r.part) {
      parts = parts.filter((x) => x.moved === r.part.moved);
      if (!mine.some((x) => x.id === r.part.id)) parts.push(r.part);
    }
    const saved = mine.filter((x) => x.saved);
    if (r.placed && !parts.length) return { done: true, saved };
    const cash = parts.length > 0 && unitValue() > 0;
    // still to be placed, at a casa whose receipt is read: not in the sum until it is
    const own = r.placed ? null : { book: r.name, odds: r.odds, euros: r.betEuros > 0 ? r.betEuros : r.units > 0 ? r.euros : null };
    if (cash) {
      const all = own && !r.readsReceipt && own.euros > 0 ? [...parts, own] : parts, t = SPLIT.sum(all);
      return { odds: oddsFor(ctx.oddsInput, t.odds), euros: t.euros, parts: all, ids: parts.map((x) => x.id), own: all.length > parts.length ? own : null, saved,
        waits: own && all.length === parts.length ? own.book : '' };
    }
    return { odds: r.odds, euros: r.betEuros > 0 && unitValue() > 0 ? r.betEuros : r.units > 0 ? r.euros : null, units: r.units, parts: [], ids: r.placed && r.part ? [r.part.id] : [], own, saved, waits: '' };
  }

  // the odds with the decimals OddsHub's box takes
  function oddsFor(oddsInput, v) {
    const step = parseNum(oddsInput.step), dec = step > 0 && step < 1 ? Math.min(4, decimalsOf(String(oddsInput.step))) : 3;
    return parseFloat(v.toFixed(dec));
  }

  let splitParts = [], slipTyped = [], oddsTry = { key: '', n: 0 };

  // ---- «Varias casas»: the same bet at several, by hand, whatever was read of them or not: each
  // one's euros and odds; Track gets the sum and the odds that pay the same.
  // (never the words this script looks for in the window: «stake», «fair»)
  function linkButton(text, f) {
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('data-osc', 'many');
    b.textContent = text;
    b.style.cssText = 'text-decoration:underline;cursor:pointer;background:none;border:0;padding:0;color:inherit;font:inherit;';
    b.addEventListener('click', f);
    return b;
  }
  // what is known of this window's bet and isn't in a saved Track: receipts, and what was typed
  // in a slip whose receipt wasn't seen
  function knownHere(input, ctx) {
    const here = { ...betInfo(input), fair: ctx ? ctx.fair : null };
    const all = SPLIT.of(splitParts, here).filter((x) => !x.alert && x.euros > 0 && x.odds > 1);
    const typed = SPLIT.of(slipTyped, here).filter((x) => !x.alert && x.euros > 0 && x.odds > 1 && Date.now() - x.ts < 2 * 3600e3 &&
      !all.some((q) => q.pendingTs === x.pendingTs && q.book === x.book));
    return { here, placed: all.filter((x) => x.placed && !x.saved), typed };
  }
  // two or more casas known, and the money in Track isn't theirs: said, with a button to add them
  function askMany(input, ctx) {
    const mf = moneyFields.get(input);
    if (!mf) return;
    let t = '';
    if (!mf.many) {
      const { placed, typed } = knownHere(input, ctx), all = [...placed, ...typed];
      if (all.length > 1 && Math.abs(SPLIT.sum(all).euros - parseNum(input.value) * unitValue()) > 0.02) {
        t = !typed.length ? 'Tienes ' + SPLIT.say(placed, currency()) + '.' : (placed.length ? 'Falta ' : 'Escribiste ') + SPLIT.say(typed, currency()) + ', sin recibo.';
      }
    }
    if (!mf.ask) {
      if (!t) return;
      mf.ask = document.createElement('div');
      mf.ask.setAttribute('data-osc', 'ask');
      mf.ask.style.cssText = 'margin-top:4px;font-size:12px;color:#f5a623;';
      (mf.split || mf.wrap).insertAdjacentElement('afterend', mf.ask);
    }
    if (mf.ask.dataset.text === t) return;
    mf.ask.dataset.text = t;
    mf.ask.textContent = t;
    if (t) mf.ask.append(' ', linkButton('Sumar', () => openMany(input)));
  }
  function openMany(input) {
    const mf = moneyFields.get(input), ctx = dialogContext(input);
    if (!mf || mf.many || !ctx || !ctx.oddsInput) return;
    const el = document.createElement('div'), list = document.createElement('div'), foot = document.createElement('div'), total = document.createElement('span');
    el.setAttribute('data-osc', 'many');
    el.style.cssText = 'margin-top:6px;font-size:12px;display:grid;gap:4px;';
    list.style.cssText = 'display:grid;gap:4px;';
    foot.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;';
    foot.append(total, linkButton('+ casa', () => addRow(input, {}).book.focus()), linkButton('Quitar', () => closeMany(input)));
    el.append(list, foot);
    // what is typed here is not for the window's shortcuts, nor sends its form
    for (const t of ['keydown', 'keyup', 'keypress']) el.addEventListener(t, (e) => { if (e.key !== 'Escape' && e.key !== 'Tab') e.stopPropagation(); if (e.key === 'Enter' && e.target.tagName === 'INPUT') e.preventDefault(); });
    mf.many = { el, list, total, rows: [], seen: new Set() };
    (mf.ask || mf.split || mf.wrap).insertAdjacentElement('afterend', el);
    joinMany(input, ctx);
    // nothing known: what the window has is the first casa's
    if (!mf.many.rows.length) {
      const o = parseNum(ctx.oddsInput.value), uv = unitValue(), u = parseNum(input.value);
      addRow(input, { book: bookHere(input), odds: o > 1 ? o : null, euros: parseNum(mf.field.value) || (u > 0 ? Math.round(u * uv * 100) / 100 : null) });
    }
    if (mf.many.rows.length < 2) addRow(input, {}).book.focus();
    writeMany(input);
  }
  // the casa chosen in the window: «Open PAF ES»
  function bookHere(input) {
    const box = input.closest('[role=dialog]') || input.closest('form'), a = box && [...box.querySelectorAll('a')].find((x) => /^\s*open\s+\S/i.test(x.textContent));
    return a ? a.textContent.replace(/^\s*open\s+/i, '').replace(/\s+ES\s*$/, '').trim() : '';
  }
  function closeMany(input) {
    const mf = moneyFields.get(input);
    if (!mf || !mf.many) return;
    mf.many.el.remove();
    mf.many = null;
    schedule();
  }
  // each casa known goes in once (also one placed while this is open): in its row if it has it empty
  function joinMany(input, ctx) {
    const m = moneyFields.get(input).many, { placed, typed } = knownHere(input, ctx);
    let any = false;
    for (const x of [...placed, ...typed]) {
      const old = m.rows.find((r) => r.part && r.part.pendingTs === x.pendingTs && r.part.book === x.book);
      if (old) {
        // its receipt came out: its real numbers, unless you changed them
        if (!old.part.placedSure && x.placed && placed.includes(x) && !old.touched) { old.euros.value = num2(x.euros); old.odds.value = num2(x.odds); old.part = { ...x, placedSure: true }; any = true; }
        continue;
      }
      if (m.seen.has(x.id)) continue;
      m.seen.add(x.id);
      const free = m.rows.find((r) => !r.part && (!r.book.value.trim() || sameBook(r.book.value, x.book)) && !r.euros.value.trim() && !r.odds.value.trim());
      if (free) { free.el.remove(); m.rows.splice(m.rows.indexOf(free), 1); }
      else if (m.rows.some((r) => !r.part && sameBook(r.book.value, x.book))) continue;        // written by hand already
      addRow(input, { ...x, part: { ...x, placedSure: placed.includes(x) } });
      any = true;
    }
    if (any) writeMany(input);
  }
  const num2 = (v) => (v > 0 ? String(v).replace('.', ',') : '');
  const sameBook = (a, b) => [a, b].map((x) => x.toLowerCase().replace(/\s+es$/, '').replace(/[^a-z0-9]/g, '')).every((x, i, l) => x && x === l[0]);
  function addRow(input, { book, euros, odds, part = null }) {
    const m = moneyFields.get(input).many, el = document.createElement('div'), row = { el, part, touched: false };
    el.style.cssText = 'display:flex;gap:4px;align-items:center;';
    for (const [k, hint, w, v] of [['book', 'casa', 'flex:1;min-width:0;', book || ''], ['euros', currency(), 'width:58px;', num2(euros)], ['odds', 'cuota', 'width:58px;', num2(odds)]]) {
      const i = row[k] = document.createElement('input');
      i.type = 'text';
      i.setAttribute('data-osc', 'many');
      i.name = 'osc-' + k;
      i.placeholder = hint;
      i.autocomplete = 'off';
      if (k !== 'book') i.inputMode = 'decimal';
      i.value = v;
      i.style.cssText = w + 'padding:4px 6px;border:1px solid #f5a623;border-radius:4px;background:transparent;color:inherit;font:inherit;';
      i.addEventListener('input', () => { row.touched = true; writeMany(input); });
      el.append(i);
    }
    const x = linkButton('×', () => { el.remove(); m.rows.splice(m.rows.indexOf(row), 1); writeMany(input); });
    x.title = 'Quitar esta casa';
    x.style.textDecoration = 'none';
    el.append(x);
    m.list.append(el);
    m.rows.push(row);
    return row;
  }
  const rowsOf = (m) => m.rows.map((r) => ({ r, book: r.book.value.trim(), euros: parseNum(r.euros.value.trim()), odds: parseNum(r.odds.value.trim()) }));
  const whole = (x) => x.euros > 0 && x.odds > 1;
  function writeMany(input) {
    const mf = moneyFields.get(input), ctx = dialogContext(input);
    if (!mf || !mf.many || !ctx || !ctx.oddsInput || !(unitValue() > 0)) return;
    const all = rowsOf(mf.many), ok = all.filter(whole), half = all.some((x) => !whole(x) && (x.r.euros.value.trim() || x.r.odds.value.trim()));
    const t = ok.length ? SPLIT.sum(ok) : null, odds = t && oddsFor(ctx.oddsInput, t.odds);
    mf.many.total.textContent = (t ? 'Total ' + SPLIT.n2(t.euros) + ' ' + currency() + ' a ' + String(odds).replace('.', ',') : '') + (half ? (t ? ' · ' : '') + 'falta importe o cuota' : '');
    if (!t) return;
    const v = unitsText(t.euros / unitValue()), sr = stakeRec(input);
    sr.user = v; sr.ours = null; sr.sizing = null;
    if (Math.abs(parseNum(ctx.oddsInput.value) - odds) > 1e-9) setSiteInput(ctx.oddsInput, String(odds));
    setSiteInput(input, v);
    mf.field.value = num2(t.euros); mf.lastUnits = v;
    schedule();                       // the label beside it, with the new amount
  }
  // Track saved with them: each casa's is noted as in OddsHub, so it isn't added again
  function manySaved(input) {
    const mf = moneyFields.get(input);
    if (!mf || !mf.many) return false;
    const { here } = knownHere(input, dialogContext(input)), now = Date.now();
    rowsOf(mf.many).filter(whole).forEach(({ r, book, euros, odds }, i) => {
      const { placedSure, ...p } = r.part || { id: 'mano|' + now + '|' + i, pendingTs: now + i / 100, match: here.match || '', bet: here.bet || '', live: null, moved: null, fair: here.fair, units: null, alert: false };
      tell({ type: 'splitAdd', part: { ...p, ts: r.part ? p.ts : now, book: book || p.book || 'otra casa', euros, odds, placed: true, saved: true } });
    });
    return true;
  }
  function applyReading(input, ctx) {
    const r = lastReading;
    if (!r || Date.now() - r.ts > READING_MAX_AGE) return false;
    if (!ctx || !ctx.oddsInput) { fillNote('Track abierto pero sin campo de cuota reconocible'); return false; }
    if (!(ctx.fair > 1)) { fillNote('Track abierto pero no encuentro su "fair"'); return false; }
    // the window's bet: by its fair (the reading's, or another part's), or by its names if the fair has moved
    const near = (f) => f > 1 && Math.abs(ctx.fair - f) <= Math.max(0.006, 0.01 * f);
    if (!near(r.fair)) {
      const here = { ...betInfo(input), fair: ctx.fair };
      if (!SPLIT.sameBet(here, { match: r.match, bet: r.bet, fair: r.fair })) {
        fillNote('el Track abierto es de otra apuesta (fair ' + ctx.fair + ', la lectura es de fair ' + r.fair + ')');
        splitLine(input, null);
        return false;
      }
    }
    const f = toFill(r, ctx);
    splitLine(input, f);
    if (f.done) { fillNote('esa apuesta ya está en un Track guardado'); return false; }
    const rKey = [r.pendingTs, f.odds, f.euros, f.units, f.ids.join(',')].join('|');
    // filled once; again only in another window of this same bet, with what is placed and not saved
    if (rKey === appliedReading && (appliedTo === input || !f.ids.length ||
      !SPLIT.sameBet({ ...betInfo(input), fair: ctx.fair }, { match: r.match, bet: r.bet, fair: r.fair }))) return false;
    if (Math.abs(parseNum(ctx.oddsInput.value) - f.odds) > 1e-9) {
      if (oddsTry.key !== rKey) oddsTry = { key: rKey, n: 0 };
      if (oddsTry.n++ < 4) { setSiteInput(ctx.oddsInput, String(f.odds)); return true; }      // (then: OddsHub keeps fewer decimals)
    }
    appliedReading = rKey; appliedTo = input; oddsTry = { key: '', n: 0 };
    // What you typed in the casa's slip, if it was read; else the amount copied.
    const bet = f.euros;
    fillNote('rellenado: cuota ' + f.odds + (f.parts.length > 1 ? ', ' + f.euros + ' de ' + f.parts.length + ' casas' : r.betEuros > 0 ? ', ' + f.euros + ' del boleto' : bet != null ? ', ' + bet : ', sin valor'));
    if (bet != null || f.units > 0) {
      const units = bet != null && unitValue() > 0 ? bet / unitValue() : f.units;
      const v = unitsText(units);
      // Filling Track is not betting: at a casa whose receipt isn't read, what goes on this bet
      // counts for the next casa once Track is saved. Else nothing is noted.
      trackSplit = { r, ids: f.ids, own: f.own, ts: Date.now() };
      const sr = stakeRec(input);
      sr.user = v; // the amount really bet: never resized
      sr.ours = null;
      sr.sizing = null;
      setSiteInput(input, v);
      const mf = moneyFields.get(input);
      if (mf && bet != null) { mf.field.value = String(bet).replace('.', ','); mf.lastUnits = v; }
    }
    return true;
  }

  // Under the money box: what the sum is made of, and what is in another Track already.
  // (never the words this script looks for in the window: «stake», «fair»)
  function splitLine(input, f) {
    const mf = moneyFields.get(input);
    if (!mf) return;
    const text = [];
    if (f && f.parts && (f.parts.length > 1 || f.waits)) text.push('Suma: ' + SPLIT.say(f.parts, currency()) + (f.waits ? ' (' + f.waits + ', sin apostar aún)' : ''));
    if (f && f.saved.length) text.push('Ya guardado en otro Track: ' + SPLIT.say(f.saved, currency()));
    const t = text.join(' · ');
    if (!mf.split) {
      if (!t) return;
      mf.split = document.createElement('div');
      mf.split.setAttribute('data-osc', 'split');
      mf.split.style.cssText = 'margin-top:4px;font-size:12px;opacity:.9;';
      mf.wrap.insertAdjacentElement('afterend', mf.split);
    }
    if (mf.split.dataset.text === t) return;
    mf.split.dataset.text = t;
    mf.split.textContent = t;
    if (!f || !f.saved.length) return;
    const b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('data-osc', 'split');
    b.textContent = 'Sumar aquí también';
    b.title = 'Si no llegó a guardarse, o vas a borrar el otro Track';
    b.style.cssText = 'margin-left:6px;text-decoration:underline;cursor:pointer;background:none;border:0;color:inherit;font:inherit;';
    const ids = f.saved.map((x) => x.id);
    b.addEventListener('click', () => tell({ type: 'splitSaved', ids, saved: false }));
    mf.split.append(b);
  }
  const tell = (m) => { try { chrome.runtime.sendMessage(m, () => void chrome.runtime.lastError); } catch (e) { /* orphaned */ } };

  // Units for a money amount: 4 decimals, so 10 € at 6 €/u is 1.6667u and
  // OddsHub shows 10,00 € (with 2 decimals, 1.67u, it showed 10,02 €).
  function unitsText(units) { return String(parseFloat(units.toFixed(4))); }

  // Track filled from a casa's slip, waiting to be saved: saving it says those parts are in
  // OddsHub, and that the bet went in at a casa whose receipt wasn't read.
  let trackSplit = null;
  function trackSaved(target) {
    const stake = document.getElementById('track-stake');
    const box = stake && (stake.closest('[role=dialog]') || stake.closest('form'));
    if (!box || !box.contains(target)) return;
    if (manySaved(stake)) { closeMany(stake); trackSplit = null; return; }
    if (!trackSplit || Date.now() - trackSplit.ts > 30 * 60 * 1000) return;
    const { r, ids, own } = trackSplit, units = parseNum(stake.value);
    trackSplit = null;
    if (ids.length) tell({ type: 'splitSaved', ids, saved: true });
    if (!own || !(units > 0) || !r.bet) return;
    const euros = ids.length ? own.euros : unitValue() > 0 ? Math.round(units * unitValue() * 100) / 100 : null;
    tell({ type: 'splitAdd', part: { id: 'track|' + r.pendingTs + '|' + r.name, ts: Date.now(), pendingTs: r.pendingTs, match: r.match, bet: r.bet, live: null, moved: null, fair: r.fair,
      book: r.name, odds: own.odds, euros, units: euros > 0 ? null : units, placed: false, alert: !!r.fromAlert, saved: true } });
  }
  document.addEventListener('submit', (e) => trackSaved(e.target), true);
  document.addEventListener('click', (e) => {
    const b = e.target.closest && e.target.closest('button');
    if (!b || b.disabled) return;
    const label = ((b.textContent || '') + ' ' + (b.getAttribute('aria-label') || '')).trim();
    if (b.form && b.type === 'submit' ? !/cancel|close|cerrar/i.test(label) : /^(track|save|add|confirm|guardar|añadir)\b/i.test(label)) trackSaved(b);
  }, true);

  // ---------- My Bets: history and what is in play, for "Casas y saldos" ----------

  const MONTHS = { jan: 1, ene: 1, feb: 2, mar: 3, apr: 4, abr: 4, may: 5, jun: 6, jul: 7, aug: 8, ago: 8,
    sep: 9, set: 9, oct: 10, nov: 11, dec: 12, dic: 12 };
  const pad2 = (n) => String(n).padStart(2, '0');

  // "16 nov, 20:53" (OddsHub, local time, no year) -> "2026-11-16 20:53".
  function placedKey(title) {
    const m = String(title || '').match(/(\d{1,2})\s+([a-zá-ú]{3})[a-zá-ú.]*,?\s+(\d{1,2}):(\d{2})/i);
    if (!m) return null;
    const mon = MONTHS[m[2].toLowerCase().slice(0, 3)];
    if (!mon) return null;
    const now = new Date();
    const year = mon > now.getMonth() + 1 ? now.getFullYear() - 1 : now.getFullYear();
    return year + '-' + pad2(mon) + '-' + pad2(m[1]) + ' ' + pad2(m[3]) + ':' + m[4];
  }

  let liveHist = null;       // key -> { book, event, placed, units, result, pl }
  let lastOpenSig = '';
  try {
    chrome.storage.local.get('liveHistory', (o) => { liveHist = o.liveHistory || {}; });
  } catch (e) { /* orphaned */ }

  // Every row of the bets table OddsHub shows is remembered (settled ones
  // update their result), and on the "open" view the pending stake per
  // bookmaker is stored as what is in play now.
  function collectBets(table, heads) {
    if (!liveHist) return;
    const col = (name) => heads.indexOf(name);
    const iMatch = col('match'), iBet = col('bet'), iBook = col('book'), iStake = col('stake'), iRes = col('result');
    const iPL = heads.findIndex((h) => /^p\s*\/\s*l$/.test(h));
    let changed = false;
    const open = {};
    let openN = 0, openU = 0;
    const seen = new Set();
    for (const tr of table.querySelectorAll('tbody tr')) {
      const cells = tr.children;
      if (cells.length <= Math.max(iMatch, iBet, iBook, iStake, iRes)) continue;
      const sm = cells[iStake].textContent.match(/(\d+(?:[.,]\d+)?)\s*u\b/i);
      if (!sm) continue;
      const units = parseNum(sm[1]);
      const book = cells[iBook].textContent.trim();
      const mb = cells[iMatch].querySelector('button');
      const event = (mb ? mb.textContent : cells[iMatch].textContent).replace(/\s+/g, ' ').trim();
      const placedEl = [...cells[iBet].querySelectorAll('[title]')].find((e) => /placed/i.test(e.textContent));
      const placed = placedKey(placedEl && placedEl.getAttribute('title'));
      const result = (cells[iRes].textContent || '').replace(/[▾\s]+/g, ' ').trim().toLowerCase();
      if (/pending|pendiente/.test(result)) {
        const b = open[book] || (open[book] = { units: 0, n: 0, eur: 0 });
        b.units += units; b.n += 1; b.eur += units * unitAt(placed); openN += 1; openU += units;
      }
      if (!book || !event || !placed) continue;
      let pl = null;
      if (iPL >= 0 && !/pending/.test(result)) {
        const pm = cells[iPL].textContent.match(/([+\-−]?\d+(?:[.,]\d+)?)\s*u\b/i);
        if (pm) pl = parseNum(pm[1].replace('−', '-'));
      }
      // two bets of the same match and casa in the same minute: "key|2"…
      const base = book + '|' + event + '|' + placed;
      let key = base;
      for (let i = 2; seen.has(key); i++) key = base + '|' + i;
      seen.add(key);
      const rec = { book, event, placed, units, result, pl };
      if (JSON.stringify(liveHist[key]) !== JSON.stringify(rec)) { liveHist[key] = rec; changed = true; }
    }
    try {
      if (changed) chrome.storage.local.set({ liveHistory: liveHist });
      if (/[?&]seg=open\b/.test(location.search)) {
        const sig = JSON.stringify(open);
        if (sig !== lastOpenSig) {
          lastOpenSig = sig;
          chrome.storage.local.set({ openByBook: { books: open, n: openN, units: openU, ts: Date.now() } });
        }
      }
    } catch (e) { /* orphaned */ }
  }

  // ---------- My Bets: pending stake per bookmaker ----------

  // Above OddsHub's bets table (columns "Book", "Stake", "Result"), a bar with
  // the stake still pending at each bookmaker, in units and money.
  function renderBetsSummary() {
    if (!cfg.enabled || !document.body) return;
    for (const table of document.querySelectorAll('table')) {
      const heads = [...table.querySelectorAll('thead th')].map((th) => th.textContent.trim().toLowerCase());
      const iBook = heads.indexOf('book');
      const iStake = heads.indexOf('stake');
      const iRes = heads.indexOf('result');
      const iBetCol = heads.indexOf('bet');
      if (iBook < 0 || iStake < 0) continue;
      if (iRes >= 0 && heads.indexOf('match') >= 0 && heads.indexOf('bet') >= 0) collectBets(table, heads);

      const per = new Map();
      const byUnit = new Map();         // €/u -> pending bets placed at it
      let count = 0, total = 0, totalEur = 0;
      const uvNow = unitValue();
      for (const tr of table.querySelectorAll('tbody tr')) {
        const cells = tr.children;
        if (cells.length <= Math.max(iBook, iStake, iRes)) continue;
        const m = cells[iStake].textContent.match(/(\d+(?:[.,]\d+)?)\s*u\b/i);
        const placed = iBetCol >= 0 ? placedOf(cells[iBetCol]) : null;
        const uAt = unitAt(placed);                                   // the unit it was placed at
        // Each row says the unit it was placed at and its money ("12€ · 6€/u"),
        // in orange when that is not today's unit.
        markUnit(cells[iStake], m && placed && uvNow > 0 ? parseNum(m[1]) : null, uAt, uvNow);
        if (iRes >= 0 && !/pending|pendiente/i.test(cells[iRes].textContent)) continue;
        if (!m) continue;
        const units = parseNum(m[1]);
        const book = cells[iBook].textContent.trim() || '?';
        const eur = units * uAt;
        const b = per.get(book) || { units: 0, n: 0, eur: 0 };
        b.units += units; b.n += 1; b.eur += eur; per.set(book, b);
        if (placed && uvNow > 0) byUnit.set(uAt, (byUnit.get(uAt) || 0) + 1);
        total += units; totalEur += eur; count += 1;
      }

      let bar = table.previousElementSibling;
      if (!bar || bar.getAttribute('data-osc') !== 'bets-summary') bar = null;
      if (!count) { if (bar) bar.remove(); continue; }

      const uv = unitValue();
      const fmtLine = (units, n, eur) => fmt(units, '.', 2) + 'u' + (uv > 0 ? ' · ' + fmt(eur, '.', 2) + currency() : '') + ' (' + n + ')';
      const items = [...per.entries()].sort((a, b) => b[1].units - a[1].units)
        .map(([book, b]) => [book, fmtLine(b.units, b.n, b.eur)]);
      const units = [...byUnit.entries()].sort((a, b) => a[0] - b[0]);
      const unitsLine = units.length > 1 ? units.map(([u, n]) => n + ' a ' + fmt(u, '.', 2) + currency() + '/u').join(' · ') : '';
      const key = JSON.stringify([items, fmtLine(total, count, totalEur), unitsLine]);
      if (bar && bar.dataset.key === key) continue;

      if (!bar) {
        bar = document.createElement('div');
        bar.setAttribute('data-osc', 'bets-summary');
        bar.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;padding:8px 20px;' +
          'font-size:12px;border-bottom:1px solid rgba(127,127,127,.25);';
        table.insertAdjacentElement('beforebegin', bar);
      }
      bar.dataset.key = key;
      bar.textContent = '';
      const title = document.createElement('span');
      title.textContent = 'Pendiente por casa:';
      title.style.cssText = 'opacity:.6;text-transform:uppercase;letter-spacing:.08em;font-size:10.5px;';
      bar.appendChild(title);
      for (const [book, line] of items) {
        const chip = document.createElement('span');
        const name = document.createElement('span');
        name.textContent = book + ' ';
        name.style.opacity = '.7';
        chip.append(name, line);
        bar.appendChild(chip);
      }
      if (unitsLine) {
        const u = document.createElement('span');
        u.textContent = unitsLine;
        u.title = 'Apuestas pendientes según la unidad que había al hacerlas';
        u.style.cssText = 'color:#f5a623;';
        bar.appendChild(u);
      }
      const tot = document.createElement('span');
      tot.textContent = 'Total ' + fmtLine(total, count, totalEur);
      tot.style.cssText = 'font-weight:600;margin-left:auto;';
      bar.appendChild(tot);
    }
  }

  function markUnit(cell, units, uAt, uvNow) {
    if (!(units > 0) || !(uAt > 0)) {
      if (cell.hasAttribute('data-osc-unit')) { cell.removeAttribute('data-osc-unit'); cell.removeAttribute('data-osc-unit-old'); }
      return;
    }
    const txt = fmt(units * uAt, '.', 2) + currency() + ' · ' + fmt(uAt, '.', 2) + currency() + '/u';
    if (cell.getAttribute('data-osc-unit') !== txt) cell.setAttribute('data-osc-unit', txt);
    const old = Math.abs(uAt - uvNow) > 1e-9;
    if (old !== cell.hasAttribute('data-osc-unit-old')) {
      if (old) cell.setAttribute('data-osc-unit-old', '1'); else cell.removeAttribute('data-osc-unit-old');
    }
  }

  // ---------- OddsHub's staking plan ----------

  // Reads Settings → Staking plan while it is open: "Bankroll (units)",
  // "Kelly fraction (%)", "Max per bet (units)" and "1 unit is worth"
  // (amount + currency select). Stored for the bookmaker pages too.
  let lastPlanCheck = 0;
  function readPlanPanel() {
    if (Date.now() - lastPlanCheck < 1500) return;
    lastPlanCheck = Date.now();
    const maxLab = findLabelText(document.body, /^\s*max per bet\s*\(units\)\s*$/i);
    if (!maxLab) return;
    const field = (re) => {
      const l = findLabelText(document.body, re);
      const i = l && findInputForLabel(l);
      return i ? parseNum(i.value) : NaN;
    };
    const bankroll = field(/^\s*bankroll\s*\(units\)\s*$/i);
    const kelly = field(/^\s*kelly fraction\s*\(%\)\s*$/i);
    const maxUnits = field(/^\s*max per bet\s*\(units\)\s*$/i);
    if (!(bankroll > 0 && kelly > 0 && kelly <= 100 && maxUnits > 0)) return;
    let uv = 0, cur = '';
    const unitLab = findLabelText(document.body, /^\s*1 unit is worth\s*$/i);
    if (unitLab) {
      const inp = findInputForLabel(unitLab);
      uv = inp ? parseNum(inp.value) || 0 : 0;
      let box = unitLab.parentElement;
      for (let i = 0; box && i < 4 && !box.querySelector('select'); i++) box = box.parentElement;
      const sel = box && box.querySelector('select');
      const t = sel && sel.selectedIndex >= 0 ? sel.options[sel.selectedIndex].text + ' ' + sel.value : '';
      cur = /€|eur/i.test(t) ? '€' : /\$|usd/i.test(t) ? '$' : /£|gbp/i.test(t) ? '£' : '';
      if (!cur) uv = 0; // no currency chosen: OddsHub shows no money
    }
    const next = { bankroll, kelly, maxUnits, unitValue: uv, currency: cur };
    if (JSON.stringify(next) === JSON.stringify(plan)) return;
    try {
      chrome.storage.local.set({ ohPlan: { ...next, ts: Date.now() } });
      // When the unit value changes, note it: "Casas y saldos" allows one rise a week.
      if (uv > 0) {
        chrome.storage.local.get('unitHistory', (o) => {
          const h = o.unitHistory || [];
          const last = h[h.length - 1];
          if (!last || last.unit !== uv) chrome.storage.local.set({ unitHistory: [...h, { unit: uv, ts: Date.now() }].slice(-50) });
        });
      }
    } catch (e) { /* orphaned */ }
  }

  function setPlan(p) {
    plan = { ...PLAN_DEFAULTS, ...(p || {}) };
    delete plan.ts;
  }

  // ---------- odds checker ----------

  // Every few minutes (cfg.checkMins) the background worker reads the odds of
  // the table's bets at their bookmaker (comprobar.js); each "bet at" link
  // gets the outcome after it, by CSS (the row's own text does not change).
  // Only with the page in view: coming back to it checks at once if due.
  // Rows merged into another casa's (mergeKambi) are checked as well: the
  // casa's button says its own result.
  const checks = new Map();                 // bet key -> { state, odds, why, ts }
  let checking = false, nextTry = 0, checkError = '';

  // The bet's market ("ML HT", "Spread"): what its cell says besides the bet.
  function marketOf(tr, bet) {
    if (!bet) return '';
    const cell = [...tr.querySelectorAll('td')].find((td) => td.textContent.replace(/\s+/g, ' ').includes(bet) ||
      [...td.querySelectorAll('[title]')].some((e) => e.getAttribute('title') === bet));
    if (!cell) return '';
    const parts = [], w = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) parts.push(siteText(n).trim());
    return parts.filter(Boolean).join(' ').replace(/\s+/g, ' ').replace(bet, ' ').trim();
  }
  // Speedybet's links have no event: another Kambi row of the match has it.
  const brandHasEvent = (book) => KAMBI_BOOK.test(book || '');
  // PokerStars counts cards its own way: the EV of its «Más» goes with that fair, as in the row's own mark
  function fairFor(i, fair) {
    if (cfg.cardsRule === false || !(fair > 1) || !/pokerstars/i.test(i.bookName || '') || typeof OHCards === 'undefined') return fair;
    const ct = OHCards.parse(i.bet || ''), f = ct && OHCards.fair(ct.side, ct.line, ct.team, fair);
    return f && ct.side === 'over' && f > fair ? f : fair;
  }
  function checkRows() {
    const rows = [];
    for (const a of document.querySelectorAll('a[data-testid="bet-at"]')) {
      const tr = a.closest('tr');
      if (!tr || tr.hasAttribute('data-osc-twin') || repeated.has(tr)) continue;
      const i = betInfo(a), market = marketOf(tr, i.bet), fr = tr.textContent.match(FAIR_RE);
      rows.push({ a, tr, shown: a.getClientRects().length > 0, price: priceOf(a), fair: fairFor(i, fr ? parseNum(fr[1]) : NaN),
        key: [i.bookName, i.match, i.bet, market].join('|'),
        send: { book: i.bookName, href: a.href, id: brandHasEvent(i.bookName) ? kambiEventNear(a) : null, match: i.match, bet: i.bet, market } });
    }
    return rows;
  }
  const ageText = (ts) => { const m = Math.floor((Date.now() - ts) / 60000); return m < 1 ? 'ahora mismo' : 'hace ' + m + ' min'; };

  // What to show for a row, against the price OddsHub has on it now.
  function verdict(row, r) {
    if (!r) return null;
    if (r.state === 'unknown') return { tone: 'none', text: '?', tip: 'Sin comprobar: ' + r.why + '.', kind: 'none' };
    if (r.state !== 'open') {
      return { tone: 'bad', kind: 'gone', text: r.state === 'suspended' ? '✗ suspendida' : r.state === 'started' ? '✗ empezado' : '✗ ya no está', tip: 'Comprobado: ' + r.why + '.' };
    }
    const ev = row.fair > 1 ? (r.odds / row.fair - 1) * 100 : NaN;
    const evText = isFinite(ev) ? ' · EV ' + signed(ev, 1) : '';
    if (!(row.price > 1) || Math.abs(r.odds - row.price) < 0.0055) return { tone: 'ok', kind: 'same', text: '✓', tip: 'La cuota sigue en ' + fmt(r.odds) + '.' };
    const down = r.odds < row.price;
    return { tone: !down ? 'ok' : ev >= evMinAt(r.odds) && ev > 0 ? 'mid' : 'bad', kind: down ? 'down' : 'up',
      text: (down ? '▼ ' : '▲ ') + fmt(r.odds) + evText,
      tip: 'La casa la tiene ahora a ' + fmt(r.odds) + ' (OddsHub: ' + fmt(row.price) + ').' };
  }
  function clearCheck(a) {
    a.removeAttribute('data-osc-chk'); a.removeAttribute('data-osc-chktone');
    if (a.hasAttribute('data-osc-chktip')) { a.removeAttribute('title'); a.removeAttribute('data-osc-chktip'); }
  }
  function clearChecks() {
    document.querySelectorAll('[data-osc-chk],[data-osc-chktone]').forEach(clearCheck);
    document.querySelectorAll('[data-osc="check-bar"]').forEach((b) => b.remove());
  }
  const setAttr = (el, k, v) => { if (el.getAttribute(k) !== v) el.setAttribute(k, v); };

  function renderChecks() {
    if (dead || !cfg.enabled || !cfg.checkOdds || !document.body) { clearChecks(); return; }
    const rows = checkRows();
    if (!rows.length) { clearChecks(); return; }
    const n = { same: 0, up: 0, down: 0, gone: 0, none: 0 };
    let oldest = 0;
    for (const row of rows) {
      const r = checks.get(row.key), v = verdict(row, r);
      const el = row.shown ? row.a : kinButton(row.tr);
      if (row.shown) { n[v ? v.kind : 'none']++; if (r) oldest = Math.min(oldest || r.ts, r.ts); }
      if (!el) continue;
      if (!v) { if (el.hasAttribute('data-osc-chktone')) clearCheck(el); continue; }
      setAttr(el, 'data-osc-chktone', v.tone);
      setAttr(el, 'data-osc-chk', v.text);
      if (row.shown && (!el.title || el.hasAttribute('data-osc-chktip'))) {    // (a button keeps its own title)
        setAttr(el, 'data-osc-chktip', '1');
        setAttr(el, 'title', v.tip + ' (' + ageText(r.ts) + ')');
      }
    }
    renderCheckBar(n, oldest);
    maybeCheck(rows);
  }
  // the button of a merged row's casa, in the row that is shown
  function kinButton(tr) {
    return kinButtons.get(tr) || null;
  }
  function renderCheckBar(n, oldest) {
    let bar = document.querySelector('[data-osc="check-bar"]');
    if (!bar) {
      bar = document.createElement('button');
      bar.type = 'button';
      bar.setAttribute('data-osc', 'check-bar');
      bar.title = 'Comprobar ahora las cuotas de la tabla';
      bar.style.cssText = 'position:fixed;z-index:2147483000;left:12px;bottom:12px;background:#161b22;color:#e6edf3;border:1px solid #30363d;' +
        'border-radius:999px;padding:7px 13px;font:600 12px sans-serif;cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.4);';
      bar.addEventListener('click', () => { runCheck(checkRows()); renderChecks(); });
      document.body.appendChild(bar);
    }
    const parts = [n.same + (n.same === 1 ? ' sigue' : ' siguen'), n.up && n.up + (n.up === 1 ? ' sube' : ' suben'), n.down && n.down + (n.down === 1 ? ' baja' : ' bajan'),
      n.gone && n.gone + (n.gone === 1 ? ' ya no está' : ' ya no están'), n.none && n.none + ' sin comprobar'];
    const text = checking ? 'Comprobando cuotas…' : checkError ? 'Cuotas: ' + checkError + ' ↻'
      : !oldest ? 'Comprobar cuotas ↻' : 'Cuotas: ' + parts.filter(Boolean).join(' · ') + ' · ' + ageText(oldest) + ' ↻';
    if (bar.textContent !== text) bar.textContent = text;
  }
  // When one is due, all those past half their time go with it; a bet that has
  // just come in (or into view: the table only holds the rows on screen), soon.
  function maybeCheck(rows) {
    if (checking || document.hidden || !(cfg.checkMins > 0) || Date.now() < nextTry) return;
    const every = cfg.checkMins * 60000, age = (r) => { const c = checks.get(r.key); return c ? Date.now() - c.ts : Infinity; };
    if (rows.some((r) => age(r) >= every)) runCheck(rows.filter((r) => age(r) >= every / 2));
  }
  function runCheck(rows) {
    if (checking || dead || !rows.length) return;
    checking = true;
    const done = (res) => {
      const ok = !!(res && res.results);
      checking = false;
      checkError = ok ? '' : 'no se han podido comprobar';
      nextTry = Date.now() + (ok ? 5000 : 30000);
      if (ok) for (const k of Object.keys(res.results)) checks.set(k, res.results[k]);
      for (const [k, r] of checks) if (Date.now() - r.ts > 60 * 60000) checks.delete(k);
      schedule();
    };
    const send = [...new Map(rows.map((r) => [r.key, { ...r.send, key: r.key, price: r.price }])).values()];
    try {
      chrome.runtime.sendMessage({ type: 'checkOdds', rows: send }, (res) => { void chrome.runtime.lastError; done(res); });
    } catch (e) { done(null); /* orphaned */ }
  }

  // ---------- lifecycle ----------

  // After the extension is updated or reloaded, this copy of the script is
  // cut off from it. Undo its changes and ask for a reload.
  let dead = false;
  function checkAlive() {
    if (dead) return;
    let ok = false;
    try { ok = !!(chrome.runtime && chrome.runtime.id); } catch (e) { ok = false; }
    if (ok) return;
    dead = true;
    try { restoreAll(); } catch (e) { /* best effort */ }
    const bar = document.createElement('div');
    bar.textContent = 'La extensión Apostar se ha actualizado: recarga la página (F5).';
    bar.style.cssText = 'position:fixed;z-index:2147483647;left:50%;top:10px;transform:translateX(-50%);' +
      'background:#f5a623;color:#111;font:600 13px sans-serif;padding:8px 14px;border-radius:6px;cursor:pointer;';
    bar.onclick = () => location.reload();
    document.documentElement.appendChild(bar);
  }
  setInterval(checkAlive, 2000);
  // The background pings open tabs after an update to find orphaned scripts.
  try {
    chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
      if (msg && msg.type === 'osc-ping') sendResponse('pong');
    });
  } catch (e) { /* orphaned */ }

  function restoreAll() {
    clearChecks();
    document.querySelectorAll('[data-osc="bets-summary"]').forEach((b) => b.remove());
    document.querySelectorAll('[data-osc-unit]').forEach((c) => { c.removeAttribute('data-osc-unit'); c.removeAttribute('data-osc-unit-old'); });
    document.querySelectorAll('[data-osc-psev],[data-osc-fairps]').forEach(clearCardsEv);
    for (const input of [...moneyFields.keys()]) removeMoneyField(input);
    for (const [input, rec] of stakeRecs) {
      if (input.isConnected && rec.ours !== null && input.value.trim() === rec.ours && rec.site !== null) {
        setSiteInput(input, String(rec.site));
      }
    }
    stakeRecs.clear();
    for (const [node, rec] of touched) {
      if (node.isConnected && node.nodeValue === rec.written) {
        node.nodeValue = rec.original;
        if (node.parentElement) clearMarks(node.parentElement);
      }
    }
    touched.clear();
  }

  function prune() {
    for (const node of touched.keys()) if (!node.isConnected) touched.delete(node);
    for (const input of [...moneyFields.keys()]) if (!input.isConnected) removeMoneyField(input);
    for (const input of [...stakeRecs.keys()]) if (!input.isConnected) stakeRecs.delete(input);
  }

  // Throttled rescans driven by DOM mutations (the terminal updates live).
  let pending = false;
  function schedule() {
    if (pending) return;
    pending = true;
    setTimeout(() => {
      pending = false;
      if (dead) return;
      prune();
      scan();
      readPlanPanel();
      renderBetsSummary();
      renderChecks();
    }, 120);
  }

  function injectStyle() {
    const style = document.createElement('style');
    style.textContent =
      '[data-osc-capped="1"]{color:#f5a623 !important;font-weight:600;}' +
      '[data-osc-money]::after{content:" · " attr(data-osc-money);font-size:14px;font-weight:700;letter-spacing:0;white-space:nowrap;}' +
      '[data-osc-warntext]::after{content:" " attr(data-osc-warntext);color:#ff5c5c;font-weight:600;white-space:nowrap;}' +
      '[data-osc-warn="1"]{color:#ff5c5c !important;font-weight:600;}' +
      '[data-osc-unit]::after{content:" · " attr(data-osc-unit);font-size:11px;opacity:.6;white-space:nowrap;}' +
      '[data-osc-unit-old]::after{color:#f5a623;opacity:1;font-weight:600;}' +
      '[data-osc-psev]{white-space:nowrap;cursor:help;}' +
      '[data-osc-pstone=ok],[data-osc-pstone=bad]{color:#ff4d4d !important;text-decoration:line-through;text-decoration-color:#ff4d4d;}' +
      '[data-osc-psev]::after{content:attr(data-osc-psev);display:inline-block;margin:0 8px;font-size:15px;line-height:1.1;' +
      'font-weight:800;text-decoration:none;vertical-align:-1px;white-space:nowrap;}' +
      '[data-osc-pstone=ok]::after{color:#2ecc71;}' +
      '[data-osc-pstone=bad]::after{color:#ff4d4d;}' +
      '[data-osc-pstone=up]::after{color:#2ecc71;font-size:12px;font-weight:700;}' +
      '[data-osc-fairps]{font-size:0 !important;cursor:help;}' +
      '[data-osc-fairps]::before{content:attr(data-osc-fairps);font-size:13px;font-weight:800;}' +
      'span[data-osc-fairps]::before{font-size:11px;}' +
      '[data-osc-fairtone=bad]::before{color:#ff4d4d;}' +
      '[data-osc-fairtone=up]::before{color:#2ecc71;}' +
      '[data-osc-chk]::after{content:attr(data-osc-chk);margin-left:6px;font-size:12px;font-weight:700;white-space:nowrap;}' +
      'button[data-osc=kambi][data-osc-chk]::after{content:attr(data-osc-label) " " attr(data-osc-chk);margin-left:0;}' +
      '[data-osc-chktone=ok]::after{color:#2ecc71;}' +
      '[data-osc-chktone=mid]::after{color:#f5a623;}' +
      '[data-osc-chktone=bad]::after{color:#ff4d4d;}' +
      '[data-osc-chktone=none]::after{color:#8b949e;font-weight:500;}' +
      'tr[data-osc-twin],tr[data-osc-kin]{display:none !important;}' +
      'button[data-osc=kambi]{margin-left:6px;padding:1px 7px;border:1px solid currentColor;border-radius:4px;background:none;color:inherit;font:inherit;font-size:12px;opacity:.8;cursor:pointer;white-space:nowrap;}' +
      'button[data-osc=kambi]:hover{opacity:1;}button[data-osc=kambi]::after{content:attr(data-osc-label);}';
    (document.head || document.documentElement).appendChild(style);
  }

  function num(v, fallback, min = 0) {
    const n = Number(v);
    return isFinite(n) && n >= min ? n : fallback;
  }

  function applySettings(next) {
    restoreAll();
    cfg = { ...DEFAULTS, ...next };
    cfg.unitValue = num(cfg.unitValue, 0);
    cfg.evCap = num(cfg.evCap, DEFAULTS.evCap);
    cfg.evMin = num(cfg.evMin, DEFAULTS.evMin);
    cfg.evMinHigh = num(cfg.evMinHigh, DEFAULTS.evMinHigh);
    cfg.oddsWarn = num(cfg.oddsWarn, DEFAULTS.oddsWarn);
    cfg.checkMins = num(cfg.checkMins, DEFAULTS.checkMins);
    cfg.currency = String(cfg.currency || '').trim().slice(0, 4);
    scan();
    renderBetsSummary();
  }

  injectStyle();
  try {
    chrome.storage.local.set({ ohScript: { version: chrome.runtime.getManifest().version, path: location.pathname, ts: Date.now() } });
  } catch (e) { /* orphaned */ }
  // Typing in the Track bet dialog changes input values without DOM mutations.
  document.addEventListener('input', schedule, true);
  setInterval(() => { if (!document.hidden) schedule(); }, 800);
  new MutationObserver(schedule).observe(document.documentElement, {
    childList: true,
    subtree: true,
    characterData: true,
  });

  if (typeof chrome !== 'undefined' && chrome.storage && chrome.storage.sync) {
    chrome.storage.sync.get(DEFAULTS, applySettings);
    chrome.storage.local.get(['bookieReading', 'ohPlan', 'splitParts', 'slipTyped'], (o) => {
      lastReading = o.bookieReading || null;
      splitParts = o.splitParts || []; slipTyped = o.slipTyped || [];
      setPlan(o.ohPlan);
      restoreAll();
      scan();
      renderBetsSummary();
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'local' && changes.ohPlan) {
        setPlan(changes.ohPlan.newValue);
        restoreAll();
        schedule();
      }
      if (area === 'local' && changes.splitParts) { splitParts = changes.splitParts.newValue || []; schedule(); }
      if (area === 'local' && changes.slipTyped) { slipTyped = changes.slipTyped.newValue || []; schedule(); }
      if (area === 'local' && changes.bookieReading) {
        lastReading = changes.bookieReading.newValue || null;
        schedule();
      }
      if (area !== 'sync') return;
      const next = { ...cfg };
      for (const k of Object.keys(changes)) next[k] = changes[k].newValue;
      applySettings(next);
    });
  } else {
    applySettings({});
  }
})();
