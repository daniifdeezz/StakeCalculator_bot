// What an alert's bet is, in words that can't be mistaken, the same on every page: OVER, UNDER
// or HÁNDICAP, and «Más de 155,5 puntos» or «Dubai +2,5» (without the line: «Más puntos», «Dubai»).
(function () {
  'use strict';
  const UNIT = [[/basket|american|rugby|volley/, 'puntos'], [/football|soccer|hockey|handball|futsal/, 'goles'], [/tennis/, 'juegos']];
  const num = (v) => String(Math.round(v * 100) / 100).replace('.', ',');
  // «Totals HT», «Corners Totals», «Team Total Home»: what of the match it is
  function part(market) {
    const m = String(market || ''), out = [];
    if (/\b(?:HT|1H)\b|1st half|first half/i.test(m)) out.push('1.ª parte');
    else if (/\b2H\b|2nd half|second half/i.test(m)) out.push('2.ª parte');
    if (/team/i.test(m)) out.push('de un equipo');
    if (!out.length) out.push(m.replace(/\b(?:totals?|spread|handicap|asian|corners?|cards?|bookings?)\b/gi, '').replace(/\s+/g, ' ').trim());
    return out.filter(Boolean).join(', ');
  }
  // x: { market, side: 'a' | 'b', hdp (the home's, in a handicap) | null, sport, home, away }
  function of(x) {
    const total = /total/i.test(x.market), m = String(x.market || '').toLowerCase(), more = x.side === 'a', has = x.hdp != null;
    const unit = /corner/.test(m) ? 'córners' : /card|booking/.test(m) ? 'tarjetas' : ((UNIT.find(([re]) => re.test(String(x.sport || '').toLowerCase())) || [])[1] || '');
    const v = more ? x.hdp : -x.hdp;
    const say = total ? (more ? 'Más' : 'Menos') + (has ? ' de ' + num(x.hdp) : '') + (unit ? ' ' + unit : '')
      : (more ? x.home : x.away) + (has ? ' ' + (v > 0 ? '+' : '') + num(v || 0) : '');
    return { tag: total ? (more ? 'OVER' : 'UNDER') : 'HÁNDICAP', cls: total ? (more ? 'over' : 'under') : 'hcap', say, part: part(x.market) + (!total && /corner|card|booking/.test(m) ? (part(x.market) ? ', ' : '') + unit : '') };
  }
  const CSS = `.bn { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: .72em; font-weight: 800; letter-spacing: .04em; color: #0e1014; background: #c9ced6; vertical-align: .12em; white-space: nowrap; }
    .bn.over { background: #3ec5e0; } .bn.under { background: #c79bf2; }`;
  globalThis.BETNAME = { of, CSS };
})();
