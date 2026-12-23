// Runs in OddsHub's own page (world MAIN), before its code: passes the
// terminal's data to pinnfresh.js and asks for a bet's detail like the page
// does when you open it. Only reads.
//
// - The page's answers from /api/terminal/value-bets (the rows: eventId,
//   market, side, hdp of each) and /api/realtime/detail (a bet's Pinnacle
//   history) are copied to pinnfresh.js (window.postMessage).
// - pinnfresh.js asks here for /api/realtime/detail?… of a row: fetched as
//   the page fetches it (same headers as its own last API call), never
//   another address.
(() => {
  'use strict';
  if (window.__oscPinnHook) return;
  window.__oscPinnHook = true;
  const API = /\/api\/(terminal\/value-bets|realtime\/detail)\b/;
  const ofetch = window.fetch;
  let hdrs = null;        // the headers of the page's own last API call, reused for ours
  const post = (msg) => { try { window.postMessage({ __oscPinn: 1, ...msg }, location.origin); } catch (e) { /* not cloneable */ } };
  // the page's first answers come before pinnfresh.js starts: kept, and sent
  // again when it says hello
  const kept = [];
  const keep = (msg) => { kept.push(msg); if (kept.length > 30) kept.shift(); post(msg); };
  const kindOf = (url) => (/realtime\/detail/.test(url) ? 'detail' : 'rows');
  const abs = (url) => { try { return new URL(url, location.href).href; } catch (e) { return String(url); } };

  // For «Copiar diagnóstico»: the last answer of each of the site's /api/
  // addresses (its data only, read by diag.js when you press the button).
  // Account addresses are listed without their content.
  const ANY_API = /^\/api\//;
  const ACCOUNT = /auth|user|account|billing|subscri|session|profile|login|logout|\/me\b|payment|invoice|stripe|token/i;
  const log = window.__oscApiLog = new Map();
  const note = (url, status, data) => {
    try {
      const u = new URL(url, location.href);
      if (u.origin !== location.origin || !ANY_API.test(u.pathname)) return;
      const key = u.pathname.replace(/\/\d{3,}(?=\/|$)/g, '/{n}');
      log.delete(key);
      log.set(key, { path: u.pathname, query: [...u.searchParams.keys()], q: u.search.slice(0, 200), status, at: Date.now(),
        data: ACCOUNT.test(u.pathname) ? undefined : data, account: ACCOUNT.test(u.pathname) });
      while (log.size > 30) log.delete(log.keys().next().value);
    } catch (e) { /* never break the page */ }
  };

  window.fetch = function (input, init) {
    const p = ofetch.apply(this, arguments);
    try {
      const url = typeof input === 'string' ? input : input && input.url ? input.url : String(input || '');
      if (/\/api\//.test(url)) {
        // the page's own API headers, for «Buscar en OddsHub» (ohlookup.js): asks as the page does
        const h0 = (init && init.headers) || (typeof Request !== 'undefined' && input instanceof Request ? input.headers : null);
        if (h0) { try { window.__oscApiHdrs = Object.fromEntries(new Headers(h0)); } catch (e) { /* odd headers */ } }
      }
      if (/\/api\//.test(url) && !API.test(url)) {
        p.then((r) => { const ct = r.headers.get('content-type') || ''; return /json/.test(ct) ? r.clone().json().then((d) => note(url, r.status, d)) : note(url, r.status); })
          .catch(() => {});
      }
      if (API.test(url)) {
        const h = (init && init.headers) || (typeof Request !== 'undefined' && input instanceof Request ? input.headers : null);
        if (h) hdrs = new Headers(h);
        p.then((r) => (r.ok ? r.clone().json() : null))
          .then((data) => { if (data) { note(url, 200, data); keep({ type: 'data', kind: kindOf(url), url: abs(url), data }); } })
          .catch(() => {});
      }
    } catch (e) { /* never break the page */ }
    return p;
  };

  const xopen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    try {
      if (/\/api\//.test(String(url)) && !API.test(String(url))) {
        const u = abs(url);
        this.addEventListener('load', () => { try { note(u, this.status, JSON.parse(this.responseText)); } catch (e) { note(u, this.status); } });
      }
      if (API.test(String(url))) {
        const u = abs(url);
        this.addEventListener('load', () => {
          try { if (this.status >= 200 && this.status < 300) { const d = JSON.parse(this.responseText); note(u, this.status, d); keep({ type: 'data', kind: kindOf(u), url: u, data: d }); } } catch (e) { /* not JSON */ }
        });
      }
    } catch (e) { /* never break the page */ }
    return xopen.apply(this, arguments);
  };

  window.addEventListener('message', (e) => {
    const m = e.data;
    if (e.source !== window || !m || m.__oscPinn !== 1) return;
    if (m.type === 'hello') { for (const k of kept) post(k); return; }
    if (m.type !== 'ask') return;
    // only a bet's detail, on this site
    if (typeof m.url !== 'string' || !/^\/api\/realtime\/detail\?[\w%=&.+,\-]*$/.test(m.url)) return;
    // the alerts' readings (ohlookup.js) keep OddsHub's budget here: OddsHub asked us to
    // wait, or most of the minute's requests are taken → this one waits for the next turn
    // (PAGE a minute at most while the alerts are reading)
    const net = window.__oscNet15, PAGE = 10;
    if (net) {
      const t = Date.now();
      net.sent = net.sent.filter((x) => t - x.at < 60e3);
      const mine = net.sent.filter((x) => x.page).length;
      if (t < net.pause || net.sent.length >= 30 || (mine >= PAGE && net.sent.length > mine)) { post({ type: 'answer', id: m.id, error: 'pausa (OddsHub)' }); return; }
      net.sent.push({ at: t, page: true });
    }
    ofetch(m.url, { credentials: 'include', headers: hdrs || undefined })
      .then((r) => {
        if (r.status === 429 && net) { net.pause = Date.now() + net.backoff; net.backoff = Math.min(net.backoff * 2, 120e3); }
        return r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status));
      })
      .then((data) => post({ type: 'answer', id: m.id, url: abs(m.url), data }))
      .catch((err) => post({ type: 'answer', id: m.id, error: String(err && err.message || err) }));
  });
})();
