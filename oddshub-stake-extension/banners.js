// Hides the DGOJ responsible-gambling notices on screen, in this browser only
// (like an ad blocker): bookmakers and Sofascore. Known blocks (Betfair's top
// "regulatory-header-block") go at once by CSS; any other short block with the
// mandatory text ("La ludopatía es un riesgo del juego…", juegoseguro.es) as
// soon as it appears, also the pop-ups that close by themselves after a few
// seconds. From the text it only climbs through wrappers that add almost no
// text of their own, so nothing else on the page is hidden. A pop-up layer
// (position: fixed) holding the notice goes whole when the rest of it is just
// a close button or a countdown. Option in the popup: "Ocultar avisos de la DGOJ".
(() => {
  if (window.__ohRegBanners) return;
  window.__ohRegBanners = true;
  const REG_SEL = ['.regulatory-header-block'];
  const REG_TEXT = /ludopat[ií]a|riesgo del juego|jugar sin control|puede (causar|generar|provocar) adicci[oó]n|solo para mayores de 18|juegoseguro\.es/i;
  const textOf = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  // On until the settings say otherwise, so a pop-up at page load is caught too.
  let on = true, style = null;

  function blockFor(start) {
    let el = start;
    while (el.parentElement && el.parentElement !== document.body &&
      textOf(el.parentElement).length - textOf(el).length <= 15 && textOf(el.parentElement).length <= 300) el = el.parentElement;
    const own = textOf(el).length;
    if (own > 300 || el === document.body || el === document.documentElement) return null;
    // A floating layer around it (pop-up) whose only other text is "Cerrar", "4"…
    for (let a = el.parentElement, i = 0; a && a !== document.body && i < 8; a = a.parentElement, i++) {
      if (getComputedStyle(a).position === 'fixed' && textOf(a).length - own <= 40) { el = a; break; }
    }
    return el;
  }
  function hide(el) {
    if (!el || el.closest('[data-oh-reg]')) return;
    el.setAttribute('data-oh-reg', '1');
    el.style.setProperty('display', 'none', 'important');
  }
  function scan(root) {
    if (!on || !root) return;
    if (root.nodeType === 3) { if (REG_TEXT.test(root.nodeValue) && root.parentElement) hide(blockFor(root.parentElement)); return; }
    if (root.nodeType !== 1) return;
    if (root.matches && root.matches('a[href*="juegoseguro.es"]')) hide(blockFor(root));
    root.querySelectorAll && root.querySelectorAll('a[href*="juegoseguro.es"]').forEach((a) => hide(blockFor(a)));
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) if (n.nodeValue.length < 300 && REG_TEXT.test(n.nodeValue) && n.parentElement) hide(blockFor(n.parentElement));
  }
  function apply() {
    if (on && !style && document.documentElement) {
      style = document.createElement('style');
      style.textContent = REG_SEL.join(',') + '{display:none!important}';
      (document.head || document.documentElement).appendChild(style);
    } else if (!on && style) { style.remove(); style = null; }
    if (!on) {
      document.querySelectorAll('[data-oh-reg]').forEach((el) => { el.style.removeProperty('display'); el.removeAttribute('data-oh-reg'); });
      return;
    }
    if (document.body) scan(document.body);
  }
  // New nodes are checked right away (a pop-up that lasts 4 s is hidden
  // before it is painted, or within a frame of it).
  let queue = [], queued = false;
  const flush = () => { queued = false; const q = queue; queue = []; q.forEach((n) => n.isConnected && scan(n)); };
  new MutationObserver((ms) => {
    if (!on) return;
    for (const m of ms) {
      if (m.type === 'characterData') queue.push(m.target);
      else m.addedNodes.forEach((n) => queue.push(n));
    }
    if (!queued && queue.length) { queued = true; queueMicrotask(flush); }
  }).observe(document.documentElement || document, { childList: true, subtree: true, characterData: true });
  const load = (c) => { on = c.enabled !== false && c.hideRegBanners !== false; apply(); };
  try {
    chrome.storage.sync.get({ enabled: true, hideRegBanners: true }, load);
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area === 'sync' && (ch.enabled || ch.hideRegBanners)) chrome.storage.sync.get({ enabled: true, hideRegBanners: true }, load);
    });
  } catch (e) { /* extension reloaded */ }
  document.addEventListener('DOMContentLoaded', apply);
  setInterval(apply, 5000);
})();
