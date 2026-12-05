// PokerStars' card points against Pinnacle's, shared by the OddsHub rows
// (content.js) and the card on PokerStars (bookie.js).
//
// Pinnacle "Bookings": a yellow is 1, a red 2, a second yellow is ignored
// (3 at most per player). PokerStars' football rules count cards: a straight
// red is 1, two yellows and the red are 2 (its market says "MÁX. 2 POR
// JUGADOR"; Pinnacle's cap is 3). So every red counts one less at
// PokerStars: its "Más" are worth less than OddsHub's fair (Pinnacle's)
// says, and its "Menos" more. How much: OddsHub's fair gives the expected
// yellows (Poisson), with usual red-card rates per match.
var OHCards = (() => {
  'use strict';
  const REDS = { match: { second: 0.09, straight: 0.08 }, team: { second: 0.045, straight: 0.04 } };
  function poisson(l, n) { const p = [Math.exp(-l)]; for (let k = 1; k <= n; k++) p.push((p[k - 1] * l) / k); return p; }
  // P(yellows + w2 · second-yellow reds + w1 · straight reds > line)
  function cardsOver(lambda, line, reds, w2, w1) {
    const y = poisson(lambda, 60), a = poisson(reds.second, 4), b = poisson(reds.straight, 4);
    let p = 0;
    for (let i = 0; i <= 4; i++) for (let j = 0; j <= 4; j++) {
      const need = Math.floor(line - w2 * i - w1 * j) + 1;          // yellows still needed
      let tail = 1;
      for (let k = 0; k < need && k <= 60; k++) tail -= y[k];
      p += a[i] * b[j] * (need <= 0 ? 1 : Math.max(0, tail));
    }
    return p;
  }
  // OddsHub's fair for a card points bet -> its fair under PokerStars' count
  // (.5 lines only). team: one team's cards, not the match's.
  function fair(side, line, team, pinFair) {
    line = parseFloat(line);
    if (!(pinFair > 1) || Math.abs((line % 1) - 0.5) > 1e-9) return null;
    const reds = team ? REDS.team : REDS.match;
    const pOver = side === 'over' ? 1 / pinFair : 1 - 1 / pinFair;
    let lo = 0.01, hi = 30;
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2;
      if (cardsOver(mid, line, reds, 3, 2) < pOver) lo = mid; else hi = mid;
    }
    const ps = cardsOver((lo + hi) / 2, line, reds, 2, 1);
    const p = side === 'over' ? ps : 1 - ps;
    return p > 0.001 && p < 0.999 ? Math.round((1 / p) * 1000) / 1000 : null;
  }
  // "Over 5.5 Bookings", "Stoke City Over 2.5 Bookings", "Bookings Totals
  // Home Over 2.5" -> { side, line, team } or null.
  function parse(bet) {
    const t = String(bet || '');
    if (!/booking|card|tarjeta/i.test(t)) return null;
    const m = t.match(/\b(over|under|m[aá]s de|menos de)\s*(\d+(?:[.,]\d+)?)/i);
    if (!m) return null;
    const side = /^(over|m)/i.test(m[1]) && !/^menos/i.test(m[1]) ? 'over' : 'under';
    const before = t.slice(0, m.index).replace(/\b(bookings?|cards?|totals?|tarjetas?)\b/gi, '').trim();
    const team = /\b(home|away|local|visitante)\b/i.test(t) || /[a-z]{3,}/i.test(before);
    return { side, line: m[2].replace(',', '.'), team };
  }
  return { fair, parse };
})();
