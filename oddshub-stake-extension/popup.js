const DEFAULTS = { unitValue: 0, currency: '€', enabled: true, evCap: 20, evMin: 5, oddsWarn: 5, bookieCopy: true, autoTrack: true, overlay: true, autoCash: true, hideRegBanners: true };
const $ = (id) => document.getElementById(id);

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  $('enabled').checked = cfg.enabled;
  $('bookieCopy').checked = cfg.bookieCopy;
  $('autoTrack').checked = cfg.autoTrack;
  $('overlay').checked = cfg.overlay;
  $('autoCash').checked = cfg.autoCash;
  $('hideRegBanners').checked = cfg.hideRegBanners;
  $('unitValue').value = cfg.unitValue || '';
  $('currency').value = cfg.currency;
  $('evCap').value = cfg.evCap || '';
  $('evMin').value = cfg.evMin || '';
  $('oddsWarn').value = cfg.oddsWarn || '';
});

function save() {
  const unitValue = parseFloat(String($('unitValue').value).replace(',', '.')) || 0;
  if (unitValue < 0) { $('status').textContent = 'Valor de unidad no válido'; return; }
  const currency = $('currency').value.trim();
  const evCap = parseFloat(String($('evCap').value).replace(',', '.')) || 0;
  const evMin = parseFloat(String($('evMin').value).replace(',', '.')) || 0;
  const oddsWarn = parseFloat(String($('oddsWarn').value).replace(',', '.')) || 0;
  if (evCap < 0 || evMin < 0 || oddsWarn < 0) { $('status').textContent = 'Valor no válido'; return; }
  chrome.storage.sync.set({ enabled: $('enabled').checked, bookieCopy: $('bookieCopy').checked, autoTrack: $('autoTrack').checked, overlay: $('overlay').checked, autoCash: $('autoCash').checked, hideRegBanners: $('hideRegBanners').checked, unitValue, currency, evCap, evMin, oddsWarn }, () => {
    $('status').textContent = 'Guardado';
    setTimeout(() => ($('status').textContent = ''), 1200);
  });
}

$('enabled').addEventListener('change', save);
$('openCasas').addEventListener('click', () => chrome.runtime.openOptionsPage());

// OddsHub's staking plan, as last read from its settings panel.
chrome.storage.local.get('ohPlan', ({ ohPlan: p }) => {
  $('plan').textContent = p
    ? `Plan de OddsHub: banca ${p.bankroll}u · Kelly ${p.kelly} % · máx. ${p.maxUnits}u` +
      (p.unitValue > 0 ? ` · 1u = ${p.unitValue} ${p.currency}` : ' · sin valor de unidad')
    : 'Plan de OddsHub sin leer: abre Ajustes → Staking plan en OddsHub (se usa 100u · Kelly 25 % · máx. 2u).';
});
$('bookieCopy').addEventListener('change', save);
$('autoTrack').addEventListener('change', save);
$('overlay').addEventListener('change', save);
$('autoCash').addEventListener('change', save);
$('hideRegBanners').addEventListener('change', save);

// ---- Diagnostics: what each step of the bookmaker flow last did.
function ago(ts) {
  if (!ts) return '';
  const s = Math.round((Date.now() - ts) / 1000);
  return s < 60 ? `hace ${s} s` : `hace ${Math.round(s / 60)} min`;
}
let diagRaw = {};
chrome.storage.local.get(['pendingBet', 'bookieStatus', 'bookieReading', 'lastClick', 'ohScript', 'ohPlan', 'trackFill'], (o) => {
  diagRaw = { version: chrome.runtime.getManifest().version, ...o };
  chrome.storage.sync.get(null, (c) => { diagRaw.settings = c; });
  const p = o.pendingBet, st = o.bookieStatus, r = o.bookieReading, c = o.lastClick, sc = o.ohScript, tf = o.trackFill;
  const lines = [];
  const v = chrome.runtime.getManifest().version;
  lines.push('0. OddsHub: ' + (sc ? `versión ${sc.version} cargada ${ago(sc.ts)}` + (sc.version !== v ? ` ⚠ recarga el terminal (actual ${v})` : '') : 'el terminal no ha cargado la extensión'));
  lines.push('   Último clic en un enlace: ' + (c ? `${c.step}, Track: ${c.track || '-'}${c.error ? ', ' + c.error : ''} (${ago(c.ts)})` : 'ninguno registrado'));
  lines.push('1. Enlace en OddsHub: ' + (p ? `${p.bookie}, fair ${p.fair}, cuota ${p.price} (${ago(p.ts)})` : 'ninguno guardado'));
  const where = st ? `En ${st.host.replace(/^www\./, '')}` : 'En la casa';
  if (!st) lines.push('2. En la casa: la extensión no ha llegado a ejecutarse allí');
  else if (st.state === 'buscando') lines.push(`2. ${where}: ${typeof st.detail === 'string' ? st.detail : 'no encuentra el boleto'} (${ago(st.ts)})`);
  else lines.push(`2. ${where}: ${st.detail} (${ago(st.ts)})`);
  lines.push('3. Última lectura: ' + (r ? `${r.odds} → ${r.units}u → ${r.euros == null ? 'sin valor de unidad: no se copia' : r.euros + ' ' + r.currency} (${ago(r.ts)})` : 'ninguna'));
  lines.push('4. Track bet: ' + (tf ? `${tf.state} (${ago(tf.ts)})` : 'todavía no ha intentado rellenarlo'));
  $('diagText').textContent = lines.join('\n');
});
$('diagCopy').addEventListener('click', () => {
  navigator.clipboard.writeText(JSON.stringify(diagRaw, null, 1)).then(() => {
    $('status').textContent = 'Diagnóstico copiado: pégalo en el chat';
  });
});

// Redirects: static rulesets, switched on/off directly (Chrome keeps the state).
const REDIRECTS = { retabetMadrid: ['retabet_madrid', 'Retabet → Madrid'], luckiaWww: ['luckia_www', 'Luckia → www.luckia.es'] };
chrome.declarativeNetRequest.getEnabledRulesets((ids) => {
  for (const [el, [id]] of Object.entries(REDIRECTS)) $(el).checked = ids.includes(id);
});
for (const [el, [id, label]] of Object.entries(REDIRECTS)) {
  $(el).addEventListener('change', () => {
    const on = $(el).checked;
    chrome.declarativeNetRequest.updateEnabledRulesets(
      on ? { enableRulesetIds: [id] } : { disableRulesetIds: [id] },
      () => {
        $('status').textContent = label + (on ? ' activado' : ' desactivado');
        setTimeout(() => ($('status').textContent = ''), 1500);
      }
    );
  });
}
$('unitValue').addEventListener('change', save);
$('currency').addEventListener('change', save);
$('evCap').addEventListener('change', save);
$('evMin').addEventListener('change', save);
$('oddsWarn').addEventListener('change', save);
