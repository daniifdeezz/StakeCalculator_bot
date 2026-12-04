// OddsHub CSV -> Bet-Analytix import CSV, on the "Casas y saldos" page.
//
// Same layout as the Telegram bot's export (bot.py, build_betanalytix_csv),
// which matches Bet-Analytix's own import template: ';' separated, every field
// quoted, these 20 columns in this order. Bookmaker, Tipster, Category,
// Competition and BetType must match entries that already exist in the
// Bet-Analytix account or the row is rejected, so they stay blank and the
// bookmaker and league go in the comment instead.
// Uses parseCSV, unitAt, minuteKey, pad2, num, $ and esc from casas.js.
'use strict';

const BA_HEADER = ['Date', 'Type', 'Sport', 'Label', 'Odds', 'Stake', 'State',
  'Bookmaker', 'Tipster', 'Category', 'Competition', 'BetType',
  'Closing', 'EstimatedProbability', 'Commission', 'Live',
  'Freebet', 'Cashout', 'EachWay', 'Comment'];
// R = refunded (stake back). "C" is "cancelled" in Bet-Analytix and is not
// counted as refunded, so voids must go as R.
const BA_STATE = { won: 'W', lost: 'L', void: 'R', refund: 'R', refunded: 'R', push: 'R',
  'half-won': 'HW', 'half won': 'HW', 'half-lost': 'HL', 'half lost': 'HL', pending: 'P' };
// OddsHub sport -> exact Bet-Analytix name (as in the bot); unknown -> Football.
const BA_SPORTS = {
  'football': 'Football', 'soccer': 'Football', 'tennis': 'Tennis', 'basketball': 'Basketball',
  'rugby': 'Rugby', 'rugby union': 'Rugby', 'rugby league': 'Rugby', 'handball': 'Handball',
  'volleyball': 'Volleyball', 'ice hockey': 'Ice hockey', 'american football': 'US Football',
  'canadian football': 'Canadian Football', 'aussie rules': 'Australian Football',
  'australian rules': 'Australian Football', 'baseball': 'Baseball', 'boxing': 'Boxe',
  'badminton': 'Badminton', 'golf': 'Golf', 'darts': 'Dart', 'snooker': 'Snooker',
  'cycling': 'Cycling', 'table tennis': 'Table tennis', 'horse racing': 'Horse racing',
  'esports': 'eSport', 'cricket': 'Cricket', 'mma': 'MMA', 'futsal': 'Futsal',
  'water polo': 'Water Polo', 'floorball': 'Floorball', 'motorsport': 'Car-Motorbike',
};

const baQuote = (v) => '"' + String(v == null ? '' : v).replace(/"/g, '""') + '"';
const baDate = (d) => pad2(d.getDate()) + '/' + pad2(d.getMonth() + 1) + '/' + d.getFullYear() + ' ' + pad2(d.getHours()) + ':' + pad2(d.getMinutes());
const baLine = (l) => (l === '' || l == null || isNaN(num(l)) ? '' : String(num(l)));
const baSigned = (l) => { const v = num(l); return isNaN(v) ? '' : (v > 0 ? '+' : '') + v; };
const baMonth = (d) => d.getFullYear() + '-' + pad2(d.getMonth() + 1); // local time, as shown
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

// "Over 2.5", "Stoke City -1.5", "Millwall FC Over 1.5 Bookings"… from
// OddsHub's Market / Selection / Line and the two teams of the event.
function baLabel(market, sel, line, home, away) {
  const m = market.toLowerCase(), s = sel.toLowerCase();
  const team = s === 'home' ? home : s === 'away' ? away : null;
  const side = /home$/.test(m) ? home : /away$/.test(m) ? away : null; // "Team Total Home", "Bookings Totals Away"
  const ou = s === 'over' || s === 'under' ? cap(s) + ' ' + baLine(line) : null;
  const qual = /\bht\b|1st half/.test(m) ? ' 1st half' : /regulation/.test(m) ? ' (regular time)' : /\(games\)/.test(m) ? ' games' : '';
  if (m === 'ml' || m.startsWith('moneyline') || m === '1x2') return s === 'draw' ? 'Draw' : (team || sel);
  if (m.startsWith('draw no bet')) return (team || sel) + ' DNB';
  if (m.startsWith('double chance')) return 'Double chance ' + sel.toUpperCase();
  if (m.startsWith('spread') || m.startsWith('handicap') || m.startsWith('asian handicap')) return (team || sel) + ' ' + baSigned(line) + qual;
  if (m.startsWith('team total') && ou) return (side ? side + ' ' : '') + ou + qual;
  if (m.startsWith('bookings') && ou) return (side ? side + ' ' : '') + ou + ' bookings';
  if (m.startsWith('corners') && ou) return (side ? side + ' ' : '') + ou + ' corners';
  if (m.startsWith('totals') && ou) return ou + qual;
  if (m.startsWith('player props')) return sel + (baLine(line) ? ' ' + baLine(line) : '');
  return [market, team || (ou || sel), ou ? '' : baLine(line)].filter(Boolean).join(' ');
}

// Does the label already name one of the teams? Then the fixture is not
// repeated in it (same rule as the bot).
function namesTeam(label, home, away) {
  const l = label.toLowerCase();
  return [home, away].some((t) => t && l.includes(t.toLowerCase()));
}

// OddsHub's "Per day" table counts each bet on its match's day (kickoff, in
// local time): checked against it, all 21 days of November match exactly.
function kickoffOf(kickoff) {
  const k = new Date(kickoff);
  return isNaN(k) ? null : k;
}

// rows of the OddsHub export -> { csv, n, skipped, keys }. A bet is known by
// when it was placed, its event and its selection: settled bets already
// exported (opts.done) are left out, so nothing is imported twice.
function toBetAnalytix(text, opts) {
  const rows = parseCSV(text.replace(/^﻿/, ''));
  if (rows.length < 2) throw new Error('El archivo está vacío');
  const h = rows[0].map((x) => x.trim().toLowerCase());
  const col = (n) => h.indexOf(n);
  const need = ['date', 'sport', 'event', 'market', 'selection', 'bookmaker', 'odds', 'stake', 'result'];
  const missing = need.filter((n) => col(n) < 0);
  if (missing.length) throw new Error('No parece un CSV de OddsHub (falta ' + missing.join(', ') + ')');
  const get = (r, n) => (col(n) >= 0 && r[col(n)] != null ? String(r[col(n)]).trim() : '');
  const out = [BA_HEADER.map(baQuote).join(';')];
  const months = new Set();
  const skipped = { pending: 0, done: 0, unknown: 0, bad: 0 };
  let n = 0;
  const keys = [];
  const bets = rows.slice(1).filter((r) => r.length > 1)
    .map((r) => ({ r, d: new Date(get(r, 'date')) }))
    .sort((a, b) => a.d - b.d);
  for (const { r, d } of bets) {
    const units = num(get(r, 'stake')), odds = num(get(r, 'odds'));
    if (isNaN(d) || !(units > 0) || !(odds > 1)) { skipped.bad++; continue; }
    const res = get(r, 'result').toLowerCase();
    const state = BA_STATE[res];
    // Date written for Bet-Analytix: when placed, or (option) the match's
    // kickoff, so its days and months match OddsHub's. Pending ones too.
    const shownDate = opts.dateBy === 'kickoff' ? kickoffOf(get(r, 'kickoff')) || d : d;
    if (opts.month && baMonth(shownDate) !== opts.month) continue;
    if (!state) { skipped.unknown++; continue; }
    if (state === 'P' && !opts.pending) { skipped.pending++; continue; }
    // The casa and the odds too: the same bet at two casas in the same minute
    // is two bets. Keys written before (without them) still count as done.
    const oldKey = d.toISOString().slice(0, 16) + '|' + get(r, 'event') + '|' + get(r, 'market') + '|' + get(r, 'selection') + '|' + get(r, 'line');
    const key = oldKey + '|' + get(r, 'bookmaker') + '|' + odds.toFixed(3);
    if (state !== 'P' && opts.done && (opts.done.has(key) || opts.done.has(oldKey))) { skipped.done++; continue; }
    const event = get(r, 'event');
    const [home, away] = event.split(/\s+(?:v|vs\.?)\s+/i);
    const label0 = baLabel(get(r, 'market'), get(r, 'selection'), get(r, 'line'), home || '', away || '');
    const fixture = home && away ? home + ' vs ' + away : event;
    const label = namesTeam(label0, home, away) || !fixture ? label0 : label0 + ' (' + fixture + ')';
    const stake = opts.unit === 'u' ? units : units * unitAt(d);
    // Closing: Pinnacle's no-vig closing price (OddsHub's "Closing Fair"), the
    // one OddsHub's CLV uses. "Closing Odds" still has the margin in it and
    // made Bet-Analytix's CLV about twice the real one.
    const closing = num(get(r, 'closing fair'));
    const fair = num(get(r, 'fair at track'));
    const ev = num(get(r, 'ev %'));
    let ko = '';
    const kd = new Date(get(r, 'kickoff'));
    if (!isNaN(kd)) ko = kd.getFullYear() + '-' + pad2(kd.getMonth() + 1) + '-' + pad2(kd.getDate()) + ' ' + pad2(kd.getHours()) + ':' + pad2(kd.getMinutes());
    const comment = [
      !isNaN(ev) ? 'EV ' + (Math.round(ev * 10) / 10) + '%' : '',
      fixture,
      ko ? 'KO ' + ko : '',
      get(r, 'bookmaker'),
      get(r, 'league'),
    ].filter(Boolean).join(' | ');
    out.push([
      baDate(shownDate), 'Simple', BA_SPORTS[get(r, 'sport').toLowerCase()] || 'Football', label,
      odds.toFixed(3), stake.toFixed(2), state,
      '', '', '', '', '',
      closing > 1 ? closing.toFixed(3) : '',
      fair > 1 ? (Math.round(10000 / fair) / 100).toFixed(2) : '',
      '', '', '', '', '', comment,
    ].map(baQuote).join(';'));
    n++;
    months.add(baMonth(shownDate));
    if (state !== 'P') keys.push(key); // pending ones go again once settled
  }
  return { csv: out.join('\r\n') + '\r\n', n, skipped, keys, months: [...months].sort().reverse() };
}

// ---------- page ----------
// Pick the OddsHub CSV once; then download everything or one month at a time.
const BA_MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
let baFile = null; // { name, text, months: ['2026-11', …] }

const baOpts = (month) => ({
  unit: $('baUnit').value, pending: $('baPending').checked, month, dateBy: $('baDate').value,
  done: $('baNew').checked ? new Set(st.baDone || []) : null,
});

function baRender() {
  const n = (st.baDone || []).length;
  $('baDoneInfo').textContent = n ? n + ' apuestas ya exportadas: no se repiten.' : 'Todavía no has exportado ninguna.';
  $('baForget').hidden = !n;
  const box = $('baMonths');
  if (!baFile) { box.innerHTML = ''; return; }
  // Months by the date chosen (when placed / match day).
  try { baFile.months = toBetAnalytix(baFile.text, { unit: 'u', pending: true, dateBy: $('baDate').value }).months; } catch (e) { /* kept */ }
  let html = '<div class="muted" style="margin-bottom:8px">' + esc(baFile.name) + ' · descarga:</div><div class="row">';
  for (const m of [null, ...baFile.months]) {
    let r;
    try { r = toBetAnalytix(baFile.text, baOpts(m)); } catch (e) { continue; }
    const label = m ? cap(BA_MONTHS[+m.slice(5) - 1]) + ' ' + m.slice(0, 4) : 'Todo';
    html += '<button type="button" class="' + (m ? '' : 'primary') + '" data-m="' + (m || '') + '"' + (r.n ? '' : ' disabled style="opacity:.45;cursor:default"') +
      '>' + label + ' <span class="' + (m ? 'muted' : '') + '">' + r.n + '</span></button>';
  }
  box.innerHTML = html + '</div>';
  box.querySelectorAll('button[data-m]').forEach((b) => b.addEventListener('click', () => baDownload(b.dataset.m || null)));
}

function baDownload(month) {
  const info = $('baInfo');
  try {
    const r = toBetAnalytix(baFile.text, baOpts(month));
    const sk = r.skipped;
    const notes = [
      sk.done ? sk.done + ' ya exportadas' : '',
      sk.pending ? sk.pending + ' pendientes' : '',
      sk.unknown ? sk.unknown + ' con resultado desconocido' : '',
      sk.bad ? sk.bad + ' filas sin fecha, cuota o stake' : '',
    ].filter(Boolean);
    if (!r.n) {
      info.innerHTML = '<span class="warn">No hay apuestas nuevas que exportar.</span>' + (notes.length ? ' Omitidas: ' + esc(notes.join(', ')) + '.' : '');
      return;
    }
    const d = new Date();
    const name = 'betanalytix-' + (month || d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate())) + '.csv';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([r.csv], { type: 'text/csv;charset=utf-8' }));
    a.download = name;
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    info.innerHTML = '<span class="pos">✓ ' + r.n + ' apuestas convertidas</span> → ' + esc(name) + (notes.length ? ' · Omitidas: ' + esc(notes.join(', ')) : '');
    chrome.storage.local.set({ baDone: [...new Set([...(st.baDone || []), ...r.keys])] });
  } catch (err) {
    info.innerHTML = '<span class="neg">No se pudo convertir: ' + esc(err.message) + '</span>';
  }
}

$('baForget').addEventListener('click', () => {
  if (confirm('¿Olvidar las apuestas ya exportadas? La próxima conversión las incluirá todas otra vez.')) chrome.storage.local.set({ baDone: [] });
});
try { const v = localStorage.getItem('baDate'); if (v) $('baDate').value = v; } catch (e) { /* no storage */ }
try { const v = localStorage.getItem('baUnit'); if (v) $('baUnit').value = v; } catch (e) { /* no storage */ }
$('baUnit').addEventListener('change', () => { try { localStorage.setItem('baUnit', $('baUnit').value); } catch (e) { /* no storage */ } });
$('baDate').addEventListener('change', () => { try { localStorage.setItem('baDate', $('baDate').value); } catch (e) { /* no storage */ } baRender(); });
for (const id of ['baUnit', 'baNew', 'baPending']) $(id).addEventListener('change', baRender);
$('baBtn').addEventListener('click', () => $('baCsv').click());
$('baCsv').addEventListener('change', async () => {
  const f = $('baCsv').files[0];
  $('baCsv').value = '';
  if (!f) return;
  $('baInfo').textContent = '';
  try {
    const text = await f.text();
    toBetAnalytix(text, { unit: 'u' }); // checks it is an OddsHub CSV
    const rows = parseCSV(text.replace(/^﻿/, ''));
    const iDate = rows[0].map((x) => x.trim().toLowerCase()).indexOf('date');
    const months = [...new Set(rows.slice(1).map((r) => new Date(r[iDate])).filter((d) => !isNaN(d)).map(baMonth))].sort().reverse();
    baFile = { name: f.name, text, months };
    baRender();
  } catch (err) {
    baFile = null; baRender();
    $('baInfo').innerHTML = '<span class="neg">No se pudo leer: ' + esc(err.message) + '</span>';
  }
});
