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
test('la tabla: marcas, casas juntas en una fila, resumen y apagado', async () => {
  const fs = require('node:fs'), os = require('node:os'), path = require('node:path'), { chromium } = require('playwright');
  const EXT = path.join(__dirname, '../oddshub-stake-extension'), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bt_co_'));
  const ctx = await chromium.launchPersistentContext(dir, { channel: 'chromium', headless: true, args: ['--disable-extensions-except=' + EXT, '--load-extension=' + EXT, '--no-proxy-server'] });
  try {
    const sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker');
    await sw.evaluate(([ev, offers]) => {
      self.asked = []; OHCheck.io.wait = async () => {};
      OHCheck.io.fetch = async (u) => {
        self.asked.push(u);
        return { status: 200, ok: true, json: async () => ({ events: [ev], betOffers: offers }) };
      };
    }, [ev, FOOT]);
    const HREF = { 'PAF ES': 'https://www.paf.es/apuestas#event/1027960786', 'LeoVegas ES': 'https://www.leovegas.com/es-es/apuestas#event/1027960786', 'Speedybet ES': 'https://www.speedybet.es/', 'Betfair ES': 'https://www.betfair.es/' };
    const tr = (bet, mk, book, price, fair) => `<tr data-row="77|${mk}|${bet}|${book}" data-event-id="77"><td><button aria-label="Report price for ${M}">!</button>${M}</td><td><span title="${bet}">${bet}</span><span>${mk}</span></td>` +
      `<td><a data-testid="bet-at" href="${HREF[book]}" aria-label="Open bet at ${book}, opens in new tab">${book} <b data-price="${price}">${price}</b></a></td><td>fair ${fair}</td><td><button aria-label="Track: ${bet} at ${book}">+</button></td></tr>`;
    const body = '<table>' + [['AS Monaco to win', 'ML', 'PAF ES', 2.55, 2.3], ['AS Monaco to win', 'ML', 'Speedybet ES', 2.5, 2.3], ['AS Monaco to win', 'ML', 'LeoVegas ES', 2.4, 2.3], ['Slask Wroclaw to win', 'ML', 'Speedybet ES', 2.5, 2.2],
      ['Draw', 'ML', 'PAF ES', 3.8, 3.4], ['Under 7.5', 'Totals', 'PAF ES', 2, 1.8], ['AS Monaco (Draw No Bet)', 'Draw No Bet', 'Betfair ES', 2, 1.8]].map((r) => tr(...r)).join('') + '</table>';
    await ctx.route(/^https?:\/\//, (r) => r.fulfill({ contentType: /\/api\//.test(r.request().url()) ? 'application/json' : 'text/html; charset=utf-8', body: /\/api\//.test(r.request().url()) ? '[]' : body }));
    const p = await ctx.newPage(), errs = [];
    p.on('pageerror', (e) => errs.push(e.message));
    await p.goto('https://oddshub.io/terminal');
    const bar = p.locator('[data-osc="check-bar"]');
    await p.waitForFunction(() => /^Cuotas:/.test((document.querySelector('[data-osc="check-bar"]') || {}).textContent || ''), null, { timeout: 10000 });
    const marks = await p.$$eval('tr', (l) => l.filter((t) => t.getClientRects().length).map((t) => { const a = t.querySelector('a'); return a.dataset.oscChk + ' ' + a.dataset.oscChktone; }));
    // 2.38 at 2.2: +8.2%, over the 5%. 3.65 at 3.4: +7.4%, under the 10% asked over odds of 3
    assert.deepEqual(marks, ['✓ ok', '▼ 2.38 · EV +8.2% mid', '▼ 3.65 · EV +7.4% bad', '✗ ya no está bad', '? none']);
    const kin = await p.$$eval('button[data-osc="kambi"]', (l) => l.map((b) => [b.dataset.oscLabel, b.dataset.oscChk, b.dataset.oscChktone, b.title]));
    assert.deepEqual(kin, [['Speedybet 2.5', '▲ 2.55 · EV +10.9%', 'ok', 'Apostar en Speedybet'], ['LeoVegas 2.4', '?', 'none', 'Apostar en LeoVegas']]);      // LeoVegas: not PAF's odds
    assert.equal(await bar.textContent(), 'Cuotas: 1 sigue · 2 bajan · 1 ya no está · 1 sin comprobar · ahora mismo ↻');
    assert.equal((await sw.evaluate(() => self.asked)).length, 1);      // one for PAF and Speedybet, no search for the link without event
    await sw.evaluate(() => chrome.storage.sync.set({ checkOdds: false }));
    await p.waitForFunction(() => !document.querySelector('[data-osc="check-bar"],[data-osc-chk],[data-osc-chktone]'), null, { timeout: 5000 });
    assert.deepEqual(errs, []);
  } finally { await ctx.close(); fs.rmSync(dir, { recursive: true, force: true }); }
});
