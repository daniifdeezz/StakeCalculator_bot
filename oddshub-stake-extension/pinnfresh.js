// How fresh OddsHub's Pinnacle price is for a bet (only reads the page).
//
// The terminal row does not say when Pinnacle last moved; the bet's panel
// does ("Movements": Time · No vig · Price · Max bet, newest first). When you
// open a bet, its newest movement is read and its row shows, under "updated
// …", how long ago Pinnacle last moved, as a live timer. If that movement's
// fair (No vig) is not the one the row uses, the row also shows the fair and
// the EV with the newest one: the row can lag the panel (fair 1.63 in the row,
// 1.685 in Movements a minute later: +10.2 % was really +6.8 %).
//
// Without opening anything: pinnhook.js (in the page) passes the terminal's
// own data (/api/terminal/value-bets: each row's eventId, market, side, hdp)
// and fetches, one at a time, each visible row's /api/realtime/detail, the
// same answer the panel shows (its `history`, `timestamp`, `noVig`). Each
// row is checked again every 30 s or so; the panel, when open, as well.
//
// A movement is a change of Pinnacle's price: a quiet market can go minutes
// without one and still be up to date. A long time with no movement while
// the soft's price moves is what to distrust.
(() => {
  'use strict';
  if (window !== window.top) return;

  const FAIR_RE = /fair\s*:?\s*(\d+(?:[.,]\d+)?)/i;
  const AT_PIN_RE = /(\d+[.,]\d+)\s*at\s*pinnacle/i;
  const TIME_RE = /^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?/;
  const num = (s) => parseFloat(String(s).replace(',', '.'));
  let enabled = true;

  // bet key -> { t: ms of the newest movement, fair, price, seen: ms read, how }
  const fresh = new Map();
  let selected = null;              // the row last clicked: { key, home }

  // ---------- OddsHub's own data (pinnhook.js) ----------
  const items = new Map();          // item id -> { eventId, market, betSide, hdp, home, away, book, price }
  const rowTuple = new Map();       // row key -> tuple key (or '' when no item fits)
  const rowItem = new Map();        // row key -> its item
  const rowTried = new Map();       // row key -> ms of the last match try
  const checked = new Map();        // tuple key -> ms of our last ask
  let books = '';                   // the page's own "books" for a detail
  let asking = null;                // { id, tuple, ts }
  let hookSeen = false;
  // What the page itself asks for a clicked row (market/side/line naming).
  const learnMk = new Map(), learnSide = new Map(), learnFlip = new Map();
  const norm = (x) => String(x == null ? '' : x).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  const hdpKey = (h) => (h == null || h === '' || isNaN(+h) ? '' : String(+h));
  const sideFor = (it) => learnSide.get(it.market + '|' + it.betSide) ||
    (/total/i.test(it.market) ? ({ home: 'over', away: 'under' }[it.betSide] || it.betSide) : it.betSide);
  const tupleOf = (it) => {
    const flip = learnFlip.get(it.market + '|' + it.betSide);
    const h = it.hdp == null ? null : (flip ? -it.hdp : it.hdp);
    return [it.eventId, learnMk.get(it.market) || it.market, sideFor(it), hdpKey(h)].join('|');
  };
  const urlTuple = (q) => [q.get('eventId'), q.get('market'), q.get('side'), hdpKey(q.get('hdp'))].join('|');
  // The terminal's rows: { id, eventId, betSide, market:{name,hdp}, bookmaker,
  // bookmakerOdds:{home,away,draw}, event:{home,away} } (deltas also carry
  // [index, count] pairs, which are skipped).
  function collect(data, depth = 0) {
    if (!data || typeof data !== 'object' || depth > 6) return;
    if (Array.isArray(data)) { for (const x of data) collect(x, depth + 1); return; }
    const mk = data.market, ev = data.event;
    if (data.eventId != null && data.betSide && mk && typeof mk === 'object' && mk.name && ev && ev.home && ev.away) {
      const odds = data.bookmakerOdds || {};
      const it = { eventId: String(data.eventId), market: String(mk.name), betSide: String(data.betSide),
        hdp: mk.hdp == null || mk.hdp === '' ? null : +mk.hdp, home: String(ev.home), away: String(ev.away),
        book: String(data.bookmaker || ''), price: num(odds[data.betSide]) || null };
      const k = String(data.id || [tupleOf(it), it.book].join('|'));
      items.delete(k);
      items.set(k, it);
      if (items.size > 4000) items.delete(items.keys().next().value);
      return;
    }
    for (const v of Object.values(data)) if (v && typeof v === 'object') collect(v, depth + 1);
  }
  // The last 3 changes of Pinnacle's fair (no vig) for this side, oldest
  // first: points ascending [{ t, v }] -> [{ t, from, to }].
  function movesOf(points) {
    const out = [];
    let prev = null;
    for (const p of points) {
      if (!(p.v > 1)) continue;
      if (prev && Math.abs(p.v - prev.v) > 1e-9) out.push({ t: p.t, from: prev.v, to: p.v });
      prev = p;
    }
    return out.slice(-3);
  }
  // A change of Pinnacle's limit after the last price move (no price change):
  // points ascending [{ t, l }] -> { t, from, to } or null.
  function limitAfter(points, moves) {
    const since = moves.length ? moves[moves.length - 1].t : 0;
    const pts = points.filter((x) => x.l > 0);
    if (!pts.length) return null;
    let base = pts[0].l, at = 0, last = null;
    for (const x of pts) {
      if (x.t <= since) { base = x.l; continue; }
      if (last != null && x.l !== last) at = x.t;
      else if (last == null && x.l !== base) at = x.t;
      last = x.l;
    }
    return last != null && last !== base && at ? { t: at, from: base, to: last } : null;
  }
  // A detail answer: its newest movement.
  function fromDetail(d) {
    if (!d || typeof d !== 'object') return null;
    const hist = Array.isArray(d.history) ? d.history : [];
    const last = hist.length ? hist[hist.length - 1] : null;
    const t = Math.max(+d.timestamp || 0, last ? +last.timestamp || 0 : 0);
    if (!t) return null;
    const fair = +d.noVig || (last && +last.noVig) || null;
    const price = +d.currentOdds || (last && +last.odds) || null;
    const pts = hist.map((h) => ({ t: +h.timestamp || 0, v: +h.noVig || +h.odds || 0, l: +h.pinnacleMaxBet || +h.maxBet || 0 }));
    const moves = movesOf(pts);
    return { t, fair: fair > 1 ? fair : null, price: price > 1 ? price : null, seen: Date.now(), how: 'api', moves, limit: limitAfter(pts, moves) };
  }
  function putTuple(tuple, rec) {
    if (!rec) return;
    for (const [key, tp] of rowTuple) {
      if (tp !== tuple) continue;
      const old = fresh.get(key);
      if (!old || old.seen <= rec.seen) fresh.set(key, rec);
    }
  }
  function detailTuple(url) {
    try {
      const q = new URL(url, location.href).searchParams;
      if (q.get('books')) books = q.get('books');
      const tp = urlTuple(q);
      learnFrom(q, tp);
      return tp;
    } catch (e) { return null; }
  }
  // The page opened a row's detail: learn its naming from the clicked row.
  function learnFrom(q, tp) {
    if (!selected || Date.now() - selected.at > 6000) return;
    const it = rowItem.get(selected.key);
    if (!it || q.get('eventId') !== it.eventId) return;
    rowTuple.set(selected.key, tp);
    const sk = it.market + '|' + it.betSide;
    let changed = false;
    if (q.get('market') && q.get('market') !== it.market && learnMk.get(it.market) !== q.get('market')) { learnMk.set(it.market, q.get('market')); changed = true; }
    if (q.get('side') && q.get('side') !== sideFor(it)) { learnSide.set(sk, q.get('side')); changed = true; }
    const h = q.get('hdp');
    if (it.hdp != null && it.hdp !== 0 && h !== null && +h === -it.hdp && !learnFlip.get(sk)) { learnFlip.set(sk, true); changed = true; }
    if (changed) for (const [key, t] of rowTuple) if (key !== selected.key && t) rowTuple.delete(key);
  }
  window.addEventListener('message', (e) => {
    const m = e.data;
    if (e.source !== window || !m || m.__oscPinn !== 1) return;
    if (m.type === 'data') {
      hookSeen = true;
      if (m.kind === 'rows') {
        collect(m.data);
        try {
          const b = new URL(m.url).searchParams.get('bookmakers');
          if (b && !books) books = b;
        } catch (err) { /* no url */ }
      } else if (m.kind === 'detail') {
        const tp = detailTuple(m.url);
        if (tp) { checked.set(tp, Date.now()); putTuple(tp, fromDetail(m.data)); }
      }
      paint();
    } else if (m.type === 'answer' && asking && m.id === asking.id) {
      const tp = asking.tuple;
      asking = null;
      if (!m.error) putTuple(tp, fromDetail(m.data));
      paint();
    }
  });
  window.postMessage({ __oscPinn: 1, type: 'hello' }, location.origin);

  // The item of a row: same teams, then bookmaker, side, line, price, market.
  function itemFor(tr) {
    const [h, a] = eventOf(tr).split(/\s+v\s+/).map(norm);
    if (!h || !a) return null;
    const cands = [...items.values()].filter((it) => norm(it.home) === h && norm(it.away) === a);
    if (cands.length <= 1) return cands[0] || null;
    const track = trackOf(tr) || '';
    const at = track.toLowerCase().lastIndexOf(' at ');
    const sel = norm(at > 0 ? track.slice(0, at) : track);
    const casa = norm(at > 0 ? track.slice(at + 4) : '');
    const text = norm(tr.innerText);
    const half = /\b(ht|1st half|first half|1h|half)\b/.test(sel + ' ' + text);
    const nums = (sel.match(/\d+(?:[.,]\d+)?/g) || []).map((x) => Math.abs(num(x)));
    const price = rowOdds(tr);
    const score = (it) => {
      let sc = 0;
      if (casa && norm(it.book) === casa) sc += 4;
      const side = sideFor(it);
      if ((side === 'over' || side === 'under') && new RegExp('\\b' + side + '\\b').test(sel)) sc += 3;
      if (side === 'home' && sel.includes(h)) sc += 3;
      if (side === 'away' && sel.includes(a)) sc += 3;
      if (side === 'draw' && /\b(draw|empate|x)\b/.test(sel)) sc += 3;
      if (it.hdp != null && nums.some((n) => Math.abs(n - Math.abs(it.hdp)) < 1e-6)) sc += 2;
      if (it.hdp == null && !nums.length) sc += 1;
      if (price && it.price && Math.abs(price - it.price) < 0.006) sc += 2;
      const mk = norm(it.market);
      if (mk && (sel.includes(mk) || text.includes(mk))) sc += 1 + mk.length / 10;
      if (/\bht\b/.test(mk)) sc += half ? 1 : -1;
      return sc;
    };
    const ranked = cands.map((it) => [score(it), it]).sort((x, y) => y[0] - x[0]);
    if (ranked[0][0] > ranked[1][0] || tupleOf(ranked[0][1]) === tupleOf(ranked[1][1])) return ranked[0][1];
    return null;
  }
  // One row at a time, every 3 s: never asked first, then the oldest
  // (each again after 60 s). Only while the tab is in view. (OddsHub limits how
  // much is asked: this shares its budget with the alerts' readings.)
  setInterval(() => {
    if (!enabled || document.hidden || !hookSeen || !items.size) return;
    if (asking && Date.now() - asking.ts < 10000) return;
    asking = null;
    let best = null, bestAt = Infinity;
    const now = Date.now();
    for (const tr of document.querySelectorAll('tr')) {
      const key = rowKey(tr);
      if (!key || !tr.getClientRects().length) continue;
      let tp = rowTuple.get(key);
      if (tp === undefined || (tp === '' && now - (rowTried.get(key) || 0) > 5000)) {
        const it = itemFor(tr);
        rowTried.set(key, now);
        if (it) rowItem.set(key, it);
        tp = it ? tupleOf(it) : '';
        rowTuple.set(key, tp);
      }
      if (!tp) continue;
      const at = checked.get(tp) || 0;
      if (now - at > 60000 && at < bestAt) { best = tp; bestAt = at; }
    }
    if (!best) return;
    const [eventId, market, side, hdp] = best.split('|');
    const q = new URLSearchParams({ eventId, market, side });
    if (hdp !== '') q.set('hdp', hdp);
    if (books) q.set('books', books);
    asking = { id: Math.random().toString(36).slice(2), tuple: best, ts: now };
    checked.set(best, now);
    window.postMessage({ __oscPinn: 1, type: 'ask', id: asking.id, url: '/api/realtime/detail?' + q.toString() }, location.origin);
  }, 3000);

  const trackOf = (tr) => {
    const l = [...tr.querySelectorAll('[aria-label]')].map((b) => b.getAttribute('aria-label')).find((x) => /^track:/i.test(x));
    return l ? l.replace(/^track:\s*/i, '') : null;
  };
  const eventOf = (tr) => ((tr.innerText || '').split('\n').map((x) => x.trim()).find((x) => /\S\s+v\s+\S/.test(x)) || '');
  // A terminal row: it has a Track button and a bookmaker link.
  function rowKey(tr) {
    const track = trackOf(tr);
    return track ? eventOf(tr) + '|' + track : null;
  }

  document.addEventListener('click', (e) => {
    const tr = e.target && e.target.closest && e.target.closest('tr');
    if (!tr) return;
    const key = rowKey(tr);
    if (!key) return;
    selected = { key, at: Date.now(), home: (eventOf(tr).split(/\s+v\s+/)[0] || '').trim() };
    if (!rowItem.get(key)) { const it = itemFor(tr); if (it) rowItem.set(key, it); }
    setTimeout(readPanel, 300);
  }, true);

  // "11:36:15" today (yesterday if that is still to come).
  function timeToday(h, m, s) {
    const d = new Date();
    d.setHours(+h, +m, +(s || 0), 0);
    if (d.getTime() - Date.now() > 5 * 60 * 1000) d.setDate(d.getDate() - 1);
    return d.getTime();
  }

  // "€500", "€1,500", "€1.5K" -> 500, 1500, 1500
  function money(t) {
    const x = String(t || '').replace(/\s/g, '');
    const k = x.match(/(\d+(?:[.,]\d+)?)k/i);
    if (k) return num(k[1]) * 1000;
    return +(x.replace(/[^\d]/g, '')) || 0;
  }
  // The open panel's Movements table: its newest row.
  function readPanel() {
    if (!enabled || !selected) return;
    const head = [...document.querySelectorAll('h3 button, h3')].find((b) => /^\s*movements\s*$/i.test(b.textContent));
    const section = head && head.closest('section');
    if (!section) return;
    // the panel must be this bet's when it names a match
    const panel = section.parentElement || section;
    const ptext = panel.textContent || '';
    if (selected.home && /\sv\s/.test(ptext) && !ptext.includes(selected.home)) return;
    const rows = [...section.querySelectorAll('tbody tr')].filter((r) => {
      const td = r.querySelectorAll('td');
      return td.length >= 3 && TIME_RE.test(td[0].textContent);
    });
    const row = rows[0];
    if (!row) return;
    const pts = rows.slice(0, 12).map((r) => {
      const c = r.querySelectorAll('td');
      const mm = c[0].textContent.match(TIME_RE);
      return { t: timeToday(mm[1], mm[2], mm[3]), v: num(c[1].textContent), l: c[3] ? money(c[3].textContent) : 0 };
    }).reverse();
    const td = row.querySelectorAll('td');
    const m = td[0].textContent.match(TIME_RE);
    const fair = num(td[1].textContent);
    const price = num((td[2].textContent.match(/\d+[.,]\d+/) || [])[0]);
    const rec = { t: timeToday(m[1], m[2], m[3]), fair: fair > 1 ? fair : null, price: price > 1 ? price : null, seen: Date.now(), how: 'panel', moves: movesOf(pts) };
    rec.limit = limitAfter(pts, rec.moves);
    const old = fresh.get(selected.key);
    // the API's history is longer than the panel's visible rows
    if (old && old.how === 'api' && old.t === rec.t && old.moves && old.moves.length >= rec.moves.length) { rec.moves = old.moves; rec.limit = old.limit || rec.limit; }
    if (!old || old.t !== rec.t || old.fair !== rec.fair || (old.moves || []).length !== rec.moves.length || !old.limit !== !rec.limit) fresh.set(selected.key, rec);
    else old.seen = rec.seen;
    paint();
  }

  const ago = (ms) => {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return s + 's';
    if (s < 3600) return Math.floor(s / 60) + 'm ' + String(s % 60).padStart(2, '0') + 's';
    return Math.floor(s / 3600) + 'h ' + String(Math.floor(s / 60) % 60).padStart(2, '0') + 'm';
  };

  // Where the label goes: the row's "updated …" text (OddsHub's column
  // td[data-tour=vb-updated]), else its last cell.
  function anchor(tr) {
    const own = tr.querySelector('td[data-tour="vb-updated"] [data-updated]') || tr.querySelector('td[data-tour="vb-updated"]');
    if (own) return own;
    const els = tr.querySelectorAll('span, div, td, p');
    for (const el of els) {
      if (el.children.length === 0 && /^\s*updated\b/i.test(el.textContent)) return el;
    }
    const cells = tr.querySelectorAll('td');
    return cells.length > 1 ? cells[cells.length - 2] : null;
  }

  function rowFair(tr) {
    const t = tr.textContent || '';
    const f = t.match(FAIR_RE) || t.match(AT_PIN_RE);
    return f ? num(f[1]) : null;
  }
  function rowOdds(tr) {
    const link = tr.querySelector('a[data-testid="bet-at"]');
    if (!link) return null;
    const p = link.querySelector('[data-price]');
    if (p) return num(p.getAttribute('data-price'));
    const all = (link.textContent.match(/\d+[.,]\d+/g) || []).map(num).filter((x) => x > 1);
    return all.length ? all[all.length - 1] : null;
  }

  function clear(el) {
    el.removeAttribute('data-osc-pinn');
    el.removeAttribute('data-osc-pinntone');
    el.removeAttribute('data-osc-pinnfair');
    el.removeAttribute('data-osc-book');
    if (el.hasAttribute('data-osc-title')) { el.removeAttribute('title'); el.removeAttribute('data-osc-title'); }
  }

  // OddsHub's "updated 5m ago" only says something changed; its title says
  // what: "EV or sharp limit last increased 18h ago. PAF ES price last
  // updated 18h ago. PAF ES last wrote just now." Shown instead: when the
  // casa's price last changed, in sight.
  const when = (t) => {
    const x = String(t || '').trim().toLowerCase();
    if (/^just now|^now/.test(x)) return 'ahora';
    const m = x.match(/(\d+)\s*(s|sec|m|min|h|hour|hr|d|day)\w*\s*ago/);
    return m ? 'hace ' + m[1] + (m[2][0] === 's' ? 's' : m[2][0] === 'm' ? 'm' : m[2][0] === 'h' ? 'h' : 'd') : x;
  };
  function bookLine(el) {
    const td = el.closest('td');
    const title = (td && td.getAttribute('title')) || '';
    const m = title.match(/([^.]*?)\s+price last updated\s+([^.]+)\./i);
    if (!m) return null;
    return m[1].trim().replace(/\s+ES$/i, '') + ': ' + when(m[2]);
  }
  // OddsHub's explanation, in Spanish, for the tooltip
  function bookTitle(el) {
    const td = el.closest('td');
    const t = (td && td.getAttribute('title')) || '';
    return t.replace(/EV or sharp limit last increased ([^.]+)\./i, (_, w) => 'EV o límite de Pinnacle subió por última vez: ' + when(w) + '.')
      .replace(/([^.]*?) price last updated ([^.]+)\./i, (_, b, w) => ' ' + b.trim() + ': cuota cambiada por última vez ' + when(w) + '.')
      .replace(/([^.]*?) last wrote ([^.]+)\./i, (_, b, w) => ' ' + b.trim() + ': última lectura ' + when(w) + '.').replace(/\s+/g, ' ').trim();
  }

  // ↓ = Pinnacle shortened this bet (the market goes its way: good),
  // ↑ = it drifted (against). Oldest first, the newest on the right.
  const pct = (m) => (m.to / m.from - 1) * 100;
  // Under 1% is noise. The colour: the last real move (>= 1%) and the net
  // of the three. Green: both in favour; red: both against; amber: mixed.
  const NOISE = 1;
  const arrow = (x) => (x < 0 ? '↓' : '↑') + Math.abs(x).toFixed(1) + '%';
  function movesSummary(moves) {
    const net = (moves[moves.length - 1].to / moves[0].from - 1) * 100;
    const sig = [...moves].reverse().find((m) => Math.abs(pct(m)) >= NOISE) || moves[moves.length - 1];
    const lastUp = pct(sig) > 0, netUp = net > 0;
    const tone = Math.abs(net) < NOISE && Math.abs(pct(sig)) < NOISE ? 'mix'
      : !lastUp && !netUp ? 'good' : lastUp && netUp ? 'bad' : 'mix';
    return { net, sig, tone };
  }
  const eur = (x) => '€' + Math.round(x);
  function movesText(moves, limit) {
    if (!moves || !moves.length) return null;
    const { net, tone } = movesSummary(moves);
    const txt = 'Pinnacle ' + moves.map((m) => arrow(pct(m))).join(' ') + (moves.length > 1 ? ' = ' + arrow(net) : '') +
      (limit ? ' · lím ' + (limit.to > limit.from ? '↑' : '↓') + eur(limit.to) : '');
    return { txt, tone };
  }
  function limitTitle(limit) {
    if (!limit) return '';
    return '\nDespués, a las ' + new Date(limit.t).toLocaleTimeString() + ' Pinnacle ' + (limit.to > limit.from ? 'subió' : 'bajó') +
      ' el límite de ' + eur(limit.from) + ' a ' + eur(limit.to) + ' sin tocar la cuota' +
      (limit.to > limit.from ? ' (acepta más dinero a ese precio: más confianza en él).' : ' (acepta menos dinero a ese precio).');
  }
  function movesTitle(moves, limit) {
    if (!moves || !moves.length) return '';
    return 'Últimos movimientos de Pinnacle para esta apuesta (fair sin margen, del más antiguo al más reciente):\n' +
      moves.map((m) => new Date(m.t).toLocaleTimeString() + '  ' + m.from.toFixed(3) + ' → ' + m.to.toFixed(3) + '  ' +
        (pct(m) < 0 ? '↓' : '↑') + Math.abs(pct(m)).toFixed(1) + '% ' + (pct(m) < 0 ? '(a favor: Pinnacle la baja)' : '(en contra: Pinnacle la sube)')).join('\n') +
      limitTitle(limit) +
      '\nTotal de los tres: ' + arrow(movesSummary(moves).net) + '.' +
      '\nVerde: el último movimiento de verdad (1% o más; lo menor es ruido) y el total van a favor. ' +
      'Rojo: los dos en contra. Ámbar: uno a favor y otro en contra.';
  }
  function clearMoves(el) {
    el.removeAttribute('data-osc-moves');
    el.removeAttribute('data-osc-movestone');
    if (el.hasAttribute('data-osc-mtitle')) { el.setAttribute('title', el.getAttribute('data-osc-mtitle')); el.removeAttribute('data-osc-mtitle'); }
  }
  function paintMoves(tr, rec, doneMoves) {
    const el = tr.querySelector('[data-since-open]') || tr.querySelector('td[data-tour="vb-open"]');
    if (!el) return;
    const mt = movesText(rec && rec.moves, rec && rec.limit);
    if (!mt) return;
    doneMoves.add(el);
    if (el.getAttribute('data-osc-moves') !== mt.txt) el.setAttribute('data-osc-moves', mt.txt);
    if (el.getAttribute('data-osc-movestone') !== mt.tone) el.setAttribute('data-osc-movestone', mt.tone);
    if (!el.hasAttribute('data-osc-mtitle')) el.setAttribute('data-osc-mtitle', el.getAttribute('title') || '');
    const own = el.getAttribute('data-osc-mtitle');
    const t = (own ? own.replace(/^Sharp price opened ([\d.]+), now ([\d.]+)$/i, 'Pinnacle abrió a $1, ahora $2.') + '\n' : '') + movesTitle(rec.moves, rec.limit);
    if (el.getAttribute('title') !== t) el.setAttribute('title', t);
  }

  function paint() {
    if (!enabled) {
      document.querySelectorAll('[data-osc-pinn], [data-osc-book]').forEach(clear);
      document.querySelectorAll('[data-osc-moves]').forEach(clearMoves);
      return;
    }
    const doneMoves = new Set();
    const now = Date.now();
    const done = new Set();
    for (const tr of document.querySelectorAll('tr')) {
      const key = rowKey(tr);
      if (!key) continue;
      const rec = fresh.get(key);
      paintMoves(tr, rec, doneMoves);
      const el = anchor(tr);
      if (!el) continue;
      const bl = bookLine(el);
      if (!rec && !bl) continue;
      done.add(el);
      if (bl) { if (el.getAttribute('data-osc-book') !== bl) el.setAttribute('data-osc-book', bl); }
      else el.removeAttribute('data-osc-book');
      if (!rec) {
        ['data-osc-pinn', 'data-osc-pinntone', 'data-osc-pinnfair'].forEach((a) => el.removeAttribute(a));
        const t = bookTitle(el);
        if (t && el.getAttribute('title') !== t) { el.setAttribute('title', t); el.setAttribute('data-osc-title', '1'); }
        continue;
      }
      const age = now - rec.t;
      const tone = age < 60 * 1000 ? 'ok' : age < 5 * 60 * 1000 ? 'mid' : 'old';
      const text = 'Pinnacle: hace ' + ago(age);
      if (el.getAttribute('data-osc-pinn') !== text) el.setAttribute('data-osc-pinn', text);
      if (el.getAttribute('data-osc-pinntone') !== tone) el.setAttribute('data-osc-pinntone', tone);
      // the row's fair against the newest movement's
      const rf = rowFair(tr), odds = rowOdds(tr);
      let extra = '';
      if (rec.fair && rf && Math.abs(rf / rec.fair - 1) > 0.005) {
        const ev = odds ? (odds / rec.fair - 1) * 100 : null;
        extra = 'fair ' + rec.fair.toFixed(3) + (ev != null ? ' → EV ' + (ev >= 0 ? '+' : '') + ev.toFixed(1) + '%' : '');
      }
      if ((el.getAttribute('data-osc-pinnfair') || '') !== extra) {
        if (extra) el.setAttribute('data-osc-pinnfair', extra);
        else el.removeAttribute('data-osc-pinnfair');
      }
      const title = 'Último movimiento de Pinnacle: ' + new Date(rec.t).toLocaleTimeString() +
        (rec.price ? ' · cuota ' + rec.price : '') + (rec.fair ? ' · fair (sin margen) ' + rec.fair.toFixed(3) : '') +
        (rec.how === 'api' ? '. Comprobado hace ' + ago(now - rec.seen) + ' (se vuelve a mirar cada 30 s).'
          : '. Leído en el panel de la apuesta (' + new Date(rec.seen).toLocaleTimeString() + ').') +
        ' Que Pinnacle no se mueva no siempre es que esté desactualizado: un mercado tranquilo puede pasar minutos igual.' +
        (bookTitle(el) ? '\n' + bookTitle(el) : '');
      if (el.getAttribute('title') !== title) { el.setAttribute('title', title); el.setAttribute('data-osc-title', '1'); }
    }
    document.querySelectorAll('[data-osc-pinn], [data-osc-book]').forEach((el) => { if (!done.has(el)) clear(el); });
    document.querySelectorAll('[data-osc-moves]').forEach((el) => { if (!doneMoves.has(el)) clearMoves(el); });
  }

  const style = document.createElement('style');
  style.textContent =
    '[data-osc-pinn]::after{content:attr(data-osc-pinn);display:block;font-size:11px;font-weight:700;white-space:nowrap;margin-top:2px;}' +
    '[data-osc-pinn][data-osc-pinnfair]::after{content:attr(data-osc-pinn) "\\A" attr(data-osc-pinnfair);white-space:pre;}' +
    '[data-osc-pinntone=ok]::after{color:#2ecc71;}' +
    '[data-osc-pinntone=mid]::after{color:#f5a623;}' +
    '[data-osc-pinntone=old]::after{color:#ff4d4d;}' +
    '[data-osc-pinnfair]::after{color:#ff4d4d !important;}' +
    // OddsHub's "updated …" text hidden, the casa's line in its place
    '[data-osc-book]{display:block !important;font-size:0 !important;line-height:0 !important;}' +
    '[data-osc-book]::before{content:attr(data-osc-book);display:block;font-size:12px;line-height:1.35;white-space:nowrap;}' +
    '[data-osc-book]::after{line-height:1.35;}' +
    '[data-osc-moves]::after{content:attr(data-osc-moves);display:block;font-size:11px;font-weight:700;white-space:nowrap;margin-top:2px;}' +
    '[data-osc-movestone=good]::after{color:#2ecc71;}' +
    '[data-osc-movestone=mix]::after{color:#f5a623;}' +
    '[data-osc-movestone=bad]::after{color:#ff4d4d;}';
  (document.head || document.documentElement).appendChild(style);

  // ---------- repeated rows (temporary: OddsHub lists some bets several times) ----------
  // Same match, bet, casa and price: the first row stays, the others are
  // hidden with CSS (nothing is removed from the page). Under the kept row's
  // age, how many are hidden.
  let hideDups = true, enabledAll = true;
  // From attributes and textContent only: it must work on hidden rows too.
  function dupKey(tr) {
    const track = trackOf(tr);
    if (!track) return null;
    const cell = [...tr.cells].find((td) => /\S\s+v\s+\S/.test(td.textContent));
    return track + '|' + (cell ? cell.textContent.replace(/\s+/g, ' ').trim() : '') + '|' + (rowOdds(tr) || '');
  }
  function dedupe() {
    const seen = new Map();
    for (const tr of document.querySelectorAll('tr')) {
      const k = dupKey(tr);
      if (!k) continue;
      const first = seen.get(k);
      const dup = hideDups && enabledAll && !!first;
      if (dup) first.n++;
      else seen.set(k, { tr, n: 0 });
      if (dup !== tr.hasAttribute('data-osc-dup')) {
        if (dup) tr.setAttribute('data-osc-dup', '1');
        else tr.removeAttribute('data-osc-dup');
      }
    }
    for (const { tr, n } of seen.values()) {
      const v = n ? String(n) : null;
      if (tr.getAttribute('data-osc-dupn') !== v) {
        if (v) tr.setAttribute('data-osc-dupn', v);
        else tr.removeAttribute('data-osc-dupn');
      }
    }
  }
  let dupQueued = false;
  new MutationObserver(() => {
    if (dupQueued) return;
    dupQueued = true;
    setTimeout(() => { dupQueued = false; dedupe(); }, 200);
  }).observe(document.documentElement, { childList: true, subtree: true });
  const dupStyle = document.createElement('style');
  dupStyle.textContent = 'tr[data-osc-dup]{display:none !important;}' +
    'tr[data-osc-dupn] td:first-child::after{content:"+" attr(data-osc-dupn) " rep.";display:block;font-size:10px;color:#8a93a3;white-space:nowrap;}';
  (document.head || document.documentElement).appendChild(dupStyle);

  // The panel updates live while open; the timers tick every second.
  let queued = false;
  new MutationObserver(() => {
    if (queued || !selected) return;
    queued = true;
    setTimeout(() => { queued = false; readPanel(); }, 250);
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  setInterval(() => { if (!document.hidden) paint(); }, 1000);

  const apply = (o) => {
    enabledAll = o.enabled !== false;
    enabled = enabledAll && o.pinnFresh !== false;
    hideDups = o.hideDupRows !== false;
    paint();
    dedupe();
  };
  try {
    chrome.storage.sync.get({ enabled: true, pinnFresh: true, hideDupRows: true }, apply);
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area !== 'sync' || !(ch.enabled || ch.pinnFresh || ch.hideDupRows)) return;
      chrome.storage.sync.get({ enabled: true, pinnFresh: true, hideDupRows: true }, apply);
    });
  } catch (e) { /* extension reloaded */ }
})();
