// The toolbar popup: the on/off switch, OddsHub's plan, the last stake worked
// out, and the way to "Casas y saldos" and to Configuración (every setting).
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get({ enabled: true }, (cfg) => { $('enabled').checked = cfg.enabled; });
$('enabled').addEventListener('change', () => {
  const on = $('enabled').checked;
  chrome.storage.sync.set({ enabled: on }, () => {
    $('status').textContent = on ? 'Activada' : 'Apagada';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
});

chrome.storage.local.get(['ohPlan', 'bookieReading'], ({ ohPlan: p, bookieReading: r }) => {
  $('plan').textContent = p
    ? `Plan de OddsHub: banca ${p.bankroll}u · Kelly ${p.kelly} % · máx. ${p.maxUnits}u` +
      (p.unitValue > 0 ? ` · 1u = ${p.unitValue} ${p.currency}` : ' · sin valor de unidad')
    : 'Plan de OddsHub sin leer: abre Ajustes → Staking plan en OddsHub.';
  if (r && Date.now() - r.ts < 30 * 60 * 1000) {
    $('last').textContent = `Última: ${r.name || ''} @ ${r.odds} → ${r.units}u` +
      (r.euros != null ? ` · ${r.euros} ${r.currency}` : '');
  }
});

const open = (page) => { chrome.tabs.create({ url: chrome.runtime.getURL(page) }); window.close(); };
$('openCasas').addEventListener('click', () => open('casas.html'));
$('openAjustes').addEventListener('click', () => open('ajustes.html'));
$('openBuscar').addEventListener('click', () => open('buscar.html'));
$('openLeer').addEventListener('click', () => open('leer.html'));
// «📡 Alertas»: the one already open if there is one
$('openAlertas').addEventListener('click', async () => {
  const ok = await chrome.runtime.sendMessage({ type: 'alertasPing' }).catch(() => null);
  const [t] = ok ? await chrome.tabs.query({ url: chrome.runtime.getURL('alertas.html') + '*' }).catch(() => []) : [];
  if (t) { chrome.tabs.update(t.id, { active: true }); chrome.windows.update(t.windowId, { focused: true }); window.close(); } else open('alertas.html');
});
// is Telegram being read right now? (tgwatch.js beats every 20 s while it reads)
const tgState = async () => {
  const { tgWatch } = await chrome.storage.local.get({ tgWatch: false });
  const { tgState: s } = await chrome.storage.session.get({ tgState: null });
  const fresh = s && Date.now() - s.at < 50e3;
  $('tgState').textContent = !tgWatch ? '' : !fresh ? '⚪ Telegram Web no está abierto (o recárgalo)' :
    s.reading ? '🟢 En directo: leyendo «' + s.folder + '»' : '⚪ Selecciona la carpeta «' + s.folder + '» en Telegram';
};
tgState();
chrome.storage.local.get({ tgWatch: false }, (o) => { $('tgWatch').checked = o.tgWatch; });
$('tgWatch').addEventListener('change', () => {
  const on = $('tgWatch').checked;
  chrome.storage.local.set({ tgWatch: on }, () => {
    $('status').textContent = on ? '📡 Leyendo alertas: deja abiertos Telegram Web y OddsHub.' : 'Ya no leo alertas.';
    setTimeout(() => ($('status').textContent = ''), 2500);
    setTimeout(tgState, 600);
  });
});

// ---- 🔬 Copiar diagnóstico: diag.js in the open tab (OddsHub or Telegram
// Web), its text to the clipboard to send to Claude.
$('diagCopy').addEventListener('click', async () => {
  const st = $('dstatus');
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab || !/^https:\/\/([\w-]+\.)*(oddshub\.io|telegram\.org)\//.test(tab.url || '')) throw new Error('Ábrelo en OddsHub o en Telegram Web.');
    // Telegram: beside «Leer alertas» (tgwatch.js, the extension's own world), to see what it saw
    const world = /telegram\.org\//.test(tab.url) ? 'ISOLATED' : 'MAIN';
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['diag.js'], world });
    const text = (res && res.result) || '';
    if (!text) throw new Error('No he podido leer la página.');
    await navigator.clipboard.writeText('Extensión ' + chrome.runtime.getManifest().version + '\n' + text);
    st.style.color = '#3ecf8e';
    st.textContent = '✓ Copiado (' + Math.round(text.length / 1000) + ' mil letras): pégaselo a Claude.';
  } catch (e) {
    st.style.color = '';
    st.textContent = '❌ ' + (e.message || e);
  }
});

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
const BET_FRAMES = '.c-tickets-betscontainer-content-card[data-pin], [data-testid^="ta-BetView-"]';
async function betFrame(tabId) {
  try {
    const res = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: (sel) => document.querySelectorAll(sel).length,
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
  { re: /betfair\./, name: 'Betfair', show: ['secNew', 'secOpen', 'secTeachOpen', 'secHtml'], newOnly: 'run',
    how: 'Mis apuestas → Liquidadas. Despliega cada apuesta («Mostrar información de selección») y copia su texto.' },
  { re: /winamax\./, name: 'Winamax', show: ['secNew', 'secPages', 'secTeachNext', 'secHtml'], newOnly: 'pages',
    how: 'Mis apuestas → Finalizadas. Copia cada página y pasa a la siguiente.' },
  { re: /pokerstars\./, name: 'PokerStars', show: ['secNew', 'secOpenPages', 'secTeachOpen', 'secTeachNext', 'secHtml'], newOnly: 'openPages',
    how: 'Mis apuestas → Resueltas. Abre las apuestas de la página una a una (solo se abre una a la vez), las copia y pasa a la página siguiente.' },
  { re: /versus\./, name: 'Versus', show: ['secFlat', 'secNew', 'secHtml'], newOnly: 'flat',
    how: 'Mis apuestas (o «Historial de apuestas completo» para las antiguas). Cada tarjeta ya enseña todo, no hay que abrir nada: «Copiar la lista» copia las que salen (y baja si cargan más); «Copiar apuestas nuevas», solo las que no copiaste.' },
  { re: /luckia\./, name: 'Luckia', show: ['secPage', 'secNew', 'secOpen', 'secHtml'], newOnly: 'run',
    how: 'Mis apuestas → Cerradas. «Copiar esta página» abre cada tarjeta (una a una), copia su detalle y la cierra. Para la siguiente, pasa tú de página y vuelve a pulsar.' },
];
// Any other casa: how to try it, in order.
const OTHER = { name: '', show: ['secNew', 'secOpen', 'secPages', 'secTeachOpen', 'secTeachNext', 'secHtml'], newOnly: 'run',
  how: 'Abre «Mis apuestas» (las resueltas). Prueba primero «Copiar apuestas nuevas». Si las apuestas salen plegadas, sin cuota, ' +
    '«Empezar» las abre una a una («Enseñar el botón de desplegar» si es una flecha); si van por páginas, «Pasar páginas y copiar». ' +
    'Si nada va, «Guardar la página» y pásasela a Claude.' };
const hostName = (host) => (host.replace(/^www\./, '').split('.').slice(-2, -1)[0] || '').replace(/^./, (c) => c.toUpperCase());
let casa = OTHER;
(async () => {
  let host = '';
  try { host = new URL((await activeTab()).url).hostname; } catch (_) {}
  casa = CASAS.find((c) => c.re.test(host)) || { ...OTHER, name: hostName(host) };
  $('histCasa').textContent = casa.name ? 'En ' + casa.name + ':' : '';
  $('histHow').textContent = casa.how;
  for (const id of casa.show) $(id).hidden = false;
  if (casa.htmlFirst) { $('htmlTitle').textContent = 'Guardar la página para Claude'; $('histHtml').className = 'primary'; }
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
// "Copiar apuestas nuevas": from the top until the first bet already copied
// on this site (historial.js remembers them when you press Copiar/Descargar),
// the casa's own way.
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
        doc.querySelectorAll('script, style, noscript, iframe, link, meta, img, video, canvas, [data-bt-panel]').forEach((el) => el.remove());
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
        el.textContent = 'Aún no has copiado en ' + host + ': la primera vez copia las de «Cuántas» (o las páginas) y desde ahí se acuerda.';
        return;
      }
      const when = new Date(m.ts).toLocaleString('es-ES', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
      el.textContent = 'Última copia en ' + host + ': ' + when + ' (' + m.last + ' apuesta' + (m.last === 1 ? '' : 's') + '). ';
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
