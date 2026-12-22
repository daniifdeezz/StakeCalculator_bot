// «🔬 Copiar diagnóstico»: injected by the popup into the page you are on
// (OddsHub: world MAIN; Telegram: beside tgwatch.js, the extension's world) when you press the button, and returns a text to send to
// Claude, so a reader can be written without devtools:
//
// - OddsHub: the site's own /api/ answers seen since the page opened
//   (addresses and the shape of their data, with a few values), and the
//   outline of what is on screen;
// - Telegram Web: the text of the last messages of the open chat that look
//   like an alert (only the middle column: never the chat list, contacts or
//   other chats; spoilers and codes taken out).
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
  // Only the open chat (the middle column), never the chat list or anything
  // else: if the middle column isn't found, nothing is copied. Each alert as
  // text (emoji included), with spoilers, codes and long numbers taken out.
  if (/(^|\.)telegram\.org$/.test(location.hostname)) {
    const ALERT = /pinnacle\s*\(|Δ|from\s+[-+]?\d+(?:\.\d+)?\s+to\s+[-+]?\d/i;
    const middle = document.querySelector('#MiddleColumn, .MiddleColumn, #column-center, .chat.tabs-tab.active');
    if (!middle) return head.join('\n') + 'No encuentro el chat abierto: abre un canal de alertas y repite.';
    const title = middle.querySelector('.ChatInfo .fullName, .MiddleHeader .title, .chat-info .peer-title, .chat-info .title');
    const textOf = (el) => {
      let t = '';
      const walk = (n) => {
        if (n.nodeType === 3) { t += n.nodeValue; return; }
        if (n.nodeType !== 1) return;
        if (n.matches('[data-entity-type="MessageEntitySpoiler"], .spoiler, tg-spoiler')) { t += '[oculto]'; return; }
        if (n.matches('.MessageMeta, .Reactions, .message-reactions')) return;      // time, views, «edited»
        if (n.tagName === 'IMG') { t += n.alt || ''; return; }
        if (n.tagName === 'BR') { t += '\n'; return; }
        for (const c of n.childNodes) walk(c);
      };
      walk(el);
      return t;
    };
    const clean = (t) => scrub(t).split('\n').filter((l) => !/c[oó]digo|code|contrase|password/i.test(l))
      .join('\n').replace(/\b\d{5,}\b/g, '[n]').slice(0, 600);
    const boxes = [...middle.querySelectorAll('.Message, .message-list-item, .bubble[data-mid], [data-message-id]')]
      .filter((b) => !b.parentElement.closest('.Message, .bubble[data-mid], [data-message-id]'));
    const alerts = boxes.filter((b) => ALERT.test(textOf(b))).slice(-6);

    // The folder tabs above the chat list, found by their text (the class names
    // change between Telegram versions): -> { tab, active } for that folder, or null.
    const FOLD = (s) => String(s).toLowerCase().replace(/\s+/g, ' ').trim().replace(/\s*\d+$/, '').trim();
    const marked = (el) => el.matches('[aria-selected="true"], [aria-current="true"], [aria-current="page"]') ||
      /(^|[\s_-])(active|selected|current)($|[\s_-])|--active|_active/i.test(typeof el.className === 'string' ? el.className : '');
    // inside the visible part of the clipped copy (clip-path: inset(t r b l)) laid over the tabs?
    function clipped(tab) {
      const over = tab.parentElement.querySelector(':scope > [aria-hidden="true"][style*="clip-path"]');
      const m = over && (over.style.clipPath || '').match(/inset\(([^)]*)\)/);
      if (!m) return null;
      const v = m[1].split(/\s+round\s+/)[0].trim().split(/\s+/);
      const r = v[1] || v[0], l = v[3] || r;
      const box = over.getBoundingClientRect(), t = tab.getBoundingClientRect();
      if (!box.width || !t.width) return null;
      const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      const px = (x) => (/%$/.test(x) ? parseFloat(x) / 100 * box.width : /rem$/.test(x) ? parseFloat(x) * rem : parseFloat(x) || 0);
      const x1 = box.left + px(l), x2 = box.right - px(r), mid = (t.left + t.right) / 2;
      return mid > x1 && mid < x2;
    }
    function folderTab(name) {
      const want = FOLD(name);
      const left = document.querySelector('#LeftColumn, .LeftColumn, #column-left') || document.body;
      for (const el of left.querySelectorAll('div, span, a, button, li')) {
        if (el.children.length > 4 || el.closest('[aria-hidden="true"]') || FOLD(el.textContent) !== want || el.closest('.ListItem, .chatlist-chat, .chat-list')) continue;
        // up to the tab: the box whose parent holds the other tabs too
        let tab = el;
        for (let k = 0; k < 5 && tab.parentElement; k++) {
          const sibs = [...tab.parentElement.children].filter((c) => c.textContent.trim());
          if (sibs.length >= 2 && FOLD(tab.parentElement.textContent) !== want) break;
          tab = tab.parentElement;
        }
        const sibs = [...tab.parentElement.children].filter((c) => c !== tab && c.textContent.trim());
        if (!sibs.length) continue;
        const any = (t) => marked(t) || [...t.querySelectorAll('*')].some(marked);
        // Telegram Web A: a copy of the tabs over them, clipped to the selected one
        const lit = clipped(tab);
        let active = lit != null ? lit : any(tab);
        if (lit != null) { /* decided */ } else if (!active && !sibs.some(any)) {
          // no marker anywhere: the one class only this tab has
          const cls = (t) => new Set(String(t.className || '').split(/\s+/).filter(Boolean));
          const mine = [...cls(tab)].filter((c) => sibs.every((s) => !cls(s).has(c)));
          active = mine.length > 0 && sibs.every((s) => [...cls(s)].every((c) => cls(tab).has(c)));
        } else if (active && sibs.every(any)) active = false;     // every tab "active": not a marker
        return { tab, sibs, active };
      }
      return null;
    }
    // the alerts folder as «Leer alertas» sees it (its tab's classes only, no names)
    const folderName = window.__oscTgFolder || 'Drops';     // tgwatch.js's (the same isolated world)
    const ft = folderTab(folderName);
    const cl = (el) => (typeof el.className === 'string' ? el.className.trim().replace(/\s+/g, '.') : '') || el.tagName.toLowerCase();
    const w = window.__oscTgWatch && window.__oscTgWatch.state;
    const hm = (ms) => new Date(ms).toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
    const reader = !w ? 'Lector: NO está funcionando en esta pestaña → recarga la pestaña de Telegram' :
      'Lector ' + w.v + ': ' + (w.on ? 'encendido' : 'APAGADO (interruptor del popup)') + ' desde ' + hm(w.since) +
      (w.on ? ' · carpeta ' + (w.inFolder ? 'seleccionada' : 'NO seleccionada') + ' · chats en la lista: ' + (w.items || 0) : '');
    const log = w && w.log.length ? ['Lo último que ha visto:', ...w.log.map((e) => '  ' + hm(e.at) + ' · ' + e.what +
      (e.ch ? ' · ' + clean(e.ch) : '') + (e.txt ? ' · ' + clean(e.txt) : ''))] : (w ? ['Lo último que ha visto: nada todavía'] : []);
    const out = [reader, ...log, 'Carpeta «' + clean(folderName).slice(0, 30) + '»: ' + (!ft ? 'no la encuentro' :
      (ft.active ? 'seleccionada ✓' : 'NO seleccionada') + ' · pestaña ' + cl(ft.tab) + ' · otras: ' + ft.sibs.slice(0, 3).map(cl).join(' | ') +
      ' · marcas: ' + [ft.tab, ...ft.tab.querySelectorAll('*')].filter(marked).map(cl).slice(0, 3).join(' | ')),
      'Chat abierto: ' + (title ? clean(title.textContent.trim()).slice(0, 60) : '?'),
      'Mensajes en pantalla: ' + boxes.length + ' · con forma de alerta: ' + alerts.length, ''];
    alerts.forEach((b, k) => {
      const txt = b.querySelector('.text-content, .message, .translatable-message') || b;
      const cls = (el) => (typeof el.className === 'string' ? el.className.trim().split(/\s+/).slice(0, 3).join('.') : '');
      out.push('--- alerta ' + (k + 1) + ' (' + b.tagName.toLowerCase() + '.' + cls(b) + ' · texto en ' + txt.tagName.toLowerCase() + '.' + cls(txt) + ') ---');
      out.push(clean(textOf(txt)).trim());
    });
    if (!alerts.length) out.push('No veo alertas en el chat abierto: abre el canal con alguna alerta a la vista.');
    return head.join('\n') + out.join('\n');
  }

  // ---- OddsHub (or any other site) ----
  const out = [];
  // Why a page may not scroll: who hides what does not fit, and whether a
  // notice was hidden by the extension. Sizes and classes only.
  const box = (el) => {
    const cs = getComputedStyle(el);
    const cls = typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 4) : [];
    return el.tagName.toLowerCase() + (cls.length ? '.' + cls.join('.') : '') + ' · ' + el.clientHeight + ' de ' + el.scrollHeight +
      ' px · overflow ' + cs.overflowY + ' · ' + cs.position + ' · alto ' + cs.height + ' · max ' + cs.maxHeight;
  };
  const clip = [...document.querySelectorAll('body *')].filter((el) => el.scrollHeight > el.clientHeight + 40 && el.clientHeight > 100 &&
    getComputedStyle(el).overflowY !== 'visible').slice(0, 12);
  out.push('=== Desplazamiento ===', 'Ventana ' + innerWidth + '×' + innerHeight + ' · zoom ' + devicePixelRatio + ' · bajada ' + Math.round(scrollY) + ' px',
    box(document.documentElement), box(document.body), ...clip.map((el) => '  ' + box(el)),
    'Avisos ocultados: ' + document.querySelectorAll('[data-oh-reg]').length +
      (document.documentElement.hasAttribute('data-oh-unlock') ? ' · página desbloqueada' : ''), '');
  // A casa: only this. Its bets and your balance are on screen: never copied.
  if (!/(^|\.)oddshub\.io$/.test(location.hostname)) return head.join('\n') + out.join('\n');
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
