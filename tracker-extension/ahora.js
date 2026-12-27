// The small box that says how the reading goes, on whatever page you are at.
// Drawn from leer.js (which reads) with the state it keeps in storage.session `now`:
// { show, on, tab, book, i, n, text, detail, added, state, title, lines, undo }

// Runs in the page. Its words live in a shadow root (the casa's text doesn't change) and
// only its buttons catch the mouse, so it is never in the way of a click on the list.
function nowBox(s) {
  let host = document.querySelector('[data-bt-now]');
  if (!s || !s.show) { if (host) host.remove(); return; }
  if (!host || !host.__set) {
    if (host) host.remove();                            // one from before the extension was reloaded
    host = document.createElement('div');
    host.setAttribute('data-bt-now', '1');
    host.style.cssText = 'all:initial;position:fixed;right:16px;top:16px;z-index:2147483647;pointer-events:none';
    const root = host.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>
      .p{width:270px;box-sizing:border-box;font:13px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;background:#161616;color:#eee;border:1px solid #3a4049;border-radius:8px;padding:9px 11px 10px;box-shadow:0 6px 22px rgba(0,0,0,.4)}
      .h{display:flex;gap:8px;align-items:baseline}.h b{flex:1;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.h span{color:#999;font-size:12px}
      .bar{height:3px;background:#2c313a;border-radius:2px;margin:7px 0;overflow:hidden}.bar i{display:block;height:100%;background:#3ec5e0;transition:width .3s}
      .m{color:#bbb;font-size:12px;overflow-wrap:anywhere;max-height:150px;overflow:hidden}.m div+div{margin-top:4px}
      .ok{color:#3ecf8e}.warn{color:#f5a623}.bad{color:#ff8a8a}
      .f{display:flex;gap:6px;align-items:center;margin-top:8px}.f span{flex:1;color:#3ecf8e;font-size:12px}
      button{pointer-events:auto;font:12px system-ui,sans-serif;padding:4px 10px;border-radius:6px;border:1px solid #444;background:#222;color:#eee;cursor:pointer}
      button.x{border:0;background:none;padding:0 2px;color:#999;font-size:15px;line-height:1}
      [hidden]{display:none!important}
    </style><div class="p"><div class="h"><b id="t"></b><span id="k"></span><button class="x" id="x" title="Ocultar">×</button></div>
      <div class="bar" id="bar"><i></i></div><div class="m" id="msg"></div>
      <div class="f"><span id="n"></span><button id="stop">Parar</button><button id="undo">Deshacer</button><button id="see">Ver</button></div></div>`;
    const $ = (id) => root.getElementById(id);
    const send = (m) => { try { return chrome.runtime.sendMessage(m).catch(() => null); } catch (_) { return Promise.resolve(null); } };
    $('x').addEventListener('click', () => { host.remove(); send({ type: 'nowClose' }); });
    $('see').addEventListener('click', () => send({ type: 'showLeer' }));
    $('stop').addEventListener('click', () => { $('msg').textContent = 'Parando…'; send({ type: 'leerStop' }); });
    $('undo').addEventListener('click', async () => {
      $('undo').hidden = true;
      $('msg').textContent = 'Deshaciendo…';
      if (!await send({ type: 'leerUndo', book: host.__undo })) $('msg').textContent = 'Ábrelo en Tracker → «Comprobar, deshacer y más».';
    });
    host.__set = (v) => {
      $('t').textContent = v.title;
      $('k').textContent = v.on && v.n > 1 ? v.i + ' de ' + v.n : '';
      $('bar').hidden = !v.on || v.n < 2;
      $('bar').firstChild.style.width = Math.round((v.i - 1) / v.n * 100) + '%';
      $('msg').replaceChildren(...(v.on ? [{ text: v.detail || v.text }] : v.lines || []).map((l) => {
        const d = document.createElement('div');
        d.textContent = (l.book ? l.book + ': ' : '') + l.text;
        if (l.state) d.className = l.state;
        return d;
      }));
      $('n').textContent = v.on && v.added ? v.added + (v.added === 1 ? ' nueva' : ' nuevas') : '';
      $('stop').hidden = !v.on;
      $('undo').hidden = v.on || !v.undo;
      host.__undo = v.undo;
    };
  }
  host.__set(s);
  if (!host.isConnected) document.documentElement.appendChild(host);
}
const drawNow = (tabId, s) => chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, func: nowBox, args: [s] }).catch(() => {});   // (a page of Chrome's, or not a casa)
async function drawNowAll(s) {
  for (const t of await chrome.tabs.query({ active: true })) drawNow(t.id, s);
  const text = !s || !s.show ? '' : s.on ? s.i + '/' + s.n : s.state === 'ok' ? '✓' : '!';
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color: !s || s.on ? '#2563eb' : s.state === 'ok' ? '#1f9d63' : '#c77700' });
}
