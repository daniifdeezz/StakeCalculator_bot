// Runs inside the bookmaker's page (injected by the popup on demand).
// Opens "Mis apuestas" bets one by one — from bet number `start` (1 = the
// most recent, at the top), `count` of them — and hands over their text.
// It finds the toggles by the text a person reads ("Mostrar información de
// selección"), or by one toggle the user taught it with a click, and clicks
// them like you would (real mouse clicks if the site ignores script clicks).
// Progress and the result live in an on-page panel: closing the popup loses
// nothing.
(() => {
  if (window.__betTracker) return;                  // already injected in this page

  const LOAD_MORE = new RegExp(
    "^\\s*((mostrar|ver|cargar)\\s+(m[aá]s|anteriores)(\\s+(apuestas|resultados|antiguas|anteriores))?" +
    "|m[aá]s\\s+apuestas|(load|show|see|view)\\s+(more|older)(\\s+bets)?)\\s*[.…]*\\s*$", "i");
  const CLOSED = new RegExp(
    "^\\s*((mostrar|ver)\\s+(m[aá]s\\s+)?(la\\s+)?(informaci[oó]n|detalles?|info)(\\s+de\\s+(la\\s+)?(selecci[oó]n|apuesta))?" +
    "|detalles?(\\s+de\\s+(la\\s+)?apuesta)?|m[aá]s\\s+informaci[oó]n" +
    "|show\\s+(selection\\s+)?(details|info(rmation)?)|details)\\s*$", "i");
  const OPENED = /^\s*(ocultar|hide|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci[oó]n|detalles?|info|selecci[oó]n)/i;
  const TOGGLE_WORDS = /(mostrar|ocultar|ver|hide|show|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci|detall|info|selecci)/i;
  const MAX_MS = 15 * 60 * 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const host = location.hostname.replace(/^www\./, "");
  // The bookmaker of this page, written at the top of what is copied
  // ("BETTRACKER_CASA: Betfair") so the tracker marks every bet with it.
  const BOOKS = [
    [/betfair/, "Betfair"], [/winamax/, "Winamax"], [/pokerstars|stars\.?bet/, "PokerStars"], [/retabet/, "Retabet"],
    [/888/, "888sport"], [/luckia/, "Luckia"], [/daznbet|dazn/, "DAZN Bet"], [/versus/, "Versus"],
    [/speedybet/, "Speedybet"], [/bet365/, "bet365"], [/codere/, "Codere"], [/sportium/, "Sportium"],
    [/bwin/, "bwin"], [/williamhill/, "William Hill"], [/kirolbet/, "Kirolbet"], [/marcaapuestas/, "Marca Apuestas"],
    [/betway/, "Betway"], [/leovegas/, "LeoVegas"], [/paf/, "Paf"], [/interwetten/, "Interwetten"],
    [/goldenpark/, "Golden Park"], [/casumo/, "Casumo"], [/jokerbet/, "Jokerbet"], [/olybet/, "Olybet"],
    [/tonybet/, "TonyBet"], [/betsson/, "Betsson"], [/yaass/, "Yaass Casino"], [/aupabet/, "Aupabet"],
  ];
  const BOOK = (BOOKS.find(([re]) => re.test(host)) || [])[1]
    || (/^[\d.]+$|^localhost$|^\[/.test(host) ? ""                 // a test page, not a bookmaker
      : (host.split(".").slice(-2, -1)[0] || host).replace(/^./, (c) => c.toUpperCase()));
  const withBook = (text) => BOOK ? "BETTRACKER_CASA: " + BOOK + "\n\n" + text : text;
  const state = { stop: false };

  // ── on-page panel (shadow DOM: the site's CSS can't touch it, and its text
  //    never ends up in the collected history) ─────────────────────────────
  const panelHost = document.createElement("div");
  panelHost.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647";
  const shadow = panelHost.attachShadow({ mode: "open" });
  shadow.innerHTML = `<style>
    .p{width:300px;font:13px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:#1a1a19;color:#f0efec;
       border:1px solid rgba(255,255,255,.15);border-radius:12px;padding:12px 14px;box-shadow:0 8px 30px rgba(0,0,0,.35)}
    b{font-size:13px} .m{margin:6px 0 8px;color:#c3c2b7} .row{display:flex;gap:6px;flex-wrap:wrap}
    button{flex:1;padding:7px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.18);background:transparent;color:#f0efec;font:inherit;cursor:pointer}
    button.pri{background:#3987e5;border-color:transparent;font-weight:600}
  </style><div class="p"><b>BetTracker</b><div class="m" id="msg"></div><div class="row" id="btns"></div></div>`;
  const msg = (t) => { shadow.getElementById("msg").textContent = t; };
  function buttons(list) {
    const box = shadow.getElementById("btns");
    box.innerHTML = "";
    for (const [label, fn, pri] of list) {
      const b = document.createElement("button");
      b.textContent = label;
      if (pri) b.className = "pri";
      b.addEventListener("click", fn);
      box.appendChild(b);
    }
  }
  const showPanel = () => { if (!panelHost.isConnected) document.documentElement.appendChild(panelHost); };
  const closePanel = () => { panelHost.remove(); clearBadges(); };

  // ── finding toggles ──────────────────────────────────────────────────────
  function visible(el) {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  }
  function navigates(el) {
    const a = el.closest("a[href]");
    if (!a) return false;
    const href = a.getAttribute("href") || "";
    return !(href === "" || href.startsWith("#") || href.startsWith("javascript:"));
  }
  // What to click: for an icon (svg/path) the element holding it; then the
  // nearest real control, or the nearest element styled as clickable.
  function clickable(el) {
    const n = el.closest("svg") ? (el.closest("svg").parentElement || el) : el;
    const explicit = n.closest("button, a, [role=button], [aria-expanded], [onclick]");
    if (explicit) return explicit;
    for (let up = 0, x = n; up < 4 && x && x !== document.body; up++, x = x.parentElement) {
      if (getComputedStyle(x).cursor === "pointer") return x;
    }
    return n;
  }
  function byText(pattern) {
    const hits = [];
    for (const el of document.querySelectorAll("button, a, [role=button], span, div, p, li")) {
      const text = (el.innerText || "").trim();
      if (!text || text.length > 80 || !pattern.test(text) || !visible(el)) continue;
      if ([...el.children].some((c) => pattern.test((c.innerText || "").trim()))) continue;
      const t = clickable(el);
      if (!navigates(t)) hits.push(t);
    }
    return [...new Set(hits)];
  }

  // A toggle the user clicked once in "Enseñar" mode: same tag and classes.
  function signature(el) {
    const t = clickable(el);
    const text = (t.innerText || "").trim();
    return {
      tag: t.tagName.toLowerCase(),
      classes: [...t.classList].filter((c) => !/^(is-|active|open|expanded|selected|collapsed)/i.test(c)).slice(0, 6),
      text: text.length <= 60 ? text : "",
    };
  }
  function bySignature(sig) {
    const sel = sig.tag + sig.classes.map((c) => "." + CSS.escape(c)).join("");
    let found = [...document.querySelectorAll(sel)].filter((el) => visible(el) && !navigates(el));
    if (!sig.classes.length && sig.text) found = found.filter((el) => (el.innerText || "").trim() === sig.text);
    return found;
  }
  const storageGet = (k) => new Promise((r) => chrome.storage.local.get(k, (v) => r(v[k])));
  const storageSet = (k, v) => new Promise((r) => chrome.storage.local.set({ [k]: v }, r));

  // ── each bet: its block and a key from its own text before the toggle
  //    (status, odds, selection, stake), which doesn't change when it opens ─
  function idCount(text) {
    return (text.match(/ID de (?:la )?apuesta|\bRef(?:erencia)?\.?:|N[º°o]\.? de apuesta/gi) || []).length;
  }
  function textBefore(block, toggle) {
    try {
      const r = document.createRange();
      r.setStart(block, 0);
      r.setEndBefore(toggle);
      return r.toString();
    } catch (_) { return ""; }
  }
  // The nearest ancestor with odds or money BEFORE the toggle. (On Betfair the
  // toggle sits in a section that, once open, also holds the details with
  // "@ odds": that section isn't the bet.)
  function cardOf(t) {
    let n = t, prev = t;
    for (let up = 0; up < 10 && n.parentElement && n.parentElement !== document.body; up++) {
      prev = n;
      n = n.parentElement;
      const text = n.innerText || "";
      if (text.length > 6000) break;
      // a block with the references of two bets is the list, not a card
      if (idCount(text) > 1) return prev === t ? (t.parentElement || t) : prev;
      if (/@\s*\d|\d+[.,]\d{2}\s*€/.test(textBefore(n, t))) return n;
    }
    return t.parentElement || t;
  }
  function headOf(card, toggle) {
    let text = textBefore(card, toggle);
    if (!text.trim()) {
      const all = card.innerText || "";
      const cut = all.search(TOGGLE_WORDS);
      text = cut > 0 ? all.slice(0, cut) : all;
    }
    return text.replace(/\s+/g, " ").trim().slice(0, 160);
  }
  // The bet's own reference: shown only with its details (Betfair "ID de
  // Apuesta", Winamax "Ref:"...).
  const BET_ID = /(?:ID de (?:la )?apuesta|Ref(?:erencia)?\.?:|N[º°o]\.? de apuesta:?)\s*\n?\s*([A-Z0-9][A-Z0-9/ -]{2,}[A-Z0-9])/i;
  // the card's reference, only when it holds exactly one (else it is too big to tell)
  const betId = (card) => {
    const text = card.innerText || "";
    if (idCount(text) !== 1) return "";
    const m = BET_ID.exec(text);
    return m ? m[1].replace(/\s+/g, "") : "";
  };
  const isOpen = (el, sig, card, closedLen) => el.isConnected && (el.getAttribute("aria-expanded") === "true"
    || OPENED.test((el.innerText || "").trim())
    || (!!sig && closedLen > 0 && (card.innerText || "").length > closedLen + 20)
    || !!betId(card));                                 // its details (with the reference) already show

  // card + head per toggle, computed once: reading innerText of every card on
  // every check was most of the time on long pages
  const cardCache = new WeakMap();
  function cardAndHead(el) {
    const c = cardCache.get(el);
    if (c && c.card.isConnected && c.card.contains(el)) return c;
    const card = cardOf(el);
    const v = { card, head: headOf(card, el) };
    cardCache.set(el, v);
    return v;
  }

  // ── pages that already show every bet's reference (Betfair since its
  //    redesign: no "Mostrar información" toggle, details always visible) ─
  const ID_LABEL = /ID de (?:la )?apuesta|\bRef(?:erencia)?\.?:|N[º°o]\.? de apuesta/i;
  function idAnchors() {
    const out = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (!ID_LABEL.test(n.nodeValue)) continue;
      const el = n.parentElement;
      if (!el || el.closest("[aria-hidden=true]") || (panelHost.contains && panelHost.contains(el)) || !visible(el)) continue;
      out.push(el);
    }
    return out;
  }
  // The bet around a reference: the largest block holding that reference only.
  const idCardCache = new WeakMap();
  function idCard(anchor) {
    const c = idCardCache.get(anchor);
    if (c && c.isConnected && c.contains(anchor)) return c;
    let n = anchor;
    for (let up = 0; up < 15 && n.parentElement && n.parentElement !== document.body; up++) {
      if (idCount(n.parentElement.innerText || "") > 1) break;
      n = n.parentElement;
    }
    idCardCache.set(anchor, n);
    return n;
  }
  function scanById(anchors) {
    const out = [], cards = new Set(), seen = {};
    for (const a of anchors) {
      const card = idCard(a);
      if (cards.has(card)) continue;
      cards.add(card);
      const key = betId(card) || (card.innerText || "").replace(/\s+/g, " ").slice(0, 160);
      seen[key] = (seen[key] || 0) + 1;
      out.push({ el: a, card, key: key + "#" + seen[key], open: true });
    }
    return out;
  }

  const docOrder = (a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1);
  // "Simple @ 1.80", "Combinada", ...: one per bet summary
  const betTypes = (text) => (text.match(/(^|\n)\s*(Simple|Combinada|Doble|Triple|M[uú]ltiple|Sistema|Acumulada)\b/gi) || []).length;

  // Every bet on the page, top to bottom: { el, card, key, open }.
  // The list is found first (the block holding most toggles / references);
  // each bet is then a fixed block of it, closed or open, so opening one
  // never changes what is counted. Open = its reference shows (or its toggle
  // says so); otherwise its toggle is what gets clicked.
  function scan(sig, lens) {
    const text = byText(CLOSED).concat(byText(OPENED));
    const toggles = [...new Set(text.length ? text : (sig ? bySignature(sig) : []))].sort(docOrder);
    const anchors = idAnchors();
    const markers = toggles.concat(anchors);
    if (markers.length >= 2) {
      const items = listItems(toggles, anchors, sig, lens);
      if (items.length) return items;
    }
    if (toggles.length) return scanByToggles(toggles, sig, lens);
    return scanById(anchors);
  }

  function listItems(toggles, anchors, sig, lens) {
    const markers = toggles.concat(anchors);
    const holds = (el, list) => { let k = 0; for (const m of list) if (el.contains(m)) k++; return k; };
    const need = Math.max(2, Math.ceil(markers.length * 0.8));
    let root = document.body;
    for (let depth = 0; depth < 40; depth++) {
      const next = [...root.children].find((c) => c !== panelHost && holds(c, markers) >= need);
      if (!next) break;
      root = next;
    }
    const oneBet = (el) => holds(el, anchors) <= 1 && betTypes(el.innerText || "") <= 1;
    // everything sits inside a single bet (one bet open on the page)
    if (root !== document.body && oneBet(root) && holds(root, toggles) <= 1) return [];
    const cards = [];
    (function split(node, depth) {
      for (const c of node.children) {
        if (c === panelHost || !(holds(c, toggles) || holds(c, anchors))) continue;
        // a block holding several bets (a day's group): its own children are the bets
        if (!oneBet(c) && depth < 4 && c.children.length > 1) split(c, depth + 1);
        else cards.push(c);
      }
    })(root, 0);
    const seen = {};
    return cards.map((card) => {
      const toggle = toggles.find((m) => card.contains(m));
      const el = toggle || anchors.find((m) => card.contains(m));
      const id = betId(card);
      const base = id || (card.innerText || "").replace(/\s+/g, " ").trim().slice(0, 160);
      seen[base] = (seen[base] || 0) + 1;
      const key = base + "#" + seen[base];
      const open = !!id || !toggle || isOpen(toggle, sig, card, (lens && lens.get(key)) || 0);
      return { el, card, key, open };
    });
  }

  // Fallback without a recognisable list: one item per toggle's card.
  function scanByToggles(els, sig, lens) {
    const seen = {}, cards = [], ids = new Map();
    const out = [];
    for (const el of els) {
      const { card, head: h } = cardAndHead(el);
      if (cards.slice(-6).includes(card)) continue;
      const id = betId(card);
      const sameAs = id && ids.get(id);
      if (sameAs && sameAs === (card.innerText || "").trim()) continue;   // the same bet drawn twice
      cards.push(card);
      if (id) ids.set(id, (card.innerText || "").trim());
      seen[h] = (seen[h] || 0) + 1;
      const key = h + "#" + seen[h];                   // two identical bets: #1 and #2
      out.push({ el, card, key, open: isOpen(el, sig, card, (lens && lens.get(key)) || 0) });
    }
    return out;
  }

  // Small numbers next to each bet, so "empezar en la nº" is easy to pick.
  let badges = [];
  function clearBadges() { badges.forEach((b) => b.remove()); badges = []; }
  async function number() {
    clearBadges();
    const sig = await storageGet("sig:" + host);
    scan(sig).forEach((it, i) => {
      const b = document.createElement("span");
      b.textContent = "nº " + (i + 1);
      b.style.cssText = "display:inline-block;margin-left:8px;padding:1px 7px;border-radius:9px;background:#3987e5;"
        + "color:#fff;font:600 11px system-ui,sans-serif;vertical-align:middle";
      it.el.after(b);
      badges.push(b);
    });
    return badges.length;
  }

  // ── clicking ─────────────────────────────────────────────────────────────
  function synthClick(t) {
    const r = t.getBoundingClientRect();
    const o = { bubbles: true, cancelable: true, composed: true, view: window, button: 0,
                clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 };
    const p = Object.assign({ pointerType: "mouse", isPrimary: true }, o);
    t.dispatchEvent(new PointerEvent("pointerdown", p));
    t.dispatchEvent(new MouseEvent("mousedown", o));
    t.dispatchEvent(new PointerEvent("pointerup", p));
    t.dispatchEvent(new MouseEvent("mouseup", o));
    t.click();
  }
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  async function settle(el) {                      // until it stops moving (smooth scroll, cards opening)
    let last = null;
    for (let k = 0; k < 30; k++) {
      const top = el.getBoundingClientRect().top;
      if (last !== null && Math.abs(top - last) < 1) return;
      last = top;
      await frame();
    }
  }
  const inView = (el) => { const r = el.getBoundingClientRect();
    return r.top > 70 && r.bottom < innerHeight - 30 && r.width > 0; };
  // Room below the last bet so the last ones can also scroll up clear of a
  // bet-slip bar or our panel. Added only when a click is blocked: on pages
  // that load more bets on reaching the bottom it would stop that.
  let rooms = [];
  function addRooms(el) {
    if (rooms.length) return;
    // the page and every box that scrolls the list (nested ones too)
    const where = [document.body].concat(boxes().filter((sc) => sc !== document.scrollingElement && sc.contains(el)));
    for (const w of where) {
      const room = document.createElement("div");
      room.style.cssText = "height:75vh;pointer-events:none;flex:none";
      room.setAttribute("aria-hidden", "true");
      w.appendChild(room);
      rooms.push(room);
    }
  }
  function clearRooms() { rooms.forEach((r) => r.remove()); rooms = []; }

  // The fixed or sticky thing (bet slip, banner, header, our panel) that
  // covers a point, so it can be hidden for one click. Null if what covers it
  // scrolls with the page.
  function fixedCover(hit, t) {
    for (let n = hit; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
      if (n.contains(t)) return null;                  // an ancestor of the toggle: not a cover
      const pos = getComputedStyle(n).position;
      if (pos === "fixed" || pos === "sticky") return n;
    }
    return null;
  }
  const describe = (el) => el ? (el.tagName.toLowerCase() + (el.id ? "#" + el.id : "")
    + (el.classList.length ? "." + [...el.classList].slice(0, 2).join(".") : "")
    + ((el.innerText || "").trim() ? " «" + (el.innerText || "").trim().slice(0, 25).replace(/\s+/g, " ") + "»" : "")) : "nada";

  // A real mouse click through the browser's debugger (background page),
  // only once the target itself is under the pointer. Where to put the toggle
  // on each attempt: centre, then high (below a sticky header), then low.
  const SPOTS = [0.5, 0.25, 0.7, 0.15];
  let lastWhy = "";
  async function trustedClick(t) {
    lastWhy = "";
    for (let attempt = 0; attempt < SPOTS.length; attempt++) {
      if (!t.isConnected) { lastWhy = "la página la volvió a dibujar"; return false; }
      if (attempt || !inView(t)) {
        if (attempt) addRooms(t);
        const r0 = t.getBoundingClientRect();
        window.scrollBy({ top: r0.top + r0.height / 2 - innerHeight * SPOTS[attempt], behavior: "instant" });
        for (const sc of boxes()) {                      // lists that scroll inside a box
          if (sc === document.scrollingElement || !sc.contains(t)) continue;
          const b = sc.getBoundingClientRect(), r1 = t.getBoundingClientRect();
          sc.scrollBy({ top: r1.top + r1.height / 2 - (b.top + b.height * SPOTS[attempt]), behavior: "instant" });
        }
      }
      await settle(t);
      const r = t.getBoundingClientRect();
      if (r.bottom < 0 || r.top > innerHeight) { lastWhy = "no consigo llevarla a la pantalla"; continue; }
      const x = r.left + r.width / 2, y = Math.min(Math.max(r.top + r.height / 2, 2), innerHeight - 2);
      let hit = document.elementFromPoint(x, y);
      const hidden = [];
      // hide whatever fixed thing covers it (our panel, a bet slip bar...) for this click
      for (let k = 0; k < 4 && hit && !(hit === t || t.contains(hit) || hit.contains(t)); k++) {
        const cover = hit === panelHost ? panelHost : fixedCover(hit, t);
        if (!cover) break;
        hidden.push([cover, cover.style.visibility]);
        cover.style.visibility = "hidden";
        hit = document.elementFromPoint(x, y);
      }
      try {
        if (hit && (hit === t || t.contains(hit) || hit.contains(t))) {
          const res = await chrome.runtime.sendMessage({ trustedClick: { x, y } });
          if (!res || !res.ok) throw new Error((res && res.error) || "sin respuesta");
          return true;
        }
        lastWhy = "tapada por " + describe(hit);
      } finally {
        for (const [el, v] of hidden.reverse()) el.style.visibility = v;
      }
    }
    return false;
  }
  function scrollables() {
    const out = [document.scrollingElement || document.documentElement];
    for (const el of document.querySelectorAll("main, section, div")) {
      if (el.scrollHeight > el.clientHeight + 200 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) out.push(el);
    }
    return out;
  }

  // scrolling containers, looked up once per run (it reads the style of
  // every div: too slow to repeat for every bet)
  let scrollBoxes = null;
  const boxes = () => scrollBoxes || (scrollBoxes = scrollables());

  // ── the run: bets start..start+count-1, one at a time ───────────────────
  // Several bets are clicked in a row and then awaited together (the site
  // loads each one's details over the network: waiting one by one was the
  // slow part). Clicked bottom-up, so a card opening never moves the ones
  // still to click.
  const BATCH = 8;
  async function harvest(sig, start, count, t0) {
    const last = start + count - 1;
    let clicks = new WeakMap();          // toggle -> real clicks: never toggle the same one back and forth
    const clickable2 = (it) => (clicks.get(it.el) || 0) < 2;
    const counted = (it) => clicks.set(it.el, (clicks.get(it.el) || 0) + 1);
    let stuck = 0, lastItems = 0, fruitless = 0, wheeled = false;
    const mode = await storageGet("click:" + host);           // what worked here last time
    const res = { done: 0, opened: 0, trusted: mode === "trusted", error: "" };
    const tried = new Map();            // key -> tries
    const lens = new Map();             // key -> card text length while closed (taught toggles)
    let probes = 0, idle = 0, lastLen = document.body.innerText.length;
    // room below the last bet, so the last ones can also scroll up to the
    // middle of the screen (clear of a bet slip bar or our own panel)
    scrollBoxes = null;

    // Open = the toggle says so AND the card has grown (some sites flip the
    // label at once and fetch the details afterwards). If a card never grows
    // (details shown elsewhere) the label alone counts once time is up.
    async function waitOpen(batch, ms) {
      const deadline = Date.now() + ms;
      const opened = (it) => it.el.isConnected && isOpen(it.el, sig, it.card, lens.get(it.key) || 0);
      const grown = (it) => (it.card.innerText || "").length > (lens.get(it.key) || 0) + 20;
      let pending = batch.slice();
      while (pending.length && Date.now() < deadline && !state.stop) {
        await sleep(100);
        if (pending.some((it) => !it.el.isConnected)) {          // re-rendered: find them again
          const now = new Map(scan(sig, lens).map((it) => [it.key, it]));
          pending = pending.map((it) => now.get(it.key) || it);
        }
        pending = pending.filter((it) => !(opened(it) && grown(it)));
      }
      return batch.length - pending.filter((it) => !opened(it)).length;
    }

    try {
      while (!state.stop && Date.now() - t0 < MAX_MS) {
        const items = scan(sig, lens);
        const range = items.slice(start - 1, last);
        const batch = range.filter((it) => !it.open && (tried.get(it.key) || 0) < 2 && clickable2(it)).slice(0, BATCH);
        res.opened = range.filter((it) => it.open).length;
        if (batch.length) {
          const n = items.indexOf(batch[0]) + 1;
          msg("Abriendo nº " + n + "–" + (n + batch.length - 1) + " · " + res.opened + " de " + count + " abiertas");
          for (const it of batch) {
            tried.set(it.key, (tried.get(it.key) || 0) + 1);
            lens.set(it.key, (it.card.innerText || "").length);
          }
          let clicked = [];
          for (const it of batch.slice().reverse()) {
            if (state.stop) break;
            counted(it);
            if (res.trusted) { if (await trustedClick(it.el)) clicked.push(it); }
            else { synthClick(it.el); clicked.push(it); }    // no scrolling for script clicks
          }
          const ok = clicked.length ? await waitOpen(clicked, res.trusted ? 4000 : 1500) : 0;
          fruitless = res.trusted && clicked.length && !ok ? fruitless + 1 : 0;
          if (fruitless >= 3) {                          // clicking opens nothing: stop instead of going on
            res.error = "pulso pero no se abre ninguna (si enseñaste un botón, olvídalo en la extensión)";
            break;
          }
          if (ok && !mode) storageSet("click:" + host, res.trusted ? "trusted" : "script");
          if (!ok && !res.trusted && ++probes >= 2 && !range.some((it) => it.open)) {
            res.trusted = true;                        // the site ignores script clicks
            tried.clear();
            clicks = new WeakMap();                    // the ignored script clicks don't count
            msg("Esta web no hace caso a los clics simulados: paso a clics reales (Brave avisará de la depuración)…");
          }
          continue;
        }
        if (items.length >= last) break;               // every bet in the range is open (or tried twice)
        // loading more but the bets found don't grow: the page isn't read right, don't scroll forever
        stuck = items.length > lastItems ? 0 : stuck + 1;
        lastItems = Math.max(lastItems, items.length);
        if (stuck >= 6) {
          res.error = "la página carga más pero sigo viendo " + items.length + " apuestas";
          break;
        }
        // not enough bets on the page yet: load more — a "load more" button
        // (real click where script clicks are ignored), scroll to the last
        // bet, and if nothing came, real mouse-wheel turns over the list
        const more = byText(LOAD_MORE);
        for (const b of more) {
          if (res.trusted || idle) { try { await trustedClick(b); wheeled = true; } catch (_) { b.click(); } }
          else b.click();
        }
        for (const sc of scrollables()) sc.scrollTop = sc.scrollHeight;
        const lastCard = items.length ? items[items.length - 1].card : null;
        if (lastCard) lastCard.scrollIntoView({ block: "end", behavior: "instant" });
        if (idle && lastCard) {
          const r = lastCard.getBoundingClientRect();
          const x = Math.min(Math.max(r.left + r.width / 2, 5), innerWidth - 5);
          const y = Math.min(Math.max(r.top + r.height / 2, 5), innerHeight - 5);
          try {
            for (let k = 0; k < 3; k++) {
              await chrome.runtime.sendMessage({ trustedWheel: { x, y, dy: 700 } });
              wheeled = true;
              await sleep(150);
            }
          } catch (_) {}
        }
        await sleep(more.length ? 1200 : 900);
        const len = document.body.innerText.length;
        idle = len === lastLen ? idle + 1 : 0;         // nothing came (a button pressed in vain counts too)
        lastLen = len;
        if (idle >= 5) break;                          // the list has no more bets
        msg("Cargando más apuestas… (hay " + items.length + ", necesito hasta la nº " + last + ")");
      }
      // Last pass, one by one with more patience, for what is still closed
      // (often the last bets of the list): and say why if one still fails.
      res.failed = [];
      for (let pass = 0; pass < 2 && !state.stop && !res.error; pass++) {
        const items = scan(sig, lens);
        const left = items.slice(start - 1, last).filter((it) => !it.open);
        if (!left.length) break;
        msg("Repasando " + left.length + " que siguen cerradas…");
        res.failed = [];
        for (const stale of left) {
          if (state.stop) break;
          const it = scan(sig, lens).find((x) => x.key === stale.key) || stale;
          if (it.open) continue;
          const n = items.indexOf(stale) + 1;
          if (!clickable2(it)) { res.failed.push("nº " + n + " (pulsada dos veces y no se abre)"); continue; }
          counted(it);
          lens.set(it.key, (it.card.innerText || "").length);
          let clicked = true;
          if (res.trusted) clicked = await trustedClick(it.el);
          else synthClick(it.el);
          const ok = clicked && await waitOpen([it], 6000);
          if (!ok) res.failed.push("nº " + n + " (" + (clicked ? "pulsada, pero no se abrió" : lastWhy || "no la pude pulsar") + ")");
        }
      }
    } catch (e) {
      res.error = String(e.message || e);
    }
    clearRooms();
    if (res.trusted || wheeled) { try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {} }
    for (let k = 0, prev = -1; k < 20; k++) {                // let the last details finish loading
      const len = document.body.innerText.length;
      if (len === prev) break;
      prev = len;
      await sleep(150);
    }
    const range = scan(sig, lens).slice(start - 1, last);
    res.done = range.length;
    res.opened = range.filter((it) => it.open).length;
    res.text = withBook(range.map((it) => (it.card.innerText || "").replace(/\n{3,}/g, "\n\n").trim()).join("\n\n"));
    return res;
  }

  // What the extension sees on this page, without amounts or names: tags,
  // classes and sizes, so a failure on a site I can't open can be fixed.
  function diagnose(sig) {
    const path = (el) => { const out = []; for (let n = el, k = 0; n && n !== document.body && k < 6; n = n.parentElement, k++)
      out.push(n.tagName.toLowerCase() + (n.classList.length ? "." + [...n.classList].slice(0, 2).join(".") : "")); return out.join(" < "); };
    const closed = byText(CLOSED), opened = byText(OPENED);
    const items = scan(sig, new Map());
    const lines = [
      "BetTracker diagnóstico · v" + chrome.runtime.getManifest().version + " · " + host + " · " + new Date().toISOString(),
      "botones: " + closed.length + " cerrados + " + opened.length + " abiertos · apuestas contadas: " + items.length
        + " · abiertas: " + items.filter((it) => it.open).length + " · enseñado: " + (sig ? "sí" : "no"),
      "texto de la página: " + document.body.innerText.length + " caracteres · IDs visibles: " + idCount(document.body.innerText),
    ];
    const uniq = new Set(items.map((it) => it.card));
    lines.push("tarjetas distintas: " + uniq.size + " · etiquetas de ID: " + idAnchors().length
      + " · modo: " + (closed.length + opened.length ? "botones de texto" : sig ? "botón enseñado (" + bySignature(sig).length + " en la página)"
        : idAnchors().length ? "solo IDs" : "nada"));
    if (items.length) {
      const lastCard = items[items.length - 1].card, below = [];
      for (const el of document.querySelectorAll("button, a, [role=button], span, div, p")) {
        if (below.length >= 8 || !(lastCard.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) || lastCard.contains(el)) continue;
        const t = (el.innerText || "").trim();
        if (t && t.length <= 40 && el.children.length === 0 && visible(el)) below.push("«" + t.replace(/\d/g, "9") + "»");
      }
      lines.push("debajo de la última: " + (below.join(" ") || "nada"));
    }
    lines.push("zonas con scroll: " + scrollables().map((sc) => (sc === document.scrollingElement ? "página"
      : sc.tagName.toLowerCase() + (sc.classList[0] ? "." + sc.classList[0] : "")) + " " + sc.scrollTop + "/" + (sc.scrollHeight - sc.clientHeight)).join(", ")
      + " · ventana " + innerHeight + "px");
    const picks = [...new Set([0, 1, 2, 3, items.length - 2, items.length - 1])].filter((i) => i >= 0 && i < items.length);
    for (const i of picks) {
      const it = items[i], t = it.card.innerText || "";
      const inside = closed.concat(opened).filter((b) => it.card.contains(b)).length;
      lines.push("nº " + (i + 1) + " botón: " + path(it.el));
      lines.push("   tarjeta: " + path(it.card) + " · " + t.length + " car. · IDs: " + idCount(t)
        + " · botones dentro: " + inside + " · abierta: " + it.open);
    }
    return lines.join("\n");
  }

  const diagButton = (sig) => ["🩺 Copiar diagnóstico", async () => {
    const d = diagnose(sig);
    try { await navigator.clipboard.writeText(d); msg("🩺 Diagnóstico copiado: pégalo en el chat con Claude o mándamelo."); }
    catch (_) { window.__betTracker.lastDiag = d; msg("No se pudo copiar el diagnóstico."); }
  }];

  function finish(r, start, stopped) {
    window.__betTracker.lastText = r.text;
    const end = start + r.done - 1;
    const why = r.failed && r.failed.length ? ": " + r.failed.slice(0, 6).join(", ") + (r.failed.length > 6 ? "…" : "") : "";
    const warn = r.opened < r.done ? " ⚠️ " + (r.done - r.opened) + " sin abrir" + why + (r.error ? " (" + r.error + ")" : "")
      + ". Si se repite, mándame este mensaje y el diagnóstico." : r.error ? " ⚠️ Paré: " + r.error + "." : "";
    msg((stopped ? "Parado. " : r.opened ? "✅ Listo. " : "⚠️ ")
        + (r.done ? "Apuestas nº " + start + " a " + end + ": " + r.opened + " de " + r.done + " abiertas." : "No hay apuestas en ese rango.")
        + warn + " Copia el texto y pégalo en el bot o en /web (o descárgalo y mándalo al bot).");
    buttons([
      ["Copiar", async () => {
        try { await navigator.clipboard.writeText(r.text); msg("✅ Copiado. Ya puedes pegarlo en el bot o en /web."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain;charset=utf-8" }));
        a.download = "apuestas_" + host.split(".")[0] + "_" + start + "-" + end + ".txt";
        a.click();
      }],
      diagButton(r.sig),
      ["Cerrar", closePanel],
    ]);
  }

  // ── paging: lists where everything is visible but split into pages
  //    (Winamax "apuestas finalizadas"): copy each page, go to the next ─────
  const NEXT_TEXT = /^\s*(siguiente|p[aá]gina\s+siguiente|next|next\s+page|suivante?|›|»|>|→|⟩)\s*$/i;
  const NEXT_LABEL = /(siguiente|next|suivant)/i;
  const isDisabled = (el) => el.disabled || el.getAttribute("aria-disabled") === "true"
    || /(^|[\s_-])disabled([\s_-]|$)/i.test(typeof el.className === "string" ? el.className : "");
  // Pagination links usually stay on the page (the site's own router); a link
  // to another site or path would unload this script, so it's never used.
  function leavesPage(el) {
    const a = el.closest("a[href]");
    if (!a) return false;
    const href = a.getAttribute("href") || "";
    if (href === "" || href.startsWith("#") || href.startsWith("javascript:") || href.startsWith("?")) return false;
    try { const u = new URL(href, location.href); return u.origin !== location.origin || u.pathname !== location.pathname; }
    catch (_) { return true; }
  }
  function currentPage() {
    const cur = document.querySelector('[aria-current="page"], [aria-current="true"]');
    if (cur && /^\s*\d{1,4}\s*$/.test(cur.innerText || "")) return parseInt(cur.innerText, 10);
    for (const el of document.querySelectorAll("button, a, li, span")) {
      const t = (el.innerText || "").trim();
      const cls = typeof el.className === "string" ? el.className : "";
      if (/^\d{1,4}$/.test(t) && /(active|selected|current)/i.test(cls) && visible(el)) return +t;
    }
    return null;
  }
  async function findNext() {
    const taught = await storageGet("next:" + host);
    if (taught) {
      const f = bySignature(taught).filter((el) => !leavesPage(el));
      if (f.length) return f[f.length - 1];                           // the bottom-most one
    }
    const found = [];
    for (const el of document.querySelectorAll("button, a, [role=button]")) {
      if (!visible(el) || leavesPage(el)) continue;
      const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
      if (NEXT_TEXT.test((el.innerText || "").trim()) || NEXT_LABEL.test(label)) found.push(el);
    }
    if (found.length) return found[found.length - 1];
    const n = currentPage();                                         // numbered pages: n + 1
    if (n) {
      for (const el of document.querySelectorAll("button, a, [role=button], li")) {
        if ((el.innerText || "").trim() === String(n + 1) && visible(el) && !leavesPage(el)) return clickable(el);
      }
    }
    return null;
  }
  // The part of the page holding the bets: going down from <body>, the child
  // that still contains most of the amounts in euros. (Winamax repeats a
  // sidebar of ~1,000 competitions on every page; the balance in the header
  // is one amount, the bets are many.)
  const MONEY = /\d+[.,]\d{2}\s*€|€\s*\d+[.,]\d{2}/g;
  function listRoot() {
    const count = (el) => ((el.innerText || "").match(MONEY) || []).length;
    let node = document.body;
    const total = count(node);
    if (total < 4) return document.querySelector("main") || document.body;
    for (;;) {
      const best = [...node.children].find((c) => c !== panelHost && count(c) >= total * 0.8);
      if (!best) return node;
      node = best;
    }
  }
  function pageText() {
    panelHost.style.display = "none";
    clearBadges();
    const text = listRoot().innerText;
    panelHost.style.display = "";
    return text.replace(/\n{3,}/g, "\n\n").trim();
  }
  // Until the page text changes and then holds still for a moment.
  async function waitChange(before, ms) {
    let changed = null;
    for (let waited = 0; waited < ms; waited += 200) {
      await sleep(200);
      const now = pageText();
      if (now !== before) {
        if (changed === now) return true;                             // same twice in a row: settled
        changed = now;
      }
    }
    return changed !== null;
  }
  async function realClick(el) {
    try { return await trustedClick(el); } catch (_) { return false; }
  }

  function finishPages(texts, stopped, reason) {
    const text = withBook(texts.join("\n\n"));
    window.__betTracker.lastText = text;
    msg((stopped ? "Parado. " : "✅ Listo. ") + texts.length + " página" + (texts.length === 1 ? "" : "s")
        + " copiada" + (texts.length === 1 ? "" : "s") + (reason ? " (" + reason + ")" : "") + ". "
        + "Pégalo en el bot o en /web, o descárgalo y mándalo al bot.");
    buttons([
      ["Copiar", async () => {
        try { await navigator.clipboard.writeText(text); msg("✅ Copiado. Ya puedes pegarlo en el bot o en /web."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
        a.download = "apuestas_" + host.split(".")[0] + "_" + texts.length + "pag.txt";
        a.click();
      }],
      ["Cerrar", closePanel],
    ]);
  }

  function learnClick(storageKey, prompt, done) {
    showPanel();
    msg(prompt);
    buttons([["Cancelar", () => { document.removeEventListener("click", onClick, true); closePanel(); }]]);
    const onClick = async (e) => {
      if (e.composedPath().includes(panelHost)) return;
      document.removeEventListener("click", onClick, true);
      const sig = signature(e.target);
      await storageSet(storageKey + host, sig);
      msg("✅ Aprendido (" + (sig.text || sig.tag + (sig.classes[0] ? "." + sig.classes[0] : "")) + "). " + done(sig));
      buttons([["Cerrar", closePanel]]);
    };
    document.addEventListener("click", onClick, true);
  }

  window.__betTracker = {
    async run(opts = {}) {
      const start = Math.max(1, parseInt(opts.start, 10) || 1);
      const count = Math.max(1, parseInt(opts.count, 10) || 20);
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      const sig = await storageGet("sig:" + host);
      const r = await harvest(sig, start, count, Date.now());
      r.sig = sig;
      if (!r.done && !state.stop) {
        msg("No encuentro apuestas que abrir. Si el botón de la casa es una flecha, abre la extensión y usa "
            + "«🎯 Enseñar el botón», luego vuelve a empezar.");
        buttons([diagButton(sig), ["Cerrar", closePanel]]);
        return;
      }
      finish(r, start, state.stop);
    },

    async number() {
      showPanel();
      const n = await number();
      msg(n ? "He numerado las " + n + " apuestas cargadas (nº 1 = la más reciente). Elige desde cuál empezar en la extensión."
            : "No encuentro apuestas. Usa «🎯 Enseñar el botón» si el desplegable es una flecha.");
      buttons([["Quitar números", closePanel]]);
    },

    learn() {
      learnClick("sig:", "🎯 Pulsa ahora en el desplegable de UNA apuesta (la flecha o el texto que abre sus detalles).",
        (sig) => "Veo " + bySignature(sig).length + " como ese. Abre la extensión y pulsa Empezar.");
    },

    learnNext() {
      learnClick("next:", "🎯 Pulsa ahora el botón de PÁGINA SIGUIENTE (la flecha o el número). Se abrirá la página siguiente; no pasa nada.",
        () => "Vuelve a la página por la que quieras empezar, abre la extensión y pulsa «Pasar páginas».");
    },

    async pages(opts = {}) {
      const total = Math.max(1, parseInt(opts.pages, 10) || 5);
      state.stop = false;
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      const texts = [];
      let reason = "";
      let before = pageText();
      for (let i = 1; i <= total && !state.stop; i++) {
        msg("Copiando la página " + i + " de " + total + "…");
        await waitChange("", 600);                                    // let it finish rendering
        before = pageText();
        texts.push(before);
        if (i === total) break;
        const next = await findNext();
        if (!next || isDisabled(next)) {
          reason = next ? "era la última" : "no encuentro el botón de página siguiente: usa «🎯 Enseñar el botón siguiente»";
          break;
        }
        next.click();                                                 // script click first…
        if (!(await waitChange(before, 5000))) {
          // …and a real one if the site ignored it
          if (!(await realClick(next)) || !(await waitChange(before, 8000))) {
            reason = "la página no cambió al pasar: puede que fuera la última";
            break;
          }
        }
        window.scrollTo(0, 0);
      }
      try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {}
      finishPages(texts, state.stop, reason);
    },
  };
})();
