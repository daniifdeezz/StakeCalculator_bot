// «🔬 Copiar diagnóstico»: injected by the popup into the page you are on
// (world MAIN) when you press the button, and returns a text to send to
// Claude, so a reader can be written without devtools:
//
// - OddsHub: the site's own /api/ answers seen since the page opened
//   (addresses and the shape of their data, with a few values), and the
//   outline of what is on screen;
// - Telegram Web: the outline of the last messages of the open chat that look
//   like an alert (never the chat list, contacts or other chats).
//
// Only reads. No e-mails, long numbers, tokens or account data.
(() => {
  'use strict';
  const PRIVATE_KEY = /e-?mail|phone|tel[eé]fono|password|passwd|token|secret|session|cookie|auth|card|iban|address|direcci|first_?name|last_?name|full_?name|user_?name|username|nick|avatar|ip$/i;
  const scrub = (t) => String(t).replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '[email]').replace(/\b\d{12,}\b/g, (d) => d.slice(0, 4) + '…')
    .replace(/\beyJ[\w-]{10,}\.[\w-]+\.[\w-]+/g, '[token]');
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);

  // The shape of an answer: keys and types, arrays shown by their first items.
  function shape(v, depth, out, pad, key) {
    if (out.length > 260) return;
    const p = '  '.repeat(pad) + (key != null ? key + ': ' : '');
    if (key != null && PRIVATE_KEY.test(key)) { out.push(p + '[oculto]'); return; }
    if (v === null || v === undefined) { out.push(p + String(v)); return; }
    if (Array.isArray(v)) {
      out.push(p + '[' + v.length + ']');
      if (depth > 7) return;
      v.slice(0, 2).forEach((x, i) => shape(x, depth + 1, out, pad + 1, '#' + i));
      return;
    }
    if (typeof v === 'object') {
      const keys = Object.keys(v);
      out.push(p + '{' + (keys.length > 40 ? keys.length + ' claves' : '') + '}');
      if (depth > 7) return;
      keys.slice(0, 40).forEach((k) => shape(v[k], depth + 1, out, pad + 1, k));
      return;
    }
    if (typeof v === 'string') { out.push(p + JSON.stringify(scrub(v).slice(0, 60))); return; }
    out.push(p + String(v));
  }

  // The outline of a piece of the page: tags, classes, data-/aria- attributes,
  // short texts; long runs of alike siblings cut to their first three.
  function outline(el, depth, out, max) {
    if (out.length > max || depth > 30) return;
    const tag = el.tagName.toLowerCase();
    if (/^(script|style|svg|path|noscript|iframe|canvas|video|picture|source|link|meta|img)$/.test(tag)) return;
    if (!visible(el)) return;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.nodeValue.trim()).filter(Boolean).join(' ');
    const attrs = [];
    const cls = typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 5) : [];
    if (cls.length) attrs.push('.' + cls.join('.'));
    for (const a of el.attributes) {
      if (/^(data-|aria-label|role|title|href)/.test(a.name) && !/^data-(reactid|v-)/.test(a.name)) {
        attrs.push(a.name + '="' + scrub(a.name === 'href' ? a.value.split('?')[0] : a.value).slice(0, 80) + '"');
      }
    }
    if (tag === 'input') attrs.push('type="' + el.type + '"', 'value="' + scrub(el.value).slice(0, 40) + '"');
    out.push('  '.repeat(depth) + '<' + tag + (attrs.length ? ' ' + attrs.join(' ') : '') + '>' + (own ? ' ' + scrub(own).slice(0, 120) : ''));
    const kids = [...el.children];
    let run = 0;
    kids.forEach((c, i) => {
      const prev = kids[i - 1];
      const same = prev && prev.tagName === c.tagName && prev.className === c.className;
      run = same ? run + 1 : 0;
      if (run === 3) out.push('  '.repeat(depth + 1) + '… (' + kids.slice(i).filter((k) => k.tagName === c.tagName && k.className === c.className).length + ' más iguales)');
      if (run >= 3) return;
      outline(c, depth + 1, out, max);
    });
  }

  const head = ['Diagnóstico de ' + location.hostname + location.pathname.slice(0, 80) + ' · ' + new Date().toLocaleString(), ''];

  // ---- Telegram Web ----
  if (/(^|\.)telegram\.org$/.test(location.hostname)) {
    const ALERT = /pinnacle|spread|h[aá]ndicap|total|Δ|prematch|divergence/i;
    const left = document.querySelector('#column-left, .LeftColumn, .chatlist-container, .sidebar-left');
    const title = document.querySelector('.chat-info .peer-title, .ChatInfo .fullName, .chat-info .title, .MiddleHeader .title');
    const found = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (!ALERT.test(n.nodeValue) || (left && left.contains(n))) continue;
      // the whole message: the box with its id (data-mid / data-message-id), else a "bubble" / "Message"
      const start = n.parentElement;
      let box = start.closest('[data-mid], [data-message-id]');
      if (!box) {
        box = start;
        for (let i = 0; box && i < 12; i++, box = box.parentElement) {
          const c = typeof box.className === 'string' ? box.className : '';
          if (/(^|\s)(bubble|Message|message)(\s|$)/.test(c)) break;
        }
      }
      if (box && visible(box) && !found.includes(box) && !found.some((f) => f.contains(box))) found.push(box);
    }
    const last = found.slice(-5);
    const out = [];
    last.forEach((b, k) => { out.push('--- mensaje ' + (k + 1) + ' ---'); outline(b, 0, out, out.length + 120); });
    return head.join('\n') + 'Chat abierto: ' + (title ? scrub(title.textContent.trim()).slice(0, 60) : '?') + '\n' +
      (last.length ? out.join('\n') : 'No veo alertas en el chat abierto: abre el canal con alguna alerta a la vista.');
  }

  // ---- OddsHub (or any other site) ----
  const out = [];
  const log = window.__oscApiLog;
  if (log && log.size) {
    out.push('=== Datos que ha pedido la página (' + log.size + ') ===');
    for (const [, e] of [...log].reverse()) {
      const q = e.q.replace(/([?&][^=&]*(?:token|key|auth|sig|session)[^=&]*=)[^&]*/gi, '$1[oculto]');
      out.push('', '## ' + e.path + scrub(q) + ' · ' + e.status + ' · hace ' + Math.round((Date.now() - e.at) / 1000) + ' s');
      if (e.account) { out.push('  (de la cuenta: contenido omitido)'); continue; }
      if (e.data === undefined) { out.push('  (sin JSON)'); continue; }
      const part = [];
      shape(e.data, 0, part, 1, null);
      out.push(...part.slice(0, 250));
      if (part.length > 250) out.push('  … (cortado)');
    }
  } else {
    out.push('=== Datos que ha pedido la página: ninguno visto (¿extensión recién recargada? recarga la página y repite) ===');
  }
  const main = document.querySelector('main') || document.body;
  const page = [];
  outline(main, 0, page, 400);
  out.push('', '=== Lo que hay en pantalla ===', ...page);
  if (page.length > 400) out.push('… (cortado)');
  return head.join('\n') + out.join('\n');
})();
