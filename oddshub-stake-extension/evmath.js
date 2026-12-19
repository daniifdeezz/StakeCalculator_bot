// EV of each bookmaker's line against Pinnacle, for «Buscar en OddsHub».
// The same idea as the tracker's edge.py:
// - Pinnacle without its margin is the fair price;
// - the same line as Pinnacle: its fair odds straight;
// - another line (points sports): the score as a normal around what
//   Pinnacle's lines say (sd 1.2·√points left for totals, 0.85·√points left for
//   the margin), integer lines with their push. Football etc.: only the same line.
// Stake: Kelly on it, capped by EV tiers in units (the bot's /stake defaults).
'use strict';
const EVM = (() => {
  const erf = (x) => {            // Abramowitz-Stegun 7.1.26
    const s = Math.sign(x); x = Math.abs(x);
    const t = 1 / (1 + 0.3275911 * x);
    const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
    return s * y;
  };
  const Phi = (x) => 0.5 * (1 + erf(x / Math.SQRT2));
  const POINTS = /basketball|american-football|handball|tennis|volleyball|rugby/;

  // P(over L) etc. for an integer score X ~ N(mu, sd)
  const ou = (L, mu, sd) => {
    const win = 1 - Phi((Math.floor(L) + 0.5 - mu) / sd);
    const lose = Phi((Math.ceil(L) - 0.5 - mu) / sd);
    const push = Number.isInteger(L) ? Math.max(0, 1 - win - lose) : 0;
    return { win, lose: Number.isInteger(L) ? lose : 1 - win, push };
  };
  // the mu that makes P(over L) / (P(over)+P(under)) = p
  const fitMu = (L, p, sd) => {
    let lo = L - 8 * sd, hi = L + 8 * sd;
    for (let i = 0; i < 60; i++) {
      const mid = (lo + hi) / 2;
      const r = ou(L, mid, sd);
      if (r.win / (r.win + r.lose) < p) lo = mid; else hi = mid;
    }
    return (lo + hi) / 2;
  };
  const noVig = (a, b) => (a > 1 && b > 1 ? (1 / a) / (1 / a + 1 / b) : null);

  // a market's lines as "over L" on one number: totals as they are; spreads on
  // the home margin, home -h being over h... i.e. margin > -hdp: over L = -hdp.
  const asOver = (kind, hdp) => (kind === 'spread' ? -hdp : hdp);
  const kindOf = (name) => (/spread|handicap/i.test(name) ? 'spread' : /total/i.test(name) ? 'total' : null);

  // The model of one market from Pinnacle's lines: { exact: Map(hdp -> pA), mu, sd }
  function model(kind, pinLines, ctx) {
    const exact = new Map();
    for (const l of pinLines || []) { const p = noVig(l.a, l.b); if (p != null && l.hdp != null) exact.set(l.hdp, p); }
    const out = { kind, exact, mu: null, sd: null };
    if (!exact.size || !POINTS.test(ctx.sport || '')) return out;
    const scored = ctx.live && ctx.scores ? (+ctx.scores.home || 0) + (+ctx.scores.away || 0) : 0;
    let sd;
    if (kind === 'total') {
      const main = [...exact.entries()].sort((x, y) => Math.abs(x[1] - 0.5) - Math.abs(y[1] - 0.5))[0][0];
      sd = 1.2 * Math.sqrt(Math.max(main - scored, 1));
    } else {
      const tot = ctx.total || (/basketball/.test(ctx.sport) ? 160 : 45);
      sd = 0.85 * Math.sqrt(Math.max(tot - scored, 1));
    }
    let sw = 0, sm = 0;
    for (const [hdp, p] of exact) {
      if (p < 0.03 || p > 0.97) continue;
      const w = p * (1 - p);
      sm += w * fitMu(asOver(kind, hdp), p, sd); sw += w;
    }
    if (sw > 0) { out.mu = sm / sw; out.sd = sd; }
    return out;
  }

  // {win, lose, push, how} of side 'a' (home / over) or 'b' at line hdp
  function prob(m, side, hdp) {
    const L = asOver(m.kind, hdp);
    let r = null, how = null;
    if (m.mu != null) { r = ou(L, m.mu, m.sd); how = 'modelo'; }
    if (m.exact.has(hdp)) {
      const p = m.exact.get(hdp), push = r ? r.push : 0;
      r = { win: p * (1 - push), lose: (1 - p) * (1 - push), push }; how = 'exacta';
    }
    if (!r) return null;
    return side === 'a' ? { ...r, how } : { win: r.lose, lose: r.win, push: r.push, how };
  }

  const ev = (r, odds) => r.win * odds + r.push - 1;
  const kelly = (r, odds) => {
    const b = odds - 1;
    return b > 0 && r.win + r.lose > 0 ? Math.max(0, (r.win * b - r.lose) / (b * (r.win + r.lose))) : 0;
  };
  const TIERS = { pre: [[8, 3], [15, 5], [30, 10]], live: [[8, 2], [15, 3], [30, 5]] };
  const KELLY = { pre: 0.25, live: 0.15 };
  const MIN_EV = 8;
  // euros to put: { eur, cap, capped } or null below the minimum EV
  function stake(r, odds, live, unit) {
    const e = ev(r, odds) * 100;
    if (e < MIN_EV || !(unit > 0)) return null;
    const kind = live ? 'live' : 'pre';
    let capU = TIERS[kind][0][1];
    for (const [at, u] of TIERS[kind]) if (e >= at) capU = u;
    const cap = capU * unit;
    const k = 100 * unit * KELLY[kind] * kelly(r, odds);
    return { eur: Math.round(Math.min(k, cap)), cap, capped: k >= cap };
  }
  return { model, prob, ev, kelly, stake, kindOf, noVig, Phi, MIN_EV };
})();
if (typeof module !== 'undefined') module.exports = EVM;
