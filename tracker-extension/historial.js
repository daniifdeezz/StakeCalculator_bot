// Copiar historial (BetTracker).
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
  // «Comprobar» goes down to the date asked for, however many bets that is
  const checking = () => !!(auto && auto.server.check);
  const maxMs = () => (checking() ? 60 : 15) * 60 * 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const host = location.hostname.replace(/^www\./, "");
  // The bookmaker of this page, written at the top of what is copied
  // ("BETTRACKER_CASA: Betfair") so the tracker marks every bet with it.
  const BOOKS = [
    [/betfair/, "Betfair"], [/winamax/, "Winamax"], [/pokerstars|stars\.?bet/, "PokerStars"], [/retabet/, "Retabet"],
    [/888/, "888sport"], [/luckia/, "Luckia"], [/daznbet|dazn/, "DAZN Bet"],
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
  // Sportium: the last ones settled are whole cards (FLAT_SEL, below);
  // «Historial de apuestas completo» is a list of rows without the match or the
  // number, each opened by tapping it (taOpen).
  const TA_LIST = '[data-testid="ta-BetHistoryView"] [data-testid="item"]';
  const taWord = (el, id) => { const x = el.querySelector('[data-testid="' + id + '"]'); return ((x && x.innerText) || "").replace(/\s+/g, " ").trim(); };
  const SITE = /(^|\.)luckia\./.test(host) ? {
    cards: ".c-tickets-betscontainer-content-card[data-pin]",
    target: (card) => card.querySelector(".c-tickets-betscontainer-content-card__events-event, .c-tickets-betscontainer-content-card__events") || card,
    key: (card) => "pin:" + card.getAttribute("data-pin"),
    one: true,
    menu: ".c-tickets-menu__button",                   // its lists' buttons: «Cerradas» is c-tickets-menu__closed
    done: ".c-tickets-menu__closed",
  } : /(^|\.)sportium\./.test(topHost) || /(^|\.)sportium\./.test(host) ? {
    cards: TA_LIST,
    target: (card) => card,
    key: (card) => ["ta-BetHistory-dateTime", "ta-selectionNames", "ta-betItemOddsText", "ta-stakeValue"].map((id) => taWord(card, id)).join("|").toLowerCase(),
    one: true,
    open: (it, real) => taOpen(it, real),
  } : null;
  // Casas whose bet cards already show everything (Sportium: "ta-BetView-<id>",
  // with selection, market, match, odds, stake, payout, status and date):
  // nothing to open, each card is read as it is. Its number, only in the
  // page's code, goes in as "ID de la apuesta" (the tracker keeps it as the
  // ticket, and "Copiar apuestas nuevas" knows it next time).
  const FLAT_SEL = '[data-testid^="ta-BetView-"]';
  // Paf, Speedybet (Kambi) and Retabet: the same, when the cards show it all
  // without opening them. If they come folded, they are opened one by one.
  const WHOLE_SEL = ".KambiBC-my-bets-summary__coupon, .userbets.jbet";
  const onPage = (sel) => [...document.querySelectorAll(sel)].filter((c) => c.getClientRects().length > 0);
  const isWhole = (t) => idsIn(t).length > 0 && /^\s*(Apuesta:|Importe apostado)/im.test(t) && /\S - \S/.test(t) && MONEYISH.test(t);
  // 888sport: whole cards with no mark of their own. Each one is what holds one «Id. de la apuesta: 10234481745,
  // 11:30 16 dic 2026», with its stake and, last, «Local contra Visitante». Nothing to open: its
  // «Más información» is a link of the page, not a bet's button.
  const IS888 = /(^|\.)888sport\./.test(topHost) || /(^|\.)888sport\./.test(host);
  const ID888 = /Id\. de la apuesta\s*:?\s*\d{6,}/gi;
  function cards888() {
    const has = (el) => (el.textContent.match(ID888) || []).length, out = [];
    const words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = words.nextNode(); n; n = words.nextNode()) {
      if (!/Id\. de la apuesta/i.test(n.nodeValue) || SKIP_TAGS.test(n.parentElement.tagName)) continue;
      let box = n.parentElement, card = null;
      while (!has(box) && box.parentElement && box.parentElement !== document.body) box = box.parentElement;
      for (; box && box !== document.body && has(box) === 1; box = box.parentElement) {
        if (!/Importe/i.test(box.textContent)) continue;
        card = card || box;                            // (one with no match to print ends here)
        if (/\S contra \S/.test(box.textContent)) { card = box; break; }
      }
      if (card && card.getClientRects().length && !out.includes(card)) out.push(card);
    }
    return out;
  }
  let whole = false;                                   // told once: a card still being drawn later on doesn't change it
  function flatCards() {
    if (IS888) return cards888();
    const own = onPage(FLAT_SEL);
    if (own.length) return own;
    const cards = onPage(WHOLE_SEL);
    whole = whole || (cards.length > 0 && cards.every((c) => isWhole(flatText(c))));
    return whole ? cards : [];
  }
  // how this page is really read: nothing is opened when nothing needs to be
  const listed = () => !!SITE && onPage(SITE.cards).length > 0;
  const realMode = (mode) => (IS888 ? "flat" : mode === "run" && !listed() && (!SITE || SITE.open) && flatCards().length ? "flat"
    : mode === "flat" && !flatCards().length && (onPage(WHOLE_SEL).length || listed()) ? "run" : mode);
  function flatText(card) {
    if (card.matches(WHOLE_SEL)) {                     // (side by side in the page: "Activo23/12/2026 - 16:31Nº de boleto: …")
      return withNumber((card.innerText || "").split("\n").map((l) => l.trim()).filter(Boolean).join("\n")
        .replace(/([a-záéíóú])(\d{2}\/\d{2}\/20\d{2})/gi, "$1\n$2").replace(/(\d{2}:\d{2})(N[º°o]\.? de boleto)/gi, "$1\n$2")
        .replace(/^([a-záéíóú]{5,11}(?:a|e))(Ganadas?|Perdidas?|Pendientes?|Nulas?)$/gm, "$1\n$2"), card);     // («SéptuplePerdida»)
    }
    const id = (card.getAttribute("data-testid") || "").replace(/^ta-BetView-/, "");
    const lines = (card.innerText || "").split("\n").map((l) => l.trim())
      .filter((l) => l && !/^(compart(ir|e)|share|reutilizar.*|repetir apuesta)$/i.test(l));
    return lines.join("\n") + (/^\d+$/.test(id) ? "\nID de la apuesta: " + id : "");
  }
  // Paf and Speedybet: folded, a bet doesn't say its sport («Resultado Final» is
  // football's and handball's); unfolded, under it, it does: "Baloncesto / NCAAB",
  // with the match's date. Each one that is copied is unfolded by its first line.
  // Never by a button: «Cobrar apuesta» is one.
  const COUPON = ".KambiBC-my-bets-summary__coupon";
  const TOLD = /^\p{L}[\p{L}\p{N} .\-]*(?:\/\p{L}+)? \/ \S/mu;
  const told = (t) => { const at = t.search(/^\s*Apuesta:/im); return at >= 0 && TOLD.test(t.slice(at)); };
  let foldBy = null, foldFails = 0;
  function unfoldedText(card) {
    const base = flatText(card);
    if (told(base)) return base;
    // its details may be beside the card and not in it: up to the next one
    let box = card;
    while (box.parentElement && box.parentElement !== document.body && box.parentElement.querySelectorAll(COUPON).length === 1) box = box.parentElement;
    let extra = "";
    for (let x = card; x; x = x === box ? null : x.parentElement) {
      for (let n = x.nextElementSibling; n && !n.matches(COUPON) && !n.querySelector(COUPON); n = n.nextElementSibling) extra += "\n" + (n.innerText || "");
      if (TOLD.test(extra)) break;
    }
    const lines = extra.split("\n").map((l) => l.trim()).filter(Boolean);
    const end = lines.findIndex((l) => /historial de transacciones$/i.test(l));
    return TOLD.test(lines.join("\n")) ? base + "\n" + lines.slice(0, end < 0 ? 40 : end + 1).join("\n") : base;
  }
  function foldTargets(card) {
    const safe = (el) => el && !navigates(el) && !/cobrar|cash|historial|compartir|repetir/i.test((el.closest("button, a, [role=button]") || {}).innerText || (el === card ? "" : el.innerText) || "");
    const deepest = (re) => [...card.querySelectorAll("*")].reverse().find((el) => re.test((el.innerText || "").trim()) && visible(el));
    const all = { flecha: card.querySelector('[aria-expanded="false"]'), cabecera: deepest(/^(sencilla|combinada|doble|triple|cu[aá]druple|qu[ií]ntuple|s[eé]xtuple|s[eé]ptuple|[oó]ctuple|sistema)(?!\s+oportunidad)/i), tarjeta: card };
    return Object.entries(all).filter(([k, el], i, a) => safe(el) && a.findIndex(([, o]) => o === el) === i && (!foldBy || foldBy === k));
  }
  async function unfold(card, folded) {
    if (!card.matches(COUPON) || foldFails >= 2) return folded;
    const key = cardKey(folded);
    const now = () => {                                // (the list may be drawn again)
      const c = card.isConnected ? card : onPage(COUPON).find((x) => cardKey(flatText(x)) === key);
      return c ? unfoldedText(c) : folded;
    };
    let t = now();
    if (told(t)) return t;
    for (const [how, el] of foldTargets(card)) {
      const size = t.length;
      synthClick(el);
      for (const t0 = Date.now(), ms = foldBy ? 4000 : 2000; Date.now() - t0 < ms && !state.stop;) {
        await sleep(60);
        const was = t;
        t = now();
        if (told(t) && t === was) { foldBy = how; foldFails = 0; return t; }    // whole: twice the same
      }
      if (state.stop) break;
      if (t.length > size + 10) break;                 // it opened, and says no sport: not to be shut again
    }
    foldFails++;
    logLine("no veo el deporte al desplegar " + key + (foldFails >= 2 ? ": no despliego más" : ""));
    return folded;
  }
  // Winamax: a combined bet's card is shut («Combinada (3)»), its selections behind an icon of its
  // own, with no words: <div role="button"><span role="img"></span></div>. Only a combined bet's
  // card is touched, and only a button with nothing written on it. -> its text, open.
  const FOLDED = /^\s*(combinada|m[uú]ltiple|sistema|crea tu apuesta)\b|^\s*\(\d{1,2}\)\s*$|\b\d{1,2} selecciones\b/im;
  let iconClass = null, iconFails = 0;
  function cardById(id) {
    const has = (el) => (el.innerText || "").replace(/\s+/g, "").includes(id);
    let el = document.body;
    if (!has(el)) return null;
    for (let kid; (kid = [...el.children].find((c) => c !== panelHost && !SKIP_TAGS.test(c.tagName) && has(c)));) el = kid;
    const up = () => el.parentElement && el.parentElement !== document.body;
    while (up() && !FOLDED.test(el.innerText || "")) el = el.parentElement;      // from its reference to its «Combinada»
    const one = (n) => idsIn(n.innerText || "").length === 1;
    if (!one(el)) return null;
    if (!one(document.body)) while (up() && one(el.parentElement)) el = el.parentElement;
    return el;
  }
  const icons = (card) => [...card.querySelectorAll('[role="button"]')].filter((b) => !(b.innerText || "").trim() && b.childElementCount === 1
    && b.firstElementChild.matches('span[role="img"]') && !navigates(b) && visible(b)
    && ![b, b.firstElementChild].some((n) => /compart|share|cobrar|cash|repetir|copiar|eliminar|borrar/i.test((n.getAttribute("aria-label") || "") + " " + n.title)));
  // the reference and its date, last: what opens may be drawn under them
  function refLast(text) {
    const s = segments(text)[0];
    if (!s) return text;
    const after = text.slice(s.end).trim();
    if (!after) return text.trim();
    const at = text.lastIndexOf("\n", idsIn(text)[0].index) + 1;
    return [text.slice(0, at).trim(), after, text.slice(at, s.end).trim()].join("\n");
  }
  async function openCombined(x) {
    if (!/(^|\.)winamax\./.test(host) || !x.key.startsWith("id:") || iconFails >= 2 || !FOLDED.test(x.text)) return x.text;
    const id = x.key.slice(3), now = () => { const c = cardById(id); return c ? (c.innerText || "").replace(/\n{3,}/g, "\n\n").trim() : ""; };
    const url = location.href;
    const press = async (b) => {                       // -> its text once it holds still, or null: nothing happened
      const shut = now();
      synthClick(b);
      let was = null;
      for (const t0 = Date.now(); Date.now() - t0 < 2500 && !state.stop && location.href === url;) {
        await sleep(100);
        const t = now();
        if (t && t !== shut && t === was) return t;
        was = t;
      }
      return null;
    };
    const card = cardById(id);
    const list = card ? icons(card).sort((a, b) => (b.className === iconClass) - (a.className === iconClass)).slice(0, 3) : [];
    for (const b of list) {
      const shut = now();
      let t = await press(b);
      if (location.href !== url) { iconFails = 2; break; }
      if (t && t.length < shut.length) {               // it was open already: open again
        const again = b.isConnected ? b : icons(cardById(id) || card).find((o) => o.className === b.className);
        t = (again && await press(again)) || shut;
      }
      if (t) { iconClass = b.className; iconFails = 0; return refLast(private_(t)); }
      if (state.stop) return x.text;
    }
    iconFails++;
    logLine("no he podido abrir la combinada " + id + ": " + (card ? list.length + " iconos" : "no veo su ficha"));
    return x.text;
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
  const msg = (t) => {
    shadow.getElementById("msg").textContent = t;
    // read from «Leer apuestas»: said in its own box (ahora.js), not here
    if (auto) try { chrome.runtime.sendMessage({ type: "leerSay", text: t }).catch(() => {}); } catch (_) { /* reloaded */ }
  };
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
  const STOP = ["Parar", () => { state.stop = true; msg("Parando…"); }, true];
  const showPanel = () => { if (!auto && !panelHost.isConnected) document.documentElement.appendChild(panelHost); };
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

  // ── which bet is which: its reference, as each casa prints it ─────────
  // (Betfair "O/12345678/0001234", Winamax "6KTB7WAW / 2967746184", Paf "ID
  // del cupón", Retabet "Nº de boleto", PokerStars "Código de la hoja de
  // apuesta", Luckia "PIN", any "ID de la apuesta: …" / "Ref: …").
  const ID_RES = [/\b[0-9A-Z]{8} ?\/ ?\d{9,}\b/g, /\b[A-Z]\/\d{6,}\/\d+\b/g,
    /ID\s+del\s+cup[oó]n\s*[.:]?\s*(\d{5,})/gi, /(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\s*[.:]?\s*(\d{5,})/gi,
    /(?:C[oó]digo|Detalle)\s+de\s+la\s+hoja\s+de\s+apuesta\s*[.:]?\s*([A-Z0-9]{8,40})/gi, /\bPIN\s*[.:]\s*(\d{10,})/g,
    /N[uú]mero de apuesta\s*[.:]\s*(\d{6,})/gi, /(?:ID\.? de (?:la )?apuesta|Ref(?:erencia)?)\s*[.:]\s*([A-Z0-9][A-Z0-9\/\-]{5,40})/gi];
  // Casas that print a reference in every bet: a card without one is a bet
  // that did not open, never one to hand over half read.
  const HAS_REF = /(^|\.)(betfair|winamax|paf|speedybet|retabet|pokerstars|luckia|sportium|888sport)\./;
  const needsRef = () => HAS_REF.test(topHost) || HAS_REF.test(host);
  // not "open" ("US Open") nor "en juego" (live markets): words of a status only
  const PENDING_RE = /\b(pendientes?|abiert[ao]s?|activ[ao]|en curso|sin resolver|pending|unsettled|en cours)\b/i;
  const SETTLED_RE = /\b(ganad[ao]s?|perdid[ao]s?|no has ganado|has ganado|(?:no )?premiad[ao]|anulad[ao]s?|nul[ao]s?|reembolsad[ao]s?|cash ?out cobrado|won|lost|void|perdue|gagn[ée])\b/i;
  const MONEYISH = /\d+[.,]\d{2}\b|€/;
  function idsIn(text) {
    const out = [];
    for (const re of ID_RES) {
      re.lastIndex = 0;
      for (let m; (m = re.exec(text));) {
        const id = (m[1] || m[0]).replace(/\s+/g, "");
        if (!/\d/.test(id)) continue;                  // a word ("Referencia"), not a reference
        const index = m.index + (m[1] ? m[0].lastIndexOf(m[1]) : 0);
        if (!out.some((o) => index < o.end && o.index < index + id.length + 2)) out.push({ id, index, end: m.index + m[0].length });
      }
    }
    return out.sort((a, b) => a.index - b.index);
  }
  // A bet card's key: its reference, or (none shown) its own words but the
  // result's: two bets at the same odds or stake are not the same one.
  function cardKey(text) {
    const ids = idsIn(text);
    if (ids.length) return "id:" + ids[0].id;
    const lines = text.split("\n").map((l) => plain(l)).filter((l) => l && !PENDING_RE.test(l) && !SETTLED_RE.test(l)
      && !/^(ganancias?|devoluciones|pago|ver detalle|cobrad)/i.test(l));
    return "tx:" + lines.slice(0, 14).join(" | ").toLowerCase().slice(0, 600);
  }
  const MONTHS = "ene feb mar abr may jun jul ago sep oct nov dic".split(" ");
  const p2 = (n) => String(n).padStart(2, "0");
  // The dates with their time printed in a text: [{ at: "YYYY-MM-DD HH:MM", index }]
  function datesIn(text) {
    const out = [];
    const put = (m, y, mo, d, h, mi) => {
      if (mo >= 1 && mo <= 12 && d >= 1 && d <= 31) out.push({ at: `${y}-${p2(mo)}-${p2(d)} ${p2(h || 0)}:${p2(mi || 0)}`, index: m.index });
    };
    const mon = (w) => MONTHS.indexOf(w.toLowerCase().slice(0, 3).replace("set", "sep")) + 1;
    for (const m of text.matchAll(/\b(\d{1,2})\/(\d{1,2})\/(20\d{2})(?:[\s,-]+(\d{1,2}):(\d{2}))?/g)) put(m, m[3], +m[2], +m[1], m[4], m[5]);
    // "5 dic 2026 • 15:13", "19 de diciembre de 2026 a las 14:05"
    for (const m of text.matchAll(/\b(\d{1,2})\s+(?:de\s+)?([a-záéíóú]{3,10})\.?\s+(?:de\s+)?(20\d{2})(?:[\s•·,\-]*(?:a\s+las\s+)?(\d{1,2}):(\d{2}))?/gi)) {
      // Winamax: the time comes first ("18:29 - 1 noviembre 2026")
      const t = m[4] ? null : (IS888 ? /(\d{1,2}):(\d{2})\s*$/ : /(\d{1,2}):(\d{2})\s*-\s*$/).exec(text.slice(Math.max(0, m.index - 12), m.index));
      put(m, m[3], mon(m[2]), +m[1], t ? t[1] : m[4], t ? t[2] : m[5]);
    }
    return out.sort((a, b) => a.index - b.index);
  }
  // When it was placed and (Betfair says so) settled. The match's own date may
  // be on the card too: a labelled date first, else the first one (these
  // casas print the bet's before the match's), never one still to come.
  function datesOf(text) {
    const all = datesIn(text), now = Date.now() + 864e5;
    const after = (re) => { const m = re.exec(text); return m ? (all.find((d) => d.index >= m.index && d.index < m.index + 60) || {}).at : null; };
    const first = all.find((d) => Date.parse(d.at.replace(" ", "T")) < now);
    return { placed: after(/\bRealizada\b/i) || (IS888 && after(/Id\. de la apuesta/i)) || after(/Fecha de (venta|realizaci[oó]n|la apuesta)/i) || (first ? first.at : null),
      closed: after(/\b(Asentadas?|Liquidadas?|Saldada|Fecha de liquidaci[oó]n)\b/i) || null };
  }
  // A bet as it is read: its reference, whether it is settled (null: the card
  // doesn't say), its dates and its text. `inOpen`: from the open bets' list.
  function describe(text, inOpen) {
    const ids = idsIn(text);
    return { key: cardKey(text), ref: ids.length ? refText(text, ids[0]) : null, text,
      settled: inOpen ? cardState(text) === true : cardState(text) ?? stateOf(text), ...datesOf(text) };
  }
  // A line that is only the state says it best; else the words anywhere.
  function stateLine(text) {
    for (const l of text.split(/[\n\t]/).map(plain)) {     // a table's cells too
      if (l.length > 25) continue;
      if (PENDING_RE.test(l) && l.replace(PENDING_RE, "").trim().length < 3) return false;
      if (SETTLED_RE.test(l) && l.replace(SETTLED_RE, "").trim().length < 3) return true;
    }
    return null;
  }
  // PokerStars says it with the money: «Has ganado 19,63€» or «Ganancia: 19,63€»,
  // and «Ganancias potenciales» while it is open (and on a lost one, once unfolded).
  function cardState(text) {
    if (/(^|\.)pokerstars\./.test(host)) {
      if (/^\s*(no )?has ganado\b/im.test(text)) return true;
      if (/ganancias? potencial/i.test(text)) return false;
      if (/^\s*ganancias?\s*:/im.test(text)) return true;
    }
    return stateLine(text);
  }
  function stateOf(text) {
    const line = stateLine(text);
    return line !== null ? line : PENDING_RE.test(text) ? false : SETTLED_RE.test(text) ? true : null;
  }
  // as printed ("6KTB7WAW / 2967746184"): the tracker keeps it so
  const refText = (text, x) => {
    const raw = text.slice(x.index, x.end).trim();
    return raw.replace(/\s+/g, "") === x.id ? raw.replace(/\s+/g, " ") : x.id;
  };
  // Luckia and Retabet keep the bet's number on its card too: put in its text
  // when the words don't have it.
  function withNumber(text, card) {
    if (idsIn(text).length || !card || !card.closest) return text;
    const c = card.closest(".userbets.jbet[data-id], [data-pin]");
    const n = c && (c.getAttribute("data-pin") || c.getAttribute("data-id"));
    return n && /^\d{5,}$/.test(n) ? text + "\n" + (c.hasAttribute("data-pin") ? "PIN: " : "Nº de boleto: ") + n : text;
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
    // the page's own words above the first bet ("En curso | Finalizadas", its
    // tabs) are not that bet's: it starts at its type line, when there is one
    const top = () => {
      let at = 0;
      for (const m of text.slice(0, ids[0].index).matchAll(/^[ \t]*(simple|combinada|m[uú]ltiple|sistema)[ \t]*$/gim)) at = m.index;
      return at;
    };
    return ids.map((x, k) => {
      const start = refAtEnd ? (k ? Math.min(text.length, blockEnd(ids[k - 1].end) + 1) : top()) : lineStart(x.index);
      const end = refAtEnd ? blockEnd(x.end) : (k + 1 < ids.length ? lineStart(ids[k + 1].index) : text.length);
      return { start, end, ...describe(text.slice(start, end).trim()), key: "id:" + x.id, ref: refText(text, x) };
    });
  }
  // What is known already. «📥 Leer y guardar»: only what the TRACKER has
  // (`auto.server`, from /api/ext/known). A copy by hand, which the tracker
  // can't confirm: what you said you had pasted, kept in this browser.
  const markKey = "copied:" + host;
  const loadMark = async () => {
    const m = (await storageGet(markKey)) || null;
    return auto ? { server: auto.server, keys: (m && m.keys) || {} } : m;
  };
  // A reference's parts, as the tracker compares them ('O/14203801/0000123' ->
  // 14203801, 0000123). A part in several of the tracker's tickets (Betfair's
  // account number) says nothing about which bet it is: left out.
  const partsOf = (t) => (String(t || "").toUpperCase().match(/[A-Z0-9]{5,}/g) || []);
  function serverIndex(list) {
    const n = new Map();
    const rows = list.map((x) => ({ id: x.id, parts: [...new Set(partsOf(x.id))], v: x.pending ? 0 : 1, placed: x.placed }));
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
  // Going down a list, what to do with each bet -> "take" | "skip" | "stop".
  function walker(known) {
    if (!known || !known.server) return localWalker(known);
    const walk = serverWalker(known.server, known.keys || {});
    return (c) => { if (c.ref && auto) auto.seen.add(c.ref); return walk(c); };
  }
  // The tracker says which tickets it has, which are pending, and down to which
  // date anything can have changed (`floor`). A list by the date the bets were
  // placed (Winamax) shows a bet that settled today where it was placed, below
  // others already read: having seen some known ones is no reason to stop.
  const BACK_DAYS = 7;                                  // below the floor, never further than this
  function serverWalker(sv, keys) {
    const idx = serverIndex(sv.tickets || []);
    // The pending ones still to be found hold the floor down to where they were
    // placed; once found, only down to `base`.
    const waiting = new Map((sv.waiting || []).map((t) => [t.id, t.placed]));
    const floorNow = () => (sv.waiting ? [...waiting.values()].map((p) => shiftDay(p, -1)).concat(sv.base).sort()[0] : sv.floor);
    let floor = floorNow(), bottom = floor ? shiftDay(floor, -BACK_DAYS) : null;
    let run = 0, old = 0;
    // «No leer antes de»: a bet placed before isn't read, unless the tracker has
    // it waiting for its result; three in a row that old end the list.
    const early = (at) => !!(sv.since && at && at < sv.since);
    return (c) => {
      if (sv.check) {                                   // «Comprobar»: every one of them down to that date, known or not
        // no date on the card: the tracker's, when it has it
        const s = !c.placed && c.ref && serverFind(idx, c.ref), at = c.placed || (s && s.placed) || null;
        old = early(sv.order === "settled" ? c.closed || at : at) ? old + 1 : 0;
        if (old >= 3 && !sv.all) return "stop";
        return early(at) ? "skip" : "take";
      }
      if (sv.all) {                                     // the open bets: all of them, down to the end
        const s = c.ref && serverFind(idx, c.ref);
        return s || early(c.placed) ? "skip" : "take";
      }
      const s = c.ref ? serverFind(idx, c.ref) : null;
      if (s && waiting.delete(s.id)) { floor = floorNow(); bottom = shiftDay(floor, -BACK_DAYS); }
      // no reference (a casa that prints none): what this browser handed over before
      const v = s ? s.v : c.ref ? undefined : keys[c.key];
      const skip = v === 1 || (v === 0 && c.settled === false);
      run = skip ? run + 1 : 0;
      const when = sv.order === "settled" ? c.closed || c.placed : c.placed;
      old = early(when) ? old + 1 : 0;
      if (old >= 3) return "stop";
      if (when && floor ? (when < bottom || (when < floor && run >= 3)) : run >= (c.ref ? 60 : 15)) return "stop";
      return skip || (!s && early(c.placed)) ? "skip" : "take";
    };
  }
  function shiftDay(at, days) {
    const d = new Date(at.replace(" ", "T") + ":00Z");
    d.setUTCDate(d.getUTCDate() + days);
    return d.toISOString().slice(0, 16).replace("T", " ");
  }
  function localWalker(known) {
    const pend = (known && known.pend) || {};
    const waiting = new Set(Object.keys(pend).filter((k) => Date.now() - pend[k] < PEND_DAYS * 864e5));
    let run = 0;
    return ({ key, settled }) => {
      const k = known ? known.keys[key] : undefined;
      if (k === undefined) { run = 0; return "take"; }
      if (k === 0) {                                    // pending last time
        if (settled === false) { waiting.delete(key); return "skip"; }
        waiting.delete(key);
        return "take";
      }
      run++;
      // one copied while pending may have settled further down: looked for
      return (run >= 5 && !waiting.size) || run >= 150 ? "stop" : "skip";
    };
  }
  async function saveMark(entries, quiet) {
    if (!entries || !entries.length) return;
    const m = (await storageGet(markKey)) || { keys: {}, order: [] };
    m.pend = m.pend || {};
    for (const e of entries) {
      if (!(e.key in m.keys)) m.order.push(e.key);
      const done = e.settled !== false;
      m.keys[e.key] = done ? 1 : 0;
      if (done) delete m.pend[e.key];
      else m.pend[e.key] = m.pend[e.key] || Date.now();
    }
    while (m.order.length > 1000) { const k = m.order.shift(); delete m.keys[k]; delete m.pend[k]; }
    m.ts = Date.now();
    m.last = entries.length;
    await storageSet(markKey, m);
    // this page is where this casa's bets are read: «Leer apuestas» comes back here
    if (!quiet) try { await chrome.runtime.sendMessage({ type: "histDone", mode: curMode, book: BOOK }); } catch (_) {}
  }
  const since = (m) => m && m.ts ? " desde tu última copia (" + markWhen(m) + ")" : "";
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
  // The casas whose markup is known (bookie.js reads their open bets by it):
  // one element per bet.
  const NATIVE = '[data-testid="my-bets-view-item"], .userbets.jbet, .KambiBC-my-bets-summary__coupon, [data-qa="mybets-card"]';
  function cardOf(t) {
    const own = t.closest(NATIVE);
    if (own) return own;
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
      const twins = {};                                // two rows alike: #1 and #2
      return onPage(SITE.cards).map((card) => {
        const k = SITE.key(card), n = (twins[k] = (twins[k] || 0) + 1);
        return { el: SITE.target(card), card, key: n > 1 ? k + "#" + n : k, open: false };
      });
    }
    let els = byText(CLOSED).concat(byText(OPENED));
    if (!els.length && sig) els = bySignature(sig);
    els = [...new Set(els)].sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
    // A bet may have more than one toggle (Betfair draws it twice): one item
    // per bet. Clicking both opened it and shut it again, and it was copied
    // closed: no match, no reference.
    const seen = {}, last = new Map(), items = [];
    for (const el of els) {
      const { card, head: h } = cardAndHead(el);
      const before = last.get(card);
      if (before && (card.matches(NATIVE) || !MONEYISH.test(textBefore(card, el).slice(textBefore(card, before.els[0]).length)))) {
        before.els.push(el);
        continue;
      }
      seen[h] = (seen[h] || 0) + 1;
      const it = { els: [el], card, key: h + "#" + seen[h] };                   // two identical bets: #1 and #2
      last.set(card, it);
      items.push(it);
    }
    for (const it of items) {
      const len = (lens && lens.get(it.key)) || 0;
      const shut = it.els.filter((el) => !isOpen(el, sig, it.card, len));
      it.el = shut[0] || it.els[0];
      it.open = !shut.length || (shut.length < it.els.length && idsIn(it.card.innerText || "").length > 0);
    }
    return items;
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
      const ours = hit && hit.matches("[data-bt-panel], [data-bt-now]") ? hit : null;
      if (ours) {                                        // our own panel is in the way: hide it for the click
        ours.style.visibility = "hidden";
        hit = document.elementFromPoint(x, y);
      }
      try {
        if (hit && (hit === t || t.contains(hit) || hit.contains(t))) {
          const res = await chrome.runtime.sendMessage({ trustedClick: { x, y } });
          if (!res || !res.ok) throw new Error((res && res.error) || "sin respuesta");
          return true;
        }
      } finally {
        if (ours) ours.style.visibility = "";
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

  // The end of the list into view: lists that load on reaching it only notice
  // when it comes in again, so up a little and back to the bottom.
  async function toEnd() {
    const all = scrollables();
    for (const sc of all) sc.scrollTop = Math.max(0, sc.scrollHeight - sc.clientHeight - 400);
    await sleep(120);
    for (const sc of all) sc.scrollTop = sc.scrollHeight;
  }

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

  // Sportium's whole history: a row opens its bet's own page, with the
  // match, the market and the number. It may come in the list's place or beside it.
  const TA_PAGE = '[data-testid="ta-detailsPage"]';
  const taSeen = new Set();                            // the numbers already read, to know a new page from the last one
  async function taOpen(it, real) {
    const when = taWord(it.card, "ta-BetHistory-dateTime"), stake = taWord(it.card, "ta-stakeValue"), url = location.href;
    if (real) await trustedClick(it.el); else synthClick(it.el);
    let text = "", same = 0;
    for (const t0 = Date.now(); Date.now() - t0 < 6000 && same < 2 && !state.stop;) {
      await sleep(80);
      const d = onPage(TA_PAGE).pop();
      if (!d || taWord(d, "ta-dateText") !== when || taWord(d, "ta-TotalStakeValue") !== stake) continue;
      const now = d.innerText.trim(), id = (idsIn(now)[0] || {}).id;
      if (!id || taSeen.has(id)) continue;
      same = now === text ? same + 1 : 0;
      text = now;
    }
    if (same >= 2) taSeen.add(idsIn(text)[0].id); else text = "";
    const back = await taBack(url);
    return { text, error: back ? "" : "no sé volver a la lista desde la apuesta" };
  }
  // What goes back to the list: the nearest control above the bet's page that says so.
  function taBackButtons() {
    const d = onPage(TA_PAGE).pop(), out = [];
    if (!d) return out;
    const says = (el) => [el.getAttribute("data-testid"), el.getAttribute("aria-label"), el.getAttribute("title"), el.getAttribute("href"),
      (el.innerText || "").trim().length < 12 ? (el.innerText || "").trim() : ""].filter(Boolean).join(" ");
    for (const re of [/back(?!ground|drop)|volver|atr[aá]s|(chevron|arrow|caret)-left/i, /close|cerrar/i]) {
      for (let n = d.parentElement, up = 0; n && up < 8; n = n.parentElement, up++) {
        for (const el of n.querySelectorAll("[data-testid], [aria-label], [title], use, button, [role=button]")) {
          if (d.contains(el) || panelHost.contains(el) || !re.test(says(el))) continue;
          const t = clickable(el);
          if (!out.includes(t) && !t.contains(d) && !navigates(t) && visible(t)) out.push(t);
        }
      }
    }
    return out;
  }
  async function taBack(url) {
    const there = async (ms) => { for (let w = 0; w < ms && !listed(); w += 100) await sleep(100); return listed(); };
    if (await there(100)) return true;
    for (const b of taBackButtons().slice(0, 4)) {
      logLine("vuelvo a la lista con «" + ((b.getAttribute("data-testid") || b.innerText || b.tagName).trim().slice(0, 30)) + "»");
      synthClick(b);
      if (await there(2500)) return true;
      if (!onPage(TA_PAGE).length) break;
    }
    if (location.href !== url) { history.back(); return there(4000); }
    return there(500);
  }
  // Its list covers what its filter says («Semana pasada»): at the end of it, a
  // longer one is chosen when the bets looked for are older.
  const taDays = (t) => {
    const s = plain(t).toLowerCase(), n = +(/\d+/.exec(s) || [1])[0];
    return /personaliz|elegir|entre fechas/.test(s) ? 0 : /hora|hoy/.test(s) ? 1 : /ayer/.test(s) ? 2 : /d[ií]a/.test(s) ? n : /semana/.test(s) ? n * 7
      : /trimestre/.test(s) ? 90 : /mes/.test(s) ? n * 30 : /a[nñ]o/.test(s) ? n * 365 : /tod[oa]|siempre/.test(s) ? 9999 : 0;
  };
  async function taWiden(from) {
    const box = () => onPage('[data-testid="ta-rangeFilter"]')[0] || document.createElement("i");      // (it may be drawn again)
    const chosen = () => taWord(box(), "ta-DropdownSelected"), now = chosen();
    const need = from ? (Date.now() - Date.parse(from.replace(" ", "T"))) / 864e5 : 0;
    if (!now || !taDays(now) || taDays(now) >= need) return { covers: true };
    synthClick(box().querySelector('[role="button"]') || box());
    let opts = [];
    for (let w = 0; w < 20 && !opts.length; w++) {
      await sleep(100);
      opts = [...box().querySelectorAll('[data-testid="ta-DropdownMenu"] *')].filter((el) => !el.childElementCount && visible(el) && taDays(el.innerText) > taDays(now));
    }
    opts.sort((a, b) => taDays(a.innerText) - taDays(b.innerText));
    const pick = opts.find((el) => taDays(el.innerText) >= need) || opts[opts.length - 1];
    if (!pick) { logLine("el filtro «" + now + "» no tiene nada más largo"); return { covers: false, now }; }
    const says = pick.innerText.trim();
    synthClick(clickable(pick));
    for (let w = 0; w < 40 && [now, ""].includes(chosen()); w++) await sleep(100);
    await waitChange("", 1500);
    const moved = ![now, ""].includes(chosen());
    logLine("filtro del historial: de «" + now + "» a «" + says + "»" + (moved ? "" : ", y no cambia"));
    return { moved, covers: false, now };
  }
  // One bet, in the list of rows and among the last settled: placed, odds and stake.
  const taSig = (card) => [taWord(card, "ta-BetHistory-dateTime") || taWord(card, "ta-YourBetView-dateTime"),
    taWord(card, "ta-betItemOddsText") || taWord(card, "ta-BetslipOdds-price"), taWord(card, "ta-stakeValue") || taWord(card, "ta-TotalStakeValue")].join("|");

  // `have`: bets of this list read already elsewhere (taSig -> [text]): not opened again
  async function harvest(sig, start, count, t0, known = null, have = null) {
    let last = start + count - 1;
    const mode = await storageGet("click2:" + host);           // what worked here last time
    const res = { done: 0, opened: 0, trusted: mode === "trusted", error: "", decide: new Map() };
    const walk = known ? walker(known) : null;
    const inOpen = !!(known && known.server && known.server.all);
    let walkAt = start - 1;
    runLog = []; runT0 = Date.now();
    logLine("inicio: nº " + start + "–" + last + " · clics guardados: " + (mode || "ninguno") + " · botón enseñado: " + (sig ? sig.tag + "." + sig.classes.join(".") : "no"));
    const tried = new Map();            // key -> tries
    const maxTries = (it) => (it.els ? it.els.length : 1) + 2;
    const again = (it) => (tried.get(it.key) || 0) < maxTries(it);
    const lens = new Map();             // key -> card text length while closed (taught toggles)
    const got = new Map();              // key -> its text, copied while it was open (one-at-a-time sites)
    let one = !!(SITE && SITE.one) || (await storageGet("one:" + host)) === true;
    if (one) logLine("esta web abre las apuestas de una en una: copio cada una al abrirla");
    let probes = 0, idle = 0, lastLen = document.body.innerText.length, stuck = 0, mostItems = 0;
    const own = !!(SITE && SITE.open);  // the list may be drawn again, shorter, after each one:
    const met = new Map();              // every row there has been, in its order
    taSeen.clear();
    // room below the last bet, so the last ones can also scroll up to the
    // middle of the screen (clear of a bet slip bar or our own panel)
    scrollBoxes = null;

    // Open = the toggle says so AND the card has grown (some sites flip the
    // label at once and fetch the details afterwards). If a card never grows
    // (details shown elsewhere) the label alone counts once time is up.
    // the last attempt at a bet that ignores script clicks: a real one
    async function lastTry(it) {
      if ((tried.get(it.key) || 0) < maxTries(it)) return false;
      try { if (await trustedClick(it.el)) { usedReal = true; logLine("último intento con un clic real"); return true; } } catch (_) { /* a script click then */ }
      return false;
    }
    let usedReal = false;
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
      while (!state.stop && Date.now() - t0 < maxMs()) {
        let items = scan(sig, lens);
        if (own && items.length) {
          for (const it of items) {
            const texts = !met.has(it.key) && have && have.get(taSig(it.card));
            if (texts && texts.length) got.set(it.key, texts.shift());
            met.set(it.key, it);
          }
          items = [...met.values()];
        }
        if (walk && res.stopAt == null) {
          // opened from the top down: each bet, once open, is new, updated or copied already
          for (; walkAt < Math.min(items.length, last); walkAt++) {
            const it = items[walkAt];
            if (!it.open && !got.has(it.key) && again(it)) break;
            const t = got.get(it.key) || it.card.innerText || "";
            const d = walk(describe(withNumber(t, it.card), inOpen));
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
        const batch = [];
        for (const it of range) {                         // one toggle of each card at a time
          if (batch.length >= (one ? 1 : BATCH)) break;
          if (!it.open && !got.has(it.key) && again(it) && !batch.some((x) => x.card === it.card)) batch.push(it);
        }
        res.opened = range.filter((it) => it.open || got.has(it.key)).length;
        if (one) {
          // the open one (if the site leaves it open): copied now
          for (const it of range) if (it.open && !got.has(it.key)) got.set(it.key, it.card.innerText || "");
        }
        if (one && batch.length) {
          const it = batch[0], n = items.indexOf(it) + 1;
          msg("Copiando nº " + n + " (una a una) · " + res.opened + (known ? "" : " de " + count) + " copiadas");
          tried.set(it.key, (tried.get(it.key) || 0) + 1);
          lens.set(it.key, (it.card.innerText || "").length);
          if (own) {
            if (!it.card.isConnected) {                // further down than the list shows now: loaded again
              tried.set(it.key, tried.get(it.key) - 1);
              const was = onPage(SITE.cards).length;
              await toEnd();
              for (let w = 0; w < 25 && onPage(SITE.cards).length === was; w++) await sleep(100);
              const fresh = scan(sig, lens);
              stuck = fresh.length > was || fresh.some((x) => x.key === it.key) ? 0 : stuck + 1;
              if (stuck >= 4) { res.error = "la apuesta nº " + n + " ya no sale en la lista"; break; }
              continue;
            }
            const real = tried.get(it.key) > 1;
            const r = await SITE.open(it, real);
            if (real) usedReal = true;
            if (r.text) got.set(it.key, r.text);
            logLine("nº " + n + ": " + (r.text ? "abierta y copiada" : "no se abre") + (real ? " (clic real)" : "") + (r.error ? " · " + r.error : ""));
            if (r.error) { res.error = r.error + " nº " + n + " (pásale el HTML a Claude)"; break; }
            stuck = 0; mostItems = 0; idle = 0;
            continue;
          }
          const before = dialogSnapshot();
          if (res.trusted || !(await lastTry(it))) { if (res.trusted) await trustedClick(it.el); else synthClick(it.el); }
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
          msg("Abriendo nº " + n + "–" + (n + batch.length - 1) + " · " + res.opened + (known ? "" : " de " + count) + " abiertas");
          for (const it of batch) {
            tried.set(it.key, (tried.get(it.key) || 0) + 1);
            lens.set(it.key, (it.card.innerText || "").length);
          }
          let clicked = [];
          for (const it of batch.slice().reverse()) {
            if (state.stop) break;
            if (res.trusted) { if (await trustedClick(it.el)) clicked.push(it); }
            else if (await lastTry(it)) clicked.push(it);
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
        await toEnd();
        await sleep(more.length ? 1200 : 800);
        const len = document.body.innerText.length;
        idle = len === lastLen && !more.length ? idle + 1 : 0;
        logLine("cargar más: botones «más» " + more.length + " · apuestas vistas " + items.length + " · texto " + lastLen + "→" + len + " · sin cambios " + idle);
        lastLen = len;
        if (idle >= (own ? 4 : 7)) {                     // the list has no more bets
          const w = own && known && known.server && !inOpen ? await taWiden(known.server.check ? known.server.since : known.server.floor) : { covers: true };
          if (w.moved) { idle = 0; stuck = 0; msg("Miro más atrás en el historial…"); continue; }
          logLine("la lista no da más");
          res.end = w.covers;
          if (!w.covers) res.error = "el historial solo llega a «" + w.now + "»: elige en la casa un periodo más largo";
          break;
        }
        // the page grows but the bets read don't: stop rather than scroll forever
        stuck = items.length > mostItems ? 0 : idle ? stuck : stuck + 1;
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
    if (Date.now() - t0 >= maxMs()) logLine("tiempo máximo agotado");
    clearRooms();
    if (res.trusted || usedReal) { try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {} }
    for (let k = 0, prev = -1; k < 20; k++) {                // let the last details finish loading
      const len = document.body.innerText.length;
      if (len === prev) break;
      prev = len;
      await sleep(150);
    }
    let range = last >= start ? (own ? [...met.values()] : scan(sig, lens)).slice(start - 1, last) : [];
    res.refs = range.map((it) => describe(withNumber(got.get(it.key) || it.card.innerText || "", it.card), inOpen).ref).filter(Boolean);
    if (walk) {
      res.skipped = range.filter((it) => res.decide.get(it.key) === "skip").length;
      range = range.filter((it) => res.decide.get(it.key) !== "skip");
    }
    res.done = range.length;
    res.opened = range.filter((it) => it.open || got.has(it.key)).length;
    // One per bet: a card drawn twice (the same reference), once, the fuller one.
    // Identical bets WITHOUT a reference may be twins: kept.
    const byRef = new Map(), seenCards = new Set();
    res.entries = [];
    res.shut = [];                                      // did not open: not handed over, said so
    for (const it of range) {
      const now = it.card.innerText || "", kept = got.get(it.key) || "";
      const t = ((SITE && kept) || kept.length > now.length ? kept : now).replace(/\n{3,}/g, "\n\n").trim();   // Luckia: its window, the whole ticket
      if (seenCards.has(it.card) && !kept) continue;    // two toggles, one card: its text is in already
      seenCards.add(it.card);
      const e = describe(withNumber(t, it.card), inOpen);
      if (!e.ref && needsRef()) { res.shut.push(t); continue; }
      if (auto && !e.ref && !MONEYISH.test(t)) { res.done--; continue; }      // no amount, no odds, no number: a link of the page, not a bet
      const same = e.ref && byRef.get(e.key);
      if (same) { if (t.length > same.text.length) Object.assign(same, e); continue; }
      if (e.ref) byRef.set(e.key, e);
      res.entries.push(e);
    }
    const texts = res.entries.map((e) => e.text);
    // closed, but the same as one that did open: the casa may draw it twice, or
    // it is the same bet placed twice. Not told apart: said on its own.
    const heads = res.entries.map((e) => plain(e.text));
    const twin = (t) => { const h = plain(t).slice(0, 60); return h.length > 20 && heads.some((x) => x.startsWith(h)); };
    res.twins = res.shut.filter(twin);
    res.shut = res.shut.filter((t) => !twin(t));
    if (res.shut.length + res.twins.length) logLine("sin abrir: " + res.shut.concat(res.twins).map((t) => plain(t).slice(0, 80)).join(" / "));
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
    a.resolve(Object.assign({}, res, { entries: undefined, seen: [...a.seen],
      cards: autoLast.map((e) => ({ key: e.key, ref: e.ref, text: private_(e.text), open: e.settled === false, placed: e.placed })) }));
  }
  // Copied is not saved: the bets count as read only once you say they are
  // pasted (or with «Leer y guardar», when the tracker answers).
  function copied(entries, say) {
    msg(say + " Pégalo en el bot o en /web y, cuando esté, pulsa «Ya está pegado»: hasta entonces no las doy por copiadas.");
    buttons([["✓ Ya está pegado", async () => { await saveMark(entries); msg("✅ Apuntadas. La próxima vez, solo las nuevas."); buttons([["Cerrar", closePanel]]); }, true],
      ["Aún no", closePanel]]);
  }
  function finish(r, start, stopped, known) {
    window.__betTracker.lastText = r.text;
    if (auto) {
      autoDone({ stopped, reached: r.stopAt != null, ended: !!r.end, error: r.error || "", shut: r.shut, twins: r.twins,
        none: !r.done && r.stopAt == null && !r.skipped, skipped: r.skipped || 0, entries: r.entries });
      return;
    }
    const end = start + r.done - 1;
    if (known !== undefined && !r.done && !stopped) {
      msg(known && (r.stopAt || r.skipped) ? "✅ No hay apuestas nuevas ni resueltas" + since(known) + "."
                   : "No encuentro apuestas que abrir.");
      buttons([reportButton(r.sig), ["Cerrar", closePanel]]);
      return;
    }
    const newOnly = known === null ? " Era la primera copia en esta web: he copiado las " + r.done + " más recientes y desde ahora me acuerdo."
        + " Si había más sin copiar debajo, cópialas una vez con «Empezar» (Desde la nº " + (end + 1) + ")."
      : !known ? "" : " Nuevas o resueltas" + since(known)
      + (r.skipped ? "; me salto " + r.skipped + " que ya tenías" : "") + "."
      + (r.stopAt ? "" : " ⚠️ No he llegado a las que ya copiaste: puede haber más abajo.");
    const closed = (r.shut || []).length + (r.twins || []).length;
    const warn = closed ? " ⚠️ " + closed + " sin abrir: no " + (closed === 1 ? "va" : "van") + " en el texto" + (r.error ? " (" + r.error + ")" : "") + "."
      : r.opened < r.done ? " ⚠️ " + (r.done - r.opened) + " sin abrir" + (r.error ? " (" + r.error + ")" : "") + "."
      : r.error ? " ⚠️ Paré: " + r.error + "." : "";
    const uniq = r.unique != null && r.unique < r.done ? " (" + r.unique + " apuestas distintas: la casa repite tarjetas)" : "";
    msg((stopped ? "Parado. " : r.opened ? "✅ Listo. " : "⚠️ ")
        + (!r.done ? "No hay apuestas en ese rango."
           : known ? r.done + " apuesta" + (r.done === 1 ? "" : "s") + ", " + r.opened + " abierta" + (r.opened === 1 ? "" : "s") + uniq + "."
           : "Apuestas nº " + start + " a " + end + ": " + r.opened + " de " + r.done + " abiertas" + uniq + ".")
        + newOnly + warn + " Copia el texto y pégalo en el bot o en /web (o descárgalo y mándalo al bot). Si algo va mal: 🩺 Copiar informe.");
    buttons([
      ["Copiar", async () => {
        try { await copyText(r.text); copied(r.entries, "✅ Copiado."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        copied(r.entries, "✅ Descargado.");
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
  // The site's own bar of pages, when it says it is one (PokerStars): its «next» only
  // says so to screen readers ("go to next page"), at its right end.
  const pagerButtons = () => {
    const bars = [...document.querySelectorAll('[aria-label*="pagina" i], [aria-label*="página" i], [role=navigation][class*="pagina" i], nav[class*="pagina" i]')].filter((el) => visible(el));
    const bar = bars.reverse().find((el) => [...el.querySelectorAll("button, a")].some((b) => /^\d{1,4}$/.test((b.innerText || "").trim())));
    return bar ? [...bar.querySelectorAll("button, a")] : [];
  };
  function pagerNext() {
    const all = pagerButtons().filter((el) => !leavesPage(el));
    const says = (el) => [el.innerText, el.textContent, el.getAttribute("aria-label"), el.getAttribute("title")].join(" ");
    return all.reverse().find((el) => NEXT_LABEL.test(says(el)) && !/\d/.test(el.innerText || "")) || null;
  }
  function currentPage() {
    for (const cur of document.querySelectorAll('[aria-current="page"], [aria-current="true"]')) {      // (a menu's link has it too)
      if (/^\s*\d{1,4}\s*$/.test(cur.innerText || "") && visible(cur)) return parseInt(cur.innerText, 10);
    }
    for (const el of document.querySelectorAll("button, a, li, span")) {
      const t = (el.innerText || "").trim();
      // «disabled:bg-[--color-page-active]» is how it would look, not how it is
      const cls = (typeof el.className === "string" ? el.className : "").split(/\s+/).filter((c) => !/[:[(]/.test(c)).join(" ");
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
  // One page only, with no buttons to turn it: the open bets, or a handful.
  // PokerStars says which its bar of pages is: without it there is one page, whatever other numbers
  // («1 2», a live score) or arrows the page has.
  const onlyPage = (known, page, n) => BOOK === "PokerStars" && page === 1 && !pagerButtons().length && (n < 8 || !!(known && known.server && known.server.all));
  const shortList = (known, page, n) => page === 1 && !pageRow().length && (n < 8 || !!(known && known.server && known.server.all));
  async function findNext() {
    const bar = pagerNext();
    if (bar) return bar;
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
      autoDone({ loose: texts.length && !entries.length ? text : "", stopped, reached: !!f.reached, ended: !!f.ended,
        error: f.error || "", none: !!f.none, wrong: !!f.wrong, shut: f.shut || [], twins: f.twins || [], reason, entries });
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
        try { await copyText(text); copied(entries, "✅ Copiado."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        copied(entries, "✅ Descargado.");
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

  // Two tabs side by side, "Abiertas | Resueltas" as each casa calls them. Both,
  // together, or it isn't the tabs (a bet's own state also reads "En curso").
  const TAB_OPEN = /^(mis\s+)?(apuestas\s+)?(abiertas|en curso|pendientes|activas)(\s+apuestas)?\s*\(?\d*\)?$/i;
  const TAB_DONE = /^(mis\s+)?(apuestas\s+)?(finalizadas|liquidadas|resueltas|cerradas|asentadas|terminadas|(?:reci[eé]n |[uú]ltimas )?saldadas)(\s+apuestas)?\s*\(?\d*\)?$/i;
  // The casa's own menu, when its marks are known (Luckia): there with no bets in
  // sight too, and whatever it calls the open ones (`open`: null if it has none).
  function menuTabs() {
    if (!SITE || !SITE.menu) return null;
    let all = [...document.querySelectorAll(SITE.menu)];
    if (all.some(visible)) all = all.filter(visible);
    const word = (el) => plain(el.textContent);
    const done = all.find((el) => el.matches(SITE.done)) || all.find((el) => TAB_DONE.test(word(el)));
    if (!done) return null;
    const rest = all.filter((el) => el !== done);
    return { open: rest.find((el) => TAB_OPEN.test(word(el))) || rest.find((el) => /__(open|pending|active)/i.test(el.className)) || (rest.length === 1 ? rest[0] : null), done };
  }
  function listTabs() {
    const own = menuTabs();
    if (own) return own;
    const els = [];
    for (const el of document.body.getElementsByTagName("*")) {
      if (SKIP_TAGS.test(el.tagName) || el.childElementCount > 3 || panelHost.contains(el)) continue;
      const raw = el.textContent;
      if (!raw || raw.length > 60) continue;
      const t = plain(el.innerText);
      const which = TAB_OPEN.test(t) ? "open" : TAB_DONE.test(t) ? "done" : null;
      if (which && visible(el) && !el.closest(NATIVE)) els.push({ el, which });
    }
    for (const o of els) {
      if (o.which !== "open") continue;
      for (let box = o.el.parentElement, up = 0; box && up < 6 && (box.innerText || "").length < 200; box = box.parentElement, up++) {
        const d = els.find((x) => x.which === "done" && box.contains(x.el));
        if (d) return { open: o.el, done: d.el };
      }
    }
    return null;
  }

  // the page says this tab is NOT the one it shows
  const offTab = (el) => { const n = el.closest("[data-active-tab],[aria-selected]"); return !!n && (n.getAttribute("data-active-tab") || n.getAttribute("aria-selected")) === "false"; };
  // The list on the page is the other one: its cards say so, or its tabs do.
  function otherList(which, sig) {
    const st = scan(sig).map((it) => cardState(it.card.innerText || ""));
    if (st.length && st.every((x) => x === (which === "open"))) return true;
    const t = listTabs();
    return !!t && !!t.open && offTab(t[which]) && !offTab(t[which === "open" ? "done" : "open"]);
  }
  // the tab we are on, when the page marks it
  function tabOn(el) {
    if (offTab(el)) return false;
    for (let n = el, k = 0; n && k < 3; n = n.parentElement, k++) {
      if (n.getAttribute("aria-selected") === "true" || n.getAttribute("data-active-tab") === "true" || n.getAttribute("aria-current")) return true;
      if (/(^|[\s_-])(active|selected|current)([\s_-]|$)/i.test(typeof n.className === "string" ? n.className : "")) return true;
      if (n.parentElement && n.parentElement.childElementCount > 1) break;
    }
    return false;
  }

  window.__betTracker = {
    version: VERSION,
    dispose() { state.stop = true; clearBadges(); panelHost.remove(); },
    // ── «📥 Leer apuestas» (leer.js) ──
    info() { return { book: BOOK, host, top: topHost }; },
    // the bets this page shows, the way `mode` reads them (0: not loaded yet, or none)
    async probe(mode) {
      mode = realMode(mode);
      if (mode === "flat") return flatCards().length;
      if (mode === "pages") return segments(pageText()).length || ((listRoot().innerText || "").match(MONEY) || []).length;
      return scan(await storageGet("sig:" + host)).length;
    },
    // The list says there is nothing in it (no open bets now).
    // («La sección Mis Apuestas está vacía», PokerStars; an empty bet slip isn't that)
    empty() { return /(mis apuestas|apuestas (abiertas|cerradas|resueltas)|historial)[^.\n]{0,30} est[áa]n? vac[ií][ao]s?|no (tienes|hay|se han encontrado|has realizado)[^.\n]{0,40}(apuestas|tickets|boletos)|sin (apuestas|tickets|boletos)|ning[uú]n(a apuesta| ticket| boleto)/i.test(document.body.innerText || ""); },
    // its lists' menu is there (the bets may not be: that list is empty, or still loading)
    menu() { return !!menuTabs(); },
    // The tabs of the bets' list: goes to the open ones or to the settled ones.
    async tab(which) {
      const t = listTabs();
      if (!t || !t[which]) return { found: false, done: !!t };
      const el = t[which], sig = await storageGet("sig:" + host);
      let before = pageText();
      const other = () => otherList(which, sig);
      // the old list may stay a while after the click
      const gone = async (ms) => { for (let w = 0; w < ms && other(); w += 250) await sleep(250); return !other(); };
      const beside = t[which === "open" ? "done" : "open"];
      if (tabOn(el) && !(beside && tabOn(beside)) && !other()) return { found: true, moved: false };
      synthClick(clickable(el));
      let moved = await waitChange(before, 4000);
      if (!(await gone(4000)) || !moved) {
        before = pageText();
        if (await realClick((listTabs() || t)[which] || el)) moved = (await waitChange(before, 5000)) || moved;
        await gone(4000);
      }
      return { found: true, moved, wrong: other() };
    },
    stop() { state.stop = true; },
    // «📥 Leer y guardar»: the bets the tracker lacks and the ones that settled,
    // down to where nothing can have changed. `known`: the tracker's answer
    // (/api/ext/known); `all`: the open bets' list, read whole.
    async auto(mode, opts = {}) {
      if (auto) return { error: "ya estaba leyendo esta página" };
      mode = realMode(mode);
      // asked for the open ones and this is the list of the settled ones: not read
      if (opts.all && mode !== "pages" && mode !== "flat" && otherList("open", await storageGet("sig:" + host))) {
        return { cards: [], seen: [], shut: [], twins: [], wrong: true };
      }
      return new Promise((resolve) => {
        auto = { resolve, seen: new Set(), server: Object.assign({ tickets: [] }, opts.known, { all: !!opts.all }) };
        autoLast = null;
        const fn = ["run", "pages", "openPages", "flat"].includes(mode) ? mode : "run";
        Promise.resolve(window.__betTracker[fn]({ newOnly: true }))
          .catch((e) => autoDone({ error: String((e && e.message) || e), entries: [] }));
      });
    },
    // The tracker answered for these: remembered here too, only for the casas
    // that print no reference (it can't recognise them).
    async commit(keys) {
      if (needsRef()) return 0;
      const ok = new Set(keys || []), e = (autoLast || []).filter((x) => ok.has(x.key));
      if (e.length) await saveMark(e, true);
      return e.length;
    },
    async run(opts = {}) {
      if (IS888 || onPage(FLAT_SEL).length && !listed()) return window.__betTracker.flat(opts);     // whole cards: nothing to open
      curMode = "run";
      const known = opts.newOnly ? await loadMark() : undefined;
      // new ones: from the top until one already copied (the first time,
      // without a mark, the usual "Cuántas")
      const srv = known && known.server;
      const start = known !== undefined ? 1 : Math.max(1, parseInt(opts.start, 10) || 1);
      const count = known ? (checking() ? 5000 : 300) : Math.max(1, parseInt(opts.count, 10) || 20);
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([STOP]);
      if (srv && srv.check) msg("🔎 Mirando tus apuestas " + (srv.all ? "abiertas" : "resueltas") + " una a una, sin guardar nada…");
      else if (srv) msg(srv.all ? "Leyendo tus apuestas abiertas…" : "Buscando las que le faltan al tracker…");
      else if (known !== undefined) msg(known ? "Buscando las apuestas nuevas" + since(known) + "…"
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
      const total = known ? (checking() ? 500 : known.server ? 60 : 30) : Math.max(1, parseInt(opts.pages, 10) || 5);
      const shut = flags.shut = [], twins = flags.twins = [];
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([STOP]);
      const sig = await storageGet("sig:" + host);
      const t0 = Date.now();
      const texts = [], entries = [];
      const met = new Set();                                          // references seen
      let reason = "", done = 0, opened = 0, reached = false, lastSig = null, prev = null;
      for (let i = 1; i <= total && !state.stop; i++) {
        await waitChange("", 600);                                    // let the page finish rendering
        const list = scan(sig), n = list.length;
        if (!n) { if (i === 1) flags.none = true; else flags.ended = true; reason = i === 1 ? "no encuentro apuestas que abrir: usa «🎯 Enseñar el botón de desplegar»" : "la página " + i + " no tiene apuestas"; break; }
        // "Ver más" keeps the ones there and adds more below: only those are new
        const from = prev && list[0].key === prev.first && n > prev.n ? prev.n + 1 : 1;
        prev = { first: list[0].key, n, keys: list.map((x) => x.key).join("\n") };
        msg("Página " + i + (known ? "" : " de " + total) + ": abriendo sus " + (n - from + 1) + " apuestas…");
        const r = await harvest(sig, from, n - from + 1, t0, known || null);
        lastSig = r.sig = sig;
        // The next page's cards may look like this one's until they are opened (the
        // same stakes): what tells whether it is another page is their references.
        const refs = r.refs || [], again = i > 1 && refs.length && refs.every((x) => met.has(x));
        refs.forEach((x) => met.add(x));
        if (again) { flags.ended = true; reason = "no han salido más apuestas: era la última"; break; }
        done += r.done; opened += r.opened;
        const body = (r.text || "").replace(/^BETTRACKER_CASA:.*\n\n/, "").trim();
        if (body) texts.push(body);
        entries.push(...(r.entries || []));
        shut.push(...(r.shut || []));
        twins.push(...(r.twins || []));
        if (r.error) { reason = flags.error = r.error; break; }
        if (known && r.stopAt != null) { reached = flags.reached = true; reason = "hasta las que ya copiaste"; break; }
        if (i === total) { if (known) reason = "⚠️ no he llegado a ninguna que ya copiaras en " + total + " páginas"; break; }
        const before = pageText();
        if (onlyPage(known, i, n)) { flags.ended = true; reason = "era la última página"; break; }
        const next = await findNext();
        if (!next || isDisabled(next)) {
          flags.ended = !!next || lastNumbered() || shortList(known, i, n);
          reason = flags.ended ? "era la última página" : "no encuentro el botón de página siguiente: usa «🎯 Enseñar el botón «página siguiente»»";
          break;
        }
        if (next.__btPage) pageHint = next.__btPage;
        logLine("paso de página: pulso «" + ((next.innerText || next.textContent || next.getAttribute("aria-label") || "").trim().slice(0, 20)) + "»"
                + (next.__btPage ? " (la " + next.__btPage + ")" : ""));
        // two pages of closed cards can read the same word for word: also turned
        // when the cards are others, or the page's number is
        const cards = list.map((x) => x.card), num = currentPage();
        next.click();
        if (!(await waitChange(before, 5000)) && !cards.some((c) => !c.isConnected) && currentPage() === num) {
          if (!(await realClick(next)) || !(await waitChange(before, 8000))) { reason = "la página no cambió al pasar: puede que fuera la última"; break; }
        }
        // the list may hide while the next page loads: wait for its bets, the
        // new ones (another first one, or more of them after "Ver más")
        let fresh = false;
        for (let w = 0; w < 60 && !state.stop; w++) {
          const l = scan(sig);
          if (l.length && (l.map((x) => x.key).join("\n") !== prev.keys || l.length > prev.n)) { fresh = true; break; }
          if (l.length && w >= 10) break;              // there, and all alike: the references will tell
          await sleep(200);
        }
        logLine(fresh ? "página nueva con " + scan(sig).length + " apuestas" : "tras pasar, siguen las mismas apuestas");
        window.scrollTo(0, 0);
      }
      try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {}
      if (shut.length + twins.length) reason = (reason ? reason + "; " : "") + "⚠️ " + (shut.length + twins.length) + " sin abrir, fuera del texto";
      else if (opened < done) reason = (reason ? reason + "; " : "") + "⚠️ " + (done - opened) + " sin abrir";
      if (known === null && !reached) reason = (reason ? reason + "; " : "") + "primera copia en esta web: desde ahora me acuerdo de dónde llegué";
      flags.first = known === null;
      finishPages(texts, state.stop, reason, entries, [reportButton(lastSig)]);
    },

    // Sportium, Paf, Speedybet, Retabet: the cards of the list, read as they are (nothing to open).
    // Going down: if the list loads more as you scroll, it scrolls to them
    // (Sportium: only scrolling, no clicks). New only: from the top until one already
    // copied, as on the other casas.
    async flat(opts = {}) {
      curMode = "flat";
      flags = {};
      const known = opts.newOnly ? await loadMark() : undefined;
      state.stop = false;
      clearBadges();
      showPanel();
      buttons([STOP]);
      runLog = []; runT0 = Date.now();
      if (!flatCards().length && listed()) return window.__betTracker.run(opts.newOnly ? opts : { start: 1, count: scan().length });
      if (!flatCards().length) {
        if (auto) { flags.none = true; finishPages([], false, "", []); return; }
        msg("No encuentro apuestas en esta página. Abre «Mis apuestas» (o «Historial de apuestas completo»), espera a que salgan y vuelve a pulsar.");
        buttons([reportButton(null), ["Cerrar", closePanel]]);
        return;
      }
      msg(checking() ? "🔎 Mirando la lista, sin guardar nada…" : known ? "Buscando las apuestas nuevas" + since(known) + "…" : "Copiando las apuestas de la lista…");
      const walk = known ? walker(known) : null;
      const inOpen = !!(known && known.server && known.server.all);
      const texts = [], entries = [], seen = new Set(), half = new Map();
      let reached = false, skipped = 0, waits = 0, wheel = false;
      const unfolds = !checking() || !!known.server.odd;     // «Comprobar» only needs their reference
      foldFails = 0;
      for (let round = 0; round < (checking() ? 400 : 40) && !state.stop; round++) {
        const cards = flatCards();
        for (const card of cards) {
          if (state.stop) break;
          if (!card.isConnected) continue;             // drawn again meanwhile: the next time round
          let t = flatText(card);
          const e = describe(t, inOpen), key = e.key;
          if (seen.has(key)) continue;                 // the same card again (the list redrawn)
          if (whole && !isWhole(t)) {                  // still being drawn: the next time round
            half.set(card, t);
            continue;
          }
          half.delete(card);
          seen.add(key);
          if (walk) {
            const d = walk(e);
            if (d === "stop") { reached = true; break; }
            if (d === "skip") { skipped++; continue; }
          }
          if (unfolds) {
            if (card.matches(COUPON) && texts.length % 10 === 9) msg("Abriendo cada apuesta para ver su deporte: voy por " + (texts.length + 1) + "…");
            t = e.text = await unfold(card, t);
          }
          texts.push(t);
          entries.push(e);
        }
        logLine("vuelta " + (round + 1) + ": " + cards.length + " tarjetas, " + texts.length + " copiadas");
        if (reached) break;
        // more below? down to the last card, and wait a moment for new ones
        const n = cards.length;
        cards[n - 1].scrollIntoView({ block: "end" });
        let more = false;
        // more cards, or others in their place (lists that take away the ones above)
        const come = async (ms) => {
          for (let w = 0; w < ms && !more && !state.stop; w += 200) {
            await sleep(200);
            const now = flatCards();
            more = now.length > n || now.some((c) => { const t = flatText(c); return !seen.has(cardKey(t)) && (!whole || isWhole(t)); });
          }
          return more;
        };
        if (!(await come(600))) { await toEnd(); await come(1600); }
        if (!more && [...half.keys()].some((c) => c.isConnected) && waits++ < 3) continue;
        if (!more && (whole || IS888)) {               // «Mostrar más», or the next page
          const next = await findNext();
          if (next && !isDisabled(next)) {
            if (next.__btPage) pageHint = next.__btPage;
            msg("Voy por " + (texts.length + skipped) + " apuestas…");
            next.click();
            await come(6000);
          }
        }
        // in a frame (Speedybet) what scrolls may be the page around it; at last, a real turn of the wheel
        if (!more && window !== window.top) {
          for (const how of ["la página de fuera", "la rueda del ratón"]) {
            const last = flatCards().pop();
            if (more || !last || state.stop) break;
            const r = last.getBoundingClientRect();
            const res = await chrome.runtime.sendMessage(/rueda/.test(how) ? { trustedWheel: { x: r.left + r.width / 2, y: r.top + r.height / 2, dy: 3000 } } : { outerEnd: Math.max(1, Math.round(r.bottom)) })
              .catch((e) => ({ ok: false, error: String(e) }));
            wheel = wheel || /rueda/.test(how);
            await come(res && res.ok ? 2500 : 0);
            logLine("bajo con " + how + ": " + (more ? "cargan más" : res && res.ok ? "nada nuevo" : (res && res.error) || "no puedo"));
          }
        }
        if (!more) { flags.ended = true; break; }
      }
      if (wheel) chrome.runtime.sendMessage({ trustedDone: true }).catch(() => {});
      flags.shut = [...half].filter(([c]) => c.isConnected).map(([, t]) => t);
      // Sportium: these are only the last ones settled; the rest, in the whole history
      const all = SITE && SITE.open && walk && !inOpen && !reached && !state.stop && onPage('[data-testid="ta-betHistoryButton"]')[0];
      if (all) {
        const have = new Map();
        for (const card of flatCards()) have.set(taSig(card), (have.get(taSig(card)) || []).concat(flatText(card)));
        flags.ended = false;
        msg("Sigo en «Historial de apuestas completo»…");
        synthClick(all);
        for (let w = 0; w < 80 && !listed(); w++) await sleep(100);
        if (!listed()) flags.error = "no se abre «Historial de apuestas completo»: ábrelo tú y vuelve a leer";
        else {
          const r = await harvest(null, 1, checking() ? 5000 : 300, Date.now(), known, have);
          for (const e of r.entries) if (!entries.some((x) => x.key === e.key)) { entries.push(e); texts.push(e.text); }
          skipped = r.skipped || 0;
          reached = r.stopAt != null;
          flags.ended = !!r.end;
          flags.error = r.error || "";
          flags.shut.push(...r.shut);
          flags.twins = r.twins;
        }
      }
      window.scrollTo(0, 0);
      let reason = known === null ? "primera copia en esta web: desde ahora me acuerdo de dónde llegué"
        : known && !texts.length ? "no hay apuestas nuevas ni resueltas" + since(known) : "";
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
      const total = known ? (checking() ? 500 : known.server ? 60 : 30) : Math.max(1, parseInt(opts.pages, 10) || 5);
      const inOpen = !!(known && known.server && known.server.all);
      state.stop = false;
      showPanel();
      buttons([STOP]);
      const texts = [], entries = [];
      const walk = known ? walker(known) : null;
      const unfolds = !checking() || !!known.server.odd;             // «Comprobar» only needs their reference
      iconFails = 0;
      const met = new Set();                                         // references seen on the pages before
      const day = (at) => at.slice(8, 10) + "/" + at.slice(5, 7);
      let voy = "";                                                  // how far down it is
      let reason = "", reached = false, skipped = 0;
      let before = pageText();
      for (let i = 1; i <= total && !state.stop; i++) {
        msg((checking() ? "🔎 Mirando la página " : known ? "Buscando las nuevas" + since(known) + ": página " : "Copiando la página ") + i + voy
            + (known ? "…" : " de " + total + "…"));
        await waitChange("", 600);                                    // let it finish rendering
        before = pageText();
        let segs = segments(before);
        // A page with nothing but bets already seen: it didn't turn, or this is
        // the last one with its button still there.
        if (i > 1 && segs.length && segs.every((x) => met.has(x.key))) {
          let turned = false;                                         // still loading, perhaps
          for (let w = 0; w < 15 && !turned && !state.stop; w++) {
            await sleep(200);
            before = pageText();
            segs = segments(before);
            turned = segs.length > 0 && !segs.every((x) => met.has(x.key));
          }
          if (!turned) {
            flags.ended = lastNumbered() || !pageRow().length;
            reason = flags.ended ? "no salen más apuestas: era la última" : "la página no cambia al pasar";
            logLine("página repetida: paro");
            break;
          }
        }
        const fresh = segs.filter((x) => !met.has(x.key));            // «Ver más» leaves the ones above
        segs.forEach((x) => met.add(x.key));
        // Asked for the open bets and a whole page is settled: it is the other list
        if (inOpen && segs.length >= 3 && segs.every((x) => stateLine(x.text) === true)) {
          flags.wrong = true;
          reason = "esta lista no es la de abiertas";
          logLine("lista equivocada: todas resueltas");
          break;
        }
        if (known && known.server && fresh.length && fresh[fresh.length - 1].placed) {
          voy = " (voy por el " + day(fresh[fresh.length - 1].placed) + ")";
        }
        if (walk && segs.length) {                                    // only the new and the newly settled
          const part = [];
          for (const x of fresh) {
            if (inOpen) x.settled = stateLine(x.text) === true;
            const d = walk(x);
            if (d === "stop") { reached = true; break; }
            if (d === "take") {
              if (unfolds) x.text = await openCombined(x);
              part.push(x.text);
              if (!entries.some((e) => e.key === x.key)) entries.push(x);
            }
            else skipped++;
          }
          if (part.length) texts.push(part.join("\n"));
          if (reached) {
            reason = (texts.length ? "hasta las que ya copiaste" : "no hay apuestas nuevas ni resueltas desde tu última copia")
              + (skipped ? "; me salto " + skipped + " que ya tenías" : "");
            break;
          }
        } else if (known && known.server && needsRef()) {   // no bets here, or not loaded: nothing to hand over
          if (i === 1) flags.none = true; else flags.ended = true;
          break;
        } else {
          let whole = before;
          for (const x of [...segs].reverse()) {                      // (from the end: the positions above stay)
            const t = !state.stop && fresh.includes(x) ? await openCombined(x) : x.text;
            if (t !== x.text) { whole = whole.slice(0, x.start) + t + "\n" + whole.slice(x.end); x.text = t; }
          }
          texts.push(whole);
          entries.push(...fresh);
          if (known && known.server && i >= 5) break;       // no references to know where to stop
        }
        if (i === total) { if (known) reason = "⚠️ no he llegado a ninguna que ya copiaras en " + total + " páginas"; break; }
        const next = await findNext();
        if (!next || isDisabled(next)) {
          flags.ended = !!next || lastNumbered() || shortList(known, i, segs.length);
          reason = flags.ended ? "era la última" : "no encuentro el botón de página siguiente: usa «🎯 Enseñar el botón siguiente»";
          break;
        }
        if (next.__btPage) pageHint = next.__btPage;
        before = pageText();                                          // (with the cards opened)
        next.click();                                                 // script click first…
        if (!(await waitChange(before, 5000))) {
          // …and a real one if the site ignored it
          if (!(await realClick(next)) || !(await waitChange(before, 8000))) {
            flags.ended = lastNumbered() || !pageRow().length;
            reason = "la página no cambió al pasar: puede que fuera la última";
            break;
          }
        }
        window.scrollTo(0, 0);
      }
      try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {}
      if (walk && !texts.length) reason = "no hay apuestas nuevas ni resueltas" + since(known)
        + (skipped ? "; me salto " + skipped + " que ya tenías" : "");
      if (known === null && !reached) reason = (reason ? reason + "; " : "") + "primera copia en esta web: desde ahora me acuerdo de dónde llegué";
      flags.reached = reached;
      flags.first = known === null;
      if (!texts.length && !segments(pageText()).length && !reached) flags.none = true;
      finishPages(texts, state.stop, reason, entries);
    },
  };
})();
