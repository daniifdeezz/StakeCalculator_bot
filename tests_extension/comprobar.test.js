// Do OddsHub's odds still stand at the casa: the rules (comprobar.js) and the marks on the table.
const test = require('node:test'), assert = require('node:assert');
const C = require('../oddshub-stake-extension/comprobar.js');

const M = 'Slask Wroclaw v AS Monaco';
const ev = { id: 1027960786, sport: 'FOOTBALL', homeName: 'Śląsk Wrocław', awayName: 'Monaco', state: 'NOT_STARTED' };
const offer = (label, type, outs, eventId = ev.id) => ({ eventId, criterion: { englishLabel: label }, betOfferType: { englishName: type },
  outcomes: outs.map(([t, odds, line, participant, status = 'OPEN']) => ({ type: t, odds, line, participant, status })) });
const FOOT = [
  offer('Full Time', 'Match', [['OT_ONE', 2380], ['OT_CROSS', 3650], ['OT_TWO', 2550]]),
  offer('Full Time - 2UP', 'Match', [['OT_ONE', 9000], ['OT_TWO', 9000]]),
  offer('Half Time', 'Match', [['OT_ONE', 2800], ['OT_CROSS', 2500], ['OT_TWO', 2950]]),
  offer('Draw No Bet', 'Match', [['OT_ONE', 1800], ['OT_TWO', 1930]]),
  offer('3-Way Handicap', '3-Way Handicap', [['OT_ONE', 4100, -1000], ['OT_TWO', 1530, -1000]]),
  offer('Asian Handicap', 'Asian Handicap', [['OT_UNTYPED', 1360, 750, 'Śląsk Wrocław'], ['OT_UNTYPED', 3000, -750, 'Monaco']]),
  offer('Total Goals', 'Over/Under', [['OT_OVER', 1130, 1500], ['OT_UNDER', 6250, 1500]]),
  offer('Total Goals - 0:00-14:59', 'Over/Under', [['OT_OVER', 2480, 500]]),
  offer('Total Goals by Monaco', 'Over/Under', [['OT_OVER', 2100, 1500], ['OT_UNDER', 1700, 1500]]),
  offer('Total Corners', 'Over/Under', [['OT_OVER', 1500, 9500], ['OT_UNDER', 2380, 9500, undefined, 'SUSPENDED']]),
  offer('Total Goals - 1st Half', 'Over/Under', [['OT_OVER', 1220, 500]]),
];
const go = (bet, market, price = 2, offers = FOOT, e = ev, ours = 'home') => {
  const b = C.parseBet(bet, market, M);
  return b.why ? b : C.find(b, e, offers, ours, price);
};

test('apuestas de OddsHub contra los mercados de la casa', () => {
  const odds = (...a) => go(...a).odds;
  assert.equal(odds('AS Monaco to win', 'ML'), 2.55);
  assert.equal(odds('AS Monaco to win (Half Time)', 'ML HT'), 2.95);
  assert.equal(odds('Draw', 'ML'), 3.65);
  assert.equal(odds('AS Monaco (Draw No Bet)', 'Draw No Bet'), 1.93);
  assert.equal(odds('AS Monaco -0.75 (Asian Handicap)', 'Spread'), 3);
  assert.equal(odds('Slask Wroclaw +0.75 (Asian Handicap)', 'Spread'), 1.36);
  assert.equal(odds('Under 1.5', 'Totals'), 6.25);
  assert.equal(odds('Over 0.5 (1st Half)', 'Totals HT'), 1.22);
  assert.equal(odds('AS Monaco Over 1.5', 'Team Totals'), 2.1);
  assert.equal(odds('Over 9.5 Corners', 'Corners Totals'), 1.5);
  assert.equal(odds('AS Monaco to win', 'ML', 2, FOOT, ev, 'away'), 2.38); // the feed has them the other way round
});
test('quitadas, suspendidas y lo que no se sabe', () => {
  assert.equal(go('Under 9.5 Corners', 'Corners Totals').state, 'suspended');
  assert.equal(go('Over 2.5', 'Totals').state, 'gone');
  assert.equal(go('AS Monaco -1 (Asian Handicap)', 'Spread').state, 'gone');
  assert.equal(go('Over 4.5 Bookings', 'Bookings Totals').state, 'unknown');
  for (const [b, m] of [['Pelle Larsson (Points) Over 13.5', 'Player Props'], ['AS Monaco -1 (European Handicap)', 'Spread'],
    ['AS Monaco or Draw', 'Double Chance'], ['Over 10.5 Shots', 'Shots Totals'], ['Otro Equipo to win', 'ML'], ['AS Monaco to win to nil', 'ML'], ['', '']]) {
    assert.ok(C.parseBet(b, m, M).why, b);
  }
});
test('hockey: con prórroga salvo que ponga tiempo reglamentario', () => {
  const h = { ...ev, sport: 'ICE_HOCKEY' };
  const off = [offer('Match Odds - Regular Time', 'Match', [['OT_ONE', 1900], ['OT_CROSS', 4200], ['OT_TWO', 3100]]),
    offer('Moneyline - Including Overtime and penalty shootout', 'Match', [['OT_ONE', 1530, null, 'Śląsk Wrocław'], ['OT_TWO', 2300, null, 'Monaco']]),
    offer('Puck Line - Regular Time', 'Handicap', [['OT_ONE', 3500, -2500, 'Śląsk Wrocław'], ['OT_TWO', 1250, 2500, 'Monaco']])];
  assert.equal(go('AS Monaco to win', 'ML', 2, off, h).odds, 2.3);
  assert.equal(go('AS Monaco to win (Regulation Time)', 'ML Regulation', 2, off, h).odds, 3.1);
  assert.equal(go('AS Monaco +2.5 (Asian Handicap) (Regulation Time)', 'Spread Regulation', 2, off, h).odds, 1.25);
  assert.equal(go('AS Monaco +2.5 (Asian Handicap)', 'Spread', 2, off, h).state, 'unknown');
});
test('tenis: juegos o sets', () => {
  const off = [offer('Game Handicap', 'Handicap', [['OT_ONE', 1650, -1500]]), offer('Set Handicap', 'Handicap', [['OT_ONE', 2400, -1500]])];
  assert.equal(go('Slask Wroclaw -1.5', 'Spread', 2.4, off).odds, 2.4);
  assert.equal(go('Slask Wroclaw -1.5', 'Spread', 2, off).state, 'unknown');
  assert.equal(go('Slask Wroclaw -1.5 (Games)', 'Spread', 2, off).odds, 1.65);
});
test('equipos', () => {
  const o = (m, h, a, strict) => { const [home, away] = m.split(' v '); return C.orient({ home, away }, { homeName: h, awayName: a }, strict); };
  assert.equal(o('Manchester City v Manchester United', 'Manchester United', 'Manchester City'), 'away');
  assert.equal(o('St. Truidense VV v KRC Genk', 'Sint-Truidense', 'Genk'), 'home');
  assert.equal(o('Lyon v Paris', 'Roma', 'Lazio'), null);
  assert.equal(o('Lyon (W) v Paris (W)', 'Lyon', 'Paris', true), null);
});

// check(): the requests
function feed(handler) {
  C.reset(); const calls = []; let now = 1e12;
  C.io.now = () => now; C.io.wait = async (ms) => { now += ms; };
  C.io.fetch = async (u, opt) => { calls.push(u); assert.equal(opt.credentials, 'omit'); const [status, body] = handler(u); return { status, ok: status === 200, json: async () => body }; };
  return { calls, later: (ms) => { now += ms; } };
}
const row = (key, x) => ({ key, book: 'PAF ES', href: 'https://www.paf.es/apuestas#/event/1027960786', match: M, bet: 'AS Monaco to win', market: 'ML', price: 2.55, ...x });
test('una petición por partido y casa; sin repetir enseguida', async () => {
  const f = feed(() => [200, { events: [ev], betOffers: FOOT }]);
  const r = await C.check([row('a'), row('b', { book: 'Speedybet ES', bet: 'Under 1.5', market: 'Totals' }), row('c', { book: 'Betfair ES' })]);
  assert.equal(r.a.odds, 2.55); assert.equal(r.b.odds, 6.25); assert.equal(r.c.state, 'unknown');
  await C.check([row('a')]);
  assert.equal(f.calls.length, 1);
  f.later(60e3); await C.check([row('a')]);
  assert.equal(f.calls.length, 2);
});
test('partido retirado, empezado, red caída y espera', async () => {
  feed(() => [404, null]);
  assert.equal((await C.check([row('a')])).a.state, 'gone');
  feed(() => [200, { events: [{ ...ev, state: 'STARTED' }], betOffers: FOOT }]);
  assert.equal((await C.check([row('a')])).a.state, 'started');
  feed(() => [500, null]);
  assert.equal((await C.check([row('a')])).a.state, 'unknown');
  const f = feed(() => [429, null]);
  assert.equal((await C.check([row('a')])).a.state, 'unknown');
  await C.check([row('a')]);
  assert.equal(f.calls.length, 1);
});
test('enlace sin id: busca por los equipos', async () => {
  feed((u) => u.includes('/term/search') ? [200, { resultTerms: [{ type: 'PARTICIPANT', id: '/football/all/all/slask', englishName: 'Śląsk Wrocław' }] }]
    : u.includes('/listView/') ? [200, { events: [{ event: ev }, { event: { ...ev, id: 5, awayName: 'Legia' } }] }] : [200, { events: [ev], betOffers: FOOT }]);
  assert.equal((await C.check([row('a', { href: 'https://www.paf.es/' })])).a.odds, 2.55);
});

// On OddsHub's table, with the real extension in Chromium.

// Luckia's match page, as it writes it
const lkPick = (code, odds, name = '', cls = '') => `<div class="lp-offer__pick pick bet-pick ${cls}" data-bet-offer-id="87258063" data-pick="${code}" data-feed-provider-id="1">
  ${name ? `<div class="lp-offer__pick-heading pick-title"> ${name} </div>` : ''}<div class="lp-offer__pick-content pick-value"> <span class="lp-offer__pick-content-text">${odds}</span> </div> </div>`;
const lkLine = (l) => `<div class="lp-offer__pick lp-offer__pick-heading"> <div class="lp-offer__pick-heading pick-title"> &nbsp; </div> <div class="lp-offer__sbv-content"> <span class="lp-offer__pick-content-text"> ${l} </span> </div> </div>`;
const lkMarket = (title, inner) => `<div class="lp-offers__item lp-offer offer-type" data-bettypeid="3000100100000" data-betoffer-rows="1"> <span class="lp-offer__heading-title offer-type-title"> ${title} </span>
  <div class="lp-offer__content"> <div class="lp-offer__picks-group "> ${inner} </div> </div> </div>`;
const LK = '<div class="lp-offers__list">' + [
  lkMarket('1X2', lkPick('1', '5,00', 'Slask Wroclaw') + lkPick('X', '4,00', 'Empate') + lkPick('2', '1,67', 'AS Monaco')),
  lkMarket('Menos/Más goles', lkLine('1.5') + lkPick('Under', '3,75', 'Menos') + lkPick('Over', '1,26', 'Más') + lkLine('2.5') + lkPick('Under', '1,97') + lkPick('Over', '-', '', 'disabled')),
  lkMarket('Ganador sin empate', lkPick('1', '3,70', 'Slask Wroclaw') + lkPick('2', '1,23', 'AS Monaco')),
  lkMarket('1X2 - Hándicap 1:0', lkPick('1', '2,20', 'Slask Wroclaw') + lkPick('X', '3,55', 'Empate') + lkPick('2', '2,61', 'AS Monaco')),
  lkMarket('Hándicap', lkLine('-0.5') + lkPick('1', '4,40', 'Slask Wroclaw') + lkLine('+0.5') + lkPick('2', '1,18', 'AS Monaco')),
  lkMarket('1ª Mitad Menos/Más goles (Equipo visitante)', lkLine('0.5') + lkPick('Under', '2,08', 'Menos') + lkPick('Over', '1,66', 'Más')),
  lkMarket('Menos/Más 3.5 corners - Equipo local', lkPick('Under', '2,08', 'Menos 3.5') + lkPick('Over', '1,67', 'Más 3.5')),
].join('') + '</div>';
const LINK = 'https://apuestas.luckia.es/apuestas/eventos/polonia-slask-monaco/12554579/?feedProviderId=1';
const lk = (k, bet, market, o = {}) => ({ key: k, book: 'Luckia ES', href: LINK, id: null, match: M, bet, market, price: 2, ...o });
const site = (status, html, url) => {
  let t = 1e12; const calls = []; C.reset();
  C.io.now = () => t; C.io.wait = async (ms) => { t += ms; };
  C.io.fetch = async (u, opt) => { calls.push([u, opt, t]); return { status, ok: status < 400, url: url || u, text: async () => html }; };
  return calls;
};

test('Luckia: lee la página del partido', async () => {
  const calls = site(200, LK);
  const r = await C.check([lk('ml', 'AS Monaco to win', 'ML'), lk('o', 'Under 2.5', 'Totals'), lk('dnb', 'AS Monaco (Draw No Bet)', 'Draw No Bet'), lk('h', 'AS Monaco +0.5 (Asian Handicap)', 'Spread'),
    lk('h1', 'Slask Wroclaw -0.5 (Asian Handicap)', 'Spread'), lk('no', 'AS Monaco -0.5 (Asian Handicap)', 'Spread'), lk('sus', 'Over 2.5', 'Totals'), lk('q', 'Over 9.5 Corners', 'Corners Totals')]);
  assert.deepEqual([r.ml.odds, r.o.odds, r.dnb.odds, r.h.odds, r.h1.odds], [1.67, 1.97, 1.23, 1.18, 4.4]);
  assert.deepEqual([r.no.state, r.sus.state, r.q.state], ['gone', 'suspended', 'unknown']);
  assert.equal(calls.length, 1);
  assert.equal(calls[0][1].credentials, 'omit');
});
test('Luckia: nombres de mercado', () => {
  const t = (x) => { const c = C.parseTitle(x); return c && [c.kind, c.period, c.stat, c.team, c.line, c.ot].join(' '); };
  assert.equal(t('Menos/Más 168.5 puntos (incl. prórroga)'), 'TOTAL    168.5 true');
  assert.equal(t('Hándicap puntos -1.5 (incl. prórroga)'), 'SPREAD    -1.5 true');
  assert.equal(t('Ganador del partido (incl. prórroga)'), 'ML     true');
  assert.equal(t('2ª mitad Hándicap'), 'SPREAD H2    false');
  assert.equal(t('Menos/Más corners - Equipo visitante'), 'TOTAL  corners away  false');
  for (const x of ['1X2 - Hándicap 1:0', '1X2 y Menos/Más goles', 'Hándicap 0:1', 'Jugador - Tiros (incl. Prórroga)', 'Doble oportunidad', '1X2 de los primeros 10 minutos del partido', 'Mitad con más goles', 'Corners - 1X2']) assert.equal(C.parseTitle(x), null, x);
});
test('Luckia: baloncesto con la línea en el nombre (la del local)', () => {
  const p = C.luckiaPage(lkMarket('Hándicap puntos 1.5 (incl. prórroga)', lkPick('1', '1,90', 'Lyon') + lkPick('2', '1,80', 'Paris')) + lkMarket('Hándicap puntos', lkLine('0 / -0.5') + lkPick('1', '2,00') + lkPick('2', '1,70')));
  assert.equal(p.markets.length, 1);                       // the second one's line is not understood
  assert.deepEqual(p.markets[0].outs.map((o) => [o.pick, o.line]), [['home', 1.5], ['away', -1.5]]);
  const b = C.parseBet('Paris -1.5 (Asian Handicap)', 'Spread', 'Lyon v Paris');
  assert.equal(C.seek(b, p.ev.sport, p.markets, 'home', 2).odds, 1.8);
});
test('Luckia: enlace sin partido, rechazo, comprobación y otro partido', async () => {
  let calls = site(200, LK);
  const r = await C.check([lk('a', 'AS Monaco to win', 'ML', { href: 'https://apuestas.luckia.es/apuestas/' }), lk('b', 'AS Monaco to win', 'ML', { href: 'https://malo.example/apuestas/eventos/x/12554579/' })]);
  assert.match(r.a.why, /no lleva al partido \(apuestas\.luckia\.es/); assert.equal(r.b.state, 'unknown'); assert.equal(calls.length, 0);
  for (const [st, html] of [[403, ''], [200, '<title>Just a moment...</title><form id="challenge-form">']]) {
    calls = site(st, html);
    assert.equal((await C.check([lk('a', 'AS Monaco to win', 'ML')])).a.state, 'unknown');
    await C.check([lk('a', 'AS Monaco to win', 'ML')]);
    assert.equal(calls.length, 1);
  }
  site(200, LK, 'https://apuestas.luckia.es/apuestas/');
  assert.equal((await C.check([lk('a', 'AS Monaco to win', 'ML')])).a.state, 'unknown');
  site(200, LK);
  assert.equal((await C.check([lk('a', 'Lyon to win', 'ML', { match: 'Lyon v Paris' })])).a.state, 'unknown');
  calls = site(200, LK);
  await C.check([lk('a', 'AS Monaco to win', 'ML'), lk('b', 'AS Monaco to win', 'ML', { href: LINK.replace('12554579', '12554580') })]);
  assert.ok(calls[1][2] - calls[0][2] >= 3000);
});
// PokerStars' feed, as its page reads it
const PS_HREF = 'https://www.pokerstars.es/apuestas-deportivas/eventos-deportivos/futbol/inglaterra-championship/slask-wroclaw-as-monaco';
function psFeed(markets, { sport = 1, at = 2e12, live = false } = {}) {
  const E = '1-5026270', scommessaMap = {}, infoAggiuntivaMap = {};
  markets.forEach(([market, info, outs, st = 1], n) => {
    scommessaMap[E + '-' + n] = { key: E + '-' + n, descrizione: market, stato: 1 };
    infoAggiuntivaMap[E + '-' + n + '-0'] = { key: E + '-' + n + '-0', descrizione: info, soglia: '', stato: st, esitoList: outs.map(([descrizione, quota], k) => ({ codiceEsito: k + 1, descrizione, quota, stato: 1 })) };
  });
  const a = { key: E, descrizione: 'Slask Wroclaw - AS Monaco', data: new Date(at).toISOString(), live, codiceDisciplina: sport, firstCompetitor: { description: 'Slask Wroclaw' }, secondCompetitor: { description: 'AS Monaco' } };
  return (u) => (/alberaturaPrematch/.test(u) ? { disciplinaMap: { 1: { descrizione: 'FÚTBOL' }, 6: { descrizione: 'HOCKEY SOBRE HIELO' } },
    manifestazioneMap: { '6-9': { key: '6-9', codiceDisciplina: 6, descrizione: 'Inglaterra - Championship' }, '1-1': { key: '1-1', codiceDisciplina: 1, descrizione: ' Inglaterra - Championship' } } }
    : /schedaManifestazione\/0\/1-1\?/.test(u) ? { avvenimentoFeList: [a] } : /v1\/eventDetail\/1-5026270\?/.test(u) ? { avvenimentoFe: a, scommessaMap, infoAggiuntivaMap } : {});
}
const OU = (a, b) => [['MENOS DE', a], ['MÁS DE', b]];
const PS_FOOT = [['RESULTADO DEL PARTIDO', 'RESULTADO DEL PARTIDO', [['1', 500], ['X', 400], ['2', 167]]], ['ENFRENTAMIENTO DIRECTO', 'ENFRENTAMIENTO DIRECTO', [['1', 300], ['2', 125]]],
  ['MÁS/MENOS DE', 'MÁS/MENOS DE 2.5', OU(197, 181)], ['MÁS/MENOS DE', 'MÁS/MENOS DE 3.5', OU(140, 280), 2],
  ['MÁS/MENOS DE PUNTOS POR TARJETAS', 'MÁS/MENOS DE 4.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)', OU(185, 190)],
  ['EQUIPO 1: PUNTOS POR TARJETAS', 'EQUIPO 1: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)', OU(130, 325)],
  ['MÁS/MENOS DE CÓRNERS', 'MÁS/MENOS DE 9.5 CÓRNERS', OU(190, 185)], ['TIEMPO 1 - MÁS/MENOS', 'MÁS/MENOS DE 0.5 - TIEMPO 1', OU(300, 136)]];
const psRow = (key, bet, market, o = {}) => ({ key, book: 'PokerStars ES', href: PS_HREF, match: M, bet, market, price: 2, ...o });
function psSite(answer, status = 200) {
  let t = 1e12; const calls = []; C.reset();
  C.io.now = () => t; C.io.wait = async (ms) => { t += ms; };
  C.io.fetch = async (u, opt) => { calls.push([u, opt]); return { status, ok: status < 400, url: u, text: async () => JSON.stringify(answer(u)) }; };
  return { calls, later: (ms) => { t += ms; } };
}

test('PokerStars: del enlace al partido, y sus mercados', async () => {
  const f = psSite(psFeed(PS_FOOT));
  const r = await C.check([psRow('ml', 'AS Monaco to win', 'ML'), psRow('x', 'Draw', 'ML'), psRow('o', 'Over 2.5', 'Totals'), psRow('s', 'Over 3.5', 'Totals'), psRow('gone', 'Over 5.5', 'Totals'),
    psRow('c', 'Over 4.5 Bookings', 'Bookings Totals'), psRow('ct', 'Slask Wroclaw Over 2.5 Bookings', 'Bookings Team Totals'), psRow('k', 'Under 9.5 Corners', 'Corners Totals'), psRow('ht', 'Over 0.5 (1st Half)', 'Totals HT'), psRow('q', 'AS Monaco (Draw No Bet)', 'Draw No Bet')]);
  assert.deepEqual(['ml', 'x', 'o', 'c', 'ct', 'k', 'ht'].map((k) => r[k].odds), [1.67, 4, 1.81, 1.9, 3.25, 1.9, 1.36]);
  assert.deepEqual([r.s.state, r.gone.state, r.q.state], ['suspended', 'gone', 'unknown']);
  assert.equal(f.calls.length, 3);
  assert.ok(f.calls.every(([u, o]) => o.credentials === 'omit' && u.startsWith('https://betting.pokerstars.es/')));
  f.later(180e3); await C.check([psRow('ml', 'AS Monaco to win', 'ML')]);
  assert.equal(f.calls.length, 4);                         // the lists are kept
});
test('PokerStars: nombres de mercado', () => {
  const t = (i, m = i, sp = 'FOOTBALL') => { const c = C.psTitle(i, m, sp); return c && [c.kind, c.period, c.stat, c.team, c.line].join(' '); };
  assert.equal(t('ENFRENTAMIENTO DIRECTO CON HÁNDICAP (-27.5)', undefined, 'BASKETBALL'), 'SPREAD    -27.5');
  assert.equal(t('MÁS/MENOS DE 168.5', 'MÁS/MENOS DE', 'BASKETBALL'), 'TOTAL    168.5');
  assert.equal(t('GANADOR - RESULTADO', undefined, 'BASKETBALL'), 'ML    ');
  assert.equal(t('PERIODO 1: (3 OPCIONES)', 'PERIODO 4 - RESULTADO', 'ICE_HOCKEY'), 'ML P1   ');
  assert.equal(t('MÁS/MENOS DE 1.5 PRIMER TIEMPO', 'MÁS/MENOS DE'), 'TOTAL H1   1.5');
  assert.equal(t('MÁS/MENOS DE 3 TIEMPO 2'), 'TOTAL H2   3');
  for (const [i, m, sp] of [['MÁS/MENOS DE 1.5', 'TOTAL DE GOLES EN EL PERIODO - MÁS/MENOS DE', 'ICE_HOCKEY'], ['MÁS/MENOS DE 40.5 - PERIODO 1', '', 'BASKETBALL'], ['MÁS/MENOS DE 1.5', 'GOLES EQUIPO LOCAL'], ['MÁS/MENOS DE 4.5', 'TARJETAS'],
    ['MÁS/MENOS DE 1.5', 'TIROS A PUERTA JUGADOR'], ['DOBLE OPORTUNIDAD', 'DOBLE OPORTUNIDAD'], ['1X2 Y MÁS/MENOS DE 2.5', ''], ['PRIMER GOLEADOR', '']]) assert.equal(t(i, m, sp), null, i + ' / ' + m);
});
test('PokerStars: hándicap (la línea es la del local) y prórroga', () => {
  const p = C.psEvent(psFeed([['HÁNDICAP', 'ENFRENTAMIENTO DIRECTO CON HÁNDICAP (23.5)', [['1', 190], ['2', 180]]], ['H', '(3 OPCIONES) HÁNDICAP (1)', [['1', 148], ['X', 650], ['2', 310]]]], { sport: 2 })('/v1/eventDetail/1-5026270?'));
  assert.equal(p.markets.length, 1);
  const go2 = (bet) => C.seek(C.parseBet(bet, 'Spread', M), p.ev.sport, p.markets, 'home', 2);
  assert.equal(go2('AS Monaco -23.5 (Asian Handicap)').odds, 1.8);
  assert.equal(go2('AS Monaco +23.5 (Asian Handicap)').state, 'gone');
  // hockey: with a draw it is regular time; without, the whole match
  const h = C.psEvent(psFeed([['RESULTADO DEL PARTIDO - HOCKEY SOBRE HIELO', 'RESULTADO DEL PARTIDO - HOCKEY SOBRE HIELO', [['1', 130], ['X', 550], ['2', 750]]], ['ENFRENTAMIENTO DIRECTO', 'ENFRENTAMIENTO DIRECTO', [['1', 118], ['2', 425]]]], { sport: 6 })('/v1/eventDetail/1-5026270?'));
  const ml = (bet, mk) => C.seek(C.parseBet(bet, mk, M), h.ev.sport, h.markets, 'home', 2).odds;
  assert.equal(ml('AS Monaco to win', 'ML'), 4.25); assert.equal(ml('AS Monaco to win (Regulation Time)', 'ML Regulation'), 7.5);
});
test('PokerStars: sin partido, empezado, otro enlace y rechazo', async () => {
  const one = async (o) => (await C.check([psRow('a', 'AS Monaco to win', 'ML', o)])).a;
  psSite(psFeed(PS_FOOT)); assert.match((await one({ href: PS_HREF.replace('slask-wroclaw-as-monaco', 'lyon-paris'), match: 'Lyon v Paris', bet: 'Lyon to win' })).why, /por jugar/);
  psSite(psFeed(PS_FOOT, { at: 1 })); assert.equal((await one()).state, 'started');
  let f = psSite(psFeed(PS_FOOT)); assert.match((await one({ href: 'https://www.pokerstars.es/sports/' })).why, /no lleva al partido/); assert.equal(f.calls.length, 0);
  f = psSite(() => ({}), 403); assert.equal((await one()).state, 'unknown'); await one(); assert.equal(f.calls.length, 1);
});
test('la tabla: marcas, casas juntas en una fila, resumen y apagado', async () => {
  const fs = require('node:fs'), os = require('node:os'), path = require('node:path'), { chromium } = require('playwright');
  const EXT = path.join(__dirname, '../oddshub-stake-extension'), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_co_'));
  const ctx = await chromium.launchPersistentContext(dir, { channel: 'chromium', headless: true, args: ['--disable-extensions-except=' + EXT, '--load-extension=' + EXT, '--no-proxy-server'] });
  try {
    const sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
    await sw.evaluate(([ev, offers, ps]) => {
      self.asked = []; OHCheck.io.wait = async () => {};
      OHCheck.io.fetch = async (u) => {
        const own = /pokerstars/.test(u) && Object.keys(ps).find((k) => u.includes(k));
        if (own) return { status: 200, ok: true, url: u, text: async () => JSON.stringify(ps[own]) };
        self.asked.push(u);
        return { status: 200, ok: true, json: async () => ({ events: [ev], betOffers: offers }) };
      };
    }, [ev, FOOT, Object.fromEntries(['alberaturaPrematch', 'schedaManifestazione/0/1-1?', 'v1/eventDetail/1-5026270?'].map((k) => [k, psFeed(PS_FOOT)('/' + k)]))]);
    const HREF = { 'PAF ES': 'https://www.paf.es/apuestas#event/1027960786', 'LeoVegas ES': 'https://www.leovegas.com/es-es/apuestas#event/1027960786', 'Speedybet ES': 'https://www.speedybet.es/', 'Betfair ES': 'https://www.betfair.es/', 'PokerStars ES': PS_HREF };
    const tr = (bet, mk, book, price, fair) => `<tr data-row="77|${mk}|${bet}|${book}" data-event-id="77"><td><button aria-label="Report price for ${M}">!</button>${M}</td><td><span title="${bet}">${bet}</span><span>${mk}</span></td>` +
      `<td><a data-testid="bet-at" href="${HREF[book]}" aria-label="Open bet at ${book}, opens in new tab">${book} <b data-price="${price}">${price}</b></a></td><td>fair ${fair}</td><td><button aria-label="Track: ${bet} at ${book}">+</button></td></tr>`;
    const body = '<table>' + [['AS Monaco to win', 'ML', 'PAF ES', 2.55, 2.3], ['AS Monaco to win', 'ML', 'Speedybet ES', 2.5, 2.3], ['AS Monaco to win', 'ML', 'LeoVegas ES', 2.4, 2.3], ['Slask Wroclaw to win', 'ML', 'Speedybet ES', 2.5, 2.2],
      ['Draw', 'ML', 'PAF ES', 3.8, 3.4], ['Under 7.5', 'Totals', 'PAF ES', 2, 1.8], ['AS Monaco (Draw No Bet)', 'Draw No Bet', 'Betfair ES', 2, 1.8], ['Over 4.5 Bookings', 'Bookings Totals', 'PokerStars ES', 2, 1.8]].map((r) => tr(...r)).join('') + '</table>';
    await ctx.route(/^https?:\/\//, (r) => r.fulfill({ contentType: /\/api\//.test(r.request().url()) ? 'application/json' : 'text/html; charset=utf-8', body: /\/api\//.test(r.request().url()) ? '[]' : body }));
    const p = await ctx.newPage(), errs = [];
    p.on('pageerror', (e) => errs.push(e.message));
    await p.goto('https://oddshub.io/terminal');
    const bar = p.locator('[data-osc="check-bar"]');
    await p.waitForFunction(() => /^Cuotas:/.test((document.querySelector('[data-osc="check-bar"]') || {}).textContent || ''), null, { timeout: 10000 });
    const marks = await p.$$eval('tr', (l) => l.filter((t) => t.getClientRects().length).map((t) => { const a = t.querySelector('a'); return a.dataset.oscChk + ' ' + a.dataset.oscChktone; }));
    // cards: with PokerStars' fair, not OddsHub's (+5.6%)
    const psFair = new Function(fs.readFileSync(path.join(EXT, 'cardsrule.js'), 'utf8') + ';return OHCards')().fair('over', '4.5', false, 1.8), cardsEv = ((e) => (e < 0 ? '' : '+') + e.toFixed(1) + '%')((1.9 / psFair - 1) * 100);
    assert.ok(psFair > 1.8);
    // 2.38 at 2.2: +8.2%, over the 5%. 3.65 at 3.4: +7.4%, under the 10% asked over odds of 3
    assert.deepEqual(marks, ['✓ ok', '▼ 2.38 · EV +8.2% mid', '▼ 3.65 · EV +7.4% bad', '✗ ya no está bad', '? none', '▼ 1.9 · EV ' + cardsEv + ' bad']);
    const kin = await p.$$eval('button[data-osc="kambi"]', (l) => l.map((b) => [b.dataset.oscLabel, b.dataset.oscChk, b.dataset.oscChktone, b.title]));
    assert.deepEqual(kin, [['Speedybet 2.5', '▲ 2.55 · EV +10.9%', 'ok', 'Apostar en Speedybet'], ['LeoVegas 2.4', '?', 'none', 'Apostar en LeoVegas']]);      // LeoVegas: not PAF's odds
    assert.equal(await bar.textContent(), 'Cuotas: 1 sigue · 3 bajan · 1 ya no está · 1 sin comprobar · ahora mismo ↻');
    assert.equal((await sw.evaluate(() => self.asked)).length, 1);      // one for PAF and Speedybet, no search for the link without event
    await sw.evaluate(() => chrome.storage.sync.set({ checkOdds: false }));
    await p.waitForFunction(() => !document.querySelector('[data-osc="check-bar"],[data-osc-chk],[data-osc-chktone]'), null, { timeout: 5000 });
    assert.deepEqual(errs, []);
  } finally { await ctx.close(); fs.rmSync(dir, { recursive: true, force: true }); }
});
