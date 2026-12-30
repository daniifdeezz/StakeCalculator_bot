// Odds checker: do OddsHub's value bets still stand at the bookmaker?
//
// Runs in the background worker. It only reads the public odds feed the
// bookmaker's own page uses: no account, no cookies, no tabs, no slip.
// PAF and Speedybet are the same platform (Kambi) with the same odds: one feed
// for both. LeoVegas is Kambi too, but its odds are often others: not checked.
//
// Luckia has no feed: its match page (apuestas.luckia.es, where OddsHub's link
// goes) has every market written in it. Read without cookies as well, one page
// at a time and slower; if the site asks for a pause or for a check of who is
// there, it stops.
//
// PokerStars: the feed its own page reads (betting.pokerstars.es), also without
// cookies. OddsHub's link names the competition and the match; the feed's lists
// give their numbers.
//
// Strict on purpose: a bet it does not fully understand, or whose market it
// cannot find, comes back as "unknown", never as "gone".
var OHCheck = (() => {
  'use strict';
  const API = 'https://eu.offering-api.kambicdn.com/offering/v2018/';
  const QS = 'lang=en_GB&market=ES';
  // OddsHub's bookmaker name -> its feed.
  const BRANDS = [[/^(paf|speedybet)\b/i, 'pafes'], [/^luckia\b/i, 'luckia'], [/^pokerstars\b/i, 'pokerstars']];
  const brandOf = (book) => (BRANDS.find(([re]) => re.test(String(book || '').trim())) || [])[1] || null;
  const PER_CALL = 4, GAP = 1200, LUCKIA_GAP = 3000, FRESH = 45e3, BACKOFF = 10 * 60e3;

  // ---------- names ----------

  const fold = (s) => String(s || '').replace(/[łŁ]/g, 'l').replace(/[øØ]/g, 'o').replace(/[đĐ]/g, 'd').replace(/ß/g, 'ss').replace(/[æÆ]/g, 'ae')
    .normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const FILLER = new Set(['fc', 'cf', 'sc', 'ac', 'as', 'afc', 'bc', 'bk', 'fk', 'sk', 'if', 'cd', 'ud', 'sv', 'vv', 'kk', 'hc', 'the', 'de', 'club', 'team', 'w', 'women', 'femenino']);
  function tokens(name) {
    const all = fold(name).split(/[^a-z0-9]+/).filter(Boolean);
    const main = all.filter((t) => !FILLER.has(t));
    return main.length ? main : all;
  }
  // 0..1: how much of the shorter name is in the other.
  function alike(a, b) {
    const x = tokens(a), y = tokens(b);
    if (!x.length || !y.length) return 0;
    const [s, l] = x.length <= y.length ? [x, y] : [y, x];
    const hit = s.filter((t) => l.some((u) => t === u || (t.length > 3 && u.length > 3 && (t.startsWith(u) || u.startsWith(t)))));
    return hit.length / s.length;
  }
  // Women, youth and reserve sides are other teams.
  const kindOf = (n) => (/\(w\)|\bwomen\b|\bfemenino\b|\bw$/.test(fold(n)) ? 'w' : '') + ((fold(n).match(/\bu-?(\d\d)\b/) || [])[1] || '') +
    (/\b(ii|b|reserves?)$/.test(fold(n).trim()) ? 'r' : '');
  function teamsOf(match) {
    const p = String(match || '').split(/\s+(?:vs?\.?|@|-)\s+/i);
    return p.length === 2 ? { home: p[0].trim(), away: p[1].trim() } : null;
  }
  // The feed's side for OddsHub's home team: 'home', 'away' or null.
  function orient(t, ev, strict) {
    const hh = alike(t.home, ev.homeName), aa = alike(t.away, ev.awayName);
    const ha = alike(t.home, ev.awayName), ah = alike(t.away, ev.homeName);
    const d = hh + aa, x = ha + ah;
    if (d === x) return null;
    const [p, q] = d > x ? [hh, aa] : [ha, ah];
    if (strict ? Math.min(p, q) < 0.5 : Math.max(p, q) < 0.5) return null;
    if (strict && (kindOf(t.home) !== kindOf(d > x ? ev.homeName : ev.awayName) || kindOf(t.away) !== kindOf(d > x ? ev.awayName : ev.homeName))) return null;
    return d > x ? 'home' : 'away';
  }

  // ---------- OddsHub's bet ----------

  const NOT_COVERED = /player|props?\b|\bodd\b|\beven\b|scor(e|er|ers|ing)\b|race|margin|double chance|european|3-?way|btts|both teams|shots?|fouls?|offsides?|saves|aces|tackles|qualify|to nil|ht\s*\/\s*ft|exact|inning|\bor\b/i;
  const ORD = { first: 1, second: 2, third: 3, fourth: 4 };
  function periodOf(s) {
    let m;
    if (/\b(half[- ]?time|ht|1h|(1st|first)[- ]half)\b/i.test(s)) return 'H1';
    if (/\b(2h|(2nd|second)[- ]half)\b/i.test(s)) return 'H2';
    if ((m = s.match(/\b(?:(\d)(?:st|nd|rd|th)|(first|second|third|fourth)) (quarter|period|set)\b/i))) return m[3][0].toUpperCase() + (m[1] || ORD[m[2].toLowerCase()]);
    if ((m = s.match(/\b(quarter|period|set) (\d)\b/i))) return m[1][0].toUpperCase() + m[2];
    if ((m = s.match(/\bq([1-4])\b/i))) return 'Q' + m[1];
    return '';
  }
  const PARENS = /^(asian handicap|handicap|spread|regulation( time)?|regular time|half[- ]?time|(1st|2nd|first|second) half|(1st|2nd|3rd|4th) (quarter|period|set)|draw no bet|dnb|corners?|bookings?|cards|games?|sets?|incl(uding|\.)? (overtime|ot)|match|full time|team total|goals|points)$/i;

  // -> { kind: ML|DNB|SPREAD|TOTAL, pick: home|away|draw|over|under, team, line,
  //      period, stat, reg, unit } or { why }
  function parseBet(bet, market, match) {
    const t = teamsOf(match);
    if (!t) return { why: 'no leo los equipos' };
    const text = String(bet || '').replace(/\s+/g, ' ').trim(), mk = String(market || '').replace(/\s+/g, ' ').trim();
    let rest = text, extras = mk;
    for (const [all, inner] of text.matchAll(/\(([^)]*)\)/g)) {
      if (PARENS.test(inner.trim())) { extras += ' ' + inner; rest = rest.replace(all, ' '); }
      else if (!t.home.includes(all) && !t.away.includes(all)) return { why: 'mercado que no compruebo' };
    }
    // The teams' own words ("Real Betis B", "Sporting") must not count.
    const noTeams = (s) => [t.home, t.away].reduce((r, n) => r.split(n).join(' '), s);
    const scope = noTeams(rest) + ' ' + noTeams(extras);
    if (NOT_COVERED.test(scope)) return { why: 'mercado que no compruebo' };
    const out = {
      period: periodOf(scope), reg: /\bregulation\b|\bregular time\b/i.test(scope),
      stat: /corner/i.test(scope) ? 'corners' : /booking|card/i.test(scope) ? 'cards' : '',
      unit: /\bgames?\b/i.test(scope) ? 'games' : /\bsets\b|\(sets?\)/i.test(scope) ? 'sets' : '', team: null, line: null,
    };
    rest = rest.replace(/\s+/g, ' ').trim();
    const sideOf = (name) => {
      const n = fold(name).trim();
      if (!n) return null;
      if (/^home( team)?$/.test(n)) return 'home';
      if (/^away( team)?$/.test(n)) return 'away';
      if (n === fold(t.home)) return 'home';
      if (n === fold(t.away)) return 'away';
      const h = alike(n, t.home), a = alike(n, t.away);
      return h >= 0.99 && a < h ? 'home' : a >= 0.99 && h < a ? 'away' : null;
    };
    const cut = (s) => s.replace(/\b(bookings?|cards|corners?|totals?|team|goals|points|games|runs|sets|(1st|2nd|first|second) half|half time)\b/gi, ' ').replace(/[·:-]/g, ' ').replace(/\s+/g, ' ').trim();
    let m;
    if ((m = rest.match(/^(.*?)\b(over|under)\s*(\d+(?:[.,]\d+)?)\s*(.*)$/i))) {
      const tail = cut(m[4]);
      const who = sideOf(m[1].trim()) ? m[1].trim() : cut(m[1]);
      out.team = who ? sideOf(who) : /team total/i.test(mk) || /totals? (home|away)/i.test(mk) ? sideOf((mk.match(/\b(home|away)\b/i) || [''])[0]) : null;
      if ((who || /team total/i.test(mk)) && !out.team) return { why: 'no sé de qué equipo es' };
      if (tail) return { why: 'mercado que no compruebo' };
      return { ...out, kind: 'TOTAL', pick: m[2].toLowerCase(), line: parseFloat(m[3].replace(',', '.')) };
    }
    if ((m = rest.match(/^(.+?)\s*([+-]\s?\d+(?:[.,]\d+)?)$/)) || (/spread|handicap/i.test(extras) && (m = rest.match(/^(.+?)\s+(0(?:[.,]0)?)$/)))) {
      const s = sideOf(m[1]) || sideOf(cut(m[1]));
      return s ? { ...out, kind: 'SPREAD', pick: s, line: parseFloat(m[2].replace(/\s/g, '').replace(',', '.')) } : { why: 'no sé de qué equipo es' };
    }
    const dnb = /draw no bet|\bdnb\b/i.test(extras + ' ' + rest);
    const name = rest.replace(/\s*[-·]?\s*(draw no bet|dnb)\s*$/i, '').replace(/\s+to win$/i, '').trim();
    if (!dnb && /^(the )?(draw|tie)$/i.test(name)) return { ...out, kind: 'ML', pick: 'draw' };
    if (dnb || /\s+to win$/i.test(rest) || /\bml\b|moneyline/i.test(mk)) {
      const s = sideOf(name);
      return s ? { ...out, kind: dnb ? 'DNB' : 'ML', pick: s } : { why: 'no sé de qué equipo es' };
    }
    return { why: 'mercado que no compruebo' };
  }

  // ---------- the feed's markets ----------

  // A Kambi market, in the same terms, or null if it is none of ours.
  function parseOffer(bo, ev) {
    const type = bo.betOfferType.englishName;
    let label = String(bo.criterion.englishLabel || '').trim();
    const ot = /including (overtime|extra)/i.test(label), reg = /regular time/i.test(label);
    label = label.replace(/\s*-\s*(including (overtime|extra)[^-]*|regular time( only)?|excludes ot)$/i, '');
    const m = label.match(/^(.*?)(?:\s+-\s+)?((?:1st|2nd) half|half time|(?:quarter|period|set) \d)$/i);
    const period = m ? periodOf(m[2]) : '';
    const base = (m ? m[1] : label).trim();
    const c = { ot, reg, period, stat: '', team: null, unit: '' };
    if (type === 'Match') {
      if (/^draw no bet$/i.test(base)) return { ...c, kind: 'DNB' };
      if (/^(full time|match odds|moneyline|match)$/i.test(base) || (!base && period)) {
        return { ...c, kind: 'ML' };
      }
      return null;
    }
    if (type === 'Handicap' || type === 'Asian Handicap') {
      const h = base.match(/^(?:(asian handicap|handicap|point spread|puck line|run line|spread)|(game|set|corners?|cards?) handicap)$/i);
      if (!h) return null;
      const w = (h[2] || '').toLowerCase();
      return { ...c, kind: 'SPREAD', unit: w === 'game' ? 'games' : w === 'set' ? 'sets' : '', stat: /^corner/.test(w) ? 'corners' : /^card/.test(w) ? 'cards' : '' };
    }
    if (type === 'Over/Under' || type === 'Asian Over/Under') {
      const h = base.match(/^(?:asian )?total(?: (goals|points|games|sets|runs|corners|cards))?(?:(?: by | - )(.+))?$/i);
      if (!h) return null;
      const w = (h[1] || '').toLowerCase();
      if (h[2]) {
        c.team = fold(h[2]) === fold(ev.homeName) ? 'home' : fold(h[2]) === fold(ev.awayName) ? 'away' : null;
        if (!c.team) return null;                          // "Total Goals - 0:00-14:59"
      }
      return { ...c, kind: 'TOTAL', stat: w === 'corners' || w === 'cards' ? w : '', unit: w === 'games' || w === 'sets' ? w : '' };
    }
    return null;
  }

  const flip = (s) => (s === 'home' ? 'away' : s === 'away' ? 'home' : s);
  function pickOf(o, ev) {
    if (o.participant === ev.homeName && ev.homeName !== ev.awayName) return 'home';
    if (o.participant === ev.awayName && ev.homeName !== ev.awayName) return 'away';
    return { ONE: 'home', TWO: 'away', CROSS: 'draw', OVER: 'over', UNDER: 'under' }[String(o.type || '').replace(/^OT_/, '')] || null;
  }
  const same = (a, b) => Math.abs(a - b) < 0.0055;         // OddsHub shows 2 decimals
  // Sports whose default bet includes overtime.
  const WITH_OT = /basketball|hockey|american_football|baseball/i;

  // Kambi's markets -> [{ ...terms, outs: [{ pick, line, odds, open }] }]
  function kambiMarkets(offers, ev) {
    return offers.map((bo) => ({ c: parseOffer(bo, ev), bo })).filter((x) => x.c).map(({ c, bo }) => ({ ...c, outs: bo.outcomes.map((o) => ({
      pick: pickOf(o, ev), line: o.line != null ? o.line / 1000 : null, odds: o.odds ? o.odds / 1000 : null, open: o.status === 'OPEN' && o.odds > 0 })) }));
  }
  const find = (b, ev, offers, ours, price) => seek(b, ev.sport, kambiMarkets(offers, ev), ours, price);

  // The bet in the event's markets -> { state: open|suspended|gone|unknown, odds, why }
  function seek(b, sport, markets, ours, price) {
    const turned = ours === 'away';
    const pick = turned ? flip(b.pick) : b.pick, team = turned ? flip(b.team) : b.team;
    const overtime = WITH_OT.test(sport || '') && !b.period && !b.stat && !b.reg && b.pick !== 'draw';
    let market = false;
    const hits = [];
    for (const c of markets) {
      if (c.kind !== b.kind || c.period !== b.period || c.stat !== b.stat || c.team !== team) continue;
      if (b.unit && c.unit && b.unit !== c.unit) continue;
      // may or may not count overtime. «only»: the casa has just the one, so it is OddsHub's
      const unsaid = overtime && !c.ot && !c.reg && !c.only;
      if (overtime ? !c.ot && !c.only && !(unsaid && c.vague) : c.ot) continue;
      market = true;
      for (const o of c.outs) {
        if (o.pick !== pick) continue;
        if (b.line != null && !(o.line != null && Math.abs(o.line - b.line) < 1e-6)) continue;
        hits.push({ odds: o.odds, open: o.open, unit: c.unit, unsaid });
      }
    }
    if (!market) return { state: 'unknown', why: 'no encuentro ese mercado en la casa' };
    if (!hits.length) return b.line != null ? { state: 'gone', why: 'la casa ha quitado esa línea' } : { state: 'gone', why: 'la casa ha quitado esa opción' };
    const open = hits.filter((h) => h.open);
    if (!open.length) return { state: 'suspended', why: 'la casa la tiene suspendida' };
    const exact = open.find((h) => same(h.odds, price));
    if (exact) return { state: 'open', odds: exact.odds };
    if (open.every((h) => h.unsaid)) return { state: 'unknown', why: 'la casa no dice si ese mercado cuenta la prórroga' };
    // Tennis: "-1.5" of games and of sets are two bets.
    if (!b.unit && new Set(open.map((h) => h.unit)).size > 1) return { state: 'unknown', why: 'la casa tiene dos mercados parecidos y no sé cuál es' };
    return { state: 'open', odds: Math.max(...open.filter((h) => !h.unsaid).map((h) => h.odds)) };
  }

  // ---------- Luckia's match page ----------

  // A market's title ("Menos/Más 168.5 puntos (incl. prórroga)", "2ª mitad
  // Hándicap", "Menos/Más corners - Equipo local"), in the same terms, or null.
  function parseTitle(title) {
    let t = fold(title.replace(/ª|º/g, 'a')).replace(/\s+/g, ' ').trim();
    const c = { kind: null, period: '', stat: '', team: null, unit: '', ot: false, reg: false, vague: true, line: null };
    t = t.replace(/\((incl\.?|incluida|incluyendo|con) (la )?(prorroga|entradas? extras?)( y (penaltis|penalties))?\)/g, () => { c.ot = true; return ' '; })
      .replace(/\((tiempo (regular|reglamentario)|sin prorroga)\)/g, () => { c.reg = true; return ' '; })
      .replace(/\(jugadores en juego\)/g, ' ')
      .replace(/(?:- )?\(?equipo (local|visitante)\)?/, (_, w) => { c.team = w === 'local' ? 'home' : 'away'; return ' '; }).trim();
    let m = t.match(/^(?:(\d)a? (mitad|parte|cuarto|periodo|set)|(cuarto|periodo|set) (\d))\b ?-? ?/);
    if (m) {
      c.period = { mitad: 'H', parte: 'H', cuarto: 'Q', periodo: 'P', set: 'S' }[m[2] || m[3]] + (m[1] || m[4]);
      t = t.slice(m[0].length);
    }
    if ((m = t.match(/[+-]?\d+(?:[.,]\d+)?(?![\dx:])/)) && !/1x2/.test(t)) { c.line = parseFloat(m[0].replace(',', '.')); t = t.replace(m[0], ' '); }
    t = t.replace(/\s+/g, ' ').replace(/^- | -$/g, '').trim();
    if (/^(1x2|ganador( del partido)?)$/.test(t) && !c.team && c.line == null) return { ...c, kind: 'ML', reg: c.reg || t === '1x2' };
    if (t === 'ganador sin empate' && !c.team && c.line == null) return { ...c, kind: 'DNB' };
    if ((m = t.match(/^handicap(?: (?:de )?(puntos|goles|juegos|sets|carreras))?$/)) && !c.team) return { ...c, kind: 'SPREAD', unit: { juegos: 'games', sets: 'sets' }[m[1]] || '' };
    if ((m = t.match(/^(?:menos\/mas|mas\/menos)(?: (?:de )?(puntos|goles|juegos|sets|carreras|corners|tarjetas|puntos tarjetas))?$/))) {
      const w = m[1] || '';
      return { ...c, kind: 'TOTAL', stat: w === 'corners' ? 'corners' : /tarjetas/.test(w) ? 'cards' : '', unit: { juegos: 'games', sets: 'sets', tarjetas: 'cards', 'puntos tarjetas': 'points' }[w] || '' };
    }
    return null;
  }
  const words = (h) => h.replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&#x([0-9a-f]+);/gi, (_, x) => String.fromCodePoint(parseInt(x, 16)))
    .replace(/&#(\d+);/g, (_, x) => String.fromCodePoint(+x)).replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/\s+/g, ' ').trim();
  const dec = (t) => (/^[+-]?\d+(?:[.,]\d+)?$/.test(t) ? parseFloat(t.replace(',', '.')) : NaN);
  // (a worker has no DOMParser: by the page's own marks, in their order)
  //   .offer-type [.offer-type-title  .lp-offer__sbv-content "2.5"  .bet-pick[data-pick] [.pick-title .pick-value "1,97"] …]
  function luckiaPage(html) {
    const markets = [], sides = {}, titles = [];
    for (const part of String(html).split(/(?=<div[^>]*\bdata-bettypeid=)/i).filter((x) => /^<div[^>]*\bdata-bettypeid=/i.test(x))) {
      const title = words((part.match(/offer-type-title[^>]*>([\s\S]*?)<\/span>/) || [])[1] || '');
      titles.push(title);
      const c = title && parseTitle(title), outs = [];
      let line = null;
      for (const piece of part.split(/(?=<div[^>]*class="[^"]*(?:lp-offer__sbv-content|bet-pick)\b)/).filter((x) => /^<div[^>]*class="[^"]*(?:sbv-content|bet-pick)\b/.test(x))) {
        const tag = piece.slice(0, piece.indexOf('>') + 1), texts = [...piece.matchAll(/pick-content-text[^>]*>([\s\S]*?)<\/span>/g)].map((m) => words(m[1]));
        if (/lp-offer__sbv-content/.test(tag)) { line = dec(texts[0] || ''); continue; }
        const code = (tag.match(/data-pick="([^"]*)"/) || [])[1], name = words((piece.match(/pick-title[^>]*>([\s\S]*?)<\/div>/) || [])[1] || '');
        const pick = { 1: 'home', 2: 'away', X: 'draw', Over: 'over', Under: 'under' }[code] || null;
        if (name && c && c.kind !== 'TOTAL' && (pick === 'home' || pick === 'away') && !/^[12]$/.test(name)) sides[pick] = sides[pick] || name.replace(/\s*\([+-]?[\d.,]+\)$/, '');
        const odds = dec(texts[0] || '');
        // the line: the one written before the pick; one in the title is the home team's
        const own = line != null ? line : c && c.line != null ? (c.kind === 'SPREAD' && pick === 'away' ? -c.line : c.line) : null;
        if (c && c.kind === 'SPREAD') line = null;             // each team has its own
        outs.push({ pick, line: own, odds: odds > 1 ? odds : null, open: odds > 1 && !/\b(disabled|blocked|suspended|locked|inactive|closed)\b/i.test(tag) });
      }
      // one pick or line not understood: the market is not read, rather than said to be gone
      if (c && outs.length && outs.every((o) => o.pick && (c.kind === 'ML' || c.kind === 'DNB' || Number.isFinite(o.line)))) markets.push({ ...c, outs });
    }
    // the page does not name its sport: by its markets
    const all = fold(titles.join(' | '));
    const sport = /cuarto|puntos \(|puntos$|triples|rebotes/.test(all.replace(/puntos tarjetas/g, '')) ? 'BASKETBALL' : /periodo/.test(all) ? 'ICE_HOCKEY' : /carreras|entradas? extra/.test(all) ? 'BASEBALL' : '';
    return { ev: sides.home && sides.away ? { homeName: sides.home, awayName: sides.away, sport } : null, markets, any: titles.length > 0 };
  }

  // ---------- PokerStars' feed ----------

  const PS_API = 'https://betting.pokerstars.es/api/lettura-palinsesto-sport/palinsesto/prematch/';
  const PS_SPORT = { 1: 'FOOTBALL', 2: 'BASKETBALL', 3: 'TENNIS', 5: 'VOLLEYBALL', 6: 'ICE_HOCKEY', 10: 'AMERICAN_FOOTBALL', 17: 'HANDBALL', 45: 'BASEBALL' };
  const slug = (t) => fold(t).replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

  // A line's title («MÁS/MENOS DE 4.5», «EQUIPO 1: MÁS/MENOS DE 2.5 PUNTOS POR
  // TARJETAS (MÁX. 2 POR JUGADOR)», «ENFRENTAMIENTO DIRECTO CON HÁNDICAP (23.5)»,
  // «MÁS/MENOS DE 1.5 - PERIODO 1») and its market's -> the same terms, or null.
  function psTitle(info, market, sport) {
    const flat = (x) => fold(String(x || '').replace(/ª|º/g, 'a')).replace(/\(max\. ?\d por jugador\)/g, ' ').replace(/\s+/g, ' ').trim();
    let t = flat(info);
    const all = flat(market) + ' | ' + t;
    const c = { kind: null, period: '', stat: '', team: null, unit: '', ot: false, reg: false, vague: true, only: false, line: null };
    if (/jugador|minuto|asist|tiro|remate|falta|saque|fuera de juego|parada|primer[oa]? (?!tiempo|mitad|parte)|ultimo|exact|par\/|impar|combo| y | o |margen|rojas?\b/.test(all)) return null;
    if (/tiempo reglamentario|sin prorroga/.test(all)) c.reg = true;
    if (/prorroga/.test(all.replace(/sin prorroga/g, ''))) c.ot = true;
    t = t.replace(/\(?(incl\S*|con|sin) (la )?prorroga\)?|\(?tiempo reglamentario\)?|\(3 opciones\)/g, ' ')
      .replace(/\bequipo ([12])\b/, (_, n) => { c.team = n === '1' ? 'home' : 'away'; return ' '; });
    t = t.replace(/\b(primer|segund)[oa]? (tiempo|mitad|parte)\b/, (_, n, w) => w + (n === 'primer' ? ' 1' : ' 2'));
    const PART = { periodo: sport === 'ICE_HOCKEY' ? 'P' : null, cuarto: 'Q', tiempo: 'H', mitad: 'H', parte: 'H', set: 'S' };
    let odd = false;
    const part = (word, n) => { const k = PART[word]; if (!k) odd = true; c.period = k + n; return ' '; };
    // «1.5 TIEMPO 1»: the number after the word first; the one before only if there is none, and never a line's decimals
    t = t.replace(/\b(periodo|cuarto|tiempo|mitad|parte|set) ([1-5])\b(?![.,]\d)/, (_, w, n) => part(w, n));
    if (!c.period) t = t.replace(/(?<![\d.,])([1-5])a? (periodo|cuarto|tiempo|mitad|parte|set)\b/, (_, n, w) => part(w, n));
    if (odd) return null;
    // whatever the market's own name says has to be in the line's title too
    if (/\b(periodo|cuarto|mitad|parte|set)\b|\btiempo\b(?! reglam)/.test(all) && !c.period) return null;
    if (/equipo|local|visitante/.test(all) && !c.team) return null;
    c.stat = /corner/.test(all) ? 'corners' : /tarjeta/.test(all) ? 'cards' : '';
    if (c.stat && !(c.stat === 'corners' ? /corner/ : /tarjeta/).test(t)) return null;
    c.unit = c.stat ? '' : /\bjuegos\b/.test(all) ? 'games' : /\bsets\b/.test(all) ? 'sets' : '';
    const n = t.match(/[+-]?\d+(?:[.,]\d+)?/);
    if (n) { c.line = parseFloat(n[0].replace(',', '.')); t = t.replace(n[0], ' '); }
    t = t.replace(/[():]/g, ' ').replace(/(^|\s)-(?=\s|$)/g, ' ').replace(/\s+/g, ' ').trim();
    if (/^(total (de )?(goles|puntos|juegos|sets|carreras) )?(mas\/menos|menos\/mas)( de)?( (goles|puntos|juegos|sets|carreras|corners?|corneres|tarjetas|puntos por tarjetas))?$/.test(t)) return c.line > 0 ? { ...c, kind: 'TOTAL' } : null;
    if (/^((enfrentamiento directo|ganador|resultado) con )?handicap( (de )?(puntos|juegos|sets|goles|asiatico))?$/.test(t)) return c.line != null && !c.team ? { ...c, kind: 'SPREAD' } : null;
    if (c.line != null || c.team || c.stat || /handicap/.test(all)) return null;
    if (/^(enfrentamiento directo|ganador|ganador resultado|resultado|resultado final|resultado( final)? 1x2|1x2|(resultado|ganador) del partido)( (futbol|baloncesto|tenis|voleibol|hockey sobre hielo|balonmano|beisbol))?$/.test(t)
      || (!t && c.period && /resultado|ganador/.test(all))) return { ...c, kind: 'ML' };
    if (/^(ganador sin empate|empate no valido|empate no valida|apuesta sin empate|empate anula( apuesta)?|empate devuelve( apuesta)?|empate reembolso|draw no bet)$/.test(t)) return { ...c, kind: 'DNB' };
    return null;
  }
  function psEvent(d) {
    const a = d && d.avvenimentoFe;
    if (!a || !a.firstCompetitor || !a.secondCompetitor) return null;
    const sport = PS_SPORT[a.codiceDisciplina] || '';
    const ev = { homeName: a.firstCompetitor.description, awayName: a.secondCompetitor.description, sport, state: a.live || Date.parse(a.data) <= io.now() ? 'STARTED' : 'NOT_STARTED' };
    const markets = [], ot = WITH_OT.test(sport);
    for (const i of Object.values(d.infoAggiuntivaMap || {})) {
      const m = (d.scommessaMap || {})[String(i.key).split('-').slice(0, 3).join('-')];
      const c = m && psTitle(i.descrizione, m.descrizione, sport), list = i.esitoList || [];
      if (!c) continue;
      const picks = list.map((e) => { const t = fold(e.descrizione).trim(); return { 1: 'home', x: 'draw', 2: 'away' }[t] || (/^mas( de)?$/.test(t) ? 'over' : /^menos( de)?$/.test(t) ? 'under' : null); });
      const three = picks.includes('draw'), want = c.kind === 'TOTAL' ? ['over', 'under'] : three ? ['away', 'draw', 'home'] : ['away', 'home'];
      if (String([...picks].sort()) !== String(want)) continue;
      if (three && c.kind !== 'ML') continue;                // a handicap with a draw is another bet
      if (c.kind === 'ML' && !three && /FOOTBALL|HANDBALL/.test(sport) && sport !== 'AMERICAN_FOOTBALL') continue; // what a draw does there, it doesn't say
      if (c.line != null && i.soglia && !same(parseFloat(i.soglia), c.line)) continue;
      if (three) c.reg = true; else if (ot && !c.reg) c.only = true;
      markets.push({ ...c, outs: list.map((e, k) => ({ pick: picks[k], line: c.line == null ? null : c.kind === 'SPREAD' && picks[k] === 'away' ? -c.line : c.line,
        odds: e.quota > 100 ? e.quota / 100 : null, open: e.quota > 100 && [m.stato, i.stato, e.stato].every((s) => s === 1) })) });
    }
    // two that read the same with other odds (one with overtime?): neither is «the only one»
    const name = (c) => [c.kind, c.period, c.stat, c.team, c.unit, c.line].join('|');
    for (const c of markets) if (c.only && markets.some((o) => o !== c && !o.reg && name(o) === name(c))) c.only = false;
    return { ev, markets };
  }

  // ---------- requests ----------

  const cache = new Map();                                  // brand|event -> { ts, ev, offers }
  const found = new Map();                                  // brand|match -> { ts, id }
  const io = { fetch: (...a) => fetch(...a), wait: (ms) => new Promise((r) => setTimeout(r, ms)), now: () => Date.now() };
  const house = { kambi: { paused: 0, last: 0, gap: GAP }, luckia: { paused: 0, last: 0, gap: LUCKIA_GAP }, pokerstars: { paused: 0, last: 0, gap: GAP } };
  class Wait extends Error {}

  async function ask(h, url) {
    if (io.now() < h.paused) throw new Wait('la casa pide esperar');
    const gap = h.last + h.gap - io.now();
    if (gap > 0) await io.wait(gap);
    h.last = io.now();
    const r = await io.fetch(url, { credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer' });
    if (r.status === 429 || r.status === 403 || r.status === 503) { h.paused = io.now() + BACKOFF; throw new Wait('la casa pide esperar'); }
    if (r.status !== 404 && !r.ok) throw new Error('la casa responde ' + r.status);
    return r;
  }
  async function get(path, term) {
    const r = await ask(house.kambi, API + path + '?' + QS + (term ? '&term=' + encodeURIComponent(term) : ''));
    return r.status === 404 ? null : r.json();              // 404: "No bet offers found"
  }

  // Luckia: OddsHub's own link, if it goes to a match (its number is what counts:
  // the site itself writes the name in more than one way)
  function luckiaLink(href) {
    let u;
    try { u = new URL(href); } catch (e) { return null; }
    if (!/^(apuestas|www)\.luckia\.es$/i.test(u.hostname)) return null;
    const m = u.pathname.match(/^\/apuestas\/(?:[\w%.-]+\/)*[\w%.-]+\/(\d{5,})\/?$/);
    return m && /\/eventos\//.test(u.pathname) ? { id: m[1], url: 'https://apuestas.luckia.es' + u.pathname.replace(/\/?$/, '/') + (/feedProviderId=\d+/.test(u.search) ? '?' + u.search.match(/feedProviderId=\d+/)[0] : '') } : null;
  }
  async function loadLuckia(list) {
    for (const x of new Map(list.map((y) => [y.id, y])).values()) {
      const key = 'luckia|' + x.id, old = cache.get(key);
      if (old && old.ts > io.now() - FRESH) continue;
      const r = await ask(house.luckia, x.url);
      if (r.status === 404) { cache.set(key, { ts: io.now(), ev: null, markets: [] }); continue; }
      if (r.url && !r.url.includes('/' + x.id)) { cache.set(key, { ts: io.now(), why: 'la casa ya no abre ese partido' }); continue; }
      const html = await r.text(), p = luckiaPage(html);
      // a page that is not the match's (a check of who is there, or drawn another way)
      if (!p.any && /challenge-form|cf-chl|just a moment/i.test(html)) { house.luckia.paused = io.now() + BACKOFF; throw new Wait('la casa pide esperar'); }
      cache.set(key, p.ev ? { ts: io.now(), ev: p.ev, markets: p.markets } : { ts: io.now(), why: p.any ? 'no leo los equipos en la casa' : 'la página del partido no trae cuotas' });
    }
  }

  // PokerStars: ".../eventos-deportivos/<sport>/<competition>/<match>" -> its number
  function psLink(href) {
    let u;
    try { u = new URL(href); } catch (e) { return null; }
    const m = /(^|\.)pokerstars\.es$/i.test(u.hostname) && u.pathname.toLowerCase().match(/^\/apuestas-deportivas\/(?:en-directo\/)?eventos-deportivos\/([\w-]+)\/([\w-]+)\/([\w-]+)\/?$/);
    return m ? { sport: m[1], comp: m[2], slug: m[3], id: m.slice(1).join('/') } : null;
  }
  const lists = new Map();                                  // PokerStars' lists -> { ts, ... }
  async function psAsk(path) {
    const r = await ask(house.pokerstars, PS_API + path + 'offerId=0');
    if (r.status === 404) return null;
    try { return JSON.parse(await r.text()); } catch (e) { throw new Error('la casa responde otra cosa'); }
  }
  async function psList(key, path, keep, has, pick) {
    const old = lists.get(key), age = old ? io.now() - old.ts : Infinity;
    if (age < keep && (has(old.data) || age < 5 * 60e3)) return old.data;
    const data = pick(await psAsk(path));
    lists.set(key, { ts: io.now(), data });
    return data;
  }
  async function psKeyOf(x) {
    const comps = await psList('comps', 'alberaturaPrematch?', 6 * 3600e3, (l) => l.some((c) => c.sport === x.sport && c.slug === x.comp), (d) => {
      const sports = (d && d.disciplinaMap) || {};
      return Object.values((d && d.manifestazioneMap) || {}).map((c) => ({ key: c.key, slug: slug(c.descrizione), sport: slug((sports[c.codiceDisciplina] || {}).descrizione || '') }));
    });
    for (const c of comps.filter((y) => y.sport === x.sport && y.slug === x.comp)) {
      const evs = await psList('evs|' + c.key, 'schedaManifestazione/0/' + c.key + '?', 30 * 60e3, (l) => l.some((e) => e.slug === x.slug), (d) => ((d && d.avvenimentoFeList) || []).map((e) => ({ key: e.key, slug: slug(e.descrizione),
        homeName: (e.firstCompetitor || {}).description || '', awayName: (e.secondCompetitor || {}).description || '' })));
      const t = teamsOf(x.r.match), near = t ? evs.filter((e) => orient(t, e, true) === 'home') : [];
      const hit = evs.find((e) => e.slug === x.slug) || (near.length === 1 ? near[0] : null);
      if (hit) return hit.key;
    }
    return null;
  }
  async function loadPoker(list) {
    for (const x of new Map(list.map((y) => [y.id, y])).values()) {
      const key = 'pokerstars|' + x.id, old = cache.get(key);
      if (old && old.ts > io.now() - FRESH) continue;
      const id = await psKeyOf(x), GONE = 'PokerStars ya no lo tiene entre los partidos por jugar';
      if (!id) { cache.set(key, { ts: io.now(), why: GONE }); continue; }
      const p = psEvent(await psAsk('v1/eventDetail/' + id + '?metaTplEnabled=true&'));
      cache.set(key, p ? { ts: io.now(), ...p } : { ts: io.now(), why: GONE });
    }
  }

  async function load(brand, ids) {
    const need = ids.filter((id) => !((cache.get(brand + '|' + id) || { ts: 0 }).ts > io.now() - FRESH));
    for (let i = 0; i < need.length; i += PER_CALL) {
      const part = need.slice(i, i + PER_CALL);
      const j = await get(brand + '/betoffer/event/' + part.join(',') + '.json');
      for (const id of part) {
        const ev = j && (j.events || []).find((e) => String(e.id) === id);
        cache.set(brand + '|' + id, { ts: io.now(), ev: ev || null, offers: ev ? j.betOffers.filter((b) => String(b.eventId) === id) : [] });
      }
    }
    for (const [k, v] of cache) if (v.ts < io.now() - 20 * 60e3) cache.delete(k);
  }

  // A link without the event's id: by the teams' names.
  async function search(brand, match) {
    const key = brand + '|' + match, old = found.get(key);
    if (old && old.ts > io.now() - (old.id ? 6 * 3600e3 : 15 * 60e3)) return old.id;
    const t = teamsOf(match);
    let id = null;
    if (t) {
      const r = await participants(brand, t.home);
      for (const path of r.slice(0, 2)) {
        const j = await get(brand + '/listView' + path + '.json');
        const hits = ((j && j.events) || []).map((e) => e.event).filter((e) => e.homeName && e.awayName && orient(t, e, true));
        if (hits.length === 1) { id = String(hits[0].id); break; }
      }
    }
    found.set(key, { ts: io.now(), id });
    return id;
  }
  async function participants(brand, name) {
    const j = await get(brand + '/term/search.json', tokens(name).join(' '));   // without FC, AS…
    return ((j && j.resultTerms) || []).filter((x) => x.type === 'PARTICIPANT' && alike(x.englishName, name) >= 0.99 && kindOf(x.englishName) === kindOf(name)).map((x) => x.id);
  }

  // rows: [{ key, book, href, id, match, bet, market, price }] -> { key: result }
  async function check(rows) {
    const out = {}, todo = [];
    for (const r of rows) {
      const brand = brandOf(r.book);
      if (!brand) { out[r.key] = { state: 'unknown', why: 'casa que aún no compruebo', house: false }; continue; }
      const b = parseBet(r.bet, r.market, r.match);
      if (b.why) { out[r.key] = { state: 'unknown', why: b.why }; continue; }
      if (brand === 'luckia' || brand === 'pokerstars') {
        const l = brand === 'luckia' ? luckiaLink(r.href) : psLink(r.href);
        if (l) todo.push({ r, b, brand, ...l }); else out[r.key] = { state: 'unknown', why: 'el enlace de OddsHub no lleva al partido (' + String(r.href || 'sin enlace').replace(/^https?:\/\//, '').slice(0, 90) + ')' };
        continue;
      }
      todo.push({ r, b, brand, id: r.id || (String(r.href || '').match(/(?:^|\D)(1\d{9})(?!\d)/) || [])[1] || null });
    }
    const fail = (list, e) => {
      const why = e instanceof Wait ? e.message : /^la casa/.test(e.message) ? e.message : 'no he podido conectar con la casa';
      for (const x of list) if (!out[x.r.key]) out[x.r.key] = { state: 'unknown', why };
    };
    await Promise.all([...new Set(todo.map((x) => x.brand))].map(async (brand) => {
      const mine = todo.filter((x) => x.brand === brand);
      try {
        if (brand === 'luckia') await loadLuckia(mine);
        else if (brand === 'pokerstars') await loadPoker(mine);
        else {
          for (const x of mine) if (!x.id) { x.id = await search(brand, x.r.match); x.byName = true; }
          await load(brand, [...new Set(mine.map((x) => x.id).filter(Boolean))]);
        }
      } catch (e) { fail(mine.filter((x) => !x.id || !((cache.get(brand + '|' + x.id) || { ts: 0 }).ts > io.now() - FRESH)), e); }
      for (const x of mine) if (!out[x.r.key]) out[x.r.key] = judge(x, brand);
    }));
    for (const k of Object.keys(out)) out[k].ts = io.now();
    return out;
  }
  function judge(x, brand) {
    if (!x.id) return { state: 'unknown', why: 'no encuentro el partido en la casa' };
    const c = cache.get(brand + '|' + x.id);
    if (!c) return { state: 'unknown', why: 'no he podido leer el partido' };
    if (c.why) return { state: 'unknown', why: c.why };
    if (!c.ev) return { state: 'gone', why: 'la casa ya no ofrece el partido' };
    if (c.ev.state && c.ev.state !== 'NOT_STARTED') return { state: 'started', why: 'el partido ya ha empezado' };
    const ours = orient(teamsOf(x.r.match), c.ev, x.byName);
    if (!ours) return { state: 'unknown', why: 'los equipos no cuadran con los de la casa' };
    return c.markets ? seek(x.b, c.ev.sport, c.markets, ours, x.r.price) : find(x.b, c.ev, c.offers, ours, x.r.price);
  }

  return { check, parseBet, parseOffer, find, seek, parseTitle, luckiaPage, luckiaLink, psTitle, psEvent, psLink, orient, alike, brandOf, same, io, reset: () => { cache.clear(); found.clear(); lists.clear(); for (const h of Object.values(house)) h.paused = h.last = 0; } };
})();
if (typeof module !== 'undefined') module.exports = OHCheck;
