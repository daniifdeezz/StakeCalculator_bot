// «Buscar en OddsHub» (buscar.html): runs in OddsHub's own page (world MAIN),
// injected only when you search, and asks the site what its own search and
// match window ask, nothing else:
//   /api/events?query=…            the match (live, then the rest)
//   /api/odds/<id>                 every bookmaker's lines and odds of it
// With the page's own headers (pinnhook.js keeps them) and its cookies, as the
// page does. Only reads; at most four requests a search, one a refresh.
(() => {
  'use strict';
  if (window.__oscLookup) return;
  const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, ' ').trim();
  const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
  const get = async (url) => {
    const r = await fetch(url, { credentials: 'include', headers: window.__oscApiHdrs || undefined });
    if (!r.ok) throw new Error(url.split('?')[0] + ' → ' + r.status);
    return r.json();
  };
  // how well an event fits the words searched: words found in its teams
  const fit = (ev, words) => {
    const teams = norm(ev.home + ' ' + ev.away).split(' ');
    let n = 0;
    for (const w of words) if (teams.some((t) => t === w || (w.length >= 4 && t.startsWith(w)) || (t.length >= 4 && w.startsWith(t)))) n++;
    return n;
  };
  const line = (o) => {
    const hdp = o.hdp != null ? o.hdp : o.line != null ? o.line : o.points != null ? o.points : null;
    const a = o.home != null ? o.home : o.over;
    const b = o.away != null ? o.away : o.under;
    return { hdp: hdp == null || hdp === '' ? null : +hdp, a: a == null ? null : +a, b: b == null ? null : +b,
      d: o.draw == null ? null : +o.draw };
  };
  const slim = (markets) => (Array.isArray(markets) ? markets : []).map((m) => ({
    name: m.name, at: m.updatedAt, lines: (m.odds || []).map(line).filter((l) => l.a > 1 || l.b > 1),
  }));

  // odds of an event: the wanted bookmakers (by bookKey) and Pinnacle
  const odds = async (id, want) => {
    const d = await get('/api/odds/' + encodeURIComponent(id));
    const books = {};
    const keys = new Set((want || []).map(bookKey).concat('pinnacle'));
    const shape = {};
    for (const [name, markets] of Object.entries(d.bookmakers || {})) {
      if (!keys.has(bookKey(name))) continue;
      books[name] = slim(markets);
      for (const m of markets || []) if (m.odds && m.odds[0] && !shape[m.name]) shape[m.name] = Object.keys(m.odds[0]);
    }
    const ev = { id: d.id, home: d.home, away: d.away, date: d.date, status: d.status,
      sport: d.sport && d.sport.slug, league: d.league && d.league.name, scores: d.scores || null, clock: d.clock || null };
    return { event: ev, books, shape, bookCount: Object.keys(d.bookmakers || {}).length, at: Date.now() };
  };

  window.__oscLookup = async (query, want, eventId) => {
    try {
      if (eventId) return await odds(eventId, want);
      const words = norm(query).split(' ').filter((w) => w.length >= 3 && !/^\d/.test(w));
      if (!words.length) return { error: 'Escribe el nombre de un equipo.' };
      const q = encodeURIComponent(words.join(' '));
      const searched = [];
      const found = new Map();
      for (const st of ['live', 'upcoming', '']) {
        try {
          const list = await get('/api/events?query=' + q + (st ? '&status=' + st : ''));
          const arr = Array.isArray(list) ? list : (list && (list.events || list.items)) || [];
          searched.push({ status: st || '(todos)', n: arr.length });
          for (const ev of arr) if (ev && ev.id && !found.has(ev.id)) found.set(ev.id, ev);
        } catch (e) {
          searched.push({ status: st || '(todos)', error: String(e.message || e) });
        }
        if ([...found.values()].some((ev) => fit(ev, words) === words.length)) break;
      }
      const now = Date.now();
      const ranked = [...found.values()]
        .filter((ev) => ev.status !== 'settled' && fit(ev, words) > 0)
        .sort((x, y) => fit(y, words) - fit(x, words) || Math.abs(Date.parse(x.date) - now) - Math.abs(Date.parse(y.date) - now));
      const others = ranked.slice(0, 6).map((ev) => ({ id: ev.id, home: ev.home, away: ev.away, date: ev.date,
        status: ev.status, league: ev.league && ev.league.name, sport: ev.sport && ev.sport.slug }));
      if (!ranked.length) return { error: 'No encuentro ese partido en OddsHub.', searched };
      const out = await odds(ranked[0].id, want);
      return { ...out, searched, others };
    } catch (e) {
      return { error: String(e.message || e) };
    }
  };
})();
