// Hides the DGOJ responsible-gambling notices on screen, in this browser only
// (like an ad blocker): bookmakers and Sofascore. Known blocks (Betfair's top
// "regulatory-header-block") go at once by CSS; any other short block with the
// mandatory text ("La ludopatía es un riesgo del juego…", juegoseguro.es) as
// soon as it appears, also the pop-ups that close by themselves after a few
// seconds. From the text it only climbs through wrappers that add almost no
// text of their own and nothing else (no logo, menu or button but a close
// one), so the bar it sits in stays. A pop-up layer holding the notice
// (a dialog, or a fixed layer of at least a fifth of the screen each way: a
// fixed header is not one) goes whole when the rest of it is just a close
// button or a countdown. Option in the popup: "Ocultar avisos de la DGOJ".
(() => {
  if (window.__ohRegBanners) return;
  window.__ohRegBanners = true;
  // Betfair's, PokerStars' top bars (888sport's notice goes by its text: its
  // height is measured before hiding it, to close the room left for it)
  const REG_SEL = ['.regulatory-header-block', '.top-rg-banner'];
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

  // What a notice box may hold besides its text: the close button, the
  // juegoseguro.es link, the +18 / "juego seguro" logos.
  const CLOSE_RX = /^(cerrar|close|aceptar|acepto|entendido|ok|de acuerdo|continuar|×|✕|x)$/i;
  const closeLike = (b) => {
    const t = textOf(b);
    return t ? CLOSE_RX.test(t) : /close|cerrar|dismiss/i.test((b.getAttribute('aria-label') || '') + ' ' + (b.getAttribute('class') || ''));
  };
  const RG_IMG = /juegoseguro|jugarbien|dgoj|mayores|\+18|18\+|responsab|autorizad|rg[-_]/i;
  // The notice drawn as a picture (PokerStars' pop-up: a grey box with the
  // text in it): its alt text, or a file name that says what it is.
  const NOTICE_IMG = /ludopat|juegoseguro|juego-?seguro|riesgo-?del-?juego|jugarbien|dgoj/i;
  const noticeImg = (img) => REG_TEXT.test(img.getAttribute('alt') || '') || REG_TEXT.test(img.getAttribute('title') || '') ||
    NOTICE_IMG.test(img.getAttribute('src') || '');
  // What lets you log in or sign up is never hidden with a notice (Luckia's
  // top bar): "Acceder", "Entrar", "Regístrate"… or a password box.
  const LOGIN_RX = /^(acceder|accede|entrar|entra|iniciar sesi[oó]n|inicia sesi[oó]n|identif[ií]cate|reg[ií]strate|registrarse|registro|reg[ií]strese|[uú]nete|alta|darse de alta|login|log in|conectar(se)?|con[eé]ctate|sign in|sign up|mi cuenta)$/i;
  // Paf and Speedybet show the notice in a layer of its own, with no button, and the log-in waits
  // until it is closed (real markup: div#_r_0_ > div > div > div > p…): hidden, you can't log in.
  // On these no window is hidden, only the notices in the page itself; that one is closed as you would.
  const KEEP_POPUPS = /(^|\.)(paf|speedybet)\.(es|com)$/i.test(location.hostname);
  // «Entrar» just pressed, at any casa: what opens now may be the log-in, or a notice it waits for.
  let loginAt = 0;
  const loggingIn = () => Date.now() - loginAt < 120e3;
  // the window an element is in, or null. On these casas, anything laid over the page but a bar
  function popupOf(el) {
    let top = null;
    for (let a = el; a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
      if (isPopup(a)) { top = a; continue; }
      if (!KEEP_POPUPS || !/^(fixed|absolute)$/.test(getComputedStyle(a).position)) continue;
      const r = a.getBoundingClientRect();
      if (r.width > 0 && !(r.width >= innerWidth * 0.9 && r.height < innerHeight * 0.2)) top = a;
    }
    return top;
  }
  // The notice's own window closed as you would, with a press on it (never on what is under it, nor
  // on a link) and Escape. It stays in sight until the casa closes it: if it doesn't, you do.
  const closing = new WeakSet();
  function closeNotice(win) {
    if (closing.has(win)) return;
    closing.add(win);
    [300, 1500, 4500, 8000].forEach((ms) => setTimeout(() => {
      if (!on || !win.isConnected || !win.getClientRects().length || !hasNotice(win) || restOf(win) > 15 || hasLogin(win, null) || win.querySelector('input,select,textarea')) return;
      const btn = [...win.querySelectorAll('button,[role=button]')].find(closeLike);
      if (btn) { btn.click(); return; }
      const at = document.elementFromPoint(4, innerHeight - 4), to = at && win.contains(at) && !at.closest('a') ? at : win;
      for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
        to.dispatchEvent(new (t.startsWith('pointer') ? PointerEvent : MouseEvent)(t, { bubbles: true, cancelable: true, composed: true, view: window, button: 0, clientX: 4, clientY: innerHeight - 4 }));
      }
      if (win.isConnected) for (const t of ['keydown', 'keyup']) win.dispatchEvent(new KeyboardEvent(t, { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true, cancelable: true, composed: true }));
    }, ms));
  }
  // drawn by the site inside a component of its own (its shadow root): not to be read as empty
  const shadowOf = (n) => n.shadowRoot || (n.tagName.includes('-') && globalThis.chrome && chrome.dom && chrome.dom.openOrClosedShadowRoot ? chrome.dom.openOrClosedShadowRoot(n) : null);
  const drawn = (box, el) => [box, ...box.querySelectorAll('*')].some((n) => !(el && el.contains(n)) && shadowOf(n));
  function hasLogin(box, el) {
    if (box.querySelector('input[type="password"]')) return true;
    if ([...box.querySelectorAll('iframe,form')].some((n) => !(el && el.contains(n))) || drawn(box, el)) return true;
    for (const n of box.querySelectorAll('a,button,[role=button],span,div,li')) {
      if (el && el.contains(n)) continue;
      if (n.children.length <= 2 && LOGIN_RX.test(textOf(n))) return true;
    }
    return false;
  }
  const hasNotice = (el) => REG_TEXT.test(el.textContent) || !!el.querySelector('a[href*="juegoseguro.es"]') ||
    (el.tagName === 'IMG' ? noticeImg(el) : [...el.querySelectorAll('img')].some(noticeImg));
  // Something in `box`, outside `el`, that belongs to the page and not to the
  // notice: a logo, a menu, a login button, a search box… The bar or header
  // the notice sits in has them, so it is never taken for the notice.
  function richOutside(box, el) {
    for (const n of box.querySelectorAll('img,svg,video,canvas,iframe,input,select,textarea,a[href],button,[role=button],nav')) {
      if (el.contains(n) || n.closest('a[href*="juegoseguro.es"]')) continue;
      const btn = n.closest('button,[role=button]');
      if (btn && !el.contains(btn) && closeLike(btn)) continue;
      if (n.tagName === 'IMG' && RG_IMG.test((n.getAttribute('src') || '') + ' ' + (n.getAttribute('alt') || ''))) continue;
      return true;
    }
    return false;
  }
  // A pop-up layer, not a fixed bar (PokerStars' header is position: fixed too).
  function isPopup(a) {
    if (a.tagName === 'DIALOG' || a.getAttribute('role') === 'dialog' || a.getAttribute('aria-modal') === 'true' || a.matches('.modal')) return true;
    if (getComputedStyle(a).position !== 'fixed') return false;
    const r = a.getBoundingClientRect();
    return r.height >= innerHeight * 0.2 && r.width >= innerWidth * 0.2;
  }
  function blockFor(start) {
    let el = start;
    while (el.parentElement && el.parentElement !== document.body &&
      restOf(el.parentElement) - restOf(el) <= 15 &&
      (textOf(el.parentElement).length <= 300 || restOf(el.parentElement) <= 15) && // several notices taking turns
      !richOutside(el.parentElement, el) && !hasLogin(el.parentElement, el)) el = el.parentElement;
    if (el !== start && hasLogin(el, null)) el = start;
    const own = textOf(el).length;
    if ((own > 300 && restOf(el) > 15) || el === document.body || el === document.documentElement) return null;
    // A floating layer around it (pop-up) whose only other text is "Cerrar", "4"…
    for (let a = el.parentElement, i = 0; a && a !== document.body && i < 8; a = a.parentElement, i++) {
      if (isPopup(a) && textOf(a).length - own <= 40 && !a.querySelector('nav,input,[role=navigation]') && !hasLogin(a, el)) { el = a; break; }
    }
    return el;
  }
  const BD_RICH = 'img,video,canvas,iframe,svg,input,button,select,textarea,a[href],form,[role=button]';
  const backdrops = new Map(); // hidden block -> the empty layers hidden with it
  const unhide = (el) => {
    el.style.removeProperty('display'); el.removeAttribute('data-oh-reg'); popups.delete(el);
    if (gaps.has(el)) { gaps.get(el).forEach((g) => g.removeAttribute('data-oh-gap')); gaps.delete(el); refreshGaps(); }
  };
  // A notice laid over the top of the page (888sport's, position absolute)
  // whose room the page keeps with a margin or padding of its height on the
  // boxes next to it: that space goes with it, or a blank strip is left.
  // Those boxes may also be the screen's height less the notice's (888sport:
  // "calc(100vh - …)"): they get the whole screen again, or a blank strip is
  // left at the bottom. And a "--header-height"-like variable on <html> /
  // <body> that counted the notice in (888sport's 206 px = notice + header,
  // where its sports bar sticks) loses it.
  const gaps = new Map();    // hidden block -> the boxes whose top space was its room
  let gapStyle = null;
  // The variables are worked out again and again, not once: the site writes
  // them after the notice was hidden (888sport sets --header-height a moment
  // later), and the notice's height follows the screen's (16 % of it). Its
  // height now is the margin the site still gives the boxes next to it (read
  // with our rule taken off for an instant: nothing is painted meanwhile).
  function refreshGaps() {
    const rules = [];
    for (const list of gaps.values()) {
      const sib = list.find((x) => x.isConnected);
      if (!sib) continue;
      const kind = sib.getAttribute('data-oh-gap');
      sib.removeAttribute('data-oh-gap');
      const cs = getComputedStyle(sib);
      const h = parseFloat(kind[0] === 'm' ? cs.marginTop : cs.paddingTop);
      sib.setAttribute('data-oh-gap', kind);
      if (!(h > 20)) continue;
      for (const [host, sel] of [[document.documentElement, 'html'], [document.body, 'body']]) {
        if (!host) continue;
        for (const prop of [...host.style]) {
          if (!prop.startsWith('--') || !/header|top/i.test(prop)) continue;
          const raw = host.style.getPropertyValue(prop).trim();
          const v = parseFloat(raw);
          if (/^[\d.]+px$/.test(raw) && v - h >= 0) rules.push(sel + '{' + prop + ':' + (Math.round((v - h) * 100) / 100) + 'px!important}');
        }
      }
    }
    const css = rules.join('');
    if (!css) { if (gapStyle) { gapStyle.remove(); gapStyle = null; } return; }
    if (!gapStyle || !gapStyle.isConnected) { gapStyle = document.createElement('style'); (document.head || document.documentElement).appendChild(gapStyle); }
    if (gapStyle.textContent !== css) gapStyle.textContent = css;
  }
  function closeGap(el, r) {
    if (!(r.height > 20) || r.top + scrollY > 10 || !el.parentElement) return;
    const pos = getComputedStyle(el).position;
    if (pos !== 'absolute' && pos !== 'fixed') return;
    const list = [];
    for (const sib of el.parentElement.children) {
      if (sib === el || sib.hasAttribute('data-oh-reg')) continue;
      const cs = getComputedStyle(sib);
      let kind;
      if (Math.abs(parseFloat(cs.marginTop) - r.height) <= 2) kind = 'm';
      else if (Math.abs(parseFloat(cs.paddingTop) - r.height) <= 2) kind = 'p';
      else continue;
      if (Math.abs(parseFloat(cs.height) - (innerHeight - r.height)) <= 3) kind += 'h'; // the screen less the notice
      sib.setAttribute('data-oh-gap', kind);
      list.push(sib);
    }
    if (!list.length) return;
    gaps.set(el, list);
    refreshGaps();
  }
  // A site locks the page (no scrolling) while its pop-up is open. With the
  // notice hidden nobody closes it, and the page would stay locked: the lock
  // goes too, unless another window of the site is on screen.
  const popups = new Set();  // hidden blocks that were a pop-up
  function otherPopup() {
    for (const d of document.querySelectorAll('dialog[open],[role=dialog],[aria-modal=true],.modal')) {
      if (d.closest('[data-oh-reg]')) continue;
      const r = d.getBoundingClientRect(), cs = getComputedStyle(d);
      if (r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.opacity !== '0') return true;
    }
    for (let a = document.elementFromPoint(innerWidth / 2, innerHeight / 2); a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
      if (isPopup(a)) return true;
    }
    return false;
  }
  function unlock() {
    const html = document.documentElement, body = document.body;
    if (!html || !body) return;
    const was = html.hasAttribute('data-oh-unlock');
    // only a page with more below than what fits: one that scrolls inside a
    // box of its own is left as it is
    const want = popups.size > 0 && !otherPopup() &&
      (was || Math.max(html.scrollHeight, body.scrollHeight) > innerHeight + 50);
    if (want !== was) html.toggleAttribute('data-oh-unlock', want);
  }
  function hide(el, from = el) {
    if (!el || el.closest('[data-oh-reg]')) return;
    if (KEEP_POPUPS || loggingIn()) { const w = popupOf(from); if (w) { if (KEEP_POPUPS) closeNotice(w); return; } }
    const popup = isPopup(el);
    const room = el.getBoundingClientRect();              // measured while it is still there
    el.setAttribute('data-oh-reg', '1');
    el.style.setProperty('display', 'none', 'important');
    closeGap(el, room);
    if (popup) popups.add(el);
    if (el.matches('.modal, .modal *') || el.querySelector('.modal-dialog')) document.documentElement.setAttribute('data-oh-regmodal', '1');
    const bds = [];
    backdrops.set(el, bds);
    // A pop-up's dark backdrop is often a separate empty layer next to it.
    if (getComputedStyle(el).position === 'fixed' || el.tagName === 'DIALOG') {
      for (let a = el; a && a !== document.documentElement; a = a.parentElement) {
        for (const sib of a.parentElement ? a.parentElement.children : []) {
          // a backdrop is an empty layer: one with boxes, buttons or links
          // (a login bar of only icons and fields) is not
          if (sib !== a && !sib.hasAttribute('data-oh-reg') && !textOf(sib) &&
            !sib.querySelector(BD_RICH) && !drawn(sib) &&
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
    if (root.nodeType === 3) { if (REG_TEXT.test(root.nodeValue) && root.parentElement) hide(blockFor(root.parentElement), root.parentElement); return; }
    if (root.nodeType !== 1) return;
    if (root.matches && root.matches('a[href*="juegoseguro.es"]')) hide(blockFor(root), root);
    root.querySelectorAll && root.querySelectorAll('a[href*="juegoseguro.es"]').forEach((a) => hide(blockFor(a), a));
    // the notice as a picture: its pop-up goes (only a pop-up: a picture in a
    // page bar is left alone, it may be a logo)
    const imgs = root.tagName === 'IMG' ? [root] : root.querySelectorAll ? root.querySelectorAll('img') : [];
    for (const img of imgs) if (noticeImg(img)) { const b = blockFor(img); if (b && b !== img && isPopup(b)) hide(b, img); }
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) if (n.nodeValue.length < 300 && REG_TEXT.test(n.nodeValue) && n.parentElement) hide(blockFor(n.parentElement), n.parentElement);
  }
  // A hidden block whose notice has gone (the pop-up closed, the container is
  // reused for something else) is shown again, with its backdrop.
  // A block that, once hidden, got the login controls drawn into it (Luckia
  // paints its top bar after the notice) is shown again, and only the notice
  // inside it is hidden; an empty layer hidden as a backdrop that gets filled
  // is shown again too.
  function recheck() {
    const again = [];
    for (const [el, bds] of [...backdrops]) {
      for (let i = bds.length - 1; i >= 0; i--) {
        if (textOf(bds[i]) || bds[i].querySelector(BD_RICH) || drawn(bds[i])) { unhide(bds[i]); bds.splice(i, 1); }
      }
      if (el.isConnected && hasNotice(el) && !hasLogin(el, null)) continue;
      unhide(el); bds.forEach(unhide); backdrops.delete(el);
      if (el.isConnected && hasNotice(el)) again.push(el);
    }
    again.forEach(scan);
    if (![...backdrops.keys()].some((el) => el.matches('.modal, .modal *') || el.querySelector('.modal-dialog')))
      document.documentElement.removeAttribute('data-oh-regmodal');
    unlock();
  }
  function apply() {
    if (on && !style && document.documentElement) {
      style = document.createElement('style');
      style.textContent = REG_SEL.join(',') + '{display:none!important}' +
        // What was hidden stays hidden even when the site writes its own style
        // on it afterwards (PokerStars opens its pop-up with style="display:
        // block" after it was hidden): a style sheet rule with !important
        // wins over that.
        '[data-oh-reg]{display:none!important}' +
        '[data-oh-gap^=m]{margin-top:0!important}[data-oh-gap^=p]{padding-top:0!important}[data-oh-gap$=h]{height:100vh!important}' +
        // a hidden Bootstrap modal (PokerStars' pop-up) must not keep the page
        // locked, nor leave the dark layer it adds when it opens
        'html[data-oh-unlock],html[data-oh-unlock] body{overflow:visible!important;touch-action:auto!important}' +
        'html[data-oh-unlock] body{position:static!important}' +
        'html[data-oh-regmodal] body.modal-open{overflow:auto!important;padding-right:0!important}' +
        'html[data-oh-regmodal] .modal-backdrop{display:none!important}';
      (document.head || document.documentElement).appendChild(style);
    } else if (!on && style) { style.remove(); style = null; }
    if (!on) {
      document.querySelectorAll('[data-oh-reg]').forEach(unhide);
      backdrops.clear();
      document.documentElement.removeAttribute('data-oh-regmodal');
      unlock();
      return;
    }
    recheck();
    if (document.body) scan(document.body);
    if (gaps.size) refreshGaps();
    unlock();
  }
  // «Entrar» pressed: the windows hidden come back, and none is hidden for a while
  document.addEventListener('click', (e) => {
    const hit = e.composedPath().slice(0, 6).some((n) => n.nodeType === 1 && n !== document.body && (LOGIN_RX.test(textOf(n)) || LOGIN_RX.test((n.getAttribute('aria-label') || '').trim())));
    if (!hit) return;
    loginAt = Date.now();
    for (const [el, bds] of [...backdrops]) if (popups.has(el) || bds.length) { unhide(el); bds.forEach(unhide); backdrops.delete(el); }
    unlock();
  }, true);
  // New nodes are checked right away (a pop-up that lasts 4 s is hidden
  // before it is painted, or within a frame of it).
  let queue = [], queued = false;
  const flush = () => { queued = false; const q = queue; queue = []; if (backdrops.size) recheck(); q.forEach((n) => n.isConnected && scan(n)); if (popups.size) unlock(); };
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
  // the site rewriting its variables on <body>, or the screen changing size
  addEventListener('resize', () => gaps.size && refreshGaps());
  new MutationObserver(() => gaps.size && refreshGaps())
    .observe(document.documentElement, { attributes: true, attributeFilter: ['style'], subtree: false });
  const watchBody = () => document.body && new MutationObserver(() => gaps.size && refreshGaps())
    .observe(document.body, { attributes: true, attributeFilter: ['style'] });
  if (document.body) watchBody(); else document.addEventListener('DOMContentLoaded', watchBody);
  setInterval(apply, 5000);
})();
