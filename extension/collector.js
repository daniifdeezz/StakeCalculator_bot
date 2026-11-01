// Runs inside the bookmaker's page (injected by the popup on demand).
// It doesn't depend on the site's HTML: it finds controls by the text a
// person reads ("Mostrar más"...), or by a toggle the user taught it with one
// click, clicks them like you would, and hands over the page text.
// Everything happens in an on-page panel, so closing the popup loses nothing.
(() => {
  if (window.__betTracker) return;                  // already injected in this page

  const LOAD_MORE = /^\s*(mostrar|ver|cargar)\s+m[aá]s(\s+apuestas)?\s*$|^\s*(load|show)\s+more\s*$/i;
  const EXPAND = new RegExp(
    "^\\s*((mostrar|ver)\\s+(m[aá]s\\s+)?(la\\s+)?(informaci[oó]n|detalles?|info)(\\s+de\\s+(la\\s+)?(selecci[oó]n|apuesta))?" +
    "|detalles?(\\s+de\\s+(la\\s+)?apuesta)?|m[aá]s\\s+informaci[oó]n" +
    "|show\\s+(selection\\s+)?(details|info(rmation)?)|details)\\s*$", "i");
  const COLLAPSE = /^\s*(ocultar|hide|cerrar)\b/i;
  const MAX_MS = 10 * 60 * 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const host = location.hostname.replace(/^www\./, "");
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
  const closePanel = () => panelHost.remove();

  // ── finding controls ─────────────────────────────────────────────────────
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
  // What to click for a target: if it's an icon (svg/path), the element
  // holding it; then the nearest real control, or the nearest element the
  // site styles as clickable.
  function clickable(el) {
    let n = el.closest("svg") ? (el.closest("svg").parentElement || el) : el;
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
      aria: t.hasAttribute("aria-expanded"),
    };
  }
  function bySignature(sig, includeOpen = false) {
    const sel = sig.tag + sig.classes.map((c) => "." + CSS.escape(c)).join("");
    let found = [...document.querySelectorAll(sel)].filter((el) => visible(el) && !navigates(el));
    if (!sig.classes.length && sig.text) found = found.filter((el) => (el.innerText || "").trim() === sig.text);
    if (includeOpen) return found;
    return found.filter((el) => {
      if (el.getAttribute("aria-expanded") === "true") return false;          // already open
      return !COLLAPSE.test((el.innerText || "").trim());
    });
  }
  const storageGet = (k) => new Promise((r) => chrome.storage.local.get(k, (v) => r(v[k])));
  const storageSet = (k, v) => new Promise((r) => chrome.storage.local.set({ [k]: v }, r));

  // ── dates seen on the page (to stop loading at the "Desde" date) ─────────
  const MONTHS = { ene: 0, jan: 0, feb: 1, mar: 2, abr: 3, apr: 3, may: 4, jun: 5, jul: 6, ago: 7, aug: 7,
                   sep: 8, set: 8, oct: 9, nov: 10, dic: 11, dec: 11 };
  // Dates written in a text, in reading order.
  function datesIn(text) {
    const out = [];
    const add = (y, m, d, at) => {
      const dt = new Date(+y, m, +d);
      if (!isNaN(dt) && +y >= 2000 && +y <= 2100) out.push([at, dt]);
    };
    for (const x of text.matchAll(/\b(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{4})\b/g)) add(x[3], +x[2] - 1, x[1], x.index);
    for (const x of text.matchAll(/\b(\d{1,2})(?:\s+de)?[\s-]+([a-záé]{3})[a-záé]*\.?(?:\s+de)?[\s-]+(\d{4})\b/gi)) {
      const m = MONTHS[x[2].toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")];
      if (m !== undefined) add(x[3], m, x[1], x.index);
    }
    return out.sort((a, b) => a[0] - b[0]).map((p) => p[1]);
  }
  function oldestDate(text) {
    const all = datesIn(text);
    return all.length >= 3 ? new Date(Math.min(...all)) : null;
  }
  const ymd = (d) => d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");

  function scrollables() {
    const out = [document.scrollingElement || document.documentElement];
    for (const el of document.querySelectorAll("main, section, div")) {
      if (el.scrollHeight > el.clientHeight + 200 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) out.push(el);
    }
    return out;
  }

  // A click the way a mouse does it (some sites listen to pointer/mouse
  // down/up rather than "click").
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

  // Wait until an element stops moving (smooth scrolling, cards still opening).
  async function settle(el) {
    let last = null;
    for (let k = 0; k < 15; k++) {
      const top = el.getBoundingClientRect().top;
      if (last !== null && Math.abs(top - last) < 1) return;
      last = top;
      await sleep(60);
    }
  }

  // A real mouse click, through the browser's debugger (the extension's
  // background page), for sites that ignore clicks made by scripts. It only
  // clicks once the target itself is under the pointer.
  async function trustedClick(t) {
    for (let attempt = 0; attempt < 3; attempt++) {
      if (!t.isConnected) return false;
      t.scrollIntoView({ block: "center", behavior: "instant" });
      await settle(t);
      const r = t.getBoundingClientRect();
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      const hit = document.elementFromPoint(x, y);
      if (hit && (hit === t || t.contains(hit) || hit.contains(t))) {
        const res = await chrome.runtime.sendMessage({ trustedClick: { x, y } });
        if (!res || !res.ok) throw new Error((res && res.error) || "sin respuesta");
        return true;
      }
      window.scrollBy(0, -120);                       // something covers it (a sticky header...)
      await sleep(150);
    }
    return false;
  }

  // ── each bet is known by its content, not by its HTML element: sites
  //    re-render cards (new elements) while details load, and a toggle that
  //    looks new must not be clicked again (it would close the bet). ────────
  const OPENED = /^\s*(ocultar|hide|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci[oó]n|detalles?|info|selecci[oó]n)/i;
  const TOGGLE_WORDS = /(mostrar|ocultar|ver|hide|show|cerrar)\s+(la\s+)?(m[aá]s\s+)?(informaci|detall|info|selecci)/i;

  function cardOf(t) {
    let n = t;
    for (let up = 0; up < 8 && n.parentElement && n.parentElement !== document.body; up++) {
      n = n.parentElement;
      const text = n.innerText || "";
      if (text.length > 2500) break;
      if (/@\s*\d|\d+[.,]\d{2}\s*€/.test(text)) return n;          // a block with odds or money: the bet
    }
    return t.parentElement || t;
  }
  // The bet's own text BEFORE its toggle (status, odds, selection, stake):
  // it doesn't change when the details open below it.
  function headOf(card, toggle) {
    let text = "";
    try {
      const r = document.createRange();
      r.setStart(card, 0);
      r.setEndBefore(toggle);
      text = r.toString();
    } catch (_) {}
    if (!text.trim()) {
      const all = card.innerText || "";
      const cut = all.search(TOGGLE_WORDS);
      text = cut > 0 ? all.slice(0, cut) : all;
    }
    return text.replace(/\s+/g, " ").trim().slice(0, 160);
  }

  // Every toggle on the page with its bet's key and whether it's open.
  function scan(sig) {
    let items = byText(EXPAND).map((el) => ({ el, open: false }));
    if (!items.length && sig) {
      items = bySignature(sig, true).map((el) => ({ el, open: el.getAttribute("aria-expanded") === "true" }));
    } else {
      items = items.concat(byText(OPENED).map((el) => ({ el, open: true })));
    }
    items.sort((a, b) => (a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
    const seen = {};
    for (const it of items) {
      it.card = cardOf(it.el);
      const h = headOf(it.card, it.el);
      seen[h] = (seen[h] || 0) + 1;
      it.key = h + "#" + seen[h];                      // two identical bets: #1 and #2
    }
    return items;
  }

  function olderThan(card, since) {
    const d = since && datesIn(card.innerText || "")[0];
    return !!(d && d < since);
  }

  // Load and open in rounds, one bet at a time: open the first bet not tried
  // yet, wait until it's really open, check the oldest date now visible, and
  // only when nothing is left to open load more — until "Desde".
  async function harvest(sig, opts, t0, since) {
    const res = { found: 0, opened: 0, trusted: false, error: "", reached: false };
    const tried = new Map();           // key -> { tries, opened, len }
    let probes = 0, idle = 0, lastLen = document.body.innerText.length;

    const isOpenNow = (items, key) => items.some((it) => it.key === key && (it.open
      || (sig && tried.get(key) && (it.card.innerText || "").length > tried.get(key).len + 20)));

    async function waitOpen(key, ms) {
      for (let waited = 0; waited < ms; waited += 150) {
        await sleep(150);
        if (isOpenNow(scan(sig), key)) return true;
      }
      return false;
    }

    try {
      while (!state.stop && Date.now() - t0 < MAX_MS) {
        const items = scan(sig);
        for (const it of items) {                      // opened meanwhile (slow details)
          const s = tried.get(it.key);
          if (s && !s.opened && isOpenNow([it], it.key)) { s.opened = true; res.opened++; }
        }
        const next = items.find((it) => !it.open && !olderThan(it.card, since) && (() => {
          const s = tried.get(it.key);
          return !s || (!s.opened && s.tries < 2);
        })());

        if (next) {
          let s = tried.get(next.key);
          if (!s) { s = { tries: 0, opened: false, len: 0 }; tried.set(next.key, s); res.found++; }
          s.tries++;
          s.len = (next.card.innerText || "").length;
          let clicked = true;
          if (res.trusted) clicked = await trustedClick(next.el);
          else synthClick(next.el);                    // no scrolling: it would make the site load more
          if (clicked && await waitOpen(next.key, res.trusted ? 4000 : 1500)) {
            if (!s.opened) { s.opened = true; res.opened++; }
          } else if (!res.trusted && ++probes >= 2 && !res.opened) {
            res.trusted = true;                        // the site ignores script clicks
            for (const v of tried.values()) v.tries = 0;   // try those again, for real
            msg("Esta web no hace caso a los clics simulados: paso a clics reales (Brave avisará de la depuración)…");
          }
          msg("Desplegando apuestas… " + res.opened + " de " + res.found);
          // Newest first: once the bet just opened is older than "Desde", the
          // rest are too. (Its own date: other, older rows may already show
          // theirs while bets in range are still closed.)
          if (since) {
            const now = scan(sig).find((it) => it.key === next.key);
            if (now && olderThan(now.card, since)) { res.reached = true; break; }
          }
          continue;
        }

        const oldest = oldestDate(document.body.innerText);
        if (since && oldest && oldest < since) { res.reached = true; break; }      // reached "Desde"
        if (opts.loadMore === false) break;
        const more = byText(LOAD_MORE);
        for (const b of more) b.click();
        for (const sc of scrollables()) sc.scrollTop = sc.scrollHeight;            // lists that load on scroll
        await sleep(more.length ? 1500 : 1000);
        const len = document.body.innerText.length;
        idle = len === lastLen && !more.length ? idle + 1 : 0;
        lastLen = len;
        if (idle >= 3) break;                          // nothing more to load
        msg("Cargando más apuestas… (" + res.opened + " desplegadas"
            + (oldest ? ", llegando al " + oldest.toLocaleDateString("es-ES") : "") + ")");
      }
    } catch (e) {
      res.error = String(e.message || e);
    }
    if (res.trusted) { try { await chrome.runtime.sendMessage({ trustedDone: true }); } catch (_) {} }
    return res;
  }

  function collectText(since) {
    panelHost.style.display = "none";
    const root = document.querySelector("main") || document.body;
    const text = root.innerText.replace(/\n{3,}/g, "\n\n").trim();
    panelHost.style.display = "";
    const head = since ? "BETTRACKER_DESDE: " + ymd(since) + "\n" : "";     // local date, not UTC
    return head + text;
  }

  function finish(text, r, stopped) {
    window.__betTracker.lastText = text;
    window.scrollTo(0, 0);
    const how = r.found ? "Desplegadas " + r.opened + " de " + r.found : "Sin desplegables";
    const warn = r.found && r.opened < r.found
      ? " ⚠️ Algunas no se abrieron" + (r.error ? " (" + r.error + ")" : "") + ": revisa o vuelve a intentarlo." : "";
    msg((stopped && !r.error ? "Parado. " : r.opened ? "✅ Listo. " : "⚠️ ") + how + " · "
        + Math.round(text.length / 1000) + " mil caracteres." + warn
        + " Pégalo en el bot o en /web, o manda el .txt al bot.");
    buttons([
      ["Copiar", async () => {
        try { await navigator.clipboard.writeText(text); msg("✅ Copiado. Ya puedes pegarlo en el bot o en /web."); }
        catch (_) { msg("No se pudo copiar: usa Descargar .txt."); }
      }, true],
      ["Descargar .txt", () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
        a.download = "historial_" + host.split(".")[0] + "_" + new Date().toISOString().slice(0, 10) + ".txt";
        a.click();
      }],
      ["Cerrar", closePanel],
    ]);
  }

  window.__betTracker = {
    async run(opts = {}) {
      state.stop = false;
      showPanel();
      buttons([["Parar", () => { state.stop = true; msg("Parando…"); }]]);
      const t0 = Date.now();
      const since = opts.since ? new Date(opts.since + "T00:00:00") : null;
      const sig = await storageGet("sig:" + host);
      msg(sig ? "Desplegando con el botón que me enseñaste…" : "Desplegando apuestas…");
      const r = await harvest(sig, opts, t0, since);
      if (!r.found && !state.stop) {
        msg("No he encontrado ningún desplegable. Abre la extensión y usa «🎯 Enseñar el botón de desplegar», "
            + "luego vuelve a empezar.");
        buttons([["Copiar igualmente", () => finish(collectText(since), r, false)], ["Cerrar", closePanel]]);
        return;
      }
      await sleep(1000);
      finish(collectText(since), r, state.stop);
    },

    learn() {
      showPanel();
      msg("🎯 Pulsa ahora en el desplegable de UNA apuesta (la flecha o el texto que abre sus detalles).");
      buttons([["Cancelar", () => { document.removeEventListener("click", onClick, true); closePanel(); }]]);
      const onClick = async (e) => {
        if (e.composedPath().includes(panelHost)) return;
        document.removeEventListener("click", onClick, true);
        const sig = signature(e.target);
        await storageSet("sig:" + host, sig);
        const n = bySignature(sig).length;
        msg("✅ Aprendido (" + (sig.text || sig.tag + (sig.classes[0] ? "." + sig.classes[0] : "")) + "). "
            + "Veo " + n + " como ese en la página. Abre la extensión y pulsa Empezar.");
        buttons([["Cerrar", closePanel]]);
      };
      document.addEventListener("click", onClick, true);
    },
  };
})();
