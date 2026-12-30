// «¿Dónde está?»: an alert you sent to the alerts bot from a channel that isn't
// one of the followed ones (any tipster, any format): which of your casas have
// it and at what odds, once (no live following). Needs alertcore.js (and evmath.js).
'use strict';

const DONDE = (() => {
  const num = (s) => parseFloat(String(s).replace(',', '.'));
  const n2 = (x) => (Math.round(x * 100) / 100).toString().replace('.', ',');
  const sgn = (x) => (x > 0 ? '+' : '') + n2(x);
  const pct = (e) => (e >= 0 ? '+' : '−') + Math.round(Math.abs(e) * 100) + ' %';
  const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9 ]/g, ' ');
  const named = (row, team) => {
    const w = norm(team).split(/\s+/).filter((x) => x.length >= 3 && !/^(fc|cf|club|women|the)$/.test(x));
    const t = ' ' + norm(row) + ' ';
    return w.length > 0 && w.some((x) => t.includes(' ' + x));
  };

  // the teams of any message: «A vs B», «A v B», «A - B», «A 12:10 B» (parseAlert), else its words
  function teams(text) {
    const p = parseAlert(text);
    if (p.home) return p;
    for (const row of text.split('\n').map((r) => r.replace(/[^\p{L}\p{N}\s.+\-–()']/gu, ' ').replace(/\s+/g, ' ').trim())) {
      const m = row.match(/^(.*\p{L}.*?)\s+[-–]\s+(.*\p{L}.*?)(?:\s+(?:over|under|m[aá]s|menos|ml|gana|[+-]?\d).*)?$/iu);
      if (m && m[1].length >= 3 && m[2].length >= 3) return { ...p, home: m[1].trim(), away: m[2].trim(), words: [] };
    }
    return p;
  }

  // what it says to bet: { kind: 'total'|'spread'|'ml'|null, side, line, label }
  function market(text, p) {
    const t = String(text);
    let m = t.match(/\b(over|under|m[aá]s\s+de|menos\s+de|m[aá]s|menos)\s*\(?\s*(\d+(?:[.,]\d+)?)/i);
    if (m) {
      const over = /^(over|m[aá]s)/i.test(m[1]);
      return { kind: 'total', side: over ? 'a' : 'b', line: num(m[2]), label: (over ? 'Más de ' : 'Menos de ') + n2(num(m[2])) };
    }
    const s = alertSide(t);                  // BetAlert's own ways («Handicap 1 (+1.5)», «Away spread from…»)
    if (s.market === 'Spread' && s.side) {
      const line = s.soft != null ? s.soft : s.pin;
      const home = s.side === 'a';
      return { kind: 'spread', side: s.side, line: line == null ? null : (home ? line : -line),
        label: (home ? p.home || 'Local' : p.away || 'Visitante') + (line != null ? ' ' + sgn(line) : '') };
    }
    // «Real Madrid -1.5», «Getafe +1»
    for (const row of t.split('\n')) {
      const h = row.match(/(.*\p{L}[^+\-\d]*?)\s*([+-]\d+(?:[.,]\d+)?)(?!\s*[:%])/u);
      if (!h || !p.home) continue;
      const side = named(h[1], p.home) && !named(h[1], p.away) ? 'a' : named(h[1], p.away) ? 'b' : null;
      if (!side) continue;
      const line = num(h[2]);
      return { kind: 'spread', side, line: side === 'a' ? line : -line, label: (side === 'a' ? p.home : p.away) + ' ' + sgn(line) };
    }
    if (/\b(empate|draw)\b/i.test(t) && !/no\s+(v[aá]lido|bet)/i.test(t)) return { kind: 'ml', side: 'd', label: 'Empate' };
    if (/\b(ml|moneyline|money\s+line|1x2|gana|ganador|to\s+win|winner|victoria)\b/i.test(t) && p.home) {
      const rows = t.split('\n').filter((r) => /\b(ml|moneyline|money\s+line|1x2|gana|ganador|to\s+win|winner|victoria)\b/i.test(r));
      const r = rows[0] || t;
      const side = named(r, p.home) && !named(r, p.away) ? 'a' : named(r, p.away) && !named(r, p.home) ? 'b' : null;
      return { kind: 'ml', side, label: side === 'a' ? 'Gana ' + p.home : side === 'b' ? 'Gana ' + p.away : 'Ganador' };
    }
    return { kind: null };
  }

  const isML = (name) => /\b(ml|moneyline|money\s*line|1x2|match\s+(winner|result)|full\s+time\s+result)\b/i.test(name)
    && !/HT|1st|2nd|half|quarter|period|set|map|inning/i.test(name);

  // Pinnacle's no-vig chance of each side of the winner market (2 or 3 ways)
  function fairML(r) {
    const pin = Object.entries(r.books).find(([b]) => bookKey(b) === 'pinnacle');
    const m = pin && pin[1].find((x) => isML(x.name));
    const l = m && m.lines[0];
    if (!l || !(l.a > 1 && l.b > 1)) return null;
    const inv = [1 / l.a, 1 / l.b, l.d > 1 ? 1 / l.d : 0];
    const tot = inv[0] + inv[1] + inv[2];
    return { a: inv[0] / tot, b: inv[1] / tot, d: inv[2] ? inv[2] / tot : null };
  }

  // the answer, as text: one line per casa
  function answer(text, r, mk) {
    const ev = r.event, out = [];
    const when = ev.status === 'live' ? 'en directo' + (ev.scores ? ' ' + ev.scores.home + ':' + ev.scores.away : '')
      : ev.date ? 'empieza ' + new Date(ev.date).toLocaleString('es-ES', { weekday: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '';
    out.push('🔎 ¿Dónde está? ' + ev.home + ' vs ' + ev.away + (when ? ' (' + when + ')' : ''));
    const casas = Object.keys(r.books).filter((b) => bookKey(b) !== 'pinnacle');
    const have = new Set();
    if (mk.kind === 'spread' || mk.kind === 'total') {
      out.push('Mercado: ' + (mk.kind === 'total' ? 'total, ' : 'hándicap, ') + mk.label);
      const name = mk.kind === 'total' ? 'Totals' : 'Spread';
      const rows = rowsFor(r).filter((x) => x.market === name && x.side === mk.side);
      const byBook = new Map();
      for (const x of rows) {
        const d = mk.line == null ? 0 : Math.abs(x.hdp - mk.line);
        const e = x.win * x.odds + (x.push || 0) - 1;
        const was = byBook.get(x.book);
        // its line closest to the alert's; at the same distance, the better one for you
        const better = mk.kind === 'total' ? (mk.side === 'a' ? x.hdp < (was && was.x.hdp) : x.hdp > (was && was.x.hdp)) : x.hdp > (was && was.x.hdp);
        if (!was || d < was.d - 1e-9 || (Math.abs(d - was.d) < 1e-9 && better)) byBook.set(x.book, { d, x, e });
      }
      const list = [...byBook.values()].sort((a, b) => a.d - b.d || b.e - a.e);
      for (const { x, e } of list) {
        have.add(x.book);
        const line = mk.kind === 'total' ? (mk.side === 'a' ? 'Más de ' : 'Menos de ') + n2(x.hdp)
          : (mk.side === 'a' ? ev.home : ev.away) + ' ' + sgn(mk.side === 'a' ? x.hdp : -x.hdp);
        out.push((e * 100 > SHOW_EV_DONDE ? '🟢 ' : '⚪ ') + x.book.replace(/ ES$/, '') + ' · ' + line + ' @' + n2(x.odds)
          + (x.how === 'modelo' ? ' · ≈' : ' · ') + pct(e));
      }
    } else if (mk.kind === 'ml') {
      out.push('Mercado: ' + mk.label);
      const fair = fairML(r);
      const rows = [];
      for (const b of casas) {
        const m = r.books[b].find((x) => isML(x.name));
        const l = m && m.lines[0];
        if (!l) continue;
        have.add(b);
        if (mk.side) {
          const odds = mk.side === 'a' ? l.a : mk.side === 'b' ? l.b : l.d;
          if (!(odds > 1)) continue;
          const p = fair && fair[mk.side];
          rows.push({ b, odds, e: p ? p * odds - 1 : null });
        } else rows.push({ b, txt: [l.a, l.d, l.b].filter((x) => x > 1).map(n2).join(' / ') });
      }
      rows.sort((x, y) => (y.e == null ? -9 : y.e) - (x.e == null ? -9 : x.e) || (y.odds || 0) - (x.odds || 0));
      for (const x of rows) out.push(x.txt ? '· ' + x.b.replace(/ ES$/, '') + ' · ' + x.txt
        : (x.e != null && x.e * 100 > SHOW_EV_DONDE ? '🟢 ' : '⚪ ') + x.b.replace(/ ES$/, '') + ' · @' + n2(x.odds) + (x.e != null ? ' · ' + pct(x.e) : ''));
    } else {
      // no market read: each casa's winner and main lines, to see where it is
      out.push('No sé qué mercado es: te pongo lo principal de cada casa.');
      for (const b of casas) {
        const parts = [];
        for (const m of r.books[b]) {
          if (isML(m.name) && m.lines[0]) parts.push('ganador ' + [m.lines[0].a, m.lines[0].d, m.lines[0].b].filter((x) => x > 1).map(n2).join('/'));
          else if (m.name === 'Spread' || m.name === 'Totals') {
            const main = m.lines.filter((l) => l.a > 1 && l.b > 1).sort((x, y) => Math.abs(x.a - x.b) - Math.abs(y.a - y.b))[0];
            if (main) parts.push((m.name === 'Spread' ? 'hándicap ' + sgn(main.hdp) : 'total ' + n2(main.hdp)) + ' ' + n2(main.a) + '/' + n2(main.b));
          }
        }
        if (parts.length) { have.add(b); out.push('· ' + b.replace(/ ES$/, '') + ' · ' + parts.join(' · ')); }
      }
    }
    const missing = casas.filter((b) => !have.has(b)).map((b) => b.replace(/ ES$/, ''));
    if (!have.size) out.push('Ninguna de tus casas tiene ese mercado ahora mismo.');
    if (missing.length && have.size) out.push('Sin él: ' + missing.join(', '));
    return out.join('\n');
  }

  const SHOW_EV_DONDE = 7;

  // look it up and tell the bot (botCode «url#token»)
  async function run(text, books, notMine, botCode) {
    let msg;
    try {
      const p = teams(text);
      const mk = market(text, p);
      const r = await ohLookup({ words: p.words, home: p.home, away: p.away, sport: p.sport, live: p.live }, null, books, notMine);
      msg = r.error ? '🔎 ¿Dónde está? No encuentro el partido en OddsHub' + (r.limited ? ' (OddsHub me frena: reenvíala en un minuto)' : '')
        + ': ' + String(r.error).slice(0, 200) : answer(text, r, mk);
    } catch (e) {
      msg = '🔎 ¿Dónde está? No he podido buscarla: ' + String(e.message || e).slice(0, 200);
    }
    if (!String(botCode).includes('#')) return msg;
    const [url, token] = botCode.split('#');
    await fetch(url.replace(/\/$/, '') + '/api/ext/where', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ text: msg, alert: String(text).slice(0, 1500) }),
    }).catch(() => {});
    return msg;
  }

  return { run, teams, market, answer };
})();
if (typeof module !== 'undefined') module.exports = DONDE;
