// One bet placed at several casas (Paf and then Speedybet): each part, as its receipt says it, so
// the next casa's card tells what is already on it and OddsHub's Track gets the whole, once.
// splitParts (storage): [{ id, ts, pendingTs, match, bet, live, moved, fair, book, odds, euros, units,
// group (the first casa's link), placed (its receipt was read), alert (from an alert, not from OddsHub), akey (which alert), saved (in a saved Track) }]
(function () {
  'use strict';
  const KEEP = 6 * 3600e3;
  const words = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[\u2212\u2013](?=\d)/g, '-').replace(/,(?=\d)/g, '.')
    .split(/[^a-z0-9.+-]+/).map((w) => w.replace(/^\++|^-+(?!\d)|[.+-]+$/g, '')).filter(Boolean);
  const isNum = (w) => /^-?\d+(\.\d+)?$/.test(w);
  const teams = (m) => words(m).filter((w) => !/^(v|vs)$/.test(w)).join(' ');
  // «Over 2.5» of a row and «Over 2.5 · Totals» of the Track window: one has the other's words, the
  // same numbers and nearly the same fair
  // «Arab v Abo» and «ArabvAbo» (the «v» in a tag of its own) are the same match
  const glued = (m) => String(m || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s(vs?\.?|-)\s/, 'v').replace(/[^a-z0-9]+/g, '');
  // the match's number at Kambi: the same at Paf, Speedybet and LeoVegas
  const kambi = (x) => x.ev || (x.bookie === 'kambi' && x.eventId) || null;
  const PART = /^(\d(st|nd|rd|th)|half|ht|quarter|period|set|corners?|cards?|bookings?|team|mitad|parte|tarjetas?)$/;
  // Each alert is a divergence of its moment, with its own EV: a bet from another alert, or from
  // OddsHub, is another bet, though the line is the same
  const alertKey = (x) => x.akey || (x.alert && x.alert.key) || '';
  const sameTeams = (a, b) => !!(a.match && b.match && (teams(a.match) === teams(b.match) || glued(a.match) === glued(b.match)));
  const sameMatch = (a, b) => (a.live && b.live ? a.live.id === b.live.id : !!(kambi(a) && kambi(a) === kambi(b)) || sameTeams(a, b));
  function sameBet(a, b) {
    if (a.group && a.group === b.group) return true;         // one opened from the other's card («Apostar en segunda casa»)
    if (alertKey(a) !== alertKey(b)) return false;
    if (a.live && b.live) return a.live.id === b.live.id && a.live.market === b.live.market && a.live.side === b.live.side;
    if (!a.bet || !b.bet) return false;
    const gap = a.fair > 1 && b.fair > 1 ? Math.abs(a.fair / b.fair - 1) : 0;
    if (gap > 0.15) return false;
    if (!(kambi(a) && kambi(a) === kambi(b)) && !sameTeams(a, b)) return false;
    const A = words(a.bet), B = words(b.bet);
    if (A.slice().sort().join(' ') === B.slice().sort().join(' ')) return true;
    const [s, l] = A.length < B.length ? [A, B] : [B, A];
    const more = l.filter((w) => !s.includes(w));         // «Totals», «Full Time Result»…: the market's name; «1st Half»: maybe another bet
    return gap < (more.some((w) => PART.test(w)) ? 0.04 : 0.1) && s.some((w) => !isNum(w)) && s.every((w) => l.includes(w)) && l.filter(isNum).length === s.filter(isNum).length;
  }
  const of = (parts, bet) => (parts || []).filter((x) => Date.now() - x.ts < KEEP && sameBet(x, bet));
  // the whole: what was put, and the odds that pay the same (each casa's weighs what was put there)
  function sum(parts) {
    const euros = parts.reduce((a, x) => a + x.euros, 0);
    return { euros: Math.round(euros * 100) / 100, odds: parts.reduce((a, x) => a + x.euros * x.odds, 0) / euros };
  }
  const n2 = (v) => (Math.round(v * 100) / 100).toLocaleString('es-ES', { maximumFractionDigits: 2, useGrouping: false });
  const say = (parts, cur = '€') => parts.map((x) => (x.euros > 0 ? n2(x.euros) + ' ' + cur : n2(x.units) + 'u') + ' en ' + x.book + (x.odds > 1 ? ' a ' + n2(x.odds) : '')).join(' + ');

  // the list with a part added: a receipt read again is the same part, and one of a bet whose
  // Track was saved before its receipt takes that one's place
  function add(parts, p) {
    const list = parts.filter((x) => Date.now() - x.ts < KEEP);
    const old = list.find((x) => x.id === p.id) || (p.placed && list.find((x) => !x.placed && x.pendingTs === p.pendingTs && x.book === p.book));
    if (old) return list.map((x) => (x === old ? { ...p, ts: old.placed ? old.ts : p.ts, saved: old.saved || p.saved } : x));
    return [...list, p];
  }
  globalThis.SPLIT = { sameBet, sameMatch, of, sum, say, add, n2 };
})();
