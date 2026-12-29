// Shared by «Buscar en OddsHub» (buscar.js) and «📡 Alertas» (alertas.js):
// your casas, reading an alert, the OddsHub tab, and each casa's line with
// its chances against Pinnacle (evmath.js).
'use strict';
const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
// your bookmakers (Casas y saldos can switch one off; a closed one stays out)
const MINE = ['betfair', 'retabet', 'pokerstars', 'winamax', 'paf', 'luckia', '888sport', 'speedybet', 'sportium'];
const CLOSED = ['leovegas'];
// not yours (yet): left out even when OddsHub's own lists have them
const NOT_MINE = ['betano', 'codere', 'versus'];

// Paf, Speedybet and LeoVegas are the same platform (Kambi) with the same prices: the same bet at
// them is one row, with a button per casa. -> the list as groups, the best of each first
const isKambi = (book) => ['paf', 'speedybet', 'leovegas'].includes(bookKey(book));
const shortBook = (book) => String(book).replace(/ ES$/, '');
function joinKambi(list, rowOf = (x) => x) {
  const out = [];
  for (const x of list) {
    const r = rowOf(x), g = isKambi(r.book) && out.find((q) => {
      const o = rowOf(q[0]);
      return isKambi(o.book) && o.market === r.market && o.side === r.side && Math.abs(o.hdp - r.hdp) < 1e-9;
    });
    if (g) g.push(x); else out.push([x]);
  }
  return out;
}

async function oddsHubTab() {
  const tabs = await chrome.tabs.query({ url: ['https://oddshub.io/*', 'https://*.oddshub.io/*'] });
  if (!tabs.length) throw new Error('Abre OddsHub en una pestaña de este navegador (con tu sesión) y vuelve a buscar.');
  // the one you used last
  return tabs.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0))[0];
}

// An alert pasted whole (BetAlert's text): its sport (the channel's emoji),
// its teams and what moved. Else the words typed.
const SPORTS = [[/🏀/, 'basketball'], [/⚽/, 'football'], [/🎾/, 'tennis'], [/🏒/, 'ice-hockey'], [/🏈/, 'american-football'], [/🤾/, 'handball'], [/🏐/, 'volleyball']];
function parseAlert(text) {
  const out = { sport: null, home: null, away: null, words: [], what: null, live: null };
  for (const [re, slug] of SPORTS) if (re.test(text)) { out.sport = slug; break; }
  // the chat list gives it on one line (after the channel's name): split it again where its parts start
  {
    text = text.replace(/\s+(?=(?:[🔴🟢]?[🏀⚽🎾🏒🏈🤾🏐]|⏱|⏰|Total\s|Home\s|Away\s|Handicap\s|Team\s+total|Pinnacle\s*\(|Δ|starts\s+in|about\s+to\s+start))/gi, '\n');
  }
  const rows = text.split(/\n/).map((r) => r.trim()).filter(Boolean);
  let score = null;
  for (let row of rows) {
    row = row.replace(/[⏰⏱🕐]\s*(?:Q|P)?\d{1,3}\s*(?:[-–·]\s*\d{1,2}:\d{2}|['’])?/g, ' ')
      // "⏰ starts in 1m  Al Duhail vs Al Markhiya": the teams after it
      .replace(/^[⏰🕐]?\s*(?:starts\s+in\s+[\dhms\s]+?(?=\s{2}|\s+\S+\s+vs\b)|about\s+to\s+start)/i, ' ')
      .replace(/[🔴🟢🏀⚽🎾🏒🏈🤾🏐⏰\uFE0F]/gu, ' ').trim();
    if (/^(?:starts\s+in|about\s+to\s+start)/i.test(row)) continue;
    let m = row.match(/^(.+?)\s+(?:vs\.?|v)\s+(.+)$/i);
    let sc = null;
    // "Vellaznimi 22:8 Rahoveci 029": names may carry numbers, the score is the one in between
    if (!m) { m = row.match(/^(.*[^\W\d_].*?)\s+(\d{1,3})\s*[:\-–]\s*(\d{1,3})\s+(.*[^\W\d_].*)$/u); if (m) { sc = [+m[2], +m[3]]; m = [m[0], m[1], m[4]]; } }
    if (m && rows.length > 1) { out.home = m[1].trim(); out.away = m[2].trim(); score = sc; break; }
  }
  const mv = text.match(/((?:home|away|total)\s+(?:spread|total|h[aá]ndicap)?\s*(?:over|under)?)\s*from\s+([-+]?\d+(?:[.,]\d+)?)\s+to\s+([-+]?\d+(?:[.,]\d+)?)/i)
    || text.match(/((?:total\s+)?(?:over|under)|handicap\s*[12]|home|away)[^\n(]*\(([-+]?\d+(?:[.,]\d+)?)\)[^\n]*\n\s*pinnacle\s*\(([-+]?\d+(?:[.,]\d+)?)\)/i);
  if (mv) out.what = mv[1].trim() + ': ' + mv[2] + ' → ' + (/pinnacle/i.test(mv[0]) ? 'Pinnacle ' : '') + mv[3];
  else {   // cut by the chat list before «Pinnacle (…)»
    const c = text.match(/(total\s+(?:over|under)|handicap\s*[12])\s*\(([-+]?\d+(?:[.,]\d+)?)\)/i);
    if (c) out.what = c[1] + ': ' + c[2];
  }
  // live: the clock, or a score that isn't 0:0; "starts in" (with its red dot) or Bet365's "0:0" before kickoff: not
  if (out.home) {
    const before = /starts\s+in|about\s+to\s+start|prelive|prematch/i.test(text);
    out.live = /⏱/.test(text) || (!before && ((score && score[0] + score[1] > 0) || /\blive\b/i.test(text)));
  }
  // the channels turn the alert red when the difference is gone
  out.gone = /🔴/u.test(text);
  if (!out.home) out.words = text.replace(/[^\p{L}\p{N}\s.-]/gu, ' ').split(/\s+/).filter((w) => w.length >= 3);
  return out;
}

// all: also those no casa has now (OddsHub drops a casa's market for a moment)
function lineMarkets(r, all) {
  const names = new Map();     // market name -> { pin: lines, casas: [{book, lines, at}] }
  for (const [book, markets] of Object.entries(r.books)) {
    for (const m of markets) {
      if (!EVM.kindOf(m.name) || !m.lines.some((l) => l.hdp != null)) continue;
      if (!names.has(m.name)) names.set(m.name, { pin: [], casas: [] });
      const x = names.get(m.name);
      if (bookKey(book) === 'pinnacle') { x.pin = m.lines; x.pinAt = m.at; } else x.casas.push({ book, lines: m.lines, at: m.at, link: m.link || null });
    }
  }
  const order = (n) => (n === 'Spread' ? 0 : n === 'Totals' ? 1 : /HT|1st|half/i.test(n) ? 3 : 2);
  return [...names.entries()].filter(([, x]) => all || x.casas.length).sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0]));
}

// What the model needs: the sport, live score and Pinnacle's main total (the
// margin's spread grows with the points in play).
function ctxOf(r, markets) {
  const t = markets.find(([n]) => n === 'Totals');
  const lines = t ? t[1].pin : [];
  const main = lines.filter((l) => l.a > 1 && l.b > 1).sort((x, y) => Math.abs(x.a - x.b) - Math.abs(y.a - y.b))[0];
  const ctx = { sport: r.event.sport, live: r.event.status === 'live', scores: r.event.scores, total: main ? main.hdp : null };
  // football / hockey: the goals left that Pinnacle's totals say, for the handicaps
  if (t) ctx.lam = EVM.model('total', lines, ctx).lam || null;
  return ctx;
}
// a half: half the points (goals: 45 % of them); live, its score isn't the match's: same line only
const modelOf = (name, kind, x, ctx) => {
  if (!/HT|1st|half|mitad/i.test(name)) return EVM.model(kind, x.pin, ctx);
  if (ctx.live && /^(?:football|soccer|ice-hockey|hockey)$/.test(ctx.sport || '')) return EVM.model(kind, x.pin, { ...ctx, sport: '' });
  return EVM.model(kind, x.pin, { ...ctx, total: ctx.total && ctx.total / 2, lam: ctx.lam && ctx.lam * 0.45 });
};

// Pinnacle's main line now (the one with over and under closest), per market, for the
// bot to show next to the alert's: { Totals: { hdp, a, b }, Spread: {…} }
function pinNow(r) {
  const out = {};
  for (const [name, x] of lineMarkets(r)) {
    if (!/^(Totals|Spread)$/.test(name)) continue;
    const main = (x.pin || []).filter((l) => l.hdp != null && l.a > 1 && l.b > 1).sort((p, q) => Math.abs(p.a - p.b) - Math.abs(q.a - q.b))[0];
    if (main) out[name] = { hdp: main.hdp, a: main.a, b: main.b };
  }
  return out;
}

// Every line of your casas with its chances, for the bot (it works out the stake)
function rowsFor(r) {
  const markets = lineMarkets(r);
  const ctx = ctxOf(r, markets);
  const rows = [];
  for (const [name, x] of markets) {
    const kind = EVM.kindOf(name);
    const m = modelOf(name, kind, x, ctx);
    for (const c of x.casas) {
      for (const l of c.lines) {
        if (l.hdp == null) continue;
        for (const [side, odds] of [['a', l.a], ['b', l.b]]) {
          const pr = odds > 1 ? EVM.prob(m, side, l.hdp) : null;
          if (pr) rows.push({ book: c.book, market: name, kind, side, hdp: l.hdp, odds, win: pr.win, lose: pr.lose, push: pr.push, how: pr.how, at: c.at,
            link: l.link || c.link || null });
        }
      }
    }
  }
  return rows;
}

// an alert without what changes while it's edited (red dot, clock, score, «for 2m»): the same alert
const coreOf = (t) => String(t).replace(/[🔴🟢🟡\uFE0F]/gu, '').replace(/\d{1,3}\s*[:]\s*\d{1,3}/g, '')
    .replace(/⏱\s*(?:Q|P)?\d{0,2}\s*-?/g, '⏱').replace(/(?:\bfor|starts\s+in)\s+(?:\d+\s*[hms]\s*)+/gi, '')
    .replace(/about\s+to\s+start/gi, '').replace(/\s+/g, ' ').trim().replace(/\s*(?:…|\.\.\.)$/, '');
const hash = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) | 0; return (h >>> 0).toString(36); };

// OddsHub through its tab (ohlookup.js in it): the raw answer, errors included
async function ohLookup(query, eventId, books, notMine) {
  const tab = await oddsHubTab();
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['ohlookup.js'], world: 'MAIN' });
  const [res] = await chrome.scripting.executeScript({
    target: { tabId: tab.id }, world: 'MAIN',
    func: (q, b, id, n) => window.__oscLookup(q, b, id, n), args: [query || { words: [] }, books, eventId || null, notMine],
  });
  return (res && res.result) || { error: 'No he podido leer OddsHub: recarga su pestaña.' };
}

// OddsHub's clock as the channel's alert shows the period: "1st Quarter" -> "1",
// "End of 2nd Quarter" -> "Fin 2", "Halftime" -> "Descanso"; a football minute as it is
function clockOf(ev) {
  const c = (ev && ev.clock) || {};
  const d = String(c.statusDetail || '').trim();
  const m = d.match(/\b(\d+)(?:st|nd|rd|th)\b/i);
  if (m) return (/^end\b/i.test(d) ? 'Fin ' : '') + m[1];
  if (/half\s*-?\s*time|break|intermission/i.test(d)) return 'Descanso';
  if (/overtime|\bOT\b/i.test(d)) return 'Prórroga';
  return d || (c.period ? String(c.period) : '');
}

// The alert's market and side, as the bot reads it: { market: 'Totals'|'Spread'|null, side: 'a'|'b'|null, pin }
function alertSide(text) {
  const t = String(text || '');
  let market = null, side = null;
  let m = t.match(/total\s*(over|under)\b/i) || t.match(/\b(over|under)\b/i);
  if (m) { market = 'Totals'; side = /over/i.test(m[1]) ? 'a' : 'b'; }
  m = t.match(/handicap\s*([12])\b|\b(home|away)\s+(?:spread|h[aá]ndicap)/i);
  if (m && !market) { market = 'Spread'; side = m[1] === '1' || /home/i.test(m[2] || '') ? 'a' : 'b'; }
  const p = t.match(/pinnacle\s*\(([-+]?\d+(?:[.,]\d+)?)\)/i) || t.match(/from\s+[-+]?\d+(?:[.,]\d+)?\s+to\s+([-+]?\d+(?:[.,]\d+)?)/i);
  const soft = t.match(/\(([-+]?\d+(?:[.,]\d+)?)\)\s*bet365/i) || t.match(/from\s+([-+]?\d+(?:[.,]\d+)?)\s+to/i);
  return { market, side, pin: p ? parseFloat(p[1].replace(',', '.')) : null, soft: soft ? parseFloat(soft[1].replace(',', '.')) : null };
}

// Each casa once: its line of the alert's market and side with most EV over `minEv`
// (%); the same EV (as shown): its main line there (both sides' odds closest).
// -> { hasLine, best: rows sorted by EV, weak: the casa's best line without value }
function pickRows(rows, market, side, minEv) {
  // the alert cut before its market: the full game's handicap or total, never quarters or halves
  const fits = (r) => (market ? r.market === market && r.side === side : r.market === 'Spread' || r.market === 'Totals');
  const pair = new Map();
  for (const r of rows) {
    const k = r.book + '|' + r.market + '|' + r.hdp;
    if (!pair.has(k)) pair.set(k, {});
    pair.get(k)[r.side] = r.odds;
  }
  const gap = (r) => { const p = pair.get(r.book + '|' + r.market + '|' + r.hdp); return Math.abs((p.a || 99) - (p.b || -99)); };
  const evOf = (r) => r.win * r.odds + (r.push || 0) - 1;
  const best = new Map(), weak = new Map();
  let hasLine = false;
  for (const r of rows) {
    if (!fits(r)) continue;
    hasLine = true;
    const e = evOf(r);
    const key = [Math.round(e * 100), -gap(r), e];
    const into = e * 100 > minEv ? best : weak;
    const was = into.get(r.book);
    if (!was || key[0] > was.key[0] || (key[0] === was.key[0] && (key[1] > was.key[1] || (key[1] === was.key[1] && key[2] > was.key[2])))) {
      into.set(r.book, { key, r: { ...r, ev: e } });
    }
  }
  const list = (m) => [...m.values()].map((x) => x.r).sort((a, b) => b.ev - a.ev);
  return { hasLine, best: list(best), weak: list(weak).filter((r) => !best.has(r.book)) };
}

// ---- links to the casa and the bet opened there (shared by «📡 Alertas» and «Buscar en OddsHub»)
const GOALS = /^(?:football|soccer|ice-hockey|hockey)$/;
function fairsOf(r, b) {
  try {
    const markets = lineMarkets(r);
    const ctx = ctxOf(r, markets);
    const mk = markets.find(([n]) => n === b.market);
    const kind = EVM.kindOf(b.market);
    if (!mk || !kind) return null;
    const m = modelOf(b.market, kind, mk[1], ctx);
    const at = +new Date(r.at) || Date.now();
    const goals = GOALS.test(ctx.sport || '');
    const span = goals ? 3 : 15, step = goals ? 0.25 : 0.5;
    const fairs = {};
    for (let h = b.hdp - span; h <= b.hdp + span + 1e-9; h += step) {
      const k = Math.round(h * 4) / 4;
      const pr = EVM.prob(m, b.side, k);
      if (pr && pr.win > 0) fairs[String(k)] = Math.round((1 - (pr.push || 0)) / pr.win * 1000) / 1000;
    }
    return { kind, side: b.side, hdp: b.hdp, goals, fairs, chances: chancesOf(r, b), at };      // (the casa's card starts with them)
  } catch (e) { return null; }
}

// Pinnacle's chances of the bet's side at every line near it, for the casa's card:
// { '181.5': [win, push, exact ? 1 : 0] }
function chancesOf(r, b) {
  const markets = lineMarkets(r, true), ctx = ctxOf(r, markets);
  const mk = markets.find(([n]) => n === b.market), kind = EVM.kindOf(b.market);
  if (!mk || !kind) return {};
  const m = modelOf(b.market, kind, mk[1], ctx);
  const goals = GOALS.test(ctx.sport || ''), span = goals ? 3 : 20, step = goals ? 0.25 : 0.5, out = {};
  for (let h = b.hdp - span; h <= b.hdp + span + 1e-9; h += step) {
    const k = Math.round(h * 4) / 4, pr = EVM.prob(m, b.side, k);
    if (pr && pr.win > 0) out[String(k)] = [+pr.win.toFixed(4), +(pr.push || 0).toFixed(4), pr.how === 'exacta' ? 1 : 0];
  }
  return out;
}

// the match's clock as a person says it
function clockTxt(ev) {
  const d = String(((ev && ev.clock) || {}).statusDetail || '').trim();
  const half = d.match(/\b([12])(?:st|nd)\s+half/i);
  if (half) return half[1] + 'ª parte';
  const c = clockOf(ev);
  if (!/^(Fin )?\d+$/.test(c)) return c;
  return /basketball|american-football/.test(ev.sport || '') ? c.replace(/\d+/, 'Q$&') : /hockey/.test(ev.sport || '') ? c.replace(/\d+/, 'P$&')
    : /football|soccer/.test(ev.sport || '') ? c + '’' : c;
}

// a row at another line (the casa's slip shows 181,5 where OddsHub had 180,5): Pinnacle's chances there
function atLine(ans, r, hdp) {
  try {
    const markets = lineMarkets(ans);
    const ctx = ctxOf(ans, markets);
    const mk = markets.find(([n]) => n === r.market);
    if (!mk) return null;
    const pr = EVM.prob(modelOf(r.market, r.kind, mk[1], ctx), r.side, hdp);
    return pr && pr.win > 0 ? { ...r, hdp, win: pr.win, lose: pr.lose, push: pr.push, how: pr.how } : null;
  } catch (e) { return null; }
}
const rowKeyOf = (r) => r.book + '|' + r.market + '|' + r.hdp + '|' + r.side;
// a row as the casa's slip has it ({ odds, hdp? }): its odds, and its line if the casa moved it
// (was = OddsHub's line, from = that row's key); null = not there
function slipRow(ans, r, s) {
  if (s.odds == null) return null;
  if (s.hdp == null || Math.abs(s.hdp - r.hdp) < 1e-9) return { ...r, odds: s.odds, oh: r.odds, slip: true };
  const m = atLine(ans, r, s.hdp);
  return m ? { ...m, odds: s.odds, oh: r.odds, slip: true, was: r.hdp, from: rowKeyOf(r) } : null;
}
// a moved row and OddsHub's own row at that line: the slip's wins
function keepSlip(rows) {
  const moved = new Set(rows.filter((r) => r.was != null).map(rowKeyOf));
  return rows.filter((r) => r.was != null || !moved.has(rowKeyOf(r)));
}

const isHome = (u) => { try { return new URL(u).pathname.replace(/\/+$/, '') === ''; } catch (e) { return true; } };
// PokerStars, a match in play: OddsHub's link opens only with «en-directo» in it
const liveLink = (href) => String(href).replace(/(pokerstars\.es\/apuestas-deportivas\/)(?=eventos-deportivos\/)/i, '$1en-directo/');
function linkOf(r, rows, live) {
  const k = bookKey(r.book);
  // «888Sport ES» / «Betfair ES» come with the casa's home page: the match is in «888Sport» / «Betfair Sportsbook»
  const twin = { '888Sport ES': '888Sport', 'Betfair ES': 'Betfair Sportsbook' }[r.book];
  const tw = twin && (!r.link || isHome(r.link)) && (rows || []).find((x) => x.book === twin && x.link && !isHome(x.link));
  let href = (r.link && !(twin && isHome(r.link)) ? r.link : null) || (tw ? tw.link : null) || r.link || null;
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
    // Sportium: a match has its number («/apuestas/inplay/events/20032103»); without it, only its sports page
    if (k === 'sportium' && !/\d{5,}/.test(href)) href = null;
  }
  if (href && live && k === 'pokerstars') href = liveLink(href);
  // Speedybet: the Kambi event of PAF / LeoVegas (the same numbers)
  if (k === 'speedybet' && !(href && /#event\/\d+/.test(href))) {
    const kambi = (rows || []).map((x) => (x.link || '').match(/(?:paf|leovegas|unibet)\.[a-z.]+\/[^#]*#event\/(\d{6,})/i)).find(Boolean);
    if (kambi) href = 'https://www.speedybet.es/betting#event/' + kambi[1];
  }
  return { href: href || HOME[k] || null, deep: !!href && !isHome(href) };
}
const BOOKIE = [[/retabet/i, 'retabet'], [/pokerstars/i, 'pokerstars'], [/betfair/i, 'betfair'], [/luckia/i, 'luckia'], [/winamax/i, 'winamax'],
  [/(^|\.)(paf|leovegas|speedybet)\.(es|com)$/i, 'kambi'], [/(^|\.)888sport\.(es|com)$/i, 'sport888'], [/(^|\.)sportium\.es$/i, 'sportium']];
const GENERIC = new Set('fc sc cf cd ud sd ac as afc bk fk sk nk hk if bc kk hc cb club united real deportivo sporting athletic atletico women ladies basket basketball de del la los el the'.split(' '));
const termOf = (team) => {
  const w = String(team || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').split(/[^A-Za-z0-9]+/).filter((x) => x.length >= 3 && !GENERIC.has(x.toLowerCase()));
  const best = w.find((x) => x.length >= 4) || w[0];
  return best ? (best.length <= 6 ? best : best.slice(0, 5)) : null;
};
const betLabel = (r, ev) => {
  if (r.kind === 'spread') { const h = r.side === 'a' ? r.hdp : -r.hdp; return (r.side === 'a' ? ev.home : ev.away) + ' ' + (h > 0 ? '+' : '') + h; }
  return (r.side === 'a' ? 'Over ' : 'Under ') + r.hdp;
};

// A bet opened from one of the extension's pages: the casa's stake reader (bookie.js) gets
// it as when you click it in OddsHub. r: the row (rowsFor), ans: the OddsHub answer,
// href/deep: linkOf's. -> the pendingBet written (its ts identifies the casa's readings)
// alert: { text, channel } it came from: placed, the bet goes to the tracker with its tipster (background.js)
// others: [{ r, href, deep }], the same bet at your other casas
function openBet(r, ans, href, deep, unit, alert, others = []) {
  const ts = Date.now(), p = { ...slipFor(r, ans, href, deep, unit, alert), ts, group: ts };
  p.mates = others.filter((x) => x.href && x.r.book !== r.book).map((x) => slipFor(x.r, ans, x.href, x.deep, unit, alert));
  if (p.searchTerms && p.searchTerms.length) navigator.clipboard.writeText(p.searchTerms[0]).catch(() => {});
  chrome.storage.local.set({ pendingBet: p });
  return p;
}
function slipFor(r, ans, href, deep, unit, alert) {
  let host = '';
  try { host = new URL(href).host; } catch (err) { /* no link */ }
  const bookie = (BOOKIE.find(([re]) => re.test(host)) || [])[1] || null;
  const ev = ans.event;
  const fair = r.win > 0 ? (1 - (r.push || 0)) / r.win : null;
  const evId = (href.match(/\/(\d{5,})\/?(?:[?#]|$)/) || href.match(/-e-(\d{5,})/) || href.match(/#event\/(\d{5,})/)
    || (bookie === 'betfair' ? href.match(/\/e-(\d{5,})(?!\d)/) || href.match(/[?&#]event_?id=(\d{5,})/i) || href.match(/(\d{7,})(?!.*\d{7})/) : null) || [])[1] || null;
  const terms = deep ? null : [termOf(ev.home), termOf(ev.away)].filter(Boolean);
  const f3 = fair ? Math.round(fair * 1000) / 1000 : null;
  const line = fairsOf(ans, { book: r.book, market: r.market, hdp: r.hdp, side: r.side });
  return { bookie, live: { id: ev.id, home: ev.home, away: ev.away, sport: ev.sport || '', on: ev.status === 'live', market: r.market, side: r.side, hdp: r.hdp,
    scores: ev.scores || null, clock: clockTxt(ev), league: ev.league || '' }, alert: alertOf(alert, ev), fair: f3, price: r.oh != null ? r.oh : r.odds, eventId: evId,
    href, host, bookName: r.book, match: ev.home + ' v ' + ev.away, bet: betLabel(r, ev), searchTerms: terms, line,
    // the page's stake rule (the line alerts' one): the casa's card uses it, not OddsHub's plan
    rule: EVM.rule(ev.status === 'live', unit, r.push || 0) };
}

const alertOf = (a, ev) => ({ text: String((a && a.text) || '').slice(0, 1500), channel: (a && a.channel) || '', at: (a && a.at) || 0, key: a && a.text ? ev.id + '|' + hash(a.text) : '' });
// a placed bet as the tracker takes it (/api/ext/bet)
const betBody = (L, alert, x) => ({ event: { id: L.id, home: L.home, away: L.away, sport: L.sport || '', league: L.league || '' }, live: !!L.on, market: L.market, side: L.side,
  hdp: x.hdp, book: x.book, odds: x.odds, stake: x.stake, at: x.at || Date.now(), alert: (alert && alert.text) || '', channel: (alert && alert.channel) || '', alert_at: (alert && alert.at) || null, key: (alert && alert.key) || '' });
// the stake plan of the bot, sent with its inbox: kept for every page
function keepPlan(p) {
  if (!p) return;
  EVM.setPlan(p);
  chrome.storage.local.get('stakePlan', (o) => { if (JSON.stringify(o.stakePlan) !== JSON.stringify(p)) chrome.storage.local.set({ stakePlan: p }); });
}
chrome.storage.local.get('stakePlan', (o) => EVM.setPlan(o.stakePlan));
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.stakePlan) EVM.setPlan(ch.stakePlan.newValue); });

// where a casa keeps its bet (bookie.js: slotOf); and that bet updated, be it the last one opened or not
const betSlot = (p) => { const s = p.bookie && p.bookie !== 'kambi' ? p.bookie : String(p.host || '').toLowerCase().split('.').slice(-2)[0]; return s ? 'bet:' + s : null; };
async function updateBet(ts, slot, change) {
  const o = await chrome.storage.local.get(['pendingBet', slot]), k = ['pendingBet', slot].find((x) => o[x] && o[x].ts === ts);
  if (!k) return false;
  await chrome.storage.local.set({ [k]: change(o[k]) });
  return true;
}

// the casa's site when OddsHub gives no link to the bet itself
const HOME = { betfair: 'https://www.betfair.es/sport/', retabet: 'https://madrid.retabet.es/', pokerstars: 'https://www.pokerstars.es/sports/',
  winamax: 'https://www.winamax.es/apuestas-deportivas', paf: 'https://www.paf.es/apuestas', luckia: 'https://www.luckia.es/apuestas/',
  '888sport': 'https://www.888sport.es/', speedybet: 'https://www.speedybet.es/betting', leovegas: 'https://www.leovegas.es/apuestas',
  sportium: 'https://www.sportium.es/apuestas' };
