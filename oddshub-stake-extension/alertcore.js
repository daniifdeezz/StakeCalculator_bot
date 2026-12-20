// Shared by «Buscar en OddsHub» (buscar.js) and «📡 Alertas» (alertas.js):
// your casas, reading an alert, the OddsHub tab, and each casa's line with
// its chances against Pinnacle (evmath.js).
'use strict';
const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
// your bookmakers (Casas y saldos can switch one off; a closed one stays out)
const MINE = ['betfair', 'retabet', 'pokerstars', 'winamax', 'paf', 'luckia', '888sport', 'speedybet'];
const CLOSED = ['leovegas'];
// not yours (yet): left out even when OddsHub's own lists have them
const NOT_MINE = ['betano', 'codere'];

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

function lineMarkets(r) {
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
  return [...names.entries()].filter(([, x]) => x.casas.length).sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0]));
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

// the casa's site when OddsHub gives no link to the bet itself
const HOME = { betfair: 'https://www.betfair.es/sport/', retabet: 'https://madrid.retabet.es/', pokerstars: 'https://www.pokerstars.es/sports/',
  winamax: 'https://www.winamax.es/apuestas-deportivas', paf: 'https://www.paf.es/betting', luckia: 'https://www.luckia.es/apuestas/',
  '888sport': 'https://www.888sport.es/', speedybet: 'https://www.speedybet.es/betting', leovegas: 'https://www.leovegas.es/apuestas' };
