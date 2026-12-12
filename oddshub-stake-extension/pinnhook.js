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

  window.fetch = function (input, init) {
    const p = ofetch.apply(this, arguments);
    try {
      const url = typeof input === 'string' ? input : input && input.url ? input.url : String(input || '');
      if (API.test(url)) {
        const h = (init && init.headers) || (typeof Request !== 'undefined' && input instanceof Request ? input.headers : null);
        if (h) hdrs = new Headers(h);
        p.then((r) => (r.ok ? r.clone().json() : null))
          .then((data) => { if (data) keep({ type: 'data', kind: kindOf(url), url: abs(url), data }); })
          .catch(() => {});
      }
    } catch (e) { /* never break the page */ }
    return p;
  };

  const xopen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    try {
      if (API.test(String(url))) {
        const u = abs(url);
        this.addEventListener('load', () => {
          try { if (this.status >= 200 && this.status < 300) keep({ type: 'data', kind: kindOf(u), url: u, data: JSON.parse(this.responseText) }); } catch (e) { /* not JSON */ }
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
    ofetch(m.url, { credentials: 'include', headers: hdrs || undefined })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('HTTP ' + r.status))))
      .then((data) => post({ type: 'answer', id: m.id, url: abs(m.url), data }))
      .catch((err) => post({ type: 'answer', id: m.id, error: String(err && err.message || err) }));
  });
})();
