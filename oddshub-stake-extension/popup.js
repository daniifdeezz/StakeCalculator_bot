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

// ---- Copiar historial: historial.js (from BetTracker) is injected into the
// bookmaker's tab on demand and one of its actions is called; its panel in the
// page takes over, so this window can close.
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || '')) throw new Error('Abre primero la página de Mis apuestas.');
  return tab;
}
async function call(name, args = []) {
  try {
    const tab = await activeTab();
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['historial.js'] });
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: (n, a) => { window.__betTracker[n](...a); },
      args: [name, args],
    });
    window.close();
  } catch (e) {
    $('hstatus').textContent = '❌ ' + (e.message || e);
  }
}
// The last numbers used.
const HIST = ['histStart', 'histCount', 'histPages'];
chrome.storage.local.get(HIST, (v) => { for (const k of HIST) if (v[k]) $(k).value = v[k]; });
for (const k of HIST) $(k).addEventListener('change', () => chrome.storage.local.set({ [k]: $(k).value }));
$('histRun').addEventListener('click', () => {
  chrome.storage.local.set({ histStart: $('histStart').value, histCount: $('histCount').value });
  call('run', [{ start: $('histStart').value, count: $('histCount').value }]);
});
$('histNumber').addEventListener('click', () => call('number'));
$('histLearn').addEventListener('click', () => call('learn'));
$('histPaginate').addEventListener('click', () => {
  chrome.storage.local.set({ histPages: $('histPages').value });
  call('pages', [{ pages: $('histPages').value }]);
});
$('histLearnNext').addEventListener('click', () => call('learnNext'));
// Buttons taught on this site, with a way to forget them.
(async () => {
  try {
    const tab = await activeTab();
    const host = new URL(tab.url).hostname.replace(/^www\./, '');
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
