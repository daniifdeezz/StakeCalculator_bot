// OddsHub Stake Cap — rewrites the terminal's "stake X.XXu" with min(X.XX, tope).
// Works only on text nodes, so it does not depend on the site's class names
// and never inserts elements into the page's React tree.
(() => {
  'use strict';

  const DEFAULTS = { maxUnits: 2, unitValue: 0, currency: '€', enabled: true };
  let cfg = { ...DEFAULTS };

  // text node -> { original: string, written: string }
  const touched = new Map();

  const STAKE_ONLY_RE = /^\s*stake\s*:?\s*$/i;                      // "stake"
  const STAKE_INLINE_RE = /(stake\s*:?\s*)(\d+(?:[.,]\d+)?)(\s*u\b)/i; // "stake 2.95u"
  const NUM_U_RE = /^(\s*)(\d+(?:[.,]\d+)?)(\s*u\s*)$/i;           // "2.95u"
  const NUM_RE = /^(\s*)(\d+(?:[.,]\d+)?)(\s*)$/;                    // "2.95" (+ "u" node)
  const U_RE = /^\s*u\s*$/i;

  function parseNum(s) {
    return parseFloat(s.replace(',', '.'));
  }

  function fmt(value, sample, decimals = 2) {
    const out = String(parseFloat(value.toFixed(decimals)));
    return sample.includes(',') ? out.replace('.', ',') : out;
  }

  function capText(numStr) {
    const v = parseNum(numStr);
    if (!isFinite(v)) return null;
    const capped = Math.min(v, cfg.maxUnits);
    // Money suffix (" · 20€"), only when a unit value is configured.
    const money = cfg.unitValue > 0 ? ' · ' + fmt(capped * cfg.unitValue, numStr, 1) + cfg.currency : '';
    return { text: fmt(capped, numStr), money, isCapped: v > cfg.maxUnits, original: v };
  }

  function nextTextNodes(walker, n) {
    const out = [];
    while (out.length < n) {
      const t = walker.nextNode();
      if (!t) break;
      if (t.nodeValue.trim() === '') continue;
      out.push(t);
    }
    return out;
  }

  function markParent(node, info) {
    const el = node.parentElement;
    if (!el) return;
    if (info.isCapped) {
      el.setAttribute('data-osc-capped', '1');
      el.title = 'Stake OddsHub: ' + fmt(info.original, '.') + 'u → tope ' + cfg.maxUnits + 'u';
    } else {
      el.removeAttribute('data-osc-capped');
      if (el.title && el.title.startsWith('Stake OddsHub:')) el.removeAttribute('title');
    }
  }

  function writeNode(node, newValue, info) {
    const rec = touched.get(node);
    // If the node still holds our text, keep the site's original for restore.
    const original = rec && rec.written === node.nodeValue ? rec.original : node.nodeValue;
    if (newValue !== node.nodeValue) node.nodeValue = newValue;
    touched.set(node, { original, written: newValue });
    if (info) markParent(node, info);
  }

  function isOurs(node) {
    const rec = touched.get(node);
    return rec && rec.written === node.nodeValue;
  }

  // The site's own text for a node, even if we have rewritten it.
  function siteText(node) {
    return isOurs(node) ? touched.get(node).original : node.nodeValue;
  }

  function scan() {
    if (!cfg.enabled || !document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) =>
        n.parentElement && /^(SCRIPT|STYLE|TEXTAREA|INPUT)$/.test(n.parentElement.tagName)
          ? NodeFilter.FILTER_REJECT
          : NodeFilter.FILTER_ACCEPT,
    });

    let node;
    while ((node = walker.nextNode())) {
      const val = node.nodeValue;
      if (!/stake/i.test(val)) continue;

      // Case 1: "stake 2.95u" in a single text node.
      const m = val.match(STAKE_INLINE_RE);
      if (m) {
        if (isOurs(node)) continue;
        const info = capText(m[2]);
        if (!info) continue;
        writeNode(node, val.replace(STAKE_INLINE_RE, m[1] + info.text + m[3] + info.money), info);
        continue;
      }

      // Case 2: "stake" label followed by the number in later text node(s).
      if (!STAKE_ONLY_RE.test(val)) continue;
      const probe = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      probe.currentNode = node;
      const [a, b] = nextTextNodes(probe, 2);
      if (!a) continue;
      if (isOurs(a)) continue;

      let mm = a.nodeValue.match(NUM_U_RE);
      if (mm) {
        const info = capText(mm[2]);
        if (!info) continue;
        writeNode(a, mm[1] + info.text + mm[3].replace(/\s+$/, '') + info.money, info);
        continue;
      }
      // "2.95" + "u" in separate text nodes: money goes after the "u".
      if (!b || !U_RE.test(siteText(b))) continue;
      mm = a.nodeValue.match(NUM_RE);
      if (!mm) continue;
      const info = capText(mm[2]);
      if (!info) continue;
      writeNode(a, mm[1] + info.text + mm[3], info);
      writeNode(b, siteText(b).replace(/\s+$/, '') + info.money, null);
    }
  }

  function restoreAll() {
    for (const [node, rec] of touched) {
      if (node.isConnected && node.nodeValue === rec.written) {
        node.nodeValue = rec.original;
        const el = node.parentElement;
        if (el) {
          el.removeAttribute('data-osc-capped');
          if (el.title && el.title.startsWith('Stake OddsHub:')) el.removeAttribute('title');
        }
      }
    }
    touched.clear();
  }

  function prune() {
    for (const node of touched.keys()) if (!node.isConnected) touched.delete(node);
  }

  // Throttled rescans driven by DOM mutations (the terminal updates live).
  let pending = false;
  function schedule() {
    if (pending) return;
    pending = true;
    setTimeout(() => {
      pending = false;
      prune();
      scan();
    }, 120);
  }

  function injectStyle() {
    const style = document.createElement('style');
    style.textContent = '[data-osc-capped="1"]{color:#f5a623 !important;font-weight:600;}';
    (document.head || document.documentElement).appendChild(style);
  }

  function applySettings(next) {
    restoreAll();
    cfg = { ...DEFAULTS, ...next };
    const n = Number(cfg.maxUnits);
    cfg.maxUnits = isFinite(n) && n > 0 ? n : DEFAULTS.maxUnits;
    const u = Number(cfg.unitValue);
    cfg.unitValue = isFinite(u) && u > 0 ? u : 0;
    cfg.currency = String(cfg.currency || '').trim().slice(0, 4);
    scan();
  }

  injectStyle();
  new MutationObserver(schedule).observe(document.documentElement, {
    childList: true,
    subtree: true,
    characterData: true,
  });

  if (typeof chrome !== 'undefined' && chrome.storage && chrome.storage.sync) {
    chrome.storage.sync.get(DEFAULTS, applySettings);
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== 'sync') return;
      const next = { ...cfg };
      for (const k of Object.keys(changes)) next[k] = changes[k].newValue;
      applySettings(next);
    });
  } else {
    applySettings({});
  }
})();
