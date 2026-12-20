// Copiar historial, from BetTracker's extension (bet_tracker/extension/collector.js).
// Runs inside the bookmaker's page (injected by the popup on demand).
// Opens "Mis apuestas" bets one by one — from bet number `start` (1 = the
// most recent, at the top), `count` of them — and hands over their text.
// It finds the toggles by the text a person reads ("Mostrar información de
// selección"), or by one toggle the user taught it with a click, and clicks
// them like you would (real mouse clicks if the site ignores script clicks).
// Progress and the result live in an on-page panel: closing the popup loses
// nothing.
(() => {
  // Already injected in this page: keep it, unless the extension was updated
  // since (an open tab would otherwise go on running the old version).
  const VERSION = (() => { try { return chrome.runtime.getManifest().version; } catch (_) { return "?"; } })();
  if (window.__betTracker && window.__betTracker.version === VERSION) return;
  if (window.__betTracker && window.__betTracker.dispose) { try { window.__betTracker.dispose(); } catch (_) {} }
  document.querySelectorAll("[data-bt-panel]").forEach((el) => el.remove());   // an older version's panel

  const LOAD_MORE = /^\s*(mostrar|ver|cargar)\s+m[aá]s(\s+apuestas)?\s*$|^\s*(load|show)\s+more\s*$/i;
  const CLOSED = new RegExp(
    "^\\s*((mostrar|ver)\\s+(m[aá]s\\s+)?(la\\s+)?(informaci[oó]n|detalles?|info)(\\s+de\\s+(la\\s+)?(selecci[oó]n|apuesta))?" +
    "|detalles?(\\s+de\\s+(la\\s+)?apuesta)?|m[aá]s\\s+informaci[oó]n" +
    "|show\\s+(selection\\s+)?(details|info(rmation)?)|details)\\s*$", "i");
  const OPENED = /^\s*(ocultar|hide|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci[oó]n|detalles?|info|selecci[oó]n)/i;
  const TOGGLE_WORDS = /(mostrar|ocultar|ver|hide|show|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci|detall|info|selecci)/i;
  // Text as a person reads it: accents composed ("ó" may come as o + ´),
  // icon glyphs and invisible characters dropped, spaces collapsed.
  const plain = (s) => (s || "").normalize("NFC")
    .replace(/[\u200B-\u200D\u2060\uFEFF\uE000-\uF8FF]/g, "")
    .replace(/[^\p{L}\p{N}\s.,:;()\-+/@%€'"¿?¡!]/gu, " ")
    .replace(/\s+/g, " ").trim();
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
  // In a frame (Speedybet's history comes from Paf's own sportsbook, on a Paf address):
  // the casa is the page you are on, the top one, not the frame's.
  const topHost = (() => {
    try { const a = location.ancestorOrigins; if (a && a.length) return new URL(a[a.length - 1]).hostname.replace(/^www\./, ""); } catch (e) { /* none */ }
    try { return window.top.location.hostname.replace(/^www\./, ""); } catch (e) { return ""; }
  })();
  const BOOK = (BOOKS.find(([re]) => re.test(topHost)) || BOOKS.find(([re]) => re.test(host)) || [])[1]
    || (/^[\d.]+$|^localhost$|^\[/.test(host) ? ""                 // a test page, not a bookmaker
      : (host.split(".").slice(-2, -1)[0] || host).replace(/^./, (c) => c.toUpperCase()));
  // Personal data the tracker doesn't need (PokerStars prints the account
  // number in each ticket) is left out of what is copied.
  const private_ = (text) => String(text).replace(/^[ \t]*N[úu]mero de cuenta[ \t]+\S+[ \t]*\r?\n?/gim, "");
  const withBook = (text) => BOOK ? "BETTRACKER_CASA: " + BOOK + "\n\n" + private_(text) : private_(text);
  // Casas whose bets are found their own way. Luckia: each bet is a card
  // (data-pin = its number) opened by tapping it, with no "ver detalles";
  // closed it shows neither the selection nor the odds ("Hándicap #X#").
  const SITE = /(^|\.)luckia\./.test(host) ? {
    cards: ".c-tickets-betscontainer-content-card[data-pin]",
    target: (card) => card.querySelector(".c-tickets-betscontainer-content-card__events-event, .c-tickets-betscontainer-content-card__events") || card,
    key: (card) => "pin:" + card.getAttribute("data-pin"),
    one: true,
  } : null;
  // Casas whose bet cards already show everything (Versus: "ta-BetView-<id>",
  // with selection, market, match, odds, stake, payout, status and date):
  // nothing to open, each card is read as it is. Its number, only in the
  // page's code, goes in as "ID de la apuesta" (the tracker keeps it as the
  // ticket, and "Copiar apuestas nuevas" knows it next time).
  const FLAT_SEL = '[data-testid^="ta-BetView-"]';
  const flatCards = () => [...document.querySelectorAll(FLAT_SEL)].filter((c) => c.getClientRects().length > 0);
  function flatText(card) {
    const id = (card.getAttribute("data-testid") || "").replace(/^ta-BetView-/, "");
    const lines = (card.innerText || "").split("\n").map((l) => l.trim())
      .filter((l) => l && !/^(compartir|share|reutilizar.*|repetir apuesta)$/i.test(l));
    return lines.join("\n") + (/^\d+$/.test(id) ? "\nID de la apuesta: " + id : "");
  }
  // Debug log of the last run: what was clicked, what opened, what loaded.
  // Copied with "🩺 Copiar informe" so a failure can be fixed in one go.
  let runLog = [], runT0 = Date.now();
  const logLine = (text) => { runLog.push(((Date.now() - runT0) / 1000).toFixed(1) + "s " + text); if (runLog.length > 400) runLog.splice(0, 100); };
  const state = { stop: false };
  // «📥 Leer apuestas» (leer.js): a reading started by the extension itself.
  // It goes as «Copiar apuestas nuevas», but what it read is handed back
  // (no Copiar button) and only remembered once the tracker has it (commit).
  let auto = null, autoLast = null, flags = {};
  let curMode = "";                                    // the copier used last on this page

  // ── on-page panel (shadow DOM: the site's CSS can't touch it, and its text
  //    never ends up in the collected history) ─────────────────────────────
  const panelHost = document.createElement("div");
  // Top right: the OddsHub card (bottom right) and the balance box (bottom
  // left) of this same extension stay visible.
  panelHost.setAttribute("data-bt-panel", "1");
  panelHost.style.cssText = "position:fixed;right:16px;top:16px;z-index:2147483647";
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
  // Any element whose own text matches, whatever its tag: Betfair writes
  // "Mostrar información de selección" in an <h3> inside a div[role=button]
  // (a fixed list of tags missed it, and nothing was ever found by text).
  const SKIP_TAGS = /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|HEAD|META|LINK|TITLE|OPTION)$/;
  function byText(pattern) {
    const hits = [];
    for (const el of document.body.getElementsByTagName("*")) {
      if (SKIP_TAGS.test(el.tagName) || el.namespaceURI !== "http://www.w3.org/1999/xhtml") continue;
      const raw = el.textContent;
      if (!raw || raw.length > 200 || !raw.trim()) continue;        // cheap check before innerText
      const text = plain(el.innerText);
      if (!text || text.length > 80 || !pattern.test(text) || !visible(el)) continue;
      if ([...el.children].some((c) => pattern.test(plain(c.innerText)))) continue;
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
    // a taught text control matches its closed text and, once learnt, its
    // open one ("Mostrar…" / "Ocultar…"), so open bets keep being counted
    const texts = [sig.text, sig.openText].filter(Boolean).map(plain);
    if (!sig.classes.length && texts.length) found = found.filter((el) => texts.includes(plain(el.innerText)));
    // blocks nested inside each other with the same text are one control:
    // keep the innermost (clicking all of them opened and shut the same bet)
    return found.filter((el) => !found.some((o) => o !== el && el.contains(o)));
  }
  const storageGet = (k) => new Promise((r) => chrome.storage.local.get(k, (v) => r(v[k])));
  const storageSet = (k, v) => new Promise((r) => chrome.storage.local.set({ [k]: v }, r));

  // ── "Copiar apuestas nuevas": the bets copied before, by their reference
  //    (Betfair "O/12345678/0001234", Winamax "6KTB7WAW / 2967746184", any
  //    "ID de la apuesta: …" / "Ref: …"), remembered per site when you copy.
  //    Lists are newest first: going down, the bets not copied yet are
  //    taken, those copied while pending are taken again once settled (the
  //    tracker updates them), and the walk ends after 5 copied ones in a row
  //    with no pending one left to find (15 at most). ────────────────────
  const ID_RES = [/\b[0-9A-Z]{8} ?\/ ?\d{9,}\b/g, /\b[A-Z]\/\d{6,}\/\d+\b/g,
    /(?:ID de (?:la )?apuesta|Ref(?:erencia)?)\s*[.:]\s*([A-Z0-9][A-Z0-9\/\-]{5,40})/gi];
  // not "open" ("US Open") nor "en juego" (live markets): words of a status only
  const PENDING_RE = /\b(pendientes?|abiert[ao]s?|en curso|sin resolver|pending|unsettled|en cours)\b/i;
  const MONEYISH = /\d+[.,]\d{2}\b|€/;
  function idsIn(text) {
    const out = [];
    for (const re of ID_RES) {
      re.lastIndex = 0;
      for (let m; (m = re.exec(text));) {
        const id = (m[1] || m[0]).replace(/\s+/g, "");
        if (!/\d/.test(id)) continue;                  // a word ("Referencia"), not a reference
        const index = m.index + (m[1] ? m[0].indexOf(m[1]) : 0);
        if (!out.some((o) => index < o.end && o.index < index + id.length + 2)) out.push({ id, index, end: m.index + m[0].length });
      }
    }
    return out.sort((a, b) => a.index - b.index);
  }
  // A bet card's key: its reference, or (none shown) its first lines.
  function cardKey(text) {
    const ids = idsIn(text);
    if (ids.length) return "id:" + ids[0].id;
    const lines = text.split("\n").map((l) => plain(l)).filter((l) => l && !PENDING_RE.test(l)
      && !/^(ganad|perdid|nul|anulad|reembols|cobrad|won|lost|void)/i.test(l));
    return "tx:" + lines.slice(0, 3).join(" | ").toLowerCase().slice(0, 140);
  }
  // A page of bets (no cards): one stretch of text per reference. The
  // reference opens each bet (Winamax's table) or closes it ("Ref: …" at the
  // bottom of a card, then the time it was placed).
  function segments(text) {
    const ids = idsIn(text);
    if (!ids.length) return [];
    const lineStart = (i) => text.lastIndexOf("\n", i - 1) + 1;
    const lineEnd = (i) => { const e = text.indexOf("\n", i); return e < 0 ? text.length : e; };
    // a table row starts with the reference and carries the amounts; "Ref: …"
    // alone on its line closes a card
    const refAtEnd = !MONEYISH.test(text.slice(lineStart(ids[0].index), lineEnd(ids[0].end)));
    const blockEnd = (i) => {                          // the Ref line, and the placing time under it
      let e = lineEnd(i);
      const next = text.slice(e + 1, lineEnd(e + 1));
      if (/\b\d{1,2}:\d{2}\b/.test(next) && !MONEYISH.test(next) && next.length < 60) e = lineEnd(e + 1);
      return e;
    };
    return ids.map((x, k) => {
      const start = refAtEnd ? (k ? Math.min(text.length, blockEnd(ids[k - 1].end) + 1) : 0) : lineStart(x.index);
      const end = refAtEnd ? blockEnd(x.end) : (k + 1 < ids.length ? lineStart(ids[k + 1].index) : text.length);
      return { key: "id:" + x.id, start, end, settled: !PENDING_RE.test(text.slice(start, end)) };
    });
  }
  const markKey = "copied:" + host;
  // With «Leer apuestas», the tickets the tracker already has count as
  // copied too (a new browser, or a copy pasted by hand, still knows where to stop).
  const loadMark = async () => {
    const m = (await storageGet(markKey)) || null;
    if (!auto || !auto.server || !auto.server.length) return m;
    return Object.assign({ keys: {}, order: [], pend: {}, ts: 0 }, m || {}, { server: auto.server });
  };
  // A reference's parts, as the tracker compares them ('O/14203801/0000123' ->
  // 14203801, 0000123). A part in several of the tracker's tickets (Betfair's
  // account number) says nothing about which bet it is: left out.
  const partsOf = (t) => (String(t || "").toUpperCase().match(/[A-Z0-9]{5,}/g) || []);
  function serverIndex(list) {
    const n = new Map();
    const rows = list.map((x) => ({ parts: [...new Set(partsOf(x.id))], v: x.pending ? 0 : 1 }));
    for (const r of rows) for (const p of r.parts) n.set(p, (n.get(p) || 0) + 1);
    const shared = new Set([...n].filter(([, c]) => c >= 2).map(([p]) => p));
    for (const r of rows) r.parts = r.parts.filter((p) => !shared.has(p));
    return { rows: rows.filter((r) => r.parts.length), shared };
  }
  function serverFind(idx, id) {
    const a = [...new Set(partsOf(id))].filter((p) => !idx.shared.has(p));
    if (!a.length) return null;
    return idx.rows.find((r) => r.parts.every((p) => a.includes(p)) || a.every((p) => r.parts.includes(p))) || null;
  }
  const PEND_DAYS = 30;                                 // a pending bet looked for this long, at most
  function walker(known) {
    const pend = (known && known.pend) || {};
    const waiting = new Set(Object.keys(pend).filter((k) => Date.now() - pend[k] < PEND_DAYS * 864e5));
    const idx = known && known.server ? serverIndex(known.server) : null;
    let run = 0;
    return (key, settled) => {                          // -> "take" | "skip" | "stop"
      let k = known ? known.keys[key] : undefined;
      if (idx && key.startsWith("id:")) { const s = serverFind(idx, key.slice(3)); if (s) k = s.v; }
      if (k === undefined) { run = 0; return "take"; }
      waiting.delete(key);
      if (k === 0) return settled ? "take" : "skip";    // pending last time
      run++;
      return (run >= 5 && !waiting.size) || run >= 15 ? "stop" : "skip";
    };
  }
  async function saveMark(entries) {
    if (!entries || !entries.length) return;
    const m = (await loadMark()) || { keys: {}, order: [] };
    m.pend = m.pend || {};
    for (const e of entries) {
      if (!(e.key in m.keys)) m.order.push(e.key);
      m.keys[e.key] = e.settled ? 1 : 0;
      if (e.settled) delete m.pend[e.key];
      else m.pend[e.key] = m.pend[e.key] || Date.now();
    }
    while (m.order.length > 1000) { const k = m.order.shift(); delete m.keys[k]; delete m.pend[k]; }
    m.ts = Date.now();
    m.last = entries.length;
    await storageSet(markKey, m);
    // this page is where this casa's bets are read: «Leer apuestas» comes back here
    try { await chrome.runtime.sendMessage({ type: "histDone", mode: curMode, book: BOOK }); } catch (_) {}
  }
  const markWhen = (m) => m && m.ts ? new Date(m.ts).toLocaleString("es-ES", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "";

  // ── each bet: its block and a key from its own text before the toggle
  //    (status, odds, selection, stake), which doesn't change when it opens ─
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
    let n = t;
    for (let up = 0; up < 10 && n.parentElement && n.parentElement !== document.body; up++) {
      n = n.parentElement;
      if ((n.innerText || "").length > 6000) break;
      if (/@\s*\d|\d+[.,]\d{2}\s*€/.test(textBefore(n, t))) return n;
    }
    return t.parentElement || t;
  }
  function headOf(card, toggle) {
    let text = textBefore(card, toggle);
    if (!text.trim()) {
      const all = card.innerText || "";
      const cut = plain(all).search(TOGGLE_WORDS) >= 0 ? all.normalize("NFC").search(TOGGLE_WORDS) : -1;
      text = cut > 0 ? all.slice(0, cut) : all;
    }
    return text.replace(/\s+/g, " ").trim().slice(0, 160);
  }
  const isOpen = (el, sig, card, closedLen) => el.isConnected && (el.getAttribute("aria-expanded") === "true"
    || OPENED.test(plain(el.innerText))
    || (!!sig && !!sig.openText && plain(el.innerText) === plain(sig.openText))
    || (!!sig && closedLen > 0 && (card.innerText || "").length > closedLen + 20));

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

  // Every bet on the page, top to bottom: { el, card, key, open }.
  function scan(sig, lens) {
    if (SITE && document.querySelector(SITE.cards)) {
      return [...document.querySelectorAll(SITE.cards)].filter((card) => card.getClientRects().length > 0)
        .map((card) => ({ el: SITE.target(card), card, key: SITE.key(card), open: false }));
    }
    let els = byText(CLOSED).concat(byText(OPENED));
    if (!els.length && sig) els = bySignature(sig);
    els = [...new Set(els)].sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
    const seen = {};
    return els.map((el) => {
      const { card, head: h } = cardAndHead(el);
      seen[h] = (seen[h] || 0) + 1;
      const key = h + "#" + seen[h];                   // two identical bets: #1 and #2
      return { el, card, key, open: isOpen(el, sig, card, (lens && lens.get(key)) || 0) };
    });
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
  // A real mouse click through the browser's debugger (background page),
  // only once the target itself is under the pointer.
  // Room below the last bet so the last ones can also scroll up clear of a
  // bet-slip bar or our panel. Added only when a click is blocked: on pages
  // that load more bets on reaching the bottom it would stop that.
  let rooms = [];
  function addRooms(el) {
    if (rooms.length) return;
    const where = [document.body];
    const inner = boxes().find((sc) => sc !== document.scrollingElement && sc.contains(el));
    if (inner) where.push(inner);                      // the list scrolls inside its own box
    for (const w of where) {
      const room = document.createElement("div");
      room.style.cssText = "height:75vh;pointer-events:none";
      room.setAttribute("aria-hidden", "true");
      w.appendChild(room);
      rooms.push(room);
    }
  }
  function clearRooms() { rooms.forEach((r) => r.remove()); rooms = []; }

  // Where to put the toggle on each attempt: centre, then high (below a
  // sticky header), then low — whatever covers it (a bet slip bar at the
  // bottom, a header at the top) is somewhere else.
  const SPOTS = [0.5, 0.25, 0.7, 0.15];
  async function trustedClick(t) {
    for (let attempt = 0; attempt < SPOTS.length; attempt++) {
      if (!t.isConnected) return false;
      if (attempt || !inView(t)) {
        if (attempt) addRooms(t);
        const r0 = t.getBoundingClientRect();
        window.scrollBy({ top: r0.top + r0.height / 2 - innerHeight * SPOTS[attempt], behavior: "instant" });
        for (const sc of boxes()) {                      // lists that scroll inside a box
          if (sc === document.scrollingElement || !sc.contains(t)) continue;
          const b = sc.getBoundingClientRect(), r1 = t.getBoundingClientRect();
          sc.scrollBy({ top: r1.top - (b.top + b.height * SPOTS[attempt]), behavior: "instant" });
        }
      }
      await settle(t);
      const r = t.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      let hit = document.elementFromPoint(x, y);
      const ours = hit === panelHost;
      if (ours) {                                        // our own panel is in the way: hide it for the click
        panelHost.style.visibility = "hidden";
        hit = document.elementFromPoint(x, y);
      }
      try {
        if (hit && (hit === t || t.contains(hit) || hit.contains(t))) {
          const res = await chrome.runtime.sendMessage({ trustedClick: { x, y } });
          if (!res || !res.ok) throw new Error((res && res.error) || "sin respuesta");
          return true;
        }
      } finally {
        if (ours) panelHost.style.visibility = "";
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

  // Sites where only one bet opens at a time (Luckia, PokerStars): opening
  // one closes the last, or its details come up in a window over the page
  // that must be closed first. There each bet is opened, its text copied at
  // once, and closed again before the next.
  const DIALOG_SEL = '[role="dialog"],[aria-modal="true"],dialog[open],[class*="modal" i],[class*="dialog" i],' +
    '[class*="drawer" i],[class*="popup" i],[class*="overlay" i],[class*="sheet" i],[class*="detail" i]';
  const shown = (el) => { const r = el.getBoundingClientRect(); return r.width > 120 && r.height > 80 && getComputedStyle(el).visibility !== "hidden"; };
  function dialogs() {
    return [...document.querySelectorAll(DIALOG_SEL)].filter((el) => el !== panelHost && !panelHost.contains(el) && shown(el));
  }
  // a window that came up (or changed) since `before`, with a bet in it
  function newDialog(before, card) {
    const fresh = dialogs().filter((d) => !d.contains(card) && !card.contains(d)
      && (!before.has(d) || before.get(d) !== (d.innerText || "").length));
    const withBet = fresh.filter((d) => MONEYISH.test(d.innerText || "") && (d.innerText || "").length < 8000);
    return withBet.sort((a, b) => (b.innerText || "").length - (a.innerText || "").length)[0] || null;
  }
  const dialogSnapshot = () => new Map(dialogs().map((d) => [d, (d.innerText || "").length]));
  const CLOSE_RE = /^\s*(×|✕|✖|x|cerrar|close|volver|atr[aá]s|back|ok|aceptar)\s*$/i;
  function closeButton(d) {
    const els = [...d.querySelectorAll('button,[role="button"],a,span,i,svg')];
    return els.find((el) => /cerrar|close|volver|back/i.test(el.getAttribute("aria-label") || el.getAttribute("title") || ""))
      || els.find((el) => CLOSE_RE.test(el.innerText || el.textContent || ""))
      || els.find((el) => /close|cerrar|dismiss/i.test(String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className)));
  }
  async function closeDialog(d, trusted) {
    for (let k = 0; k < 2 && d.isConnected && shown(d); k++) {
      const b = closeButton(d);
      if (b && k === 0) { if (trusted) await trustedClick(b); else synthClick(b); }
      else {
        for (const t of [document.activeElement || document.body, d, document]) {
          t.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
        }
      }
      for (let w = 0; w < 15 && d.isConnected && shown(d); w++) await sleep(100);
    }
    return !(d.isConnected && shown(d));
  }

  async function harvest(sig, start, count, t0, known = null) {
    let last = start + count - 1;
    const mode = await storageGet("click2:" + host);           // what worked here last time
    const res = { done: 0, opened: 0, trusted: mode === "trusted", error: "", decide: new Map() };
    const walk = known ? walker(known) : null;
    let walkAt = start - 1;
    runLog = []; runT0 = Date.now();
    logLine("inicio: nº " + start + "–" + last + " · clics guardados: " + (mode || "ninguno") + " · botón enseñado: " + (sig ? sig.tag + "." + sig.classes.join(".") : "no"));
    const tried = new Map();            // key -> tries
    const lens = new Map();             // key -> card text length while closed (taught toggles)
    const got = new Map();              // key -> its text, copied while it was open (one-at-a-time sites)
    let one = !!(SITE && SITE.one) || (await storageGet("one:" + host)) === true;
    if (one) logLine("esta web abre las apuestas de una en una: copio cada una al abrirla");
    let probes = 0, idle = 0, lastLen = document.body.innerText.length, stuck = 0, mostItems = 0;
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
        if (walk && res.stopAt == null) {
          // opened from the top down: each bet, once open, is new, updated or copied already
          for (; walkAt < Math.min(items.length, last); walkAt++) {
            const it = items[walkAt];
            if (!it.open && !got.has(it.key) && (tried.get(it.key) || 0) < 2) break;
            const t = got.get(it.key) || it.card.innerText || "";
            const d = walk(cardKey(t), !PENDING_RE.test(t));
            res.decide.set(it.key, d);
            if (d === "stop") {
              res.stopAt = walkAt + 1;
              last = walkAt;
              logLine("nº " + (walkAt + 1) + ": ya copiadas las de aquí abajo");
              break;
            }
          }
        }
        const range = items.slice(start - 1, last);
        const batch = range.filter((it) => !it.open && !got.has(it.key) && (tried.get(it.key) || 0) < 2).slice(0, one ? 1 : BATCH);
        res.opened = range.filter((it) => it.open || got.has(it.key)).length;
        if (one) {
          // the open one (if the site leaves it open): copied now
          for (const it of range) if (it.open && !got.has(it.key)) got.set(it.key, it.card.innerText || "");
        }
        if (one && batch.length) {
          const it = batch[0], n = items.indexOf(it) + 1;
          msg("Copiando nº " + n + " (una a una) · " + res.opened + " de " + (known ? "las nuevas" : count) + " copiadas");
          tried.set(it.key, (tried.get(it.key) || 0) + 1);
          lens.set(it.key, (it.card.innerText || "").length);
          const before = dialogSnapshot();
          if (res.trusted) await trustedClick(it.el); else synthClick(it.el);
          // open in place (the card grows) or in a window over the page
          let dlg = null, cur = it, view = false;
          const listBefore = pageText();
          const deadline = Date.now() + (res.trusted ? 5000 : 3000);
          while (Date.now() < deadline && !state.stop) {
            await sleep(120);
            if (!cur.el.isConnected) cur = scan(sig, lens).find((x) => x.key === it.key) || cur;
            if (!cur.card.isConnected && !scan(sig, lens).length && pageText() !== listBefore) {
              await sleep(600);                          // the list gave way to this bet's own view
              view = true;
              break;
            }
            if (cur.el.isConnected && isOpen(cur.el, sig, cur.card, lens.get(it.key) || 0)
                && (cur.card.innerText || "").length > (lens.get(it.key) || 0) + 20) break;
            dlg = newDialog(before, cur.card);
            if (dlg) { await sleep(400); break; }        // its details may still be loading
          }
          if (view) {
            got.set(it.key, (it.card.innerText || "").trim() + "\n" + pageText());
            const back = closeButton(document.body);
            if (back) { if (res.trusted) await trustedClick(back); else synthClick(back); }
            else document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
            let ok = false;
            for (let w = 0; w < 50 && !(ok = scan(sig, lens).length > 0); w++) await sleep(100);
            logLine("nº " + n + ": detalles en una vista propia" + (ok ? ", vuelta a la lista" : ", NO vuelvo a la lista"));
            if (!ok) { res.error = "no sé volver a la lista desde la apuesta nº " + n + " (pásale el HTML a Claude)"; break; }
          } else if (dlg) {
            got.set(it.key, SITE ? (dlg.innerText || "").trim()
              : (cur.card.innerText || "").trim() + "\n" + (dlg.innerText || "").trim());
            const closed = await closeDialog(dlg, res.trusted);
            logLine("nº " + n + ": detalles en una ventana (" + (dlg.innerText || "").length + " car.)" + (closed ? ", cerrada" : ", NO se cierra"));
            if (!closed) { res.error = "no sé cerrar la ventana de la apuesta nº " + n; break; }
          } else if (cur.el.isConnected && (cur.card.innerText || "").length > (lens.get(it.key) || 0) + 20) {
            got.set(it.key, cur.card.innerText || "");
            if (isOpen(cur.el, sig, cur.card, lens.get(it.key) || 0)) {     // closed again before the next
              if (res.trusted) await trustedClick(cur.el); else synthClick(cur.el);
              for (let w = 0; w < 12 && isOpen(cur.el, sig, cur.card, lens.get(it.key) || 0); w++) await sleep(100);
            }
            logLine("nº " + n + ": abierta en su sitio, copiada y cerrada");
          } else {
            logLine("nº " + n + ": no se abre" + (res.trusted ? "" : " (clic simulado)"));
            if (!res.trusted && ++probes >= 2 && !got.size) {
              res.trusted = true;
              tried.clear();
              logLine("los clics simulados no abren nada: paso a clics reales");
              msg("Esta web no hace caso a los clics simulados: paso a clics reales (Brave avisará de la depuración)…");
            }
          }
          if (got.has(it.key) && !mode) storageSet("click2:" + host, res.trusted ? "trusted" : "script");
          continue;
        }
        if (batch.length) {
          const before = dialogSnapshot();
          const n = items.indexOf(batch[0]) + 1;
          msg("Abriendo nº " + n + "–" + (n + batch.length - 1) + " · " + res.opened + " de " + (known ? "las nuevas" : count) + " abiertas");
          for (const it of batch) {
            tried.set(it.key, (tried.get(it.key) || 0) + 1);
            lens.set(it.key, (it.card.innerText || "").length);
          }
          let clicked = [];
          for (const it of batch.slice().reverse()) {
            if (state.stop) break;
            if (res.trusted) { if (await trustedClick(it.el)) clicked.push(it); }
            else { synthClick(it.el); clicked.push(it); }    // no scrolling for script clicks
          }
          const ok = clicked.length ? await waitOpen(clicked, res.trusted ? 4000 : 1500) : 0;
          const dlg = clicked.length ? newDialog(before, clicked[0].card) : null;
          const stillOpen = clicked.filter((it) => it.el.isConnected && isOpen(it.el, sig, it.card, lens.get(it.key) || 0)).length;
          if (dlg || (clicked.length >= 2 && ok >= 1 && stillOpen <= 1)) {
            if (dlg) await closeDialog(dlg, res.trusted);
            one = true;
            if (dlg) storageSet("one:" + host, true);   // a window: always so here (one closing the other is checked each run)
            tried.clear();
            logLine("solo se abre una a la vez (" + (dlg ? "en una ventana" : "abrir una cierra la otra") + "): paso a una a una");
            msg("Esta web abre las apuestas de una en una: las copio así (va más despacio)…");
            if (ok && !mode) storageSet("click2:" + host, res.trusted ? "trusted" : "script");
            continue;
          }
          if (ok && sig && !sig.classes.length && sig.text && !sig.openText) {
            // what the taught control says once its bet is open
            for (const it of clicked) {
              const t = it.el.isConnected ? plain(it.el.innerText) : "";
              if (t && t.length <= 80 && t !== plain(sig.text)) {
                sig.openText = t;
                await storageSet("sig:" + host, sig);
                logLine("aprendido el texto de una apuesta abierta: «" + t + "»");
                break;
              }
            }
          }
          logLine("lote nº " + n + "–" + (n + batch.length - 1) + ": " + (res.trusted ? "clics reales" : "clics simulados")
            + " · pulsadas " + clicked.length + "/" + batch.length + " · abiertas tras esperar " + ok
            + " · en la página " + items.length + " · abiertas en el rango " + res.opened);
          if (ok && !mode) storageSet("click2:" + host, res.trusted ? "trusted" : "script");
          if (!ok && !res.trusted && ++probes >= 2 && !range.some((it) => it.open)) {
            res.trusted = true;                        // the site ignores script clicks
            tried.clear();
            logLine("los clics simulados no abren nada: paso a clics reales");
            msg("Esta web no hace caso a los clics simulados: paso a clics reales (Brave avisará de la depuración)…");
          }
          continue;
        }
        if (items.length >= last) { logLine("rango completo en la página (" + items.length + ")"); break; }
        // not enough bets on the page yet: load more
        const more = byText(LOAD_MORE);
        for (const b of more) b.click();
        // up a little and back to the bottom: lists that load on reaching the
        // end only notice when the end comes into view again
        for (const sc of scrollables()) { sc.scrollTop = Math.max(0, sc.scrollHeight - sc.clientHeight - 400); }
        await sleep(120);
        for (const sc of scrollables()) sc.scrollTop = sc.scrollHeight;
        await sleep(more.length ? 1200 : 800);
        const len = document.body.innerText.length;
        idle = len === lastLen && !more.length ? idle + 1 : 0;
        logLine("cargar más: botones «más» " + more.length + " · apuestas vistas " + items.length + " · texto " + lastLen + "→" + len + " · sin cambios " + idle);
        lastLen = len;
        if (idle >= 7) { logLine("la lista no da más"); res.end = true; break; }  // the list has no more bets
        // the page grows but the bets read don't: stop rather than scroll forever
        stuck = items.length > mostItems ? 0 : stuck + 1;
        mostItems = Math.max(mostItems, items.length);
        if (stuck >= 6) {
          res.error = "la página carga más pero sigo leyendo " + items.length + " apuestas";
          logLine("PARO: " + res.error);
          break;
        }
        msg("Cargando más apuestas… (hay " + items.length + ", necesito hasta la nº " + last + ")");
      }
    } catch (e) {
      res.error = String(e.message || e);
      logLine("ERROR: " + res.error);
    }
    if (state.stop) logLine("parado por el usuario");
    if (Date.now() - t0 >= MAX_MS) logLine("tiempo máximo agotado");
    clearRooms();
    if (res.trusted) { try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {} }
    for (let k = 0, prev = -1; k < 20; k++) {                // let the last details finish loading
      const len = document.body.innerText.length;
      if (len === prev) break;
      prev = len;
      await sleep(150);
    }
    let range = last >= start ? scan(sig, lens).slice(start - 1, last) : [];
    if (walk) {
      res.skipped = range.filter((it) => res.decide.get(it.key) === "skip").length;
      range = range.filter((it) => res.decide.get(it.key) !== "skip");
    }
    res.done = range.length;
    res.opened = range.filter((it) => it.open || got.has(it.key)).length;
    const texts = [], seenTexts = new Set();
    res.entries = [];
    for (const it of range) {
      const now = it.card.innerText || "", kept = got.get(it.key) || "";
      const t = ((SITE && kept) || kept.length > now.length ? kept : now).replace(/\n{3,}/g, "\n\n").trim();   // Luckia: its window, the whole ticket
      res.entries.push({ key: cardKey(t), settled: !PENDING_RE.test(t) });
      // the same card drawn several times (Betfair repeats its toggle): once.
      // Identical cards WITHOUT a reference may be twin bets: kept.
      if (/ID de (la )?apuesta|\bRef(erencia)?\.?:/i.test(t) && seenTexts.has(t)) continue;
      seenTexts.add(t);
      texts.push(t);
    }
    res.unique = texts.length;
    // a line between two bets: the tracker cuts a long history only there (never inside a ticket)
    res.text = withBook(texts.join("\n\nBETTRACKER_APUESTA\n\n"));
    logLine("fin: " + res.done + " en el rango · abiertas " + res.opened + " · distintas en el texto " + res.unique + " · " + res.text.length + " caracteres");
    return res;
  }

  // Everything needed to fix a failure on a page I can't open: the run log
  // and how the page is read (tags, classes, sizes; no amounts or names).
  function report(sig) {
    const ids = (t) => (t.match(/ID de (la )?apuesta|\bRef(erencia)?\.?:/gi) || []).length;
    const path = (el) => { const out = []; for (let n = el, k = 0; n && n !== document.body && k < 7; n = n.parentElement, k++)
      out.push(n.tagName.toLowerCase() + (n.classList.length ? "." + [...n.classList].slice(0, 2).join(".") : "")); return out.join(" < "); };
    let items = [];
    try { items = scan(sig, new Map()); } catch (e) { items = []; }
    const closed = byText(CLOSED), opened = byText(OPENED), taught = sig ? bySignature(sig) : [];
    const lines = [
      "BetTracker informe · v" + chrome.runtime.getManifest().version + " · " + host + location.pathname + " · " + new Date().toISOString(),
      "panel: " + (panelHost.shadowRoot.getElementById("msg") || {}).textContent,
      "botones de texto: " + closed.length + " cerrados + " + opened.length + " abiertos · botón enseñado: "
        + (sig ? sig.tag + "." + sig.classes.join(".") + " (" + taught.length + " en la página)" : "no"),
      "apuestas leídas: " + items.length + " · abiertas: " + items.filter((it) => it.open).length
        + " · tarjetas distintas: " + new Set(items.map((it) => it.card)).size
        + " · IDs en la página: " + ids(document.body.innerText) + " · texto: " + document.body.innerText.length + " car.",
    ];
    const picks = [...new Set([0, 1, 2, items.length - 2, items.length - 1])].filter((i) => i >= 0 && i < items.length);
    for (const i of picks) {
      const it = items[i], t = it.card.innerText || "";
      lines.push("nº " + (i + 1) + " botón «" + (it.el.innerText || "").trim().slice(0, 40).replace(/\d/g, "9") + "»: " + path(it.el));
      lines.push("   tarjeta: " + path(it.card) + " · " + t.length + " car. · IDs " + ids(t) + " · abierta " + it.open);
    }
    const codes = (t) => [...(t || "")].map((c) => c.charCodeAt(0) > 126 || c.charCodeAt(0) < 32 ? "U+" + c.charCodeAt(0).toString(16).padStart(4, "0") : c).join("");
    if (sig && sig.text) lines.push("texto enseñado: " + codes(sig.text) + (sig.openText ? " · abierta: " + codes(sig.openText) : " · abierta: (sin aprender)"));
    if (items[0]) lines.push("texto del nº 1: " + codes((items[0].el.innerText || "").slice(0, 60)));
    lines.push("— registro —");
    return lines.concat(runLog.length ? runLog : ["(sin ejecución todavía)"]).join("\n");
  }
  // Copy to the clipboard; inside a frame (Luckia's history) the page may not
  // allow it, then the old way, with a hidden text box.
  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); return; } catch (_) { /* below */ }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (!ok) throw new Error("copy");
  }
  const reportButton = (sig) => ["🩺 Copiar informe", async () => {
    const text = report(sig);
    try { await copyText(text); msg("🩺 Informe copiado: pégalo en el chat con Claude."); }
    catch (_) {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
      a.download = "bettracker_informe.txt";
      a.click();
      msg("🩺 No pude copiarlo: lo he descargado como bettracker_informe.txt. Mándamelo.");
    }
  }];

  // The reading handed to leer.js: complete = it got down to bets read
  // before (or to the end of the list), so nothing new is left below.
  function autoDone(res) {
    const a = auto;
    auto = null;
    if (!a) return;
    autoLast = res.entries || [];
    msg(res.n ? "📥 Leídas " + res.n + ": las mando al tracker…" : "📥 Nada nuevo aquí.");
    buttons([]);
    a.resolve(Object.assign({}, res, { entries: undefined, keys: autoLast.length }));
  }
  function finish(r, start, stopped, known) {
    window.__betTracker.lastText = r.text;
    if (auto) {
      autoDone({ text: r.done ? r.text : "", n: r.done, opened: r.opened, unique: r.unique, stopped,
        reached: r.stopAt != null, ended: !!r.end, first: known === null, error: r.error || "",
        none: !r.done && r.stopAt == null && !r.skipped, skipped: r.skipped || 0, entries: r.entries });
      return;
    }
    const end = start + r.done - 1;
    if (known !== undefined && !r.done && !stopped) {
      msg(known && (r.stopAt || r.skipped) ? "✅ No hay apuestas nuevas ni resueltas desde tu última copia (" + markWhen(known) + ")."
                   : "No encuentro apuestas que abrir.");
      buttons([reportButton(r.sig), ["Cerrar", closePanel]]);
      return;
    }
    const newOnly = known === null ? " Era la primera copia en esta web: he copiado las " + r.done + " más recientes y desde ahora me acuerdo."
        + " Si había más sin copiar debajo, cópialas una vez con «Empezar» (Desde la nº " + (end + 1) + ")."
      : !known ? "" : " Nuevas o resueltas desde tu última copia (" + markWhen(known) + ")"
      + (r.skipped ? "; me salto " + r.skipped + " que ya tenías" : "") + "."
      + (r.stopAt ? "" : " ⚠️ No he llegado a las que ya copiaste: puede haber más abajo.");
    const warn = r.opened < r.done ? " ⚠️ " + (r.done - r.opened) + " sin abrir" + (r.error ? " (" + r.error + ")" : "") + "."
      : r.error ? " ⚠️ Paré: " + r.error + "." : "";
    const uniq = r.unique != null && r.unique < r.done ? " (" + r.unique + " apuestas distintas: la casa repite tarjetas)" : "";
    msg((stopped ? "Parado. " : r.opened ? "✅ Listo. " : "⚠️ ")
        + (!r.done ? "No hay apuestas en ese rango."
           : known ? r.done + " apuesta" + (r.done === 1 ? "" : "s") + ", " + r.opened + " abierta" + (r.opened === 1 ? "" : "s") + uniq + "."
           : "Apuestas nº " + start + " a " + end + ": " + r.opened + " de " + r.done + " abiertas" + uniq + ".")
        + newOnly + warn + " Copia el texto y pégalo en el bot o en /web (o descárgalo y mándalo al bot). Si algo va mal: 🩺 Copiar informe.");
    buttons([
      ["Copiar", async () => {
        try { await copyText(r.text); await saveMark(r.entries); msg("✅ Copiado. Ya puedes pegarlo en el bot o en /web."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        saveMark(r.entries);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([r.text], { type: "text/plain;charset=utf-8" }));
        a.download = "apuestas_" + host.split(".")[0] + "_" + start + "-" + end + ".txt";
        a.click();
      }],
      reportButton(r.sig),
      ["Cerrar", closePanel],
    ]);
  }

  // ── paging: lists where everything is visible but split into pages
  //    (Winamax "apuestas finalizadas"): copy each page, go to the next ─────
  const NEXT_TEXT = /^\s*(siguiente|p[aá]gina\s+siguiente|next|next\s+page|suivante?|›|»|>|→|⟩|ver\s+m[aá]s|cargar\s+m[aá]s|mostrar\s+m[aá]s|m[aá]s\s+apuestas|load\s+more|show\s+more)\s*$/i;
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
  // Numbered pages ("1 2 3 4 5 … 7", Luckia): the row of numbers on one line;
  // the current one is marked (aria-current, an "active" class, or only its
  // colour, as Luckia's grey circle).
  function pageRow() {
    const els = [...document.querySelectorAll("button, a, li, span, div, [role=button]")]
      .filter((el) => /^\d{1,3}$/.test((el.innerText || "").trim()) && visible(el) && !(panelHost && panelHost.contains(el)));
    const leaves = els.filter((el) => !els.some((o) => o !== el && el.contains(o)));
    const rows = new Map();
    for (const el of leaves) {
      const r = el.getBoundingClientRect();
      if (r.width > 120 || r.height > 80) continue;
      const k = Math.round((r.top + r.height / 2) / 8);
      if (!rows.has(k)) rows.set(k, []);
      rows.get(k).push(el);
    }
    // the row of the most numbers, at least 2, going up from left to right
    let best = null;
    for (const row of rows.values()) {
      row.sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);
      const nums = row.map((el) => +(el.innerText || "").trim());
      if (row.length < 2 || nums.some((x, i) => i && x <= nums[i - 1])) continue;
      if (!best || row.length > best.length) best = row;
    }
    return best || [];
  }
  function looks(el) {
    const parts = [];
    for (let e = el, i = 0; e && i < 3; e = e.parentElement, i++) {
      const cs = getComputedStyle(e);
      parts.push(cs.backgroundColor, cs.color, cs.fontWeight, cs.borderColor, cs.opacity);
    }
    return parts.join("|");
  }
  function currentPage() {
    const cur = document.querySelector('[aria-current="page"], [aria-current="true"]');
    if (cur && /^\s*\d{1,4}\s*$/.test(cur.innerText || "")) return parseInt(cur.innerText, 10);
    for (const el of document.querySelectorAll("button, a, li, span")) {
      const t = (el.innerText || "").trim();
      const cls = typeof el.className === "string" ? el.className : "";
      if (/^\d{1,4}$/.test(t) && /(active|selected|current)/i.test(cls) && visible(el)) return +t;
    }
    const row = pageRow();
    if (row.length >= 2) {                         // the one that looks unlike the others
      const seen = new Map();
      for (const el of row) { const k = looks(el); seen.set(k, (seen.get(k) || []).concat(el)); }
      const odd = [...seen.values()].filter((g) => g.length === 1);
      if (odd.length === 1 && seen.size === 2 || (odd.length === 1 && row.length === 2)) return +(odd[0][0].innerText || "").trim();
    }
    return pageHint;
  }
  let pageHint = null;
  // on the last of the numbered pages ("… 7" and we are on 7)
  function lastNumbered() {
    const row = pageRow(), cur = currentPage();
    return !!(row.length && cur && cur >= +(row[row.length - 1].innerText || "").trim());
  }                             // the page we went to last, when the page doesn't say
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
      const el = pageRow().find((x) => (x.innerText || "").trim() === String(n + 1));
      if (el && !leavesPage(el)) { el.__btPage = n + 1; return clickable(el); }
      for (const x of document.querySelectorAll("button, a, [role=button], li")) {
        if ((x.innerText || "").trim() === String(n + 1) && visible(x) && !leavesPage(x)) { x.__btPage = n + 1; return clickable(x); }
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

  function finishPages(texts, stopped, reason, entries, extra = [], bets = false) {
    const text = withBook(texts.join("\n\n"));
    window.__betTracker.lastText = text;
    if (auto) {
      const f = flags;
      flags = {};
      autoDone({ text: texts.length ? text : "", n: entries.length || texts.length, opened: entries.length, stopped,
        reached: !!f.reached, ended: !!f.ended, first: !!f.first, error: f.error || "", none: !!f.none,
        reason, entries });
      return;
    }
    if (!texts.length) {
      const why = reason || "no hay nada que copiar";
      msg((stopped ? "Parado. " : "✅ ") + why.charAt(0).toUpperCase() + why.slice(1) + ".");
      buttons([...extra, ["Cerrar", closePanel]]);
      return;
    }
    msg((stopped ? "Parado. " : "✅ Listo. ") + (bets
          ? entries.length + " apuesta" + (entries.length === 1 ? "" : "s") + " copiada" + (entries.length === 1 ? "" : "s")
          : texts.length + " página" + (texts.length === 1 ? "" : "s") + " copiada" + (texts.length === 1 ? "" : "s")
            + (entries.length ? " · " + entries.length + " apuesta" + (entries.length === 1 ? "" : "s") : ""))
        + (reason ? " (" + reason + ")" : "") + ". "
        + "Pégalo en el bot o en /web, o descárgalo y mándalo al bot.");
    buttons([
      ["Copiar", async () => {
        try { await copyText(text); await saveMark(entries); msg("✅ Copiado. Ya puedes pegarlo en el bot o en /web."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        saveMark(entries);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
        a.download = "apuestas_" + host.split(".")[0] + "_" + (bets ? entries.length + "ap" : texts.length + "pag") + ".txt";
        a.click();
      }],
      ...extra,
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
    version: VERSION,
    dispose() { state.stop = true; clearBadges(); panelHost.remove(); },
    // ── «📥 Leer apuestas» (leer.js) ──
    info() { return { book: BOOK, host, top: topHost }; },
    // the bets this page shows, the way `mode` reads them (0: not loaded yet, or none)
    async probe(mode) {
      if (mode === "flat") return flatCards().length;
      if (mode === "pages") return segments(pageText()).length || ((listRoot().innerText || "").match(MONEY) || []).length;
      return scan(await storageGet("sig:" + host)).length;
    },
    // «Copiar apuestas nuevas» on its own: the new and newly settled bets,
    // down to those read before (here, or the tracker's `known` tickets)
    auto(mode, opts = {}) {
      if (auto) return Promise.resolve({ error: "ya estaba leyendo esta página" });
      return new Promise((resolve) => {
        auto = { resolve, server: Array.isArray(opts.known) ? opts.known : [] };
        autoLast = null;
        const fn = ["run", "pages", "openPages", "flat"].includes(mode) ? mode : "run";
        Promise.resolve(window.__betTracker[fn]({ newOnly: true, count: 30, pages: 5 }))
          .catch((e) => autoDone({ error: String((e && e.message) || e), entries: [] }));
      });
    },
    // the tracker has them: remembered as copied, so next time it stops there
    async commit() {
      const e = autoLast;
      autoLast = null;
      if (e && e.length) await saveMark(e);
      closePanel();
      return e ? e.length : 0;
    },
    async run(opts = {}) {
      curMode = "run";
      const known = opts.newOnly ? await loadMark() : undefined;
      // new ones: from the top until one already copied (the first time,
      // without a mark, the usual "Cuántas")
      const start = known !== undefined ? 1 : Math.max(1, parseInt(opts.start, 10) || 1);
      const count = known ? 300 : Math.max(1, parseInt(opts.count, 10) || 20);
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      if (known !== undefined) msg(known ? "Buscando las apuestas nuevas desde tu última copia (" + markWhen(known) + ")…"
                                         : "Primera copia en esta web: copio las " + count + " más recientes y me acuerdo de dónde llegué.");
      const sig = await storageGet("sig:" + host);
      const r = await harvest(sig, start, count, Date.now(), known || null);
      r.sig = sig;
      if (known !== undefined) { finish(r, start, state.stop, known); return; }
      if (!r.done && !state.stop) {
        msg("No encuentro apuestas que abrir. Si el botón de la casa es una flecha, abre la extensión y usa "
            + "«🎯 Enseñar el botón», luego vuelve a empezar.");
        buttons([reportButton(sig), ["Cerrar", closePanel]]);
        return;
      }
      finish(r, start, state.stop);
    },

    // "Copiar esta página": every bet on the page you are on, opened one by
    // one; you turn the page yourself and press it again.
    async page() {
      const sig = await storageGet("sig:" + host);
      const n = scan(sig).length;
      if (!n) {
        showPanel();
        msg("No encuentro apuestas en esta página. Espera a que cargue y vuelve a pulsar.");
        buttons([reportButton(sig), ["Cerrar", closePanel]]);
        return;
      }
      return window.__betTracker.run({ start: 1, count: n });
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

    // PokerStars: each page's bets opened one by one (they don't open
    // together), copied, and then on to the next page with its button.
    async openPages(opts = {}) {
      curMode = "openPages";
      flags = {};
      const known = opts.newOnly ? await loadMark() : undefined;
      const total = known ? 30 : Math.max(1, parseInt(opts.pages, 10) || 5);
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      const sig = await storageGet("sig:" + host);
      const t0 = Date.now();
      const texts = [], entries = [];
      let reason = "", done = 0, opened = 0, reached = false, lastSig = null, prev = null;
      for (let i = 1; i <= total && !state.stop; i++) {
        await waitChange("", 600);                                    // let the page finish rendering
        const list = scan(sig), n = list.length;
        if (!n) { if (i === 1) flags.none = true; else flags.ended = true; reason = i === 1 ? "no encuentro apuestas que abrir: usa «🎯 Enseñar el botón de desplegar»" : "la página " + i + " no tiene apuestas"; break; }
        // "Ver más" keeps the ones there and adds more below: only those are new
        const from = prev && list[0].key === prev.first && n > prev.n ? prev.n + 1 : 1;
        if (prev && from === 1 && list[0].key === prev.first) { flags.ended = true; reason = "no han salido más apuestas: era la última"; break; }
        prev = { first: list[0].key, n };
        msg("Página " + i + (known ? "" : " de " + total) + ": abriendo sus " + (n - from + 1) + " apuestas…");
        const r = await harvest(sig, from, n - from + 1, t0, known || null);
        lastSig = r.sig = sig;
        done += r.done; opened += r.opened;
        const body = (r.text || "").replace(/^BETTRACKER_CASA:.*\n\n/, "").trim();
        if (body) texts.push(body);
        entries.push(...(r.entries || []));
        if (r.error) { reason = r.error; break; }
        if (known && r.stopAt != null) { reached = flags.reached = true; reason = "hasta las que ya copiaste"; break; }
        if (i === total) { if (known) reason = "⚠️ no he llegado a ninguna que ya copiaras en " + total + " páginas"; break; }
        const before = pageText();
        const next = await findNext();
        if (!next || isDisabled(next)) {
          flags.ended = !!next || lastNumbered();
          reason = next || lastNumbered() ? "era la última página" : "no encuentro el botón de página siguiente: usa «🎯 Enseñar el botón «página siguiente»»";
          break;
        }
        if (next.__btPage) pageHint = next.__btPage;
        logLine("paso de página: pulso «" + ((next.innerText || next.getAttribute("aria-label") || "").trim().slice(0, 20)) + "»"
                + (next.__btPage ? " (la " + next.__btPage + ")" : ""));
        next.click();
        if (!(await waitChange(before, 5000))) {
          if (!(await realClick(next)) || !(await waitChange(before, 8000))) { reason = "la página no cambió al pasar: puede que fuera la última"; break; }
        }
        // the list may hide while the next page loads: wait for its bets, the
        // new ones (another first one, or more of them after "Ver más")
        let fresh = false;
        for (let w = 0; w < 60 && !state.stop; w++) {
          const l = scan(sig);
          if (l.length && (l[0].key !== prev.first || l.length > prev.n)) { fresh = true; break; }
          await sleep(200);
        }
        logLine(fresh ? "página nueva con " + scan(sig).length + " apuestas" : "tras pasar, siguen las mismas apuestas");
        window.scrollTo(0, 0);
      }
      try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {}
      if (opened < done) reason = (reason ? reason + "; " : "") + "⚠️ " + (done - opened) + " sin abrir";
      if (known === null && !reached) reason = (reason ? reason + "; " : "") + "primera copia en esta web: desde ahora me acuerdo de dónde llegué";
      flags.first = known === null;
      if (opened < done) flags.error = (done - opened) + " sin abrir";
      finishPages(texts, state.stop, reason, entries, [reportButton(lastSig)]);
    },

    // Versus: the cards of the list, read as they are (nothing to open).
    // Going down: if the list loads more as you scroll, it scrolls to them
    // (only scrolling, no clicks). New only: from the top until one already
    // copied, as on the other casas.
    async flat(opts = {}) {
      curMode = "flat";
      flags = {};
      const known = opts.newOnly ? await loadMark() : undefined;
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      runLog = []; runT0 = Date.now();
      if (!flatCards().length) {
        if (auto) { flags.none = true; finishPages([], false, "", []); return; }
        msg("No encuentro apuestas en esta página. Abre «Mis apuestas» (o «Historial de apuestas completo»), espera a que salgan y vuelve a pulsar.");
        buttons([reportButton(null), ["Cerrar", closePanel]]);
        return;
      }
      msg(known ? "Buscando las apuestas nuevas desde tu última copia (" + markWhen(known) + ")…" : "Copiando las apuestas de la lista…");
      const walk = known ? walker(known) : null;
      const texts = [], entries = [], seen = new Set();
      let reached = false, skipped = 0;
      for (let round = 0; round < 40 && !state.stop; round++) {
        const cards = flatCards();
        for (const card of cards) {
          const t = flatText(card), key = cardKey(t), settled = !PENDING_RE.test(t);
          if (seen.has(key)) continue;                 // the same card again (the list redrawn)
          seen.add(key);
          if (walk) {
            const d = walk(key, settled);
            if (d === "stop") { reached = true; break; }
            if (d === "skip") { skipped++; continue; }
          }
          texts.push(t);
          entries.push({ key, settled });
        }
        logLine("vuelta " + (round + 1) + ": " + cards.length + " tarjetas, " + texts.length + " copiadas");
        if (reached) break;
        // more below? down to the last card, and wait a moment for new ones
        const n = cards.length;
        cards[n - 1].scrollIntoView({ block: "end" });
        let more = false;
        for (let w = 0; w < 10 && !state.stop; w++) {
          await sleep(200);
          if (flatCards().length > n) { more = true; break; }
        }
        if (!more) { flags.ended = true; break; }
      }
      window.scrollTo(0, 0);
      let reason = known === null ? "primera copia en esta web: desde ahora me acuerdo de dónde llegué"
        : known && !texts.length ? "no hay apuestas nuevas ni resueltas desde tu última copia (" + markWhen(known) + ")" : "";
      if (skipped) reason = (reason ? reason + "; " : "") + "me salto " + skipped + " que ya tenías";
      if (known && texts.length && !reached) reason = (reason ? reason + "; " : "") + "⚠️ no he llegado a las que ya copiaste: si hay más antiguas, ábrelas en «Historial de apuestas completo»";
      flags.reached = reached;
      flags.first = known === null;
      finishPages(texts.length ? [texts.join("\n\n")] : [], state.stop, reason, entries, [reportButton(null)], true);
    },

    async pages(opts = {}) {
      curMode = "pages";
      flags = {};
      const known = opts.newOnly ? await loadMark() : undefined;
      const total = known ? 30 : Math.max(1, parseInt(opts.pages, 10) || 5);
      state.stop = false;
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      const texts = [], entries = [];
      const walk = known ? walker(known) : null;
      let reason = "", reached = false, skipped = 0;
      let before = pageText();
      for (let i = 1; i <= total && !state.stop; i++) {
        msg((known ? "Buscando las nuevas desde tu última copia (" + markWhen(known) + "): página " : "Copiando la página ") + i
            + (known ? "…" : " de " + total + "…"));
        await waitChange("", 600);                                    // let it finish rendering
        before = pageText();
        const segs = segments(before);
        if (walk && segs.length) {                                    // only the new and the newly settled
          const part = [];
          for (const x of segs) {
            const d = walk(x.key, x.settled);
            if (d === "stop") { reached = true; break; }
            if (d === "take") { part.push(before.slice(x.start, x.end).trim()); entries.push(x); }
            else skipped++;
          }
          if (part.length) texts.push(part.join("\n"));
          if (reached) {
            reason = (texts.length ? "hasta las que ya copiaste" : "no hay apuestas nuevas ni resueltas desde tu última copia")
              + (skipped ? "; me salto " + skipped + " que ya tenías" : "");
            break;
          }
        } else {
          texts.push(before);
          entries.push(...segs);
        }
        if (i === total) { if (known) reason = "⚠️ no he llegado a ninguna que ya copiaras en " + total + " páginas"; break; }
        const next = await findNext();
        if (!next || isDisabled(next)) {
          flags.ended = !!next || lastNumbered();
          reason = next || lastNumbered() ? "era la última" : "no encuentro el botón de página siguiente: usa «🎯 Enseñar el botón siguiente»";
          break;
        }
        if (next.__btPage) pageHint = next.__btPage;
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
      if (walk && !texts.length) reason = "no hay apuestas nuevas ni resueltas desde tu última copia (" + markWhen(known) + ")"
        + (skipped ? "; me salto " + skipped + " que ya tenías" : "");
      if (known === null && !reached) reason = (reason ? reason + "; " : "") + "primera copia en esta web: desde ahora me acuerdo de dónde llegué";
      flags.reached = reached;
      flags.first = known === null;
      if (!texts.length && !segments(pageText()).length && !reached) flags.none = true;
      finishPages(texts, state.stop, reason, entries);
    },
  };
})();
