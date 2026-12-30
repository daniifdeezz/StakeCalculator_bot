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
  sport888: (n) => '10234481' + String(n).padStart(3, '0'),
  paf: (n) => String(9876543000 + n),
  retabet: (n) => String(745000000 + n),
  sportium: (n) => String(187300000 + n),
  luckia: (n) => String(1500000000000 + n),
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
  // a combined one: shut, its selections behind an icon with no words (their real markup)
  const icon = (cls) => `<div class="sc-w ipW"><div role="button" tabindex="0" class="${cls}"><span class="sc-i fkX" role="img" style="display:block;width:20px;height:20px"></span></div></div>`;
  const combi = (b) => {
    const d = at(b.days), legs = `<section class="legs"${b.shown ? '' : ' hidden'}>Local${b.n} - Visitante${b.n}\nMás de 2,5\n1,50\nOtro - Mas\nMenos de 3,5\n1,20\n</section>`;
    return `<h4>Combinada\n(2)\n</h4>${b.share ? icon('share') : ''}${icon(b.dead ? 'dead' : 'tog')}${b.open ? 'En curso' : status(b)}\n${b.under ? '' : legs}Cuota total 1,80\nImporte\n10,00 €\nplaced ${iso(d)}\n`
      + `Ref: ${REF.winamax(b.n)}\n${p2(d.getHours())}:${p2(d.getMinutes())} - ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}${b.under ? '\n' + legs : ''}`;
  };
  const text = (b) => b.combi ? combi(b) : `${b.icon ? icon('tog') : ''}Simple\n${b.open ? 'En curso' : status(b)}\nLocal${b.n} - Visitante${b.n}\nMás de 2,5\nCuota 1,80\nApuesta 10,00 €\nplaced ${iso(at(b.days))}\n`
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
      l.querySelectorAll('[role=button]').forEach((b) => (b.onclick = () => { console.log('icono ' + b.className);
        const s = b.closest('[style]').querySelector('.legs'); if (s && b.className === 'tog') setTimeout(() => { s.hidden = !s.hidden; }, 80); }));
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
  return shell(`<nav><a href="#" aria-current="page">Mis apuestas</a><button data-active-tab="true" id="t0">Abiertas</button><button data-active-tab="false" id="t1">Resueltas</button></nav><style>.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}</style>${bets.live ? '<aside style="display:flex;gap:9px"><span>1</span><span>2</span><button onclick="window.wrong = 1">›</button></aside>' : ''}<div id="l"></div><div aria-label="pagination" id="pg" style="display:flex"></div>`, `
    const L = { 0: ${JSON.stringify(data(by(true)))}, 1: ${JSON.stringify(data(by(false)))} };
    let tab = ${bets.tab ? 1 : 0}, page = 1, opened = -1, clicks = 0;
    const HOW = '${bets.tab || ''}', SLOW = ${bets.slow || 40};
    function draw() {
      const all = L[HOW === 'stuck' ? 1 : tab], n = Math.max(1, Math.ceil(all.length / 10));
      l.innerHTML = all.length ? all.slice((page - 1) * 10, page * 10).map((b, i) => '<div data-qa="mybets-card">' + b.head
        + '<button class="d" data-i="' + i + '">' + (i === opened ? 'Ocultar detalle' : 'Ver detalle') + '</button>' + (i === opened ? '<section>' + b.body + '</section>' : '') + '</div>').join('') : '<div><b>La sección Mis Apuestas está vacía</b><span>¡Haz tu apuesta y compruébala aquí!</span></div>';
      // its bar: arrows that only say so to a screen reader, and «active» in the class of every number
      const num = (k) => '<button type="button" class="tw-fr-bg-transparent disabled:!tw-fr-bg-[var(--color-page-active)] disabled:tw-fr-text-[var(--color-page-active-text)]" ' + (k === page ? 'disabled aria-current="page"' : '') + '>' + k + '</button>';
      const arrow = (to, off) => '<button type="button" class="tw-fr-bg-transparent" ' + (off ? 'disabled' : '') + '><i style="display:block;width:24px;height:24px"></i><span class="sr-only">' + to + '</span></button>';
      const shown = [...new Set([1, page - 1, page, page + 1, n])].filter((k) => k > 0 && k <= n);
      pg.innerHTML = n < 2 ? '' : arrow('go previous page', page === 1) + shown.map((k, i) => (i && k > shown[i - 1] + 1 ? '<span>…</span>' : '') + num(k)).join('') + arrow('go to next page', page >= n);
      pg.querySelectorAll('button').forEach((b) => (b.onclick = () => { const k = +b.innerText; page = k || page + (/next/.test(b.innerText) ? 1 : -1); opened = -1; setTimeout(draw, 60); }));
      t0.dataset.activeTab = tab === 0; t1.dataset.activeTab = tab === 1;
      document.querySelectorAll('.d').forEach((b) => (b.onclick = () => { const i = +b.dataset.i; opened = opened === i ? -1 : i; window.clicks = ++clicks; setTimeout(${bets.live ? 'inPlace' : 'draw'}, SLOW); }));
    }
    // (as the real one: the cards stay, only the opened one changes)
    function inPlace() { document.querySelectorAll('[data-qa="mybets-card"]').forEach((c, i) => { const s = c.querySelector('section'); if (s) s.remove();
      c.querySelector('.d').textContent = i === opened ? 'Ocultar detalle' : 'Ver detalle';
      if (i === opened) c.insertAdjacentHTML('beforeend', '<section>' + L[tab][(page - 1) * 10 + i].body + '</section>'); }); }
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
// Folded it doesn't say its sport; its first line unfolds it, under the bet or inside. `mudo`: it never says it.
const kambiMore = (b) => {
  const legs = b.legs || [['Total de goles: Más de 2.5', `Local${b.n} - Visitante${b.n}`]], d = at(b.days);
  return b.mudo ? '' : legs.map(([m, p], k) => [k + 1, `${m} @ ${b.odds || '1.80'}`, p, `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)} ${d.getFullYear()}, 23:59 - Campo`, b.sport || 'Fútbol / Liga de prueba', 'Resultado: 2'])
    .flat().concat('Mostrar historial de transacciones').map((l) => `<div>${l}</div>`).join('');
};
const kambiCard = (b) => {
  const d = at(b.days), legs = b.legs || [['Total de goles: Más de 2.5', `Local${b.n} - Visitante${b.n}`]];
  return [b.kind || 'Sencilla', ' @ ', b.odds || '1.80', b.open ? 'Pendiente' : b.won === false ? 'Perdida' : 'Ganadas',
    `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)} ${d.getFullYear()} • ${iso(d).slice(11)}`, `ID del cupón: ${REF.paf(b.n)}`, ...legs.flat(),
    'Apuesta: ', '10.00€', ...(b.open ? ['Pago Pot.:', '18.00€'] : b.won === false ? [] : ['Pago: ', '18.00€'])].map((l) => `<div>${l}</div>`).join('');
};
function kambi(bets, beside) {                    // beside: its details next to it, and only one open at a time
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days)
    .map((b) => [kambiCard(b) + (b.open ? '<div>Cobrar apuesta</div><div>9.00€</div><button onclick="fetch(\'/cobrar\')">Cobrar apuesta</button>' : ''), kambiMore(b)]);
  return shell('<div id="l"></div><button id="mas">Mostrar más</button>', `
    const L = { open: ${JSON.stringify(by(true))}, settled: ${JSON.stringify(by(false))} };
    let n = 10;
    function draw() {
      const all = L[/open$/.test(location.hash) ? 'open' : 'settled'];
      l.innerHTML = all.length ? all.slice(0, n).map(([b]) => '<div class="KambiBC-my-bets-summary__coupon">' + b + '</div>').join('') : '<p>No hay apuestas</p>';
      document.querySelectorAll('.KambiBC-my-bets-summary__coupon').forEach((c, i) => (c.onclick = (e) => {
        if (e.target.closest('button, .more')) return;
        const was = c.more && c.more.isConnected;
        if (${beside ? 'true' : 'was'}) document.querySelectorAll('.more').forEach((m) => { if (${beside ? 'true' : 'm === c.more'}) m.remove(); });
        if (was || !all[i][1]) return;
        c.more = document.createElement('section'); c.more.className = 'more';
        setTimeout(() => { c.more.innerHTML = all[i][1]; c.${beside ? 'after' : 'append'}(c.more); }, 120);
      }));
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
// Sportium, on its real marks: the last seven settled, whole; and «Historial de apuestas completo»,
// a row per bet without its match or its number, each opened by tapping it. `bets.beside`: its page comes
// next to the list; else in its place, and going back shows only the first ten rows again. `bets.lost`: no way back.
function sportium(bets) {
  const eur = (d) => iso(d).replace(/(\d+)-(\d+)-(\d+) 0?/, '$3/$2/$1, ');
  const t = (id, v, css = '') => `<div data-testid="${id}" style="${css}">${v}</div>`;
  const pay = (b) => (b.won === false ? '0,00' : '18,00') + '&nbsp;€';
  const kind = t('ta-SGL', 'Simple', 'text-transform:uppercase'), pick = '+de 2.5', cap = 'text-transform:capitalize';
  const teams = (b) => `Local${b.n} v Visitante${b.n}`;
  const card = (b) => `<div data-testid="ta-BetView-${REF.sportium(b.n)}">${kind}${t('ta-YourBetView-betStatus', status(b))}${t('ta-YourBetView-dateTime', eur(at(b.days)))}`
    + t('ta-yourBets-selectionName', pick, cap) + t('ta-yourBets-marketName', b.market || 'Puntos Totales (Prórroga Incl.)') + t('ta-yourBets-eventName', teams(b)) + t('ta-BetslipOdds-price', '1.80')
    + `<div>Apuesta total</div>${t('ta-TotalStakeValue', '10,00&nbsp;€')}<div>Ganancias</div>${t('ta-PayoutValue', pay(b))}<div role="button">Comparte</div></div>`;
  const row = (b) => `<div data-testid="item" role="button" style="padding:8px">${kind}${t('ta-BetHistory-dateTime', eur(at(b.days)))}${t('ta-BetHistoryView-betStatus', status(b))}`
    + t('ta-selectionNames', pick) + t('ta-betItemOddsText', '1.80') + `<div>Cantidad Apostada</div>${t('ta-stakeValue', '10,00&nbsp;€')}<div>Ganancias</div>${t('ta-returnsValue', pay(b))}</div>`;
  const whole = (b) => `<div data-testid="ta-detailsPage"><div role="button">⇩</div>${kind}${t('ta-dateText', eur(at(b.days)))}${t('ta-BetHistoryDetails-betStatus', status(b))}`
    + `<div>Número de apuesta:</div>${t('ta-BetHistoryDetails-receiptNumber', REF.sportium(b.n))}<div>Saldada:</div><div>${eur(at(b.closed))}</div><div>Apuesta:  10,00&nbsp;€ x 1</div>`
    + `<div>Apuesta total</div>${t('ta-TotalStakeValue', '10,00&nbsp;€')}<div>Ganancias</div>${t('ta-PayoutValue', pay(b))}<div>Detalles</div><div style="${cap}">${pick}</div><div>1.80</div>`
    + `<div>${b.market || 'Puntos Totales (Prórroga Incl.)'}</div><div>${teams(b)}</div><div>Fecha inicio:${at(b.days).getDate()} ${MONTHS[at(b.days).getMonth()].slice(0, 3)}, 23:59</div></div>`;
  const all = bets.filter((b) => !b.open).sort((a, b) => a.days - b.days);
  return shell('<div id="w"></div>', `
    const L = ${JSON.stringify(all.map((b) => ({ days: b.days, card: card(b), row: row(b), whole: whole(b) })))}, BESIDE = ${!!bets.beside}, LOST = ${!!bets.lost};
    let shown = 10, span = 7, menu = false;
    const spans = { 7: 'Semana pasada', 30: 'Mes pasado', 90: 'Últimos 3 meses' };
    const mine = () => L.filter((b) => b.days < span);
    window.opens = 0;
    function recent() {
      w.innerHTML = '<div data-testid="ta-BetList">' + L.slice(0, 7).map((b) => b.card).join('') + '<div data-testid="ta-betHistoryButton" role="button">Historial de apuestas completo</div></div>';
      w.querySelector('[data-testid="ta-betHistoryButton"]').onclick = () => setTimeout(list, 200);
    }
    function list() {
      w.innerHTML = '<div style="display:flex"><div data-testid="ta-BetHistoryView" style="width:300px"><div data-testid="ta-rangeFilter" style="position:relative"><div role="button" data-testid="ta-DropdownControl"><div data-testid="ta-DropdownSelected">' + spans[span]
        + '</div></div><div data-testid="ta-DropdownMenu">' + (menu ? Object.keys(spans).map((k) => '<div role="button" class="op" data-k="' + k + '"><div>' + spans[k] + '</div></div>').join('') : '') + '</div></div>'
        + '<div id="box" style="height:300px;overflow-y:scroll">' + mine().slice(0, shown).map((b) => '<div>' + b.row + '</div>').join('') + '</div></div><div id="d"></div></div>';
      w.querySelector('[data-testid="ta-DropdownControl"]').onclick = () => { menu = !menu; setTimeout(list, 50); };
      w.querySelectorAll('.op').forEach((o) => (o.onclick = () => { span = +o.dataset.k; shown = 10; menu = false; setTimeout(list, 200); }));
      w.querySelectorAll('[data-testid="item"]').forEach((x, i) => (x.onclick = () => setTimeout(() => open(mine()[i]), 80)));
      let busy = false;
      box.onscroll = () => { if (!busy && shown < mine().length && box.scrollTop + box.clientHeight > box.scrollHeight - 20) { busy = true;
        setTimeout(() => { const y = box.scrollTop; shown += 10; list(); box.scrollTop = y; }, 250); } };
    }
    function open(b) {
      window.opens++;
      if (BESIDE) { d.innerHTML = b.whole; return; }
      w.innerHTML = '<div><div>' + (LOST ? '' : '<div role="button" id="bk"><svg width="16" height="16"><use href="#svgsprite-chevron-left"></use></svg></div>') + '<b>Detalles de la apuesta</b></div><div>' + b.whole + '</div></div>';
      if (!LOST) bk.onclick = () => { shown = 10; setTimeout(list, 80); };
    }
    setTimeout(recent, 200);`);
}
// Speedybet: its history is in a frame, on a Paf address
const framed = () => shell('<p>Speedybet</p><iframe src="https://sb.paf.es/historial#/bethistory/2026-01-01/settled" width="900" height="600"></iframe>', '');

// Luckia: its bets in a frame, on its real marks: a menu («Abiertas», or whatever it calls them, and
// «Cerradas»: the button's real classes) and folded cards, each opened in the list's place, with «Volver».
// `bets.name`: how it calls the open ones ('' : no such button).
function luckia(bets) {
  const body = (b) => `<div>SIMPLE</div><div>placed ${iso(at(b.days))}</div><div>${status(b)}</div><div>Local${b.n} - Visitante${b.n}</div>`;
  const by = (open) => bets.filter((b) => !!b.open === open).sort((a, b) => a.days - b.days).map((b) => ({ pin: REF.luckia(b.n), card: body(b) + '<div>10,00 €</div>',
    whole: body(b) + `<div>Más</div><div>1,80</div><div>Menos/Más 2.5 goles</div><div>PIN:</div><div>${REF.luckia(b.n)}</div><div>Cuota total:</div><div>1,80</div><div>Importe apostado:</div><div>10,00 €</div>` }));
  const name = bets.name === undefined ? 'Abiertas' : bets.name;
  return shell('<div id="w"></div>', `
    const L = { open: ${JSON.stringify(by(true))}, closed: ${JSON.stringify(by(false))} };
    let tab = ${JSON.stringify(name ? 'open' : 'closed')};
    if (${!!bets.first}) tab = 'open';
    function draw() {
      w.innerHTML = '<div class="c-tickets-menu">${name ? `<button class="c-tickets-menu__opened c-tickets-menu__button">${name}</button>` : ''}<button class="c-tickets-menu__closed c-tickets-menu__button">Cerradas</button></div><div class="c-tickets-betscontainer-content">'
        + (L[tab].map((b) => '<div class="c-tickets-betscontainer-content-card" data-pin="' + b.pin + '"><div class="c-tickets-betscontainer-content-card__events">' + b.card + '</div></div>').join('') || '<p>Nada por aquí</p>') + '</div>';
      w.querySelectorAll('.c-tickets-menu__button').forEach((b) => (b.onclick = () => { tab = /closed/.test(b.className) ? 'closed' : 'open'; console.log('menú ' + tab); setTimeout(draw, 150); }));
      w.querySelectorAll('[data-pin]').forEach((c, i) => (c.onclick = () => setTimeout(() => {
        w.innerHTML = '<button id="v">Volver</button><div>' + L[tab][i].whole + '</div>'; v.onclick = () => setTimeout(draw, 60); }, 60)));
    }
    draw();`);
}
// 888sport: every card shows it all, its number in «Id. de la apuesta», and nothing marks the card. «Más información»
// at the foot is no bet. Its front page keeps the slip, with no settled bets in sight; the history is /apuestas/b/.
const MES = 'ene feb mar abr may jun jul ago sep oct nov dic'.split(' ');
const d888 = (d) => { const s = iso(d); return s.slice(11, 16) + ' ' + +s.slice(8, 10) + ' ' + MES[+s.slice(5, 7) - 1] + ' ' + s.slice(0, 4); };
function sport888(bets, url = '') {
  const foot = '<footer><a href="#" class="i">MÁS INFORMACIÓN</a><p>Juega con responsabilidad</p></footer>';
  if (!/^\/apuestas\/b/.test(url)) return shell('<aside><ul><li>Selecciones</li><li>Mis apuestas</li></ul><div>Tus apuestas abiertas aparecerán aquí</div></aside>' + foot, '');
  const L = bets.filter((b) => !b.open).sort((a, b) => a.days - b.days).map((b) => `<div class="x1"><div><span>Simple</span><span style="float:right">1.80</span></div><div><b>Más de 2.5</b><span>Total de goles</span></div>
    <div><div>Importe</div><div>10,00 €</div></div><div><span>${b.won === false ? 'Perdida' : 'Ganada'}</span><span>${b.won === false ? '0,00' : '18,00'} €</span></div>
    <div>Asentadas: ${d888(at(b.days - 0.1))}</div><div>Id. de la apuesta: <span>${REF.sport888(b.n)}</span>, ${d888(at(b.days))}</div></div><div class="x2">Local${b.n} contra Visitante${b.n},${d888(at(b.days - 0.05))} <i hidden>placed</i></div>`);
  return shell('<h1>Historial</h1><div id="l">' + L.map((c) => '<div class="w">' + c + '</div>').join('') + '</div>' + foot, '');
}
const PAGES = {
  sport888: { host: 'www.888sport.es', url: 'https://www.888sport.es/', mode: 'run', html: sport888, book: '888sport' },
  luckia: { host: 'www.luckia.es', url: 'https://www.luckia.es/apuestas/', mode: 'run', html: () => shell('<p>Luckia</p><iframe src="https://sb.luckia.es/tickets" width="900" height="900"></iframe>', ''), book: 'Luckia' },
  betfair: { host: 'www.betfair.es', url: 'https://www.betfair.es/apuestas/mis-apuestas/liquidadas/', mode: 'run', html: betfair, book: 'Betfair' },
  winamax: { host: 'www.winamax.es', url: 'https://www.winamax.es/apuestas-deportivas/history', mode: 'pages', html: winamax, book: 'Winamax' },
  pokerstars: { host: 'www.pokerstars.es', url: 'https://www.pokerstars.es/apuestas-deportivas/mis-apuestas', mode: 'openPages', html: pokerstars, book: 'PokerStars' },
  paf: { host: 'www.paf.es', url: 'https://www.paf.es/apuestas#/bethistory/2026-01-01/settled', mode: 'run', html: paf, book: 'Paf' },
  pafhoy: { host: 'apuestas.paf.es', url: 'https://apuestas.paf.es/apuestas#/bethistory/2026-01-01/settled', mode: 'run', html: kambi, book: 'Paf' },
  speedybet: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/betting', mode: 'run', html: framed, book: 'Speedybet' },
  speedyfin: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/fin', mode: 'run', html: () => around('fin'), book: 'Speedybet' },
  speedyalto: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/alto', mode: 'run', html: () => around('fin/alto', 2300), book: 'Speedybet' },
  speedyrueda: { host: 'www.speedybet.es', url: 'https://www.speedybet.es/rueda', mode: 'run', html: () => around('rueda'), book: 'Speedybet' },
  sportium: { host: 'www.sportium.es', url: 'https://www.sportium.es/apuestas/mis-apuestas', mode: 'flat', html: sportium, book: 'Sportium' },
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
const around = (path, spare = 40) =>                     // spare: how much taller than the list its frame is
  shell('<p>Speedybet</p><iframe src="https://sb.paf.es/' + path + '" width="900" height="600"></iframe><div style="height:1500px">Pie</div>',
  `addEventListener('message', (e) => { if (e.data.tall) document.querySelector('iframe').style.height = e.data.tall + ${spare} + 'px'; });`);

const FRAMES = { 'sb.luckia.es': (bets) => luckia(bets.luckia || []), 'sb.paf.es': (bets, url) => (/^\/(fin|rueda)/.test(url) ? endless(bets.speedybet || [], /rueda/.test(url)) : kambi(bets.speedybet || [], true)) };
module.exports = { PAGES, REF, FRAMES };
