// «📡 Alertas»: the alerts read in Telegram (tgwatch.js → background.js) as
// cards, newest on top, each read in your OddsHub tab (ohlookup.js) and kept
// up to date: your casas with value (more than 7 % EV), one line each, with
// EV, stake and a link to the bet. Each one also goes to the bot as before.
// While this page is open, alerts come here instead of opening tabs.
'use strict';
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const SHOW_EV = 7;              // casas shown: more EV than this (%)
const LIVE_MS = 8000;           // a live match read again every…
const BET_MS = 4000;            // …the one whose bet you opened (its casa's card follows it)
const PRE_MS = 30000;           // …and one not started
const PLACED_MS = 60e3;         // …and one you have bet already (only the bot's message uses it)
const WAIT_VALUE = 120e3;       // a line without value: watched this long for it
const GONE_MS = 5 * 60e3;       // after the channel turns it red
const MAX_CARDS = 40;
const BOT_EVERY = 15e3;
const VALUE_KEEP = 120e3;       // in the feed this long after its value went         // the bot: when something changed, else this often
const PARALLEL = 2;
const SCORE_MS = 45e3;          // a live match's score asked again at most this often (the odds: every read)

let unit = 0, books = MINE.slice(), notMine = NOT_MINE.concat(CLOSED), botCode = '';
const cards = [];               // newest first
let running = 0;
// OddsHub said 429 (too many requests): nobody asks until it may be asked again (ohlookup.js
// says when: `until`). Only our own queue was full (`own`): this card, a little later.
let pauseUntil = 0;
function slowDown(c, r) {
  if (!r.own) pauseUntil = Math.max(pauseUntil, r.until);
  c.warn = c.r ? '' : 'espera';                        // (already read: oldNote says how old its odds are)
  c.retryAt = r.until;
  render(c);
}
// a live match's odds from a while ago, for whatever reason: said in its card, above them
const OLD_MS = 30e3;
const isOld = (c) => !!(c.r && !c.done && c.r.event.status === 'live' && Date.now() - c.readAt > OLD_MS);
const oldNote = (c) => (!(c.old = isOld(c)) ? '' : '<div class="note warn">⏳ Cuotas de hace <span data-at="' + c.readAt + '">' + ago(c.readAt) + '</span>' +
  (Date.now() < pauseUntil ? ': OddsHub pide esperar hasta las ' + hms(pauseUntil) : '') + '</div>');

const n2 = (x) => (+x).toFixed(2).replace('.', ',');
const nl = (x) => String(x).replace('.', ',');
const pctTxt = (e) => (e > 0 ? '+' : e < 0 ? '−' : '') + Math.abs(Math.round(e * 100)) + ' %';
const hhmm = (ms) => new Date(ms).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
const hms = (ms) => new Date(ms).toLocaleTimeString('es-ES');
const ago = (ms) => { const s = Math.max(0, Math.round((Date.now() - ms) / 1000)); return s < 60 ? s + ' s' : s < 3600 ? Math.floor(s / 60) + ' min' : Math.round(s / 3600) + ' h'; };
const sameAlert = (a, b) => { const n = Math.min(a.length, b.length) - 6; return n >= 15 && a.slice(0, n) === b.slice(0, n); };
const ICON = { basketball: '🏀', football: '⚽', tennis: '🎾', 'ice-hockey': '🏒', 'american-football': '🏈', handball: '🤾', volleyball: '🏐' };

// ---- a new alert
function add(text, at, manual, channel) {
  text = String(text || '').trim();
  if (!text) return;
  const core = coreOf(text);
  const old = cards.find((c) => c.from.some((s) => sameAlert(coreOf(s.text), core)));
  if (old) return;
  const parsed = parseAlert(text);
  const c = { id: Math.random().toString(36).slice(2), text, at: at || Date.now(), got: Date.now(), parsed, side: alertSide(text),
    gone: !!parsed.gone, state: 'buscando', next: 0, r: null, pick: null, bot: '', botAt: 0, botSig: '', done: false, isNew: true,
    from: [{ text, channel: channel || '', at: at || Date.now(), gone: !!parsed.gone }],      // the alerts in this card: one per channel
    manual: !!manual };       // sent to the alerts bot by you: answered even without value
  cards.unshift(c);
  while (cards.length > MAX_CARDS) {
    const i = cards.map((x) => x.done).lastIndexOf(true);
    cards.splice(i >= 0 ? i : cards.length - 1, 1);
  }
  renderAll();
  pump();
}

// ---- the same bet from another channel (match, handicap or total, and side; the number may
// differ a little): one card. Two at once (Soft and Medium, or the same channel twice) are the same
// one always, also if you have bet it already; the same channel later on is another alert.
const SAME_MS = 20 * 60e3, ONCE_MS = 3 * 60e3;
const betOf = (c) => (c.r && c.side.market ? [c.r.event.id, c.side.market, c.side.side, /team\s+total/i.test(c.text) ? c.text.match(/[^\n]*team\s+total[^\n(]*/i)[0].trim() : '',
  (c.text.match(/\b(1st|2nd|first|second)\s+half\b|\b(?:1H|2H|HT)\b/i) || [''])[0].toLowerCase()].join('|') : null);
function joined(c) {
  const k = betOf(c), ch = c.from[0].channel;
  const same = k ? cards.filter((x) => x !== c && betOf(x) === k && (Math.abs(c.got - x.got) < ONCE_MS || (!x.placed && !x.from.some((s) => s.channel === ch) && (!x.done || Date.now() - x.last < SAME_MS)))) : [];
  if (!same.length) return false;
  const o = same[same.length - 1];                     // the first that came
  o.from.push(...c.from);
  o.last = Date.now();
  o.gone = o.from.every((s) => s.gone);
  if (c.side.pin != null) o.side = c.side;             // the newest one says where Pinnacle is
  if (c.manual) o.manual = true;
  Object.assign(o, { r: c.r, readAt: c.readAt, rawRows: c.rawRows, until: Math.max(o.until || 0, c.until), done: false, botAt: 0, isNew: !o.placed });
  cards.splice(cards.indexOf(c), 1);
  if (!o.placed) { cards.splice(cards.indexOf(o), 1); cards.unshift(o); }
  settle(o);
  renderAll();
  pushBet(o);
  toBot(o);
  return true;
}
// ---- what you have bet: kept, so later alerts of that match say so (whatever their market), also
// after this page is opened again. Only a reminder: each alert has its own EV, of its moment
const BETS_KEEP = 36 * 3600e3;
let bets = [];                  // { id, k: match and market, match, icon, txt, at, off: no longer listed }
const marketOf = (c) => { const k = betOf(c), a = k && k.split('|'); return a ? [a[0], a[1], ...a.slice(3)].join('|') : null; };
let parts = [];                 // the bets opened from OddsHub and placed at a casa (split.js): of the match too
function betsOf(c) {
  const ev = !c.placed && c.r && c.r.event;
  if (!ev) return [];
  const it = { live: { id: ev.id }, match: ev.home + ' v ' + ev.away };
  return bets.filter((b) => (b.k ? b.k.split('|')[0] === String(ev.id) : b.match === ev.home + ' – ' + ev.away))
    .concat(parts.filter((x) => x.placed && !x.alert && SPLIT.sameMatch(x, it)).map((x) => ({ txt: x.book + (x.bet ? ' · ' + x.bet : '') + ' @' + n2(x.odds) + (x.euros > 0 ? ' · ' + nl(x.euros) + ' €' : '') })));
}
chrome.storage.local.get({ splitParts: [] }, (o) => { parts = o.splitParts; renderAll(); });
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.splitParts) { parts = ch.splitParts.newValue || []; renderAll(); } });
const saveBets = () => chrome.storage.local.set({ alertBets: bets });
const whoOf = (c) => { const s = c.side, ev = c.r && c.r.event; return !s.market ? '' : s.market === 'Totals' ? (s.side === 'a' ? 'Más' : 'Menos') : (ev ? (s.side === 'a' ? ev.home : ev.away) : 'Hándicap ' + (s.side === 'a' ? 1 : 2)); };
function markPlaced(c, txt, x) {
  const old = c.placed && bets.find((b) => b.id === c.placed);
  if (old) Object.assign(old, { txt }, x);
  else {
    const ev = c.r && c.r.event, b = { id: Math.random().toString(36).slice(2), x: betInfo(c), k: marketOf(c), match: (ev ? ev.home : c.parsed.home || '?') + ' – ' + (ev ? ev.away : c.parsed.away || '?'), icon: iconOf(c), txt, at: Date.now(), ...x };
    // marked by hand: at least the alert's pick, as if it was forwarded to the tracker's bot
    // (the bet is recognised when the casa's history is read); with its numbers, the bet too
    if (b.x && !b.ids) {
      b.pickId = 'p' + b.id;
      chrome.runtime.sendMessage({ type: 'saveBet', id: b.pickId, body: { ...betBody(b.x.L, b.x.alert, {}), pick: true } }).catch(() => {});
    }
    bets.unshift(b);
    c.placed = b.id;
  }
  c.bet = null;                                        // no longer read more often than the others
  saveBets();
  renderAll();
}
function unmark(id) {
  const b = bets.find((x) => x.id === id);
  if (b && b.ts) unmarked.add(b.ts);
  if (b && (b.ids || b.pickId)) chrome.runtime.sendMessage({ type: 'dropBets', ids: [...(b.ids || []), b.pickId].filter(Boolean) }).catch(() => {});      // and out of the tracker
  forms.delete(id);
  bets = bets.filter((x) => x.id !== id);
  for (const c of cards) if (c.placed === id) { c.placed = ''; c.next = 0; }
  saveBets();
  renderAll();
}
const unmarked = new Set();     // receipts whose mark you took off: not put back
// the casa's receipt: its bet is marked by itself, with the real odds and stake
function onPlaced(x) {
  if (unmarked.has(x.pendingTs)) return;
  const L = x.live;                                    // (opened from the match's page or from OddsHub: no card of its own)
  const c = cards.find((k) => k.opened && k.opened[x.pendingTs]) || (L && cards.find((k) => k.r && (!(x.alert && x.alert.key) || x.alert.key === L.id + '|' + hash(k.text)) && k.r.event.id === L.id && k.side.market === L.market && k.side.side === L.side && marketOf(k).endsWith('||')));
  const o = (c && c.opened && c.opened[x.pendingTs]) || L, side = c ? c.side : L;
  if (!o || !side) return;
  const kind = side.market === 'Spread' ? 'spread' : 'total';
  const what = x.pick || ((c ? whoOf(c) : L.market === 'Totals' ? (L.side === 'a' ? 'Más' : 'Menos') : L.side === 'a' ? L.home : L.away) + (o.hdp != null ? ' ' + lineOf({ kind, side: side.side, hdp: x.slipHdp != null ? x.slipHdp : o.hdp }) : ''));
  const one = x.name + ' · ' + what + ' @' + n2(x.odds) + ' · ' + nl(x.betEuros) + ' €';
  const same = bets.find((b) => b.ts === x.pendingTs), id = x.alert ? x.betId : null;
  // a second bet from the same link (another receipt) goes next to the first
  const items = { ...(same && same.items), [x.betId || 'x']: one }, txt = Object.values(items).join(' + ');
  const more = { ts: x.pendingTs, items, ...(id ? { ids: [...new Set([...((same && same.ids) || []), id])] } : {}) };
  if (same) { if (same.txt !== txt || (id && !(same.ids || []).includes(id))) { Object.assign(same, more, { txt }); forms.delete(same.id); saveBets(); renderAll(); } return; }
  if (c) { markPlaced(c, txt, more); return; }
  bets.unshift({ ...more, id: Math.random().toString(36).slice(2), k: [L.id, L.market, '', ''].join('|'), match: L.home + ' – ' + L.away, icon: ICON[L.sport] || '📡', txt, at: Date.now() });
  saveBets();
  renderAll();
}
// ---- the tracker: background.js sends it each bet (betLog says how it went); one marked by
// hand is saved with this form (casa, line, odds and stake)
let betLog = [];
const forms = new Map();        // mark id -> { book, line, odds, eur } being written
const alertInfo = (c) => { const s = c.from.find((x) => x.text === c.text) || c.from[0] || {}; return { text: c.text, channel: s.channel || '', at: s.at || c.at }; };
function betInfo(c) {
  const ev = c.r && c.r.event;
  if (!ev || !c.side.market || !c.side.side) return null;
  const ts = c.opened ? Math.max(...Object.keys(c.opened)) : 0, o = ts ? c.opened[ts] : null;
  const b = o || (c.pick && c.pick.best[0]) || (c.rows || []).find((r) => r.market === c.side.market && r.side === c.side.side) || {}, l = (o && o.last) || {};
  return { L: { id: ev.id, home: ev.home, away: ev.away, sport: ev.sport || '', league: ev.league || '', on: ev.status === 'live', market: c.side.market, side: c.side.side },
    alert: alertOf(alertInfo(c), ev), book: o ? o.book : '', hdp: l.hdp != null ? l.hdp : b.hdp != null ? b.hdp : null, odds: l.odds || (o ? o.oh : null), eur: l.eur || null,
    books: [...new Set((c.rawRows || c.rows || []).map((r) => r.book))].slice(0, 30) };
}
const awaySpread = (L) => L.market === 'Spread' && L.side === 'b';      // written as that side's handicap
const CASAS = { betfair: 'Betfair', retabet: 'Retabet', pokerstars: 'PokerStars', winamax: 'Winamax', paf: 'Paf', luckia: 'Luckia', speedybet: 'Speedybet', leovegas: 'LeoVegas', sportium: 'Sportium',
  bet365: 'Bet365', codere: 'Codere', bwin: 'Bwin', betano: 'Betano', '888sport': '888sport', williamhill: 'William Hill' };
function savedNote(b) {
  const L = (b.ids || []).map((id) => betLog.find((e) => e.id === id)).filter(Boolean);
  const bad = L.find((e) => e.state === 'bad'), wait = L.find((e) => e.state === 'wait');
  if (bad) return '<span class="why sv no">❌ No guardada en el tracker: ' + esc(bad.err) + '</span>';
  if (wait) return '<span class="why sv no">⏳ Sin guardar aún en el tracker' + (wait.err ? ': ' + esc(wait.err) : '') + '</span>';
  if (L.length) return '<span class="why sv">✓ En el tracker' + (L[0].tipster ? ' (' + esc(L[0].tipster) + ')' : ', sin tipster') + '</span>';
  if (!b.x || b.ids) return '';
  const f = forms.get(b.id);
  const P = betLog.find((e) => e.id === b.pickId);
  if (!f) return (!P ? '' : P.state === 'ok' ? '<span class="why sv">✓ Pick en el tracker' + (P.tipster ? ' (' + esc(P.tipster) + ')' : ', sin tipster') + '</span>'
    : P.state === 'bad' ? '' : '<span class="why sv no">⏳ Pick sin guardar aún' + (P.err ? ': ' + esc(P.err) : '') + '</span>') + '<button data-save="' + b.id + '">Poner cuota e importe</button>';
  const inp = (k, ph, w) => '<input name="' + k + '" inputmode="decimal" autocomplete="off" placeholder="' + ph + '" aria-label="' + ph + '" size="' + w + '" value="' + esc(f[k]) + '">';
  return '<form class="sv" data-form="' + b.id + '"><select name="book" aria-label="Casa"><option value="">Casa…</option>' + f.books.map((x) => '<option' + (x === f.book ? ' selected' : '') + '>' + esc(x) + '</option>').join('') +
    '</select>' + inp('line', 'Línea', 5) + inp('odds', 'Cuota', 5) + inp('eur', '€', 5) + '<button>Guardar</button>' + (f.err ? '<span class="no">' + esc(f.err) + '</span>' : '') + '</form>';
}
function openForm(b) {
  const x = b.x, v = x.hdp == null ? null : awaySpread(x.L) ? -x.hdp : x.hdp, short = (n) => String(n).replace(/ ES$/, '');
  const mine = [x.book, ...x.books, ...books.map((k) => CASAS[k] || k)].filter(Boolean).map(short);
  forms.set(b.id, { books: mine.filter((n, i) => mine.findIndex((m) => bookKey(m) === bookKey(n)) === i), book: x.book ? short(x.book) : '', line: v == null ? '' : nl(v), odds: x.odds ? nl(Math.round(x.odds * 1000) / 1000) : '', eur: x.eur ? nl(x.eur) : '', err: '' });
  renderAll();
  const i = document.querySelector('[data-form="' + b.id + '"] ' + (x.book ? (x.odds ? '[name=eur]' : '[name=odds]') : '[name=book]'));
  if (i) i.focus();
}
const numOf = (s) => { const t = String(s).replace(/[\s€+]/g, '').replace(/\u2212/g, '-').replace(',', '.'); return /^-?\d+(\.\d+)?$/.test(t) ? +t : NaN; };
function saveForm(b, f) {
  const line = numOf(f.line), odds = numOf(f.odds), eur = numOf(f.eur), L = b.x.L;
  f.err = !f.book ? 'Falta la casa' : Number.isNaN(line) ? 'Falta la línea' : !(odds > 1) ? 'Falta la cuota' : !(eur > 0) ? 'Falta el importe' : '';
  if (document.activeElement) document.activeElement.blur();
  if (f.err) { renderAll(); return; }
  // of a bet opened from here: the number its receipt would have, so that one read later corrects it
  const id = (b.ts || 'm' + b.id) + '#1', hdp = awaySpread(L) ? -line || 0 : line;
  b.ids = [id];
  b.txt = f.book + ' · ' + (L.market === 'Totals' ? (L.side === 'a' ? 'Más' : 'Menos') : L.side === 'a' ? L.home : L.away) + ' ' + lineOf({ kind: L.market === 'Spread' ? 'spread' : 'total', side: L.side, hdp }) + ' @' + n2(odds) + ' · ' + nl(eur) + ' €';
  b.items = { [id]: b.txt };
  chrome.runtime.sendMessage({ type: 'saveBet', id, body: betBody(L, b.x.alert, { hdp, book: f.book, odds, stake: eur, at: b.at }) }).catch(() => {});
  forms.delete(b.id);
  saveBets();
  renderAll();
}
document.addEventListener('input', (e) => { const f = e.target.closest('[data-form]'); if (f && forms.has(f.dataset.form)) forms.get(f.dataset.form)[e.target.name] = e.target.value; });
document.addEventListener('submit', (e) => {
  const f = e.target.closest('[data-form]'), b = f && bets.find((x) => x.id === f.dataset.form);
  if (!f) return;
  e.preventDefault();
  if (b && forms.has(b.id)) saveForm(b, forms.get(b.id));
});
// placed with this page closed: its mark is put here now
function marksFromLog() {
  for (const e of betLog) {
    if (e.state === 'drop' || e.state === 'gone' || Date.now() - e.at > BETS_KEEP || bets.some((b) => (b.ids || []).includes(e.id))) continue;
    const x = e.body, ts = +String(e.id).split('#')[0], L = { ...x.event, market: x.market, side: x.side, hdp: x.hdp };
    if (!(ts > 0) || !(x.stake > 0)) continue;
    onPlaced({ pendingTs: ts, betId: e.id, alert: true, live: L, name: String(x.book).replace(/ ES$/, ''), odds: x.odds, betEuros: x.stake, slipHdp: x.hdp });
  }
}
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.betLog) { betLog = ch.betLog.newValue || []; renderAll(); } });
const betNote = (c) => { const l = betsOf(c); return l.length ? '<span class="ya" title="Solo un recordatorio: esta alerta es otra apuesta">📌 Ya tienes apuesta en este partido: ' + esc(l.slice(0, 3).map((b) => b.txt || 'marcada a mano').join('; ')) + (l.length > 3 ? ' (+' + (l.length - 3) + ')' : '') + '</span>' : ''; };
const channelsOf = (c) => [...new Set(c.from.map((s) => s.channel || 'enviada por ti'))];

// ---- reading it in OddsHub, again and again until it's over
async function refresh(c) {
  running++;
  c.busy = true;
  const first = !c.r;
  const now = Date.now();
  try {
    let r;
    if (!c.r) {
      const p = c.parsed;
      r = await ohLookup({ words: p.words, home: p.home, away: p.away, sport: p.sport, live: p.live }, null, books, notMine);
      if (r.limited) { slowDown(c, r); return; }       // not "not found": asked again later
      if (r.error) {
        c.state = 'notfound'; c.err = r; c.done = true;
        render(c);
        postNotFound(c);
        return;
      }
      c.found = { searched: r.searched, others: r.others, fit: r.fit };
      const kick = Date.parse(r.event.date);
      c.until = r.event.status === 'live' ? now + 20 * 60e3 : Math.min(Math.max(kick, now + 5 * 60e3), now + 90 * 60e3);
      if (c.gone) c.until = Math.min(c.until, now + GONE_MS);
      c.took = now - c.at;
    } else {
      // live: its score too (a search), but not every time; the odds every time (one request)
      const again = c.r.event.status === 'live' && now - (c.scoreAt || 0) >= SCORE_MS ? { q: c.r.event.home } : null;
      if (again) c.scoreAt = now;
      r = await ohLookup(again, c.r.event.id, books, notMine);
      if (r.limited) { slowDown(c, r); return; }
      if (r.error) { c.warn = r.error; render(c); return; }
      if (!again) { r.event.scores = r.event.scores || c.r.event.scores; r.event.clock = r.event.clock || c.r.event.clock; }
      r.searched = c.found.searched; r.others = c.found.others;
    }
    c.warn = '';
    c.r = r;
    c.readAt = Date.now();
    c.rawRows = rowsFor(r);
    if (first) { c.last = c.got; if (joined(c)) return; }
    settle(c);
    render(c);
    pushBet(c);
    toBot(c);
  } catch (e) {
    c.warn = String(e.message || e);
    if (!c.r) { c.state = 'error'; c.done = /OddsHub/.test(c.warn) ? false : c.done; }
    render(c);
  } finally {
    c.busy = false;
    running--;
    const live = c.r && c.r.event.status === 'live';
    // many cards at once: each a little less often (OddsHub limits how much is asked)
    const active = cards.filter((x) => !x.done && !x.placed).length;
    // the one you're betting: more often (its casa's card follows it)
    const every = c.bet && Date.now() - c.bet.ts < 15 * 60e3 ? (live ? BET_MS : LIVE_MS) : c.placed ? PLACED_MS : Math.max(live ? LIVE_MS : PRE_MS, active * 1000);
    c.next = Math.max(c.retryAt || 0, Date.now() + (c.r ? every : 5000));
    c.retryAt = 0;
  }
}

// one reading started at a time (every 0,4 s at most), none while OddsHub is slowing us down
function pump() {
  const now = Date.now();
  if (now < pauseUntil || running >= PARALLEL) return;
  const c = cards.slice().reverse().find((x) => !x.done && !x.busy && x.next <= now);   // oldest first: no card waits for ever
  if (c) refresh(c);
}
setInterval(pump, 400);

// ---- the sound: when an alert with value comes out (again only if it had gone from the feed)
let audio = null, soundOn = true, rangAt = 0;
function ring() {
  if (!soundOn || Date.now() - rangAt < 1500) return;      // several at once: one
  rangAt = Date.now();
  chime();
}
async function chime() {
  try {
    audio = audio || new AudioContext();
    if (audio.state !== 'running') await Promise.race([audio.resume(), new Promise((ok) => setTimeout(ok, 500))]);
    drawSound();
    if (audio.state !== 'running') return;                 // the browser wants a click first: the button says so
    const t = audio.currentTime + 0.02;
    [[880, 0], [1318.5, 0.14], [1760, 0.28]].forEach(([hz, at]) => {
      const o = audio.createOscillator(), g = audio.createGain();
      o.type = 'triangle'; o.frequency.value = hz;
      g.gain.setValueAtTime(0, t + at);
      g.gain.linearRampToValueAtTime(0.35, t + at + 0.01);
      g.gain.exponentialRampToValueAtTime(0.001, t + at + 0.4);
      o.connect(g).connect(audio.destination);
      o.start(t + at); o.stop(t + at + 0.42);
    });
  } catch (e) { /* no sound device */ }
}
function drawSound() {
  $('sound').textContent = !soundOn ? '🔕 Sin sonido' : audio && audio.state !== 'running' ? '🔔 Pulsa para activar el sonido' : '🔔 Sonido';
}
$('sound').addEventListener('click', () => {
  if (!(soundOn && audio && audio.state !== 'running')) soundOn = !soundOn;
  chrome.storage.local.set({ alertSound: soundOn });
  drawSound();
  if (soundOn) chime();                                    // to hear how it sounds
});
chrome.storage.local.get({ alertSound: true }, (o) => { soundOn = o.alertSound !== false; drawSound(); });

// ---- the bet you opened from a card: its price and fair to the casa's card (bookie.js), live
// Pinnacle's fair of each line near the bet's (that market and side), for the casa's card:
// it reads the line in your casa's slip and, if the casa moved it, takes that line's fair
const fairsFor = (c, b) => fairsOf(c.r, b);
// The rows as shown and sent to the bot: OddsHub's, but a casa you opened from here
// counts at the odds its own slip shows (bookie.js's reading) while OddsHub still
// has the old ones; a casa that moved its line and has no value there is left out.
const SLIP_KEEP = 20 * 60e3;
const slipKey = (r) => r.book + '|' + r.market + '|' + r.hdp + '|' + r.side;
function applySlip(c, rows) {
  if (!c.slip) return rows;
  const now = Date.now();
  return keepSlip(rows.flatMap((r) => {
    const k = slipKey(r), s = c.slip[k];
    if (!s) return [r];
    if (now - s.at > SLIP_KEEP || Math.abs(r.odds - s.oh) > 1e-9) { delete c.slip[k]; return [r]; }   // OddsHub has caught up
    const m = slipRow(c.r, r, s);
    return m ? [m] : [];
  }));
}
// «Ya no está»: a casa's price that you have seen is not there any more, while OddsHub still gives
// it. Out of the card (and of the bot's message) until OddsHub gives another price for it, or
// takes it off itself. c.off: slipKey -> the price taken out
const twinOf = (r, x) => bookKey(r.book) === bookKey(x.book) && r.market === x.market && r.hdp === x.hdp && r.side === x.side;   // «Betfair ES», «Betfair Sportsbook»
function dropOff(c, rows) {
  if (!c.off) return rows;
  for (const k of Object.keys(c.off)) if (!rows.some((r) => slipKey(r) === k && Math.abs(r.odds - c.off[k]) < 1e-9)) delete c.off[k];
  return rows.filter((r) => !(slipKey(r) in c.off));
}
function takeOff(c, group) {
  const raw = c.rawRows || [];
  c.off = c.off || {};
  for (const r of group) {
    const o = raw.find((x) => slipKey(x) === (r.from || slipKey(r)));
    if (o) for (const x of raw) if (twinOf(x, o)) c.off[slipKey(x)] = x.odds;
  }
  redo(c);
}
function redo(c) { settle(c); render(c); toBot(c); }
const isOff = (c) => !!c.off && Object.keys(c.off).length > 0;
function settle(c) {
  const was = inFeed(c);
  c.rows = applySlip(c, dropOff(c, c.rawRows || []));
  c.pick = pickRows(c.rows, c.side.market, c.side.side, SHOW_EV);
  if (c.pick.best.length) { c.hadValue = true; c.valueAt = Date.now(); if (!was && !c.gone && !c.placed) ring(); }
  c.state = !c.pick.hasLine && !isOff(c) ? 'sinlinea' : c.pick.best.length ? 'valor'
    : c.hadValue ? 'sinvalor-ya' : Date.now() - c.got < WAIT_VALUE ? 'esperando' : 'sinvalor';
  if (c.state === 'sinlinea' || c.state === 'sinvalor') c.done = true;
  if (Date.now() >= c.until) c.done = true;
}
// the casa's reading of a bet opened from a card: its real odds; no value there → out of the alert (and the bot's message)
function onSlipReading(x) {
  if (x && x.placed && x.betEuros > 0) { onPlaced(x); return; }
  if (!x || x.placed || !(x.odds > 1)) return;
  // (what was in the slip fills «Guardar en el tracker»)
  const c = cards.find((k) => k.opened && k.opened[x.pendingTs]);
  if (!c || !c.r) return;
  const o = c.opened[x.pendingTs];
  o.last = { odds: x.odds, eur: x.betEuros || x.euros || null, hdp: x.slipHdp };
  const sameLine = x.slipHdp == null || Math.abs(x.slipHdp - o.hdp) < 1e-9;
  c.slip = c.slip || {};
  // another line in the slip: that line, with Pinnacle's fair for it
  c.slip[o.key] = sameLine ? { odds: x.odds, oh: o.oh, at: Date.now() } : { odds: x.odds, hdp: x.slipHdp, oh: o.oh, at: Date.now() };
  settle(c);
  render(c);
  toBot(c);
}
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.bookieReading) onSlipReading(ch.bookieReading.newValue); });

function pushBet(c) {
  const b = c.bet;
  if (!b) return;
  const r = (c.rawRows || c.rows || []).find((x) => x.book === b.book && x.market === b.market && x.hdp === b.hdp && x.side === b.side);
  const fair = r && r.win > 0 ? Math.round((1 - (r.push || 0)) / r.win * 1000) / 1000 : null;
  const line = fairsFor(c, b);
  const sig = JSON.stringify([r ? r.odds : 'gone', fair, line && line.fairs]);
  if (sig === b.sig) return;
  b.sig = sig;
  updateBet(b.ts, b.slot, (p) => (r ? { ...p, fair, price: r.odds, line: line || p.line, upd: Date.now(), gone: false } : { ...p, line: line || p.line, gone: true, upd: Date.now() }))
    .then((ok) => { if (!ok && c.bet === b) c.bet = null; });          // another one opened at that casa since
}

// ---- the bot (as the background tabs did): it decides whether to send it
async function toBot(c, extra) {
  if (!botCode || c.botStopped) return;
  const final = !!(extra && extra.final) || c.done;
  const pin = c.r ? pinNow(c.r) : {};
  const sig = JSON.stringify([c.pick && c.pick.best.map((r) => [r.book, r.hdp, r.odds]), c.gone, c.r && c.r.event.scores,
    Object.values(pin).map((l) => l.hdp)]);
  if (!final && sig === c.botSig && Date.now() - c.botAt < BOT_EVERY) return;
  c.botSig = sig; c.botAt = Date.now();
  const [url, token] = botCode.split('#');
  const ev = c.r.event;
  try {
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/alert', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ key: ev.id + '|' + hash(c.text), alert: c.text, event: ev, rows: c.rows, pin, live: ev.status === 'live',
        until: hhmm(c.until), final, gone: c.gone, manual: !!c.manual }),
    });
    if (res.status === 401) throw new Error('el bot no acepta el código (/extension)');
    if (!res.ok) throw new Error('el bot ha respondido ' + res.status);
    const out = await res.json();
    if (out.ok === false) throw new Error(out.error || 'no ha podido');
    c.bot = out.skipped === 'no line' ? 'no mandada: ninguna casa tiene la línea' : out.skipped ? 'no mandada: sin valor en 2 min'
      : out.waiting ? 'bot: esperando valor' : out.stop ? (final ? '✓ en el bot (terminada)' : '⏹ parada desde Telegram') : '✓ en el bot';
    if (out.stop) {
      c.botStopped = true;
      if (!final && !out.skipped) c.done = true;      // «Parar» in Telegram: this one too
    }
  } catch (e) {
    c.bot = '❌ bot: ' + (e.message || e);
  }
  render(c);
}
async function postNotFound(c) {
  if (!botCode) return;
  const [url, token] = botCode.split('#');
  const p = c.parsed;
  try {
    await fetch(url.replace(/\/$/, '') + '/api/ext/alert', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
      body: JSON.stringify({ key: 'nf|' + hash(c.text), alert: c.text, notfound: String(c.err.error || '').slice(0, 200),
        event: { home: p.home, away: p.away, sport: p.sport }, rows: [], live: !!p.live, final: true }),
    });
    c.bot = '❓ avisado en el bot';
  } catch (e) { c.bot = '❌ bot: ' + (e.message || e); }
  render(c);
}

// ---- a bet's link: the casa's own one from OddsHub, fixed like on OddsHub's page
const linkFor = (c, r) => linkOf(r, c.rows, !!c.r && c.r.event.status === 'live');

// a click: the casa's stake reader gets the bet (as when you click it in OddsHub)
function onGo(e) {
  const a = e.target.closest('a.go');
  if (!a) return;
  const c = cards.find((x) => x.id === a.dataset.card);
  const shown = c && c.pick && c.pick.best[+a.dataset.i];
  if (!shown) return;
  // a line the casa moved: opened as OddsHub's (the casa's card reads the new line and its fair)
  const asOh = (s) => (s.from && (c.rawRows || []).find((x) => slipKey(x) === s.from)) || s, r = asOh(shown);
  const p = openBet(r, c.r, a.href, a.dataset.deep === '1', unit, alertInfo(c), c.pick.best.map((s) => ({ r: asOh(s), ...linkFor(c, s) })));
  const ts = p.ts;
  // kept: its price and fair go on to the casa's card as this card is read again
  c.bet = { book: r.book, market: r.market, hdp: r.hdp, side: r.side, ts, slot: betSlot(p) };
  c.opened = c.opened || {};
  c.opened[ts] = { key: slipKey(r), book: r.book, hdp: r.hdp, oh: r.oh != null ? r.oh : r.odds };
  c.bet.sig = JSON.stringify([r.odds, p.fair, p.line && p.line.fairs]);
  c.went = r.book.replace(/ ES$/, '') + ' · ' + whoOf(c) + ' ' + lineOf(r) + ' @' + n2(r.odds);
  // a plain click, in a window of its own (Ctrl, Shift or the wheel: as the browser does)
  const win = goWin && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey;
  if (win) e.preventDefault();
  matchTab(c, ts, r, win ? a.href : '');
}
// «Apostar» opens the casa and the match's page in a new window, or as tabs here
let goWin = true;
const drawGoWin = () => { $('goWin').textContent = goWin ? '🗗 En ventana nueva' : '🗗 En pestañas'; };
$('goWin').addEventListener('click', () => { goWin = !goWin; chrome.storage.local.set({ goWin }); drawGoWin(); });
chrome.storage.local.get({ goWin: true }, (o) => { goWin = o.goWin !== false; drawGoWin(); });
// «Apostar» also opens (in the background) the match's page: each casa's lines, a box for the
// odds you see and another for the line, with the stake — and this bet's slip there too
async function matchTab(c, ts, r, casa) {
  const url = 'buscar.html?auto=1&id=' + encodeURIComponent(c.r.event.id) + '&bet=' +
    encodeURIComponent([ts, slipKey(r), r.hdp, r.oh != null ? r.oh : r.odds].join('~')) + '&q=' + encodeURIComponent(c.text.slice(0, 1500));
  if (casa) {
    try {
      const old = c.win && await chrome.windows.get(c.win).catch(() => null);
      if (old) {                                       // the same match again: in its window
        await chrome.tabs.create({ windowId: c.win, url: casa, active: true });
        if (await chrome.tabs.get(c.tab).catch(() => null)) await chrome.tabs.update(c.tab, { url });
        else c.tab = (await chrome.tabs.create({ windowId: c.win, url, active: false })).id;
        await chrome.windows.update(c.win, { focused: true });
        return;
      }
      const me = await chrome.windows.getCurrent();
      const w = await chrome.windows.create({ url: [casa, chrome.runtime.getURL(url)], focused: true,
        ...(me.state === 'maximized' ? { state: 'maximized' } : { width: me.width, height: me.height }) });
      const tabs = w.tabs || await chrome.tabs.query({ windowId: w.id });
      c.win = w.id;
      c.tab = tabs[1] && tabs[1].id;
      return;
    } catch (e) { chrome.tabs.create({ url: casa }); }   // no window: a tab, as before
  }
  try {
    if (c.tab && await chrome.tabs.get(c.tab).catch(() => null)) { await chrome.tabs.update(c.tab, { url }); return; }
    const me = await chrome.tabs.getCurrent();
    const t = await chrome.tabs.create({ url, active: false, index: me ? me.index + 1 : undefined, windowId: me ? me.windowId : undefined });
    c.tab = t.id;
  } catch (e) { /* the page still works without it */ }
}

// ---- drawing: big and short — the match, what to bet, and each casa with value as a row to bet
// the match, once: its league, its clock, its score and what you have bet on it
function matchHead(g) {
  const c = g.reduce((a, b) => (b.readAt > a.readAt ? b : a)), ev = c.r.event, live = ev.status === 'live';      // the one read last
  const leagueLine = g.flatMap((x) => x.text.split('\n')).find((l) => /[🏀⚽🎾🏒🏈🤾🏐]/u.test(l)) || '';
  const league = leagueLine.replace(/[🔴🟢🟡🏀⚽🎾🏒🏈🤾🏐\uFE0F]/gu, '').split(/\s+(?:⏱|⏰)/)[0].trim() || ev.league || '';
  const icon = g.map(iconOf).find((x) => x !== '📡') || ICON[ev.sport || c.parsed.sport] || '📡';
  const sc = ev.scores && ev.scores.home != null ? ev.scores.home + ':' + ev.scores.away : null;
  return '<div class="top"><span>' + icon + ' ' + esc(league) + '</span><span class="clock">' +
    (live ? '⏱ ' + esc(clockOf(ev) || 'directo') : '⏰ ' + esc(hhmm(Date.parse(ev.date)))) + '</span></div>' +
    '<div class="match">' + esc(ev.home) + ' <span class="sc">' + esc(live && sc ? sc : 'vs') + '</span> ' + esc(ev.away) + '</div>' + betNote(c);
}
// one alert of the match: what to bet, its channels and its buttons
function head(c) {
  const s = c.side, chs = channelsOf(c);
  const pin = s.market && s.pin != null ? (s.market === 'Spread' && s.pin > 0 ? '+' : '') + nl(s.pin) : '';
  return '<div class="top">' + (c.gone ? '<span title="En rojo en el canal">🔴</span>' : '') +
    (s.market ? '<div class="target">' + nameOf(c) + (pin ? ' <span class="pin">Pinnacle <b>' + pin + '</b></span>' : '') + '</div>' : '') +
    (/❌/.test(c.bot || '') ? '<span class="botbad" title="' + esc(c.bot) + '">🤖❌</span>' : '') +
    '<span class="when" data-at="' + c.got + '">' + ago(c.got) + '</span><button data-placed="' + c.id + '" title="La quita de la lista y la deja en «Ya apostadas»">✓ Ya apostada</button><button class="x" data-x="' + c.id + '" title="Quitar">✕</button></div>' +
    (chs.length > 1 ? '<div class="from">📣 ' + chs.length + ' canales: ' + esc(chs.join(' · ')) + '</div>' : '');
}

// «OVER Más puntos», «HÁNDICAP Dubai»: what the alert is on, whatever the casa's line
function nameOf(c) {
  const s = c.side, ev = c.r && c.r.event;
  if (!s.market) return '';
  const n = BETNAME.of({ market: s.market, side: s.side, hdp: null, sport: (ev && ev.sport) || c.parsed.sport, home: (ev ? ev.home : c.parsed.home) || 'Local', away: (ev ? ev.away : c.parsed.away) || 'Visitante' });
  return '<span class="bn ' + n.cls + '">' + n.tag + '</span> ' + esc(n.say);
}
// a casa's row: «Más 155,5», «+2,5» (an alert that doesn't say its side: whose it is too)
const rowName = (c, r) => (r.kind === 'spread' ? (c.side.market ? '' : (r.side === 'a' ? c.r.event.home : c.r.event.away) + ' ') : r.side === 'a' ? 'Más ' : 'Menos ') + lineOf(r);
const lineOf = (r) => (r.kind === 'spread' ? ((r.side === 'a' ? r.hdp : -r.hdp) > 0 ? '+' : '') + nl(r.side === 'a' ? r.hdp : -r.hdp) : nl(r.hdp));
function body(c) {
  if (c.state === 'buscando') return '<div class="note">' + (c.warn ? '⏳ OddsHub va lento, reintento…' : 'Buscando…') + '</div>';
  if (c.state === 'error') return '<div class="note warn">❌ ' + esc(c.warn) + '</div>';
  if (c.state === 'notfound') return '<div class="note warn">❓ No está en OddsHub <button data-diag="' + c.id + '">🔬 Diagnóstico</button></div>';
  let h = oldNote(c);
  const pk = c.pick;
  if (pk && pk.best.length) {
    const live = c.r.event.status === 'live';
    h += joinKambi(pk.best).map((g) => {
      const r = g[0], st = EVM.stake(r, r.odds, live, unit);
      const go = g.map((x) => {
        const l = linkFor(c, x);
        return l.href ? '<a class="go" target="_blank" rel="noopener" href="' + esc(l.href) + '" data-card="' + c.id + '" data-i="' + pk.best.indexOf(x) + '" data-deep="' + (l.deep ? 1 : 0) + '">' +
          (g.length > 1 ? esc(shortBook(x.book)) + (n2(x.odds) !== n2(r.odds) ? ' ' + n2(x.odds) : '') : 'Apostar') + '</a>' : '';
      }).join('');
      return '<div class="bet"><span class="bk">' + esc(g.map((x) => shortBook(x.book)).join(' · ')) + '</span>' +
        '<span class="ln">' + esc(rowName(c, r)) + ' <b>@' + n2(r.odds) + '</b>' + movedTxt(r) + '</span>' +
        '<span class="ev">' + (r.how === 'modelo' ? '≈' : '') + pctTxt(r.ev) + '</span>' +
        '<span class="st">' + (st ? st.eur + ' €' : unit > 0 ? '0 €' : '–') + '</span>' +
        '<span class="gos">' + go + '<button class="off" data-off="' + c.id + '" data-i="' + pk.best.indexOf(r) + '" title="Quita esta cuota de la alerta. Vuelve sola si OddsHub da otra cuota.">Ya no está</button></span></div>';
    }).join('');
  }
  const note = { sinlinea: 'Sin línea en tus casas', esperando: '⏳ Esperando valor…', sinvalor: 'Sin valor', 'sinvalor-ya': 'Ya sin valor' }[c.state];
  if (note) h += '<div class="note">' + note + '</div>';
  if (isOff(c)) {
    const off = joinKambi((c.rawRows || []).filter((r) => slipKey(r) in c.off).filter((r, i, l) => l.findIndex((x) => twinOf(x, r)) === i));
    h += '<div class="note">Quitadas: ' + off.map(([r, ...same]) => esc([r, ...same].map((x) => shortBook(x.book)).join(' · ') + ' ' + rowName(c, r)) + ' @' + n2(r.odds)).join(', ') + ' <button data-on="' + c.id + '">Volver a poner</button></div>';
  }
  if (pk && pk.weak.length && c.state !== 'sinlinea') {
    const weak = joinKambi(pk.weak);
    h += '<details class="weak" data-card="' + c.id + '"' + (c.weakOpen ? ' open' : '') + '><summary>Sin valor (' + weak.length + ')</summary>' + weak.map(([r, ...same]) =>
      '<div><b>' + esc([r, ...same].map((x) => shortBook(x.book)).join(' · ')) + '</b> ' + esc(rowName(c, r)) + ' @' + n2(r.odds) + ' <span class="neg">' + pctTxt(r.ev) + '</span>' +
      (r.was != null ? movedTxt(r) : r.slip ? ' <span class="muted">(cuota de la casa al abrirla; OddsHub decía ' + n2(r.oh) + ')</span>' : '') + '</div>').join('') + '</details>';
  }
  if (c.warn && c.r) h += '<div class="note warn">⚠️ ' + esc(c.warn) + '</div>';
  return h;
}

// a line the casa moved: what OddsHub (the alert) had
function movedTxt(r) {
  return r.was == null ? '' : ' <span class="muted">(línea del boleto; OddsHub: ' + esc(lineOf({ ...r, hdp: r.was })) + ' @' + n2(r.oh) + ')</span>';
}

function foot() { return ''; }

// ---- two parts: the feed (value now, or in the last 2 minutes) and the rest (searching,
// waiting, not found, no line, no value), one short line each
const placeOf = (c) => (c.placed ? 'placed' : inFeed(c) ? 'feed' : 'rest');
const inFeed = (c) => c.state === 'valor' || (c.valueAt && Date.now() - c.valueAt < VALUE_KEEP);
function cls(c) {
  if (c.where === 'rest') return 'mini' + (c.again ? ' again' : '') + (c.state === 'notfound' ? ' notfound' : '') + (c.done && c.state !== 'notfound' ? ' dim' : '');
  return 'card' + (c.state === 'valor' ? ' valor' : ' dim') + (c.gone ? ' gone' : '') + (c.isNew ? ' new' : '');
}
function mini(c) {
  const p = c.parsed, ev = c.r && c.r.event;
  const icon = iconOf(c), what = nameOf(c), note = betNote(c);
  const why = c.state === 'notfound' ? '❓ No está en OddsHub <button data-diag="' + c.id + '">🔬 Diagnóstico</button>'
    : c.state === 'error' ? '❌ ' + esc(c.warn)
    : { buscando: c.warn ? '⏳ OddsHub lento' : '⏳ Buscando', esperando: '⏳ Esperando valor', sinlinea: 'Sin línea en tus casas',
      sinvalor: 'Sin valor', 'sinvalor-ya': 'Ya sin valor' }[c.state] || '';
  return '<span class="ic">' + (c.gone ? '🔴' : '') + icon + '</span><span class="mm">' + esc(ev ? ev.home : p.home || '?') + ' – ' + esc(ev ? ev.away : p.away || '?') + '</span>' +
    (what ? '<span>' + what + '</span>' : '') + chsTag(c) + note +
    '<span class="why">' + why + '</span>' + (c.r ? '<button data-placed="' + c.id + '">✓ Ya apostada</button>' : '') + '<span class="when" data-at="' + c.got + '">' + ago(c.got) + '</span><button class="x" data-x="' + c.id + '" title="Quitar">✕</button>';
}
const chsTag = (c) => { const l = channelsOf(c); return l.length > 1 ? '<span class="why" title="' + esc(l.join(' · ')) + '">📣 ' + l.length + '</span>' : ''; };
const iconOf = (c) => (c.text.match(/[🏀⚽🎾🏒🏈🤾🏐]/u) || [])[0] || '📡';
// a bet you have placed (its card, if it's still here, only says in how many channels it came)
function placedRow(b, again) {
  const c = cards.find((x) => x.placed === b.id);
  return '<article class="mini placed' + (again ? ' again' : '') + '"><span class="ic">' + (c && c.gone ? '🔴' : '') + esc(b.icon || '📡') + '</span><span class="mm">' + esc(b.match) + '</span>' +
    (c ? chsTag(c) : '') +
    '<span class="why">✅ Apostada' + (b.txt ? ': ' + esc(b.txt) : '') + '</span>' + savedNote(b) + '<button data-unmark="' + b.id + '"' + (b.ids ? ' title="La quita también del tracker"' : '') + '>Quitar marca</button>' +
    '<span class="when" data-at="' + b.at + '">' + ago(b.at) + '</span><button class="x" data-xbet="' + b.id + '" title="Quitar de la lista (las alertas de ese partido siguen recordándola)">✕</button></article>';
}
const inner = (c) => (c.where !== 'feed' ? mini(c) : head(c) + body(c));
function render(c) {
  const el = document.getElementById('c-' + c.id);
  if (c.placed && c.where === 'placed' && placeOf(c) === 'placed') return;
  if (!el || c.where !== placeOf(c) || c.key !== matchKey(c)) { renderAll(); return; }
  el.className = cls(c);
  el.innerHTML = inner(c);
  if (c.where !== 'feed') return;
  const box = el.parentElement, g = groupsOf(cards.filter((x) => x.where === 'feed')).find((l) => l.includes(c));
  box.className = grpCls(g);
  box.firstElementChild.innerHTML = matchHead(g);
}
// ---- by match: its alerts together, the match with the newest one first; the ones you have
// already bet on, below them
const matchKey = (c) => (c.r ? 'e' + c.r.event.id : 'n' + [c.parsed.home || c.id, c.parsed.away || ''].join('|').toLowerCase());
function groupsOf(list) {
  const by = new Map();
  for (const c of list) { const k = matchKey(c); if (!by.has(k)) by.set(k, []); by.get(k).push(c); }
  const l = [...by.values()], bet = new Set(l.filter((g) => g.some((c) => betsOf(c).length)));
  return l.filter((g) => !bet.has(g)).concat([...bet]);
}
// (marked before OddsHub had answered: known only by its teams)
function betGroups(list) {
  const id = (b) => (b.k ? b.k.split('|')[0] : (bets.find((x) => x.k && x.match === b.match) || { k: b.match }).k.split('|')[0]), by = new Map();
  for (const b of list) { const k = id(b); if (!by.has(k)) by.set(k, []); by.get(k).push(b); }
  return [...by.values()];
}
const grpCls = (g) => 'grp' + (g.some((c) => c.state === 'valor') ? ' valor' : ' dim') + (g.every((c) => c.gone) ? ' gone' : '');
function renderAll() {
  for (const c of cards) { c.where = placeOf(c); c.key = matchKey(c); }
  const art = (c) => '<article id="c-' + c.id + '" class="' + cls(c) + '">' + inner(c) + '</article>';
  const feed = groupsOf(cards.filter((c) => c.where === 'feed')), placed = bets.filter((b) => !b.off);
  const rest = groupsOf(cards.filter((c) => c.where === 'rest')).flatMap((g) => { g.forEach((c, i) => { c.again = i > 0; }); return g; });
  $('feed').innerHTML = feed.length ? feed.map((g) => '<section class="' + grpCls(g) + '"><div>' + matchHead(g) + '</div>' + g.map(art).join('') + '</section>').join('')
    : '<p class="empty">' + (cards.length ? 'Ninguna alerta con valor ahora mismo.' : 'Aquí saldrán las alertas con valor según lleguen.<br>Deja abiertos Telegram Web (con la carpeta seleccionada) y OddsHub.') + '</p>';
  $('rest').innerHTML = rest.map(art).join('');
  $('restN').textContent = rest.length;
  // (not while you write in one of its forms)
  if (!document.querySelector('#placed input:focus, #placed select:focus')) $('placed').innerHTML = betGroups(placed).map((g) => g.map((b, i) => placedRow(b, i > 0)).join('')).join('');
  $('placedN').textContent = placed.length;
  $('placedBox').hidden = !placed.length;
  for (const c of cards) c.isNew = false;
}
// a card whose 2 minutes with value are over goes down
setInterval(() => {
  if (cards.some((c) => c.where !== placeOf(c))) renderAll();
  for (const c of cards) if (c.where === 'feed' && isOld(c) !== !!c.old) render(c);
}, 1000);

// the not-found diagnostic: what was searched in OddsHub and what came back
function diagText(c) {
  const p = c.parsed, r = c.err || {};
  return ['Alerta no encontrada · extensión ' + chrome.runtime.getManifest().version + ' · ' + new Date(c.got).toLocaleString('es-ES'),
    '--- alerta ---', c.text, '--- leída como ---',
    JSON.stringify({ sport: p.sport, home: p.home, away: p.away, live: p.live, words: p.words, what: p.what }),
    '--- búsquedas en OddsHub ---', JSON.stringify(r.searched || []),
    '--- partidos que devolvió (con lo que encaja, %) ---', ...(r.seen || []).map((e) => JSON.stringify(e)),
    '--- error ---', String(r.error || '')].join('\n');
}

document.addEventListener('click', (e) => {
  const x = e.target.closest('[data-x]');
  if (x) { const i = cards.findIndex((c) => c.id === x.dataset.x); if (i >= 0) { cards[i].done = true; cards.splice(i, 1); renderAll(); } return; }
  const b = e.target.closest('[data-placed]');
  if (b) {
    const c = cards.find((k) => k.id === b.dataset.placed);
    if (!c) return;
    // with the last bet opened from here, if there was one
    const ts = c.went ? Math.max(...Object.keys(c.opened)) : null;
    markPlaced(c, c.went || whoOf(c), ts ? { ts } : {});
    return;
  }
  const f = e.target.closest('[data-off]');
  if (f) {
    const c = cards.find((k) => k.id === f.dataset.off), r = c && c.pick && c.pick.best[+f.dataset.i];
    if (r) takeOff(c, joinKambi(c.pick.best).find((l) => l.includes(r)));
    return;
  }
  const n = e.target.closest('[data-on]');
  if (n) { const c = cards.find((k) => k.id === n.dataset.on); if (c) { c.off = null; redo(c); } return; }
  const g = e.target.closest('[data-save]');
  if (g) { const m = bets.find((k) => k.id === g.dataset.save); if (m) openForm(m); return; }
  const u = e.target.closest('[data-unmark]');
  if (u) { unmark(u.dataset.unmark); return; }
  const h = e.target.closest('[data-xbet]');
  if (h) { hideBets((b) => b.id === h.dataset.xbet); return; }
  const d = e.target.closest('[data-diag]');
  if (d) {
    const c = cards.find((k) => k.id === d.dataset.diag);
    navigator.clipboard.writeText(diagText(c)).then(() => { d.textContent = '✓ Copiado: pégaselo a Claude'; }, () => { d.textContent = 'No se pudo copiar'; });
    return;
  }
  onGo(e);
});
// «Sin valor» opened stays open while the card is redrawn
document.addEventListener('toggle', (e) => {
  const d = e.target;
  if (!d.matches || !d.matches('details.weak')) return;
  const c = cards.find((k) => k.id === d.dataset.card);
  if (c) c.weakOpen = d.open;
}, true);
document.addEventListener('auxclick', (e) => { if (e.button === 1) onGo(e); });
// the other part opened or closed: remembered
$('restBox').addEventListener('toggle', () => { try { localStorage.setItem('restOpen', $('restBox').open ? '1' : ''); } catch (e) { /* none */ } });
try { $('restBox').open = localStorage.getItem('restOpen') === '1'; } catch (e) { /* none */ }
$('addBtn').addEventListener('click', () => { $('paste').classList.toggle('on'); $('pasteText').focus(); });
$('paste').addEventListener('submit', (e) => { e.preventDefault(); add($('pasteText').value, Date.now()); $('pasteText').value = ''; $('paste').classList.remove('on'); });
$('clear').addEventListener('click', () => { for (let i = cards.length - 1; i >= 0; i--) if (cards[i].done || cards[i].placed) cards.splice(i, 1); hideBets(() => true); });
// out of the list; the alerts of that match still say you have bet
function hideBets(which) {
  for (const b of bets) if (which(b)) b.off = true;
  for (let i = cards.length - 1; i >= 0; i--) if (cards[i].placed && bets.some((b) => b.id === cards[i].placed && b.off)) cards.splice(i, 1);
  saveBets();
  renderAll();
}
chrome.storage.local.get({ alertBets: [], betLog: [] }, (o) => { bets = bets.concat(o.alertBets.filter((b) => Date.now() - b.at < BETS_KEEP)); betLog = o.betLog; marksFromLog(); renderAll(); });

// «hace» counts up; the reader's and OddsHub's state on top
setInterval(() => { for (const el of document.querySelectorAll('[data-at]')) el.textContent = ago(+el.dataset.at); }, 1000);
async function state() {
  const { tgWatch } = await chrome.storage.local.get({ tgWatch: false });
  const { tgState: s } = await chrome.storage.session.get({ tgState: null });
  const oh = await chrome.tabs.query({ url: ['https://oddshub.io/*', 'https://*.oddshub.io/*'] });
  const fresh = s && Date.now() - s.at < 50e3;
  const tg = !tgWatch ? '⚪ Telegram (lector apagado)' : !fresh ? '⚪ Telegram cerrado' :
    s.reading ? '🟢 Telegram' : '⚪ Telegram (elige «' + esc(s.folder) + '»)';
  const bg = document.hidden ? ' · ⚠️ pestaña en segundo plano: mejor en su propia ventana' : '';
  $('state').innerHTML = tg + ' · ' + (oh.length ? '🟢 OddsHub' : '⚠️ Abre OddsHub') + ' · ' + (botCode ? '🟢 Bot' : '⚪ Bot sin código') + bg;
}
setInterval(state, 3000);

// ---- alerts you send to the alerts bot (forwarded or pasted): looked up as if read in Telegram
async function inbox() {
  if (!botCode) return;
  const [url, token] = botCode.split('#');
  try {
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/inbox', { method: 'POST', headers: { Authorization: 'Bearer ' + token }, body: '{"for":"alerts"}' });
    if (!res.ok) return;
    const body = await res.json();
    keepPlan(body.stake);
    for (const a of body.alerts || []) {
      if (!a || typeof a.text !== 'string') continue;
      if (a.follow === false) DONDE.run(a.text, books, notMine, botCode);     // another channel: where it is, once
      else add(a.text, +a.at || Date.now(), true);
    }
  } catch (_) {}
}
setInterval(inbox, 4000);
document.addEventListener('visibilitychange', state);

// ---- alerts from the reader (background.js), and red dots
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg) return;
  if (msg.type === 'tgAlertPage') { add(msg.text, msg.at, msg.manual, msg.channel); reply({ ok: true }); return; }
  if (msg.type === 'inboxPing') { reply({ ok: true }); return; }
  if (msg.type === 'dondePage') { DONDE.run(msg.text, books, notMine, botCode); reply({ ok: true }); return; }
  if (msg.type === 'tgGone') {
    const b = String(msg.core || '');
    for (const c of cards) {
      const s = c.from.find((x) => !x.gone && sameAlert(coreOf(x.text), b));
      if (!s) continue;
      s.gone = true;
      if (!c.from.every((x) => x.gone)) continue;      // another channel still has it
      c.gone = true;
      if (c.until) c.until = Math.min(c.until, Date.now() + GONE_MS);
      render(c);
      if (c.r) { c.botAt = 0; toBot(c); }
    }
  }
  if (msg.type === 'alertasPing') reply({ ok: true });
});

chrome.storage.local.get(['ohPlan', 'bookFlags', 'botCode'], (o) => {
  chrome.storage.sync.get({ unitValue: 0 }, (cfg) => {
    const p = o.ohPlan || {};
    unit = p.unitValue > 0 ? p.unitValue : cfg.unitValue || 0;
    const flags = o.bookFlags || {};
    const off = new Set(Object.entries(flags).filter(([, f]) => f && f.active === false).map(([n]) => bookKey(n)));
    const reopened = new Set(Object.entries(flags).filter(([, f]) => f && f.reopen === true).map(([n]) => bookKey(n)));
    books = MINE.filter((b) => !off.has(b)).concat(CLOSED.filter((b) => reopened.has(b)));
    notMine = NOT_MINE.concat([...off], CLOSED.filter((b) => !reopened.has(b)));
    botCode = String(o.botCode || '').includes('#') ? o.botCode : '';
    state();
    const q = new URLSearchParams(location.search).get('q');      // for a test: ?q=<alert>
    if (q) add(q, Date.now());
  });
});
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.botCode) botCode = String(ch.botCode.newValue || '').includes('#') ? ch.botCode.newValue : ''; });
