// Configuración: every setting of the extension in one page. Each control
// saves on change, under the same keys the scripts already read (and listen
// to), so a change applies at once in OddsHub and in the bookmakers' tabs.
const $ = (id) => document.getElementById(id);

// chrome.storage.sync: read by content.js (OddsHub), bookie.js and banners.js (bookmakers).
const DEFAULTS = { unitValue: 0, currency: '€', enabled: true, evCap: 20, evMin: 5, oddsWarn: 5, bookieCopy: true, autoTrack: true, pinnFresh: true, hideDupRows: true, overlay: true, autoCash: true, hideRegBanners: true,
  cardsRule: true, cardsRuleStake: true, roundEuros: true };
const SWITCHES = ['enabled', 'autoTrack', 'pinnFresh', 'hideDupRows', 'bookieCopy', 'overlay', 'autoCash', 'hideRegBanners', 'cardsRule', 'cardsRuleStake', 'roundEuros'];
const NUMBERS = ['unitValue', 'evMin', 'evCap', 'oddsWarn'];

let toastTimer = null;
function toast(text, err) {
  const t = $('toast');
  t.textContent = text;
  t.className = 'on' + (err ? ' err' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ''), 1400);
}

$('ver').textContent = 'OddsHub Stake Cap ' + chrome.runtime.getManifest().version + ' · los cambios se guardan solos';
$('openCasas').addEventListener('click', () => chrome.tabs.create({ url: chrome.runtime.getURL('casas.html') }));

chrome.storage.sync.get(DEFAULTS, (cfg) => {
  for (const k of SWITCHES) $(k).checked = cfg[k] !== false;
  for (const k of NUMBERS) $(k).value = cfg[k] || '';
  $('currency').value = cfg.currency;
});
for (const k of SWITCHES) {
  $(k).addEventListener('change', () => chrome.storage.sync.set({ [k]: $(k).checked }, () => toast('Guardado')));
}
for (const k of NUMBERS) {
  $(k).addEventListener('change', () => {
    const v = parseFloat(String($(k).value).replace(',', '.')) || 0;
    if (v < 0) { toast('Valor no válido', true); return; }
    chrome.storage.sync.set({ [k]: v }, () => toast('Guardado'));
  });
}
$('currency').addEventListener('change', () => {
  chrome.storage.sync.set({ currency: $('currency').value.trim() || '€' }, () => toast('Guardado'));
});

// Your own notes per casa: { casa, has, text }, read by bookie.js.
function drawRules(list) {
  const tb = $('rulesBody');
  tb.textContent = '';
  list.forEach((r, i) => {
    const tr = document.createElement('tr');
    for (const [k, ph] of [['casa', 'todas'], ['has', 'corners, córners'], ['text', 'Qué cambia en esta casa']]) {
      const td = document.createElement('td'), inp = document.createElement('input');
      inp.type = 'text'; inp.value = r[k] || ''; inp.placeholder = ph;
      inp.addEventListener('change', () => { list[i][k] = inp.value.trim(); saveRules(list); });
      td.append(inp); tr.append(td);
    }
    const td = document.createElement('td'), del = document.createElement('button');
    del.type = 'button'; del.className = 'link'; del.textContent = 'Borrar';
    del.addEventListener('click', () => { list.splice(i, 1); saveRules(list); drawRules(list); });
    td.append(del); tr.append(td);
    tb.append(tr);
  });
}
function saveRules(list) {
  chrome.storage.sync.set({ houseRules: list.filter((r) => r.text || r.has || r.casa) }, () => {
    if (chrome.runtime.lastError) toast('No se pudo guardar: ' + chrome.runtime.lastError.message, true); else toast('Guardado');
  });
}
chrome.storage.sync.get({ houseRules: null }, ({ houseRules }) => {
  const list = houseRules || [];
  drawRules(list);
  $('ruleAdd').addEventListener('click', () => { list.push({ casa: '', has: '', text: '' }); drawRules(list); $('rulesBody').lastChild.querySelector('input').focus(); });
});

// OddsHub's staking plan, as last read from its settings panel.
chrome.storage.local.get('ohPlan', ({ ohPlan: p }) => {
  $('plan').textContent = p
    ? `Plan de OddsHub: banca ${p.bankroll}u · Kelly ${p.kelly} % · máx. ${p.maxUnits}u` +
      (p.unitValue > 0 ? ` · 1u = ${p.unitValue} ${p.currency}` : ' · sin valor de unidad')
    : 'Plan de OddsHub sin leer: abre Ajustes → Staking plan en OddsHub (mientras, se usa 100u · Kelly 25 % · máx. 2u).';
});

// Redirects: static rulesets, switched on and off directly (Chrome keeps the state).
const REDIRECTS = { retabetMadrid: ['retabet_madrid', 'Retabet → Madrid'], luckiaWww: ['luckia_www', 'Luckia → www.luckia.es'] };
chrome.declarativeNetRequest.getEnabledRulesets((ids) => {
  for (const [el, [id]] of Object.entries(REDIRECTS)) $(el).checked = ids.includes(id);
});
for (const [el, [id, label]] of Object.entries(REDIRECTS)) {
  $(el).addEventListener('change', () => {
    const on = $(el).checked;
    chrome.declarativeNetRequest.updateEnabledRulesets(on ? { enableRulesetIds: [id] } : { disableRulesetIds: [id] },
      () => toast(label + (on ? ' activado' : ' desactivado')));
  });
}

// Casas y saldos: the balance unit (chrome.storage.local) and the Bet-Analytix
// choices, which that page keeps in its localStorage (same extension origin).
chrome.storage.local.get(['balanceUnit', 'baDone'], (o) => {
  $('balanceUnit').value = o.balanceUnit || 'eur';
  showDone(o.baDone);
});
$('balanceUnit').addEventListener('change', () => chrome.storage.local.set({ balanceUnit: $('balanceUnit').value }, () => toast('Guardado')));
for (const k of ['baUnit', 'baDate']) {
  try { const v = localStorage.getItem(k); if (v) $(k).value = v; } catch (e) { /* no storage */ }
  $(k).addEventListener('change', () => {
    try { localStorage.setItem(k, $(k).value); toast('Guardado'); } catch (e) { toast('No se pudo guardar', true); }
  });
}
function showDone(done) {
  const n = (done || []).length;
  $('baDoneInfo').textContent = n ? `${n} marcadas: «Solo las no exportadas» las salta.` : 'Ninguna marcada.';
  $('baForget').disabled = !n;
}
$('baForget').addEventListener('click', () => {
  if (!confirm('¿Olvidar las apuestas ya exportadas? La próxima conversión las incluirá todas otra vez.')) return;
  chrome.storage.local.set({ baDone: [] }, () => { showDone([]); toast('Olvidadas'); });
});

// Copiar historial: what historial.js learned on each site (the expand
// toggle, the "next page" button, and how clicks work there).
const LEARNED = { 'sig:': 'botón de desplegar', 'next:': 'botón «página siguiente»', 'click2:': 'tipo de clic' };
function showLearned() {
  chrome.storage.local.get(null, (all) => {
    const ul = $('learned');
    ul.innerHTML = '';
    const keys = Object.keys(all).filter((k) => Object.keys(LEARNED).some((p) => k.startsWith(p))).sort((x, y) =>
      x.slice(x.indexOf(':') + 1).localeCompare(y.slice(y.indexOf(':') + 1)));
    if (!keys.length) { ul.innerHTML = '<li><span class="hint" style="margin:0">Nada aprendido todavía.</span></li>'; return; }
    for (const k of keys) {
      const prefix = k.slice(0, k.indexOf(':') + 1);
      const li = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = k.slice(prefix.length) + ' · ' + LEARNED[prefix];
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'link';
      btn.textContent = 'olvidar';
      btn.addEventListener('click', () => chrome.storage.local.remove(k, () => { toast('Olvidado'); showLearned(); }));
      li.append(label, btn);
      ul.appendChild(li);
    }
  });
}
showLearned();

// Diagnostics: what each step of the bookmaker flow last did.
function ago(ts) {
  if (!ts) return '';
  const s = Math.round((Date.now() - ts) / 1000);
  return s < 60 ? `hace ${s} s` : s < 3600 ? `hace ${Math.round(s / 60)} min` : `hace ${Math.round(s / 3600)} h`;
}
let diagRaw = {};
chrome.storage.local.get(['pendingBet', 'bookieStatus', 'bookieReading', 'lastClick', 'ohScript', 'ohPlan', 'trackFill'], (o) => {
  const v = chrome.runtime.getManifest().version;
  diagRaw = { version: v, ...o };
  chrome.storage.sync.get(null, (c) => { diagRaw.settings = c; });
  const p = o.pendingBet, st = o.bookieStatus, r = o.bookieReading, c = o.lastClick, sc = o.ohScript, tf = o.trackFill;
  const lines = [];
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
  navigator.clipboard.writeText(JSON.stringify(diagRaw, null, 1))
    .then(() => toast('Diagnóstico copiado: pégalo en el chat'), () => toast('No se pudo copiar', true));
});

// Bot: the code /extension gives (the tracker's address # a token for alerts only)
chrome.storage.local.get({ botCode: '' }, (o) => { $('botCode').value = o.botCode; $('botState').textContent = o.botCode ? 'Código guardado.' : ''; });
$('botCode').addEventListener('change', () => {
  const v = $('botCode').value.trim();
  if (v && !/^https:\/\/[\w.-]+(:\d+)?\/?#ext:\S+$/.test(v)) { toast('Ese no es el código de /extension', true); return; }
  chrome.storage.local.set({ botCode: v }, () => { toast('Guardado'); $('botState').textContent = v ? 'Código guardado.' : ''; });
});
$('botTest').addEventListener('click', async () => {
  const v = $('botCode').value.trim();
  const [url, token] = v.split('#');
  try {
    if (!token) throw new Error('Pega antes el código de /extension.');
    const r = await fetch(url.replace(/\/$/, '') + '/api/ext/ping', { method: 'POST', headers: { Authorization: 'Bearer ' + token } });
    if (r.status === 401) throw new Error('El bot no acepta el código: pide otro con /extension.');
    if (!r.ok) throw new Error('El bot ha respondido ' + r.status + '.');
    $('botState').textContent = '✓ El bot responde.';
  } catch (e) {
    $('botState').textContent = '❌ ' + (e.message || e) + (e instanceof TypeError ? ' (no llego al bot: ¿está desplegado?)' : '');
  }
});

// Telegram: the folder with the alert channels (the only one read)
chrome.storage.local.get({ tgFolder: 'Drops' }, (o) => { $('tgFolder').value = o.tgFolder; });
chrome.storage.local.get({ tgOpen: true }, (o) => { $('tgOpen').checked = o.tgOpen !== false; });
$('tgOpen').addEventListener('change', () => chrome.storage.local.set({ tgOpen: $('tgOpen').checked }, () => toast('Guardado')));
$('tgFolder').addEventListener('change', () => {
  const v = $('tgFolder').value.trim() || 'Drops';
  $('tgFolder').value = v;
  chrome.storage.local.set({ tgFolder: v }, () => toast('Guardado'));
});

// Jump to a section from the popup (ajustes.html#casas).
if (location.hash) setTimeout(() => { const el = document.querySelector(location.hash); if (el) el.scrollIntoView(); }, 50);
