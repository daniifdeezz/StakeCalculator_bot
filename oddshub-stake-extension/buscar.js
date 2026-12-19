// «Buscar en OddsHub»: a match's lines and odds at your bookmakers and
// Pinnacle, read through the OddsHub tab you have open (ohlookup.js runs in
// it), with the EV of each against Pinnacle (evmath.js) and the stake.
'use strict';
const $ = (id) => document.getElementById(id);
const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
// your bookmakers (Casas y saldos can switch one off; a closed one stays out)
const MINE = ['betfair', 'retabet', 'pokerstars', 'winamax', 'paf', 'luckia', '888sport', 'speedybet'];
const CLOSED = ['leovegas'];
// not yours (yet): left out even when OddsHub's own lists have them
const NOT_MINE = ['betano', 'codere'];
const REFRESH_MS = 15000;

let last = null;        // the last answer
let timer = null;
let unit = 0;
let books = MINE.slice();
let notMine = NOT_MINE.concat(CLOSED);

const fmt = (x, d = 2) => (x == null || isNaN(x) ? '–' : (+x).toFixed(d));
const pct = (x) => (x > 0 ? '+' : '') + (x * 100).toFixed(1) + ' %';
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const sgn = (h) => (h > 0 ? '+' : '') + h;
const ago = (t) => {
  let s = Math.round((Date.now() - Date.parse(t)) / 1000);
  if (isNaN(s)) return '';
  s = Math.max(0, s);                       // OddsHub's clock a second ahead of yours
  return s < 60 ? s + ' s' : s < 600 ? Math.floor(s / 60) + ' min ' + (s % 60) + ' s'
    : s < 3600 ? Math.round(s / 60) + ' min' : Math.round(s / 3600) + ' h';
};

function status(text, err) { $('status').textContent = text; $('status').className = err ? 'err' : ''; }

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

async function lookup(query, eventId) {
  const tab = await oddsHubTab();
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['ohlookup.js'], world: 'MAIN' });
  const [res] = await chrome.scripting.executeScript({
    target: { tabId: tab.id }, world: 'MAIN',
    func: (q, b, id, n) => window.__oscLookup(q, b, id, n), args: [query || { words: [] }, books, eventId || null, notMine],
  });
  const r = res && res.result;
  if (!r) throw new Error('No he podido leer OddsHub: recarga su pestaña y vuelve a probar.');
  if (r.error) throw new Error(r.error);
  return r;
}

let asked = null;       // what was searched (an alert's teams and move, or words)
let busy = false;       // a reading under way: a refresh doesn't start another
async function search(text, eventId) {
  status(eventId ? 'Actualizando…' : 'Buscando…');
  busy = true;
  try {
    if (!eventId) {
      asked = parseAlert(text || '');
      if ($('sport').value) asked.sport = $('sport').value;
    }
    // a refresh of a live match asks its score again (searching its home team)
    const again = eventId && last && last.event.status === 'live' && String(last.event.id) === String(eventId) ? { q: last.event.home } : null;
    const r = await lookup(eventId ? again : { words: asked.words, home: asked.home, away: asked.away, sport: asked.sport, live: asked.live }, eventId);
    if (eventId && last) { r.others = last.others; r.searched = last.searched; r.fit = last.fit; }
    if (following && String(following.id) !== String(r.event.id)) following = null;   // another match now
    last = r;
    render(r);
    document.title = (AUTO ? '📡 ' : '') + r.event.home + ' – ' + r.event.away;
    status('Leído a las ' + new Date(r.at).toLocaleTimeString('es-ES') + ' · ' + r.bookCount + ' casas en OddsHub, ' +
      (Object.keys(r.books).length - (r.books.Pinnacle ? 1 : 0)) + ' tuyas con cuotas.' +
      ((following ? following.gone : asked && asked.gone) ? ' 🔴' : '') +
      (following ? ' ' + await toBot() : ''));
  } catch (e) {
    status('❌ ' + (e.message || e), true);
  } finally {
    busy = false;
  }
}

function lineMarkets(r) {
  const names = new Map();     // market name -> { pin: lines, casas: [{book, lines, at}] }
  for (const [book, markets] of Object.entries(r.books)) {
    for (const m of markets) {
      if (!EVM.kindOf(m.name) || !m.lines.some((l) => l.hdp != null)) continue;
      if (!names.has(m.name)) names.set(m.name, { pin: [], casas: [] });
      const x = names.get(m.name);
      if (bookKey(book) === 'pinnacle') { x.pin = m.lines; x.pinAt = m.at; } else x.casas.push({ book, lines: m.lines, at: m.at });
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
          if (pr) rows.push({ book: c.book, market: name, kind, side, hdp: l.hdp, odds, win: pr.win, lose: pr.lose, push: pr.push, how: pr.how, at: c.at });
        }
      }
    }
  }
  return rows;
}

function render(r) {
  const ev = r.event;
  const live = ev.status === 'live';
  const sc = ev.scores && ev.scores.home != null ? ev.scores.home + ':' + ev.scores.away : '';
  const clock = ev.clock ? (ev.clock.statusDetail || (ev.clock.period ? 'P' + ev.clock.period : '') +
    (ev.clock.minute != null ? ' ' + ev.clock.minute + "'" : '')) : '';
  const when = live ? '<span class="live">● En directo ' + esc(sc) + (clock ? ' · ' + esc(clock) : '') + '</span>'
    : 'Empieza ' + new Date(ev.date).toLocaleString('es-ES', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  let html = '<section class="ev"><h2>' + esc(ev.home) + ' – ' + esc(ev.away) + '</h2><div class="meta">' + esc(ev.league || '') +
    ' · ' + when + '</div>';
  if (asked && asked.home) {
    html += '<div class="meta">Alerta: ' + esc(asked.home + ' – ' + asked.away) + (asked.what ? ' · ' + esc(asked.what) : '') +
      (r.fit != null && r.fit < 85 ? ' · <span class="old">nombres parecidos (' + r.fit + ' %): comprueba que es este</span>' : '') + '</div>';
  }
  const others = (r.others || []).filter((o) => o.id !== ev.id);
  if (others.length) {
    html += '<div class="others">¿No es este? ' + others.map((o) => '<button data-id="' + esc(o.id) + '">' + esc(o.home + ' – ' + o.away) +
      ' <span class="small">' + esc(o.status === 'live' ? 'directo' : new Date(o.date).toLocaleDateString('es-ES')) + '</span></button>').join('') + '</div>';
  }
  html += '</section>';

  const markets = lineMarkets(r);
  const ctx = ctxOf(r, markets);
  if (!markets.length) html += '<section>Ninguna de tus casas tiene líneas (hándicap o totales) de este partido en OddsHub.</section>';
  for (const [name, x] of markets) {
    const kind = EVM.kindOf(name);
    const m = modelOf(name, kind, x, ctx);
    const how = !x.pin.length ? 'Pinnacle no tiene este mercado: sin EV'
      : m.mu != null ? 'justa: Pinnacle sin margen; otras líneas por modelo (±' + m.sd.toFixed(0) + ' pts)'
        : 'justa: Pinnacle sin margen, solo en sus mismas líneas';
    const [ha, hb] = kind === 'spread' ? ['Local', 'Visitante'] : ['Más', 'Menos'];
    html += '<section><h3>' + esc(name) + ' <span class="small">· ' + how + '</span></h3><div class="wrap"><table><tr><th>Casa</th><th>Línea</th><th>' +
      ha + '</th><th>' + hb + '</th><th class="hide-sm">Hace</th></tr>';
    const label = (h) => (kind === 'spread' ? sgn(h) + ' / ' + sgn(-h) : String(h));
    for (const l of x.pin.slice().sort((p, q) => p.hdp - q.hdp)) {
      const p = EVM.noVig(l.a, l.b);
      html += '<tr class="pin"><td class="bk">Pinnacle</td><td>' + esc(label(l.hdp)) + '</td><td>' + fmt(l.a) +
        (p ? ' <span class="small">justa ' + fmt(1 / p) + '</span>' : '') + '</td><td>' + fmt(l.b) +
        (p ? ' <span class="small">justa ' + fmt(1 / (1 - p)) + '</span>' : '') + '</td><td class="hide-sm small" data-at="' + esc(x.pinAt) + '">' + esc(ago(x.pinAt)) + '</td></tr>';
    }
    const rows = [];
    for (const c of x.casas) {
      for (const l of c.lines) {
        if (l.hdp == null) continue;
        const cell = (side, odds) => {
          if (!(odds > 1)) return { html: '–', ev: -9 };
          const pr = EVM.prob(m, side, l.hdp);
          if (!pr) return { html: '<span class="o">' + fmt(odds) + '</span>', ev: -9 };
          const e = EVM.ev(pr, odds);
          const s = EVM.stake(pr, odds, live, unit);
          return { ev: e, hit: !!s && s.eur > 0, html: '<span class="o">' + fmt(odds) + '</span> <span class="' + (e > 0 ? 'pos' : 'neg') + '">' + pct(e) + '</span>' +
            (pr.how === 'modelo' ? '<span class="small"> ~</span>' : '') + (s && s.eur > 0 ? '<span class="st">' + s.eur + ' €' + (s.capped ? ' tope' : '') + '</span>' : '') };
        };
        const a = cell('a', l.a), b = cell('b', l.b);
        rows.push({ best: Math.max(a.ev, b.ev), html: '<tr><td class="bk">' + esc(c.book) + '</td><td>' + esc(label(l.hdp)) + '</td><td' + (a.hit ? ' class="hit"' : '') + '>' + a.html +
          '</td><td' + (b.hit ? ' class="hit"' : '') + '>' + b.html + '</td><td class="hide-sm small" data-at="' + esc(c.at) + '">' + esc(ago(c.at)) + '</td></tr>' });
      }
    }
    rows.sort((p, q) => q.best - p.best);
    html += rows.map((x) => x.html).join('') + '</table></div></section>';
  }
  html += '<p class="small">EV con la justa de Pinnacle; «~» = línea distinta de las de Pinnacle (modelo, aproximado). Stake: Kelly ' +
    (live ? '15 %' : '25 %') + ' sobre 100 u, tope por EV (8–15 %: ' + (live ? '2' : '3') + ' u, 15–30 %: ' + (live ? '3' : '5') + ' u, más de 30 %: ' +
    (live ? '5' : '10') + ' u)' + (unit > 0 ? ', 1 u = ' + unit + ' €.' : '. <span class="old">Sin valor de unidad: ponlo en Configuración para ver el stake.</span>') + '</p>';
  $('out').innerHTML = html;
  for (const td of $('out').querySelectorAll('td[data-at]')) td.classList.toggle('old', Date.now() - Date.parse(td.dataset.at) > 300000);
  $('out').querySelectorAll('.others button').forEach((b) => b.addEventListener('click', () => search('', b.dataset.id)));
}

// the answer as text, for Claude when something looks wrong (no account data in it)
function asText(r) {
  if (!r) return '';
  const lines = ['Buscar en OddsHub · extensión ' + chrome.runtime.getManifest().version + ' · ' + new Date(r.at).toLocaleString('es-ES'),
    'Partido: ' + r.event.home + ' – ' + r.event.away + ' (' + r.event.sport + ', ' + r.event.status + ', ' + (r.event.league || '') + ')',
    'Marcador: ' + JSON.stringify(r.event.scores || null) + ' · reloj: ' + JSON.stringify(r.event.clock || null),
    'Búsquedas: ' + JSON.stringify(r.searched || []), 'Candidatos: ' + JSON.stringify(r.others || []),
    'Casas de: ' + (r.booksFrom || '?') + ' · listas en ajustes: ' + JSON.stringify(r.prefLists || []),
    'Tuyas sin líneas en este partido: ' + (r.missing || []).join(', '), 'Formas: ' + JSON.stringify(r.shape || {}), ''];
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
// an alert without what changes while it's edited (red dot, clock, score, «for 2m»): the same alert
const coreOf = (t) => String(t).replace(/[🔴🟢🟡\uFE0F]/gu, '').replace(/\d{1,3}\s*[:]\s*\d{1,3}/g, '')
    .replace(/⏱\s*(?:Q|P)?\d{0,2}\s*-?/g, '⏱').replace(/(?:\bfor|starts\s+in)\s+(?:\d+\s*[hms]\s*)+/gi, '')
    .replace(/about\s+to\s+start/gi, '').replace(/\s+/g, ' ').trim().replace(/\s*(?:…|\.\.\.)$/, '');
const hash = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) | 0; return (h >>> 0).toString(36); };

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
      body: JSON.stringify({ key: f.key, alert: f.alert, event: last.event, rows: rowsFor(last), live: last.event.status === 'live',
        until: hhmm(f.until), final, gone: !!f.gone }),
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
  for (const td of document.querySelectorAll('td[data-at]')) {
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
    // ?follow=1: found, it goes straight to the bot (the alerts read in Telegram)
    if (q) {
      $('q').value = q;
      search(q).then(() => {
        if (qs.get('follow') === '1' && last && !following) follow();
        else if (AUTO && !last) { notFound($('status').textContent.replace(/^❌\s*/, '')); closeSoon(120e3); }
      });
    } else $('q').focus();
  });
});
