// "Casas y saldos": where the stake has gone historically, what is in play now,
// the balance at each bookmaker (entered by the user) and a proposal to move
// money between bookmakers so none runs dry.
//
// Sources: the OddsHub CSV export (imported here) and the rows of My Bets the
// content script saves as you browse (liveHistory, openByBook). Both are
// merged by bookmaker + event + time the bet was placed (to the minute).
'use strict';

const $ = (id) => document.getElementById(id);
const DAY = 24 * 3600 * 1000;
const PLAN_DEFAULTS = { bankroll: 100, kelly: 25, maxUnits: 2, unitValue: 0, currency: '' };
// Same bookmaker whatever the suffix OddsHub gives it ("PAF" / "PAF ES",
// "Betfair ES" / "Betfair Sportsbook": the same account).
const bookKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
// Each casa's open-bets page, where the extension shows "En juego · Saldo" and
// reads both (by bookKey).
const OPEN_BETS_URL = {
  'retabet': 'https://madrid.retabet.es/area-privada/mis-apuestas',
  'betfair': 'https://www.betfair.es/apuestas/mis-apuestas/abiertas/mb-6f70656e',
  'winamax': 'https://www.winamax.es/apuestas-deportivas/history',
  'pokerstars': 'https://www.pokerstars.es/apuestas-deportivas/',
  'luckia': 'https://www.luckia.es/apuestas/',
  'paf': 'https://www.paf.es/apuestas#/bethistory/{hoy}/open',
  'leovegas': 'https://www.leovegas.es/apuestas-deportivas#bethistory',
  'speedybet': 'https://www.speedybet.es/',
};
// Casas where the account is closed (banned): not active unless ticked again,
// so the money plan takes everything out and "Leer todas" skips them.
const CLOSED = { 'leovegas': 'cuenta cerrada' };
const STALE_MS = 24 * 3600 * 1000; // a balance not read or typed for a day is marked
const BUFFER_BETS = 5; // minimum balance in an active bookmaker: 5 bets at the max stake
const MIN_BUFFER_BETS = 2; // when money is short, down to 2

let st = {}; // everything loaded from storage

const num = (s) => parseFloat(String(s).replace(',', '.'));
const pad2 = (n) => String(n).padStart(2, '0');
const r2 = (v) => Math.round(v * 100) / 100;
const fmtU = (v) => r2(v).toFixed(2).replace(/\.?0+$/, '') + 'u';

function unitValue() {
  const p = { ...PLAN_DEFAULTS, ...(st.ohPlan || {}) };
  return p.unitValue > 0 ? p.unitValue : (st.cfg && st.cfg.unitValue) || 0;
}
function currency() {
  const p = st.ohPlan || {};
  return p.unitValue > 0 ? p.currency || '€' : (st.cfg && st.cfg.currency) || '€';
}
function maxUnits() { return { ...PLAN_DEFAULTS, ...(st.ohPlan || {}) }.maxUnits; }
const fmtM = (eur) => (Math.round(eur * 100) / 100).toFixed(2).replace(/\.00$/, '').replace('.', ',') + ' ' + currency();

// Local "YYYY-MM-DD HH:MM" of a Date (same key the content script builds).
function minuteKey(d) {
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
}
function keyDate(k) {
  const m = String(k).match(/^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$/);
  return m ? new Date(+m[1], m[2] - 1, +m[3], +m[4], +m[5]) : null;
}

// ---------- CSV ----------

function parseCSV(text) {
  const rows = [];
  let row = [], field = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (c === '"') q = false;
      else field += c;
    } else if (c === '"') q = true;
    else if (c === ',') { row.push(field); field = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field); field = '';
      if (row.some((x) => x !== '')) rows.push(row);
      row = [];
    } else field += c;
  }
  if (field !== '' || row.length) { row.push(field); rows.push(row); }
  return rows;
}

function importCSV(text) {
  const rows = parseCSV(text.replace(/^\uFEFF/, '')); // newer exports start with a BOM
  if (rows.length < 2) throw new Error('El archivo está vacío');
  const h = rows[0].map((x) => x.trim().toLowerCase());
  const c = (name) => h.indexOf(name);
  const iDate = c('date'), iEvent = c('event'), iBook = c('bookmaker'), iStake = c('stake'), iRes = c('result'), iPL = c('profit');
  const iOdds = c('odds'), iCF = c('closing fair'), iSport = c('sport'), iMkt = c('market');
  if ([iDate, iEvent, iBook, iStake].some((i) => i < 0)) throw new Error('No parece un CSV de OddsHub (faltan Date, Event, Bookmaker o Stake)');
  const out = {};
  for (const r of rows.slice(1)) {
    const d = new Date(r[iDate]);
    const units = num(r[iStake]);
    if (isNaN(d) || !(units > 0)) continue;
    const placed = minuteKey(d);
    const book = r[iBook].trim();
    const event = r[iEvent].trim();
    const result = iRes >= 0 ? r[iRes].trim().toLowerCase() : '';
    const pl = iPL >= 0 && r[iPL] !== '' ? num(r[iPL]) : null;
    const odds = iOdds >= 0 ? num(r[iOdds]) : NaN;
    const closeFair = iCF >= 0 && r[iCF] !== '' ? num(r[iCF]) : NaN;
    out[freeKey(out, book + '|' + event + '|' + placed)] = { book, event, placed, units, result, pl,
      odds: odds > 1 ? odds : null, closeFair: closeFair > 1 ? closeFair : null,
      sport: iSport >= 0 ? r[iSport].trim() : '', market: iMkt >= 0 ? r[iMkt].trim() : '' };
  }
  return out;
}

// ---------- model ----------

// Two bets of the same match and casa placed in the same minute (a ladder):
// the second is "key|2", the third "key|3"…
function freeKey(obj, base) {
  let k = base;
  for (let i = 2; obj[k]; i++) k = base + '|' + i;
  return k;
}

function allBets() {
  // CSV first; rows seen in My Bets add what the CSV does not have and update results.
  const m = { ...(st.csvHistory || {}) };
  // The CSV and My Bets may number bets of the same minute in another order:
  // a row seen in My Bets goes with the CSV bet of the same match, casa,
  // minute and stake.
  const byBase = new Map();
  for (const [k, v] of Object.entries(m)) {
    const base = bookKey(v.book) + '|' + v.event + '|' + v.placed;
    if (!byBase.has(base)) byBase.set(base, []);
    byBase.get(base).push(k);
  }
  const used = new Set();
  // The CSV has every bet up to its newest one: a row of My Bets from before
  // it that matches none is one of them written another way (counted twice
  // otherwise), not a bet the CSV lacks.
  const csvLast = Object.values(m).reduce((a, v) => (v.placed > a ? v.placed : a), '');
  for (const [k, v] of Object.entries(st.liveHistory || {})) {
    const cands = (byBase.get(bookKey(v.book) + '|' + v.event + '|' + v.placed) || []).filter((c) => !used.has(c));
    const hit = cands.find((c) => m[c].units === v.units) || (cands.length === 1 ? cands[0] : null);
    if (hit) {
      used.add(hit);
      // a result the CSV has settled stays as OddsHub has it; My Bets only settles what it had pending
      if (!m[hit].result || /pending/.test(m[hit].result)) {
        m[hit] = { ...m[hit], result: v.result || m[hit].result, pl: v.pl != null ? v.pl : m[hit].pl };
      }
    } else if (!csvLast || v.placed > csvLast) m[freeKey(m, k)] = v;
  }
  return Object.values(m).map((b) => ({ ...b, date: keyDate(b.placed) })).filter((b) => b.date);
}

// ---------- unit value over time ----------
// OddsHub keeps bets in units only. This timeline says what a unit was worth
// from each date, so each bet is converted to money at its own value.
// Entries typed here are kept in 'unitTimeline'; unit changes the extension
// saw in OddsHub's plan after the last typed entry are added on top.
const DEFAULT_TIMELINE = [
  { from: '2026-11-10 00:00', eur: 5 },
  { from: '2026-11-21 08:00', eur: 6 }, // raised to 6 EUR on the morning of 21/11/2026
];

function timeline() {
  const manual = [...(st.unitTimeline || DEFAULT_TIMELINE)].sort((a, b) => a.from.localeCompare(b.from));
  const lastFrom = manual.length ? manual[manual.length - 1].from : '';
  const seen = (st.unitHistory || []).slice(1) // the first entry is the first read, not a change
    .map((x) => ({ from: minuteKey(new Date(x.ts)), eur: x.unit, auto: true }))
    .filter((x) => x.from > lastFrom);
  const out = [];
  for (const e of [...manual, ...seen]) {
    if (out.length && out[out.length - 1].eur === e.eur) continue; // no change
    out.push(e);
  }
  return out;
}

function unitAt(date) {
  const k = minuteKey(date);
  const tl = timeline();
  let v = tl.length ? tl[0].eur : unitValue();
  for (const e of tl) if (e.from <= k) v = e.eur;
  return v;
}

function renderUnits() {
  const tl = timeline();
  const manual = st.unitTimeline || DEFAULT_TIMELINE;
  const rows = tl.map((e, i) => {
    const until = tl[i + 1] ? tl[i + 1].from : 'ahora';
    const idx = manual.findIndex((m) => m.from === e.from && m.eur === e.eur);
    return '<tr><td>' + esc(e.from) + '</td><td>' + esc(until) + '</td><td>' + fmtM(e.eur) + '</td><td class="muted">' +
      (e.auto ? 'leído de OddsHub' : 'apuntado') + '</td><td>' +
      (idx >= 0 ? '<button type="button" class="tlDel" data-i="' + idx + '">Quitar</button>' : '') + '</td></tr>';
  });
  $('units').innerHTML = '<div class="wrap"><table><tr><th>Desde</th><th>Hasta</th><th>1 unidad</th><th></th><th></th></tr>' +
    rows.join('') + '</table></div>';
  $('units').querySelectorAll('.tlDel').forEach((b) => b.addEventListener('click', () => {
    const list = [...(st.unitTimeline || DEFAULT_TIMELINE)];
    list.splice(+b.dataset.i, 1);
    chrome.storage.local.set({ unitTimeline: list });
  }));
}

function bookStats() {
  const now = Date.now();
  const bets = allBets();
  const books = new Map();
  // One row per bookmaker: "PAF" and "PAF ES", "LeoVegas" and "LeoVegas ES"
  // are the same Spanish account (OddsHub lists both versions).
  const get = (name) => {
    const key = bookKey(name);
    if (!books.has(key)) books.set(key, { name, aliases: new Set(), u30: 0, n30: 0, uAll: 0, nAll: 0, u14: 0, pl: 0, plEur: 0, plN: 0, pendingHist: 0 });
    const b = books.get(key);
    b.aliases.add(name);
    if (/\sES$/i.test(name) && !/\sES$/i.test(b.name)) b.name = name; // show the Spanish name
    return b;
  };
  for (const b of bets) {
    const s = get(b.book);
    const age = now - b.date.getTime();
    s.uAll += b.units; s.nAll += 1;
    if (age <= 30 * DAY) { s.u30 += b.units; s.n30 += 1; }
    if (age <= 14 * DAY) s.u14 += b.units;
    if (b.pl != null && !/pending/.test(b.result)) { s.pl += b.pl; s.plEur += b.pl * unitAt(b.date); s.plN += 1; }
    if (/pending/.test(b.result)) s.pendingHist += b.units;
  }
  for (const name of Object.keys(st.balances || {})) get(name);
  for (const a of Object.values(st.autoCash || {})) if (a && a.name) get(a.name);
  for (const name of Object.keys(st.bookFlags || {})) get(name);
  const open = st.openByBook && st.openByBook.books ? st.openByBook.books : {};
  for (const name of Object.keys(open)) get(name);
  for (const s of books.values()) {
    const names = [...s.aliases];
    const openName = names.find((n) => open[n]);
    s.open = openName ? names.reduce((a, n) => a + (open[n] ? open[n].units : 0), 0) : st.openByBook ? 0 : s.pendingHist;
    // their money at the unit each was placed at (saved by content.js); older saves: today's unit
    s.openEur = openName && names.every((n) => !open[n] || open[n].eur != null)
      ? names.reduce((a, n) => a + (open[n] ? open[n].eur : 0), 0) : null;
    // Value typed under any of the row's names: the most recent one.
    const typedOf = (vals, meta) => {
      let best = null;
      for (const n of names) {
        const v = (vals || {})[n];
        if (v == null) continue;
        const ts = (meta || {})[n] || st.balancesTs || 0;
        if (!best || ts > best.ts) best = { v, ts };
      }
      return best || { v: undefined, ts: 0 };
    };
    const newest = (all) => Object.values(all || {}).filter((a) => a && names.includes(a.name)).sort((a, b) => b.ts - a.ts)[0];
    // Cash available (EUR): the most recent of what was typed and what the
    // bookmaker's page showed (read by the extension).
    const tc = typedOf(st.balances, st.balancesMeta);
    const typed = tc.v, typedTs = tc.ts;
    // Only what the user typed counts. What the extension read on the
    // bookmaker's page is shown next to it, to copy with one click.
    s.balance = typed; s.balanceTs = typedTs;
    s.autoBal = newest(st.autoCash) || null;
    const ti = typedOf(st.inBets, st.inBetsMeta);
    s.inBets = ti.v; s.inBetsTs = ti.ts;
    s.autoIB = newest(st.autoInBets) || null;
    // Not active only if every name of the row was unticked.
    s.closed = CLOSED[bookKey(s.name)] || '';
    // A closed casa comes back only if ticked again after it was closed.
    s.active = s.closed ? names.some((n) => ((st.bookFlags || {})[n] || {}).reopen === true)
      : !names.every((n) => (st.bookFlags || {})[n] && st.bookFlags[n].active === false);
    // Ticking or unticking writes under the shown name; keep the others in step.
    s.aliasNames = names;
  }
  const removed = st.removedBooks || {};
  return { books: [...books.values()].filter((b) => !removed[bookKey(b.name)]), nBets: bets.length };
}

// Target balance per bookmaker and the transfers to get there.
// Each casa holds its cash plus what it has in open bets (that money comes back
// there when the bets settle), but only cash can be moved.
function proposal(books, extra = 0) {
  const uv = unitValue();
  const withBal = books.filter((b) => b.balance != null);
  if (!withBal.length) return { error: 'Escribe el efectivo de tus casas para ver la propuesta.' };
  const active = books.filter((b) => b.active && b.balance != null);
  if (!active.length) return { error: 'Marca como activa al menos una casa con saldo.' };
  // Money in open bets as the "En apuestas" total counts it: what you typed,
  // or else the open bets OddsHub shows at today's unit.
  const typed = books.some((b) => b.inBets != null);
  const held = (b) => b.balance + (typed ? (b.inBets || 0) : b.openEur != null ? b.openEur : (b.open || 0) * uv);
  const cash = withBal.reduce((a, b) => a + b.balance, 0);
  // extra: money about to be deposited, shared out as if it were already in.
  const total = withBal.reduce((a, b) => a + held(b), 0) + extra;
  // Share: last 30 days of stake, else all time, else equal.
  let w = active.map((b) => b.u30);
  let basis = 'lo apostado en los últimos 30 días';
  if (w.every((x) => x === 0)) { w = active.map((b) => b.uAll); basis = 'lo apostado en total'; }
  if (w.every((x) => x === 0)) { w = active.map(() => 1); basis = 'partes iguales (sin historial)'; }
  const wSum = w.reduce((a, b) => a + b, 0);
  // Cushion: 5 max bets per casa when there is money for it. When there is
  // not, a smaller one (down to 2 max bets) so most of the money still follows
  // where the bets are, instead of being split in equal parts.
  const maxBet = maxUnits() * uv;
  const fullBuffer = BUFFER_BETS * maxBet;
  const buffer = uv > 0 ? Math.min(fullBuffer, Math.max(MIN_BUFFER_BETS * maxBet, 0.3 * total / active.length), total / active.length) : 0;
  const rest = Math.max(0, total - buffer * active.length);
  const target = new Map();
  active.forEach((b, i) => target.set(b.name, buffer + rest * (w[i] / wSum)));
  for (const b of withBal) if (!target.has(b.name)) target.set(b.name, 0); // inactive: take it all out

  const step = 5; // transfers rounded to 5 €
  const minMove = Math.max(10, uv * 2);
  const surplus = [], deficit = [];
  for (const b of withBal) {
    const d = held(b) - target.get(b.name);
    if (d > 0) { const amt = Math.min(d, b.balance); if (amt > 0) surplus.push({ name: b.name, amt }); }
    else if (d < 0) deficit.push({ name: b.name, amt: -d });
  }
  surplus.sort((a, b) => b.amt - a.amt);
  deficit.sort((a, b) => b.amt - a.amt);
  // Largest surplus to largest deficit. Only the rounded amount is taken off
  // both sides, so what rounding leaves over keeps being shared out.
  const moves = [];
  let i = 0, j = 0;
  while (i < surplus.length && j < deficit.length) {
    const rounded = Math.floor(Math.min(surplus[i].amt, deficit[j].amt) / step) * step;
    if (rounded >= minMove) {
      const prev = moves.find((m) => m.from === surplus[i].name && m.to === deficit[j].name);
      if (prev) prev.amt += rounded; else moves.push({ from: surplus[i].name, to: deficit[j].name, amt: rounded });
      surplus[i].amt -= rounded; deficit[j].amt -= rounded;
    }
    if (surplus[i].amt < minMove || rounded < minMove && surplus[i].amt <= deficit[j].amt) i++;
    else j++;
  }
  // What is left in bookmakers marked as not active: out to the bank.
  for (const sp of surplus) {
    const b = withBal.find((x) => x.name === sp.name);
    const rest = Math.floor(sp.amt / step) * step;
    if (b && !b.active && rest >= step) moves.push({ from: sp.name, to: null, amt: rest });
  }
  return { total, cash, target, moves, basis, buffer, reduced: uv > 0 && buffer < fullBuffer - 0.005, minMove };
}

// ---------- view ----------

// Under a cash / in-bets box: what the bookmaker's page showed, if it differs
// from what is typed, with a button to take it. Nothing changes on its own.
function readHint(a, typed, typedTs, field, extra) {
  const mine = typed != null && typedTs ? 'actualizado ' + ago(typedTs) : '';
  // More than a day old: in orange, it may no longer be true.
  const cls = typedTs && Date.now() - typedTs > STALE_MS ? 'small warn' : 'small';
  if (!a || a.eur == null) return mine ? '<span class="' + cls + '">' + mine + '</span>' : '';
  const uv = unitValue();
  const same = typed != null && Math.abs(typed - a.eur) < 0.005;
  if (same) return '<span class="small">✓ coincide con la casa · ' + ago(a.ts) + '</span>';
  const val = st.balanceUnit === 'u' && uv > 0 ? r2(a.eur / uv) + 'u' : fmtM(a.eur);
  return (mine ? '<span class="' + cls + '">' + mine + '</span>' : '') +
    '<span class="small" title="' + (a.generic ? 'Lectura genérica: compruébalo. ' : '') + 'Leído en la casa ' + ago(a.ts) + '">casa: ' + val + extra(a) +
    ' <button class="use" data-field="' + field + '" data-eur="' + a.eur + '" title="Poner este valor">usar</button></span>';
}

let renderPending = false;
function render() {
  // Never redraw while a box is being typed in: it would lose what you write.
  const f = document.activeElement;
  if (f && f.matches && f.matches('#books input')) { renderPending = true; return; }
  renderPending = false;
  const uv = unitValue();
  const unit = st.balanceUnit || 'eur';
  $('balUnit').value = unit;
  const { books, nBets } = bookStats();
  books.sort((a, b) => b.u30 - a.u30 || b.uAll - a.uAll || a.name.localeCompare(b.name));
  const tot30 = books.reduce((a, b) => a + b.u30, 0);

  const o = st.openByBook;
  $('sub').textContent = (uv > 0 ? '1u = ' + fmtM(uv) : 'Sin valor de unidad: pon "1 unit is worth" en OddsHub') +
    ' · My Bets leído ' + (o ? ago(o.ts) : 'todavía no');
  $('dataInfo').textContent = nBets + ' apuestas';
  $('dataInfo').title = Object.keys(st.csvHistory || {}).length + ' del CSV, ' + Object.keys(st.liveHistory || {}).length + ' vistas en My Bets';

  const tbl = $('books');
  if (!books.length) {
    tbl.innerHTML = '<tr><td class="empty">Sin datos todavía: importa el CSV de OddsHub o abre My Bets.</td></tr>';
  } else {
    const cur = unit === 'u' ? 'u' : currency();
    const head = '<tr><th>Casa</th><th>Últimos 30 días</th><th>Resultado</th><th>Efectivo (' + cur + ')</th>' +
      '<th>En apuestas (' + cur + ')</th><th>Aguanta</th><th>Activa</th><th></th><th></th></tr>';
    const rows = books.map((b) => {
      const pct = tot30 > 0 ? (b.u30 / tot30) * 100 : 0;
      const daily = (b.u14 / 14) * (uv || 1);
      const balEur = b.balance;
      let lasts = '<span class="small">—</span>';
      if (balEur != null && b.u14 > 0 && uv > 0) {
        const days = balEur / daily;
        lasts = '<span class="' + (days < 2 ? 'neg' : days < 5 ? 'warn' : '') + '">' + (days >= 60 ? '+60' : days.toFixed(days < 10 ? 1 : 0)) + ' días</span>';
      }
      const shown = (eur) => (eur == null ? '' : unit === 'u' && uv > 0 ? r2(eur / uv) : r2(eur));
      const res = b.plN ? '<div class="' + (b.pl >= 0 ? 'pos' : 'neg') + '">' + (b.pl >= 0 ? '+' : '') + fmtU(b.pl) + '</div>' +
        '<div class="small">' + (b.plEur >= 0 ? '+' : '') + fmtM(b.plEur) + ' · ' + b.nAll + (b.nAll === 1 ? ' apuesta' : ' apuestas') + '</div>' : '<span class="small">—</span>';
      const open = b.open > 0 ? ' · ' + fmtU(b.open) + ' en juego' : '';
      return '<tr class="' + (b.active ? '' : 'off') + '" data-book="' + esc(b.name) + '" data-key="' + esc(bookKey(b.name)) + '">' +
        '<td><div class="bk">' + esc(b.name) + (b.closed ? ' <span class="small muted">(' + esc(b.closed) + ')</span>' : '') + '</div><div class="small">' + fmtU(b.uAll) + ' en total' + open + '</div></td>' +
        '<td><span class="bar" style="width:' + Math.max(2, Math.round(pct * 0.9)) + 'px"></span>' + fmtU(b.u30) + ' <span class="small">· ' + pct.toFixed(0) + ' %</span></td>' +
        '<td>' + res + '</td>' +
        '<td class="keep"><div class="cell"><input type="number" min="0" step="any" class="bal" data-field="balances" value="' + shown(balEur) + '" placeholder="—">' +
          readHint(b.autoBal, b.balance, b.balanceTs, 'balances', () => '') + '</div></td>' +
        '<td class="keep"><div class="cell"><input type="number" min="0" step="any" class="bal" data-field="inBets" value="' + shown(b.inBets) + '" placeholder="—">' +
          readHint(b.autoIB, b.inBets, b.inBetsTs, 'inBets', (a) => (a.partial ? ' (parcial)' : '') + (a.n != null ? ' · ' + a.n + ' ap.' : '')) + '</div></td>' +
        '<td>' + lasts + '</td>' +
        '<td class="keep"><input type="checkbox" class="sw-act act" title="Activa"' + (b.active ? ' checked' : '') + '></td>' +
        '<td class="keep">' + (OPEN_BETS_URL[bookKey(b.name)] ? '<button type="button" class="read" title="Abre sus apuestas abiertas y guarda efectivo y en apuestas">Leer</button>' : '') + '</td>' +
        '<td class="keep"><button type="button" class="del" title="Eliminar ' + esc(b.name) + '">×</button></td></tr>';
    });
    tbl.innerHTML = head + rows.join('');
    tbl.querySelectorAll('button.use').forEach((btn) => btn.addEventListener('click', onUseRead));
    tbl.querySelectorAll('input.bal').forEach((inp) => inp.addEventListener('change', onBalance));
    tbl.querySelectorAll('input.act').forEach((inp) => inp.addEventListener('change', onActive));
    tbl.querySelectorAll('button.del').forEach((btn) => btn.addEventListener('click', onDelete));
    tbl.querySelectorAll('button.read').forEach((btn) => btn.addEventListener('click', () => openToRead([btn.closest('tr').dataset.key], true)));
    const readable = books.filter((b) => b.active && OPEN_BETS_URL[bookKey(b.name)]);
    renderReadStatus();
    $('readAll').disabled = !readable.length;
    $('readAll').dataset.keys = JSON.stringify(readable.map((b) => bookKey(b.name)));
    // Active casas whose cash or stake in play is more than a day old (or never set).
    const now = Date.now();
    const stale = books.filter((b) => b.active).map((b) => {
      const t = [b.balance != null && (b.balanceTs || 0), b.inBets != null && (b.inBetsTs || 0)].filter((x) => x !== false);
      const ts = t.length ? Math.min(...t) : 0;
      return { name: b.name, ts, empty: !t.length };
    }).filter((x) => now - x.ts > STALE_MS).sort((a, b) => a.ts - b.ts);
    $('stale').innerHTML = stale.length ? 'Sin actualizar en más de 24 h: ' + stale.map((x) =>
      esc(x.name) + ' <span class="small">(' + (x.ts ? ago(x.ts).replace('hace ', '') : x.empty ? 'sin datos' : 'sin fecha') + ')</span>').join(', ') : '';
  }
  // Deleted casas, to bring back.
  const gone = st.removedBooks || {};
  const goneKeys = Object.keys(gone);
  $('gone').innerHTML = goneKeys.length ? '<span>Eliminadas:</span>' + goneKeys.map((k) =>
    '<button type="button" data-key="' + esc(k) + '" title="Recuperar">↺ ' + esc(gone[k].name || k) + '</button>').join('') : '';
  $('gone').querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => {
    const next = { ...(st.removedBooks || {}) };
    delete next[btn.dataset.key];
    chrome.storage.local.set({ removedBooks: next });
  }));
  renderUnits();
  // Overall result in money, each bet at the unit value of its date.
  const plU = books.reduce((a, b) => a + b.pl, 0), plE = books.reduce((a, b) => a + b.plEur, 0);
  if (books.some((b) => b.plN)) {
    $('sub').textContent += ' · Resultado ' + (plU >= 0 ? '+' : '') + fmtU(plU) + ' (' + (plE >= 0 ? '+' : '') + fmtM(plE) + ')';
  }
  renderStake(books);
  renderPlan(books);
  renderChart();
  renderYield();
  if (typeof baRender === 'function') baRender();
}

// ---------- new money: where to deposit it ----------
// The deposit goes to the active casas furthest below their target (the
// proposal's target counting the new money), in parts proportional to how far
// below they are. Multiples of 5 €, at least 10 € per casa, so it is few
// transfers. The rest of the proposal is then worked out with it already in.
const DEP_MIN = 10;
function depositSplit(books, amount) {
  const p = proposal(books, amount);
  if (p.error) return { error: p.error };
  const gaps = books.filter((b) => b.active && b.balance != null)
    .map((b) => ({ name: b.name, gap: (p.target.get(b.name) || 0) - b.balance - (b.inBets || 0) }))
    .filter((g) => g.gap > 0);
  if (!gaps.length) gaps.push(...books.filter((b) => b.active && b.balance != null).map((b) => ({ name: b.name, gap: p.target.get(b.name) || 1 })));
  let pool = gaps.slice();
  for (;;) {
    const G = pool.reduce((a, g) => a + g.gap, 0);
    pool.forEach((g) => { g.amt = Math.floor(amount * g.gap / G / 5) * 5; });
    const small = pool.filter((g) => g.amt < DEP_MIN);
    if (!small.length || pool.length === 1) break;
    // Drop the smallest gap and share again.
    const drop = pool.reduce((m, g) => g.gap < m.gap ? g : m);
    pool = pool.filter((g) => g !== drop);
  }
  // What rounding left: to the casa still furthest below its target.
  let left = Math.round((amount - pool.reduce((a, g) => a + g.amt, 0)) * 100) / 100;
  while (left > 0.004) {
    const g = pool.reduce((m, x) => x.gap - x.amt > m.gap - m.amt ? x : m);
    const add = left >= 5 ? 5 : left;
    g.amt += add; left = Math.round((left - add) * 100) / 100;
  }
  return { parts: pool.filter((g) => g.amt > 0).sort((a, b) => b.amt - a.amt) };
}

let depositAmt = 0, lastBooks = null;
function readDeposit() {
  const v = parseFloat(String($('depAmt').value).replace(',', '.'));
  depositAmt = isFinite(v) && v > 0 ? Math.round(v * 100) / 100 : 0;
}

// Add the deposit to the typed cash of each casa, in one write.
function applyDeposit(parts) {
  const map = { ...(st.balances || {}) }, meta = { ...(st.balancesMeta || {}) };
  for (const part of parts) {
    const b = (lastBooks || []).find((x) => x.name === part.name);
    if (!b) continue;
    for (const n of Object.keys(map)) if (n !== part.name && bookKey(n) === bookKey(part.name)) delete map[n];
    map[part.name] = Math.round(((b.balance || 0) + part.amt) * 100) / 100;
    meta[part.name] = Date.now();
  }
  $('depAmt').value = ''; depositAmt = 0;
  chrome.storage.local.set({ balances: map, balancesMeta: meta, balancesTs: Date.now() });
}

function renderDeposit(books) {
  const box = $('depOut');
  if (!depositAmt) { box.innerHTML = ''; return books; }
  const d = depositSplit(books, depositAmt);
  if (d.error) { box.innerHTML = '<p class="empty">' + d.error + '</p>'; return books; }
  box.innerHTML = '<ul class="moves">' + d.parts.map((x) => '<li>Ingresa <b>' + fmtM(x.amt) + '</b> en <b>' + esc(x.name) + '</b></li>').join('') + '</ul>' +
    '<p class="muted" style="margin:6px 0 0">Va a las casas que más por debajo están de su objetivo. ' +
    '<button type="button" id="depDone" title="Suma estas cantidades al efectivo de cada casa">Ya lo he ingresado</button></p>';
  $('depDone').addEventListener('click', () => applyDeposit(d.parts));
  // The proposal below, as if the money were already in.
  return books.map((b) => {
    const x = d.parts.find((q) => q.name === b.name);
    return x ? { ...b, balance: b.balance + x.amt } : b;
  });
}

function renderPlan(books) {
  lastBooks = books;
  books = renderDeposit(books);
  const box = $('plan');
  const uv = unitValue();
  const p = proposal(books);
  if (p.error) { box.innerHTML = '<p class="empty">' + p.error + '</p>'; return; }
  const kpi = (v, l) => '<div class="kpi"><div class="v">' + v + '</div><div class="l">' + l + '</div></div>';
  const ib = p.total - p.cash;
  let html = '<div class="kpis">' +
    kpi(fmtM(p.cash), 'Efectivo total (lo que se puede mover)') +
    (ib > 0.005 ? kpi(fmtM(ib), 'En apuestas (vuelve a su casa al resolverse)') : '') +
    kpi(fmtM(p.total), 'Total en casas') +
    (uv > 0 ? kpi(fmtM(p.buffer), 'Colchón mínimo por casa activa') : '') + '</div>';
  const explain = '<p class="muted" style="margin:0">Reparto del total en casas (efectivo + en apuestas) según ' + p.basis + ', con un colchón de ' +
    (p.reduced ? fmtM(p.buffer) + ' en cada casa activa (no llega para ' + BUFFER_BETS + ' apuestas de ' + maxUnits() + 'u en todas: el resto sigue al volumen)'
      : BUFFER_BETS + ' apuestas de ' + maxUnits() + 'u en cada casa activa') +
    '. Solo se mueve efectivo. Movimientos redondeados a 5 € y solo si superan ' + fmtM(p.minMove) + '.</p>';
  if (!p.moves.length) {
    html += '<p class="pos">El dinero ya está bien repartido: no hace falta mover nada.</p>';
  } else {
    html += '<ul class="moves">' + p.moves.map((m) =>
      '<li>Retira <b>' + fmtM(m.amt) + '</b> de <b>' + esc(m.from) + '</b> → ' +
      (m.to ? 'ingrésalos en <b>' + esc(m.to) + '</b>' : 'a tu banco (casa no activa)') + '</li>').join('') + '</ul>';
  }
  html += '<details class="help"><summary>Objetivo por casa y cómo se calcula</summary>' + explain + '<div class="wrap" style="margin-top:10px"><table><tr><th>Casa</th><th>Efectivo</th><th>En apuestas</th><th>Objetivo</th><th>Diferencia</th></tr>' +
    books.filter((b) => b.balance != null).map((b) => {
      const t = p.target.get(b.name) || 0, h = b.balance + (b.inBets || 0), d = h - t;
      return '<tr><td>' + esc(b.name) + (b.active ? '' : ' <span class="muted">(' + (b.closed || 'no activa') + ')</span>') + '</td><td>' + fmtM(b.balance) +
        '</td><td>' + (b.inBets ? fmtM(b.inBets) : '—') + '</td><td>' + fmtM(t) + '</td><td class="' + (d >= 0 ? 'pos' : 'neg') + '">' + (d >= 0 ? '+' : '') + fmtM(d) + '</td></tr>';
    }).join('') + '</table></div></details>';
  box.innerHTML = html;
}

// ---------- profit per bookmaker over time ----------
// Cumulative result of each casa from the settled bets of the history (CSV +
// My Bets), drawn as a smooth curve. Colours follow the casa (by volume), not
// its rank. Lines can be hidden; the vertical range fits the visible ones.
const SERIES = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263'];
const lsGet = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } };
const chartHidden = new Set(lsGet('chartHidden', []));
let chartUnit = lsGet('chartUnit', 'u'), chartRange = lsGet('chartRange', 0);
let chartData = null;

function renderChart() {
  const box = $('chart'), leg = $('chartLegend');
  for (const [id, v] of [['chartUnitSeg', chartUnit], ['chartRangeSeg', chartRange]]) {
    $(id).querySelectorAll('button').forEach((x) => x.classList.toggle('on', x.dataset.v === String(v)));
  }
  const unit = chartUnit, range = +chartRange;
  const val = (b) => unit === 'eur' ? b.pl * unitAt(b.date) : b.pl;
  const removed = st.removedBooks || {};
  const all = allBets().filter((b) => b.pl != null && !/pending/.test(b.result) && !removed[bookKey(b.book)]).sort((a, b) => a.date - b.date);
  const none = (msg) => { box.innerHTML = '<p class="empty">' + msg + '</p>'; leg.innerHTML = ''; chartData = null; };
  if (!all.length) return none('Sin apuestas resueltas todavía: importa el CSV de OddsHub.');
  // One colour per casa, by all-time stake, same names merged as in the table.
  const vol = new Map(), names = new Map();
  for (const b of all) {
    const k = bookKey(b.book);
    vol.set(k, (vol.get(k) || 0) + (b.units || 0));
    if (!names.has(k) || /\sES$/i.test(b.book)) names.set(k, b.book);
  }
  const order = [...vol.keys()].sort((a, b) => vol.get(b) - vol.get(a));
  const keyOf = (k) => order.length <= SERIES.length || order.indexOf(k) < SERIES.length - 1 ? k : 'otras';
  const series = new Map();
  for (const k of order) {
    const kk = keyOf(k);
    if (!series.has(kk)) series.set(kk, { key: kk, name: kk === 'otras' ? 'Otras' : names.get(k), color: SERIES[series.size], pts: [], sum: 0, n: 0 });
  }
  const from = range ? Date.now() - range * DAY : 0;
  const bets = all.filter((b) => b.date.getTime() >= from);
  if (!bets.length) return none('Sin apuestas resueltas en este periodo.');
  const t0 = bets[0].date.getTime(), t1 = Math.max(bets[bets.length - 1].date.getTime(), t0 + 3600e3);
  for (const sr of series.values()) sr.pts.push([t0, 0]);
  const total = { key: 'total', name: 'Total', color: '#c9ced6', pts: [[t0, 0]], sum: 0, n: 0 };
  for (const b of bets) {
    const sr = series.get(keyOf(bookKey(b.book)));
    const v = val(b);
    sr.sum += v; sr.n++; sr.pts.push([b.date.getTime(), sr.sum]);
    total.sum += v; total.n++; total.pts.push([b.date.getTime(), total.sum]);
  }
  const shown = [...series.values()].filter((x) => x.n);
  chartData = { shown, total, t0, t1, unit };
  drawChart();
  const fmt = (v) => (v >= 0 ? '+' : '') + (unit === 'eur' ? fmtM(v) : fmtU(v));
  leg.innerHTML = [total, ...shown].map((x) =>
    '<button type="button" data-k="' + esc(x.key) + '" class="' + (chartHidden.has(x.key) ? 'off' : '') + '" aria-pressed="' + !chartHidden.has(x.key) + '">' +
    '<span class="sw" style="background:' + x.color + '"></span>' + esc(x.name) + ' <span class="v">' + fmt(x.sum) + '</span></button>').join('');
  leg.querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => {
    const k = btn.dataset.k;
    if (chartHidden.has(k)) chartHidden.delete(k); else chartHidden.add(k);
    lsSet('chartHidden', [...chartHidden]);
    renderChart();
  }));
  renderClv(bets, val, (k) => series.get(keyOf(k)), names, unit);
}

// Value against the close per casa, same period and units as the chart.
// CLV: how much better your odds were than the closing no-vig price, per unit
// staked. Expected: what the close says you should have won; the gap to what
// you did win is luck.
const isVoid = (b) => /void|refund|push|cancel/.test(b.result || '');
function renderClv(bets, val, seriesOf, names, unit) {
  const box = $('clv');
  const by = new Map();
  const add = (k, b) => {
    if (!by.has(k)) by.set(k, { k, n: 0, nc: 0, staked: 0, stakedC: 0, clv: 0, exp: 0, act: 0, actC: 0 });
    const x = by.get(k);
    const per = unit === 'eur' ? unitAt(b.date) : 1; // money of one unit at that date
    x.n++; x.staked += b.units * per;
    if (b.odds && b.closeFair) {
      // CLV %: whether the price was good, also for bets that ended void.
      x.nc++; x.stakedC += b.units * per;
      x.clv += b.units * per * (b.odds / b.closeFair - 1);
      // Expected vs won: odds / close − 1 is what a bet is worth once it is
      // settled. A void one (a push, a postponed match) gave its stake back
      // and could not win anything: counting its expected value would show
      // bad luck that is not there. Same as luckCheck().
      if (!isVoid(b)) {
        x.exp += b.units * per * (b.odds / b.closeFair - 1);
        x.actC += val(b);
      }
    }
  };
  for (const b of bets) { add(bookKey(b.book), b); add('', b); }
  const total = by.get(''); by.delete('');
  if (!total || !total.nc) { box.innerHTML = '<p class="small">Sin cuotas de cierre en este periodo (vienen en el CSV de OddsHub, "Closing Fair").</p>'; return; }
  const fmt = (v) => (v >= 0 ? '+' : '') + (unit === 'eur' ? fmtM(v) : fmtU(v));
  const pct = (x) => x.stakedC > 0 ? (x.clv / x.stakedC) * 100 : null;
  const row = (x, name, color) => {
    const c = pct(x), luck = x.actC - x.exp;
    return '<tr' + (color ? '' : ' class="tot"') + '><td>' + (color ? '<span class="sw" style="background:' + color + '"></span>' : '') + esc(name) + '</td>' +
      '<td>' + x.nc + (x.nc < x.n ? ' <span class="small">de ' + x.n + '</span>' : '') + '</td>' +
      '<td class="' + (c == null ? '' : c >= 3 ? 'pos' : c < 0 ? 'neg' : 'warn') + '"><b>' + (c == null ? '—' : (c >= 0 ? '+' : '') + c.toFixed(1) + ' %') + '</b></td>' +
      '<td>' + fmt(x.exp) + '</td><td>' + fmt(x.actC) + '</td>' +
      '<td class="' + (luck >= 0 ? 'pos' : 'neg') + '">' + fmt(luck) + '</td></tr>';
  };
  const rows = [...by.values()].filter((x) => x.nc).sort((a, b) => b.stakedC - a.stakedC).map((x) => {
    const sr = seriesOf(x.k);
    return row(x, names.get(x.k) || x.k, sr ? sr.color : '#8b949e');
  });
  box.innerHTML = '<div class="wrap"><table class="clv"><tr><th>Casa</th><th>Apuestas</th><th>CLV</th><th>Esperado</th><th>Real</th><th>Suerte</th></tr>' +
    rows.join('') + row(total, 'Total', null) + '</table></div>';
}

// Last value of each time slot (about one slot per 8 px), so the curve shows
// the trend and not every single bet.
function bucketed(pts, t0, t1, n) {
  const out = [pts[0]];
  const w = (t1 - t0) / n;
  let slot = 0;
  for (let i = 1; i < pts.length; i++) {
    const sl = Math.min(n - 1, Math.floor((pts[i][0] - t0) / w));
    if (sl === slot && out.length > 1) { out[out.length - 1] = [t0 + (sl + 1) * w, pts[i][1]]; continue; }
    // A long stretch with no bets: the line stays flat until shortly before
    // this one (short gaps are just smoothed over).
    if (sl - slot > 6) out.push([t0 + (sl - 2) * w, out[out.length - 1][1]]);
    out.push([t0 + (sl + 1) * w, pts[i][1]]); slot = sl;
  }
  return out;
}

// Smooth path through the points without overshooting them (monotone cubic,
// Fritsch–Carlson): a curve never bulges above a peak or below a dip.
function smoothPath(p) {
  if (p.length < 3) return p.map((q, i) => (i ? 'L' : 'M') + q[0].toFixed(1) + ' ' + q[1].toFixed(1)).join('');
  const n = p.length, d = [], m = [];
  for (let i = 0; i < n - 1; i++) d.push((p[i + 1][1] - p[i][1]) / ((p[i + 1][0] - p[i][0]) || 1e-6));
  m.push(d[0]);
  for (let i = 1; i < n - 1; i++) m.push(d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2);
  m.push(d[n - 2]);
  for (let i = 0; i < n - 1; i++) {
    if (d[i] === 0) { m[i] = 0; m[i + 1] = 0; continue; }
    const a = m[i] / d[i], b = m[i + 1] / d[i], h = a * a + b * b;
    if (h > 9) { const t = 3 / Math.sqrt(h); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i]; }
  }
  let out = 'M' + p[0][0].toFixed(1) + ' ' + p[0][1].toFixed(1);
  for (let i = 0; i < n - 1; i++) {
    const dx = (p[i + 1][0] - p[i][0]) / 3;
    out += 'C' + (p[i][0] + dx).toFixed(1) + ' ' + (p[i][1] + m[i] * dx).toFixed(1) + ' ' +
      (p[i + 1][0] - dx).toFixed(1) + ' ' + (p[i + 1][1] - m[i + 1] * dx).toFixed(1) + ' ' +
      p[i + 1][0].toFixed(1) + ' ' + p[i + 1][1].toFixed(1);
  }
  return out;
}

function drawChart(box = $('chart'), d = chartData, hidden = chartHidden) {
  if (!d) return;
  const W = box.clientWidth || 800, H = box.clientHeight || 300;
  const m = { l: 50, r: 14, t: 12, b: 26 };
  const vis = [...(hidden.has('total') ? [] : [d.total]), ...d.shown.filter((x) => !hidden.has(x.key))];
  if (!vis.length) {
    box.innerHTML = '<p class="empty" style="padding-top:110px;text-align:center">Ninguna línea seleccionada: elige alguna abajo.</p>';
    return;
  }
  const slots = Math.max(20, Math.round((W - m.l - m.r) / 8));
  const curves = vis.map((x) => ({ x, pts: bucketed(x.pts, d.t0, d.t1, slots) }));
  // Vertical range: fitted to the visible lines (with a margin); 0 is kept in
  // only when it is close to them.
  let lo = Infinity, hi = -Infinity;
  for (const c of curves) for (const q of c.pts) { lo = Math.min(lo, q[1]); hi = Math.max(hi, q[1]); }
  const span0 = Math.max(hi - lo, 0.5);
  if (lo > 0 && lo < span0 * 0.35) lo = 0;
  if (hi < 0 && -hi < span0 * 0.35) hi = 0;
  const pad = Math.max(hi - lo, 0.5) * 0.08;
  lo -= pad; hi += pad;
  const raw = (hi - lo) / 4, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const stepY = [1, 2, 2.5, 5, 10].map((f) => f * mag).find((x) => x >= raw);
  lo = Math.floor(lo / stepY) * stepY; hi = Math.ceil(hi / stepY) * stepY;
  const X = (t) => m.l + (t - d.t0) / (d.t1 - d.t0) * (W - m.l - m.r);
  const Y = (v) => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
  const fmtAxis = d.fmtAxis || ((v) => (v > 0 ? '+' : '') + (d.unit === 'eur' ? Math.round(v) + '€' : (Math.round(v * 10) / 10) + 'u'));
  let g = '';
  for (let v = lo; v <= hi + 1e-9; v += stepY) {
    const zero = Math.abs(v) < 1e-9;
    g += '<line x1="' + m.l + '" x2="' + (W - m.r) + '" y1="' + Y(v) + '" y2="' + Y(v) + '" stroke="' + (zero ? 'rgba(255,255,255,.22)' : 'rgba(255,255,255,.05)') + '" stroke-width="1"/>' +
      '<text x="' + (m.l - 8) + '" y="' + (Y(v) + 4) + '" text-anchor="end" fill="#6e7681" font-size="11">' + fmtAxis(v) + '</text>';
  }
  const days = Math.max(1, Math.ceil((d.t1 - d.t0) / DAY));
  const every = Math.ceil(days / Math.max(2, Math.floor((W - m.l - m.r) / 70)));
  const first = new Date(d.t0); first.setHours(0, 0, 0, 0);
  for (let t = first.getTime() + DAY, i = 0; t <= d.t1; t += DAY, i++) {
    if (i % every) continue;
    const dt = new Date(t);
    g += '<text x="' + X(t) + '" y="' + (H - 6) + '" text-anchor="middle" fill="#6e7681" font-size="11">' + dt.getDate() + '/' + (dt.getMonth() + 1) + '</text>';
  }
  const lines = curves.map(({ x, pts }) => {
    const path = smoothPath(pts.map((q) => [X(q[0]), Y(q[1])]));
    return (d.dashed ? d.dashed.includes(x.key) : x.key === 'total')
      ? '<path d="' + path + '" fill="none" stroke="' + x.color + '" stroke-width="2.5" stroke-dasharray="6 4" stroke-linecap="round" opacity=".85"/>'
      : '<path d="' + path + '" fill="none" stroke="' + x.color + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>';
  }).join('');
  box.innerHTML = '<svg role="img" aria-label="' + (d.label || 'Beneficio acumulado por casa') + '"><g>' + g + '</g>' + lines +
    '<line class="xh" y1="' + m.t + '" y2="' + (H - m.b) + '" stroke="rgba(255,255,255,.25)" stroke-width="1" visibility="hidden"/><g class="dots"></g>' +
    '<rect x="' + m.l + '" y="0" width="' + (W - m.l - m.r) + '" height="' + H + '" fill="transparent"/></svg><div class="tip"></div>';
  const svg = box.querySelector('svg'), tip = box.querySelector('.tip'), xh = svg.querySelector('.xh'), dots = svg.querySelector('.dots');
  // Hover: exact values at that moment (from every bet, not the smoothed curve).
  // null before a line starts (the yield waits for a few bets)
  const at = (x, t) => { let v = null; for (const q of x.pts) { if (q[0] > t) break; v = q[1]; } return v; };
  const fmt = d.fmt || ((v) => (v >= 0 ? '+' : '') + (d.unit === 'eur' ? fmtM(v) : fmtU(v)));
  const move = (clientX, clientY) => {
    const r = svg.getBoundingClientRect();
    const x = Math.min(Math.max(clientX - r.left, m.l), W - m.r);
    const t = d.t0 + (x - m.l) / (W - m.l - m.r) * (d.t1 - d.t0);
    xh.setAttribute('x1', x); xh.setAttribute('x2', x); xh.setAttribute('visibility', 'visible');
    const rows = vis.map((s) => ({ s, v: at(s, t) })).filter((x) => x.v != null).sort((a, b) => b.v - a.v);
    dots.innerHTML = rows.map(({ s, v }) => '<circle cx="' + x + '" cy="' + Math.min(Math.max(Y(v), m.t), H - m.b) + '" r="4" fill="' + s.color + '" stroke="#161a1f" stroke-width="2"/>').join('');
    const dt = new Date(t);
    tip.innerHTML = '<div class="muted" style="margin-bottom:4px">' + dt.getDate() + '/' + (dt.getMonth() + 1) + ' ' + pad2(dt.getHours()) + ':' + pad2(dt.getMinutes()) + '</div>' +
      rows.map(({ s, v }) => '<div class="r"><span style="display:inline-flex;gap:6px;align-items:center"><span class="sw" style="background:' + s.color + '"></span>' + esc(s.name) + '</span><span>' + fmt(v) + '</span></div>').join('');
    tip.style.display = 'block';
    const tw = tip.offsetWidth;
    tip.style.left = (x + 14 + tw > W ? x - 14 - tw : x + 14) + 'px';
    tip.style.top = Math.max(0, Math.min(H - tip.offsetHeight, clientY - r.top - tip.offsetHeight / 2)) + 'px';
  };
  const leave = () => { tip.style.display = 'none'; xh.setAttribute('visibility', 'hidden'); dots.innerHTML = ''; };
  svg.addEventListener('mousemove', (e) => move(e.clientX, e.clientY));
  svg.addEventListener('mouseleave', leave);
  svg.addEventListener('touchstart', (e) => move(e.touches[0].clientX, e.touches[0].clientY), { passive: true });
  svg.addEventListener('touchmove', (e) => move(e.touches[0].clientX, e.touches[0].clientY), { passive: true });
  svg.addEventListener('touchend', leave);
}
for (const [id, set] of [['chartUnitSeg', (v) => { chartUnit = v; lsSet('chartUnit', v); }], ['chartRangeSeg', (v) => { chartRange = +v; lsSet('chartRange', +v); }]]) {
  $(id).querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => { set(btn.dataset.v); renderChart(); }));
}
$('depAmt').addEventListener('input', () => { readDeposit(); if (lastBooks) renderPlan(lastBooks); });
const chartKeys = () => chartData ? ['total', ...chartData.shown.map((x) => x.key)] : [];
$('chartAll').addEventListener('click', () => { chartHidden.clear(); lsSet('chartHidden', []); renderChart(); });
$('chartNone').addEventListener('click', () => { chartKeys().forEach((k) => chartHidden.add(k)); lsSet('chartHidden', [...chartHidden]); renderChart(); });
$('chartTotal').addEventListener('click', () => { chartKeys().forEach((k) => chartHidden.add(k)); chartHidden.delete('total'); lsSet('chartHidden', [...chartHidden]); renderChart(); });
let resizeT = 0;
window.addEventListener('resize', () => { clearTimeout(resizeT); resizeT = setTimeout(() => { drawChart(); drawYield(); }, 100); });

// ---------- performance: what each unit (or euro) staked gives back ----------
// Yield = profit ÷ money staked. Next to it, what the close says it should be
// (CLV): if both are above 0 and the real one follows the expected one, it is
// going well and not only by luck.
let yUnit = lsGet('yUnit', 'u'), yRange = lsGet('yRange', 0), yBy = lsGet('yBy', 'book');
const yHidden = new Set(lsGet('yHidden', []));
let yData = null;
const Y_MIN_BETS = 15; // the yield line starts after this many bets: before, it is noise
const Y_ROLL = 100;    // "últimas 100": the recent form (50 is mostly noise at these odds)
const ODDS_BANDS = [[0, 1.6], [1.6, 1.9], [1.9, 2.2], [2.2, 3], [3, 5], [5, Infinity]];
// OddsHub's markets in families ('Bookings Totals Home' and '… Away' are both cards)
function marketName(m) {
  const s = m.toLowerCase();
  const half = /\bht\b|1st half|first half/.test(s) ? ' (1ª parte)' : '';
  const fam = /booking|card/.test(s) ? 'Tarjetas' : /corner/.test(s) ? 'Córners' : /team total/.test(s) ? 'Total de equipo'
    : /player/.test(s) ? 'Jugador' : /draw no bet|\bdnb\b/.test(s) ? 'Sin empate' : /double chance/.test(s) ? 'Doble oportunidad'
    : /both teams|btts/.test(s) ? 'Ambos marcan' : /spread|handicap/.test(s) ? 'Hándicap' : /total/.test(s) ? 'Totales (más/menos)'
    : /^ml\b|moneyline|1x2|winner|match odds/.test(s) ? 'Ganador' : m;
  return fam + half;
}
const SPORTS = { football: 'Fútbol', basketball: 'Baloncesto', tennis: 'Tenis', 'ice hockey': 'Hockey hielo', handball: 'Balonmano', volleyball: 'Voleibol', baseball: 'Béisbol', 'american football': 'Fútbol americano' };
const pctTxt = (v, d = 1) => v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(d).replace('.', ',') + ' %';

function renderYield() {
  for (const [id, v] of [['yUnitSeg', yUnit], ['yRangeSeg', yRange], ['yBySeg', yBy]]) {
    $(id).querySelectorAll('button').forEach((x) => x.classList.toggle('on', x.dataset.v === String(v)));
  }
  // every casa, also the ones removed from the table: it is your betting, as OddsHub counts it
  const from = +yRange ? Date.now() - yRange * DAY : 0;
  const bets = allBets().filter((b) => b.pl != null && !/pending/.test(b.result) &&
    b.date.getTime() >= from).sort((a, b) => a.date - b.date);
  const kp = $('yKpis'), box = $('yChart');
  if (!bets.length) {
    kp.innerHTML = '<p class="empty">' + (from ? 'Sin apuestas resueltas en este periodo.' : 'Sin apuestas resueltas todavía: importa el CSV de OddsHub.') + '</p>';
    box.innerHTML = ''; $('yLegend').innerHTML = ''; $('yTable').innerHTML = ''; yData = null;
    return;
  }
  const per = (b) => yUnit === 'eur' ? unitAt(b.date) : 1; // money of one unit that day
  const money = (v) => yUnit === 'eur' ? fmtM(v) : fmtU(v);
  // Totals for the boxes, and the three lines as they go.
  let staked = 0, pl = 0, n = 0, won = 0, decided = 0, oddsSum = 0, stC = 0, exp = 0;
  const real = { key: 'total', name: 'Yield real', color: '#c9ced6', pts: [] };
  const expd = { key: 'exp', name: 'Esperado (CLV)', color: '#3ec5e0', pts: [] };
  const roll = { key: 'roll', name: 'Últimas ' + Y_ROLL, color: '#d28e05', pts: [] };
  const win = [];
  for (const b of bets) {
    const s = risked(b) * per(b), p = b.pl * per(b);
    n++; staked += s; pl += p;
    if (!isVoid(b)) { decided++; if (b.pl > 0) won++; }
    if (b.odds) oddsSum += b.odds;
    if (b.odds && b.closeFair && !isVoid(b)) { stC += s; exp += s * (b.odds / b.closeFair - 1); }
    win.push([s, p]); if (win.length > Y_ROLL) win.shift();
    const t = b.date.getTime();
    if (n >= Y_MIN_BETS) {
      real.pts.push([t, pl / staked * 100]);
      if (stC > 0) expd.pts.push([t, exp / stC * 100]);
    }
    if (n >= Y_ROLL) {
      const ws = win.reduce((a, x) => a + x[0], 0), wp = win.reduce((a, x) => a + x[1], 0);
      roll.pts.push([t, wp / ws * 100]);
    }
  }
  const y = staked > 0 ? pl / staked : 0, ey = stC > 0 ? exp / stC : null;
  const perOne = yUnit === 'eur' ? 'por cada € apostado' : 'por cada 1u apostada';
  const signedMoney = (v) => (v >= 0 ? '+' : '') + money(v);
  kp.innerHTML = [
    kpiBox('<span class="' + (y >= 0 ? 'pos' : 'neg') + '">' + pctTxt(y * 100) + '</span>', 'Yield: ' + (y >= 0 ? '+' : '') + y.toFixed(3).replace('.', ',') + (yUnit === 'eur' ? ' €' : 'u') + ' ' + perOne),
    kpiBox(ey == null ? '—' : '<span class="' + (ey >= 0 ? 'pos' : 'neg') + '">' + pctTxt(ey * 100) + '</span>', 'Esperado por el cierre (CLV)'),
    kpiBox('<span class="' + (pl >= 0 ? 'pos' : 'neg') + '">' + signedMoney(pl) + '</span>', 'Beneficio'),
    kpiBox(money(staked), 'Apostado en ' + n + ' apuestas'),
    kpiBox(decided ? Math.round(won / decided * 100) + ' %' : '—', 'Acertadas'),
    kpiBox(n ? (oddsSum / n).toFixed(2).replace('.', ',') : '—', 'Cuota media'),
  ].join('');
  $('yVerdict').innerHTML = yVerdict(n, y, ey);
  // the line chart
  const shown = [expd, roll].filter((x) => x.pts.length);
  if (!real.pts.length) {
    yData = null;
    box.innerHTML = '<p class="empty">La línea sale a partir de ' + Y_MIN_BETS + ' apuestas resueltas (llevas ' + n + ').</p>';
    $('yLegend').innerHTML = '';
  } else {
    const t0 = real.pts[0][0], t1 = Math.max(real.pts[real.pts.length - 1][0], t0 + 3600e3);
    yData = { shown, total: real, t0, t1, dashed: ['exp'], label: 'Yield acumulado',
      fmt: (v) => pctTxt(v, 2), fmtAxis: (v) => (v > 0 ? '+' : '') + Math.round(v * 10) / 10 + '%' };
    drawYield();
    const last = (x) => x.pts.length ? x.pts[x.pts.length - 1][1] : null;
    $('yLegend').innerHTML = [real, ...shown].map((x) =>
      '<button type="button" data-k="' + x.key + '" class="' + (yHidden.has(x.key) ? 'off' : '') + '" aria-pressed="' + !yHidden.has(x.key) + '">' +
      '<span class="sw" style="background:' + x.color + '"></span>' + esc(x.name) + ' <span class="v">' + pctTxt(last(x)) + '</span></button>').join('');
    $('yLegend').querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => {
      const k = btn.dataset.k;
      if (yHidden.has(k)) yHidden.delete(k); else yHidden.add(k);
      lsSet('yHidden', [...yHidden]);
      renderYield();
    }));
  }
  renderYieldTable(bets, per, money);
}

// What was really at stake, as OddsHub counts it: nothing in a void bet, half
// in a half won or half lost one (the other half came back).
function risked(b) {
  return isVoid(b) ? 0 : /half/.test(b.result || '') ? b.units / 2 : b.units;
}

function drawYield() { if (yData) drawChart($('yChart'), yData, yHidden); }

// What the numbers say, in one line. Few bets: luck weighs more than anything.
function yVerdict(n, y, ey) {
  if (n < 50) return '<span class="muted">Con ' + n + ' apuestas el yield depende sobre todo de la suerte: fíjate más en el esperado (CLV).</span>';
  if (ey == null) return '';
  if (ey > 0.01 && y > 0) return '<span class="pos">Va bien:</span> ganas y el cierre dice que tus cuotas tienen valor.';
  if (ey > 0.01) return '<span class="warn">Mala racha:</span> el cierre dice que tus cuotas tienen valor (' + pctTxt(ey * 100) + '), pero el resultado aún no acompaña. Con valor real, a la larga se acerca.';
  if (y > 0) return '<span class="warn">Ojo:</span> vas ganando, pero el cierre no ve valor en tus cuotas: puede ser suerte.';
  return '<span class="neg">No va bien:</span> pierdes y el cierre tampoco ve valor en tus cuotas.';
}

// Yield split by casa, sport, odds or market.
function renderYieldTable(bets, per, money) {
  const keyOf = {
    book: (b) => [bookKey(b.book), b.book],
    sport: (b) => b.sport ? [b.sport.toLowerCase(), SPORTS[b.sport.toLowerCase()] || b.sport] : ['', 'Sin dato (vuelve a importar el CSV)'],
    odds: (b) => {
      if (!b.odds) return ['', 'Sin cuota'];
      const i = ODDS_BANDS.findIndex(([lo, hi]) => b.odds >= lo && b.odds < hi);
      const [lo, hi] = ODDS_BANDS[i];
      return [String(i).padStart(2, '0'), lo === 0 ? 'menos de ' + hi.toFixed(2) : hi === Infinity ? lo.toFixed(2) + ' o más' : lo.toFixed(2) + ' – ' + hi.toFixed(2)];
    },
    market: (b) => b.market ? [marketName(b.market), marketName(b.market)] : ['', 'Sin dato (vuelve a importar el CSV)'],
  }[yBy];
  const by = new Map();
  for (const b of bets) {
    const [k, name] = keyOf(b);
    if (!by.has(k)) by.set(k, { k, name, n: 0, staked: 0, pl: 0, stC: 0, exp: 0 });
    const x = by.get(k);
    if (yBy === 'book' && /\sES$/i.test(b.book)) x.name = b.book;
    const s = risked(b) * per(b);
    x.n++; x.staked += s; x.pl += b.pl * per(b);
    if (b.odds && b.closeFair && !isVoid(b)) { x.stC += s; x.exp += s * (b.odds / b.closeFair - 1); }
  }
  const rows = [...by.values()].sort(yBy === 'odds' ? (a, b) => a.k.localeCompare(b.k) : (a, b) => b.staked - a.staked);
  const maxAbs = Math.max(5, ...rows.filter((x) => x.n >= 10).map((x) => Math.abs(x.pl / x.staked * 100)));
  const bar = (v) => {
    const w = Math.min(50, Math.abs(v) / maxAbs * 50);
    return '<span class="ybar"><span class="' + (v >= 0 ? 'up' : 'dn') + '" style="width:' + w.toFixed(1) + '%;' + (v >= 0 ? 'left:50%' : 'right:50%') + '"></span></span>';
  };
  $('yTable').innerHTML = '<div class="wrap"><table class="ytab"><tr><th>' + { book: 'Casa', sport: 'Deporte', odds: 'Cuota', market: 'Mercado' }[yBy] +
    '</th><th>Apuestas</th><th>Apostado</th><th>Beneficio</th><th class="yb"></th><th>Yield</th><th>CLV</th></tr>' +
    rows.map((x) => {
      const yy = x.staked > 0 ? x.pl / x.staked * 100 : 0, c = x.stC > 0 ? x.exp / x.stC * 100 : null;
      return '<tr' + (x.n < 10 ? ' class="few" title="Pocas apuestas: el yield aquí es casi todo suerte"' : '') + '><td>' + esc(x.name) + '</td><td>' + x.n + '</td><td>' + money(x.staked) + '</td>' +
        '<td class="' + (x.pl >= 0 ? 'pos' : 'neg') + '">' + (x.pl >= 0 ? '+' : '') + money(x.pl) + '</td>' +
        '<td class="yb">' + bar(yy) + '</td><td class="' + (yy >= 0 ? 'pos' : 'neg') + '"><b>' + pctTxt(yy) + '</b></td>' +
        '<td class="' + (c == null ? '' : c >= 3 ? 'pos' : c < 0 ? 'neg' : 'warn') + '">' + pctTxt(c) + '</td></tr>';
    }).join('') + '</table></div>';
}

for (const [id, set] of [['yUnitSeg', (v) => { yUnit = v; lsSet('yUnit', v); }], ['yRangeSeg', (v) => { yRange = +v; lsSet('yRange', +v); }],
  ['yBySeg', (v) => { yBy = v; lsSet('yBy', v); }]]) {
  $(id).querySelectorAll('button').forEach((btn) => btn.addEventListener('click', () => { set(btn.dataset.v); renderYield(); }));
}

// ---------- stake size: follow the bankroll, not the streak ----------

const RISE_AT = 1.20;   // raise the unit when the bankroll is 20 % above the current unit's
const DROP_AT = 0.85;   // cut it at once when it is 15 % below
const RISE_EVERY_DAYS = 7;

// Last 30 days, settled bets with a closing fair price (from the CSV):
// what was won against what the close says should have been won.
function luckCheck() {
  const since = Date.now() - 30 * DAY;
  const bets = allBets().filter((b) => b.date.getTime() >= since && b.odds && b.closeFair &&
    b.pl != null && /won|lost|win|loss|half/.test(b.result));
  if (bets.length < 20) return null;
  let staked = 0, expected = 0, actual = 0, varSum = 0;
  for (const b of bets) {
    const p = 1 / b.closeFair;
    staked += b.units;
    expected += b.units * (b.odds * p - 1);
    actual += b.pl;
    varSum += b.units * b.units * b.odds * b.odds * p * (1 - p);
  }
  const sd = Math.sqrt(varSum);
  return { n: bets.length, staked, expected, actual, sd, z: sd > 0 ? (actual - expected) / sd : 0, clv: expected / staked };
}

function renderStake(books) {
  const box = $('stake');
  const plan = { ...PLAN_DEFAULTS, ...(st.ohPlan || {}) };
  const uv = unitValue();
  if (!(uv > 0)) { box.innerHTML = '<p class="empty">Pon el valor de la unidad en OddsHub (Staking plan) para calcularlo.</p>'; return; }
  const withBal = books.filter((b) => b.balance != null);
  const luck = luckCheck();
  let html = '';
  if (!withBal.length) {
    html += '<p class="empty">Escribe el efectivo y lo que tienes en apuestas en cada casa: la decisión depende de tu banca real.</p>';
  } else {
    const balances = withBal.reduce((a, b) => a + b.balance, 0);
    const ib = inBetsTotal(books);
    const inPlay = ib.eur;
    const bank = balances + inPlay;
    const ref = uv * plan.bankroll;                    // the bankroll the current unit stands for
    const ratio = bank / ref;
    const rec = Math.floor((bank / plan.bankroll) * 2) / 2; // 1 % of the bankroll, down to 0.50
    const h = st.unitHistory || [];
    // The first entry is just when the plan was first read, not a change.
    const lastChange = [...h.slice(1)].reverse().find((x) => x.unit === uv);
    // Changes made before the extension saw them (e.g. 5 -> 6 € on 21/11) are
    // only in the unit timeline: take the latest of both.
    const tl = timeline();
    const tlLast = tl.length && tl[tl.length - 1].eur === uv ? keyDate(tl[tl.length - 1].from) : null;
    const changedTs = Math.max(lastChange ? lastChange.ts : 0, tlLast ? tlLast.getTime() : 0);
    const days = changedTs ? (Date.now() - changedTs) / DAY : Infinity;
    const clvLow = luck && luck.clv < 0.03;
    let cls, verdict, why;
    if (ratio <= DROP_AT) {
      cls = 'down'; verdict = 'Baja la unidad a ' + fmtM(rec) + ' ya';
      why = 'Tu banca (' + fmtM(bank) + ') está un ' + Math.round((1 - ratio) * 100) + ' % por debajo de la que corresponde a ' + fmtM(uv) + '/u (' + fmtM(ref) + '). Bajar rápido protege la banca.';
    } else if (ratio >= RISE_AT && clvLow) {
      cls = 'hold'; verdict = 'No subas todavía';
      why = 'La banca da para subir, pero tu valor frente al cierre en 30 días es del ' + (luck.clv * 100).toFixed(1) + ' %: espera a que vuelva a estar por encima del 3 %.';
    } else if (ratio >= RISE_AT && days < RISE_EVERY_DAYS) {
      cls = 'hold'; verdict = 'Podrás subir a ' + fmtM(rec) + ' en ' + Math.ceil(RISE_EVERY_DAYS - days) + ' días';
      why = 'La banca ya ha crecido lo suficiente, pero cambiaste la unidad hace ' + Math.floor(days) + ' días: como mucho una subida por semana.';
    } else if (ratio >= RISE_AT) {
      cls = 'up'; verdict = 'Sube la unidad a ' + fmtM(rec);
      why = 'Tu banca (' + fmtM(bank) + ') está un ' + Math.round((ratio - 1) * 100) + ' % por encima de la que corresponde a ' + fmtM(uv) + '/u (' + fmtM(ref) + ').';
    } else {
      cls = 'hold'; verdict = 'Mantén ' + fmtM(uv) + ' por unidad';
      why = 'Subirás cuando tu banca llegue a ' + fmtM(ref * RISE_AT) + ' (te faltan ' + fmtM(Math.max(0, ref * RISE_AT - bank)) + '). Bajarías si cae a ' + fmtM(ref * DROP_AT) + '.';
    }
    html += '<p class="verdict ' + cls + '">' + verdict + '</p><p style="margin:0">' + why + '</p>';
    html += '<div class="kpis" style="margin-top:12px">' +
      kpiBox(fmtM(bank), 'Banca real (efectivo + en apuestas)') + kpiBox(fmtM(uv), 'Unidad actual') +
      kpiBox(fmtM(rec), '1 % de la banca') + kpiBox(fmtM(rec * plan.maxUnits), 'Máximo por apuesta con ' + fmtM(rec) + '/u') + '</div>';
    html += '<p class="muted">' + (ib.entered
      ? 'Banca = efectivo + lo que tienes en apuestas en cada casa (todas tus estrategias).'
      : '⚠ No has puesto "En apuestas": se usa solo lo pendiente de OddsHub. Si tienes otras apuestas abiertas (drops, etc.), rellénalo para que la banca sea la real.') +
      (() => {
        const ts = withBal.map((b) => b.balanceTs).filter(Boolean);
        return ts.length ? ' El efectivo más antiguo es de ' + ago(Math.min(...ts)) + '.' : '';
      })() + '</p>';
    if (cls === 'up' || cls === 'down') {
      html += '<p class="muted">Cámbialo en OddsHub → Staking plan → "1 unit is worth". La extensión lo recoge sola.</p>';
    }
  }
  if (luck) {
    const over = luck.actual - luck.expected;
    html += '<div class="note"><b>¿Racha o ventaja?</b> Solo apuestas de OddsHub, últimos 30 días (' + luck.n + ' con cierre): has ganado <b>' +
      (luck.actual >= 0 ? '+' : '') + fmtU(luck.actual) + '</b>; según el cierre lo esperado era <b>' +
      (luck.expected >= 0 ? '+' : '') + fmtU(luck.expected) + '</b> (valor frente al cierre ' + (luck.clv * 100).toFixed(1) + ' %). ' +
      (Math.abs(luck.z) < 1 ? 'Vas en línea con lo esperado.'
        : over > 0 ? 'Vas ' + fmtU(over) + ' por encima: eso es varianza a favor (' + luck.z.toFixed(1) + ' desviaciones) y tenderá a corregirse. No es motivo para subir; la banca sí lo es.'
          : 'Vas ' + fmtU(-over) + ' por debajo: mala racha (' + luck.z.toFixed(1) + ' desviaciones). Si el valor frente al cierre sigue alto, la ventaja sigue ahí.') + '</div>';
  } else {
    html += '<p class="muted" style="margin-top:10px">Importa el CSV de OddsHub para comparar tus resultados con lo que predice el cierre.</p>';
  }
  html += '<details class="help"><summary>Reglas</summary><ul class="rules"><li>El stake sigue a la banca, no a la racha: subir porque vas ganando es la forma típica de devolverlo todo.</li>' +
    '<li>Sube solo cuando la banca esté un ' + Math.round((RISE_AT - 1) * 100) + ' % por encima, y como mucho una vez por semana.</li>' +
    '<li>Baja en cuanto caiga un ' + Math.round((1 - DROP_AT) * 100) + ' %, sin esperar.</li>' +
    '<li>Si sacas dinero de las casas, la banca baja: actualiza los saldos.</li></ul></details>';
  box.innerHTML = html;
}

// Stake pending at the bookmakers: what was entered in "En apuestas" (all
// strategies), or, if nothing was entered, OddsHub's own pending bets.
function inBetsTotal(books) {
  const entered = books.some((b) => b.inBets != null);
  const uv = unitValue();
  const eur = entered
    ? books.reduce((a, b) => a + (b.inBets || 0), 0)
    : books.reduce((a, b) => a + (b.openEur != null ? b.openEur : (b.open || 0) * uv), 0);
  return { entered, eur };
}

function kpiBox(v, l) {
  return '<div class="kpi"><div class="v">' + v + '</div><div class="l">' + l + '</div></div>';
}

function esc(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}
function ago(ts) {
  const s = Math.round((Date.now() - ts) / 1000);
  return s < 90 ? 'hace ' + s + ' s' : s < 5400 ? 'hace ' + Math.round(s / 60) + ' min'
    : s < 129600 ? 'hace ' + Math.round(s / 3600) + ' h' : 'hace ' + Math.round(s / 86400) + ' días';
}

// ---------- events ----------

function onUseRead(e) {
  const btn = e.target;
  saveTyped(btn.closest('tr').dataset.book, btn.dataset.field, parseFloat(btn.dataset.eur));
}

function onBalance(e) {
  const v = num(e.target.value);
  const eur = e.target.value === '' || isNaN(v) ? null : (st.balanceUnit === 'u' && unitValue() > 0) ? v * unitValue() : v;
  saveTyped(e.target.closest('tr').dataset.book, e.target.dataset.field, eur);
}

function saveTyped(name, field, eur) {
  const map = { ...(st[field] || {}) };
  // Typed under one name of the casa: drop what the other names had.
  for (const n of Object.keys(map)) if (n !== name && bookKey(n) === bookKey(name)) delete map[n];
  if (eur == null) delete map[name];
  else map[name] = eur;
  const meta = { ...(st.balancesMeta || {}) };
  if (field === 'balances') meta[name] = Date.now();
  const ibMeta = { ...(st.inBetsMeta || {}) };
  if (field === 'inBets') ibMeta[name] = Date.now();
  chrome.storage.local.set({ [field]: map, balancesMeta: meta, inBetsMeta: ibMeta, balancesTs: Date.now() });
}

// What "Leer todas" did, casa by casa (last 30 minutes).
function renderReadStatus() {
  const box = $('readStatus');
  if (!box) return;
  const now = Date.now();
  const rows = Object.entries(st.readStatus || {}).filter(([, v]) => now - v.ts < 30 * 60 * 1000);
  const name = (d) => d.split('.')[0].replace(/^./, (c) => c.toUpperCase());
  const by = (s) => rows.filter(([, v]) => v.state === s).map(([d]) => name(d));
  const ok = by('ok'), login = by('login'), reading = by('reading');
  box.textContent = [ok.length ? '✓ ' + ok.join(', ') : '', reading.length ? 'leyendo: ' + reading.join(', ') : '',
    login.length ? 'inicia sesión en: ' + login.join(', ') + ' (la pestaña sigue abierta)' : ''].filter(Boolean).join(' · ');
  box.className = 'muted' + (login.length ? ' warn' : '');
}

// Remove a casa from this page (table, chart, proposal). Its typed values go;
// its bets stay in the history, so it can be brought back.
// Open the casas' open-bets pages; there the extension saves what it reads
// (cash and stake in play) as soon as the page settles.
function openToRead(keys, focus) {
  const req = { ...(st.readRequest || {}) };
  const d = new Date(), hoy = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const urls = keys.map((k) => OPEN_BETS_URL[k]).filter(Boolean).map((u) => u.replace('{hoy}', hoy));
  for (const u of urls) req[new URL(u).hostname.split('.').slice(-2).join('.')] = Date.now();
  chrome.storage.local.set({ readRequest: req }, () => {
    // "Leer todas": background tabs that close once read; one casa: opened in front
    if (focus) urls.forEach((url, i) => chrome.tabs.create({ url, active: i === 0 }));
    else chrome.runtime.sendMessage({ type: 'readOpen', urls });
  });
}
$('readAll').addEventListener('click', () => openToRead(JSON.parse($('readAll').dataset.keys || '[]'), false));

function onDelete(e) {
  const tr = e.target.closest('tr');
  const name = tr.dataset.book, key = tr.dataset.key;
  if (!confirm('¿Eliminar ' + name + ' de Casas y saldos?\n\nDeja de salir en la tabla, la gráfica y la propuesta, y se borran el efectivo y lo en apuestas que escribiste. Se puede recuperar abajo.')) return;
  const drop = (m) => { const o = { ...(m || {}) }; for (const n of Object.keys(o)) if (bookKey(n) === key) delete o[n]; return o; };
  chrome.storage.local.set({
    removedBooks: { ...(st.removedBooks || {}), [key]: { name, ts: Date.now() } },
    balances: drop(st.balances), inBets: drop(st.inBets), bookFlags: drop(st.bookFlags),
  });
}

function onActive(e) {
  const name = e.target.closest('tr').dataset.book;
  const flags = { ...(st.bookFlags || {}) };
  // Same casa under another name ("PAF" / "PAF ES"): keep both in step.
  const names = new Set([name, ...Object.keys(flags).filter((n) => bookKey(n) === bookKey(name))]);
  for (const n of names) flags[n] = { ...(flags[n] || {}), active: e.target.checked, reopen: e.target.checked };
  chrome.storage.local.set({ bookFlags: flags });
}

$('balUnit').addEventListener('change', () => chrome.storage.local.set({ balanceUnit: $('balUnit').value }));
$('addBook').addEventListener('click', () => {
  const name = $('newBook').value.trim();
  if (!name) return;
  const flags = { ...(st.bookFlags || {}) };
  flags[name] = { ...(flags[name] || {}), active: true, custom: true };
  $('newBook').value = '';
  chrome.storage.local.set({ bookFlags: flags });
});
$('importBtn').addEventListener('click', () => $('csv').click());
$('csv').addEventListener('change', async () => {
  const f = $('csv').files[0];
  if (!f) return;
  try {
    const bets = importCSV(await f.text());
    await chrome.storage.local.set({ csvHistory: bets });
    $('dataInfo').textContent = 'Importadas ' + Object.keys(bets).length + ' apuestas';
  } catch (err) {
    $('dataInfo').textContent = 'No se pudo importar: ' + err.message;
  }
  $('csv').value = '';
});

$('tlAdd').addEventListener('click', () => {
  const from = $('tlFrom').value; // "YYYY-MM-DDTHH:MM"
  const eur = num($('tlEur').value);
  if (!from || !(eur > 0)) return;
  const list = [...(st.unitTimeline || DEFAULT_TIMELINE)].filter((e) => e.from !== from.replace('T', ' '));
  list.push({ from: from.replace('T', ' '), eur });
  $('tlFrom').value = ''; $('tlEur').value = '';
  chrome.storage.local.set({ unitTimeline: list });
});

// The same table for BetTracker: one line per value, "YYYY-MM-DD HH:MM = euros"
// (local time, the minute it starts). BetTracker uses only these lines.
function unitsText() {
  const lines = timeline().map((e) => e.from + ' = ' + String(r2(e.eur)));
  return ['BETTRACKER_UNIDAD',
    '(Valor de la unidad de OddsHub, copiado de la extensión el ' + minuteKey(new Date()) + ')',
    ...lines].join('\n');
}
$('tlCopy').addEventListener('click', async () => {
  const tl = timeline();
  if (!tl.length) { $('tlCopyInfo').textContent = 'No hay ningún valor apuntado todavía.'; return; }
  try {
    await navigator.clipboard.writeText(unitsText());
    $('tlCopyInfo').textContent = '✓ Copiado (' + tl.length + (tl.length === 1 ? ' valor' : ' valores') + '). Pégalo en el bot de BetTracker.';
  } catch (e) {
    $('tlCopyInfo').textContent = 'No he podido copiar: ' + e.message;
  }
});

const KEYS = ['readStatus', 'readRequest', 'baDone', 'removedBooks', 'autoInBets', 'inBetsMeta', 'unitTimeline', 'csvHistory', 'liveHistory', 'openByBook', 'balances', 'inBets', 'balancesTs', 'balancesMeta', 'autoCash', 'bookFlags', 'balanceUnit', 'ohPlan', 'unitHistory'];
function load() {
  chrome.storage.local.get([...KEYS, 'manualOnly', 'readOnClick'], (o) => {
    if (!o.manualOnly) return migrateToManual(o);
    // From 1.38 nothing is read on its own: forget what was read before.
    if (!o.readOnClick) { chrome.storage.local.set({ readOnClick: true, autoCash: {}, autoInBets: {} }, load); return; }
    chrome.storage.sync.get({ unitValue: 0, currency: '€' }, (cfg) => {
      st = { ...o, cfg };
      render();
    });
  });
}

// Up to 1.33.1 a value read on the bookmaker's page replaced the typed one
// when it was newer. From now on only typed values count, so once, keep what
// was being shown: a read value newer than the typed one becomes the typed one.
function migrateToManual(o) {
  const out = { manualOnly: true };
  for (const [field, metaKey, autoKey] of [['balances', 'balancesMeta', 'autoCash'], ['inBets', 'inBetsMeta', 'autoInBets']]) {
    const map = { ...(o[field] || {}) }, meta = { ...(o[metaKey] || {}) };
    for (const a of Object.values(o[autoKey] || {})) {
      if (!a || !a.name || a.eur == null) continue;
      const typedNames = Object.keys(map).filter((n) => bookKey(n) === bookKey(a.name));
      const typedTs = Math.max(0, ...typedNames.map((n) => meta[n] || o.balancesTs || 0));
      if (typedNames.length && typedTs >= a.ts) continue;
      for (const n of typedNames) delete map[n];
      map[a.name] = a.eur; meta[a.name] = a.ts;
    }
    out[field] = map; out[metaKey] = meta;
  }
  chrome.storage.local.set(out, load);
}

// A redraw put off while typing happens when you leave the box.
document.addEventListener('focusout', () => setTimeout(() => { if (renderPending) render(); }, 0));
chrome.storage.onChanged.addListener((ch, area) => {
  if (area === 'sync' || KEYS.some((k) => ch[k])) load();
});
load();
