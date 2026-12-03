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
  const REG_SEL = ['.regulatory-header-block', '.top-rg-banner'];  // Betfair's, PokerStars' top bars
  // Sofascore's pop-up is an image under the title "Juego más seguro".
  // The texts of the DGOJ resolution of 18/09/2026 (BOE 6/10/2026, in force
  // from 5/12/2026) and the older ones.
  const REG_TEXT = /ludopat[ií]a|riesgo del juego|el juego es un riesgo|pierde dinero es del 75|superan en 4 veces sus ganancias|jugar sin control|puede (causar|generar|provocar) adicci[oó]n|solo para mayores de 18|juegoseguro\.es|juego m[aá]s seguro|juega con responsabilidad/i;
  // Whole mandatory messages: not counted as "other content" when climbing
  // from one line of a notice to the box that holds all its lines. Compared
  // on letters and digits only, since each line may be its own element with
  // no space between them ("…de ser" + "un jugador…").
  const squash = (t) => t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9ñ]+/g, '');
  const PHRASES = ['la ludopatia es un riesgo del juego', 'la probabilidad de ser un jugador que pierde dinero es del 75',
    'las perdidas del total de jugadores superan en 4 veces sus ganancias', 'el juego es un riesgo',
    'solo para mayores de 18 anos', 'juega con responsabilidad', 'juego mas seguro',
    'https www juegoseguro es', 'http www juegoseguro es', 'www juegoseguro es', 'juegoseguro es'].map(squash);
  const textOf = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  const restOf = (el) => PHRASES.reduce((t, p) => t.split(p).join(''), squash(textOf(el))).length;
  // On until the settings say otherwise, so a pop-up at page load is caught too.
  let on = true, style = null;

  function blockFor(start) {
    let el = start;
    while (el.parentElement && el.parentElement !== document.body &&
      restOf(el.parentElement) - restOf(el) <= 15 && textOf(el.parentElement).length <= 300) el = el.parentElement;
    const own = textOf(el).length;
    if (own > 300 || el === document.body || el === document.documentElement) return null;
    // A floating layer around it (pop-up) whose only other text is "Cerrar", "4"…
    for (let a = el.parentElement, i = 0; a && a !== document.body && i < 8; a = a.parentElement, i++) {
      if ((getComputedStyle(a).position === 'fixed' || a.tagName === 'DIALOG') && textOf(a).length - own <= 40) { el = a; break; }
    }
    return el;
  }
  const backdrops = new Map(); // hidden block -> the empty layers hidden with it
  const unhide = (el) => { el.style.removeProperty('display'); el.removeAttribute('data-oh-reg'); };
  function hide(el) {
    if (!el || el.closest('[data-oh-reg]')) return;
    el.setAttribute('data-oh-reg', '1');
    el.style.setProperty('display', 'none', 'important');
    if (el.matches('.modal, .modal *') || el.querySelector('.modal-dialog')) document.documentElement.setAttribute('data-oh-regmodal', '1');
    const bds = [];
    backdrops.set(el, bds);
    // A pop-up's dark backdrop is often a separate empty layer next to it.
    if (getComputedStyle(el).position === 'fixed' || el.tagName === 'DIALOG') {
      for (let a = el; a && a !== document.documentElement; a = a.parentElement) {
        for (const sib of a.parentElement ? a.parentElement.children : []) {
          if (sib !== a && !sib.hasAttribute('data-oh-reg') && !textOf(sib) && !sib.querySelector('img,video,canvas,iframe,svg') &&
            getComputedStyle(sib).position === 'fixed') {
            sib.setAttribute('data-oh-reg', 'bd');
            sib.style.setProperty('display', 'none', 'important');
            bds.push(sib);
          }
        }
        if (a.parentElement === document.body) break;
      }
    }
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
  // A hidden block whose notice has gone (the pop-up closed, the container is
  // reused for something else) is shown again, with its backdrop.
  function recheck() {
    for (const [el, bds] of [...backdrops]) {
      if (el.isConnected && (REG_TEXT.test(el.textContent) || el.querySelector('a[href*="juegoseguro.es"]'))) continue;
      unhide(el); bds.forEach(unhide); backdrops.delete(el);
    }
    if (![...backdrops.keys()].some((el) => el.matches('.modal, .modal *') || el.querySelector('.modal-dialog')))
      document.documentElement.removeAttribute('data-oh-regmodal');
  }
  function apply() {
    if (on && !style && document.documentElement) {
      style = document.createElement('style');
      style.textContent = REG_SEL.join(',') + '{display:none!important}' +
        // a hidden Bootstrap modal (PokerStars' pop-up) must not keep the page locked
        'html[data-oh-regmodal] body.modal-open{overflow:auto!important;padding-right:0!important}';
      (document.head || document.documentElement).appendChild(style);
    } else if (!on && style) { style.remove(); style = null; }
    if (!on) {
      document.querySelectorAll('[data-oh-reg]').forEach(unhide);
      backdrops.clear();
      document.documentElement.removeAttribute('data-oh-regmodal');
      return;
    }
    recheck();
    if (document.body) scan(document.body);
  }
  // New nodes are checked right away (a pop-up that lasts 4 s is hidden
  // before it is painted, or within a frame of it).
  let queue = [], queued = false;
  const flush = () => { queued = false; const q = queue; queue = []; if (backdrops.size) recheck(); q.forEach((n) => n.isConnected && scan(n)); };
  new MutationObserver((ms) => {
    if (!on) return;
    for (const m of ms) {
      if (m.type === 'characterData') queue.push(m.target);
      else m.addedNodes.forEach((n) => queue.push(n));
    }
    if (!queued && (queue.length || backdrops.size)) { queued = true; queueMicrotask(flush); }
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
