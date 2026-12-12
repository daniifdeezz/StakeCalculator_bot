// How fresh OddsHub's Pinnacle price is for a bet (only reads the page).
//
// The terminal row does not say when Pinnacle last moved; the bet's panel
// does ("Movements": Time · No vig · Price · Max bet, newest first). When you
// open a bet, its newest movement is read and its row shows, under "updated
// …", how long ago Pinnacle last moved, as a live timer. If that movement's
// fair (No vig) is not the one the row uses, the row also shows the fair and
// the EV with the newest one: the row can lag the panel (fair 1.63 in the row,
// 1.685 in Movements a minute later: +10.2 % was really +6.8 %).
//
// A movement is a change of Pinnacle's price: a quiet market can go minutes
// without one and still be up to date. A long time with no movement while
// the soft's price moves is what to distrust.
(() => {
  'use strict';
  if (window !== window.top) return;

  const FAIR_RE = /fair\s*:?\s*(\d+(?:[.,]\d+)?)/i;
  const AT_PIN_RE = /(\d+[.,]\d+)\s*at\s*pinnacle/i;
  const TIME_RE = /^\s*(\d{1,2}):(\d{2})(?::(\d{2}))?/;
  const num = (s) => parseFloat(String(s).replace(',', '.'));
  let enabled = true;

  // bet key -> { t: ms of the newest movement, fair, price, seen: ms read }
  const fresh = new Map();
  let selected = null;              // the row last clicked: { key, home }

  const trackOf = (tr) => {
    const l = [...tr.querySelectorAll('[aria-label]')].map((b) => b.getAttribute('aria-label')).find((x) => /^track:/i.test(x));
    return l ? l.replace(/^track:\s*/i, '') : null;
  };
  const eventOf = (tr) => ((tr.innerText || '').split('\n').map((x) => x.trim()).find((x) => /\S\s+v\s+\S/.test(x)) || '');
  // A terminal row: it has a Track button and a bookmaker link.
  function rowKey(tr) {
    const track = trackOf(tr);
    return track ? eventOf(tr) + '|' + track : null;
  }

  document.addEventListener('click', (e) => {
    const tr = e.target && e.target.closest && e.target.closest('tr');
    if (!tr) return;
    const key = rowKey(tr);
    if (!key) return;
    selected = { key, home: (eventOf(tr).split(/\s+v\s+/)[0] || '').trim() };
    setTimeout(readPanel, 300);
  }, true);

  // "11:36:15" today (yesterday if that is still to come).
  function timeToday(h, m, s) {
    const d = new Date();
    d.setHours(+h, +m, +(s || 0), 0);
    if (d.getTime() - Date.now() > 5 * 60 * 1000) d.setDate(d.getDate() - 1);
    return d.getTime();
  }

  // The open panel's Movements table: its newest row.
  function readPanel() {
    if (!enabled || !selected) return;
    const head = [...document.querySelectorAll('h3 button, h3')].find((b) => /^\s*movements\s*$/i.test(b.textContent));
    const section = head && head.closest('section');
    if (!section) return;
    // the panel must be this bet's when it names a match
    const panel = section.parentElement || section;
    const ptext = panel.textContent || '';
    if (selected.home && /\sv\s/.test(ptext) && !ptext.includes(selected.home)) return;
    const row = [...section.querySelectorAll('tbody tr')].find((r) => {
      const td = r.querySelectorAll('td');
      return td.length >= 3 && TIME_RE.test(td[0].textContent);
    });
    if (!row) return;
    const td = row.querySelectorAll('td');
    const m = td[0].textContent.match(TIME_RE);
    const fair = num(td[1].textContent);
    const price = num((td[2].textContent.match(/\d+[.,]\d+/) || [])[0]);
    const rec = { t: timeToday(m[1], m[2], m[3]), fair: fair > 1 ? fair : null, price: price > 1 ? price : null, seen: Date.now() };
    const old = fresh.get(selected.key);
    if (!old || old.t !== rec.t || old.fair !== rec.fair) fresh.set(selected.key, rec);
    else old.seen = rec.seen;
    paint();
  }

  const ago = (ms) => {
    const s = Math.max(0, Math.round(ms / 1000));
    if (s < 60) return s + 's';
    if (s < 3600) return Math.floor(s / 60) + 'm ' + String(s % 60).padStart(2, '0') + 's';
    return Math.floor(s / 3600) + 'h ' + String(Math.floor(s / 60) % 60).padStart(2, '0') + 'm';
  };

  // Where the label goes: the row's "updated …" text, else its last cell.
  function anchor(tr) {
    const els = tr.querySelectorAll('span, div, td, p');
    for (const el of els) {
      if (el.children.length === 0 && /^\s*updated\b/i.test(el.textContent)) return el;
    }
    const cells = tr.querySelectorAll('td');
    return cells.length > 1 ? cells[cells.length - 2] : null;
  }

  function rowFair(tr) {
    const t = tr.textContent || '';
    const f = t.match(FAIR_RE) || t.match(AT_PIN_RE);
    return f ? num(f[1]) : null;
  }
  function rowOdds(tr) {
    const link = tr.querySelector('a[data-testid="bet-at"]');
    if (!link) return null;
    const p = link.querySelector('[data-price]');
    if (p) return num(p.getAttribute('data-price'));
    const all = (link.textContent.match(/\d+[.,]\d+/g) || []).map(num).filter((x) => x > 1);
    return all.length ? all[all.length - 1] : null;
  }

  function clear(el) {
    el.removeAttribute('data-osc-pinn');
    el.removeAttribute('data-osc-pinntone');
    el.removeAttribute('data-osc-pinnfair');
    el.removeAttribute('title');
  }

  function paint() {
    if (!enabled) {
      document.querySelectorAll('[data-osc-pinn]').forEach(clear);
      return;
    }
    const now = Date.now();
    const done = new Set();
    for (const tr of document.querySelectorAll('tr')) {
      if (!fresh.size) break;
      const key = rowKey(tr);
      const rec = key && fresh.get(key);
      if (!rec) continue;
      const el = anchor(tr);
      if (!el) continue;
      done.add(el);
      const age = now - rec.t;
      const tone = age < 60 * 1000 ? 'ok' : age < 5 * 60 * 1000 ? 'mid' : 'old';
      const text = 'Pinnacle: hace ' + ago(age);
      if (el.getAttribute('data-osc-pinn') !== text) el.setAttribute('data-osc-pinn', text);
      if (el.getAttribute('data-osc-pinntone') !== tone) el.setAttribute('data-osc-pinntone', tone);
      // the row's fair against the newest movement's
      const rf = rowFair(tr), odds = rowOdds(tr);
      let extra = '';
      if (rec.fair && rf && Math.abs(rf / rec.fair - 1) > 0.005) {
        const ev = odds ? (odds / rec.fair - 1) * 100 : null;
        extra = 'fair ' + rec.fair.toFixed(3) + (ev != null ? ' → EV ' + (ev >= 0 ? '+' : '') + ev.toFixed(1) + '%' : '');
      }
      if ((el.getAttribute('data-osc-pinnfair') || '') !== extra) {
        if (extra) el.setAttribute('data-osc-pinnfair', extra);
        else el.removeAttribute('data-osc-pinnfair');
      }
      const title = 'Último movimiento de Pinnacle en el panel de la apuesta: ' + new Date(rec.t).toLocaleTimeString() +
        (rec.price ? ' · cuota ' + rec.price : '') + (rec.fair ? ' · fair (sin margen) ' + rec.fair : '') +
        '. Leído al abrir la apuesta (' + new Date(rec.seen).toLocaleTimeString() + '): ábrela otra vez para refrescarlo.' +
        ' Que Pinnacle no se mueva no siempre es que esté desactualizado: un mercado tranquilo puede pasar minutos igual.';
      if (el.getAttribute('title') !== title) el.setAttribute('title', title);
    }
    document.querySelectorAll('[data-osc-pinn]').forEach((el) => { if (!done.has(el)) clear(el); });
  }

  const style = document.createElement('style');
  style.textContent =
    '[data-osc-pinn]::after{content:attr(data-osc-pinn);display:block;font-size:11px;font-weight:700;white-space:nowrap;margin-top:2px;}' +
    '[data-osc-pinn][data-osc-pinnfair]::after{content:attr(data-osc-pinn) "\\A" attr(data-osc-pinnfair);white-space:pre;}' +
    '[data-osc-pinntone=ok]::after{color:#2ecc71;}' +
    '[data-osc-pinntone=mid]::after{color:#f5a623;}' +
    '[data-osc-pinntone=old]::after{color:#ff4d4d;}' +
    '[data-osc-pinnfair]::after{color:#ff4d4d !important;}';
  (document.head || document.documentElement).appendChild(style);

  // The panel updates live while open; the timers tick every second.
  let queued = false;
  new MutationObserver(() => {
    if (queued || !selected) return;
    queued = true;
    setTimeout(() => { queued = false; readPanel(); }, 250);
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  setInterval(() => { if (!document.hidden && fresh.size) paint(); }, 1000);

  try {
    chrome.storage.sync.get({ enabled: true, pinnFresh: true }, (o) => { enabled = o.enabled !== false && o.pinnFresh !== false; paint(); });
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area !== 'sync' || !(ch.enabled || ch.pinnFresh)) return;
      chrome.storage.sync.get({ enabled: true, pinnFresh: true }, (o) => { enabled = o.enabled !== false && o.pinnFresh !== false; paint(); });
    });
  } catch (e) { /* extension reloaded */ }
})();
