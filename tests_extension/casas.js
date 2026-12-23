// Made-up «Mis apuestas» pages, built like the real ones as far as we know them
// (the markers bookie.js and historial.js look for). A bet: { n, open, days
// (placed so many days ago), closed (settled so many days ago), won, noopen, dup }.
const p2 = (x) => String(x).padStart(2, '0');
const MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
const at = (days) => new Date(Date.now() - days * 864e5);
const iso = (d) => `${d.getFullYear()}-${p2(d.getMonth() + 1)}-${p2(d.getDate())} ${p2(d.getHours())}:${p2(d.getMinutes())}`;
const slashed = (d) => `${p2(d.getDate())}/${p2(d.getMonth() + 1)}/${d.getFullYear()} - ${iso(d).slice(11)}:09`;
const long = (d) => `${d.getDate()} de ${MONTHS[d.getMonth()]} de ${d.getFullYear()} a las ${p2(d.getHours())}:${p2(d.getMinutes())}`;

const REF = {
  betfair: (n) => 'O/14203801/' + p2(n).padStart(7, '0'),
  winamax: (n) => '6KTB' + (1000 + n) + ' / ' + (2967710000 + n),
  pokerstars: (n) => 'ES01FQJH3I6HZNKUAO' + p2(n),
  paf: (n) => String(9876543000 + n),
  retabet: (n) => String(745000000 + n),
};
const status = (b) => (b.open ? 'Pendiente' : b.won === false ? 'Perdida' : 'Ganada');

const shell = (body, script) => `<!doctype html><html lang="es"><meta charset="utf-8"><body style="font:14px sans-serif;margin:0">
<header>Casa de prueba</header><main>${body}</main><script>${script}</script></body></html>`;

// Betfair: the settled ones by the date they settled; each opens with
// «Mostrar información de selección», and only then shows its reference.
function betfair(bets) {
  const list = bets.filter((b) => !b.open).sort((a, b) => a.closed - b.closed);
  const toggle = (b) => `<div role="button" class="tg" data-n="${b.n}" data-no="${b.noopen ? 1 : 0}"><h3>Mostrar información de selección</h3></div>`;
  const info = {};
  for (const b of list) {
    info[b.n] = `<div>Local${b.n} v Visitante${b.n}</div><div>ID de Apuesta</div><div>${REF.betfair(b.n)}</div><div>Realizada</div><div>${long(at(b.days))}</div>`
      + `<div>Asentadas</div><div>${long(at(b.closed))}</div><div>placed ${iso(at(b.days))}</div>`;
  }
  return shell(`<div data-testid="my-bets-view" data-urn="x:settled">${list.map((b) => `<div data-testid="my-bets-view-item">
      <div>${b.word === false ? 'Simple' : status(b)}</div><div>Simple @ 1.80</div><div>Más de 2,5 goles ${b.same || b.n}</div><div>10,00 €</div>
      ${toggle(b)}<section></section>${b.dup ? toggle(b) : ''}</div>`).join('')}</div>`, `
    const info = ${JSON.stringify(info)};
    for (const t of document.querySelectorAll('.tg')) t.addEventListener('click', () => {
      if (t.dataset.no === '1') return;
      const box = t.closest('[data-testid]'), s = box.querySelector('section'), hs = box.querySelectorAll('h3');
      const was = !!s.innerHTML;
      setTimeout(() => { s.innerHTML = was ? '' : info[t.dataset.n]; hs.forEach((h) => (h.textContent = (was ? 'Mostrar' : 'Ocultar') + ' información de selección')); }, 40);
    });`);
}

// Winamax: two tabs; both lists by the date the bets were PLACED; pages of ten
// with their numbers; the reference closes each bet. `bets.loop`: no numbers, a
// «Siguiente» that stays on the last page; `bets.stuckTab`: «En curso» shows the settled ones.
function winamax(bets) {
  const text = (b) => `Simple\n${b.open ? 'En curso' : status(b)}\nLocal${b.n} - Visitante${b.n}\nMás de 2,5\nCuota 1,80\nApuesta 10,00 €\nplaced ${iso(at(b.days))}\n`
    + `Ref: ${REF.winamax(b.n)}\n${p2(at(b.days).getHours())}:${p2(at(b.days).getMinutes())} - ${at(b.days).getDate()} ${MONTHS[at(b.days).getMonth()]} ${at(b.days).getFullYear()}`;
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days).map(text);
  return shell(`<nav><button id="t0">En curso</button><button id="t1">Finalizadas</button></nav><div data-testid="history-content" id="l"></div><div id="pg"></div>`, `
    const L = { 0: ${JSON.stringify(by(true))}, 1: ${JSON.stringify(by(false))} };
    let tab = 1, page = 1, turns = 0;
    const LOOP = ${!!bets.loop}, STUCK = ${!!bets.stuckTab};
    function draw() {
      window.turns = ++turns;
      const all = L[STUCK ? 1 : tab], n = Math.ceil(all.length / 10);
      l.innerHTML = all.length ? all.slice((page - 1) * 10, page * 10).map((t) => '<div style="white-space:pre-line">' + t + '</div>').join('') : '<p>No tienes apuestas en curso</p>';
      pg.innerHTML = n > 1 ? Array.from({ length: n }, (_, i) => '<button ' + (i + 1 === page ? 'aria-current="page"' : '') + ' class="p">' + (i + 1) + '</button>').join('') : '';
      if (LOOP) { pg.innerHTML = '<button id="nx">Siguiente</button><i>' + turns + '</i>'; nx.onclick = () => { page = Math.min(n, page + 1); setTimeout(draw, 60); }; }
      t0.setAttribute('aria-selected', tab === 0); t1.setAttribute('aria-selected', tab === 1);
      document.querySelectorAll('.p').forEach((b) => (b.onclick = () => { page = +b.textContent; setTimeout(draw, 60); }));
    }
    t0.onclick = () => { tab = 0; page = 1; setTimeout(draw, 60); }; t1.onclick = () => { tab = 1; page = 1; setTimeout(draw, 60); };
    draw();`);
}

// PokerStars: tabs, one bet open at a time, «Página siguiente». Bets of the
// same stake look the same until they are opened.
function pokerstars(bets) {
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days);
  const head = (b) => `<div>Apuesta total: 10,00€</div><div>${b.open ? 'Ganancias potenciales: 18,00€' : b.won === false ? 'No has ganado' : 'Ganancia: 18,00€'}</div>`;
  const body = (b) => `<div>Local${b.n} - Visitante${b.n}</div><div>Más de 2,5 @ 1.80</div>${b.open ? '' : b.won === false ? '<div>Ganancia potencial: 18,00€</div>' : '<div>Has ganado 18,00€</div>'}<div>placed ${iso(at(b.days))}</div><div>Código de la hoja de apuesta ${REF.pokerstars(b.n)}</div>${bets.nodate ? '' : `<div>Fecha de venta ${slashed(at(b.days))}</div>`}`;
  const data = (l) => l.map((b) => ({ head: head(b), body: body(b) }));
  return shell(`<nav><button data-active-tab="true" id="t0">Abiertas</button><button data-active-tab="false" id="t1">Resueltas</button></nav><div id="l"></div><button id="nx">Siguiente</button>`, `
    const L = { 0: ${JSON.stringify(data(by(true)))}, 1: ${JSON.stringify(data(by(false)))} };
    let tab = ${bets.tab ? 1 : 0}, page = 1, opened = -1, clicks = 0;
    const HOW = '${bets.tab || ''}', SLOW = ${bets.slow || 40};
    function draw() {
      const all = L[HOW === 'stuck' ? 1 : tab], n = Math.max(1, Math.ceil(all.length / 10));
      l.innerHTML = all.length ? all.slice((page - 1) * 10, page * 10).map((b, i) => '<div data-qa="mybets-card">' + b.head
        + '<button class="d" data-i="' + i + '">' + (i === opened ? 'Ocultar detalle' : 'Ver detalle') + '</button>' + (i === opened ? '<section>' + b.body + '</section>' : '') + '</div>').join('') : '<p>No tienes apuestas abiertas</p>';
      nx.hidden = n < 2; nx.disabled = page >= n;
      t0.dataset.activeTab = tab === 0; t1.dataset.activeTab = tab === 1;
      document.querySelectorAll('.d').forEach((b) => (b.onclick = () => { const i = +b.dataset.i; opened = opened === i ? -1 : i; window.clicks = ++clicks; setTimeout(draw, SLOW); }));
    }
    nx.onclick = () => { page++; opened = -1; setTimeout(draw, 60); };
    t0.onclick = (e) => { if (HOW === 'real' && !e.isTrusted) return; tab = 0; page = 1; opened = -1;
      if (HOW === 'late') { document.querySelector('header').textContent = 'Cargando…'; t0.dataset.activeTab = true; t1.dataset.activeTab = false; }
      setTimeout(draw, HOW === 'late' ? 2500 : 60); }; t1.onclick = () => { tab = 1; page = 1; opened = -1; setTimeout(draw, 60); };
    draw();`);
}

// Paf (Kambi): the open bets are another address (#/bethistory/<day>/open);
// closed coupons show their number only once open.
function paf(bets) {
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days)
    .map((b) => ({ head: `<div>${status(b)}</div><div>Individual @ 1.80</div><div>10,00 €</div>`,
      body: `<div>Local${b.n} - Visitante${b.n}</div><div>Más de 2,5</div><div>placed ${iso(at(b.days))}</div><div>${at(b.days).getDate()} ${MONTHS[at(b.days).getMonth()].slice(0, 3)} ${at(b.days).getFullYear()} • ${iso(at(b.days)).slice(11)}</div><div>ID del cupón: ${REF.paf(b.n)}</div>` }));
  return shell('<div id="l"></div>', `
    const L = { open: ${JSON.stringify(by(true))}, settled: ${JSON.stringify(by(false))} };
    function draw() {
      const all = L[/open$/.test(location.hash) ? 'open' : 'settled'];
      l.innerHTML = all.length ? all.map((b) => '<div class="KambiBC-my-bets-summary__coupon">' + b.head + '<div role="button" class="d">Mostrar detalles</div><section></section></div>').join('') : '<p>No hay apuestas</p>';
      document.querySelectorAll('.d').forEach((d, i) => (d.onclick = () => { const s = d.nextElementSibling, was = !!s.innerHTML; setTimeout(() => { s.innerHTML = was ? '' : all[i].body; d.textContent = was ? 'Mostrar detalles' : 'Ocultar detalles'; }, 40); }));
    }
    addEventListener('hashchange', () => setTimeout(draw, 80)); draw();`);
}

// Paf and Speedybet as they show the history now (Kambi): each coupon with all
// it has, nothing to open; ten at first and «Mostrar más». `text`: another bet's own lines.
const kambiCard = (b) => {
  const d = at(b.days), legs = b.legs || [['Total de goles: Más de 2.5', `Local${b.n} - Visitante${b.n}`]];
  return [b.kind || 'Sencilla', ' @ ', b.odds || '1.80', b.open ? 'Pendiente' : b.won === false ? 'Perdida' : 'Ganadas',
    `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)} ${d.getFullYear()} • ${iso(d).slice(11)}`, `ID del cupón: ${REF.paf(b.n)}`, ...legs.flat(),
    'Apuesta: ', '10.00€', ...(b.open ? ['Pago Pot.:', '18.00€'] : b.won === false ? [] : ['Pago: ', '18.00€'])].map((l) => `<div>${l}</div>`).join('');
};
function kambi(bets) {
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days).map(kambiCard);
  return shell('<div id="l"></div><button id="mas">Mostrar más</button>', `
    const L = { open: ${JSON.stringify(by(true))}, settled: ${JSON.stringify(by(false))} };
    let n = 10;
    function draw() {
      const all = L[/open$/.test(location.hash) ? 'open' : 'settled'];
      l.innerHTML = all.length ? all.slice(0, n).map((b) => '<div class="KambiBC-my-bets-summary__coupon">' + b + '</div>').join('') : '<p>No hay apuestas</p>';
      mas.hidden = all.length <= n;
    }
    mas.onclick = () => setTimeout(() => { n += 10; draw(); }, 700);
    addEventListener('hashchange', () => { n = 10; setTimeout(draw, 80); }); setTimeout(draw, 300);`);
}

// Retabet: its bits side by side ("Premiado22/12/2026 - 10:58Nº de boleto: …"), pages with numbers.
function retabet(bets) {
  const eur = (d) => iso(d).replace(/(\d+)-(\d+)-(\d+) /, '$3/$2/$1 - ');
  const card = (b) => `<div class="userbets jbet" data-id="${REF.retabet(b.n)}"><div><span>${b.won === false ? 'No premiado' : 'Premiado'}</span><span>${eur(at(b.days))}</span><span>Nº de boleto: ${REF.retabet(b.n)}</span></div><ul>`
    + [`<span>Live</span><span>${b.sport || 'Fútbol'}</span><span>Liga de prueba</span>`, eur(at(b.days)), `Local${b.n} - Visitante${b.n}`, 'Más/menos goles: + de 2,5',
      `Resultado: ${b.won === false ? '-' : '+'} de 2,5`, 'Cuota: 1,80', '<span>Importe apostado</span><span>10,00 €</span>', `<span>Ganancia${b.won === false ? ' máxima' : ''}</span><span>18,00 €</span>`].map((x) => `<li>${x}</li>`).join('') + '</ul></div>';
  const all = [...bets].sort((a, b) => a.days - b.days).map(card);
  return shell('<div id="l"></div><div id="pg"></div>', `
    const L = ${JSON.stringify(all)}, n = Math.ceil(L.length / 5);
    let page = 1;
    function draw() {
      l.innerHTML = L.slice((page - 1) * 5, page * 5).join('');
      pg.innerHTML = Array.from({ length: n }, (_, i) => '<button class="p" ' + (i + 1 === page ? 'aria-current="page"' : '') + '>' + (i + 1) + '</button>').join('');
      document.querySelectorAll('.p').forEach((b) => (b.onclick = () => { page = +b.textContent; setTimeout(draw, 200); }));
    }
    draw();`);
}
// Speedybet: its history is in a frame, on a Paf address
const framed = () => shell('<p>Speedybet</p><iframe src="https://sb.paf.es/historial#/bethistory/2026-01-01/settled" width="900" height="600"></iframe>', '');

const PAGES = {
  betfair: { host: 'www.betfair.es', url: 'https://www.betfair.es/apuestas/mis-apuestas/liquidadas/', mode: 'run', html: betfair, book: 'Betfair' },
  winamax: { host: 'www.winamax.es', url: 'https://www.winamax.es/apuestas-deportivas/history', mode: 'pages', html: winamax, book: 'Winamax' },
  pokerstars: { host: 'www.pokerstars.es', url: 'https://www.pokerstars.es/apuestas-deportivas/mis-apuestas', mode: 'openPages', html: pokerstars, book: 'PokerStars' },
  paf: { host: 'www.paf.es', url: 'https://www.paf.es/apuestas#/bethistory/2026-01-01/settled', mode: 'run', html: paf, book: 'Paf' },
  pafhoy: { host: 'apuestas.paf.es', url: 'https://apuestas.paf.es/apuestas#/bethistory/2026-01-01/settled', mode: 'run', html: kambi, book: 'Paf' },
  speedybet: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/betting', mode: 'run', html: framed, book: 'Speedybet' },
  speedyfin: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/fin', mode: 'run', html: () => around('fin'), book: 'Speedybet' },
  speedyrueda: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/rueda', mode: 'run', html: () => around('rueda'), book: 'Speedybet' },
  retabet: { host: 'madrid.retabet.es', url: 'https://madrid.retabet.es/mis-apuestas', mode: 'run', html: retabet, book: 'Retabet' },
};
// …and as it may really be: no button, ten more only when the end of the list is seen, the frame as tall as
// the list and the page around it what scrolls (with a tall foot); or only a real wheel loads them
const endless = (bets, wheel) => shell('<div id="l"></div><div id="fin" style="height:20px"></div>', `
    const L = ${JSON.stringify([...bets].sort((a, b) => a.days - b.days).map(kambiCard))};
    let n = 0;
    const draw = () => { n += 10; l.innerHTML = L.slice(0, n).map((b) => '<div class="KambiBC-my-bets-summary__coupon">' + b + '</div>').join('');
      parent.postMessage({ tall: document.documentElement.offsetHeight }, '*'); };
    draw();
    const next = () => { if (n < L.length) setTimeout(draw, 400); };
    ${wheel ? "let at = 0; addEventListener('wheel', (e) => { if (e.isTrusted && Date.now() - at > 600) { at = Date.now(); next(); } });"
    : "new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) next(); }).observe(fin);"}`);
const around = (path) => shell('<p>Speedybet</p><iframe src="https://sb.paf.es/' + path + '" width="900" height="600"></iframe><div style="height:1500px">Pie</div>',
  "addEventListener('message', (e) => { if (e.data.tall) document.querySelector('iframe').style.height = e.data.tall + 40 + 'px'; });");

const FRAMES = { 'sb.paf.es': (bets, url) => (/^\/(fin|rueda)/.test(url) ? endless(bets.speedybet || [], /rueda/.test(url)) : kambi(bets.speedybet || [])) };
module.exports = { PAGES, REF, FRAMES };
