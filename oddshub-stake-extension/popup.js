const DEFAULTS = { maxUnits: 2, unitValue: 0, currency: '€', enabled: true, evCap: 20, oddsWarn: 5, bookieCopy: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  $('enabled').checked = cfg.enabled;
  $('bookieCopy').checked = cfg.bookieCopy;
  $('maxUnits').value = cfg.maxUnits;
  $('unitValue').value = cfg.unitValue || '';
  $('currency').value = cfg.currency;
  $('evCap').value = cfg.evCap || '';
  $('oddsWarn').value = cfg.oddsWarn || '';
});

function save() {
  const maxUnits = parseFloat(String($('maxUnits').value).replace(',', '.'));
  if (!(maxUnits > 0)) { $('status').textContent = 'Tope no válido'; return; }
  const unitValue = parseFloat(String($('unitValue').value).replace(',', '.')) || 0;
  if (unitValue < 0) { $('status').textContent = 'Valor de unidad no válido'; return; }
  const currency = $('currency').value.trim();
  const evCap = parseFloat(String($('evCap').value).replace(',', '.')) || 0;
  const oddsWarn = parseFloat(String($('oddsWarn').value).replace(',', '.')) || 0;
  if (evCap < 0 || oddsWarn < 0) { $('status').textContent = 'Valor no válido'; return; }
  chrome.storage.sync.set({ enabled: $('enabled').checked, bookieCopy: $('bookieCopy').checked, maxUnits, unitValue, currency, evCap, oddsWarn }, () => {
    $('status').textContent = 'Guardado';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
}

$('enabled').addEventListener('change', save);
$('bookieCopy').addEventListener('change', save);

// Retabet redirect: a static ruleset, switched on/off directly (Chrome keeps
// the state across restarts).
chrome.declarativeNetRequest.getEnabledRulesets((ids) => {
  $('retabetMadrid').checked = ids.includes('retabet_madrid');
});
$('retabetMadrid').addEventListener('change', () => {
  const on = $('retabetMadrid').checked;
  chrome.declarativeNetRequest.updateEnabledRulesets(
    on ? { enableRulesetIds: ['retabet_madrid'] } : { disableRulesetIds: ['retabet_madrid'] },
    () => {
      $('status').textContent = on ? 'Retabet → Madrid activado' : 'Retabet → Madrid desactivado';
      setTimeout(() => ($('status').textContent = ''), 1500);
    }
  );
});
$('maxUnits').addEventListener('change', save);
$('unitValue').addEventListener('change', save);
$('currency').addEventListener('change', save);
$('evCap').addEventListener('change', save);
$('oddsWarn').addEventListener('change', save);
