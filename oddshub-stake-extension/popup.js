const DEFAULTS = { maxUnits: 2, enabled: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  $('enabled').checked = cfg.enabled;
  $('maxUnits').value = cfg.maxUnits;
});

function save() {
  const maxUnits = parseFloat(String($('maxUnits').value).replace(',', '.'));
  if (!(maxUnits > 0)) { $('status').textContent = 'Tope no válido'; return; }
  chrome.storage.sync.set({ enabled: $('enabled').checked, maxUnits }, () => {
    $('status').textContent = 'Guardado';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
}

$('enabled').addEventListener('change', save);
$('maxUnits').addEventListener('change', save);
