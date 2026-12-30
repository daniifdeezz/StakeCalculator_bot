// Configuración of Tracker: the bot's code and what was learned on each casa.
const $ = (id) => document.getElementById(id);

let toastTimer = null;
function toast(text, err) {
  const t = $('toast');
  t.textContent = text;
  t.className = 'on' + (err ? ' err' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ''), 1400);
}

$('ver').textContent = 'Tracker ' + chrome.runtime.getManifest().version;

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

// The code /extension gives, or what Apostar copies for this extension (the
// code, the casas and what was learned there).
const CODE = /^https:\/\/[\w.-]+(:\d+)?\/?#ext:\S+$/;
const MINE = /^(sig|next|click2|one|copied):/;
chrome.storage.local.get({ botCode: '' }, (o) => { $('botCode').value = o.botCode; $('botState').textContent = o.botCode ? 'Código guardado.' : ''; });
$('botCode').addEventListener('change', () => {
  let v = $('botCode').value.trim(), out = {};
  if (v.startsWith('{')) {
    try {
      const pack = JSON.parse(v);
      if (pack.tracker !== 1) throw new Error('otro');
      v = String(pack.botCode || '');
      for (const [k, x] of Object.entries(pack)) if (MINE.test(k)) out[k] = x;
      if (pack.histSrc && typeof pack.histSrc === 'object') {
        out.histSrc = Object.fromEntries(Object.entries(pack.histSrc).filter(([, s]) => s && /^https:\/\//.test(s.url || '')));
      }
    } catch (e) { toast('No es lo que copia Apostar', true); return; }
  }
  if (v && !CODE.test(v)) { toast('Ese no es el código de /extension', true); return; }
  $('botCode').value = v;
  chrome.storage.local.set({ ...out, botCode: v }, () => {
    const n = Object.keys(out.histSrc || {}).length;
    toast('Guardado');
    $('botState').textContent = v ? 'Código guardado' + (n ? ', con ' + n + (n === 1 ? ' casa.' : ' casas.') : '.') : '';
    showLearned();
  });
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
