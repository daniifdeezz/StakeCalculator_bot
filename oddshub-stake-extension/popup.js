const DEFAULTS = { maxUnits: 2, unitValue: 0, currency: '€', enabled: true, evCap: 20, oddsWarn: 5, bookieCopy: true, autoTrack: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  $('enabled').checked = cfg.enabled;
  $('bookieCopy').checked = cfg.bookieCopy;
  $('autoTrack').checked = cfg.autoTrack;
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
  chrome.storage.sync.set({ enabled: $('enabled').checked, bookieCopy: $('bookieCopy').checked, autoTrack: $('autoTrack').checked, maxUnits, unitValue, currency, evCap, oddsWarn }, () => {
    $('status').textContent = 'Guardado';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
}

$('enabled').addEventListener('change', save);
$('bookieCopy').addEventListener('change', save);
$('autoTrack').addEventListener('change', save);

// ---- Diagnostics: what each step of the Retabet flow last did.
function ago(ts) {
  if (!ts) return '';
  const s = Math.round((Date.now() - ts) / 1000);
  return s < 60 ? `hace ${s} s` : `hace ${Math.round(s / 60)} min`;
}
let diagRaw = {};
chrome.storage.local.get(['pendingBet', 'bookieStatus', 'bookieReading', 'lastClick', 'ohScript'], (o) => {
  diagRaw = { version: chrome.runtime.getManifest().version, ...o };
  const p = o.pendingBet, st = o.bookieStatus, r = o.bookieReading, c = o.lastClick, sc = o.ohScript;
  const lines = [];
  const v = chrome.runtime.getManifest().version;
  lines.push('0. OddsHub: ' + (sc ? `versión ${sc.version} cargada ${ago(sc.ts)}` + (sc.version !== v ? ` ⚠ recarga el terminal (actual ${v})` : '') : 'el terminal no ha cargado la extensión'));
  lines.push('   Último clic en un enlace: ' + (c ? `${c.step}, Track: ${c.track || '-'}${c.error ? ', ' + c.error : ''} (${ago(c.ts)})` : 'ninguno registrado'));
  lines.push('1. Enlace en OddsHub: ' + (p ? `${p.bookie}, fair ${p.fair}, cuota ${p.price} (${ago(p.ts)})` : 'ninguno guardado'));
  if (!st) lines.push('2. En Retabet: la extensión no ha llegado a ejecutarse allí');
  else if (st.state === 'leida') lines.push(`2. En Retabet: ${st.detail} (${ago(st.ts)})`);
  else if (st.state === 'buscando') lines.push(`2. En Retabet: ${typeof st.detail === 'string' ? st.detail : 'no encuentra el boleto'} (${ago(st.ts)})`);
  else lines.push(`2. En Retabet: ${st.detail} (${ago(st.ts)})`);
  lines.push('3. Última lectura: ' + (r ? `${r.odds} → ${r.units}u → ${r.euros == null ? '¿valor unidad?' : r.euros + ' ' + r.currency} (${ago(r.ts)})` : 'ninguna'));
  $('diagText').textContent = lines.join('\n');
});
$('diagCopy').addEventListener('click', () => {
  navigator.clipboard.writeText(JSON.stringify(diagRaw, null, 1)).then(() => {
    $('status').textContent = 'Diagnóstico copiado: pégalo en el chat';
  });
});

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
