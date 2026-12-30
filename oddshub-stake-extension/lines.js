// The lines a casa shows on its page for one market («Más de 181,5  1,90»), for the
// card of an alert's bet (bookie.js). Only reads.
//
// The casas build their pages in many ways, so it goes by what is written, in the
// order it is written, not by their classes: the page's text in one string (each
// piece knows its element), where an option is a label, a line and its odds.
//   «Más de 181,5» «1,90» «Menos de 181,5» «1,90»      each option with its line
//   «Más» «Menos» … «181,5» «1,90» «1,90»              a table, the line first
//   «MÁS/MENOS DE 2.5 GOLES» «MÁS» «1.80» «MENOS» «1.95»   the line in the title
//   «Lakers -5,5» «1,90» «Celtics +5,5» «1,90»         a handicap
//   «Más de» «+146.5» «1.80» «Menos de» «+146.5» «1.90»    Betfair: a plus on both sides
//   «+ de 166,5» «1,80» «- de 166,5» «1,86»            Retabet
//   «Más de» «Menos de» … «154.5» «1.75» «154.5» «2.00»   Sportium: a table with the line in each cell
// A wrong line here would be a wrong bet, so a line only counts when
// - its title is this market's (not a half, a team, a player, corners…), or OddsHub's
//   own odds for this casa are in that same list;
// - both sides are there and their odds make a book (a margin of 0 to 25 %);
// - and they aren't absurdly far from Pinnacle's.
'use strict';
globalThis.OHLines = (() => {
  const strip = (s) => { let o = ''; for (const c of String(s).replace(/\u200b/g, ' ')) o += (c.normalize('NFD')[0] || c).toLowerCase()[0] || ' '; return o; };   // same length: places keep
  const num = (s) => parseFloat(String(s).replace(/\s/g, '').replace(/[−–]/g, '-').replace(',', '.'));
  // «2,5/3» (an Asian line): the middle
  const lineNum = (s) => { const [a, b] = String(s).split('/').map(num); return b == null || isNaN(b) ? a : Math.abs(Math.abs(b) - Math.abs(a)) === 0.5 ? Math.sign(a || b) * (Math.abs(a) + Math.abs(b)) / 2 : NaN; };
  const N = '\\d{1,3}(?:[.,]\\d{1,2})?(?:\\s?/\\s?\\d{1,3}(?:[.,]\\d{1,2})?)?';
  const O = '(\\d{1,2}[.,]\\d{1,3})(?![\\d.,]|\\s?%)';
  const S = '[\\s@:▲▼↑↓|()]*';
  const OVER = '(?:mas(?: de)?|over|(?<!\\d)\\+(?: ?de)?)', UNDER = '(?:menos(?: de)?|under|(?<!\\d)[-−–](?: ?de)?)';
  const UNIT = '(?:\\s*(?:puntos|goles|juegos|pts|points|goals))?';
  const PLUS = '(?:(?<=[a-z]' + S + ')\\+\\s?)?';          // Betfair: «Menos de» «+146.5»
  const RE_OPT = new RegExp('(?<![a-z/])(' + OVER + '|' + UNDER + ')' + S + PLUS + '(' + N + ')' + UNIT + S + O, 'g');
  const RE_TITLE = new RegExp('(?:mas\\s*/\\s*menos|over\\s*/\\s*under)(?: de)?\\s*(' + N + ')([^\\d]{0,80}?)(?<![a-z/])' + OVER + S + O + S + UNDER + S + O, 'g');
  const RE_GRID = new RegExp('(?<![\\d.,+-])(' + N + ')\\s+' + O + S + O, 'g');
  const RE_PAIR = new RegExp('(?<![\\d.,+-])(' + N + ')\\s+' + O + '\\s+\\1\\s+' + O, 'g');
  const RE_HCP = new RegExp('(?<![\\d.,])([+−–-]\\s?' + N + ')' + S + O, 'g');
  const HALF1 = /(?:1\s?(?:a|o|er|ª|º|st)?|primer[ao]?)\s*(?:mitad|parte|tiempo|half)|\bht\b|al descanso/;
  const OTHER = /mitad|parte\b|\btiempo\b|cuarto|periodo|period|quarter|\bhalf\b|\bset\b|\bht\b|descanso|jugador|player|equipo|local|visitante|corner|saque|tarjeta|card|remate|tiros?|faltas?|rebote|asistencia|triple|robos|impar|ambos|marcador|intervalo|minuto|ventaja exacta|europeo|3 opciones|empate/;
  const NOT = { total: /handicap|spread|ganador/, spread: /total|mas\s*\/\s*menos/ };
  const KIND = { total: /total|puntos|goles|mas\s*\/\s*menos|mas de\s*\/|over|linea|\bjuegos\b/, spread: /handicap|spread|linea/ };
  const FILL = /ver (?:mas|menos|todos?)|mostrar (?:mas|menos)|cash\s?out|cerrar|principal(?:es)?|en (?:directo|vivo)|suspendid[oa]s?|\bmas\b|\bmenos\b|\bde\b|over|under|puntos|goles/g;

  // Betfair: a card («Total de puntos») with its versions as buttons («Puntos totales»,
  // «1ª mitad»…). Only the pressed one is what is shown below; it is read with the card's
  // title, so «Puntos totales» in a quarter's card isn't the match's.
  const chip = (el) => el && el.closest && el.closest('button[class*="pebbleContainer"]');
  function chipText(b, s) {
    if (!/-active(?:\s|$)/.test(b.className) && [...b.parentElement.children].some((x) => /-active(?:\s|$)/.test(x.className))) return null;
    const card = b.closest('[data-testid="pebble-cardgroup"]'), t = card && card.querySelector('[data-testid="CARD-TITLE"]');
    return (t ? t.textContent.replace(/\s+/g, ' ').trim() + ' · ' : '') + s;
  }
  // Kambi (Paf, Speedybet): «Cuenta de puntos actual: 28» under each title isn't a title, and
  // the slider's own numbers («-7.5» «2.5» «4.5») aren't a line and its odds
  const NOTE = '.KambiBC-bet-offer-info-wrapper, [class*="KambiBC-betoffer-line-slider"], [class*="KambiBC-slider-"], [data-testid="ta-RangeInput"] ~ *, '
    // Winamax: its slider's number, how many people bet it, and the odds just before (while they
    // change it writes both, the old ones first)
    + '.bet-group-template .slider-wrapper, [data-testid^="hot-outcome-"], .odd-button-value > span:not(:last-child)';
  // the page's text and where each piece is
  function read(root) {
    const parts = [], at = [];
    let len = 0;
    const skip = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA|OPTION|TITLE)$/;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (n) => (n.nodeType === 1 ? (skip.test(n.tagName) || n.matches(NOTE) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP) : NodeFilter.FILTER_ACCEPT) });
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      const t = n.nodeValue;
      if (!t || !/\S/.test(t)) continue;
      let s = t.replace(/\s+/g, ' ').trim();
      const b = chip(n.parentElement);
      if (b && (s = chipText(b, s)) == null) continue;
      at.push({ i: len, el: n.parentElement });
      parts.push(s);
      len += s.length + 1;
      if (len > 600e3) break;
    }
    const text = strip(parts.join('\n'));
    const elAt = (i) => { let lo = 0, hi = at.length - 1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (at[m].i <= i) lo = m; else hi = m - 1; } return at.length ? at[lo].el : null; };
    return { text, elAt };
  }
  const seen = (el) => { if (!el) return false; const r = el.getClientRects(); return r.length > 0 && r[0].width > 0 && (!el.checkVisibility || el.checkVisibility({ visibilityProperty: true, opacityProperty: true })); };
  const words = (name) => strip(name || '').split(/[^a-z0-9]+/).filter((x) => x.length >= 4);

  // ---- a bet opened from OddsHub (want.exact): one line of one market, also of a part, a team,
  // corners or cards. What a title is, with what the bet is taken out of it: nothing else may be
  // left. -> true: this market's, false: another's, null: it doesn't say
  const ORD = { 1: '(?:1|primer[ao]?)', 2: '(?:2|segund[ao])', 3: '(?:3|tercer[ao]?)', 4: '(?:4|cuart[ao])', 5: '(?:5|quint[ao])' };
  const PART = { H: '(?:mitad|parte|tiempo|half)', Q: '(?:cuarto|quarter)', P: '(?:periodo|period|tercio)', S: 'set' };
  const partRe = (p) => new RegExp('(?<!\\d)' + ORD[p[1]] + '\\s?\\.?\\s?(?:a|o|er|st|nd|rd|th|ª|º)?\\.?\\s*' + PART[p[0]] + '\\b' + (p[0] === 'H' ? '' : '|\\b' + PART[p[0]] + '\\s?' + p[1] + '\\b') + (p === 'H1' ? '|\\bht\\b|al descanso' : ''), 'g');
  const STAT = { corners: /corners?|(?:saques?|tiros?) de esquina/g, cards: /tarjetas?|amonestaciones|\bcards?\b/g };
  const NO_OT = /prorroga no incl|sin prorroga|excl[a-z.]* (?:la )?prorroga/;
  function trim(t, want) {
    let r = t, team = null;
    if (want.period) { const re = partRe(want.period); if (!re.test(r)) return null; r = r.replace(partRe(want.period), ' '); }
    if (want.stat) { if (r.search(STAT[want.stat]) < 0) return null; r = r.replace(STAT[want.stat], ' '); }
    if (!want.reg && want.hasOt && NO_OT.test(r)) return null;
    const { own, his } = sidesOf(want), h = own.some((n) => r.includes(n)) || /\blocal\b|equipo 1\b/.test(r), a = his.some((n) => r.includes(n)) || /\bvisitante\b|equipo 2\b/.test(r);
    if (h !== a) team = h ? 'home' : 'away';
    if (want.kind !== 'spread' && team !== (want.team || null)) return null;
    r = own.concat(his).reduce((s, n) => s.split(n).join(' '), r).replace(/equipo(?: [12]\b)?|\blocal\b|\bvisitante\b|tiempo (?:reglamentario|regular)|\b90 ?min(?:utos)?\b|equipos/g, ' ');
    const sets = /\bsets?\b/.test(r);
    if (sets !== (want.unit === 'sets')) return null;
    return r.replace(/\bsets?\b/g, ' ');
  }
  const sidesOf = (want) => { const H = words(want.home), A = words(want.away); return { own: H.filter((x) => !A.includes(x)), his: A.filter((x) => !H.includes(x)) }; };
  function isTitle(t, want) {
    const r = trim(t, want);
    if (r == null || OTHER.test(r) || NOT[want.kind].test(r)) return false;
    return KIND[want.kind].test(r) || !!want.stat || null;
  }
  const saysPart = (t, want) => (want.stat && t.search(STAT[want.stat]) >= 0) || /\bsets?\b/.test(t);

  // Who wins («Lakers to win», «Draw», «Lakers (Draw No Bet)»): the names with their odds, in a
  // row. want: { kind: 'win', pick: 'home'|'draw'|'away', dnb, fair, price, … } -> { rows: [{ odds, el }], why }
  const WIN = /ganador|resultado|(?<!\d)1\s?-?\s?x\s?-?\s?2(?!\d)|money\s?line|linea de dinero|cuotas? del partido|\bpartido\b/, DNB = /(?:apuesta |ganador )?sin empate|empate:? (?:no (?:valido|valida|apuesta|accion|bet)|anula|devuel)[a-z]*|empate,? (?:se )?devuel[a-z]*|draw no bet|\bdnb\b/;
  const WIN_NO = /handicap|total|puntos|goles|doble|exact|correcto|margen|metodo|2 ?up|anticipad|clasific|carrera|especial|combina|llega|remonta|spread|\by\b/;
  function winner(want, root = document.body) {
    const out = { rows: [], why: [] };
    if (!root) return out;
    const { text, elAt } = read(root), { own, his } = sidesOf(want), names = strip(want.home + ' ' + want.away).split(/[^a-z0-9]+/).filter(Boolean);
    want = { ...want, hasOt: /prorroga incl|incl[a-z.]* (?:la )?prorroga/.test(text) };
    const nums = [...text.matchAll(/(?<![\d.,+-])\d{1,3}[.,]\d{1,3}(?![\d.,]|\s?%)/g)].map((m, i, l) => {
      const from = i ? l[i - 1].index + l[i - 1][0].length : 0, lines = text.slice(Math.max(from, m.index - 400), m.index).split('\n').map((x) => x.trim()).filter((x) => /[a-z0-9]/.test(x)), name = lines.pop() || '';
      const rest = name.split(/[^a-z0-9]+/).filter((x) => x && !names.includes(x));
      const h = own.some((n) => name.includes(n)), a = his.some((n) => name.includes(n));
      const who = /^(?:empate|x|draw)$/.test(name) ? 'draw' : name === '1' ? 'home' : name === '2' ? 'away' : name.length > 60 || rest.some((x) => /^(?:y|o|mas|menos|gana|\d.*)$/.test(x)) || h === a ? null : h ? 'home' : 'away';
      return { i: m.index, end: m.index + m[0].length, odds: num(m[0]), who, lines };
    });
    const found = [];
    for (let k = 0; k < nums.length; k++) {
      const three = nums[k + 2] && nums[k].who && nums[k + 1].who === 'draw' && nums[k + 2].who, g = three ? nums.slice(k, k + 3) : nums.slice(k, k + 2);
      const ends = [g[0].who, (g[g.length - 1] || {}).who].sort().join();
      if (g.length < 2 || ends !== 'away,home' || g[g.length - 1].i - g[0].end > 200) continue;
      const me = g.find((x) => x.who === want.pick);
      const t = [...g[0].lines].reverse().find((x) => WIN.test(x) || DNB.test(x) || WIN_NO.test(x) || OTHER.test(x) || saysPart(x, want)) || '';
      const no = (why) => { if (out.why.length < 40) out.why.push({ hdp: want.pick, odds: me ? me.odds : g[0].odds, why, title: t }); };
      k += g.length - 1;
      if (!me) { no('sin empate'); continue; }
      let ok = null;
      if (t) {
        const r = trim(t.replace(DNB, ' '), want);
        ok = DNB.test(t) === !!want.dnb && r != null && !WIN_NO.test(r) && !OTHER.test(r.replace(WIN, ' '));
      } else if (want.period || want.stat || want.dnb) ok = false;
      if (ok === false) { no('otro mercado'); continue; }
      const near = want.price > 1 && Math.abs(me.odds - want.price) / want.price <= 0.04;
      if (ok == null && !near) { no('no sé de qué mercado es'); continue; }
      const book = g.reduce((s, x) => s + 1 / x.odds, 0);
      if (!(book > 0.995 && book < 1.25)) { no('las cuotas no cuadran'); continue; }
      if (Math.abs(1 / me.odds / book - 1 / want.fair) > want.tol) { no('demasiado lejos de la justa'); continue; }
      const el = elAt(me.i);
      if (!seen(el)) { no('no se ve'); continue; }
      const btn = el.closest('button, a, [role="button"], li, label, .odd-button-wrapper');
      found.push({ odds: me.odds, n: g.length, el: btn && btn.textContent.length < 120 ? btn : el });
    }
    // with and without overtime, both there: the bet's own (two ways, unless it is of regular time)
    const n = want.reg || want.pick === 'draw' ? 3 : 2;
    out.rows = found.some((x) => x.n === n) ? found.filter((x) => x.n === n) : found;
    return out;
  }

  // want: { kind: 'total'|'spread', side: 'a'|'b', hdp, market, home, away, chances: {line: [win, push]}, casa: [{hdp, odds}] }
  // -> { rows: [{ hdp, odds, other, el }], why: [{ hdp, odds, why }] }
  function scan(want, root = document.body) {
    const out = { rows: [], why: [] };
    if (!root || !want || !want.kind) return out;
    const { text, elAt } = read(root);
    if (want.exact) want = { ...want, hasOt: /prorroga incl|incl[a-z.]* (?:la )?prorroga/.test(text) };
    const opts = [];               // { i, end, side, hdp, odds, oi }
    const put = (m, side, hdp, odds, k, line) => { if (odds > 1 && Number.isFinite(hdp)) opts.push({ i: m.index, end: m.index + m[0].length, side, hdp, odds, oi: k, line }); };
    const last = (m, s) => m.index + m[0].lastIndexOf(s);
    if (want.kind === 'total') {
      for (const m of text.matchAll(RE_TITLE)) {
        const head = m[0].indexOf(m[1]) + m[1].length + m[2].length, a = m[0].indexOf(m[3], head), t = m[0].slice(0, head).replace(/\n/g, ' ');
        put(m, 'a', lineNum(m[1]), num(m[3]), m.index + a, t); put(m, 'b', lineNum(m[1]), num(m[4]), last(m, m[4]), t);
      }
      const pairs = root.querySelector('[data-testid="ta-InnerMarketsContainer"]') ? [...text.matchAll(RE_PAIR)] : [];
      for (const m of [...pairs, ...text.matchAll(RE_GRID)]) {
        if (opts.some((o) => m.index < o.end && o.i < m.index + m[0].length)) continue;
        const before = text.slice(Math.max(0, m.index - 500), m.index);          // its columns' names, just above
        const h = [...before.matchAll(/(mas|over)\b[^\d]{0,15}(menos|under)\b|(menos|under)\b[^\d]{0,15}(mas|over)\b/g)].pop();
        if (!h) continue;
        const first = h[1] ? 'a' : 'b';
        put(m, first, lineNum(m[1]), num(m[2]), m.index + m[0].indexOf(m[2], m[1].length)); put(m, first === 'a' ? 'b' : 'a', lineNum(m[1]), num(m[3]), last(m, m[3]));
      }
      // (after the tables: «Más» «Menos» «181,5» there is a table's head, not an option)
      const tables = opts.slice();
      for (const m of text.matchAll(RE_OPT)) if (!tables.some((o) => m.index < o.end && o.i < m.index + m[0].length)) put(m, /^(?:mas|over|\+)/.test(m[1]) ? 'a' : 'b', lineNum(m[2]), num(m[3]), last(m, m[3]));
    } else {
      const H = words(want.home), A = words(want.away), own = H.filter((x) => !A.includes(x)), his = A.filter((x) => !H.includes(x));
      const times = (t, ws) => Math.max(0, ...ws.map((x) => t.split(x).length - 1)), lastOf = (t, ws) => Math.max(-1, ...ws.map((x) => t.lastIndexOf(x)));
      let prev = 0, open = null, head = 'a';
      for (const m of text.matchAll(RE_HCP)) {
        const v = lineNum(m[1].replace(/\s/g, '').replace(/[−–]/g, '-')), odds = num(m[2]);
        const label = text.slice(Math.max(prev, m.index - 70), m.index);
        const h = lastOf(label, own), a = lastOf(label, his);
        prev = m.index + m[0].length;
        let side = null, sure = true;
        if (h >= 0 && a >= 0 && times(label, own) === 1 && times(label, his) === 1) { head = h < a ? 'a' : 'b'; open = null; }   // «Lakers» «Celtics»: a table's head, the first column first
        else side = h > a ? 'a' : a > h ? 'b' : /\b1\s*\(?\s*$/.test(label) ? 'a' : /\b2\s*\(?\s*$/.test(label) ? 'b' : null;
        // no name by it: by its place in the pair, and only if OddsHub's odds of the casa say the same
        if (!side) {
          sure = false;
          if (open && Math.abs(open.v + v) < 1e-9 && m.index - open.end < 60) { side = open.side === 'a' ? 'b' : 'a'; open = null; } else { side = head; open = { v, side, end: prev }; }
        }
        put(m, side, side === 'a' ? v : -v, odds, last(m, m[2]));
        if (opts.length) opts[opts.length - 1].sure = sure;
      }
    }
    opts.sort((x, y) => x.i - y.i);

    // each option under its title: what is written since the odds before it; nothing
    // new there (or only the option's own words): the same title as the one above
    const names = words(want.home).concat(words(want.away));
    const half = /HT|1st|half|mitad/i.test(want.market || '');
    let title = { ok: null, id: 0, text: '' };
    for (const o of opts) {
      const before = text.slice(Math.max(0, o.i - 400), o.i);
      const cut = [...before.matchAll(/(?<![\d.,])\d{1,2}[.,]\d{1,3}(?![\d.,])/g)].pop();
      const gap = (cut ? before.slice(cut.index + cut[0].length) : before).slice(-160);
      const lines = gap.split('\n').map((x) => x.trim()).filter(Boolean);
      // the nearest piece that says something about a market decides
      let t = o.line || null;
      for (let k = lines.length - 1; k >= 0 && !t; k--) if (KIND[want.kind].test(lines[k]) || NOT[want.kind].test(lines[k]) || OTHER.test(lines[k]) || HALF1.test(lines[k]) || (want.exact && saysPart(lines[k], want))) t = lines[k];
      const bare = names.reduce((s, n) => s.split(n).join(' '), gap.replace(FILL, ' ')).replace(/[^a-z]+/g, ' ').trim();
      if (t && want.exact) {
        const v = isTitle(t, want);
        title = { ok: v === true, bad: v === false, id: title.id + 1, text: t };
      } else if (t) {
        const team = want.kind === 'total' && names.some((n) => t.includes(n)) && !(words(want.home).some((n) => t.includes(n)) && words(want.away).some((n) => t.includes(n)));
        const other = half ? !HALF1.test(t) || /jugador|equipo|corner|tarjeta/.test(t) : OTHER.test(t) || (NOT[want.kind].test(t) && !(want.kind === 'spread' && KIND.spread.test(t)));
        // «Más de»/«puntos» alone may be an option's own word: a title that says nothing against
        title = { ok: !team && !other && (half || KIND[want.kind].test(t)), bad: team || other, id: title.id + 1, text: t };
      } else if (bare.length >= 4 && gap.length > 3 && !/^(?:[a-z]{1,3} ?)*$/.test(bare)) title = { ok: null, id: title.id + 1, text: bare.slice(0, 60) };
      o.title = title;
    }

    const near = (want.casa || []);
    const anchored = new Set(opts.filter((o) => o.side === want.side && near.some((c) => Math.abs(c.hdp - o.hdp) < 1e-9 && Math.abs(c.odds - o.odds) / c.odds <= 0.04)).map((o) => o.title.id));
    for (const o of opts) {
      if (o.side !== want.side) continue;
      const pr = (want.chances || {})[String(Math.round(o.hdp * 4) / 4)];
      const no = (why) => { if (out.why.length < 40) out.why.push({ hdp: o.hdp, odds: o.odds, why, title: o.title.text }); };
      if (!pr) { no('lejos de la línea de Pinnacle'); continue; }
      if (o.title.bad) { no('otro mercado'); continue; }
      if (!o.title.ok && !anchored.has(o.title.id)) { no('no sé de qué mercado es'); continue; }
      if (o.sure === false && !anchored.has(o.title.id)) { no('no sé de qué equipo es'); continue; }
      const el = elAt(o.oi);
      if (!seen(el)) { no('no se ve'); continue; }
      const pair = opts.find((x) => x.side !== o.side && Math.abs(x.hdp - o.hdp) < 1e-9 && x.title.id === o.title.id)
        || opts.filter((x) => x.side !== o.side && Math.abs(x.hdp - o.hdp) < 1e-9 && !x.title.bad).sort((x, y) => Math.abs(x.i - o.i) - Math.abs(y.i - o.i))[0];
      if (!pair) { no('falta el otro lado'); continue; }
      const book = 1 / o.odds + 1 / pair.odds;
      if (book < 0.995 || book > 1.25) { no('las dos cuotas no cuadran'); continue; }
      const p = 1 / o.odds / book, q = pr[0] / (1 - pr[1] || 1);
      if (Math.abs(p - q) > (want.tol || 0.22)) { no('demasiado lejos de Pinnacle'); continue; }
      const btn = el.closest('button, a, [role="button"], li, label, .odd-button-wrapper');
      const row = { hdp: o.hdp, odds: o.odds, other: pair.odds, el: btn && btn.textContent.length < 120 ? btn : el };
      // the same line twice on the page: the lower odds
      const was = out.rows.findIndex((x) => Math.abs(x.hdp - o.hdp) < 1e-9);
      if (was < 0) out.rows.push(row); else if (o.odds < out.rows[was].odds) out.rows[was] = row;
    }
    out.rows.sort((x, y) => x.hdp - y.hdp);
    // the harder the line, the higher its odds: one out of order is another market's
    const up = (want.kind === 'total') === (want.side === 'a'), R = out.rows, chain = R.map((r) => [r]);
    R.forEach((r, i) => { for (let j = 0; j < i; j++) if ((up ? R[j].odds < r.odds : R[j].odds > r.odds) && chain[j].length + 1 > chain[i].length) chain[i] = [...chain[j], r]; });
    const good = chain.sort((x, y) => y.length - x.length)[0] || [];
    for (const r of R) if (!good.includes(r)) out.why.push({ hdp: r.hdp, odds: r.odds, why: 'no encaja con las demás líneas', title: '' });
    out.rows = good;
    return out;
  }
  // is a Kambi title («Total de puntos - Prórroga incluida») this market's?
  const flat = (s) => String(s || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  const isHalf = (want) => /HT|1st|half|mitad/i.test(want.market || '');
  function isMarket(label, want) {
    const [name, ...rest] = flat(label).split(' - '), part = rest.join(' - ');
    return (want.kind === 'total' ? /^total de (?:puntos|goles|juegos)$/ : /^handicap(?: de (?:puntos|goles|juegos))?$/).test(name)
      && (isHalf(want) ? /^1\.? ?a? (?:parte|mitad)$|^primer(?:a (?:parte|mitad)| tiempo)$/ : /^$|^(?:prorroga incluida|incluyendo prorroga)$/).test(part);
  }
  // Kambi's page keeps the market with its slider in a folded section («Partido», or
  // «Primer tiempo»): its header, to press it -> { button, open } or null
  function section(want, root = document) {
    for (const li of root.querySelectorAll('.KambiBC-bet-offer-category')) {
      const button = li.querySelector('button[id^="bet-offer-category-header"]'), h = button && button.querySelector('h2');
      if (!h || !(isHalf(want) ? /^primer(?:a (?:parte|mitad)| tiempo)$|^1\.? ?a? (?:parte|mitad)$/ : /^partido$/).test(flat(h.textContent))) continue;
      const box = button.closest('[aria-expanded]');
      return { button, open: !box || box.getAttribute('aria-expanded') !== 'false' };
    }
    return null;
  }
  // Winamax shows one line with a slider; its other button lists some, and «Más selecciones» all of
  // them. The market's next one to press -> { step: 'lista' | 'más', el }, { step: '' } when they
  // are all in view, or null (it isn't on the page). Never one with odds.
  function winamax(want, root = document) {
    for (const g of root.querySelectorAll('.bet-group-template')) {
      let head = null;                                  // its title: what is written just before
      for (let x = g; x && !head && x !== root && x.querySelectorAll('.bet-group-template').length < 2; x = x.parentElement) {
        for (let p = x.previousElementSibling; p && !head; p = p.previousElementSibling) if (/[a-z]{4}/i.test(p.textContent)) head = p;
        if (head) head = { box: x.parentElement, el: head };
      }
      if (!head || !seen(g)) continue;
      const w = document.createTreeWalker(head.el, NodeFilter.SHOW_TEXT), t = w.nextNode();
      const parts = flat(t && t.nodeValue).replace(/ \(handicap\)$/, '').split(' - '), name = parts.pop(), part = parts.join(' - ');
      if (!(want.kind === 'total' ? /^numero total de (?:puntos|goles|juegos)$/ : /^handicap(?: asiatico)?(?: de (?:puntos|goles|juegos))?$/).test(name)) continue;
      if (!(isHalf(want) ? /^1\.? ?a? (?:parte|mitad)$|^primera (?:parte|mitad)$/ : /^$/).test(part)) continue;
      const list = [...head.box.querySelectorAll('.tabs-wrapper svg')].find((s) => !s.querySelector('ellipse, circle')), more = head.box.querySelector('.expand-button');
      if (g.querySelector('.slider-wrapper') && list) return { step: 'lista', el: list };
      if (more && /^mas /.test(flat(more.textContent))) return { step: 'más', el: more.querySelector('div') || more };
      return { step: '' };
    }
    return null;
  }
  // the market's slider, if it is on the page: { input, box }
  function slider(want, root = document) {
    const i = [...root.querySelectorAll('input[type="range"][class*="KambiBC-slider"]')].find((x) => isMarket(String(x.getAttribute('aria-label') || '').replace(/^\s*(?:overunder|handicap)\s+/, ''), want) && seen(x.parentElement));
    return i ? { input: i, box: i.closest('[class*="KambiBC-slider-container"]') || i.parentElement } : null;
  }
  // moved to a line (at: as the slider counts it), as if by hand; the page shows that line's odds
  function slide(input, at) {
    if (!(at >= +input.min - 1e-9 && at <= +input.max + 1e-9)) return false;
    // (the browser's own setter: the page notices the change)
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, String(at));
    if (Math.abs(+input.value - at) > 1e-9) return false;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  }
  // Kambi (Paf, Speedybet): the page shows one line and a slider for the others; all of them
  // are in the answer the page itself is made from. The same rules as for what is on the page.
  // data: /betoffer/event/<id>.json -> [{ hdp, odds, other, at }] (at: where its slider has it, the casa's home side)
  function kambi(data, want) {
    const ev = data && data.events && data.events[0], out = new Map();
    if (!ev || !want || !want.kind) return [];
    const like = (a, b) => { const B = words(b); return words(a).filter((x) => B.some((y) => x.slice(0, 6) === y.slice(0, 6))).length; };
    const straight = like(want.home, ev.homeName) + like(want.away, ev.awayName), crossed = like(want.home, ev.awayName) + like(want.away, ev.homeName);
    if (straight === crossed && want.kind === 'spread') return [];       // which team is which?
    for (const b of data.betOffers || []) {
      if (!isMarket(b.criterion && b.criterion.label, want)) continue;
      const os = b.outcomes || [];
      if (b.suspended || os.length !== 2 || os.some((o) => o.status !== 'OPEN' || !(o.odds > 1000) || o.line == null)) continue;
      const first = os.find((o) => o.type === (want.kind === 'total' ? 'OT_OVER' : 'OT_ONE')), second = os.find((o) => o.type === (want.kind === 'total' ? 'OT_UNDER' : 'OT_TWO'));
      if (!first || !second || first.line !== (want.kind === 'total' ? second.line : -second.line)) continue;
      const flip = want.kind === 'spread' && crossed > straight, [a, z] = flip ? [second, first] : [first, second];
      const hdp = a.line / 1000, [me, other] = want.side === 'a' ? [a, z] : [z, a];
      const odds = me.odds / 1000, o2 = other.odds / 1000, book = 1 / odds + 1 / o2, pr = (want.chances || {})[String(Math.round(hdp * 4) / 4)];
      if (!pr || book < 0.995 || book > 1.25 || Math.abs(1 / odds / book - pr[0] / (1 - pr[1] || 1)) > 0.22) continue;
      const was = out.get(hdp);
      if (!was || odds < was.odds) out.set(hdp, { hdp, odds, other: o2, at: first.line / 1000 });
    }
    return [...out.values()].sort((x, y) => x.hdp - y.hdp);
  }
  // the page's text around the market, for the diagnostic (a casa it can't read yet)
  function sample(want, root = document.body) {
    const { text } = read(root), h = String(Math.abs(want.hdp)).replace('.', '[.,]');
    const m = text.match(new RegExp('(?<![\\d.,])' + h + '(?!\\d)')) || text.match(want.kind === 'total' ? /mas de|over/ : /handicap/);
    return m ? text.slice(Math.max(0, m.index - 400), m.index + 900) : '';
  }
  return { scan, winner, sample, kambi, section, slider, slide, winamax };
})();
