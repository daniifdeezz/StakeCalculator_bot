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
// «📡 Alertas»: the one already open if there is one
$('openAlertas').addEventListener('click', async () => {
  const ok = await chrome.runtime.sendMessage({ type: 'alertasPing' }).catch(() => null);
  const [t] = ok ? (await chrome.runtime.getContexts({ contextTypes: ['TAB'] }).catch(() => [])).filter((c) => (c.documentUrl || '').split(/[?#]/)[0] === chrome.runtime.getURL('alertas.html')).map((c) => ({ id: c.tabId, windowId: c.windowId })) : [];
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
    if (!tab || !/^https:/.test(tab.url || '')) throw new Error('Ábrelo en OddsHub, en Telegram Web o en una casa.');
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
