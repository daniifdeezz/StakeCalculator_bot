// The tab «¿Dónde está?» opens on its own (no «📡 Alertas» open): looks the alert
// up once, tells the bot, and closes itself.
'use strict';
chrome.storage.local.get(['bookFlags', 'botCode'], async (o) => {
  const flags = o.bookFlags || {};
  const off = new Set(Object.entries(flags).filter(([, f]) => f && f.active === false).map(([n]) => bookKey(n)));
  const reopened = new Set(Object.entries(flags).filter(([, f]) => f && f.reopen === true).map(([n]) => bookKey(n)));
  const books = MINE.filter((b) => !off.has(b)).concat(CLOSED.filter((b) => reopened.has(b)));
  const notMine = NOT_MINE.concat([...off], CLOSED.filter((b) => !reopened.has(b)));
  const q = new URLSearchParams(location.search).get('q') || '';
  const msg = await DONDE.run(q, books, notMine, o.botCode || '');
  document.getElementById('out').textContent = msg;
  if (new URLSearchParams(location.search).get('close') === '1') setTimeout(() => window.close(), 1500);
});
