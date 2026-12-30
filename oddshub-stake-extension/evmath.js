// EV of each bookmaker's line against Pinnacle, for «Buscar en OddsHub».
// The same idea as the tracker's edge.py:
// - Pinnacle without its margin is the fair price;
// - the same line as Pinnacle: its fair odds straight;
// - another line (points sports): the score as a normal around what
//   Pinnacle's lines say (sd 1.2·√points left for totals, 0.85·√points left for
//   the margin), integer lines with their push;
// - another line (football, hockey): goals left as a Poisson fitted to Pinnacle's
//   totals, the margin as a Skellam fitted to its handicaps; Asian lines (.25/.75)
//   half on each neighbour line (half won / half pushed).
// Stake: Kelly on it, capped by EV tiers in units (the bot's /stake plan).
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
  const GOALS = /^(?:football|soccer|ice-hockey|hockey)$/;   // not american-football

  // ---- goals: a pmf { lo, p[] } of X = lo + i
  const pois = (lam, n) => { const p = []; let t = Math.exp(-lam); for (let k = 0; k <= n; k++) { p.push(t); t *= lam / (k + 1); } return p; };
  const totalD = (lam, scored) => ({ lo: scored, p: pois(lam, 30) });
  const marginD = (lh, la, diff) => {
    const ph = pois(lh, 20), pa = pois(la, 20), p = new Array(41).fill(0);
    for (let i = 0; i <= 20; i++) for (let j = 0; j <= 20; j++) p[i - j + 20] += ph[i] * pa[j];
    return { lo: diff - 20, p };
  };
  // {win, lose, push} of 'over L' (shares of the stake: an Asian half-won is half win, half push)
  function settle(d, L) {
    const q = Math.round(L * 4) / 4;
    if (Math.abs(q * 2 - Math.round(q * 2)) > 1e-9) {
      const a = settle(d, q - 0.25), b = settle(d, q + 0.25);
      return { win: (a.win + b.win) / 2, lose: (a.lose + b.lose) / 2, push: (a.push + b.push) / 2 };
    }
    let win = 0, lose = 0, push = 0;
    d.p.forEach((pr, i) => { const x = d.lo + i; if (x > q + 1e-9) win += pr; else if (x < q - 1e-9) lose += pr; else push += pr; });
    return { win, lose, push };
  }
  // the x in [lo, hi] where f (growing) gives p
  const solve = (f, p, lo, hi) => { for (let i = 0; i < 50; i++) { const m = (lo + hi) / 2; if (f(m) < p) lo = m; else hi = m; } return (lo + hi) / 2; };
  const share = (r) => (r.win + r.lose > 0 ? r.win / (r.win + r.lose) : 0.5);

  function goals(kind, exact, ctx, out) {
    const live = ctx.live && ctx.scores && ctx.scores.home != null;
    const scored = live ? (+ctx.scores.home || 0) + (+ctx.scores.away || 0) : 0;
    const diff = live ? (+ctx.scores.home || 0) - (+ctx.scores.away || 0) : 0;
    let sw = 0, s = 0;
    const lam = kind === 'total' ? null : ctx.lam || (/hockey/.test(ctx.sport) ? 5.6 : 2.6);
    for (const [hdp, p] of exact) {
      if (p < 0.03 || p > 0.97) continue;
      const L = asOver(kind, hdp), w = p * (1 - p);
      if (kind === 'total') {
        if (L < scored) continue;
        s += w * solve((x) => share(settle(totalD(x, scored), L)), p, 0.01, 15);
      } else {
        s += w * solve((x) => share(settle(marginD((lam + x) / 2, (lam - x) / 2, diff), L)), p, -lam + 0.02, lam - 0.02);
      }
      sw += w;
    }
    if (!(sw > 0)) return out;
    const x = s / sw;
    out.lam = kind === 'total' ? x : lam;
    out.dist = kind === 'total' ? totalD(x, scored) : marginD((lam + x) / 2, (lam - x) / 2, diff);
    return out;
  }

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
    if (exact.size && GOALS.test(ctx.sport || '')) return goals(kind, exact, ctx, out);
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
    if (m.dist) { r = settle(m.dist, L); how = 'modelo'; }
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
  // the bot's plan (/stake), as the tracker sends it: one rule in both; until it does, its defaults
  const DEFAULT = { bank: null, unit: null, min_ev: 8, pre: { kelly: 0.25, tiers: [[8, 3], [15, 5], [30, 10]] }, live: { kelly: 0.15, tiers: [[8, 2], [15, 3], [30, 5]] } };
  let P = DEFAULT;
  function setPlan(p) {
    const k = (x) => !!x && x.kelly > 0 && Array.isArray(x.tiers) && x.tiers.length > 0 && x.tiers.every((t) => t[0] >= 0 && t[1] > 0);
    P = p && k(p.pre) && k(p.live) && p.min_ev >= 0 ? p : DEFAULT;
  }
  const unitOf = (unit) => (P.unit > 0 ? P.unit : unit);
  // euros to put: { eur, cap, capped } or null below the minimum EV
  function stake(r, odds, live, unit) {
    const e = ev(r, odds) * 100;
    unit = unitOf(unit);
    if (e < P.min_ev || !(unit > 0)) return null;
    const R = live ? P.live : P.pre;
    let capU = R.tiers[0][1];
    for (const [at, u] of R.tiers) if (e >= at) capU = u;
    const cap = capU * unit;
    const k = (P.bank > 0 ? P.bank : 100 * unit) * R.kelly * kelly(r, odds);
    return { eur: Math.round(Math.min(k, cap)), cap, capped: k >= cap };
  }
  // the rule as data, for the casa's card (bookie.js) of a bet opened from an alert's page
  const rule = (live, unit, push) => ({ ...(live ? P.live : P.pre), minEv: P.min_ev, bank: P.bank > 0 ? P.bank : 0,
    unit: unitOf(unit) > 0 ? unitOf(unit) : 0, push: push || 0 });
  return { model, prob, ev, kelly, stake, rule, setPlan, unitOf, kindOf, noVig, Phi, get MIN_EV() { return P.min_ev; }, settle };
})();
if (typeof module !== 'undefined') module.exports = EVM;
