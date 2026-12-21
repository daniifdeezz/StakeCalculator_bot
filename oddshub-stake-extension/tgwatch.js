// «📡 Leer alertas de Telegram» (switch in the popup, off by default): in
// Telegram Web, a new alert in any of your alert channels is sent to
// background.js, which opens «Buscar en OddsHub» behind, finds the match,
// and follows it in the bot.
//
// How: when a channel gets a message, Telegram moves it to the top of the
// chat list with the message's text under its name. Only that is read:
// - only with your alerts folder («Drops», ⚙️ Configuración → Bot) selected,
//   and only the chats of that folder's list;
// - only channels and groups (never private chats: people, bots, yours);
// - only a text shaped like a line alert ("Pinnacle (…)", "from X to Y"), or
//   starting with a sport emoji (the list cuts messages at ~80 characters);
// - when that channel is the one open, its full text from the open chat;
// - only new ones (what is there when you switch it on is left alone).
// When the list cut the alert before its market (Total Over…, Handicap 1…), it
// opens that channel of the folder to read it whole (⚙️ «Abrir el canal…», on by
// default; it marks it as read), and goes back to the chat you had open; never
// while you're clicking or typing in Telegram. Nothing else is clicked; never writes.
// Nothing else is read, kept or sent.
(() => {
  'use strict';
  // a reloaded extension injects this again: the old copy (cut off from the extension) stops
  try { if (window.__oscTgWatch && window.__oscTgWatch.stop) window.__oscTgWatch.stop(); } catch (e) { /* gone */ }
  // what it saw and did, for the diagnostic (same isolated world): names and the start of texts only
  const state = { v: chrome.runtime.getManifest().version, since: Date.now(), log: [] };
  const note = (what, ch, txt) => {
    state.log.push({ at: Date.now(), what, ch: String(ch || '').slice(0, 40), txt: String(txt || '').replace(/\s+/g, ' ').slice(0, 70) });
    if (state.log.length > 14) state.log.shift();
  };
  const send = (msg) => {
    try {
      chrome.runtime.sendMessage(msg, (r) => {
        const err = chrome.runtime.lastError;
        if (msg.type === 'tgAlert') note(err ? '⚠️ ' + err.message : '→ ' + ((r && r.did) || 'enviada'), msg.channel, '');
      });
    } catch (e) { note('⚠️ extensión recargada: recarga Telegram', msg.channel, ''); }
  };
  const ALERT = /pinnacle\s*\(|from\s+[-+]?\d+(?:[.,]\d+)?\s+to\s+[-+]?\d/i;
  // the list shows only the start of a message: "🟢🏀 NCAAB ⏱ 1 - 08:26 Temple 16:16 Wrig…"
  const SPORT = /^[🔴🟢🟡]?\s*[🏀⚽🎾🏒🏈🤾🏐]/u;
  const looks = (t) => ALERT.test(t) || SPORT.test(t);
  // what the bot needs from an alert: its market and side, with the line after them
  const HAS_MARKET = /(?:total\s*(?:over|under)|\b(?:over|under)\b|handicap\s*[12]\b|\b(?:home|away)\s+(?:spread|h[aá]ndicap))[^\d\n]{0,14}[-+]?\d/i;
  const ITEMS = '.ListItem.Chat, .chatlist-chat';
  let on = false;
  let folder = 'Drops';
  let wasIn = false;
  let lastTab = null;              // the folder was selected at the last look
  let since = 0;
  const seen = new Map();          // chat -> the text last seen under its name

  // the text with its emoji (images in Telegram Web), without spoilers
  const textOf = (el) => {
    let t = '';
    const walk = (n) => {
      if (n.nodeType === 3) { t += n.nodeValue; return; }
      if (n.nodeType !== 1) return;
      // spoilers; and in the open chat the time, views, «edited» and reactions
      if (n.matches('[data-entity-type="MessageEntitySpoiler"], .spoiler, tg-spoiler, .MessageMeta, .Reactions, .message-reactions, .time, .views')) return;
      if (n.tagName === 'IMG') { t += n.alt || ''; return; }
      if (n.tagName === 'BR') t += '\n';
      for (const c of n.childNodes) walk(c);
    };
    walk(el);
    return t.replace(/\u00a0/g, ' ').trim();
  };
  // "19:44" under the name: a message of the last 2 minutes (and after switching on)
  const recent = (item) => {
    const el = item.querySelector('.LastMessageMeta .time, .message-time, .time');
    const m = el && el.textContent.match(/(\d{1,2}):(\d{2})/);
    if (!m) return false;
    const d = new Date();
    d.setHours(+m[1], +m[2], 0, 0);
    return Date.now() - d.getTime() < 2 * 60e3 && d.getTime() >= since - 60e3;
  };

  // an alert without what changes while it's edited: the same as buscar.js's
  const coreOf = (t) => String(t).replace(/[🔴🟢🟡\uFE0F]/gu, '').replace(/\d{1,3}\s*[:]\s*\d{1,3}/g, '')
    .replace(/⏱\s*(?:Q|P)?\d{0,2}\s*-?/g, '⏱').replace(/(?:\bfor|starts\s+in)\s+(?:\d+\s*[hms]\s*)+/gi, '')
    .replace(/about\s+to\s+start/gi, '').replace(/\s+/g, ' ').trim().replace(/\s*(?:…|\.\.\.)$/, '');

  // the channel open in the middle: the whole message whose start the list shows
  const flat = (t) => t.replace(/[\uFE0F]/g, '').replace(/\s+/g, ' ').trim();
  function fullText(title, preview) {
    const mid = document.querySelector('#MiddleColumn, .MiddleColumn');
    const head = mid && mid.querySelector('.ChatInfo .fullName, .MiddleHeader .title');
    if (!head || !title || flat(textOf(head)) !== flat(title)) return null;
    const start = flat(preview).replace(/\s*(?:…|\.\.\.)$/, '').slice(0, 40);
    const msgs = [...mid.querySelectorAll('.Message .text-content')].reverse();
    for (const m of msgs.slice(0, 60)) { const t = textOf(m); if (flat(t).startsWith(start)) return t; }
    return null;
  }

  // the same alert: equal but for what changes while it's edited; the list cuts
  // them, at a place that moves when a number gets longer: compare up to near the cut
  const sameAlert = (a, b) => { const n = Math.min(a.length, b.length) - 6; return n >= 15 && a.slice(0, n) === b.slice(0, n); };


  // The folder tabs above the chat list, found by their text (the class names
  // change between Telegram versions): -> { tab, active } for that folder, or null.
  const FOLD = (s) => String(s).toLowerCase().replace(/\s+/g, ' ').trim().replace(/\s*\d+$/, '').trim();
  const marked = (el) => el.matches('[aria-selected="true"], [aria-current="true"], [aria-current="page"]') ||
    /(^|[\s_-])(active|selected|current)($|[\s_-])|--active|_active/i.test(typeof el.className === 'string' ? el.className : '');
  // inside the visible part of the clipped copy (clip-path: inset(t r b l)) laid over the tabs?
  function clipped(tab) {
    const over = tab.parentElement.querySelector(':scope > [aria-hidden="true"][style*="clip-path"]');
    const m = over && (over.style.clipPath || '').match(/inset\(([^)]*)\)/);
    if (!m) return null;
    const v = m[1].split(/\s+round\s+/)[0].trim().split(/\s+/);
    const r = v[1] || v[0], l = v[3] || r;
    const box = over.getBoundingClientRect(), t = tab.getBoundingClientRect();
    if (!box.width || !t.width) return null;
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
    const px = (x) => (/%$/.test(x) ? parseFloat(x) / 100 * box.width : /rem$/.test(x) ? parseFloat(x) * rem : parseFloat(x) || 0);
    const x1 = box.left + px(l), x2 = box.right - px(r), mid = (t.left + t.right) / 2;
    return mid > x1 && mid < x2;
  }
  function folderTab(name, known) {
    const want = FOLD(name);
    const left = document.querySelector('#LeftColumn, .LeftColumn, #column-left') || document.body;
    for (const el of known ? [known] : left.querySelectorAll('div, span, a, button, li')) {
      if (el.children.length > 4 || el.closest('[aria-hidden="true"]') || el.closest('.ListItem, .chatlist-chat, .chat-list') || FOLD(el.textContent) !== want) continue;
      // up to the tab: the box whose parent holds the other tabs too
      let tab = el;
      for (let k = 0; k < 5 && tab.parentElement; k++) {
        const sibs = [...tab.parentElement.children].filter((c) => c.textContent.trim());
        if (sibs.length >= 2 && FOLD(tab.parentElement.textContent) !== want) break;
        tab = tab.parentElement;
      }
      const sibs = [...tab.parentElement.children].filter((c) => c !== tab && c.textContent.trim());
      if (!sibs.length) continue;
      const any = (t) => marked(t) || [...t.querySelectorAll('*')].some(marked);
      // Telegram Web A: a copy of the tabs over them, clipped to the selected one
      const lit = clipped(tab);
      let active = lit != null ? lit : any(tab);
      if (lit != null) { /* decided */ } else if (!active && !sibs.some(any)) {
        // no marker anywhere: the one class only this tab has
        const cls = (t) => new Set(String(t.className || '').split(/\s+/).filter(Boolean));
        const mine = [...cls(tab)].filter((c) => sibs.every((s) => !cls(s).has(c)));
        active = mine.length > 0 && sibs.every((s) => [...cls(s)].every((c) => cls(tab).has(c)));
      } else if (active && sibs.every(any)) active = false;     // every tab "active": not a marker
      return { tab, sibs, active };
    }
    return null;
  }
  // shown, not a list left behind by a folder you moved away from
  const shown = (el) => {
    for (let s = el.closest('.Transition_slide'); s; s = s.parentElement && s.parentElement.closest('.Transition_slide')) {
      if (!s.classList.contains('Transition_slide-active')) return false;
    }
    return true;
  };

  function scan(first) {
    if (!on) return;
    // the tab found last time while it's still there (looking for it walks the whole column)
    let f = lastTab && lastTab.tab.isConnected && FOLD(lastTab.tab.textContent) === FOLD(folder) ? folderTab(folder, lastTab.tab) : null;
    if (!f) f = lastTab = folderTab(folder);
    const inFolder = !!(f && f.active);
    const back = inFolder && !wasIn;   // back to the folder: what changed meanwhile only if just now
    if (wasIn && !inFolder) note('carpeta no seleccionada: no leo', '', '');
    wasIn = inFolder;
    state.inFolder = inFolder;
    state.items = 0;
    tell(false);
    if (!inFolder) return;
    for (const item of document.querySelectorAll(ITEMS)) {
      if (!shown(item)) continue;
      state.items++;
      if (item.classList.contains('private') || item.classList.contains('chat-item-archive')) continue;
      const a = item.matches('a') ? item : item.querySelector('a[href^="#"]');
      const key = (a && a.getAttribute('href')) || item.getAttribute('data-peer-id') || '';
      // people and bots have positive ids; channels and groups negative ones
      if (!key || /^#?\d+$/.test(key)) continue;
      const prev = item.querySelector('.last-message-summary, .last-message, .row-subtitle');
      if (!prev) continue;
      const text = textOf(prev);
      const old = seen.get(key);
      seen.set(key, text);
      if (first || text === old || !looks(text)) continue;
      // the same alert edited (its clock, «for 2m», the red dot): not a new one
      if (old !== undefined && sameAlert(coreOf(old), coreOf(text))) {
        if (/🔴/u.test(text) && !/🔴/u.test(old)) {
          const t = item.querySelector('.fullName, .peer-title');     // as sent with tgAlert: its channel first
          note('🔴 cerrada', t ? textOf(t) : '', text);
          send({ type: 'tgGone', core: coreOf((t ? textOf(t) + '\n' : '') + text) });
        }
        continue;
      }
      if ((old === undefined || back) && !recent(item)) { note('antigua (hora ' + ((item.querySelector('.LastMessageMeta .time, .message-time, .time') || {}).textContent || '?') + ')', '', text); continue; }     // just scrolled into view: an old message
      const titleEl = item.querySelector('.fullName, .peer-title');
      const title = titleEl ? textOf(titleEl) : '';
      const full = fullText(title, text);
      if (full || HAS_MARKET.test(text) || !canOpen() || !a) emit(title, full || text);
      else queue = queue.then(() => openFor(a, title, text)).then((t) => emit(title, t), () => emit(title, text));
    }
  }

  function emit(title, full) {
    if (!ALERT.test(full) && !/\bvs\.?\s|\d{1,3}:\d{1,3}/.test(full)) { note('sin partido', title, full); return; }     // a sport emoji but no match in it
    note('alerta nueva', title, full);
    flash = Date.now();
    shownDot();
    setTimeout(shownDot, 4100);
    send({ type: 'tgAlert', channel: title, text: (title ? title + '\n' : '') + full, at: Date.now() });
  }

  // ---- the list cut the alert before its market: open its channel (in the folder) to read it whole
  let openOk = true;               // ⚙️ «Abrir el canal para leer la alerta entera»
  let queue = Promise.resolve();   // one at a time
  let touched = 0;                 // your last click or key in Telegram
  const mine = (e) => { if (e.isTrusted) touched = Date.now(); };
  addEventListener('pointerdown', mine, true);
  addEventListener('keydown', mine, true);
  const typing = () => { const el = document.activeElement; return !!el && (el.isContentEditable || /^(INPUT|TEXTAREA)$/.test(el.tagName)); };
  // not while you use Telegram, and only with the chat list beside the chat (a narrow window hides it)
  const canOpen = () => openOk && on && Date.now() - touched > 3000 && !typing() && innerWidth > 700;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const linkTo = (href) => [...document.querySelectorAll('a[href^="#"]')].find((x) => x.getAttribute('href') === href && x.closest(ITEMS));
  async function openFor(a, title, text) {
    if (!a.isConnected || !canOpen()) return fullText(title, text) || text;
    const was = location.hash, href = a.getAttribute('href');
    note('abro el canal (cortada)', title, '');
    a.click();
    let full = null;
    for (const t0 = Date.now(); !full && Date.now() - t0 < 2500;) { await sleep(40); full = fullText(title, text); }
    if (!full) note('⚠️ no pude leerla entera', title, '');
    // back to the chat you had open (if it's in the list, and you didn't move meanwhile)
    if (was && was !== href && Date.now() - touched > 3000) { const b = linkTo(was); if (b) b.click(); }
    return full || text;
  }

  let t = null;
  // at most every 50 ms; not pushed back by more changes (Telegram's clocks and animations
  // keep changing the page: a debounce could wait for ever)
  const later = () => { if (!t) t = setTimeout(() => { t = null; scan(false); }, 50); };
  const obs = new MutationObserver(later);
  const set = (v) => {
    const was = on;
    on = state.on = !!v;
    if (on && !was) {
      since = Date.now();
      seen.clear();
      scan(true);                       // what is there now: not new
      obs.observe(document.body, { subtree: true, childList: true, characterData: true });
    }
    if (!on && was) obs.disconnect();
    tell(true);
  };
  // ---- a tiny dot in Telegram's corner: reading or not (doesn't cover or catch anything)
  let dot = null, flash = 0;
  const shownDot = () => {
    if (!document.body) return;
    if (!dot || !dot.isConnected) {
      dot = document.createElement('div');
      dot.id = 'osc-tg-dot';
      dot.style.cssText = 'position:fixed;left:6px;bottom:6px;z-index:2147483647;pointer-events:none;' +
        'font:600 11px/1 system-ui,sans-serif;color:#fff;background:rgba(0,0,0,.55);border-radius:3px;padding:3px 7px;';
      document.body.append(dot);
    }
    const reading = on && state.inFolder;
    dot.hidden = !on;
    dot.textContent = (Date.now() - flash < 4000 ? '📨' : reading ? '🟢' : '⚪') + ' ' + (reading ? 'leyendo ' + folder : folder + ' no seleccionada');
    dot.title = reading ? 'OddsHub Stake Cap lee las alertas nuevas de esta carpeta' : '';
  };
  // the popup's status line: background keeps it (a beat every 20 s while reading)
  let told = null;
  const tell = (force) => {
    const reading = !!(on && state.inFolder);
    shownDot();
    if (!force && told === reading) return;
    told = reading;
    try { chrome.runtime.sendMessage({ type: 'tgState', reading, folder }, () => void chrome.runtime.lastError); } catch (e) { /* reloaded */ }
  };
  const beat = setInterval(() => tell(true), 20e3);
  window.__oscTgWatch = { state, stop: () => {
    on = false; obs.disconnect(); clearInterval(beat); if (dot) dot.remove();
    removeEventListener('pointerdown', mine, true); removeEventListener('keydown', mine, true);
  } };
  chrome.storage.local.get({ tgWatch: false, tgFolder: 'Drops', tgOpen: true }, (o) => {
    folder = window.__oscTgFolder = o.tgFolder || 'Drops';
    openOk = o.tgOpen !== false;
    set(o.tgWatch);
  });
  chrome.storage.onChanged.addListener((ch, area) => {
    if (area !== 'local') return;
    if (ch.tgFolder) { folder = window.__oscTgFolder = ch.tgFolder.newValue || 'Drops'; wasIn = false; }
    if (ch.tgOpen) openOk = ch.tgOpen.newValue !== false;
    if (ch.tgWatch) set(ch.tgWatch.newValue);
  });
})();
