const DEFAULTS = { maxUnits: 2, unitValue: 0, currency: '€', enabled: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  $('enabled').checked = cfg.enabled;
  $('maxUnits').value = cfg.maxUnits;
  $('unitValue').value = cfg.unitValue || '';
  $('currency').value = cfg.currency;
});

function save() {
  const maxUnits = parseFloat(String($('maxUnits').value).replace(',', '.'));
  if (!(maxUnits > 0)) { $('status').textContent = 'Tope no válido'; return; }
  const unitValue = parseFloat(String($('unitValue').value).replace(',', '.')) || 0;
  if (unitValue < 0) { $('status').textContent = 'Valor de unidad no válido'; return; }
  const currency = $('currency').value.trim();
  chrome.storage.sync.set({ enabled: $('enabled').checked, maxUnits, unitValue, currency }, () => {
    $('status').textContent = 'Guardado';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
}

$('enabled').addEventListener('change', save);
$('maxUnits').addEventListener('change', save);
$('unitValue').addEventListener('change', save);
$('currency').addEventListener('change', save);
