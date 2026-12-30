// «Buscar en OddsHub»: a match's lines and odds at your bookmakers and
// Pinnacle, read through the OddsHub tab you have open (ohlookup.js runs in
// it), with the EV of each against Pinnacle (evmath.js) and the stake.
'use strict';
const $ = (id) => document.getElementById(id);
const REFRESH_MS = 20000;
const SCORE_MS = 45e3;     // a live match's score (one more search) at most this often
let scoreAt = 0;

let last = null;        // the last answer
let timer = null;
let unit = 0;
let books = MINE.slice();
let notMine = NOT_MINE.concat(CLOSED);

const fmt = (x, d = 2) => (x == null || isNaN(x) ? '–' : (+x).toFixed(d));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const n2 = (x) => (x == null || isNaN(x) ? '–' : (+x).toFixed(2).replace('.', ','));
const nl = (x) => String(x).replace('.', ',');
const pctTxt = (e) => (e > 0 ? '+' : e < 0 ? '−' : '') + (Math.abs(e) * 100).toFixed(1).replace('.', ',') + ' %';
const ICON = { basketball: '🏀', football: '⚽', tennis: '🎾', 'ice-hockey': '🏒', 'american-football': '🏈', handball: '🤾', volleyball: '🏐' };
const sgn = (h) => (h > 0 ? '+' : '') + h;
const ago = (t) => {
  let s = Math.round((Date.now() - Date.parse(t)) / 1000);
  if (isNaN(s)) return '';
  s = Math.max(0, s);                       // OddsHub's clock a second ahead of yours
  return s < 60 ? s + ' s' : s < 600 ? Math.floor(s / 60) + ' min ' + (s % 60) + ' s'
    : s < 3600 ? Math.round(s / 60) + ' min' : Math.round(s / 3600) + ' h';
};

function status(text, err) { $('status').textContent = text; $('status').className = err ? 'err' : ''; }



async function lookup(query, eventId) {
  const tab = await oddsHubTab();
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['ohlookup.js'], world: 'MAIN' });
  const [res] = await chrome.scripting.executeScript({
    target: { tabId: tab.id }, world: 'MAIN',
    func: (q, b, id, n) => window.__oscLookup(q, b, id, n), args: [query || { words: [] }, books, eventId || null, notMine],
  });
  const r = res && res.result;
  if (!r) throw new Error('No he podido leer OddsHub: recarga su pestaña y vuelve a probar.');
  if (r.error) { const e = new Error(r.error); e.limited = !!r.limited; throw e; }
  return r;
}

let asked = null;       // what was searched (an alert's teams and move, or words)
let busy = false;       // a reading under way: a refresh doesn't start another
async function search(text, eventId, tries = 0) {
  status(eventId ? 'Actualizando…' : 'Buscando…');
  busy = true;
  try {
    if (!eventId) {
      asked = parseAlert(text || '');
      if ($('sport').value) asked.sport = $('sport').value;
    }
    // a refresh of a live match asks its score again (searching its home team)
    const again = eventId && last && last.event.status === 'live' && String(last.event.id) === String(eventId) && Date.now() - scoreAt >= SCORE_MS
      ? { q: last.event.home } : null;
    if (again) scoreAt = Date.now();
    const r = await lookup(eventId ? again : { words: asked.words, home: asked.home, away: asked.away, sport: asked.sport, live: asked.live }, eventId);
    if (eventId && last) {
      r.others = last.others; r.searched = last.searched; r.fit = last.fit;
      if (!again) { r.event.scores = r.event.scores || last.event.scores; r.event.clock = r.event.clock || last.event.clock; }   // the score asked less often
    }
    if (following && String(following.id) !== String(r.event.id)) following = null;   // another match now
    last = r;
    render(r);
    document.title = (AUTO ? '📡 ' : '') + r.event.home + ' – ' + r.event.away;
    status('Leído a las ' + new Date(r.at).toLocaleTimeString('es-ES') + ' · ' + r.bookCount + ' casas en OddsHub, ' +
      (Object.keys(r.books).length - (r.books.Pinnacle ? 1 : 0)) + ' tuyas con cuotas.' +
      ((following ? following.gone : asked && asked.gone) ? ' 🔴' : '') +
      (following ? ' ' + await toBot() : ''));
  } catch (e) {
    // OddsHub said 429 (too many requests): not "not found"; the search again in a while
    if (e.limited && !eventId && tries < 6) {
      const wait = Math.min(10e3 * 2 ** tries, 60e3);
      status('⏳ Espero turno en OddsHub: vuelvo a buscar en ' + wait / 1000 + ' s…');
      await new Promise((r) => setTimeout(r, wait));
      return search(text, null, tries + 1);
    }
    status((e.limited ? '⏳ ' : '❌ ') + (e.message || e), !e.limited);
  } finally {
    busy = false;
  }
}


// the card of the match: as one of «📡 Alertas» (its bar, the match, what to bet, a row per casa)
function headOf(r) {
  const ev = r.event, live = ev.status === 'live', s = asked && asked.home ? alertSide($('q').value) : { market: null };
  const sc = live && ev.scores && ev.scores.home != null ? ev.scores.home + ':' + ev.scores.away : 'vs';
  const day = new Date(ev.date), today = day.toDateString() === new Date().toDateString();
  const when = live ? '⏱ ' + esc(clockOf(ev) || 'directo')
    : '⏰ ' + esc(day.toLocaleString('es-ES', { ...(today ? {} : { weekday: 'short', day: 'numeric', month: 'short' }), hour: '2-digit', minute: '2-digit' }));
  const gone = following ? following.gone : asked && asked.gone;
  let h = '<div class="top"><span>' + (gone ? '🔴' : '') + (ICON[ev.sport] || '') + ' ' + esc(ev.league || '') + '</span><span class="clock">' + when + '</span>' +
    '<span class="when" data-at="' + new Date(r.at).toISOString() + '">' + ago(new Date(r.at).toISOString()) + '</span></div>' +
    '<div class="match">' + esc(ev.home) + ' <span class="sc">' + esc(sc) + '</span> ' + esc(ev.away) + '</div>';
  if (s.market) {
    const pin = s.pin != null ? (s.market === 'Spread' ? sgn(s.pin) : String(s.pin)) : '';
    const n = BETNAME.of({ market: s.market, side: s.side, hdp: null, sport: ev.sport, home: ev.home, away: ev.away });
    h += '<div class="target"><span class="bn ' + n.cls + '">' + n.tag + '</span> ' + esc(n.say) +
      (pin ? ' <span class="pin">Pinnacle <b>' + esc(nl(pin)) + '</b></span>' : '') + '</div>';
  }
  if (asked && asked.home && r.fit != null && r.fit < 85) {
    h += '<div class="note warn">⚠️ La alerta dice ' + esc(asked.home + ' – ' + asked.away) + ': comprueba que es este</div>';
  }
  const others = (r.others || []).filter((o) => o.id !== ev.id);
  if (others.length) {
    h += '<div class="others">¿No es este? ' + others.map((o) => '<button data-id="' + esc(o.id) + '">' + esc(o.home + ' – ' + o.away) +
      ' <span class="muted">' + esc(o.status === 'live' ? 'directo' : new Date(o.date).toLocaleDateString('es-ES')) + '</span></button>').join('') + '</div>';
  }
  return h;
}

function render(r) {
  const live = r.event.status === 'live';
  const casas = casasBlock(r);
  let html = '<article class="card ' + (casas.value ? 'valor' : '') + ((following ? following.gone : asked && asked.gone) ? ' gone' : '') + '">' + headOf(r) + casas.html +
    (unit > 0 ? '' : '<div class="note warn">Sin valor de unidad: ponlo en Configuración para ver el stake.</div>') + '</article>';
  html += '<details id="allm"' + (allOpen ? ' open' : '') + '><summary>Todas las líneas, por mercado</summary>';

  const markets = lineMarkets(r);
  const ctx = ctxOf(r, markets);
  if (!markets.length) html += '<div class="note">Sin líneas</div>';
  for (const [name, x] of markets) {
    const kind = EVM.kindOf(name);
    const m = modelOf(name, kind, x, ctx);
    const how = !x.pin.length ? 'Pinnacle no tiene este mercado: sin EV'
      : m.mu != null ? 'justa: Pinnacle sin margen; otras líneas por modelo (±' + m.sd.toFixed(0) + ' pts)'
        : 'justa: Pinnacle sin margen, solo en sus mismas líneas';
    const [ha, hb] = kind === 'spread' ? ['Local', 'Visitante'] : ['Más', 'Menos'];
    html += '<section class="card"><h3>' + esc(name) + ' <span class="muted">· ' + how + '</span></h3><div class="wrap"><table><tr><th>Casa</th><th>Línea</th><th>' +
      ha + '</th><th>' + hb + '</th><th class="hide-sm">Hace</th></tr>';
    const label = (h) => (kind === 'spread' ? sgn(h) + ' / ' + sgn(-h) : String(h));
    for (const l of x.pin.slice().sort((p, q) => p.hdp - q.hdp)) {
      const p = EVM.noVig(l.a, l.b);
      html += '<tr class="pin"><td class="bk">Pinnacle</td><td>' + esc(nl(label(l.hdp))) + '</td><td>' + n2(l.a) +
        (p ? ' <span class="muted">justa ' + n2(1 / p) + '</span>' : '') + '</td><td>' + n2(l.b) +
        (p ? ' <span class="muted">justa ' + n2(1 / (1 - p)) + '</span>' : '') + '</td><td class="hide-sm muted" data-at="' + esc(x.pinAt) + '">' + esc(ago(x.pinAt)) + '</td></tr>';
    }
    const rows = [], kambi = new Map();
    for (const c of x.casas) {
      for (const l of c.lines) {
        if (l.hdp == null) continue;
        const same = isKambi(c.book) && [l.hdp, l.a, l.b].join('|'), there = same && kambi.get(same);
        if (there) { there.books.push(c.book); continue; }
        const cell = (side, odds) => {
          if (!(odds > 1)) return { html: '–', ev: -9 };
          const pr = EVM.prob(m, side, l.hdp);
          if (!pr) return { html: '<span class="o">' + n2(odds) + '</span>', ev: -9 };
          const e = EVM.ev(pr, odds);
          const s = EVM.stake(pr, odds, live, unit);
          return { ev: e, hit: !!s && s.eur > 0, html: '<span class="o">' + n2(odds) + '</span> <span class="' + (e > 0 ? 'pos' : 'neg') + '">' + pctTxt(e) + '</span>' +
            (pr.how === 'modelo' ? '<span class="muted"> ~</span>' : '') + (s && s.eur > 0 ? '<span class="st">' + s.eur + ' €' + (s.capped ? ' tope' : '') + '</span>' : '') };
        };
        const a = cell('a', l.a), b = cell('b', l.b);
        const row = { best: Math.max(a.ev, b.ev), books: [c.book], html: '</td><td>' + esc(nl(label(l.hdp))) + '</td><td' + (a.hit ? ' class="hit"' : '') + '>' + a.html +
          '</td><td' + (b.hit ? ' class="hit"' : '') + '>' + b.html + '</td><td class="hide-sm muted" data-at="' + esc(c.at) + '">' + esc(ago(c.at)) + '</td></tr>' };
        rows.push(row);
        if (same) kambi.set(same, row);
      }
    }
    rows.sort((p, q) => q.best - p.best);
    html += rows.map((x) => '<tr><td class="bk">' + esc(x.books.length > 1 ? x.books.map(shortBook).join(' · ') : x.books[0]) + x.html).join('') + '</table></div></section>';
  }
  html += '<p class="muted">≈ y ~: línea que Pinnacle no tiene, por modelo. Stake: Kelly ' + (live ? '15 %' : '25 %') + ' con tope por EV.</p></details>';
  const fe = document.activeElement;
  const cls = fe && ['od', 'ol', 'oo'].find((c) => fe.classList.contains(c));
  const focus = cls ? { cls, k: fe.dataset.k || fe.dataset.book, at: fe.selectionStart } : null;
  $('out').innerHTML = html;
  if (focus) {
    const el = [...document.querySelectorAll('input.' + focus.cls)].find((x) => (x.dataset.k || x.dataset.book) === focus.k);
    if (el) { el.focus(); try { el.setSelectionRange(focus.at, focus.at); } catch (e) { /* number field */ } }
  }
  pushBet();
  for (const td of $('out').querySelectorAll('[data-at]')) td.classList.toggle('old', Date.now() - Date.parse(td.dataset.at) > 300000);
  $('out').querySelectorAll('.others button').forEach((b) => b.addEventListener('click', () => search('', b.dataset.id)));
}

// ---- by casa: the alert's bet (or, searched by hand, the handicaps and totals) at each of
// your casas, best first, with Pinnacle's fair, a box for the odds you see now (EV and
// stake from them, at once) and its link. A bet opened here: the casa's slip (bookie.js)
// fills the box with its odds and says the stake; those odds also go to the bot.
const rowKey = (r) => r.book + '|' + r.market + '|' + r.hdp + '|' + r.side;
const edits = {};          // row key -> the odds you typed
const slip = {};           // row key -> { odds, oh, at, euros }: what the casa's slip showed
const opened = {};         // pendingBet ts -> { key, hdp, oh }
let lastOpen = null;       // the last bet opened here: { key, ts }
let allOpen = false;
const openBoxes = new Map();   // the lists you have folded or unfolded: a casa's lines, or '*' = «Sin valor»
const SLIP_KEEP = 20 * 60e3;
const fairOf = (r) => (r.win > 0 ? (1 - (r.push || 0)) / r.win : null);
const lineTxt = (r, ev) => (r.kind === 'spread'
  ? (r.side === 'a' ? ev.home : ev.away) + ' ' + sgn(r.side === 'a' ? r.hdp : -r.hdp)
  : (r.side === 'a' ? 'Más de ' : 'Menos de ') + r.hdp);
// the rows, with the casa's slip odds while OddsHub still shows the old ones (also for the bot)
function liveRows(ans) {
  const now = Date.now();
  return keepSlip(rowsFor(ans).flatMap((r) => {
    const k = rowKey(r), s = slip[k];
    if (!s) return [r];
    if (now - s.at > SLIP_KEEP || Math.abs(r.odds - s.oh) > 1e-9) { delete slip[k]; return [r]; }   // OddsHub has caught up
    const m = slipRow(ans, r, s);
    return m ? [m] : [];
  }));
}
function wanted(ans) {
  const s = asked && asked.home ? alertSide($('q').value) : { market: null };
  const fits = (r) => (s.market ? r.market === s.market && r.side === s.side : r.market === 'Spread' || r.market === 'Totals');
  return { rows: liveRows(ans).filter(fits), side: s };
}
function rowCalc(r, live) {
  const k = rowKey(r);
  const odds = edits[k] > 1 ? edits[k] : r.odds;
  const e = EVM.ev(r, odds);
  return { k, odds, e, st: EVM.stake(r, odds, live, unit) };
}
// what stays in sight whatever its EV: the bet opened here, a box you typed in, or the one you are typing in
function heldAt(book) {
  const fe = document.activeElement, on = fe && fe.closest && fe.closest('.casa');
  const k = fe && fe.classList.contains('od') ? fe.dataset.k : null;
  return { row: (x) => !!((lastOpen && lastOpen.key === (x.r.from || x.c.k)) || edits[x.c.k] > 1 || x.c.k === k), casa: !!(on && on.dataset.book === book && fe.tagName === 'INPUT') };
}
const lineShort = (r) => (r.kind === 'spread' ? sgn(r.side === 'a' ? r.hdp : -r.hdp) : (r.side === 'a' ? 'Más ' : 'Menos ') + r.hdp);
const stTxt = (st) => (st && st.eur > 0 ? st.eur + ' €' : unit > 0 ? '0 €' : '–');
const evTxt = (r, e) => (r.how === 'modelo' ? '≈' : '') + pctTxt(e);
const isOpen = (k, else_) => ((openBoxes.has(k) ? openBoxes.get(k) : else_) ? ' open' : '');
// mates: the same bet at the other Kambi casas, each with its button and its slip in this row
function betRow(x, small, ev, side, rows, mates = []) {
  const { r, c } = x, name = (y) => nl(side.market ? lineShort(y) : lineTxt(y, ev));
  const all = [x, ...mates], mine = edits[c.k] > 1;
  const isLast = all.some((m) => lastOpen && lastOpen.key === (m.r.from || m.c.k));
  const go = all.map((m) => {
    const l = linkOf(m.r, rows, ev.status === 'live');
    return l.href ? '<a class="go" target="_blank" rel="noopener" href="' + esc(l.href) + '" data-k="' + esc(m.c.k) + '" data-deep="' + (l.deep ? 1 : 0) + '"' + (l.deep ? '' : ' title="Abre la portada de la casa"') + '>' +
      (mates.length ? esc(shortBook(m.r.book)) + (n2(m.c.odds) !== n2(c.odds) ? ' ' + n2(m.c.odds) : '') : 'Apostar') + '</a>' : '';
  }).join('');
  const oh = r.slip ? r.oh : r.odds;
  const sub = [Math.abs(c.odds - oh) > 1e-9 && r.was == null ? 'OddsHub ' + n2(oh) : '', r.was != null ? 'OddsHub: ' + name({ ...r, hdp: r.was }) + ' @' + n2(r.oh) : '', 'justa ' + n2(fairOf(r))].filter(Boolean).join(' · ');
  return '<div class="bet' + (small ? ' sm' : '') + (c.st && c.st.eur > 0 ? '' : ' zero') + (isLast ? ' open' : '') + '" data-k="' + esc(c.k) + '">' +
    '<span class="bk">' + esc(all.map((m) => shortBook(m.r.book)).join(' · ')) + '</span>' +
    '<span class="ln">' + esc(name(r)) + ' <b>@</b><input class="od' + (mine ? ' mine' : '') + '" data-k="' + esc(c.k) + '" inputmode="decimal" aria-label="Cuota en la casa" title="Escribe la cuota que ves en la casa" value="' +
      esc(n2(mine ? edits[c.k] : r.odds)) + '"> <span class="muted">' + esc(sub) + '</span></span>' +
    '<span class="ev' + (c.e > 0 ? '' : ' neg') + '">' + evTxt(r, c.e) + '</span>' +
    '<span class="st"' + (c.st && c.st.capped ? ' title="Con el tope por EV"' : '') + '>' + stTxt(c.st) + '</span>' +
    '<span class="gos">' + go + '</span></div>' + all.map((m) => {
      const s = slip[m.r.from || m.c.k];
      return s ? '<div class="slip">🧾 En el boleto' + (mates.length ? ' de ' + esc(shortBook(m.r.book)) : '') + ': @' + n2(s.odds) + (s.euros > 0 ? ' · stake <b>' + s.euros + ' €</b>' : s.novalue ? ' · <b>sin valor</b>' : '') + '</div>' : '';
    }).join('');
}
// -> { html, value }: a row per casa with value, best first; the rest under «Sin valor»
function casasBlock(ans) {
  const ev = ans.event, live = ev.status === 'live';
  const { rows, side } = wanted(ans);
  if (!rows.length) return { html: '<div class="note">Sin línea en tus casas</div>', value: false };
  const by = new Map();
  for (const r of rows) { if (!by.has(r.book)) by.set(r.book, []); by.get(r.book).push({ r, c: rowCalc(r, live) }); }
  const casas = [...by.entries()].map(([book, list]) => {
    list.sort((p, q) => q.c.e - p.c.e);
    const held = heldAt(book), top = list.filter((x, i) => i === 0 || held.row(x));
    const value = list[0].c.e * 100 >= EVM.MIN_EV;
    return { book, mineOpen: +top.some((x) => lastOpen && lastOpen.key === (x.r.from || x.c.k)), base: list[0].r, top, more: list.filter((x) => !top.includes(x)), best: list[0].c.e, value, shown: value || held.casa || top.some(held.row) };
  }).sort((p, q) => q.best - p.best);
  // (the casa opened here first: the row has what its slip says)
  const join = (list) => joinKambi(list, (k) => k.base).map((g) => g.sort((p, q) => q.mineOpen - p.mineOpen));
  const one = ([k, ...same]) => '<div class="casa" data-book="' + esc(k.book) + '">' + k.top.map((x, i) => betRow(x, i > 0, ev, side, rows, i ? [] : same.map((m) => m.top[0]))).join('') +
    '<details class="weak" data-box="' + esc(k.book) + '"' + isOpen(k.book) + '><summary>' + (k.more.length ? 'Más líneas (' + k.more.length + ')' : 'Otra línea') + '</summary>' +
    k.more.map((x) => betRow(x, true, ev, side, rows)).join('') + otherLine(k.book, k.base, ev) + '</details></div>';
  const up = join(casas.filter((k) => k.shown)), weak = join(casas.filter((k) => !k.shown)), value = casas.some((k) => k.value);
  return { value, html: up.map(one).join('') + (weak.length ? '<details class="weak" data-box="*"' + isOpen('*', !up.length) + '><summary>Sin valor (' + weak.length + ')</summary>' + weak.map(one).join('') + '</details>' : '') };
}
// ---- the line the casa has now, typed with its odds («-16,5» @ «1,85»): Pinnacle's fair for it, EV and stake
const otherIn = {};       // casa -> { line, odds } typed
const numIn = (s) => parseFloat(String(s == null ? '' : s).replace(',', '.').replace(/[^\d.+-]/g, ''));
function otherLine(book, base, ev) {
  const o = otherIn[book] || {};
  const what = base.kind === 'spread' ? (base.side === 'a' ? ev.home : ev.away) : base.side === 'a' ? 'Más de' : 'Menos de';
  return '<div class="other" data-book="' + esc(book) + '">Otra línea: ' + esc(what) +
    ' <input class="ol" data-book="' + esc(book) + '" inputmode="decimal" placeholder="' + esc(nl(lineShort(base))) +
    '" value="' + esc(o.line || '') + '"> @ <input class="oo" data-book="' + esc(book) + '" inputmode="decimal" placeholder="cuota" value="' + esc(o.odds || '') + '">' +
    ' <span class="res">' + otherCalc(book, base, ev) + '</span></div>';
}
function otherCalc(book, base, ev) {
  const o = otherIn[book] || {};
  const line = numIn(o.line), odds = numIn(o.odds);
  if (!isFinite(line) || !last) return '';
  const hdp = base.kind === 'spread' && base.side === 'b' ? -line : line;   // as you read it at the casa: your side's line
  const r = atLine(last, base, hdp);
  if (!r) return '<span class="old">sin modelo para esa línea</span>';
  const fair = fairOf(r);
  if (!(odds > 1)) return 'justa <b>' + n2(fair) + '</b>';
  const e = EVM.ev(r, odds), st = EVM.stake(r, odds, ev.status === 'live', unit);
  return 'justa <b>' + n2(fair) + '</b> · EV <b class="' + (e > 0 ? 'pos' : 'neg') + '">' + pctTxt(e) + '</b> · ' +
    (st && st.eur > 0 ? 'stake <b class="pos">' + st.eur + ' €' + '</b>' : unit > 0 ? 'stake 0 €' : '');
}
document.addEventListener('input', (e) => {
  const el = e.target.closest && e.target.closest('input.ol, input.oo');
  if (!el || !last) return;
  const book = el.dataset.book;
  otherIn[book] = otherIn[book] || {};
  otherIn[book][el.classList.contains('ol') ? 'line' : 'odds'] = el.value;
  const base = (wanted(last).rows.filter((r) => r.book === book).map((r) => ({ r, c: rowCalc(r, last.event.status === 'live') }))
    .sort((p, q) => q.c.e - p.c.e)[0] || {}).r;
  const res = el.closest('.other') && el.closest('.other').querySelector('.res');
  if (base && res) res.innerHTML = otherCalc(book, base, last.event);
});
// a box typed in: that row's EV and stake at once (the rest of the page stays)
document.addEventListener('input', (e) => {
  const el = e.target.closest && e.target.closest('input.od');
  if (!el || !last) return;
  const v = parseFloat(String(el.value).replace(',', '.'));
  if (v > 1) edits[el.dataset.k] = v; else delete edits[el.dataset.k];
  el.classList.toggle('mine', v > 1);
  const r = liveRows(last).find((x) => rowKey(x) === el.dataset.k);
  const row = el.closest('.bet');
  if (!r || !row) return;
  const c = rowCalc(r, last.event.status === 'live');
  row.querySelector('.ev').textContent = evTxt(r, c.e);
  row.querySelector('.ev').classList.toggle('neg', !(c.e > 0));
  row.querySelector('.st').textContent = stTxt(c.st);
  row.classList.toggle('zero', !(c.st && c.st.eur > 0));
});
// «Apostar»: the casa's stake reader gets the bet (as from OddsHub)
function onGo(e) {
  const a = e.target.closest && e.target.closest('a.go');
  if (!a || !last) return;
  const shown = liveRows(last).find((x) => rowKey(x) === a.dataset.k);
  if (!shown) return;
  // a line the casa moved: opened as OddsHub's (the casa's card reads the new line and its fair)
  const r = (shown.from && rowsFor(last).find((x) => rowKey(x) === shown.from)) || shown;
  const p = openBet(r, last, a.href, a.dataset.deep === '1', unit, { text: $('q').value.trim() },
    rowsFor(last).filter((x) => x.market === r.market && x.side === r.side && Math.abs(x.hdp - r.hdp) < 1e-9).map((x) => ({ r: x, ...linkOf(x, rowsFor(last), last.event.status === 'live') })));
  opened[p.ts] = { key: rowKey(r), hdp: r.hdp, oh: r.oh != null ? r.oh : r.odds };
  lastOpen = { key: rowKey(r), ts: p.ts, sig: '', slot: betSlot(p) };
  for (const x of document.querySelectorAll('.bet.open')) x.classList.remove('open');
  const row = a.closest('.bet'); if (row) row.classList.add('open');
}
document.addEventListener('click', onGo);
document.addEventListener('auxclick', (e) => { if (e.button === 1) onGo(e); });
document.addEventListener('toggle', (e) => { 
  if (e.target.id === 'allm') allOpen = e.target.open;
}, true);
document.addEventListener('click', (e) => {
  const d = e.target.closest && e.target.closest('summary') && e.target.closest('details');
  if (d && d.dataset.box) openBoxes.set(d.dataset.box, !d.open);
});
// the bet opened here, kept up to date for the casa's card as Pinnacle moves (as «📡 Alertas» does)
function pushBet() {
  if (!lastOpen || !last || lastOpen.adopted) return;
  const r = rowsFor(last).find((x) => rowKey(x) === lastOpen.key);
  const [book, market, hdp, sideK] = lastOpen.key.split('|');
  const fair = r ? fairOf(r) : null;
  const line = fairsOf(last, { book, market, hdp: +hdp, side: sideK });
  const sig = JSON.stringify([r ? r.odds : 'gone', fair, line && line.fairs]);
  if (sig === lastOpen.sig) return;
  lastOpen.sig = sig;
  const o = lastOpen;
  updateBet(o.ts, o.slot, (p) => (r ? { ...p, fair: fair ? Math.round(fair * 1000) / 1000 : p.fair, price: r.odds, line: line || p.line, upd: Date.now(), gone: false }
    : { ...p, line: line || p.line, gone: true, upd: Date.now() })).then((ok) => { if (!ok && lastOpen === o) lastOpen = null; });      // another one opened at that casa since
}
// the casa's reading of a bet opened here: its odds in the box, the stake it worked out, and the bot told
chrome.storage.onChanged.addListener((ch, area) => {
  if (area !== 'local' || !ch.bookieReading || !last) return;
  const x = ch.bookieReading.newValue;
  const o = x && opened[x.pendingTs];
  if (!o || !(x.odds > 1)) return;
  const sameLine = x.slipHdp == null || Math.abs(x.slipHdp - o.hdp) < 1e-9;
  const novalue = !(x.ev * 100 >= EVM.MIN_EV);
  // another line in the slip: that line (Pinnacle's fair for it), its odds in its box
  slip[o.key] = { odds: x.odds, oh: o.oh, at: Date.now(), euros: x.betEuros || x.euros, novalue };
  const [bk, mk, , sd] = o.key.split('|');
  if (sameLine) edits[o.key] = x.odds;
  else { slip[o.key].hdp = x.slipHdp; delete edits[o.key]; edits[[bk, mk, x.slipHdp, sd].join('|')] = x.odds; }
  render(last);
  if (following && !busy) toBot();
});

// the answer as text, for Claude when something looks wrong (no account data in it)
function asText(r) {
  if (!r) return '';
  const lines = ['Buscar en OddsHub · extensión ' + chrome.runtime.getManifest().version + ' · ' + new Date(r.at).toLocaleString('es-ES'),
    'Partido: ' + r.event.home + ' – ' + r.event.away + ' (' + r.event.sport + ', ' + r.event.status + ', ' + (r.event.league || '') + ')',
    'Marcador: ' + JSON.stringify(r.event.scores || null) + ' · reloj: ' + JSON.stringify(r.event.clock || null),
    'Búsquedas: ' + JSON.stringify(r.searched || []), 'Candidatos: ' + JSON.stringify(r.others || []),
    'Casas de: ' + (r.booksFrom || '?') + ' · listas en ajustes: ' + JSON.stringify(r.prefLists || []),
    'Tuyas sin líneas en este partido: ' + (r.missing || []).join(', '), 'Formas: ' + JSON.stringify(r.shape || {}),
    'Claves de OddsHub: ' + JSON.stringify(r.rawKeys || {}), ''];
  for (const [book, markets] of Object.entries(r.books)) {
    lines.push(book + ':');
    for (const m of markets) lines.push('  ' + m.name + ' (' + ago(m.at) + '): ' + m.lines.map((l) => (l.hdp != null ? l.hdp + ' ' : '') + fmt(l.a) + '/' + fmt(l.b) + (l.d ? '/' + fmt(l.d) : '')).join(' · '));
  }
  return lines.join('\n');
}

// ---- 📨 Mandar al bot y seguir: each reading goes to the bot, which posts the
// alert with where to bet it and edits it as the odds move; until «Parar» in
// Telegram, the time below, or «Dejar de seguir» here.
let following = null;
const GONE_MS = 5 * 60e3;   // after the channel turns the alert red, follow 5 min at most
const hhmm = (ms) => new Date(ms).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });

function follow() {
  if (!last) return;
  const live = last.event.status === 'live';
  const kick = Date.parse(last.event.date);
  // live: 20 min; before kickoff: until it starts (at most 90 min)
  const until = live ? Date.now() + 20 * 60e3 : Math.min(Math.max(kick, Date.now() + 5 * 60e3), Date.now() + 90 * 60e3);
  const alert = asked && asked.home ? $('q').value.trim() : null;
  following = { id: last.event.id, key: last.event.id + '|' + hash(alert || 'manual'), alert, until, gone: !!(asked && asked.gone) };
  if (following.gone) following.until = Math.min(until, Date.now() + GONE_MS);     // already red: 5 min at most
  $('auto').checked = true;
  setAuto(true);
  showFollow();
  // what was just read goes to the bot now (no second reading first); the refresh follows
  if (!busy) { busy = true; toBot().then((s) => status($('status').textContent.replace(/ 📨.*$/, '') + ' ' + s + took())).finally(() => { busy = false; }); }
}
// how long since the alert was read in Telegram (?t=), for the status line
const T0 = +new URLSearchParams(location.search).get('t') || 0;
let tookShown = false;
const took = () => {
  if (!T0 || tookShown) return '';
  tookShown = true;
  return ' (' + ((Date.now() - T0) / 1000).toFixed(1).replace('.', ',') + ' s desde Telegram)';
};
function unfollow(why) {
  following = null;
  showFollow(why);
  if (AUTO) closeSoon(30e3);
}

// ---- opened by an alert read in Telegram (?auto=1): closes itself when done
const AUTO = new URLSearchParams(location.search).get('auto') === '1';
const MANUAL = new URLSearchParams(location.search).get('manual') === '1';   // sent to the alerts bot by you: always answered
let closing = null;
function closeSoon(ms) {
  clearTimeout(closing);
  closing = setTimeout(() => chrome.tabs.getCurrent((t) => t && chrome.tabs.remove(t.id)), ms);
}
// not found in OddsHub: the bot says so, so the alert isn't lost
async function notFound(why) {
  try {
    const { botCode } = await chrome.storage.local.get({ botCode: '' });
    const [url, token] = String(botCode).split('#');
    if (!token || !asked) return;
    await fetch(url.replace(/\/$/, '') + '/api/ext/alert', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ key: 'nf|' + hash($('q').value), alert: $('q').value.trim(), notfound: String(why).slice(0, 200),
        event: { home: asked.home, away: asked.away, sport: asked.sport }, rows: [], live: !!asked.live, final: true }),
    });
  } catch (e) { /* the bot unreachable: nothing more to do */ }
}
function showFollow(why) {
  $('follow').textContent = following ? '⏹ Dejar de seguir (hasta las ' + hhmm(following.until) + ')' : '📨 Mandar al bot y seguir';
  if (why) status(why);
}

async function toBot() {
  const f = following;
  const final = Date.now() >= f.until;
  try {
    const { botCode } = await chrome.storage.local.get({ botCode: '' });
    const [url, token] = String(botCode).split('#');
    if (!token) throw new Error('falta el código del bot (⚙️ Configuración → Bot, con /extension)');
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/alert', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ key: f.key, alert: f.alert, event: last.event, rows: liveRows(last), pin: pinNow(last), live: last.event.status === 'live',
        until: hhmm(f.until), final, gone: !!f.gone, manual: MANUAL }),
    });
    if (res.status === 401) throw new Error('el bot no acepta el código: pide otro con /extension');
    if (!res.ok) throw new Error('el bot ha respondido ' + res.status);
    const out = await res.json();
    if (out.ok === false) throw new Error(out.error || 'no ha podido mandarlo');
    // the bot sends nothing: none of your casas has the line, or no value in 2 minutes
    if (out.skipped) {
      unfollow();
      $('auto').checked = false; setAuto(false);
      if (AUTO) closeSoon(5e3);
      return out.skipped === 'no line' ? '🚫 Ninguna de tus casas tiene la línea: no mando nada.' : '🚫 Sin valor en 2 minutos: no mando nada.';
    }
    if (out.waiting) return '⏳ Sin valor todavía en tus casas: miro hasta 2 minutos.';
    if (out.stop || final) {
      unfollow();
      $('auto').checked = false; setAuto(false);
      return out.stop && !final ? '⏹ Parado desde Telegram.' : '⏹ Seguimiento terminado.';
    }
    return '📨 Mandado al bot.';
  } catch (e) {
    return '❌ Bot: ' + (e.message || e) + (e instanceof TypeError ? ' (no llego: ¿está desplegado?)' : '');
  }
}

// Telegram turned the alert red (tgwatch → background): Bet365 lost the difference, which the
// channel compares; your casas may still have it, so it keeps following and the bot says so
if (chrome.runtime.onMessage) chrome.runtime.onMessage.addListener((msg) => {
  if (!msg || msg.type !== 'tgGone' || !following || !following.alert) return;
  // the chat list cuts long messages: one may be the start of the other
  const a = coreOf(following.alert), b = String(msg.core || ''), n = Math.min(a.length, b.length) - 6;
  if (n < 15 || a.slice(0, n) !== b.slice(0, n)) return;
  if (!following.gone) following.until = Math.min(following.until, Date.now() + GONE_MS);   // red: 5 min more at most
  following.gone = true;
  showFollow();
  if (last && !busy) search('', last.event.id);
});

function setAuto(on) {
  clearInterval(timer);
  // also while this tab is behind OddsHub's (you look there and come back)
  timer = on ? setInterval(() => { if (last && !busy) search('', last.event.id); }, REFRESH_MS) : null;
}

$('f').addEventListener('submit', (e) => { e.preventDefault(); search($('q').value.trim()); history.replaceState(null, '', '?q=' + encodeURIComponent($('q').value.trim())); });
// «Hace» counts up every second (a price older than 5 min turns orange)
setInterval(() => {
  for (const td of document.querySelectorAll('[data-at]')) {
    td.textContent = ago(td.dataset.at);
    td.classList.toggle('old', Date.now() - Date.parse(td.dataset.at) > 300000);
  }
}, 1000);

// Enter searches (Shift+Enter: a new line); a pasted alert keeps its lines
$('q').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('f').requestSubmit(); } });
$('auto').addEventListener('change', () => setAuto($('auto').checked));
$('follow').addEventListener('click', () => (following ? unfollow('Ya no lo mando al bot.') : follow()));
$('copy').addEventListener('click', async () => {
  if (!last) return;
  await navigator.clipboard.writeText(asText(last));
  status('✓ Copiado: pégaselo a Claude.');
});

chrome.storage.local.get(['ohPlan', 'bookFlags'], (o) => {
  chrome.storage.sync.get({ unitValue: 0 }, (cfg) => {
    const p = o.ohPlan || {};
    unit = p.unitValue > 0 ? p.unitValue : cfg.unitValue || 0;
    const flags = o.bookFlags || {};
    const off = new Set(Object.entries(flags).filter(([, f]) => f && f.active === false).map(([n]) => bookKey(n)));
    const reopened = new Set(Object.entries(flags).filter(([, f]) => f && f.reopen === true).map(([n]) => bookKey(n)));
    books = MINE.filter((b) => !off.has(b)).concat(CLOSED.filter((b) => reopened.has(b)));
    notMine = NOT_MINE.concat([...off], CLOSED.filter((b) => !reopened.has(b)));
    const qs = new URLSearchParams(location.search);
    const q = qs.get('q');
    // ?bet=ts~key~hdp~odds: a bet opened from «📡 Alertas» — its casa's slip is shown here too
    const bet = (qs.get('bet') || '').split('~');
    if (+bet[0] > 0 && bet[1]) {
      opened[+bet[0]] = { key: bet[1], hdp: +bet[2], oh: +bet[3] };
      lastOpen = { key: bet[1], ts: +bet[0], sig: '', adopted: true };   // «📡 Alertas» keeps the casa's card fresh
    }
    // ?id=: the match already found (by «📡 Alertas»): read straight away, no search
    const id = qs.get('id');
    // ?follow=1: found, it goes straight to the bot (the alerts read in Telegram)
    if (q) {
      $('q').value = q;
      if (id) asked = parseAlert(q);
      search(q, id || undefined).then(() => {
        if (qs.get('follow') === '1' && last && !following) follow();
        else if (AUTO && !last) { notFound($('status').textContent.replace(/^❌\s*/, '')); closeSoon(120e3); }
      });
    } else $('q').focus();
  });
});
