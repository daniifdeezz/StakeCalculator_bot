// OddsHub Stake Cap
// Lee el stake que ya calcula OddsHub ("stake 3.78u"), lo limita al máximo de
// unidades configurado y, si hay valor de unidad en €, añade el importe.
// Solo cambia el texto del número: no mueve ni crea nodos, así no rompe React.

(() => {
  const DEFAULTS = { maxUnits: 2, unitEuros: 0, enabled: true };
  let cfg = { ...DEFAULTS };

  // Lo que escribimos en cada nodo, para distinguir nuestro texto del de la web.
  const written = new WeakMap();
  // Texto original de la web por nodo, para poder restaurarlo.
  const original = new WeakMap();
  const touched = new Set();

  // "1.93u", "0.87 u", "stake 1.4u", "1,5u"
  const STAKE_RE = /(\d+(?:[.,]\d+)?)\s*u\b/i;

  const style = document.createElement("style");
  style.textContent =
    "[data-ohcap='capped']{color:#f5a623!important;font-weight:700!important}";
  (document.head || document.documentElement).appendChild(style);

  function fmtUnits(u) {
    return (Math.round(u * 100) / 100).toString() + "u";
  }

  function fmtEuros(u) {
    const e = u * cfg.unitEuros;
    const rounded = e >= 10 ? Math.round(e) : Math.round(e * 2) / 2;
    return rounded.toString().replace(".", ",") + "€";
  }

  // ¿Este nodo es el número del stake? Debe ser corto y tener "stake" en él
  // o en un antecesor cercano con poco texto (la celda, no la fila entera).
  function isStakeNode(node) {
    const t = node.nodeValue;
    if (!t || t.length > 40 || !STAKE_RE.test(t)) return false;
    if (/stake/i.test(t)) return true;
    let el = node.parentElement;
    for (let i = 0; el && i < 3; i++, el = el.parentElement) {
      const txt = el.textContent || "";
      if (txt.length > 60) return false;
      if (/stake/i.test(txt)) return true;
    }
    return false;
  }

  function apply(node) {
    const current = node.nodeValue;
    if (written.get(node) === current) return; // ya es nuestro texto
    // La web ha (re)escrito el nodo: este es el nuevo original.
    original.set(node, current);
    const m = current.match(STAKE_RE);
    if (!m) return;
    const units = parseFloat(m[1].replace(",", "."));
    if (!isFinite(units)) return;

    const capped = Math.min(units, cfg.maxUnits);
    const isCapped = units > cfg.maxUnits + 1e-9;
    let repl = fmtUnits(capped);
    if (cfg.unitEuros > 0) repl += " · " + fmtEuros(capped);

    const next = current.slice(0, m.index) + repl + current.slice(m.index + m[0].length);
    written.set(node, next);
    touched.add(node);
    if (next !== current) node.nodeValue = next;

    const el = node.parentElement;
    if (el) {
      if (isCapped) {
        el.setAttribute("data-ohcap", "capped");
        el.title = "OddsHub sugería " + fmtUnits(units) + " (limitado a " + cfg.maxUnits + "u)";
      } else if (el.getAttribute("data-ohcap")) {
        el.removeAttribute("data-ohcap");
        el.removeAttribute("title");
      }
    }
  }

  function restoreAll() {
    for (const node of touched) {
      if (!node.isConnected) { touched.delete(node); continue; }
      if (written.get(node) === node.nodeValue && original.has(node)) {
        node.nodeValue = original.get(node);
      }
      written.delete(node);
      const el = node.parentElement;
      if (el && el.getAttribute("data-ohcap")) {
        el.removeAttribute("data-ohcap");
        el.removeAttribute("title");
      }
    }
    touched.clear();
  }

  function scan(root) {
    if (!cfg.enabled || !root) return;
    if (root.nodeType === Node.TEXT_NODE) {
      if (isStakeNode(root)) apply(root);
      return;
    }
    if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        const p = n.parentElement;
        if (p && /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/.test(p.tagName)) return NodeFilter.FILTER_REJECT;
        return isStakeNode(n) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      },
    });
    let n;
    while ((n = walker.nextNode())) apply(n);
  }

  // Agrupa los cambios de la página (llegan muchos por segundo) en un pase por frame.
  const pending = new Set();
  let scheduled = false;
  function schedule(node) {
    pending.add(node);
    if (scheduled) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      const nodes = [...pending];
      pending.clear();
      for (const n of nodes) if (n.isConnected) scan(n);
    });
  }

  const observer = new MutationObserver((muts) => {
    if (!cfg.enabled) return;
    for (const m of muts) {
      if (m.type === "characterData") {
        if (written.get(m.target) !== m.target.nodeValue) schedule(m.target);
      } else {
        for (const n of m.addedNodes) schedule(n);
      }
    }
  });

  function rescanAll() {
    restoreAll();
    scan(document.body);
  }

  function start() {
    observer.observe(document.documentElement, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    scan(document.body);
  }

  function readCfg(raw) {
    const c = { ...DEFAULTS, ...raw };
    c.maxUnits = parseFloat(c.maxUnits);
    if (!(c.maxUnits > 0)) c.maxUnits = DEFAULTS.maxUnits;
    c.unitEuros = parseFloat(c.unitEuros);
    if (!(c.unitEuros >= 0)) c.unitEuros = 0;
    c.enabled = c.enabled !== false;
    return c;
  }

  try {
    chrome.storage.sync.get(DEFAULTS, (raw) => {
      cfg = readCfg(raw);
      start();
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "sync") return;
      const raw = { ...cfg };
      for (const k in changes) raw[k] = changes[k].newValue;
      cfg = readCfg(raw);
      rescanAll();
    });
  } catch (e) {
    start(); // sin chrome.storage (p. ej. en pruebas): valores por defecto
  }
})();
