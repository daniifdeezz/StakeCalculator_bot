// «📡 Alertas»: the alerts read in Telegram (tgwatch.js → background.js) as
// cards, newest on top, each read in your OddsHub tab (ohlookup.js) and kept
// up to date: your casas with value (more than 7 % EV), one line each, with
// EV, stake and a link to the bet. Each one also goes to the bot as before.
// While this page is open, alerts come here instead of opening tabs.
'use strict';
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const SHOW_EV = 7;              // casas shown: more EV than this (%)
const LIVE_MS = 5000;           // a live match read again every…
const BET_MS = 3000;            // …the one whose bet you opened (its casa's card follows it)
const PRE_MS = 15000;           // …and one not started
const WAIT_VALUE = 120e3;       // a line without value: watched this long for it
const GONE_MS = 5 * 60e3;       // after the channel turns it red
const MAX_CARDS = 40;
const BOT_EVERY = 15e3;
const VALUE_KEEP = 120e3;       // in the feed this long after its value went         // the bot: when something changed, else this often
const PARALLEL = 2;
const SCORE_MS = 20e3;          // a live match's score asked again at most this often (the odds: every read)

let unit = 0, books = MINE.slice(), notMine = NOT_MINE.concat(CLOSED), botCode = '';
const cards = [];               // newest first
let running = 0;
// OddsHub said 429 (too many requests): nobody asks until then; each time longer
let pauseUntil = 0, backoff = 10e3;
function slowDown(c) {
  pauseUntil = Date.now() + backoff;
  c.warn = '⏳ OddsHub nos frena (demasiadas peticiones): vuelvo a probar a las ' + hms(pauseUntil);
  c.retryAt = pauseUntil;
  backoff = Math.min(backoff * 2, 120e3);
  render(c);
}

const n2 = (x) => (+x).toFixed(2).replace('.', ',');
const nl = (x) => String(x).replace('.', ',');
const pctTxt = (e) => (e > 0 ? '+' : e < 0 ? '−' : '') + Math.abs(Math.round(e * 100)) + ' %';
const hhmm = (ms) => new Date(ms).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit' });
const hms = (ms) => new Date(ms).toLocaleTimeString('es-ES');
const ago = (ms) => { const s = Math.max(0, Math.round((Date.now() - ms) / 1000)); return s < 60 ? s + ' s' : s < 3600 ? Math.floor(s / 60) + ' min' : Math.round(s / 3600) + ' h'; };
const sameAlert = (a, b) => { const n = Math.min(a.length, b.length) - 6; return n >= 15 && a.slice(0, n) === b.slice(0, n); };
const ICON = { basketball: '🏀', football: '⚽', tennis: '🎾', 'ice-hockey': '🏒', 'american-football': '🏈', handball: '🤾', volleyball: '🏐' };

// ---- a new alert
function add(text, at, manual) {
  text = String(text || '').trim();
  if (!text) return;
  const core = coreOf(text);
  const old = cards.find((c) => sameAlert(coreOf(c.text), core));
  if (old) return;
  const parsed = parseAlert(text);
  const c = { id: Math.random().toString(36).slice(2), text, at: at || Date.now(), got: Date.now(), parsed, side: alertSide(text),
    gone: !!parsed.gone, state: 'buscando', next: 0, r: null, pick: null, bot: '', botAt: 0, botSig: '', done: false, isNew: true,
    manual: !!manual };       // sent to the alerts bot by you: answered even without value
  cards.unshift(c);
  while (cards.length > MAX_CARDS) {
    const i = cards.map((x) => x.done).lastIndexOf(true);
    cards.splice(i >= 0 ? i : cards.length - 1, 1);
  }
  renderAll();
  pump();
}

// ---- reading it in OddsHub, again and again until it's over
async function refresh(c) {
  running++;
  c.busy = true;
  const now = Date.now();
  try {
    let r;
    if (!c.r) {
      const p = c.parsed;
      r = await ohLookup({ words: p.words, home: p.home, away: p.away, sport: p.sport, live: p.live }, null, books, notMine);
      if (r.limited) { slowDown(c); return; }          // not "not found": asked again later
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
      if (r.limited) { slowDown(c); return; }
      if (r.error) { c.warn = r.error; render(c); return; }
      if (!again) { r.event.scores = r.event.scores || c.r.event.scores; r.event.clock = r.event.clock || c.r.event.clock; }
      r.searched = c.found.searched; r.others = c.found.others;
    }
    c.warn = '';
    backoff = 10e3;
    c.r = r;
    c.readAt = Date.now();
    c.rawRows = rowsFor(r);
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
    const active = cards.filter((x) => !x.done).length;
    // the one you're betting: more often (its casa's card follows it)
    const every = c.bet && Date.now() - c.bet.ts < 15 * 60e3 ? (live ? BET_MS : LIVE_MS) : Math.max(live ? LIVE_MS : PRE_MS, active * 1000);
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

// ---- the bet you opened from a card: its price and fair to the casa's card (bookie.js), live
// Pinnacle's fair of each line near the bet's (that market and side), for the casa's card:
// it reads the line in your casa's slip and, if the casa moved it, takes that line's fair
const GOALS = /^(?:football|soccer|ice-hockey|hockey)$/;
function fairsFor(c, b) {
  try {
    const markets = lineMarkets(c.r);
    const ctx = ctxOf(c.r, markets);
    const mk = markets.find(([n]) => n === b.market);
    const kind = EVM.kindOf(b.market);
    if (!mk || !kind) return null;
    const m = modelOf(b.market, kind, mk[1], ctx);
    const goals = GOALS.test(ctx.sport || '');
    const span = goals ? 3 : 15, step = goals ? 0.25 : 0.5;
    const fairs = {};
    for (let h = b.hdp - span; h <= b.hdp + span + 1e-9; h += step) {
      const k = Math.round(h * 4) / 4;
      const pr = EVM.prob(m, b.side, k);
      if (pr && pr.win > 0) fairs[String(k)] = Math.round((1 - (pr.push || 0)) / pr.win * 1000) / 1000;
    }
    return { kind, side: b.side, hdp: b.hdp, goals, fairs };
  } catch (e) { return null; }
}
// The rows as shown and sent to the bot: OddsHub's, but a casa you opened from here
// counts at the odds its own slip shows (bookie.js's reading) while OddsHub still
// has the old ones; a casa that moved its line and has no value there is left out.
const SLIP_KEEP = 20 * 60e3;
const slipKey = (r) => r.book + '|' + r.market + '|' + r.hdp + '|' + r.side;
function applySlip(c, rows) {
  if (!c.slip) return rows;
  const now = Date.now();
  return rows.flatMap((r) => {
    const k = slipKey(r), s = c.slip[k];
    if (!s) return [r];
    if (now - s.at > SLIP_KEEP || Math.abs(r.odds - s.oh) > 1e-9) { delete c.slip[k]; return [r]; }   // OddsHub has caught up
    return s.odds == null ? [] : [{ ...r, odds: s.odds, oh: r.odds, slip: true }];
  });
}
function settle(c) {
  c.rows = applySlip(c, c.rawRows || []);
  c.pick = pickRows(c.rows, c.side.market, c.side.side, SHOW_EV);
  if (c.pick.best.length) { c.hadValue = true; c.valueAt = Date.now(); }
  c.state = !c.pick.hasLine ? 'sinlinea' : c.pick.best.length ? 'valor'
    : c.hadValue ? 'sinvalor-ya' : Date.now() - c.got < WAIT_VALUE ? 'esperando' : 'sinvalor';
  if (c.state === 'sinlinea' || c.state === 'sinvalor') c.done = true;
  if (Date.now() >= c.until) c.done = true;
}
// the casa's reading of a bet opened from a card: its real odds; no value there → out of the alert (and the bot's message)
function onSlipReading(x) {
  if (!x || x.placed || !(x.odds > 1)) return;
  const c = cards.find((k) => k.opened && k.opened[x.pendingTs]);
  if (!c || !c.r) return;
  const o = c.opened[x.pendingTs];
  const sameLine = x.slipHdp == null || Math.abs(x.slipHdp - o.hdp) < 1e-9;
  c.slip = c.slip || {};
  if (sameLine) c.slip[o.key] = { odds: x.odds, oh: o.oh, at: Date.now() };
  else if (!(x.ev * 100 > SHOW_EV)) c.slip[o.key] = { odds: null, oh: o.oh, at: Date.now() };
  else delete c.slip[o.key];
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
  chrome.storage.local.get({ pendingBet: null }, (o) => {
    const p = o.pendingBet;
    if (!p || p.ts !== b.ts) { c.bet = null; return; }          // another bet opened since
    const keep = line || p.line;
    chrome.storage.local.set({ pendingBet: r ? { ...p, fair, price: r.odds, line: keep, upd: Date.now(), gone: false }
      : { ...p, line: keep, gone: true, upd: Date.now() } });
  });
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
function linkFor(c, r) {
  const k = bookKey(r.book);
  let href = r.link || null;
  if (href) {
    let m = href.match(/^https?:\/\/(?:www\.)?leovegas\.com\/[^#]*(?:#event\/(\d+))?/i);
    if (m) href = 'https://www.leovegas.es/apuestas-deportivas' + (m[1] ? '#event/' + m[1] : '');
    m = href.match(/^https?:\/\/(?:www\.)?888sport\.com\/sport\/([^?#]*-e-\d+\/?)/i);
    if (m) href = 'https://www.888sport.es/' + m[1];
    // Retabet: the match's page on madrid.retabet.es (your Retabet), the same path
    m = href.match(/^https?:\/\/(?:apuestas|www)\.retabet\.es\/(.*)$/i);
    if (m) href = 'https://madrid.retabet.es/' + m[1];
    // OddsHub's Retabet link is often just its sports page ("/apuestas"), not the match's
    if (/retabet\.es\/?(?:apuestas\/?)?(?:[?#].*)?$/i.test(href)) href = null;
  }
  // Speedybet: the Kambi event of PAF / LeoVegas (the same numbers)
  if (k === 'speedybet' && !(href && /#event\/\d+/.test(href))) {
    const kambi = (c.rows || []).map((x) => (x.link || '').match(/(?:paf|leovegas|unibet)\.[a-z.]+\/[^#]*#event\/(\d{6,})/i)).find(Boolean);
    if (kambi) href = 'https://www.speedybet.es/betting#event/' + kambi[1];
  }
  return { href: href || HOME[k] || null, deep: !!href };
}
const BOOKIE = [[/retabet/i, 'retabet'], [/pokerstars/i, 'pokerstars'], [/betfair/i, 'betfair'], [/luckia/i, 'luckia'], [/winamax/i, 'winamax'],
  [/(^|\.)(paf|leovegas|speedybet)\.(es|com)$/i, 'kambi'], [/(^|\.)888sport\.(es|com)$/i, 'sport888']];
const GENERIC = new Set('fc sc cf cd ud sd ac as afc bk fk sk nk hk if bc kk hc cb club united real deportivo sporting athletic atletico women ladies basket basketball de del la los el the'.split(' '));
const termOf = (team) => {
  const w = String(team || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').split(/[^A-Za-z0-9]+/).filter((x) => x.length >= 3 && !GENERIC.has(x.toLowerCase()));
  const best = w.find((x) => x.length >= 4) || w[0];
  return best ? (best.length <= 6 ? best : best.slice(0, 5)) : null;
};
const betName = (c, r) => {
  const ev = c.r.event;
  if (r.kind === 'spread') { const h = r.side === 'a' ? r.hdp : -r.hdp; return (r.side === 'a' ? ev.home : ev.away) + ' ' + (h > 0 ? '+' : '') + h; }
  return (r.side === 'a' ? 'Over ' : 'Under ') + r.hdp;
};
// a click: the casa's stake reader gets the bet (as when you click it in OddsHub)
function onGo(e) {
  const a = e.target.closest('a.go');
  if (!a) return;
  const c = cards.find((x) => x.id === a.dataset.card);
  const r = c && c.pick && c.pick.best[+a.dataset.i];
  if (!r) return;
  let host = '';
  try { host = new URL(a.href).host; } catch (err) { /* no link */ }
  const bookie = (BOOKIE.find(([re]) => re.test(host)) || [])[1] || null;
  const ev = c.r.event;
  const fair = r.win > 0 ? (1 - (r.push || 0)) / r.win : null;
  const evId = (a.href.match(/\/(\d{5,})\/?(?:[?#]|$)/) || a.href.match(/-e-(\d{5,})/) || a.href.match(/#event\/(\d{5,})/) || [])[1] || null;
  const terms = a.dataset.deep === '1' ? null : [termOf(ev.home), termOf(ev.away)].filter(Boolean);
  if (terms && terms.length) navigator.clipboard.writeText(terms[0]).catch(() => {});
  const ts = Date.now(), f3 = fair ? Math.round(fair * 1000) / 1000 : null;
  // kept: its price and fair go on to the casa's card as this card is read again
  c.bet = { book: r.book, market: r.market, hdp: r.hdp, side: r.side, ts };
  c.opened = c.opened || {};
  c.opened[ts] = { key: slipKey(r), hdp: r.hdp, oh: r.oh != null ? r.oh : r.odds };
  const line = fairsFor(c, c.bet);
  c.bet.sig = JSON.stringify([r.odds, f3, line && line.fairs]);
  chrome.storage.local.set({ pendingBet: { bookie, fair: f3, price: r.odds, eventId: evId,
    href: a.href, host, bookName: r.book, match: ev.home + ' v ' + ev.away, bet: betName(c, r), searchTerms: terms, ts, line } });
}

// ---- drawing: big and short — the match, what to bet, and each casa with value as a row to bet
function head(c) {
  const p = c.parsed, ev = c.r && c.r.event;
  const icon = (c.text.match(/[🏀⚽🎾🏒🏈🤾🏐]/u) || [])[0] || ICON[(ev && ev.sport) || p.sport] || '📡';
  const leagueLine = c.text.split('\n').find((l) => /[🏀⚽🎾🏒🏈🤾🏐]/u.test(l)) || '';
  const league = leagueLine.replace(/[🔴🟢🟡🏀⚽🎾🏒🏈🤾🏐\uFE0F]/gu, '').split(/\s+(?:⏱|⏰)/)[0].trim() || (ev && ev.league) || '';
  let when = '', match;
  if (ev) {
    const live = ev.status === 'live';
    const sc = ev.scores && ev.scores.home != null ? ev.scores.home + ':' + ev.scores.away : null;
    const clock = clockOf(ev);
    when = live ? '⏱ ' + esc(clock || 'directo') : '⏰ ' + esc(hhmm(Date.parse(ev.date)));
    match = esc(ev.home) + ' <span class="sc">' + esc(live && sc ? sc : 'vs') + '</span> ' + esc(ev.away);
  } else match = esc(p.home || '?') + ' <span class="sc">vs</span> ' + esc(p.away || '?');
  const s = c.side;
  let target = '';
  if (s.market) {
    const who = s.market === 'Totals' ? (s.side === 'a' ? 'Más' : 'Menos')
      : esc((ev ? (s.side === 'a' ? ev.home : ev.away) : (s.side === 'a' ? p.home : p.away)) || '');
    const pin = s.pin != null ? (s.market === 'Spread' && s.pin > 0 ? '+' : '') + nl(s.pin) : '';
    target = '<div class="target">🎯 ' + who + (pin ? ' <span class="pin">Pinnacle <b>' + pin + '</b></span>' : '') + '</div>';
  }
  const botBad = /❌/.test(c.bot || '');
  return '<div class="top"><span>' + (c.gone ? '🔴' : '🟢') + icon + ' ' + esc(league) + '</span>' +
    (when ? '<span class="clock">' + when + '</span>' : '') +
    (botBad ? '<span class="botbad" title="' + esc(c.bot) + '">🤖❌</span>' : '') +
    '<span class="when" data-at="' + c.got + '">' + ago(c.got) + '</span><button class="x" data-x="' + c.id + '" title="Quitar">✕</button></div>' +
    '<div class="match">' + match + '</div>' + target;
}

const lineOf = (r) => (r.kind === 'spread' ? ((r.side === 'a' ? r.hdp : -r.hdp) > 0 ? '+' : '') + nl(r.side === 'a' ? r.hdp : -r.hdp) : nl(r.hdp));
function body(c) {
  if (c.state === 'buscando') return '<div class="note">' + (c.warn ? '⏳ OddsHub va lento, reintento…' : 'Buscando…') + '</div>';
  if (c.state === 'error') return '<div class="note warn">❌ ' + esc(c.warn) + '</div>';
  if (c.state === 'notfound') return '<div class="note warn">❓ No está en OddsHub <button data-diag="' + c.id + '">🔬 Diagnóstico</button></div>';
  let h = '';
  const pk = c.pick;
  if (pk && pk.best.length) {
    const live = c.r.event.status === 'live';
    h += pk.best.map((r, i) => {
      const st = EVM.stake(r, r.odds, live, unit);
      const l = linkFor(c, r);
      return '<div class="bet"><span class="bk">' + esc(r.book.replace(/ ES$/, '')) + '</span>' +
        '<span class="ln">' + esc(lineOf(r)) + ' <b>@' + n2(r.odds) + '</b></span>' +
        '<span class="ev">' + (r.how === 'modelo' ? '≈' : '') + pctTxt(r.ev) + '</span>' +
        '<span class="st">' + (st ? st.eur + ' €' : unit > 0 ? '0 €' : '–') + '</span>' +
        (l.href ? '<a class="go" target="_blank" rel="noopener" href="' + esc(l.href) + '" data-card="' + c.id + '" data-i="' + i + '" data-deep="' + (l.deep ? 1 : 0) + '">Apostar</a>' : '<span></span>') +
        '</div>';
    }).join('');
  }
  const note = { sinlinea: 'Sin línea en tus casas', esperando: '⏳ Esperando valor…', sinvalor: 'Sin valor', 'sinvalor-ya': 'Ya sin valor' }[c.state];
  if (note) h += '<div class="note">' + note + '</div>';
  if (pk && pk.weak.length && c.state !== 'sinlinea') {
    h += '<details class="weak" data-card="' + c.id + '"' + (c.weakOpen ? ' open' : '') + '><summary>Sin valor (' + pk.weak.length + ')</summary>' + pk.weak.map((r) =>
      '<div><b>' + esc(r.book.replace(/ ES$/, '')) + '</b> ' + esc(lineOf(r)) + ' @' + n2(r.odds) + ' <span class="neg">' + pctTxt(r.ev) + '</span>' +
      (r.slip ? ' <span class="muted">(cuota de la casa al abrirla; OddsHub decía ' + n2(r.oh) + ')</span>' : '') + '</div>').join('') + '</details>';
  }
  if (c.warn && c.r) h += '<div class="note warn">⚠️ ' + esc(c.warn) + '</div>';
  return h;
}

function foot() { return ''; }

// ---- two parts: the feed (value now, or in the last 2 minutes) and the rest (searching,
// waiting, not found, no line, no value), one short line each
const inFeed = (c) => c.state === 'valor' || (c.valueAt && Date.now() - c.valueAt < VALUE_KEEP);
function cls(c) {
  if (c.where === 'rest') return 'mini' + (c.state === 'notfound' ? ' notfound' : '') + (c.done && c.state !== 'notfound' ? ' dim' : '');
  return 'card' + (c.state === 'valor' ? ' valor' : ' dim') + (c.gone ? ' gone' : '') + (c.isNew ? ' new' : '');
}
function mini(c) {
  const p = c.parsed, ev = c.r && c.r.event;
  const icon = (c.text.match(/[🏀⚽🎾🏒🏈🤾🏐]/u) || [])[0] || '📡';
  const why = c.state === 'notfound' ? '❓ No está en OddsHub <button data-diag="' + c.id + '">🔬 Diagnóstico</button>'
    : c.state === 'error' ? '❌ ' + esc(c.warn)
    : { buscando: c.warn ? '⏳ OddsHub lento' : '⏳ Buscando', esperando: '⏳ Esperando valor', sinlinea: 'Sin línea en tus casas',
      sinvalor: 'Sin valor', 'sinvalor-ya': 'Ya sin valor' }[c.state] || '';
  return '<span class="ic">' + (c.gone ? '🔴' : '') + icon + '</span><span class="mm">' + esc(ev ? ev.home : p.home || '?') + ' – ' + esc(ev ? ev.away : p.away || '?') + '</span>' +
    '<span class="why">' + why + '</span><span class="when" data-at="' + c.got + '">' + ago(c.got) + '</span><button class="x" data-x="' + c.id + '" title="Quitar">✕</button>';
}
const inner = (c) => (c.where === 'rest' ? mini(c) : head(c) + body(c));
function render(c) {
  const el = document.getElementById('c-' + c.id);
  if (!el || c.where !== (inFeed(c) ? 'feed' : 'rest')) { renderAll(); return; }
  el.className = cls(c);
  el.innerHTML = inner(c);
}
function renderAll() {
  for (const c of cards) c.where = inFeed(c) ? 'feed' : 'rest';
  const art = (c) => '<article id="c-' + c.id + '" class="' + cls(c) + '">' + inner(c) + '</article>';
  const feed = cards.filter((c) => c.where === 'feed'), rest = cards.filter((c) => c.where === 'rest');
  $('feed').innerHTML = feed.length ? feed.map(art).join('')
    : '<p class="empty">' + (cards.length ? 'Ninguna alerta con valor ahora mismo.' : 'Aquí saldrán las alertas con valor según lleguen.<br>Deja abiertos Telegram Web (con la carpeta seleccionada) y OddsHub.') + '</p>';
  $('rest').innerHTML = rest.map(art).join('');
  $('restN').textContent = rest.length;
  for (const c of cards) c.isNew = false;
}
// a card whose 2 minutes with value are over goes down
setInterval(() => { if (cards.some((c) => c.where !== (inFeed(c) ? 'feed' : 'rest'))) renderAll(); }, 1000);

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
$('clear').addEventListener('click', () => { for (let i = cards.length - 1; i >= 0; i--) if (cards[i].done) cards.splice(i, 1); renderAll(); });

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
    const res = await fetch(url.replace(/\/$/, '') + '/api/ext/inbox', { method: 'POST', headers: { Authorization: 'Bearer ' + token } });
    if (!res.ok) return;
    for (const a of (await res.json()).alerts || []) {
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
  if (msg.type === 'tgAlertPage') { add(msg.text, msg.at, msg.manual); reply({ ok: true }); return; }
  if (msg.type === 'inboxPing') { reply({ ok: true }); return; }
  if (msg.type === 'dondePage') { DONDE.run(msg.text, books, notMine, botCode); reply({ ok: true }); return; }
  if (msg.type === 'tgGone') {
    const b = String(msg.core || '');
    for (const c of cards) {
      if (c.gone || !sameAlert(coreOf(c.text), b)) continue;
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
