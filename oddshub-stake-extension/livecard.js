// The live part of an alert's bet card (bookie.js): the score, how long since the
// last reading, and every line of the casa with its EV, the best one marked. Only
// draws what it is given; what moved is animated (none if you asked your system for
// less motion).
'use strict';
globalThis.OHLive = (() => {
  const CSS = `
    .live { display: grid; gap: 8px; }
    .live [hidden] { display: none !important; }
    .sb { display: grid; grid-template-columns: 1fr auto; gap: 1px 10px; align-items: center; }
    .sb .tm { font-size: 13px; color: #e8e8e8; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .sb .pt { font-size: 18px; line-height: 1.2; font-weight: 700; color: #fff; text-align: right; font-variant-numeric: tabular-nums; min-width: 1.2em; }
    .sb .pt.up { animation: bump .9s ease-out; }
    .st { display: flex; align-items: center; gap: 6px; font-size: 12px; color: #9aa3ad; font-variant-numeric: tabular-nums; }
    .st .ck { color: #fff; font-weight: 600; }
    .st .sp { flex: 1; }
    .st .dot { width: 8px; height: 8px; border-radius: 50%; background: #3ecf8e; }
    .st .dot.hit { animation: ping .8s ease-out; }
    .st.mid .dot, .st.mid .ag { background-color: #f5a623; } .st.old .dot { background: #ff6b6b; }
    .st .ag { background: none !important; }
    .st.mid .ag { color: #f5a623; } .st.old .ag { color: #ff6b6b; font-weight: 600; }
    .say { font-size: 12px; color: #9aa3ad; }
    .say.warn { color: #f5a623; }
    .ls { display: grid; gap: 3px; }
    .ln { all: unset; box-sizing: border-box; cursor: pointer; position: relative; display: grid; grid-template-columns: 1fr 48px 58px 44px; gap: 4px; align-items: center;
      padding: 5px 8px; border: 1px solid transparent; border-radius: 6px; background: #1b1e25; font-size: 13px; font-variant-numeric: tabular-nums;
      transition: background-color .2s, border-color .2s, opacity .2s; }
    .ln:hover { background: #232833; }
    .ln:focus-visible { outline: 2px solid #3b82f6; outline-offset: 1px; }
    .ln > span { text-align: right; } .ln .nm { text-align: left; color: #c9ced6; white-space: nowrap; }
    .ln .od { color: #fff; font-weight: 600; } .ln .ev { color: #7d8691; } .ln.ok .ev { color: #3ecf8e; } .ln .eu { color: #9aa3ad; }
    .ln.best { background: #12301f; border-color: #3ecf8e; }
    .ln.best .nm { color: #fff; font-weight: 700; } .ln.best .eu { color: #fff; font-weight: 700; }
    .ln.pick:not(.best) { border-color: #3b82f6; }
    .ln .tg { grid-column: 1 / -1; text-align: left; font-size: 11px; font-weight: 600; color: #3ecf8e; }
    .ln.pick:not(.best) .tg { color: #7fb0ff; }
    .ln.best.now { animation: chosen .7s ease-out; }
    .ln.new { animation: come .25s ease-out; }
    .ln .od.up { animation: up 1.4s ease-out; } .ln .od.dn { animation: dn 1.4s ease-out; }
    .dim .ln { opacity: .45; } .dim .ln.best { background: #1b1e25; border-color: transparent; }
    .more { all: unset; cursor: pointer; font-size: 11px; color: #8a93a3; text-decoration: underline; }
    .more:hover { color: #c8cdd6; }
    @keyframes bump { 0% { transform: scale(1); color: #ffd166; } 25% { transform: scale(1.45); color: #ffd166; } 100% { transform: scale(1); color: #fff; } }
    @keyframes ping { 0% { box-shadow: 0 0 0 0 rgba(62,207,142,.6); } 100% { box-shadow: 0 0 0 9px rgba(62,207,142,0); } }
    @keyframes come { from { opacity: 0; transform: translateX(10px); } }
    @keyframes chosen { 0% { box-shadow: 0 0 0 0 rgba(62,207,142,.7); } 100% { box-shadow: 0 0 0 10px rgba(62,207,142,0); } }
    @keyframes up { 0%, 40% { color: #3ecf8e; transform: translateY(-2px); } 100% { color: #fff; } }
    @keyframes dn { 0%, 40% { color: #ff6b6b; transform: translateY(2px); } 100% { color: #fff; } }
    @media (prefers-reduced-motion: reduce) { .live * { animation: none !important; transition: none !important; } }
  `;
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const n2 = (v) => v.toFixed(2).replace('.', ',');
  const replay = (el, ...cls) => { el.classList.remove(...cls); void el.offsetWidth; };
  const SHOWN = 6;
  const secs = (t) => Math.max(0, Math.floor((Date.now() - t) / 1000));
  const agoTxt = (s) => (s < 60 ? s + ' s' : Math.floor(s / 60) + ' min ' + (s % 60) + ' s');

  // on: { pick(hdp), over(hdp|null) }
  function mount(box, on) {
    box.innerHTML = `<div class="sb"><span class="tm h"></span><span class="pt h"></span><span class="tm a"></span><span class="pt a"></span></div>
      <div class="st"><span class="dot"></span><span class="ck"></span><span class="sp"></span><span class="ag"></span></div>
      <div class="say" role="status"></div><div class="ls"></div><button class="more"></button>`;
    const q = (s) => box.querySelector(s);
    const pts = [q('.pt.h'), q('.pt.a')], ls = q('.ls'), st = q('.st'), dot = q('.dot'), more = q('.more');
    const rows = new Map();            // hdp -> { el, odds }
    let all = false, s = null, bestWas = null, atWas = 0;
    more.addEventListener('click', () => { all = !all; draw(s); });
    const age = () => {
      if (!s) return;
      const a = s.at ? secs(s.at) : null, slow = s.on ? [6, 15] : [20, 60];
      q('.ag').textContent = a == null ? 'leyendo…' : a < 1 ? 'ahora mismo' : 'hace ' + agoTxt(a);
      st.classList.toggle('mid', a != null && a >= slow[0] && a < slow[1]);
      st.classList.toggle('old', a != null && a >= slow[1]);
    };
    const timer = setInterval(() => { if (!box.isConnected) clearInterval(timer); else age(); }, 250);

    function rowEl(r) {
      const el = document.createElement('button');
      el.className = 'ln new';
      el.dataset.hdp = r.hdp;
      for (const c of ['nm', 'od', 'ev', 'eu', 'tg']) { const x = document.createElement('span'); x.className = c; el.append(x); }
      el.addEventListener('click', () => on.pick(r.hdp));
      el.addEventListener('mouseenter', () => on.over(r.hdp));
      el.addEventListener('mouseleave', () => on.over(null));
      return el;
    }
    const put = (el, t) => { if (el.textContent !== t) el.textContent = t; };

    // state: { home, away, scores, scoreAt, clock, on, at, say, warn, dim, rows: [{ hdp, name, odds, ev, money, ok, best, pick, tag }] }
    function draw(next) {
      s = next;
      put(q('.tm.h'), s.home || ''); put(q('.tm.a'), s.away || '');
      const sc = s.on && s.scores && s.scores.home != null ? [s.scores.home, s.scores.away] : ['', ''];
      pts.forEach((el, i) => {
        const was = el.textContent, now = String(sc[i] == null ? '' : sc[i]);
        if (was === now) return;
        el.textContent = now;
        if (was !== '' && now !== '') { replay(el, 'up'); el.classList.add('up'); }
      });
      put(q('.ck'), s.on ? s.clock || 'En directo' : 'Sin empezar');
      st.title = 'Última lectura de OddsHub' + (s.scoreAt ? ' · marcador leído hace ' + agoTxt(secs(s.scoreAt)) : '');
      if (s.at !== atWas) { atWas = s.at; replay(dot, 'hit'); dot.classList.add('hit'); }
      age();
      const say = q('.say');
      put(say, s.say || ''); say.className = 'say' + (s.warn ? ' warn' : ''); say.hidden = !s.say;

      // the lines around the best one (or yours); all of them if you ask
      let list = s.rows;
      const mid = Math.max(0, list.findIndex((r) => r.best) >= 0 ? list.findIndex((r) => r.best) : list.findIndex((r) => r.pick));
      if (!all && list.length > SHOWN) { const from = Math.max(0, Math.min(mid - 2, list.length - SHOWN)); list = list.filter((r, i) => (i >= from && i < from + SHOWN) || r.pick); }
      more.hidden = s.rows.length <= SHOWN;
      put(more, all ? 'Ver menos' : 'Ver las ' + s.rows.length + ' líneas');
      ls.classList.toggle('dim', !!s.dim);
      const tops = new Map([...rows].map(([k, x]) => [k, x.el.offsetTop]));
      const keep = new Set(list.map((r) => r.hdp));
      for (const [k, x] of rows) if (!keep.has(k)) { x.el.remove(); rows.delete(k); }
      const fresh = !rows.size;
      list.forEach((r, i) => {
        let x = rows.get(r.hdp);
        if (!x) { x = { el: rowEl(r), odds: r.odds }; if (fresh) x.el.style.animationDelay = i * 35 + 'ms'; rows.set(r.hdp, x); }
        const c = x.el.children;
        put(c[0], r.name); put(c[1], n2(r.odds)); put(c[2], (r.ev >= 0 ? '+' : '') + (r.ev * 100).toFixed(1).replace('.', ',') + ' %'); put(c[3], r.money || '');
        put(c[4], r.tag || ''); c[4].hidden = !r.tag;
        if (x.odds !== r.odds) { replay(c[1], 'up', 'dn'); c[1].classList.add(r.odds > x.odds ? 'up' : 'dn'); x.odds = r.odds; }
        x.el.classList.toggle('ok', !!r.ok); x.el.classList.toggle('best', !!r.best); x.el.classList.toggle('pick', !!r.pick);
        x.el.title = r.title || '';
        x.el.setAttribute('aria-pressed', r.pick ? 'true' : 'false');
        if (ls.children[i] !== x.el) ls.insertBefore(x.el, ls.children[i] || null);
      });
      const b = list.find((r) => r.best), bk = b ? b.hdp : null;
      if (bk !== bestWas && bk != null) { const el = rows.get(bk).el; replay(el, 'now', 'new'); el.classList.add('now'); }
      bestWas = bk;
      if (!calm()) for (const [k, x] of rows) {
        const d = tops.has(k) ? tops.get(k) - x.el.offsetTop : 0;
        if (d) x.el.animate([{ transform: 'translateY(' + d + 'px)' }, { transform: 'none' }], { duration: 260, easing: 'cubic-bezier(.2,.8,.2,1)' });
      }
    }
    return { draw };
  }
  return { CSS, mount };
})();
