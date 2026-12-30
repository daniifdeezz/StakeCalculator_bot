// «Buscar en OddsHub» (buscar.html): runs in OddsHub's own page (world MAIN),
// injected only when you search, and asks the site what its own search and
// match window ask, nothing else:
//   /api/events?query=…            the match (live, then the rest), by each
//                                  team's name when they come from an alert
//   /api/odds/<id>                 every bookmaker's lines and odds of it
//   /api/dashboard/prefs           your preferred bookmakers (once)
// With the page's own headers (pinnhook.js keeps them) and its cookies, as the
// page does. Only reads; at most eight searches (it stops at the first good
// match, usually one or two), then one request a refresh.
(() => {
  'use strict';
  if (window.__oscLookupV === 16) return;      // a newer extension: its own version replaces the old one
  window.__oscLookupV = 16;
  const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim();
  const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
  // ---- every request of every page of the extension goes through here (this runs in your one
  // OddsHub tab), so together they stay under what OddsHub allows: one at a time, spaced, at
  // most BUDGET a minute; the same answer shared for a few seconds (several cards or tabs on one
  // match ask once); after a 429, nobody asks until OddsHub's wait is over (each time longer).
  // The bet you have open at a casa (`prio`, its card asks every 2 s) goes first, but leaves
  // OTHERS a minute for the alerts if they are waiting. From EVEN in the last minute on, what is
  // left of the budget is spread until the oldest one expires: never a burst and then nothing.
  const GAP = 700, BUDGET = 40, OTHERS = 12, EVEN = 16, MAX_WAIT = 20e3;
  const TTL = (url) => (/^\/api\/odds\//.test(url) ? 4e3 : /status=live/.test(url) ? 10e3 : 20e3);
  const net = window.__oscNet15 = window.__oscNet15 || { queue: [], on: false, sent: [], pause: (window.__oscNet || {}).pause || 0, backoff: 15e3, cache: new Map(), inflight: new Map() };
  // pinnhook.js (the terminal's Pinnacle history) counts what it asks here too (`page`)
  // «→ 429»: ask again at `until`. `own`: our own queue is full, OddsHub hasn't complained
  const limitedErr = (url, own) => Object.assign(new Error(url.split('?')[0] + ' → 429'), { own: !!own, until: own ? Date.now() + 5e3 : net.pause });
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function ask(url) {
    const r = await fetch(url, { credentials: 'include', cache: 'no-store', headers: window.__oscApiHdrs || undefined });   // always fresh, never the browser's copy
    if (r.status === 429) {                                         // OddsHub says too many requests
      const after = parseFloat(r.headers.get('retry-after')) * 1000;
      net.pause = Date.now() + Math.max(after > 0 ? after : 0, net.backoff);
      net.backoff = Math.min(net.backoff * 2, 120e3);
      throw limitedErr(url);
    }
    if (!r.ok) throw new Error(url.split('?')[0] + ' → ' + r.status);
    net.backoff = 15e3;
    const data = await r.json();
    net.cache.set(url, { at: Date.now(), data });
    if (net.cache.size > 200) net.cache.delete(net.cache.keys().next().value);
    return data;
  }
  async function work() {
    if (net.on) return;
    net.on = true;
    try {
      while (net.queue.length) {
        const t = Date.now();
        net.sent = net.sent.filter((x) => t - x.at < 60e3);
        if (t < net.pause) { for (const q of net.queue.splice(0)) q.no(limitedErr(q.url)); break; }   // OddsHub asked us to wait: nobody asks
        const others = net.sent.filter((x) => !x.prio && !x.page), taken = net.sent.length - others.length;
        const rest = net.queue.find((q) => !q.prio), first = net.queue.find((q) => q.prio);
        // their turn: the budget's rest is theirs, or (busy) none of the last three was
        const turn = taken >= BUDGET - OTHERS || (net.sent.length >= EVEN && !net.sent.slice(-3).some((x) => !x.prio && !x.page));
        const job = first && !(rest && others.length < OTHERS && turn) ? first : rest || first;
        const n = net.sent.length, left = n ? net.sent[0].at + 60e3 - t : 0;
        const even = n < EVEN ? GAP : Math.max(GAP, left / Math.max(1, BUDGET - n + 1));
        const gap = !job.prio ? even : rest ? Math.min(even, 60e3 / BUDGET) : GAP;      // (the open bet, at once when nobody else waits)
        const wait = Math.max(0, (n ? net.sent[n - 1].at : 0) + gap - t, n >= BUDGET ? left : 0);
        if (t - job.at + wait > MAX_WAIT) { net.queue.splice(net.queue.indexOf(job), 1); job.no(limitedErr(job.url, true)); continue; }   // too long a queue: the page tries later
        if (wait) { await sleep(Math.min(wait, 500)); continue; }    // (looked at again: the open bet may have come in)
        net.queue.splice(net.queue.indexOf(job), 1);
        net.sent.push({ at: Date.now(), prio: job.prio });
        await ask(job.url).then(job.ok, job.no);
      }
    } finally { net.on = false; }
  }
  // opt: { prio, maxAge } — how old an answer already here may be (ms)
  const get = (url, opt = {}) => {
    const now = Date.now();
    const hit = net.cache.get(url);
    if (hit && now - hit.at < (opt.maxAge || TTL(url))) return Promise.resolve(hit.data);
    if (now < net.pause) return Promise.reject(limitedErr(url));
    const was = net.inflight.get(url);
    if (was) { const q = opt.prio && net.queue.find((x) => x.url === url); if (q) q.prio = true; return was; }
    const p = new Promise((ok, no) => net.queue.push({ url, ok, no, at: now, prio: !!opt.prio }));
    net.inflight.set(url, p);
    p.finally(() => net.inflight.delete(url)).catch(() => {});
    work();
    return p;
  };
  window.__oscNetState = () => ({ pause: net.pause, perMin: net.sent.filter((x) => Date.now() - x.at < 60e3).length });
  // Names differ between the alert and OddsHub ("Debrecen" / "Debreceni EAC",
  // "Kormend" / "BC Körmend"): letters-pairs likeness, club words left out.
  const GENERIC = new Set(['fc', 'cf', 'bc', 'kk', 'bk', 'sc', 'ac', 'cd', 'ud', 'sd', 'club', 'de', 'the', 'w', 'women', 'u21', 'u23', 'u19', 'basket', 'basketball']);
  const core = (s) => norm(s).split(' ').filter((t) => t && !GENERIC.has(t));
  const pairs = (s) => { const p = []; for (let i = 0; i < s.length - 1; i++) p.push(s.slice(i, i + 2)); return p; };
  const dice = (a, b) => {
    if (!a || !b) return 0;
    if (a === b) return 1;
    if (a.length >= 4 && b.length >= 4 && (a.startsWith(b) || b.startsWith(a))) return 0.9;
    const x = pairs(a), y = pairs(b);
    let n = 0; const left = y.slice();
    for (const p of x) { const i = left.indexOf(p); if (i >= 0) { n++; left.splice(i, 1); } }
    return (2 * n) / (x.length + y.length || 1);
  };
  // a name against a team: its words, each to the best word of the team
  const nameSim = (name, team) => {
    const a = core(name), b = core(team);
    if (!a.length || !b.length) return 0;
    const best = a.map((w) => Math.max(...b.map((t) => dice(w, t))));
    return Math.max(dice(a.join(''), b.join('')), best.reduce((s, x) => s + x, 0) / best.length);
  };
  // each of the alert's teams shares a clear word with its side of the event
  // ("Gernika Bizkaia" / "Gernika Kesb"): enough to stop searching
  const clear = (name, team) => core(name).some((w) => w.length >= 4 && core(team).some((t) => dice(w, t) >= 0.9));
  const strong = (ev, req) => !!(req.home && req.away && clear(req.home, ev.home) && clear(req.away, ev.away));
  const fit = (ev, req) => {
    if (req.home && req.away) {
      const st = (nameSim(req.home, ev.home) + nameSim(req.away, ev.away)) / 2;
      const sw = (nameSim(req.home, ev.away) + nameSim(req.away, ev.home)) / 2 * 0.9;
      return Math.max(st, sw);
    }
    const teams = core(ev.home + ' ' + ev.away);
    const ws = req.words.map((w) => norm(w)).filter((w) => w.length >= 3);
    if (!ws.length || !teams.length) return 0;
    // the words that fit best (two: a team each); the rest may be anything (a pasted text)
    const best = ws.map((w) => Math.max(...teams.map((t) => dice(w, t)))).sort((a, b) => b - a).slice(0, Math.min(2, ws.length));
    return best.reduce((s, x) => s + x, 0) / best.length;
  };
  // the searches to try: both names, then their longest words
  const queries = (req) => {
    const out = [];
    const add = (q) => { q = core(q).join(' '); if (q.length >= 3 && !out.includes(q)) out.push(q); };
    if (req.home && req.away) {
      // OddsHub finds a word inside a name ("debreceni") better than the alert's whole name ("DEAC Debreceni")
      for (const n of [req.home, req.away]) add(core(n).sort((a, b) => b.length - a.length)[0] || '');
      add(req.home); add(req.away);
    } else {
      if (req.words.length <= 3) add(req.words.join(' '));
      for (const w of req.words.slice().sort((a, b) => b.length - a.length)) if (w.length >= 4) add(w);
    }
    return out.slice(0, 4);
  };
  // your bookmakers: the lists of bookmaker names in OddsHub's own settings
  // (preferred, value bets) together with the extension's
  let prefBooks = null;
  const preferred = async () => {
    if (prefBooks) return prefBooks;
    try {
      const p = await get('/api/dashboard/prefs');
      const used = [], list = [], lists = [];
      for (const [k, v] of Object.entries(p || {})) {
        if (!Array.isArray(v) || !v.length || !v.every((x) => typeof x === 'string')) continue;
        lists.push(k + ' (' + v.length + ')');
        if (!/book/i.test(k) || /off|hidden|mute|removal/i.test(k)) continue;
        used.push(k); list.push(...v);
      }
      prefBooks = { key: used.join('+') || '–', list, lists };
    } catch (e) { prefBooks = { key: '–', list: [], lists: ['error: ' + (e.message || e)] }; }
    return prefBooks;
  };
  // the score and clock: in the search's answer, not in the odds'
  const liveState = async (id, q, opt) => {
    try {
      const arr = await get('/api/events?query=' + encodeURIComponent(q) + '&status=live', opt);
      const ev = (Array.isArray(arr) ? arr : []).find((x) => String(x.id) === String(id));
      return ev ? { scores: ev.scores || null, clock: ev.clock || null } : null;
    } catch (e) { return null; }
  };

  const line = (o) => {
    const hdp = o.hdp != null ? o.hdp : o.line != null ? o.line : o.points != null ? o.points : null;
    const a = o.home != null ? o.home : o.over;
    const b = o.away != null ? o.away : o.under;
    return { hdp: hdp == null || hdp === '' ? null : +hdp, a: a == null ? null : +a, b: b == null ? null : +b,
      d: o.draw == null ? null : +o.draw };
  };
  // a link to the bet at the casa, wherever OddsHub puts it (its rows have bookmakerOdds.href)
  // (also one level down: { links: { desktop: … } }, { bookmakerOdds: { href } })
  const linkIn = (o, depth = 0) => {
    const vals = Object.values(o && typeof o === 'object' ? o : {});
    for (const v of vals) if (typeof v === 'string' && /^https?:\/\//.test(v) && !/oddshub/i.test(v)) return v;
    if (depth < 2) for (const v of vals) if (v && typeof v === 'object') { const x = linkIn(v, depth + 1); if (x) return x; }
    return null;
  };
  // where OddsHub's answer has links to casas: "path → host" (no query: nothing of yours), for the diagnostic
  const linkPaths = (v, path = '', out = [], depth = 0) => {
    if (out.length >= 12 || depth > 6 || v == null) return out;
    if (typeof v === 'string') {
      if (/^https?:\/\//.test(v) && !/oddshub/i.test(v)) { try { out.push(path + ' → ' + new URL(v).host); } catch (e) { /* not a URL */ } }
      return out;
    }
    if (typeof v !== 'object') return out;
    const entries = Array.isArray(v) ? v.slice(0, 3).map((x, i) => ['[' + i + ']', x]) : Object.entries(v).slice(0, 60);
    for (const [k, x] of entries) linkPaths(x, path + (Array.isArray(v) ? k : '.' + k), out, depth + 1);
    return out;
  };
  // the casa's link for the match when its lines and markets have none: anywhere in its own data,
  // or in a top-level table by casa ({ links: { "PokerStars ES": … } })
  const bookLink = (d, name, markets) => {
    const deep = (v, depth) => {
      if (v == null || depth > 5) return null;
      if (typeof v === 'string') return /^https?:\/\//.test(v) && !/oddshub/i.test(v) ? v : null;
      if (typeof v !== 'object') return null;
      for (const x of Array.isArray(v) ? v : Object.values(v)) { const f = deep(x, depth + 1); if (f) return f; }
      return null;
    };
    const top = Object.values(d || {}).filter((x) => x && typeof x === 'object' && !Array.isArray(x) && x !== d.bookmakers)
      .map((x) => x[name]).find((x) => x != null);
    return deep(markets, 0) || deep(top, 0) || byHost(d, name);
  };
  // last: any link in the whole answer to that casa's own site («pokerstars.es» for PokerStars ES),
  // as OddsHub's match window puts on the casa's name
  const HOSTS = { '888sport': '888sport', 'betfair': 'betfair', 'pokerstars': 'pokerstars', 'winamax': 'winamax', 'retabet': 'retabet',
    'paf': 'paf.', 'luckia': 'luckia', 'speedybet': 'speedybet', 'leovegas': 'leovegas', 'betano': 'betano', 'codere': 'codere' };
  const byHost = (d, name) => {
    const want = HOSTS[bookKey(name)] || bookKey(name).replace(/\s+/g, '');
    let found = null;
    const walk = (v, depth) => {
      if (found || v == null || depth > 8) return;
      if (typeof v === 'string') {
        if (/^https?:\/\//.test(v)) { try { if (new URL(v).host.toLowerCase().includes(want)) found = v; } catch (e) { /* not a URL */ } }
        return;
      }
      if (typeof v === 'object') for (const x of Array.isArray(v) ? v : Object.values(v)) walk(x, depth + 1);
    };
    walk(d, 0);
    return found;
  };
  const slim = (markets, fallback) => (Array.isArray(markets) ? markets : []).map((m) => ({
    name: m.name, at: m.updatedAt, lines: (m.odds || []).map((o) => ({ ...line(o), link: linkIn(o) })).filter((l) => l.a > 1 || l.b > 1),
    link: linkIn(m) || fallback || null,
  }));

  // odds of an event: your bookmakers (by bookKey) and Pinnacle
  const odds = async (id, want, hit, opt) => {
    const [d, pref] = await Promise.all([get('/api/odds/' + encodeURIComponent(id), opt), preferred()]);   // at once
    const books = {};
    const mine = new Set(pref.list.concat(want || []).map(bookKey).filter((k) => !skip.has(k)));
    const keys = new Set([...mine, 'pinnacle']);
    const shape = {};
    // the same casa twice ("Betfair ES" / "Betfair Sportsbook", "Betano" / "Betano ES"): one casa,
    // named as the Spanish one, each market from whichever has lines, the latest
    const names = {};
    for (const name of Object.keys(d.bookmakers || {})) {
      const k = bookKey(name);
      if (!names[k] || / es$/i.test(name)) names[k] = name;
    }
    const merged = {};
    for (const [name, markets] of Object.entries(d.bookmakers || {})) {
      const k = bookKey(name);
      if (!keys.has(k)) continue;
      const into = (merged[names[k]] = merged[names[k]] || {});
      for (const m of slim(markets, bookLink(d, name, markets))) {
        const was = into[m.name];
        if (!m.lines.length && was) continue;
        if (!was || !was.lines.length || Date.parse(m.at || 0) > Date.parse(was.at || 0)) into[m.name] = m;
      }
      for (const m of markets || []) if (m.odds && m.odds[0] && !shape[m.name]) shape[m.name] = Object.keys(m.odds[0]);
    }
    for (const [name, ms] of Object.entries(merged)) {
      const list = Object.values(ms).filter((m) => m.lines.length);
      if (list.length) books[name] = list;
    }
    const have = new Set(Object.keys(books).map(bookKey));
    // what OddsHub's answer looks like (keys only), for the diagnostic
    const one = Object.entries(d.bookmakers || {}).find(([n, ms]) => bookKey(n) !== 'pinnacle' && Array.isArray(ms) && ms[0]);
    const rawKeys = { top: Object.keys(d).slice(0, 30), market: one ? Object.keys(one[1][0]) : [],
      odd: one && one[1][0].odds && one[1][0].odds[0] ? Object.keys(one[1][0].odds[0]) : [], links: linkPaths(d) };
    const ev = { id: d.id, home: d.home, away: d.away, date: d.date, status: d.status,
      sport: d.sport && d.sport.slug, league: d.league && d.league.name,
      scores: d.scores || (hit && hit.scores) || null, clock: d.clock || (hit && hit.clock) || null };
    return { event: ev, books, shape, bookCount: Object.keys(d.bookmakers || {}).length, at: Date.now(),
      booksFrom: 'OddsHub ' + pref.key + ' + extensión (' + mine.size + ')', prefLists: pref.lists,
      missing: [...mine].filter((k) => !have.has(k)), rawKeys };
  };

  // req: { words: [...] } (what you typed) or { home, away } (an alert's
  // teams), with { sport } (its slug) when known
  const slow = (e) => ({ error: e.own ? 'Esperando turno para leer OddsHub.' : 'OddsHub nos frena: demasiadas peticiones (429).', limited: true, own: !!e.own, until: e.until || Date.now() + 10e3 });
  let skip = new Set();                     // casas you don't have (or switched off), even if OddsHub lists them
  window.__oscLookup = async (req, want, eventId, notMine) => {
    skip = new Set((notMine || []).map(bookKey));
    try {
      if (eventId) {                         // a refresh: the odds, and the score when live
        if (req && req.prio) {               // the bet open at a casa: as fresh as it can be
          if (req.score) return { state: await liveState(eventId, req.q, { prio: true, maxAge: 5e3 }) };
          return await odds(eventId, want, null, { prio: true, maxAge: 1200 });
        }
        const hit = req && req.q ? await liveState(eventId, req.q) : null;
        return await odds(eventId, want, hit);
      }
      if (typeof req === 'string') req = { words: req.split(/\s+/) };
      req.words = (req.words || []).filter((w) => w && !/^\d/.test(w));
      const qs = queries(req);
      if (!qs.length) return { error: 'Escribe el nombre de un equipo.' };
      const searched = [];
      let limited = null;                   // OddsHub said 429 (too many requests): no more asking now
      const found = new Map();
      const now = Date.now();
      const ok = (ev) => ev.status !== 'settled' && (!req.sport || !ev.sport || ev.sport.slug === req.sport);
      const score = (ev) => fit(ev, req) - (Math.abs(Date.parse(ev.date) - now) > 36 * 3600e3 ? 0.15 : 0);
      // a live alert: live matches first, then all of them (one that has just started is often
      // still «upcoming» in OddsHub); one before kickoff: all of them (and live, in case it just started)
      const sts = req.live === false ? ['', 'live'] : ['live', ''];
      const asked = new Map();
      const ask = (q, st) => {
        const k = q + '|' + st;
        if (!asked.has(k)) {
          const p = get('/api/events?query=' + encodeURIComponent(q) + (st ? '&status=' + st : ''));
          p.catch(() => {});                 // asked ahead and not needed: no unhandled error
          asked.set(k, p);
        }
        return asked.get(k);
      };
      preferred();                          // your OddsHub casas, asked meanwhile (kept after)
      // both teams' words at once: one is usually enough, but which one isn't known (saves a round trip)
      for (const q of qs.slice(0, 2)) ask(q, sts[0]);
      search: for (const q of qs) {
        for (const st of sts) {
          try {
            const list = await ask(q, st);
            const arr = Array.isArray(list) ? list : (list && (list.events || list.items)) || [];
            searched.push({ q, status: st || '(todos)', n: arr.length });
            for (const ev of arr) if (ev && ev.id && !found.has(ev.id)) found.set(ev.id, ev);
          } catch (e) {
            searched.push({ q, status: st || '(todos)', error: String(e.message || e) });
            if (/→ 429/.test(String(e.message))) { limited = e; break search; }
          }
          if ([...found.values()].some((ev) => ok(ev) && (fit(ev, req) >= 0.85 || strong(ev, req)))) break search;
        }
      }
      const ranked = [...found.values()].filter((ev) => ok(ev) && fit(ev, req) >= 0.45)
        .sort((x, y) => score(y) - score(x) || Math.abs(Date.parse(x.date) - now) - Math.abs(Date.parse(y.date) - now));
      const others = ranked.slice(0, 6).map((ev) => ({ id: ev.id, home: ev.home, away: ev.away, date: ev.date,
        status: ev.status, league: ev.league && ev.league.name, sport: ev.sport && ev.sport.slug, fit: Math.round(fit(ev, req) * 100) }));
      if (!ranked.length && limited) return { ...slow(limited), searched };
      if (!ranked.length) {
        // what it did see, for the diagnostic: every match found, with how well it fits
        const seen = [...found.values()].map((ev) => ({ home: ev.home, away: ev.away, date: ev.date, status: ev.status,
          league: ev.league && ev.league.name, sport: ev.sport && ev.sport.slug, fit: Math.round(fit(ev, req) * 100) }))
          .sort((x, y) => y.fit - x.fit).slice(0, 8);
        // searched by both teams, live and not, and nothing came back: OddsHub doesn't have it
        const none = !found.size && searched.length && searched.every((s) => s.n === 0);
        return { error: none ? 'OddsHub no tiene ese partido: buscado por los dos equipos, en directo y por empezar, y no sale nada.'
          : 'No encuentro ese partido en OddsHub' + (req.sport ? ' (' + req.sport + ')' : '') + '.', searched, seen, none };
      }
      const out = await odds(ranked[0].id, want, ranked[0]);
      return { ...out, searched, others, fit: others[0].fit };
    } catch (e) {
      const msg = String(e.message || e);
      return /→ 429/.test(msg) ? slow(e) : { error: msg, limited: false };
    }
  };
})();
