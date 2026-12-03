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
