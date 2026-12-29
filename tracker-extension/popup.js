// The toolbar popup of Tracker: the bets of the casa you are on.
const $ = (id) => document.getElementById(id);
const open = (page) => { chrome.tabs.create({ url: chrome.runtime.getURL(page) }); window.close(); };
$('openLeer').addEventListener('click', async () => { await chrome.runtime.sendMessage({ type: 'showLeer' }); window.close(); });
bindSince($('since'));
$('openAjustes').addEventListener('click', () => open('ajustes.html'));

// ---- Copiar historial: historial.js (from BetTracker) is injected into the
// bookmaker's tab on demand and one of its actions is called; its panel in the
// page takes over, so this window can close.
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || '')) throw new Error('Abre primero la página de Mis apuestas.');
  return tab;
}
// The frame that holds the bets: Luckia shows its history inside a frame of
// its own (the page around it has none), so the copier and the page saver go
// in there. Elsewhere, the page itself (frame 0).
const BET_FRAMES = '.c-tickets-betscontainer-content-card[data-pin], .c-tickets-menu__button, [data-testid^="ta-BetView-"], [data-testid="ta-BetHistoryView"] [data-testid="item"], .KambiBC-my-bets-summary__coupon';
async function betFrame(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: (sel) => document.querySelectorAll(sel).length || (/(^|\.)888sport\./.test(location.hostname) ? (document.body.innerText.match(/Id\. de la apuesta/gi) || []).length : 0),
      args: [BET_FRAMES],
    });
    const hit = res.filter((r) => r.result > 0).sort((a, b) => b.result - a.result)[0];
    return hit ? hit.frameId : 0;
  } catch (_) {
    return 0;
  }
}
async function call(name, args = []) {
  try {
    const tab = await activeTab();
    // you started it: real clicks are allowed in this tab for a while
    await chrome.runtime.sendMessage({ type: 'armTrusted', tabId: tab.id });
    const target = { tabId: tab.id, frameIds: [await betFrame(tab.id)] };
    await chrome.scripting.executeScript({ target, files: ['historial.js'] });
    await chrome.scripting.executeScript({
      target,
      func: (n, a) => { window.__betTracker[n](...a); },
      args: [name, args],
    });
    window.close();
  } catch (e) {
    $('hstatus').textContent = '❌ ' + (e.message || e);
  }
}
// Each casa copies its own way: the tab's address says which, and only its
// tools are shown. Any other casa gets them all.
const CASAS = [
  { re: /betfair\./, name: 'Betfair', show: ['secNew', 'secOpen', 'secTeachOpen', 'secHtml'], newOnly: 'run', how: 'Mis apuestas → Liquidadas' },
  { re: /winamax\./, name: 'Winamax', show: ['secNew', 'secPages', 'secTeachNext', 'secHtml'], newOnly: 'pages', how: 'Mis apuestas → Finalizadas' },
  { re: /pokerstars\./, name: 'PokerStars', show: ['secNew', 'secOpenPages', 'secTeachOpen', 'secTeachNext', 'secHtml'], newOnly: 'openPages', how: 'Mis apuestas → Resueltas' },
  { re: /sportium\./, name: 'Sportium', show: ['secFlat', 'secNew', 'secOpen', 'secHtml'], newOnly: 'flat', how: 'Mis apuestas → Saldadas. Las antiguas, en «Historial de apuestas completo»' },
  { re: /luckia\./, name: 'Luckia', show: ['secPage', 'secNew', 'secOpen', 'secHtml'], newOnly: 'run', how: 'Mis apuestas → Cerradas' },
  { re: /888sport\./, name: '888sport', show: ['secFlat', 'secNew', 'secHtml'], newOnly: 'flat', how: 'Mis apuestas → Ver todo tu historial de apuestas' },
  { re: /(paf|speedybet|leovegas|retabet)\./, name: '', show: ['secFlat', 'secNew', 'secOpen', 'secHtml'], newOnly: 'flat', how: 'Mis apuestas' },
];
const OTHER = { name: '', show: ['secNew', 'secOpen', 'secPages', 'secTeachOpen', 'secTeachNext', 'secHtml'], newOnly: 'run', how: 'Mis apuestas, en las resueltas' };
const hostName = (host) => (host.replace(/^www\./, '').split('.').slice(-2, -1)[0] || '').replace(/^./, (c) => c.toUpperCase());
let casa = OTHER, onCasa = false, hasCode = true;
(async () => {
  let host = '';
  try { host = new URL((await activeTab()).url).hostname; } catch (_) {}
  casa = CASAS.find((c) => c.re.test(host)) || OTHER;
  if (!casa.name) casa = { ...casa, name: hostName(host) };
  $('histCasa').textContent = casa.name ? ' en ' + casa.name : '';
  // the page you are on, if it is a casa's
  const mine = chrome.runtime.getManifest().host_permissions.some((p) => { const d = p.split('/')[2].replace(/^\*\./, ''); return !/railway|oddshub/.test(d) && (host === d || host.endsWith('.' + d)); });
  if (mine) { $('histSave').hidden = !hasCode; $('histSave').textContent = 'Leer esta página (' + casa.name + ')'; onCasa = true; }
  $('histHow').textContent = casa.how;
  for (const id of casa.show) $(id).hidden = false;
})();

// The last numbers used.
const HIST = ['histStart', 'histCount', 'histPages', 'histOPages'];
chrome.storage.local.get(HIST, (v) => { for (const k of HIST) if (v[k]) $(k).value = v[k]; });
for (const k of HIST) $(k).addEventListener('change', () => chrome.storage.local.set({ [k]: $(k).value }));
$('histRun').addEventListener('click', () => {
  chrome.storage.local.set({ histStart: $('histStart').value, histCount: $('histCount').value });
  call('run', [{ start: $('histStart').value, count: $('histCount').value }]);
});
$('histNumber').addEventListener('click', () => call('number'));
$('histFlat').addEventListener('click', () => call('flat'));
$('histPage').addEventListener('click', () => call('page'));
$('histLearn').addEventListener('click', () => call('learn'));
$('histPaginate').addEventListener('click', () => {
  chrome.storage.local.set({ histPages: $('histPages').value });
  call('pages', [{ pages: $('histPages').value }]);
});
$('histOpenPages').addEventListener('click', () => {
  chrome.storage.local.set({ histOPages: $('histOPages').value });
  call('openPages', [{ pages: $('histOPages').value }]);
});
$('histLearnNext').addEventListener('click', () => call('learnNext'));
// The menu: this page, all the casas, or one of them, each with how it went the last time.
// leer.js reads and the tracker answers for each bet. Without the bot's code, only the
// copy by hand is left.
const LAST = { histSrc: {}, histLast: {}, botCode: '' };
const when = (at) => { const d = new Date(at), same = d.toDateString() === new Date().toDateString(); return d.toLocaleString('es-ES', same ? { hour: '2-digit', minute: '2-digit' } : { day: '2-digit', month: '2-digit' }); };
// how it ended, in three words; whole, on hovering it
function short(text) {
  if (/🔒/.test(text)) return 'sesión cerrada';
  const w = text.split('⚠️ ')[1];
  if (w || /❌/.test(text)) return (w || text.replace('❌ ', '')).split(/[.:(·]/)[0].trim();
  const news = text.match(/\d+ (nuevas?|resueltas?)/g);
  return news ? news.join(' · ') : /no falta ninguna/.test(text) ? 'no falta ninguna' : /Deshecha/.test(text) ? 'deshecha' : 'nada nuevo';
}
async function menu() {
  const { histSrc, histLast, botCode } = await chrome.storage.local.get(LAST), { now } = await chrome.storage.session.get('now');
  hasCode = String(botCode).includes('#');
  $('menu').hidden = !hasCode;
  $('noCode').hidden = hasCode;
  if (!hasCode) { $('histMore').open = $('opts').open = true; return; }
  if (onCasa) $('histSave').hidden = false;
  const on = !!(now && now.on), books = Object.keys(histSrc).sort((a, b) => a.localeCompare(b)), n = books.filter((b) => !histSrc[b].off).length;
  $('now').hidden = !on;
  if (on) { $('nowT').textContent = now.title; $('nowK').textContent = now.n > 1 ? now.i + ' de ' + now.n : ''; $('nowM').textContent = now.detail || now.text || ''; }
  $('allN').textContent = n ? '(' + n + ')' : '(abre «Mis apuestas» en una casa)';
  $('onlyOne').hidden = !books.length;
  $('casas').replaceChildren(...books.map((b) => {
    const el = document.createElement('button'), name = document.createElement('b'), st = document.createElement('span'), go = document.createElement('i'), r = histLast[b];
    el.type = 'button';
    el.className = 'item' + (histSrc[b].off ? ' off' : '');
    el.dataset.read = b;
    name.textContent = b;
    st.textContent = r ? when(r.at) + ' · ' + short(r.text) : 'sin leer aún';
    st.className = r ? r.state : '';
    el.title = r ? r.text : '';
    go.textContent = 'Leer';
    el.append(name, st, go);
    return el;
  }));
  for (const el of document.querySelectorAll('#menu button:not(#openLeer), #histOdd')) el.disabled = on || (el.id === 'readAll' && !n);
}
menu();
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'session' ? ch.now : ch.histLast || ch.histSrc) menu(); });
chrome.runtime.sendMessage({ type: 'nowSeen' }).catch(() => {});
$('nowStop').addEventListener('click', () => { $('nowM').textContent = 'Parando…'; chrome.runtime.sendMessage({ type: 'leerStop' }).catch(() => {}); });
async function read(what) {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  await chrome.runtime.sendMessage({ type: 'openLeer', back: tab ? tab.id : 0, ...what });
  window.close();
}
$('readAll').addEventListener('click', () => read({ all: true }));
$('casas').addEventListener('click', (e) => { const b = e.target.closest('[data-read]'); if (b && !b.disabled) read({ book: b.dataset.read }); });
$('histSave').addEventListener('click', async () => {
  try {
    const tab = await activeTab();
    await chrome.runtime.sendMessage({ type: 'openLeer', tab: tab.id });
    window.close();
  } catch (e) { $('hstatus').textContent = '❌ ' + (e.message || e); }
});
// «Buscar las que no sé leer», on this page: goes down to that date and saves nothing
chrome.storage.local.get({ checkTo: '' }, ({ checkTo }) => { $('oddTo').value = checkTo || new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10); });
$('histOdd').addEventListener('click', async () => {
  if (!hasCode) { open('ajustes.html'); return; }        // the tracker is who tells them: its code first
  const day = $('oddTo').value;
  if (!/^20\d\d-\d\d-\d\d$/.test(day)) { $('hstatus').textContent = 'Pon hasta qué fecha buscar.'; return; }
  try {
    const tab = await activeTab();
    await chrome.storage.local.set({ checkTo: day });
    await chrome.runtime.sendMessage({ type: 'openLeer', tab: tab.id, odd: day });
    window.close();
  } catch (e) { $('hstatus').textContent = '❌ ' + (e.message || e); }
});
// "Copiar el texto de las nuevas": from the top until the first bet you said
// you had pasted on this site (historial.js, «Ya está pegado»), the casa's own way.
$('histNew').addEventListener('click', () => {
  if (casa.newOnly === 'flat') call('flat', [{ newOnly: true }]);
  else if (casa.newOnly === 'pages') call('pages', [{ newOnly: true, pages: $('histPages').value }]);
  else if (casa.newOnly === 'openPages') call('openPages', [{ newOnly: true, pages: $('histOPages').value }]);
  else call('run', [{ newOnly: true, count: $('histCount').value }]);
});
// The page as it is, without scripts, styles or what is typed in its fields,
// to show Claude how a casa builds its bets.
$('histHtml').addEventListener('click', async () => {
  try {
    const tab = await activeTab();
    await chrome.scripting.executeScript({
      target: { tabId: tab.id, frameIds: [await betFrame(tab.id)] },
      func: () => {
        const doc = document.documentElement.cloneNode(true);
        doc.querySelectorAll('script, style, noscript, iframe, link, meta, img, video, canvas, [data-bt-panel], [data-bt-now]').forEach((el) => el.remove());
        doc.querySelectorAll('input, textarea').forEach((el) => { el.removeAttribute('value'); el.textContent = ''; });
        doc.querySelectorAll('*').forEach((el) => {
          for (const at of [...el.attributes]) {
            if (/^(on|style$|srcset$|src$)|token|auth|session|csrf/i.test(at.name) || at.value.length > 300) el.removeAttribute(at.name);
          }
        });
        const html = '<!-- ' + location.href.split('?')[0] + ' · ' + new Date().toISOString() + ' -->\n' + doc.outerHTML;
        const a = document.createElement('a');
        a.href = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }));
        a.download = 'pagina_' + location.hostname.replace(/^www\./, '').split('.')[0] + '.html';
        document.body.append(a); a.click(); a.remove();
      },
    });
    $('hstatus').style.color = '#3ecf8e';
    $('hstatus').textContent = '✓ Descargada: súbesela a Claude.';
  } catch (e) {
    $('hstatus').textContent = '❌ ' + (e.message || e);
  }
});
// Buttons taught on this site, with a way to forget them.
(async () => {
  try {
    const tab = await activeTab();
    const host = new URL(tab.url).hostname.replace(/^www\./, '');
    const mk = 'copied:' + host;
    chrome.storage.local.get(mk, (v) => {
      const m = v[mk], el = $('histMark');
      if (!m || !m.ts) {
        el.textContent = '';
        return;
      }
      const when = new Date(m.ts).toLocaleString('es-ES', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
      el.textContent = 'Última copia pegada de ' + host + ': ' + when + ' (' + m.last + ' apuesta' + (m.last === 1 ? '' : 's') + '). ';
      const forget = document.createElement('button');
      forget.type = 'button';
      forget.className = 'link';
      forget.textContent = 'olvidar';
      forget.addEventListener('click', () => chrome.storage.local.remove(mk, () => (el.textContent = 'Olvidado: la próxima vez copiará como la primera.')));
      el.appendChild(forget);
    });
    for (const [prefix, box, what] of [['sig:', 'learnedSig', 'Desplegable'], ['next:', 'learnedNext', 'Botón siguiente']]) {
      const key = prefix + host;
      chrome.storage.local.get(key, (v) => {
        if (!v[key]) return;
        const el = $(box);
        el.textContent = what + ' aprendido para ' + host + ' ✓';
        const forget = document.createElement('button');
        forget.type = 'button';
        forget.textContent = 'olvidar';
        forget.addEventListener('click', () => chrome.storage.local.remove(key, () => (el.textContent = 'Olvidado.')));
        el.appendChild(forget);
      });
    }
  } catch (_) { /* not a web page */ }
})();
