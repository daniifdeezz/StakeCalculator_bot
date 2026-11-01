// Runs inside the bookmaker's page (injected by the popup on demand).
// It doesn't depend on the site's HTML: it finds the controls by the text a
// person reads ("Mostrar más", "Mostrar información de selección"...), clicks
// them like you would, and returns the page text for BetTracker to read.
(() => {
  const LOAD_MORE = /^\s*(mostrar|ver|cargar)\s+m[aá]s(\s+apuestas)?\s*$|^\s*(load|show)\s+more\s*$/i;
  const EXPAND = /^\s*(mostrar|ver)\s+(la\s+)?(informaci[oó]n|detalles?|info)(\s+de\s+(la\s+)?(selecci[oó]n|apuesta))?\s*$|^\s*show\s+(selection\s+)?(details|info(rmation)?)\s*$/i;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function visible(el) {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  }

  // Deepest visible elements whose own text matches (a button may wrap a
  // <span>; we want one target per control, not both).
  function findControls(pattern) {
    const hits = [];
    for (const el of document.querySelectorAll("button, a, [role=button], span, div, p, li")) {
      const text = (el.innerText || "").trim();
      if (!text || text.length > 80 || !pattern.test(text) || !visible(el)) continue;
      if ([...el.children].some((c) => pattern.test((c.innerText || "").trim()))) continue;
      const target = el.closest("button, a, [role=button]") || el;
      if (navigates(target)) continue;         // never leave the page (a promo's "Ver más"...)
      hits.push(target);
    }
    return [...new Set(hits)];
  }

  function navigates(el) {
    const a = el.closest("a[href]");
    if (!a) return false;
    const href = a.getAttribute("href") || "";
    return !(href === "" || href.startsWith("#") || href.startsWith("javascript:"));
  }

  function scrollables() {
    const out = [document.scrollingElement || document.documentElement];
    for (const el of document.querySelectorAll("main, section, div")) {
      if (el.scrollHeight > el.clientHeight + 200 && /(auto|scroll)/.test(getComputedStyle(el).overflowY)) out.push(el);
    }
    return out;
  }

  async function loadEverything(report, maxRounds) {
    let rounds = 0, stable = 0, lastLen = -1;
    while (rounds < maxRounds && stable < 3) {
      rounds++;
      const more = findControls(LOAD_MORE);
      for (const b of more) b.click();
      for (const s of scrollables()) s.scrollTop = s.scrollHeight;     // lists that load on scroll
      await sleep(more.length ? 1500 : 900);
      const len = document.body.innerText.length;
      stable = len === lastLen && !more.length ? stable + 1 : 0;
      lastLen = len;
      report("Cargando apuestas… (vuelta " + rounds + ")");
    }
    return rounds;
  }

  async function expandAll(report, delay) {
    let clicked = 0;
    for (let pass = 0; pass < 6; pass++) {          // the list can re-render while expanding
      const targets = findControls(EXPAND);
      if (!targets.length) break;
      for (const t of targets) {
        t.scrollIntoView({ block: "center" });
        t.click();
        clicked++;
        if (clicked % 5 === 0) report("Desplegando detalles… " + clicked);
        await sleep(delay);
      }
      await sleep(600);
    }
    return clicked;
  }

  window.__betTrackerCollect = async (opts = {}) => {
    const report = (msg) => { try { chrome.runtime.sendMessage({ progress: msg }); } catch (_) {} };
    const loads = opts.loadMore === false ? 0 : await loadEverything(report, opts.maxRounds || 40);
    const expanded = await expandAll(report, opts.delay || 250);
    window.scrollTo(0, 0);
    const root = document.querySelector("main") || document.body;
    const text = root.innerText.replace(/\n{3,}/g, "\n\n").trim();
    return { text, expanded, loads, url: location.href, title: document.title };
  };
})();
