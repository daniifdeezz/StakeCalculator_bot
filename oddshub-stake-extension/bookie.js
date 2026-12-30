// Runs on the bookmakers (Retabet, PokerStars, Betfair, Luckia, Winamax, PAF, 888sport). Only READS the page: when you arrive from
// an OddsHub link, it finds the odds in the bet slip, works out the stake and
// hands it to the extension, which copies the amount to the clipboard and
// fills OddsHub's Track bet. It never types, bets or presses any odds. For an alert's
// bet in Paf / Speedybet it unfolds the match's section and, when you choose a line in
// the card, moves the market's slider to it.
// It may scroll to a market and frame it (PokerStars cards, the option of an OddsHub bet) and, right after an
// OddsHub link, reopen the bet's page (PAF / LeoVegas after logging in).
(() => {
  'use strict';

  const parseNum = (s) => parseFloat(String(s).replace(',', '.'));
  const eventIdOf = (href) => ((href || '').match(/\/(\d{5,})\/?(?:[?#]|$)/) || [])[1] || null;
  // Last path segment of a link, e.g. ".../suecia-division-2-femenina/ifk-goteborg-umea-ik"
  // -> "ifk-goteborg-umea-ik".
  function slugOf(href) {
    if (!href) return null;
    try {
      const segs = new URL(href, location.origin).pathname.toLowerCase().split('/').filter(Boolean);
      return segs.length ? decodeURIComponent(segs[segs.length - 1]) : null;
    } catch (e) {
      return null;
    }
  }

  // Retabet bet slip (real markup):
  //   li.ticket__item.jsl
  //     a.jt_bcEvento[href=".../<event id>"]
  //     li.ticket__option.jop[data-odd="1,27"][data-st="Active"]
  //     input.form__field_amount
  function retabetSelections() {
    const items = [...document.querySelectorAll('li.ticket__item.jsl, li.ticket__item--simple')];
    const sels = [];
    for (const it of items) {
      const opt = it.querySelector('.ticket__option[data-odd], [data-odd]');
      if (!opt) continue;
      const odds = parseNum(opt.getAttribute('data-odd') || opt.getAttribute('data-pr'));
      if (!(odds > 1)) continue;
      const link = it.querySelector('a[href*="/deportes/"], a.jt_bcEvento, a[href]');
      const eventId = eventIdOf(link && link.getAttribute('href'));
      sels.push({
        id: opt.getAttribute('data-i') || eventId + '|' + it.textContent.replace(/\s+/g, ' ').trim().slice(0, 80),
        odds,
        eventKey: eventId,
        event: link ? (link.title || link.textContent).trim() : '',
        text: it.textContent.replace(/\s+/g, ' ').trim().slice(0, 200),
        active: !opt.getAttribute('data-st') || /active/i.test(opt.getAttribute('data-st')),
      });
    }
    return sels;
  }

  // Retabet's receipt once the bet is placed ("Boleto realizado"; real markup):
  //   .ticket__content--receipt
  //     .userbets__bet-item  a.jt_rbEvento[href=".../<event id>"][title="Home - Away"]
  //       li.jop.userbets__option[data-pr="2,1"]      (the odds)
  //     .userbets__footer-item  .userbets__stake-type "Importe apostado"  .userbets__stake-price "16,00 €"
  // Only a single bet of the OddsHub link's event: a receipt left from the
  // bet before (another event) is not this one.
  function retabetReceipt(p) {
    const rc = document.querySelector('.ticket__content--receipt');
    if (!rc || !visible(rc) || !seenSince(rc, p.ts)) return null;
    const items = rc.querySelectorAll('.userbets__bet-item');
    if (items.length !== 1) return null;
    const link = items[0].querySelector('a[href]');
    const ev = eventIdOf(link && link.getAttribute('href'));
    const want = p.eventId || eventIdOf(p.href);
    if (!ev || !want || ev !== String(want)) return null;
    const opt = items[0].querySelector('[data-pr]');
    let odds = opt ? parseNum(opt.getAttribute('data-pr')) : NaN;
    if (!(odds > 1)) {
      const lab = [...items[0].querySelectorAll('span')].find((x) => /^cuota:?$/i.test(x.textContent.trim()));
      odds = lab && lab.nextElementSibling ? parseNum(lab.nextElementSibling.textContent.trim()) : NaN;
    }
    let euros = NaN;
    for (const row of rc.querySelectorAll('.userbets__footer-item')) {
      const t = row.querySelector('.userbets__stake-type');
      if (t && /importe apostado/i.test(t.textContent)) {
        const v = row.querySelector('.userbets__stake-price');
        euros = v ? parseMoney(v.textContent) : NaN;
      }
    }
    return odds > 1 && euros > 0 ? { odds, euros } : null;
  }

  // PokerStars bet slip (real markup):
  //   div.ticket-card-item-theme
  //     a[href="/apuestas-deportivas/eventos-deportivos/<sport>/<league>/<event slug>"]
  //       div "Home"  div "Away"  span date
  //     span "3.00 "  button[data-qa="ticket-delete-<selection id>"]
  function pokerstarsSelections() {
    const sels = [];
    for (const del of document.querySelectorAll('button[data-qa^="ticket-delete-"]')) {
      const id = del.getAttribute('data-qa').slice('ticket-delete-'.length);
      // Odds: the figure right before the delete button.
      let odds = NaN;
      const cands = [del.previousElementSibling, ...(del.parentElement ? del.parentElement.querySelectorAll('span') : [])];
      for (const c of cands) {
        const m = c && c.textContent.trim().match(/^(\d{1,4}[.,]\d{1,3})$/);
        if (m) { odds = parseNum(m[1]); break; }
      }
      if (!(odds > 1)) continue;
      let card = del.closest('.ticket-card-item-theme');
      for (let el = del.parentElement, i = 0; !card && el && i < 8; i++, el = el.parentElement) {
        if (el.querySelector('a[href*="/apuestas-deportivas/"]')) card = el;
      }
      const link = card && card.querySelector('a[href*="/apuestas-deportivas/"], a[href]');
      const names = link ? [...link.querySelectorAll('div')].filter((d) => !d.querySelector('div'))
        .map((d) => d.textContent.trim()).filter(Boolean) : [];
      sels.push({
        id,
        odds,
        eventKey: slugOf(link && link.getAttribute('href')),
        event: names.join(' - ') || (link ? link.textContent.trim() : ''),
        text: (card || del.parentElement || del).textContent.replace(/\s+/g, ' ').trim().slice(0, 200),
        active: !del.disabled,
      });
    }
    return sels;
  }

  // Betfair Sportsbook bet slip (real markup; class names are hashed, so it
  // goes by the inputs' labels):
  //   article ...-single
  //     span ...-title "Menos 3,5 Goles"   span ...-subtitle "... - Odense BK (W) - Koge (W)"
  //     input[aria-label="Cuotas"][value="1.90"]           (read-only)
  //     input#SIMPLE_SELECTION:[<market>-<selection>][aria-label="Cantidad apostada"]
  // OddsHub links Betfair to its home page only, so there is no event key.
  function betfairSelections() {
    const sels = [];
    for (const stake of document.querySelectorAll('input[aria-label="Cantidad apostada"], input[id^="SIMPLE_SELECTION"]')) {
      let box = stake.parentElement;
      for (let i = 0; box && i < 14 && !box.querySelector('input[aria-label="Cuotas"]'); i++) box = box.parentElement;
      const oddsIn = box && box.querySelector('input[aria-label="Cuotas"]');
      if (!oddsIn) continue;
      const odds = parseNum(oddsIn.value);
      if (!(odds > 1)) continue;
      // The selection's card: the outer <article> (title and odds live in it).
      const card = stake.closest('article') || box;
      const txt = (sel) => { const el = card.querySelector(sel); return el ? el.textContent.trim() : ''; };
      const event = [txt('[class*="-title"]'), txt('[class*="-subtitle"]')].filter(Boolean).join(' · ');
      sels.push({ id: stake.id || event, odds, eventKey: null, event, active: !oddsIn.disabled });
    }
    return sels;
  }

  // Betfair's receipt once the bet is placed ("Apuesta realizada con éxito"):
  // each selection's "Cuotas" and "Cantidad apostada" are <dt>/<dd> pairs. The
  // slip's inputs are gone by then, so this is what says the stake and odds
  // you actually got (a stake typed and placed within a second is never seen
  // in the input).
  function betfairReceipt(p) {
    // a label is a <dt> (or a bare text element) whose value is the next element
    const dts = [...document.querySelectorAll('dt')];
    if (!dts.some((e) => /^(apuesta total|cantidad apostada)$/i.test(e.textContent.trim()))) return null;  // cheap: no receipt
    const label = (re) => {
      const hit = dts.filter((e) => re.test(e.textContent.trim()));
      return hit.length ? hit : [...document.querySelectorAll('span, p, div, label')]
        .filter((e) => !e.childElementCount && re.test(e.textContent.trim()));
    };
    const value = (dt) => {
      const dd = dt.nextElementSibling || (dt.parentElement && dt.parentElement.nextElementSibling);
      return dd ? parseNum(dd.textContent.replace(/[^\d.,]/g, '')) : NaN;
    };
    const stakes = label(/^cantidad apostada$/i);
    if (!stakes.length) return null;
    let box = stakes[0].parentElement;
    for (let i = 0; box && i < 12 && !/apuesta realizada/i.test(box.textContent); i++) box = box.parentElement;
    if (!box || !/apuesta realizada/i.test(box.textContent) || !seenSince(box, p.ts)) return null;
    // the bet of the OddsHub link: one of its team names is on the receipt
    const txt = plain(box.textContent);
    const teams = String(p.match || '').split(/\s+(?:v|vs\.?|-)\s+/i).map((t) => plain(t).split(' ').filter((w) => w.length >= 4)[0]).filter(Boolean);
    if (teams.length && !teams.some((w) => txt.includes(w))) return null;
    const rows = [];
    for (const dt of stakes) {
      let card = dt.parentElement;
      for (let i = 0; card && i < 6 && !label(/^cuotas$/i).some((c) => card.contains(c)); i++) card = card.parentElement;
      const oddsDt = card && label(/^cuotas$/i).find((c) => card.contains(c));
      const odds = oddsDt ? value(oddsDt) : NaN, euros = value(dt);
      if (odds > 1 && euros > 0) rows.push({ odds, euros });
    }
    if (!rows.length) return null;
    rows.sort((a, b) => Math.abs(a.odds - p.price) - Math.abs(b.odds - p.price));
    return rows[0].odds < p.price * 1.6 && rows[0].odds > p.price / 1.6 ? rows[0] : null;
  }

  // Luckia bet slip (real markup):
  //   div.lp-bs-pic
  //     a.lp-bs-pic__content[href=".../<event id>/"][title="Home vs Away"]
  //       .lp-bs-pic__market-name "Hándicap 0.5"   .lp-bs-pic__pic-name "América de Cali (-0.5)"
  //       span.lp-bs-pic__pic-value "1,57"
  //     span.lp-bs-pic__denied (hidden unless the pick is refused)
  //   input.lp-field_input_amount (one amount for the ticket)
  function luckiaSelections() {
    const sels = [];
    for (const pic of document.querySelectorAll('.lp-bs-pic')) {
      const val = pic.querySelector('.lp-bs-pic__pic-value');
      const odds = val ? parseNum(val.textContent.trim()) : NaN;
      if (!(odds > 1)) continue;
      const link = pic.querySelector('a.lp-bs-pic__content, a[href]');
      const eventId = eventIdOf(link && link.getAttribute('href'));
      const txt = (sel) => { const el = pic.querySelector(sel); return el ? el.textContent.trim() : ''; };
      const market = txt('.lp-bs-pic__market-name');
      const pick = txt('.lp-bs-pic__pic-name');
      const denied = pic.querySelector('.lp-bs-pic__denied');
      sels.push({
        id: eventId + '|' + market + '|' + pick,
        odds,
        eventKey: eventId,
        event: [link ? link.title || txt('.lp-bs-pic__team-name') : '', market, pick].filter(Boolean).join(' · '),
        active: !(denied && !denied.classList.contains('hidden')),
      });
    }
    return sels;
  }

  // Winamax basket (real markup, styled-components: only data-testid is stable):
  //   div
  //     div  div "20"  div "€"
  //     input[data-testid="basket-stake-input"][placeholder="Importe"]
  //   div  div  div "1,98"   (the odds, next to the stake)
  // No event key: the bet is told by its odds (like Betfair).
  const ODDS_LEAF = /^\d{1,3}[.,]\d{2,3}$/;
  function oddsNear(stake) {
    let box = stake.parentElement;
    for (let i = 0; box && box !== document.body && i < 5; i++, box = box.parentElement) {
      const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      let n;
      while ((n = w.nextNode())) {
        const t = n.nodeValue.trim();
        if (ODDS_LEAF.test(t) && n.parentElement && visible(n.parentElement)) return { odds: parseNum(t), box };
      }
    }
    return null;
  }
  // A receipt is only this link's when it showed up after the link was opened
  // (a pop-up left from the bet before is not).
  const firstSeen = new WeakMap();
  function seenSince(el, ts) {
    if (!firstSeen.has(el)) firstSeen.set(el, Date.now());
    return firstSeen.get(el) >= ts;
  }
  // Winamax's receipt pop-up (real markup, only its words are stable):
  //   div "Apuesta realizada"
  //   span "Importe"  div > div "16,00 €"
  //   span "Cuota"    div > div "1,98"
  // No event in it: told by its odds (near OddsHub's) and by appearing after
  // the link was opened.
  function winamaxReceipt(p) {
    const x = document.evaluate("//*[normalize-space(text())='Apuesta realizada']", document.body, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
    const head = x.singleNodeValue;
    if (!head || !visible(head)) return null;
    let box = head.parentElement;
    const lab = (b, re) => [...b.querySelectorAll('span, div')].find((e) => !e.childElementCount && re.test(e.textContent.trim()));
    for (let i = 0; box && i < 5 && !(lab(box, /^importe$/i) && lab(box, /^cuota$/i)); i++) box = box.parentElement;
    if (!box) return null;
    const val = (re) => {
      const l = lab(box, re);
      const v = l && l.nextElementSibling;
      return v ? v.textContent.replace(/ /g, ' ').trim() : '';
    };
    const odds = parseNum(val(/^cuota$/i)), euros = parseMoney(val(/^importe$/i));
    if (!(odds > 1) || !(euros > 0) || !seenSince(box, p.ts)) return null;
    if (p.price && Math.abs(odds - p.price) / p.price > 0.15) return null;
    return { odds, euros };
  }
  // PokerStars' receipt ("¡Enhorabuena! Tu apuesta se realizó con éxito"):
  //   [data-qa="ticket-sell-success-total-odd"] "2.30"
  //   [data-qa="ticket-sell-success-stake"] b "13,00€"
  // No event in it: told by its odds and by appearing after the link.
  function pokerstarsReceipt(p) {
    const o = document.querySelector('[data-qa="ticket-sell-success-total-odd"]');
    const st = document.querySelector('[data-qa="ticket-sell-success-stake"]');
    if (!o || !st || !visible(o)) return null;
    const odds = parseNum(o.textContent.trim()), euros = parseMoney(st.textContent.replace(/ /g, ' '));
    if (!(odds > 1) || !(euros > 0) || !seenSince(o, p.ts)) return null;
    if (p.price && Math.abs(odds - p.price) / p.price > 0.15) return null;
    return { odds, euros };
  }
  function winamaxSelections() {
    const sels = [];
    for (const stake of document.querySelectorAll('input[data-testid="basket-stake-input"]')) {
      if (!visible(stake)) continue;
      const near = oddsNear(stake);
      if (!near || !(near.odds > 1)) continue;
      // the selection's card: up from the odds while the text stays short
      let card = near.box;
      while (card.parentElement && card.parentElement !== document.body && (card.parentElement.textContent || '').length < 400 &&
        card.parentElement.querySelectorAll('input[data-testid="basket-stake-input"]').length === 1) card = card.parentElement;
      const event = (card.textContent || '').replace(/\s+/g, ' ').replace(/\d+(?:[.,]\d+)?\s*€/g, '').trim().slice(0, 120);
      sels.push({ id: 'wmx|' + event.replace(/\d{1,3}[.,]\d{2,3}/g, '').trim(), odds: near.odds, eventKey: null, event, active: !stake.disabled });
    }
    return sels;
  }

  // Kambi bet slip (PAF, LeoVegas; real markup):
  //   section.mod-KambiBC-betslip-outcome__stake-container
  //     span.mod-KambiBC-betslip-outcome__odds "1.95"
  //     input#mod-KambiBC-betslip-stake-input-outcome-<outcome id>.mod-KambiBC-stake-input
  //       [aria-label="Apuesta de entrada para <event>"][placeholder="0.00€"]
  // No event key in the slip: the bet is told by its odds.
  // Kambi's receipt ("¡Tu apuesta se ha realizado!"; real markup):
  //   .mod-KambiBC-betslip__receipt
  //     li.mod-KambiBC-receipt__outcome  a[href="#/event/<event id>"]  .mod-KambiBC-receipt-outcome-item__odds "2.02"
  //     dt "Cuotas totales:" dd "2.02"   span.mod-KambiBC-betslip-receipt__stake "5.00€"
  // A single bet of the OddsHub link's event (paf.es/apuestas#event/<id>);
  // a link without the id: one that showed up after it, at odds near OddsHub's.
  function kambiReceipt(p) {
    const rc = document.querySelector('.mod-KambiBC-betslip__receipt');
    if (!rc || !visible(rc)) return kambiDone(p);
    if (!seenSince(rc, p.ts)) return null;
    const outs = rc.querySelectorAll('.mod-KambiBC-receipt__outcome');
    if (outs.length !== 1) return outs.length ? null : kambiDone(p);
    const a = outs[0].querySelector('a[href*="event/"]');
    const ev = ((a && a.getAttribute('href')) || '').match(/event\/(\d+)/);
    const want = String(p.href || '').match(/#\/?event\/(\d+)/);
    const oEl = outs[0].querySelector('.mod-KambiBC-receipt-outcome-item__odds');
    let odds = oEl ? parseNum(oEl.textContent.trim()) : NaN;
    if (!(odds > 1)) {
      const dt = [...rc.querySelectorAll('dt')].find((d) => /cuotas? totales?/i.test(d.textContent));
      odds = dt && dt.nextElementSibling ? parseNum(dt.nextElementSibling.textContent.trim()) : NaN;
    }
    const st = rc.querySelector('.mod-KambiBC-betslip-receipt__stake');
    const euros = st ? parseMoney(st.textContent.replace(/ /g, ' ')) : NaN;
    if (!(odds > 1) || !(euros > 0)) return null;
    if (want && ev) return want[1] === ev[1] ? { odds, euros } : null;
    if (p.price && Math.abs(odds - p.price) / p.price > 0.15) return null;
    return { odds, euros };
  }
  // A receipt laid out some other way (Speedybet's may be): it says the bet went in, the slip has no
  // stake box any more and a stake had just been typed in it: that one, at the odds the slip had.
  const DONE_RE = /(apuesta|bolet[oí]n?)\b.{0,25}\b(realizad|aceptad|confirmad|registrad)[oa]|bet (has been |was )?(placed|accepted)/i;
  let typedHere = null;     // { ts (pending's), at, odds, euros }: the last stake typed in the slip
  function kambiDone(p) {
    const t = typedHere;
    if (!t || t.ts !== p.ts || Date.now() - t.at > 5 * 60e3 || [...document.querySelectorAll(BOOKIES.kambi.slipWidget)].some(visible)) return null;
    for (const box of document.querySelectorAll('[class*="receipt" i], [class*="betslip" i]')) {
      const txt = visible(box) ? (box.innerText || '').replace(/\s+/g, ' ').trim() : '';
      if (txt && txt.length < 700 && DONE_RE.test(txt) && !/(no|sin) .{0,25}(realizad|aceptad)|rechazad|rejected|not (been )?(placed|accepted)/i.test(txt)) return { odds: t.odds, euros: t.euros };
    }
    return null;
  }
  // Luckia's receipt ("Apuesta realizada con éxito"; real markup):
  //   .lp-betslip__success
  //     .lp-bs-bets-amount__totalodds .lp-bs-bets-amount__ticket-value-text " 2,18 "
  //     .lp-bs-bets-amount__ticket (with .lp-bs-bets-amount__pairs-count) ... "1"
  //     .lp-bs-bets-amount__ticket.total-amount ... "16,00 €"
  // No event in it: a single bet that showed up after the link, at odds near OddsHub's.
  function luckiaReceipt(p) {
    const rc = document.querySelector('.lp-betslip__success');
    if (!rc || !visible(rc)) return null;
    const val = (row) => { const v = row && row.querySelector('.lp-bs-bets-amount__ticket-value-text'); return v ? v.textContent.replace(/ /g, ' ').trim() : ''; };
    const pairs = rc.querySelector('.lp-bs-bets-amount__pairs-count');
    const n = pairs ? parseInt(val(pairs.closest('.lp-bs-bets-amount__ticket')), 10) : 1;
    if (n !== 1) return null;
    const odds = parseNum(val(rc.querySelector('.lp-bs-bets-amount__totalodds')));
    const euros = parseMoney(val(rc.querySelector('.lp-bs-bets-amount__ticket.total-amount')));
    if (!(odds > 1) || !(euros > 0) || !seenSince(rc, p.ts)) return null;
    if (p.price && Math.abs(odds - p.price) / p.price > 0.15) return null;
    return { odds, euros };
  }
  // Sportium (real markup, every piece has its data-testid):
  // the slip: [data-testid="ta-SingleBetContainer-<selection id>"]
  //     ta-DefaultBetContent-selectionName "Dubai Basketball +2.5" / "+de 153.5"
  //     ta-DefaultBetContent-marketName "Ganador con Handicap (Prórroga Incl.)"
  //     ta-DefaultBetContent-eventName "Dubai Basketball v Panathinaikos"
  //     ta-BetslipOdds-price "1.80"   input[data-testid="ta-StakeInput"]
  // the receipt: [data-testid="ta-Bet"]
  //     ta-BetInfoView-type-SGL "Simple"   ta-PartView-selectionName "BC Batumi +29.5"
  //     ta-LegView-eventName "KK Split v BC Batumi"   ta-LegView-odds "2.05"
  //     ta-PlacedBetReceiptView-receiptNumber "Recibo Nº: …"   ta-TotalStakeValue "16,00 €"
  const taVal = (box, k) => { const v = box.querySelector('[data-testid="ta-' + k + '"]'); return v ? v.textContent.replace(/\u200b/g, '').replace(/\s+/g, ' ').trim() : ''; };
  const TEAM_WORDS = /^(?:REAL|CLUB|CITY|UNITED|BASKET|BASKETBALL|WOMEN|DEPORTIVO|ATLETICO|SPORTING|TEAM)$/;
  // is this event the link's? (a team's own word in it, or its start: «Croatia», «Croacia»)
  function sameMatch(event, p) {
    const ws = (t) => plain(t).split(/[^A-Z0-9]+/).filter((w) => w.length >= 3 && !TEAM_WORDS.test(w)), has = ws(event);
    return ws((p && p.match) || '').some((w) => has.some((x) => x === w || (w.length > 4 && x.slice(0, 4) === w.slice(0, 4))));
  }
  function sportiumSelections() {
    const sels = [];
    for (const box of document.querySelectorAll('[data-testid^="ta-SingleBetContainer-"]')) {
      const odds = parseNum(taVal(box, 'BetslipOdds-price'));
      if (!(odds > 1) || !visible(box)) continue;
      const pick = taVal(box, 'DefaultBetContent-selectionName'), event = taVal(box, 'DefaultBetContent-eventName');
      sels.push({ id: box.dataset.testid, odds, eventKey: sameMatch(event, pending) ? 'match' : 'otro', text: pick,
        event: [event, taVal(box, 'DefaultBetContent-marketName'), pick].filter(Boolean).join(' · '), active: true });
    }
    return sels;
  }
  // the single bet of the link's match, on its market, at odds near OddsHub's
  function sportiumReceipt(p) {
    const kind = p.line && p.line.kind, rows = [];
    for (const n of document.querySelectorAll('[data-testid="ta-PlacedBetReceiptView-receiptNumber"]')) {
      const bet = visible(n) && n.closest('[data-testid="ta-Bet"]');
      if (!bet || !bet.querySelector('[data-testid="ta-BetInfoView-type-SGL"]') || bet.querySelectorAll('[data-testid="ta-LegView-odds"]').length !== 1) continue;
      const odds = parseNum(taVal(bet, 'LegView-odds')), euros = parseMoney(taVal(bet, 'TotalStakeValue'));
      const pick = taVal(bet, 'PartView-selectionName'), event = taVal(bet, 'LegView-eventName');
      if (!seenSince(bet, p.ts) || !(odds > 1) || !(euros > 0)) continue;
      if (p.match && !sameMatch(event, p)) continue;
      if (kind && (kind === 'total') !== /(?:^|\s)(?:[+-]\s?de|m[aá]s|menos|over|under)(?:\s|$)/i.test(pick)) continue;
      if (p.price && Math.abs(odds - p.price) / p.price > 0.35) continue;
      rows.push({ odds, euros, pick });
    }
    return rows.length ? rows.reduce((a, b) => (Math.abs(b.odds - p.price) < Math.abs(a.odds - p.price) ? b : a)) : null;
  }
  function kambiSelections() {
    const sels = [];
    for (const stake of document.querySelectorAll('input.mod-KambiBC-stake-input, input[id^="mod-KambiBC-betslip-stake-input"]')) {
      if (!visible(stake)) continue;
      const box = stake.closest('.mod-KambiBC-betslip-outcome__stake-container') || stake.parentElement;
      let card = box;
      for (let i = 0; card && i < 6 && !card.querySelector('.mod-KambiBC-betslip-outcome__odds'); i++) card = card.parentElement;
      const oddsEl = card && card.querySelector('.mod-KambiBC-betslip-outcome__odds');
      const odds = oddsEl ? parseNum(oddsEl.textContent.trim()) : NaN;
      if (!(odds > 1)) continue;
      // the outcome's whole card (name, market, event), if Kambi wraps it
      const outer = stake.closest('[class*="mod-KambiBC-betslip-outcome "], [class$="mod-KambiBC-betslip-outcome"], li, article') || card;
      const event = String(stake.getAttribute('aria-label') || '').replace(/^apuesta de entrada para\s*/i, '').trim() ||
        (outer.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
      const susp = /suspend|closed|cerrad|no disponible|unavailable/i.test(String(outer.className) + ' ' + (outer.textContent || '').slice(0, 300));
      sels.push({ id: stake.id || 'kambi|' + event, odds, eventKey: null, event, text: (outer.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200), active: !stake.disabled && !susp });
    }
    return sels;
  }

  // 888sport (Spectate; real markup of the event page):
  //   div#PreplayEvent[data-event-id="8762105"]
  //     div.PreplayMarkets[data-market-id][data-event-id]
  //       .PreplayMarkets__heading > span "Ganador del partido"
  //       li > span.selection_name "Avila"
  //            div.bet-button-new.bet-button-new--selected[data-test-id="selection;selected"] "29.00"
  //   span[data-test-id="breadcrumb;L5"] "Avila contra Real Madrid"
  // Its slip ("Talón de apuestas", aside.l__sidebar; real markup):
  //   div.fullslip__selection[data-selection-id]
  //     .fullslip__event-name[data-event-id="8762105"] "Avila contra Real Madrid"
  //     .fullslip__selection-name "Avila"   .fullslip__market-name "Ganador del partido"
  //     .fullslip__selection-price "34.00"
  //     input.fullslip__stake-value[placeholder="0,00"]
  // The slip first; with it hidden (a narrow window), the pressed button of
  // the event page, which 888 keeps marked while the pick is in the slip.
  const SEL888 = '.bet-button-new--selected, [data-test-id="selection;selected"]';
  const txt888 = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  function sport888Slip() {
    const sels = [];
    for (const card of document.querySelectorAll('.fullslip__selection, [data-test-id^="betslip;selection-"]')) {
      if (!card.matches('[data-selection-id], .fullslip__selection') || !visible(card)) continue;
      const priceEl = card.querySelector('.fullslip__selection-price, [data-test-id="betslip;selection-price"]');
      const m = txt888(priceEl).match(/\d{1,4}[.,]\d{1,3}/);
      const odds = m ? parseNum(m[0]) : NaN;
      if (!(odds > 1)) continue;
      const evEl = card.querySelector('[data-event-id]');
      const event = [txt888(evEl).replace(/\s+contra\s+/i, ' - '),
        [txt888(card.querySelector('.fullslip__market-name')), txt888(card.querySelector('.fullslip__selection-name'))].filter(Boolean).join(': ')]
        .filter(Boolean).join(' · ').slice(0, 140);
      const off = /suspend|disabled|locked|closed|unavailable/i.test(String(card.className) + ' ' + String(priceEl && priceEl.className)) ||
        /suspendid|no disponible|cerrad/i.test(card.textContent || '');
      sels.push({ id: '888|' + (card.getAttribute('data-selection-id') || event), odds, eventKey: evEl ? evEl.getAttribute('data-event-id') : null, event, active: !off });
    }
    return sels;
  }
  function sport888Selections() {
    const slip = sport888Slip();
    if (slip.length) return slip;
    const sels = [];
    const crumb = document.querySelector('[data-test-id="breadcrumb;L5"]');
    const teams = [...document.querySelectorAll('.PreplayScoreboard__team-name-text, [class*="Scoreboard__team-name-text"]')]
      .map((t) => t.textContent.trim()).filter(Boolean);
    const match = (crumb ? crumb.textContent.trim().replace(/\s+contra\s+/i, ' - ') : '') || teams.slice(0, 2).join(' - ');
    for (const btn of document.querySelectorAll(SEL888)) {
      if (!visible(btn)) continue;
      const m = (btn.textContent || '').match(/\d{1,4}[.,]\d{1,3}/);
      const odds = m ? parseNum(m[0]) : NaN;
      if (!(odds > 1)) continue;
      const market = btn.closest('[data-market-id], [data-test-id="market-collapse-container"]');
      const head = market && market.querySelector('[class*="Markets__heading"] > span');
      const li = btn.closest('li');
      const nameEl = li && li.querySelector('.selection_name');
      const name = ((nameEl || li || btn).textContent || '').replace(/\s+/g, ' ').replace(/\d{1,4}[.,]\d{2,3}\s*$/, '').trim();
      const evEl = btn.closest('[data-event-id]');
      const event = [match, [head && head.textContent.trim(), name].filter(Boolean).join(': ')].filter(Boolean).join(' · ').slice(0, 140);
      const off = /disabled|suspend|locked|closed/i.test(String(btn.className)) || btn.getAttribute('aria-disabled') === 'true';
      sels.push({ id: '888|' + (btn.getAttribute('data-selection-id') || event), odds, eventKey: evEl ? evEl.getAttribute('data-event-id') : null, event, active: !off });
    }
    return sels;
  }

  // sels: slip selections; old: ids that were already in the slip when the
  // OddsHub link was opened (leftovers, never copied).
  function pickSelection(p, sels, old) {
    // at the odds of a line of the page (one of the slider's, not in view: only if the slip says that line)
    const ofLine = (s) => live.rows.some((r) => Math.abs(r.odds - s.odds) < 1e-9 && (!r.far || same(r.hdp, (lineIn(s.text || s.event, p) || {}).hdp)));
    if (!sels.length) return { none: true };
    const fresh = sels.filter((s) => !old.has(s.id));
    // Match by event only if the slip says which event each pick is from.
    const key = sels.some((s) => s.eventKey) ? bookie.eventKey(p) : null;
    const ofEvent = (list) => (key ? list.filter((s) => s.eventKey === key) : list);
    // The selection of the event OddsHub linked to; if the link had no id,
    // the one whose odds are closest to OddsHub's price.
    let pool = ofEvent(fresh);
    if (!pool.length) {
      const left = ofEvent(sels);
      if (!left.length) return { mismatch: sels.map((s) => s.event + ' @ ' + s.odds).join(' | ') };
      // Already there when the page loaded: many casas put the link's bet in
      // the slip at once, before the first look. Of the link's own event (the
      // slip says so) with odds near OddsHub's, or (no event in the slip, as
      // Betfair) the only bet there at OddsHub's odds or at those of a line of the page: it is this bet. Only
      // an older bet on another price stays a leftover.
      const near = (s, tol) => p.price && Math.abs(s.odds - p.price) / p.price <= tol;
      const mine = key ? left.filter((s) => near(s, 0.15)) : (sels.length === 1 ? left.filter((s) => near(s, 0.05) || ofLine(s)) : []);
      if (!mine.length) return { leftover: left[0].event || 'selección sin nombre' };
      pool = mine;
    }
    const best = p.price
      ? pool.reduce((a, b) => (Math.abs(b.odds - p.price) < Math.abs(a.odds - p.price) ? b : a))
      : pool[0];
    // Odds far from OddsHub's price mean another bet (without an event to
    // match) or another market of the same event.
    // (but for another line of the market you took from the card's list)
    if (p.price && Math.abs(best.odds - p.price) / p.price > 0.35 && !ofLine(best)) {
      return { mismatch: best.event + ' @ ' + best.odds + ' (' + fromName(p) + ' ' + p.price + ')' };
    }
    if (!best.active) return { suspended: best.event };
    return { odds: best.odds, id: best.id, event: best.event, text: best.text || best.event };
  }

  // integer: the stake field takes no decimals. decimal: separator to copy.
  // eventKey(pending): how the OddsHub link identifies the event, comparable
  // with each slip selection's eventKey.
  const BOOKIES = {
    retabet: {
      host: /(^|\.)retabet\.es$/i, name: 'Retabet', integer: true,
      selections: retabetSelections,
      eventKey: (p) => p.eventId || eventIdOf(p.href),
      slipWidget: '.betslip__main, [data-sn="Betslip"], article.ticket',
      receipt: retabetReceipt,
    },
    pokerstars: {
      host: /(^|\.)pokerstars\.es$/i, name: 'PokerStars', integer: false, decimal: '.',
      selections: pokerstarsSelections,
      eventKey: (p) => slugOf(p.href),
      slipWidget: '[data-qa="biglietto_singola"], .ticket-card-item-theme, input[data-qa="biglietto_puntata"]',
      receipt: pokerstarsReceipt,
    },
    luckia: {
      host: /(^|\.)luckia\.es$/i, name: 'Luckia', integer: false, decimal: ',',
      selections: luckiaSelections,
      eventKey: (p) => p.eventId || eventIdOf(p.href),
      slipWidget: '.lp-betslip__content, .lp-bs-pics',
      receipt: luckiaReceipt,
    },
    betfair: {
      host: /(^|\.)betfair\.es$/i, name: 'Betfair', integer: false, decimal: '.',
      selections: betfairSelections,
      eventKey: () => null,
      slipWidget: 'input[aria-label="Cantidad apostada"], [class*="singlesScrollable"], [class*="betslip" i]',
      receipt: betfairReceipt,
      noGeneric: true, // the page gives nothing to tell the right figure apart
    },
  };
  BOOKIES.winamax = {
    host: /(^|\.)winamax\.es$/i, name: 'Winamax', integer: false, decimal: ',',
    selections: winamaxSelections,
    eventKey: () => null,
    slipWidget: 'input[data-testid="basket-stake-input"]',
    receipt: winamaxReceipt,
    noGeneric: true,
  };
  BOOKIES.kambi = {
    host: /(^|\.)(paf|leovegas|speedybet)\.es$/i, name: /leovegas/i.test(location.hostname) ? 'LeoVegas' : /speedybet/i.test(location.hostname) ? 'Speedybet' : 'PAF', integer: false, decimal: '.',
    selections: kambiSelections,
    eventKey: () => null,
    slipWidget: 'input.mod-KambiBC-stake-input, .mod-KambiBC-betslip-outcome__stake-container',
    slipShell: '.mod-KambiBC-betslip__wrapper, .mod-KambiBC-betslip',
    receipt: kambiReceipt,
    noGeneric: true,
  };
  BOOKIES.sport888 = {
    host: /(^|\.)888sport\.es$/i, name: '888sport', integer: false, decimal: ',',
    selections: sport888Selections,
    slipWidget: '.fullslip__selection, input.fullslip__stake-value',
    slipShell: '.betslip .fullslip, .fullslip',
    // ".../avila-contra-real-madrid-e-8762105/"
    eventKey: (p) => ((p.href || '').match(/-e-(\d{5,})/) || [])[1] || p.eventId || null,
  };
  BOOKIES.sportium = {
    host: /(^|\.)sportium\.es$/i, name: 'Sportium', integer: false, decimal: ',',
    selections: sportiumSelections,
    eventKey: (p) => (p.match ? 'match' : null),
    slipWidget: 'input[data-testid="ta-StakeInput"]',
    slipShell: '[data-testid="ta-Betslip"]',
    receipt: sportiumReceipt,
    noGeneric: true,
  };
  // OddsHub's staking plan, as read by content.js from its settings panel.
  const PLAN_DEFAULTS = { bankroll: 100, kelly: 25, maxUnits: 2, unitValue: 0, currency: '' };
  let plan = { ...PLAN_DEFAULTS };
  const PENDING_MAX_AGE = 30 * 60 * 1000;
  // The line in your casa's slip ("Más de 183,5", "Lakers -5,5"): when the casa moved it
  // from OddsHub's, the fair is Pinnacle's for that line (pending.line.fairs, kept live by
  // «📡 Alertas»). -> { hdp, fair } or null
  let slipLine = null;      // { ts (pending's), hdp, fair }
  function lineIn(text, p) {
    const L = p && p.line;
    if (!L || !L.fairs || !text) return null;
    const t = String(text).replace(/\u2212/g, '-');
    const num = (s) => parseFloat(String(s).replace(/\s/g, '').replace(',', '.'));
    const quarter = (x) => Number.isFinite(x) && Math.abs(x * 4 - Math.round(x * 4)) < 1e-6;
    const span = L.kind === 'total' ? (L.goals ? 3 : 15) : (L.goals ? 2 : 8);
    const cands = [];
    if (L.kind === 'total') {
      const word = L.side === 'a' ? '(?:m[aá]s(?:\\s+de)?|over|\\+\\s?de)' : '(?:menos(?:\\s+de)?|under|-\\s?de)';
      const re = new RegExp('(?:^|[^a-záéíóúñ])' + word + '\\s*\\(?\\s*\\+?\\s*(\\d{1,3}(?:[.,]\\d{1,2})?)(?![.,]?\\d)', 'gi');
      for (const m of t.matchAll(re)) cands.push(num(m[1]));
    } else if (L.kind === 'spread') {
      // the side's own handicap, signed ("(-0.5)", "+5,5"); stored from the home side
      for (const m of t.matchAll(/(?:^|[\s(])([+-]\s?\d{1,2}(?:[.,]\d{1,2})?)(?=[\s)]|$)/g)) {
        const v = num(m[1]);
        cands.push(L.side === 'a' ? v : -v);
      }
    }
    const ok = cands.filter((x) => quarter(x) && Math.abs(x - L.hdp) <= span);
    if (!ok.length) return null;
    const hdp = ok.reduce((a, b) => (Math.abs(b - L.hdp) < Math.abs(a - L.hdp) ? b : a));
    const fair = L.fairs[String(Math.round(hdp * 4) / 4)];
    return fair > 1 ? { hdp, fair } : null;
  }
  // a line as you bet it: totals as they are, a handicap from your side
  const lineTxt = (L, hdp) => { const v = L.kind === 'spread' && L.side === 'b' ? -hdp : hdp; return (L.kind === 'spread' && v > 0 ? '+' : '') + fmtN(v); };
  // its age: from the click, or from its last live update (the alerts page keeps it fresh)
  const pendingAge = (p) => Date.now() - Math.max(p.ts || 0, p.upd || 0);
  // Odds figure: a short text holding a decimal number ("2,62", "@ 2.62", "Cuota 2,62").
  const ODDS_IN_TEXT = /(?:^|[\s@x:(])(\d{1,3}[.,]\d{1,3})(?=\s|$|\))/g;
  const MONEY_RE = /€|eur|ganancia|importe|total|saldo|balance/i;
  const SKIP_INPUT = /buscar|search|usuario|user|email|correo|contrase|password|login|promo/i;

  // Bookmakers whose slip is read; on any other bookmaker opened from OddsHub
  // only the bet card (overlay) is shown.
  const bookieKey = Object.keys(BOOKIES).find((k) => BOOKIES[k].host.test(location.hostname)) || null;
  const bookie = bookieKey ? BOOKIES[bookieKey] : { name: '', integer: false, decimal: ',' };
  const baseDomain = (h) => String(h || '').toLowerCase().split('.').slice(-2).join('.');
  // The OddsHub link is for this site (apuestas.retabet.es -> madrid.retabet.es counts).
  const forThisSite = (p) => !!p && ((bookieKey && p.bookie === bookieKey) ||
    (p.host && baseDomain(p.host) === baseDomain(location.hostname)));

  // Several casas open for a bet: each keeps its own (`bet:<casa>`, written by background.js
  // from the last one opened, `pendingBet`), so its card stays when you open another.
  const slotOf = (key, host) => (key && key !== 'kambi' ? key : baseDomain(host).split('.')[0]);
  const SLOT = slotOf(bookieKey, location.hostname), slotKey = (k) => k + ':' + SLOT;
  const isMine = (p) => !!p && slotOf(p.bookie, p.host) === SLOT;
  let lastBet = null, ownBet = null;     // the last one opened, anywhere; this casa's
  function chooseBet(last, own) {
    const p = isMine(last) && !(own && own.ts > last.ts) ? last : own;
    return p && (pendingAge(p) <= PENDING_MAX_AGE || !forThisSite(last)) ? p : last;
  }

  let cfg = null;
  let pending = null;
  let lastSent = '';

  function visible(el) {
    return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  }

  // Bet slip = a stake input plus a nearby odds figure. The expected price
  // from OddsHub picks the right figure (the market list around it shows many).
  function findSlipOdds(expected) {
    const lo = expected ? expected / 1.6 : 1.01;
    const hi = expected ? expected * 1.6 : 1000;
    let best = null;
    for (const input of document.querySelectorAll('input')) {
      if (!/^(text|number|tel|)$/i.test(input.type) || !visible(input)) continue;
      const tag = [input.placeholder, input.name, input.id, input.getAttribute('aria-label')].join(' ');
      if (SKIP_INPUT.test(tag)) continue;
      let el = input.parentElement;
      for (let level = 0; el && el !== document.body && level < 8; level++, el = el.parentElement) {
        const found = [];
        const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        let n;
        while ((n = w.nextNode())) {
          const t = n.nodeValue;
          if (t.length > 24 || MONEY_RE.test(t) || !n.parentElement || !visible(n.parentElement)) continue;
          for (const m of t.matchAll(ODDS_IN_TEXT)) {
            const v = parseNum(m[1]);
            if (v > 1 && v >= lo && v <= hi) found.push({ v, two: /[.,]\d{2}$/.test(m[1]) });
          }
        }
        if (!found.length) continue;
        // Odds come with two decimals; "2.5" is more likely a line (Más de 2.5).
        const pool = found.some((f) => f.two) ? found.filter((f) => f.two).map((f) => f.v) : found.map((f) => f.v);
        const v = expected
          ? pool.reduce((a, b) => (Math.abs(b - expected) < Math.abs(a - expected) ? b : a))
          : pool[0];
        if (!best || level < best.level) best = { odds: v, level };
        break;
      }
    }
    return best && best.odds;
  }

  // The stake typed in the slip: what is really bet, which may not be the
  // amount copied. Only when the slip has one stake field with a figure in it
  // (two picks in the slip, or none: unknown).
  const STAKE_TAG = /importe|cantidad|apuesta|stake|amount|monto/i;
  const tagOf = (i) => [i.placeholder, i.name, i.id, i.getAttribute('aria-label'), i.className].join(' ');
  function slipStake() {
    if (!bookie.slipWidget) return null;
    const inputs = new Set();
    for (const b of document.querySelectorAll(bookie.slipWidget)) {
      if (b.matches('input')) inputs.add(b);
      else b.querySelectorAll('input').forEach((i) => inputs.add(i));
    }
    let c = [...inputs].filter((i) => /^(text|number|tel|)$/i.test(i.type) && visible(i) && !SKIP_INPUT.test(tagOf(i)));
    const tagged = c.filter((i) => STAKE_TAG.test(tagOf(i)));
    if (tagged.length) c = tagged;
    const filled = c.map((i) => parseNum(String(i.value).replace(/[^\d.,]/g, ''))).filter((v) => v > 0);
    return filled.length === 1 ? Math.round(filled[0] * 100) / 100 : null;
  }
  let lastStake;            // last typed stake sent for this reading

  // What the extension sees here, for the popup's diagnostics.
  let lastStatus = '';
  let lastState = null; // { state, detail } of the slip reader, shown on the card
  function status(state, detail) {
    lastState = { state, detail };
    if (state !== 'leida') slipOdds = null; // the slip no longer gives this bet's odds
    const s = JSON.stringify({ state, detail });
    if (s === lastStatus) return;
    lastStatus = s;
    chrome.storage.local.set({ bookieStatus: { state, detail, host: location.host, path: location.pathname, frame: window !== window.top, ts: Date.now() } });
  }

  // Short description of the page's inputs and odds-like figures near the
  // expected price, so a failure can be diagnosed without devtools.
  function survey(expected) {
    const inputs = [...document.querySelectorAll('input')].filter(visible).slice(0, 8).map((i) =>
      [i.type, i.placeholder, i.name, i.id, i.className].filter(Boolean).join(' / ').slice(0, 90));
    const odds = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode()) && odds.length < 8) {
      const t = n.nodeValue.trim();
      if (!t || t.length > 24 || !n.parentElement || !visible(n.parentElement)) continue;
      for (const m of t.matchAll(ODDS_IN_TEXT)) {
        const v = parseNum(m[1]);
        if (expected && Math.abs(v - expected) / expected < 0.4) {
          const p = n.parentElement;
          odds.push(t + '  <' + p.tagName.toLowerCase() + ' class="' + String(p.className).slice(0, 60) + '">');
          break;
        }
      }
    }
    return { inputs, odds };
  }

  // ---- Leftovers: what was already in the slip when the link was opened.
  // Collected during the first seconds the slip is visible after a new link
  // (shared across page loads through storage), then ignored. A leftover
  // that is removed from the slip stops being one, so re-adding it counts.
  const BASELINE_MS = 2500;
  let base = null; // { pendingTs, ids: Set, start, loaded, missing: Map }

  function ensureBase() {
    if (base && base.pendingTs === pending.ts) return base.loaded;
    const pts = pending.ts;
    base = { pendingTs: pts, ids: new Set(), start: null, loaded: false, missing: new Map(), created: Date.now() };
    chrome.storage.local.get(slotKey('slipBaseline'), (o) => {
      if (!base || base.pendingTs !== pts) return;
      const sb = o[slotKey('slipBaseline')];
      if (sb && sb.pendingTs === pts) {
        sb.ids.forEach((i) => base.ids.add(i));
        base.start = sb.start;
      }
      base.loaded = true;
    });
    return false;
  }

  function saveBase() {
    chrome.storage.local.set({ [slotKey('slipBaseline')]: { pendingTs: base.pendingTs, start: base.start, ids: [...base.ids] } });
  }

  // Returns true while still collecting (nothing is copied meanwhile).
  function updateBase(sels) {
    if (base.start == null) {
      if (!sels.length) {
        // Empty slip: nothing to collect. Once it stays empty on two looks
        // (its box is on the page, or 2 s have passed since the link's page
        // opened), nothing was left in it: what is added from now on is this
        // link's bet, read at once (not after the 2.5 s look). Any casa.
        const box = (bookie.slipShell && document.querySelector(bookie.slipShell)) || document.querySelector(bookie.slipWidget);
        if (box || Date.now() - base.created >= 2000) {
          if (!base.emptySince) base.emptySince = Date.now();
          if (Date.now() - base.emptySince >= 600) {
            base.start = Date.now() - BASELINE_MS - 1;
            saveBase();
            return false;
          }
        }
        return true;
      }
      // Bets in the slip at the first look: they may be leftovers.
      base.start = Date.now();
      saveBase();
    }
    const present = new Set(sels.map((s) => s.id));
    if (Date.now() - base.start <= BASELINE_MS) {
      const before = base.ids.size;
      present.forEach((i) => base.ids.add(i));
      if (base.ids.size !== before) saveBase();
      return true;
    }
    // Removed from the slip (missing twice in a row): no longer a leftover.
    let changed = false;
    for (const i of [...base.ids]) {
      if (present.has(i)) { base.missing.delete(i); continue; }
      const n = (base.missing.get(i) || 0) + 1;
      base.missing.set(i, n);
      if (n >= 2) { base.ids.delete(i); base.missing.delete(i); changed = true; }
    }
    if (changed) saveBase();
    return false;
  }

  // A bet placed at several casas: what is already on it (its receipt read, or its Track saved, in
  // the last 6 hours; split.js) comes off the stake here. Not this very bet, once placed.
  let splitParts = [];
  const bookName = () => bookie.name || (pending && pending.bookName) || SITE;
  function placedElsewhere(p) {
    const uv = p.rule && p.rule.unit > 0 ? p.rule.unit : plan.unitValue > 0 ? plan.unitValue : cfg.unitValue;
    const parts = SPLIT.of(splitParts, p).filter((x) => !(x.pendingTs === p.ts && x.book === bookName()));
    return { parts, units: parts.reduce((a, x) => a + (x.euros > 0 && uv > 0 ? x.euros / uv : x.units || 0), 0) };
  }
  // «No la metí»: what was noted of this bet elsewhere is forgotten (the storage listener redraws the card)
  const forgetSplit = (p) => { const l = placedElsewhere(p).parts; chrome.runtime.sendMessage({ type: 'splitForget', ids: l.map((x) => x.id), ts: [...l, ...typedElsewhere(p)].map((x) => x.pendingTs) }).catch(() => {}); };
  // the stake typed for this bet in another casa's slip whose receipt wasn't seen: asked, never counted by itself
  let slipTyped = [];
  const typedElsewhere = (p) => SPLIT.of(slipTyped, p).filter((x) => x.book !== bookName() && Date.now() - x.ts < 2 * 3600e3 && !splitParts.some((q) => q.pendingTs === x.pendingTs && q.book === x.book));
  // an alert's card: the other bets on this match, only to know (nothing comes off the stake)
  const otherBets = (p) => (!p.rule ? [] : splitParts.filter((x) => x.placed && x.pendingTs !== p.ts && Date.now() - x.ts < 6 * 3600e3 && SPLIT.sameMatch(x, p) && !SPLIT.sameBet(x, p)));
  const curName = () => (plan.unitValue > 0 ? plan.currency || '€' : cfg.currency);
  // "12" for whole euros, else "12,3" / "12.3" (the casa's decimal separator).
  const eurosText = (e) => Number.isInteger(e) ? String(e) : e.toFixed(1).replace('.', bookie.decimal || ',');
  // A bet opened from the alerts' pages («Buscar en OddsHub», «📡 Alertas») carries their stake
  // rule (pending.rule: the line alerts' one, as on that page): Kelly over 100 u capped by EV
  // tiers, whole euros. From OddsHub, nothing changes: its plan below.
  // (from OddsHub, odds over 3 ask for more; an alert goes by its own rule)
  const evMinOf = (p, odds) => (p && p.rule ? p.rule.minEv : odds > 3 + 1e-9 ? Math.max(cfg.evMin || 0, cfg.evMinHigh || 0) : cfg.evMin);
  // [the least odds to bet at, its EV %, and the same over 3 when it isn't that one]
  function minOddsOf(p) {
    const fair = fairFor(p), at = (ev) => fair * (1 + (ev > 0 ? ev / 100 : 0)), lo = evMinOf(p, 0), hi = evMinOf(p, 99);
    if (hi === lo || at(hi) <= 3) return [at(lo), lo];
    return at(lo) > 3 ? [at(hi), hi] : [at(lo), lo, at(hi), hi];
  }
  // where the bet came from, as the card says it: an alert's page, or OddsHub
  const fromName = (p) => (p && p.rule ? 'Alerta' : 'OddsHub');
  function alertStake(odds, R, at) {
    const cl = at || lineNow();
    const fair = at ? at.fair : fairFor(pending);
    const push = cl && cl.push != null ? cl.push : cl && cl.hdp !== (pending.line && pending.line.hdp) ? 0 : (R.push || 0);
    const win = (1 - push) / fair, lose = Math.max(0, 1 - push - win);
    const ev = win * odds + push - 1, b = odds - 1;
    const kel = b > 0 && win + lose > 0 ? Math.max(0, (win * b - lose) / (b * (win + lose))) : 0;
    let capU = R.tiers[0][1];
    for (const [at, u] of R.tiers) if (ev * 100 >= at) capU = u;
    const uv = R.unit > 0 ? R.unit : plan.unitValue > 0 ? plan.unitValue : cfg.unitValue;
    const k = (R.bank > 0 ? R.bank : 100 * uv) * R.kelly * kel;
    let euros = ev * 100 >= R.minEv - 1e-9 && uv > 0 ? Math.round(Math.min(k, capU * uv)) : 0;
    let units = euros > 0 ? euros / uv : 0;
    const done = pending.bet || pending.live ? placedElsewhere(pending) : { units: 0, parts: [] };
    const full = parseFloat(units.toFixed(2));
    const rest = Math.max(0, units - done.units);
    const covered = done.units > 0 && full > 0 && rest < 0.005;
    if (covered && placedFor !== pending.ts) units = 0;      // all of it is in: nothing more to put («No la metí» undoes it)
    else if (done.units > 0 && !covered) { units = rest; euros = Math.max(1, Math.round(rest * uv)); }
    units = parseFloat(units.toFixed(2));
    if (!(units > 0)) euros = null;
    return { ev, units, euros, copyText: euros == null ? null : eurosText(euros), belowMin: ev > 0 && ev * 100 < R.minEv - 1e-9,
      done, covered, full, rule: true };
  }
  function computeStake(odds) {
    if (pending && pending.rule && pending.rule.tiers) return alertStake(odds, pending.rule);
    const ev = odds / fairFor(pending) - 1;
    const evCap = cfg.evCap > 0 ? cfg.evCap / 100 : Infinity;
    const kellyUnits = (plan.bankroll * plan.kelly) / 100;
    const evMin = Math.max(0, evMinOf(pending, odds) || 0) / 100;
    // Below the minimum EV there is no bet (0 units: nothing is copied).
    let units = ev > 0 && ev >= evMin - 1e-9 ? (kellyUnits * Math.min(ev, evCap)) / (odds - 1) : 0;
    units = Math.min(units, plan.maxUnits);
    // What was put on it at another casa comes off. All of it is in: nothing more to
    // put, and the card says so (it didn't go in after all: «No la metí»).
    const done = pending.bet || pending.live ? placedElsewhere(pending) : { units: 0, parts: [] };
    const full = parseFloat(units.toFixed(2));
    const rest = Math.max(0, units - done.units);
    const covered = done.units > 0 && full > 0 && rest < 0.005;
    if (covered && placedFor !== pending.ts) units = 0;
    else if (done.units > 0 && !covered) units = rest;
    units = parseFloat(units.toFixed(2));
    // Unit value: OddsHub's "1 unit is worth", else the popup's (fallback).
    const uv = plan.unitValue > 0 ? plan.unitValue : cfg.unitValue;
    let euros = null;
    if (units > 0 && uv > 0) {
      const raw = units * uv;
      // Whole euros: always where the field takes no decimals (Retabet), and
      // with "Importes en euros enteros" from 5 € (below, a euro is too much
      // of the stake: one decimal). Never above the cap, never 0.
      euros = bookie.integer || (cfg.roundEuros && raw >= 5)
        ? Math.max(1, Math.min(Math.round(raw), Math.floor(plan.maxUnits * uv + 1e-9)))
        : Math.min(Math.round(raw * 10) / 10, Math.floor(plan.maxUnits * uv * 10 + 1e-9) / 10); // one decimal
    }
    // Text to paste in the stake field.
    const copyText = euros == null ? null : eurosText(euros);
    return { ev, units, euros, copyText, belowMin: ev > 0 && ev < evMin - 1e-9, done, covered, full };
  }

  // ---------- cash balance shown by the bookmaker ----------
  // Read-only: the balance the site itself displays. Saved for "Casas y saldos"
  // only when "Leer" is pressed in the open-bets box (see saveRead).
  const DOMAIN_NAMES = {
    'retabet.es': 'Retabet ES', 'pokerstars.es': 'PokerStars ES', 'betfair.es': 'Betfair ES', 'luckia.es': 'Luckia ES',
    'winamax.es': 'Winamax ES', '888sport.es': '888Sport ES', 'betsson.es': 'Betsson', 'codere.es': 'Codere ES',
    'leovegas.es': 'LeoVegas ES', 'paf.es': 'PAF ES', 'speedybet.es': 'Speedybet ES', 'daznbet.es': 'DAZN Bet ES',
    'sportium.es': 'Sportium ES',
  };
  const MONEY_FIG = /(\d{1,3}(?:[.\s]\d{3})*(?:[.,]\d{1,2})|\d+(?:[.,]\d{1,2})?)\s*€|€\s*(\d{1,3}(?:[.\s]\d{3})*(?:[.,]\d{1,2})|\d+(?:[.,]\d{1,2})?)/;
  function parseMoney(t) {
    let s = String(t).replace(/[^\d.,]/g, '');
    if (/,\d{1,2}$/.test(s)) s = s.replace(/\./g, '').replace(',', '.');   // 1.234,56
    else s = s.replace(/,/g, '');                                           // 1,234.56 / 1234.56
    const v = parseFloat(s);
    return isFinite(v) ? v : null;
  }
  // Where each known bookmaker shows the cash balance (real markup):
  //   Retabet:    <li class="jbalance ..." data-ak="headerRefreshSaldo"><span class="jbal">79,56 €</span>
  //   Betfair:    <tr rel="main-wallet"><td class="ssc-wla" rel="main">€106,73</td>   (not the bonus row)
  //   Luckia:     <li id="walletLi_id" ...>77,64 €</li>
  //   PokerStars: <div class="your-bonus"><p>Balance</p><div class="js-balance">6,53 €</div></div>
  const BALANCE_SEL = {
    retabet: ['.jbalance .jbal', '[data-ak="headerRefreshSaldo"] .jbal'],
    betfair: ['tr[rel="main-wallet"] td[rel="main"]', 'td.ssc-wla[rel="main"]'],
    luckia: ['#walletLi_id'],
    // Not the toolbar "Balance" (Header_Saldo): it does not match the sports cash.
    pokerstars: ['.your-bonus .js-balance', '.js-balance'],
    // <span class="Balance__balance--20B cms-balance cms-balance-casino_gaming_balance">28,72 €</span>
    // <a id="leftPanelaCcashierButton">…<span class="balance-value" data-testid="uc-current-balance-deposit-button">28,72 €</span>
    sport888: ['[data-testid="uc-current-balance-deposit-button"]', '#leftPanelaCcashierButton .balance-value'],
    sportium: ['.site-header__actions--authorized:not(.hidden) .cms-balance-casino_gaming_balance'],
  };
  // Bookmakers without slip reading, by domain.
  const BALANCE_SEL_DOMAIN = {
    // <div id="money-block"><div class="value">113,44 €</div> (not #freebet-block)
    'winamax.es': ['#money-block .value'],
    // <button data-name="profile-tray-button"><div class="…">60,62 €</div>…
    'paf.es': ['button[data-name="profile-tray-button"] > div:first-child'],
    // Speedybet, the same Kambi page: <button data-name="profile-tray-button"><div class="…">5,65 €</div>…
    'speedybet.es': ['button[data-name="profile-tray-button"] > div:first-child'],
    // <a data-testid="balance-button" data-value="38.2">…<span>38,20 €</span></a>
    'leovegas.es': ['a[data-testid="balance-button"]'],
  };
  const balanceSel = () => BALANCE_SEL[bookieKey] || BALANCE_SEL_DOMAIN[baseDomain(location.hostname)];
  function knownBalance() {
    for (const sel of balanceSel() || []) {
      const el = document.querySelector(sel);
      const v = el && /\d/.test(el.textContent) ? parseMoney(el.textContent) : null;
      if (v != null) return v;
    }
    return null;
  }
  // Any other bookmaker: a short "Saldo"/"Balance" label with a euro figure next to it.
  function genericBalance() {
    const labelRe = /^\s*(mi\s+)?(saldo|balance)(\s+(disponible|real|total))?\s*:?\s*/i;
    const bad = /bono|bonus|freebet|gratis|promo|retirable/i;
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      const t = n.nodeValue;
      if (t.length > 40 || !labelRe.test(t) || bad.test(t) || !n.parentElement || !visible(n.parentElement)) continue;
      let el = n.parentElement;
      for (let i = 0; el && i < 3; i++, el = el.parentElement) {
        const txt = el.textContent;
        if (txt.length > 80 || bad.test(txt)) break;
        const m = txt.match(MONEY_FIG);
        if (m) return parseMoney(m[1] || m[2]);
      }
    }
    return null;
  }
  // ---------- stake pending at the bookmaker (its "my bets" page) ----------
  // Read-only: the sum of what was staked on the bets still open, from each
  // bookmaker's own list (real markup). Returns { eur, n, partial } or null
  // when the open-bets list is not on screen. partial: the bookmaker says
  // there are more open bets than the ones loaded.
  const textOf = (el) => (el ? el.textContent.replace(/\s+/g, ' ').trim() : '');
  // Value next to a label inside a card: ("Cantidad apostada" -> "15,00 €").
  function labelled(card, labelRe, rowSel, valueSel) {
    for (const row of card.querySelectorAll(rowSel)) {
      const kids = [...row.children];
      if (!kids.length || !labelRe.test(textOf(kids[0]))) continue;
      const v = valueSel ? row.querySelector(valueSel) : kids[kids.length - 1];
      const m = v ? parseMoney(textOf(v)) : null;
      if (m != null) return m;
    }
    return null;
  }
  // Each reader returns { items: [{ id, eur, open }], more, hint } or null when
  // the open-bets list is not on screen. Lists that load as you scroll
  // (Betfair, Retabet) or come in pages (Winamax) are added up by bet id
  // across the visit (see readPending); the others are read whole.
  const PENDING_READERS = {
    // Betfair: Mis apuestas → Abiertas (/apuestas/mis-apuestas/abiertas/...), loads on scroll.
    'betfair.es': () => {
      const view = document.querySelector('[data-testid="my-bets-view"]');
      if (!view || !/:open$/.test(view.getAttribute('data-urn') || '')) return null;
      const items = [];
      view.querySelectorAll('[data-testid="my-bets-view-item"]').forEach((item, i) => {
        const g = item.querySelector('[data-urn*=":card:bet:group:"]');
        const id = (g && (g.getAttribute('data-urn').match(/group:([^|:]+)/) || [])[1]) || 't' + textOf(item).slice(0, 160);
        const v = labelled(item, /^cantidad apostada$/i, 'dl', 'dd');
        if (v != null) items.push({ id, eur: v, open: true });
      });
      return { items, accumulate: true, hint: 'desliza hasta el final para sumar todas' };
    },
    // Retabet: /area-privada/mis-apuestas, tab "Activas"; bets labelled "Activo"; loads on scroll.
    'retabet.es': () => {
      const list = document.querySelector('#userBetsList');
      const tab = document.querySelector('#userBetsCarousel .jita.active');
      if (!list || !tab || tab.getAttribute('data-t') !== 'Activas') return null;
      const items = [];
      list.querySelectorAll('.userbets.jbet').forEach((bet, i) => {
        const v = labelled(bet, /^importe apostado$/i, '.userbets__footer-item', '.userbets__stake-price');
        if (v != null) items.push({ id: bet.getAttribute('data-id') || 'i' + i, eur: v, open: !!bet.querySelector('.userbets__label--active') });
      });
      return { items, accumulate: true, hint: 'desliza hasta el final para sumar todas' };
    },
    // Luckia: tickets panel; cards with status "PENDIENTE".
    'luckia.es': () => {
      const box = document.querySelector('.c-tickets-betscontainer-content');
      if (!box) return null;
      const items = [];
      box.querySelectorAll('.c-tickets-betscontainer-content-card').forEach((card, i) => {
        const v = parseMoney(textOf(card.querySelector('.c-tickets-betscontainer-content-card__amounts-payin .u-text-20')));
        if (v != null) items.push({ id: card.getAttribute('data-pin') || 'i' + i, eur: v,
          open: !!card.querySelector('.c-tickets-betscontainer-content-card__status--pending') });
      });
      // Any filter other than "all dates" may hide open bets.
      const period = document.querySelector('input[name="Filter.PeriodType"]:checked');
      const status = document.querySelector('input[name="Filter.WinningStatus"]:checked');
      return { items, accumulate: true, hint: 'si tienes más, desliza hasta el final',
        more: !!(period && period.value !== 'All') || !!(status && status.value !== '4') };
    },
    // PokerStars: "Mis apuestas" side widget, tab "Abiertas"; "Todas(8)" says how many there are.
    'pokerstars.es': () => {
      const tab = document.querySelector('button[data-active-tab="true"]');
      if (!tab || !/^abiertas$/i.test(textOf(tab))) return null;
      const scope = tab.closest('[class*="ticketAsideWrapper"]') || tab.parentElement.parentElement.parentElement || document;
      const items = [];
      scope.querySelectorAll('[data-qa="mybets-card"]').forEach((card, i) => {
        const v = parseMoney(textOf(card.querySelector('[data-qa="mybets-stake"] b')));
        if (v != null) items.push({ id: 'i' + i, eur: v, open: true });
      });
      const total = textOf(scope.querySelector('[data-qa="mybets-dropfilter-toggle"]')).match(/\((\d+)\)/);
      return { items, accumulate: false, more: !!(total && +total[1] > items.length), hint: 'desliza el panel hasta el final' };
    },
    // PAF, LeoVegas, Speedybet (Kambi): "Mis apuestas" / bet history.
    'paf.es': () => kambiPending(),
    'leovegas.es': () => kambiPending(),
    'speedybet.es': () => kambiPending(),
    // Sportium: the list of open bets isn't known yet; only the balance, and only when asked from «Casas y saldos»
    'sportium.es': () => (window === window.top && Date.now() - readReqTs < READ_WINDOW && knownBalance() != null ? { items: [], cashOnly: true } : null),
    '888sport.es': () => pending888(),
    // Winamax: /apuestas-deportivas/history/...; bets "En curso"; several pages.
    'winamax.es': () => {
      if (!/\/history\b/.test(location.pathname)) return null;
      const box = document.querySelector('[data-testid="history-content"]');
      if (!box) return null;
      const items = [];
      box.querySelectorAll('[data-testid^="history-item-"]').forEach((item) => {
        const m = item.getAttribute('data-testid').match(/^history-item-(\d+)$/);
        if (!m) return;
        const v = labelled(item, /^importe$/i, '[data-testid="history-item-betslip-summary"] > div', '.history-summary-row-value');
        if (v != null) items.push({ id: m[1], eur: v, open: /en curso|en directo|pendiente/i.test(textOf(item)) });
      });
      if (!items.length) return null;
      const pageButtons = [...box.querySelectorAll('button')].filter((b) => /^\d+$/.test(textOf(b))).length;
      return { items, accumulate: true, hint: pageButtons > 1 ? 'pasa por todas las páginas para sumarlas' : '' };
    },
  };

  // 888sport: «Mis apuestas» → «Apuestas abiertas» in its slip, at the side of any page. The tab
  // counts the open bets. With none, 0 €; how an open one is written isn't known yet, so then only
  // the balance is taken, and it says so. Asked from «Casas y saldos», it goes to those two tabs.
  const TAB888 = '[data-spectate-product="new-betslip;tabs;my-bets"]', OPEN888 = '[data-test-id="bet-history;tab;open-bets"]';
  let ask888 = 0, press888 = 0, tries888 = 0, none888 = 0;
  function pending888() {
    if (window !== window.top) return null;
    const now = Date.now(), asked = now - readReqTs < READ_WINDOW;
    if (asked && ask888 !== readReqTs) { ask888 = readReqTs; tries888 = 0; press888 = now; }
    const tab = document.querySelector(TAB888), open = document.querySelector(OPEN888);
    const there = !!(tab && tab.matches('.selected') && open && open.matches('.selected'));
    if (!there) {
      none888 = 0;
      if (!asked) return null;
      const go = tab && !tab.matches('.selected') ? tab : open;
      if (go && tries888 < 4 && now - press888 > 1500) { press888 = now; tries888++; go.click(); }
      return tries888 < 4 && now - press888 < 15000 ? null : { items: [], cashOnly: true, note: 'abre «Mis apuestas»' };
    }
    if (knownBalance() == null) return { items: [], cashOnly: true, note: 'entra en tu cuenta o abre su menú' };      // (logged out it also says 0)
    const n = parseInt(textOf(tab.querySelector('.counter')), 10);
    if (n > 0) { none888 = 0; return { items: [], cashOnly: true, note: n + ' en juego: aún no sé leer su importe' }; }
    if (n !== 0 || !document.querySelector('.bet-history__open-bets [data-test-id="bet-history;instruction-card"]')) { none888 = 0; return null; }
    if (!none888) none888 = now;                         // it says 0 while it loads, too
    return now - none888 < 4000 ? null : { items: [], accumulate: false };
  }

  // Kambi (PAF, LeoVegas) "Mis apuestas" (#/bethistory), real markup:
  //   <div class="KambiBC-my-bets-summary__coupon …__item--pending">
  //     … <span class="KambiBC-my-bets-summary__coupon-status--pending">Pendiente</span>
  //     … ID del cupón: <span class="KambiBC-my-bets-summary__value">13398119368</span>
  //     … Apuesta: <span class="KambiBC-my-bets-summary__stake-value">3.50€</span>
  // Open = status "--pending" ("Pendiente", "0 de 3 finalizadas"). The list may
  // come with "Mostrar más": what is seen is added up by coupon id.
  function kambiPending() {
    const coupons = document.querySelectorAll('.KambiBC-my-bets-summary__coupon');
    const onPage = /bethistory/i.test(location.hash + location.pathname) || document.querySelector('.KambiBC-my-bets-summary__coupons-list');
    if (!coupons.length) return onPage ? { items: [], accumulate: false } : kambiGeneric();
    const items = [], seen = new Set();
    coupons.forEach((c, i) => {
      const eur = parseMoney(textOf(c.querySelector('.KambiBC-my-bets-summary__stake-value')));
      if (eur == null || !(eur > 0)) return;
      const ref = textOf(c.querySelector('.KambiBC-my-bets-summary__coupon-ref .KambiBC-my-bets-summary__value'));
      const id = ref || 'k' + i + '|' + textOf(c).slice(0, 120);
      if (seen.has(id)) return; // the same coupon in two lists (side panel + page)
      seen.add(id);
      const open = /--pending\b/.test(c.className) || !!c.querySelector('[class*="coupon-status--pending"]');
      items.push({ id, eur, open });
    });
    const more = [...document.querySelectorAll('button, [role="button"]')].some((b) =>
      /^(mostrar|ver|cargar) m[aá]s$|^(show|load) more$/i.test(textOf(b)) && visible(b));
    // Without "Mostrar más" the whole list is on screen: it replaces what was added up.
    return { items, accumulate: true, complete: !more, hint: more ? 'pulsa «Mostrar más» hasta el final' : '' };
  }

  // Other Kambi-like sites (Speedybet): looks for a my-bets / bet-history
  // block, takes each coupon in it and the money next to a stake label
  // ("Apuesta", "Importe"…). Open = not marked won / lost / void / cashed out.
  const STAKE_LABEL = /^(apuesta|apostado|importe|importe apostado|cantidad apostada|apuesta total|stake|total stake)\s*:?$/i;
  const SETTLED = /\b(ganad[ao]|perdid[ao]|anulad[ao]|devuelt[ao]|cobrad[ao]|reembolsad[ao]|won|lost|void|cashed out)\b/i;
  function kambiGeneric() {
    const root = document.querySelector('[class*="KambiBC-my-bets"], [class*="KambiBC-bethistory"], [class*="KambiBC-bet-history"], [class*="my-bets"], [class*="bethistory"]');
    if (!root) return null;
    let coupons = [...root.querySelectorAll('[class*="coupon"], [class*="Coupon"], li[class*="bet"]')];
    coupons = coupons.filter((c) => !coupons.some((o) => o !== c && o.contains(c))); // outermost only
    const items = [];
    coupons.forEach((c, i) => {
      let eur = null;
      for (const el of c.querySelectorAll('*')) {
        if (el.children.length > 2 || !STAKE_LABEL.test(textOf(el))) continue;
        for (let up = el, k = 0; up && up !== c && k < 3 && eur == null; up = up.parentElement, k++) {
          const m = textOf(up).replace(textOf(el), '').match(MONEY_FIG);
          if (m) eur = parseMoney(m[1] || m[2]);
        }
        if (eur != null) break;
      }
      if (eur != null) items.push({ id: c.getAttribute('data-coupon-id') || c.id || 'k' + i + '|' + textOf(c).slice(0, 120), eur, open: !SETTLED.test(textOf(c)) });
    });
    return { items, accumulate: true, generic: true, hint: 'lectura genérica: compruébala' };
  }

  // Bets seen open during this visit, by id (scrolled-in or on other pages
  // included). One seen settled is dropped; one not seen again for 15 min too.
  const ACC_TTL = 15 * 60 * 1000;
  // Kept in storage too, so pages that reload (Winamax pages, F5) still add up.
  let acc = null; // { id: { eur, ts } }
  let accLoaded = false;
  try {
    chrome.storage.local.get('pendAcc', (o) => {
      const saved = ((o && o.pendAcc) || {})[baseDomain(location.hostname)] || {};
      acc = Object.assign({}, saved, acc || {});
      accLoaded = true;
    });
  } catch (e) { accLoaded = true; }
  function readPending() {
    const domain = baseDomain(location.hostname);
    const reader = PENDING_READERS[domain];
    if (!reader || !document.body) return null;
    let r = null;
    try { r = reader(); } catch (e) { r = null; }
    if (!r) return null;
    const now = Date.now();
    let open;
    if (r.accumulate) {
      acc = r.complete ? {} : (acc || {});
      for (const it of r.items) {
        if (it.open) acc[it.id] = { eur: it.eur, ts: now };
        else delete acc[it.id];
      }
      for (const [id, v] of Object.entries(acc)) if (now - v.ts > ACC_TTL) delete acc[id];
      open = Object.values(acc);
    } else {
      open = r.items.filter((it) => it.open);
    }
    const out = { eur: Math.round(open.reduce((a, b) => a + b.eur, 0) * 100) / 100, n: open.length,
      partial: !!r.more, hint: r.hint || '', generic: !!r.generic, ...(r.cashOnly ? { cashOnly: true } : {}), ...(r.note ? { note: r.note } : {}) };
    // Only the running sum is kept (so pages that reload still add up);
    // nothing goes to Casas y saldos until "Leer" is pressed.
    const key = JSON.stringify(out);
    if (accLoaded && r.accumulate && (key !== lastPend || now - lastPendTs > 5 * 60 * 1000)) {
      lastPend = key; lastPendTs = now;
      chrome.storage.local.get('pendAcc', (o) => {
        const pa = o.pendAcc || {};
        pa[domain] = acc;
        chrome.storage.local.set({ pendAcc: pa });
      });
    }
    return out;
  }
  let lastPend = null, lastPendTs = 0;

  // Small summary on the open-bets page: cash + stake in play = total.
  // When the list lives in an iframe (Luckia), the frame sends its sum to the
  // main page through the background, and the box is drawn there.
  let frameSum = null, frameSumTs = 0, lastFrameMsg = '', lastFrameMsgTs = 0;
  function sendToTop(r) {
    const msg = { ...r, domain: baseDomain(location.hostname) };
    const key = JSON.stringify(msg);
    if (key === lastFrameMsg && Date.now() - lastFrameMsgTs < 2000) return;
    lastFrameMsg = key; lastFrameMsgTs = Date.now();
    try { chrome.runtime.sendMessage({ type: 'pendFrame', r: msg }, () => void chrome.runtime.lastError); } catch (e) { /* extension reloaded */ }
  }
  if (window === window.top) {
    chrome.runtime.onMessage.addListener((msg) => {
      if (!msg || msg.type !== 'pendTop' || !msg.r) return;
      frameSum = msg.r; frameSumTs = Date.now();
      renderSummary(frameSum);
    });
  }
  let sumBox = null, sumHidden = false;
  const bkKey = (n) => String(n).toLowerCase().replace(/\s+/g, ' ').trim().replace(/ es$/, '').replace(/ sportsbook$/, '');
  // Cash shown by the page now (top frame): known element, else a "Saldo" label.
  function currentCash() {
    if (!document.body) return null;
    const generic = !balanceSel();
    const eur = generic ? genericBalance() : knownBalance();
    return eur == null || eur < 0 ? null : { eur, generic };
  }
  // "Leer": what the box shows becomes this casa's Efectivo and En apuestas in
  // Casas y saldos, as if typed there. The only way anything read here is saved.
  function saveRead(r, cash, done) {
    const domain = r.domain || baseDomain(location.hostname);
    const name = DOMAIN_NAMES[domain] || domain;
    chrome.storage.local.get(['balances', 'inBets', 'balancesMeta', 'inBetsMeta'], (o) => {
      const now = Date.now();
      const put = (vals, meta, v) => {
        for (const n of Object.keys(vals)) if (bkKey(n) === bkKey(name)) { delete vals[n]; delete meta[n]; }
        vals[name] = Math.round(v * 100) / 100; meta[name] = now;
      };
      const balances = { ...(o.balances || {}) }, balancesMeta = { ...(o.balancesMeta || {}) };
      const inBets = { ...(o.inBets || {}) }, inBetsMeta = { ...(o.inBetsMeta || {}) };
      if (cash) put(balances, balancesMeta, cash.eur);
      if (!r.cashOnly) put(inBets, inBetsMeta, r.eur);
      chrome.storage.local.set({ balances, balancesMeta, inBets, inBetsMeta, balancesTs: now }, done);
    });
  }
  // Opened from "Leer" in Casas y saldos: save what is read here without
  // pressing anything, each time it settles (2.5 s unchanged), for 10 minutes.
  const READ_WINDOW = 10 * 60 * 1000;
  let readReqTs = 0, autoKey = '', autoKeyTs = 0, autoSavedKey = '';
  if (window === window.top) {
    chrome.storage.local.get('readRequest', (o) => { readReqTs = ((o && o.readRequest) || {})[baseDomain(location.hostname)] || 0; });
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area === 'local' && ch.readRequest) readReqTs = (ch.readRequest.newValue || {})[baseDomain(location.hostname)] || 0;
    });
  }
  function autoSave() {
    if (!sumBox || !sumBox.last || Date.now() - readReqTs > READ_WINDOW) return;
    const k = sumBox.key;
    if (k !== autoKey) { autoKey = k; autoKeyTs = Date.now(); return; }
    if (Date.now() - autoKeyTs < 2500 || k === autoSavedKey) return;
    autoSavedKey = k;
    const cur = sumBox.last;
    if (cur.r.cashOnly && !cur.cash) return;             // nothing read
    saveRead(cur.r, cur.cash, () => {
      // «Leer todas» goes on to the next casa (`part`: open bets are missing here)
      if (cur.cash) chrome.runtime.sendMessage({ type: 'readSaved', part: !!(cur.r.partial || cur.r.note), domain: baseDomain(location.hostname) }, () => void chrome.runtime.lastError);
      if (!sumBox) return;
      sumBox.ok.textContent = '✓ Guardado' + (cur.cash ? '' : ' (sin saldo)');
    });
  }
  // Asked to read but the casa shows its login form: say so (the password
  // manager fills it; the extension never touches passwords).
  let loginSaid = 0;
  function checkLogin() {
    if (window !== window.top || Date.now() - readReqTs > READ_WINDOW || Date.now() - loginSaid < 60000) return;
    const pw = [...document.querySelectorAll('input[type="password"], .site-header__actions--unauthorized:not(.hidden) .site-header__btn-login')].some(visible);
    if (!pw) return;
    loginSaid = Date.now();
    chrome.runtime.sendMessage({ type: 'readLogin', domain: baseDomain(location.hostname) }, () => void chrome.runtime.lastError);
  }
  function renderSummary(r) {
    if (window !== window.top || !r || sumHidden) { if (sumBox) { sumBox.host.remove(); sumBox = null; } return; }
    if (!sumBox || !sumBox.host.isConnected) {
      const host = document.createElement('div');
      const root = host.attachShadow({ mode: 'closed' });
      root.innerHTML = '<style>:host{all:initial}.b{position:fixed;left:16px;bottom:16px;z-index:2147483647;background:#15171c;' +
        'color:#e8e8e8;border:1px solid #2c313a;border-radius:10px;padding:8px 10px 8px 12px;font:13px/1.4 system-ui,sans-serif;' +
        'box-shadow:0 8px 24px rgba(0,0,0,.45);display:flex;gap:10px;align-items:center}.b b{color:#fff;font-size:15px}' +
        '.t{color:#3ec5e0}.p{color:#f5a623;font-size:11px}.h{color:#9aa3ad;font-size:11px}.x{all:unset;cursor:pointer;color:#9aa3ad;padding:0 2px}' +
        '.go{all:unset;cursor:pointer;background:#2563eb;color:#fff;font-weight:600;padding:5px 12px;border-radius:7px}.go:hover{background:#1d4ed8}' +
        '.ok{color:#3ecf8e;font-size:12px}</style>' +
        '<div class="b"><span class="c"></span><button class="go" title="Guardar en Casas y saldos">Leer</button><span class="ok"></span><button class="x" title="Ocultar">×</button></div>';
      root.querySelector('.x').addEventListener('click', () => { sumHidden = true; renderSummary(null); });
      const go = root.querySelector('.go'), ok = root.querySelector('.ok');
      go.addEventListener('click', () => {
        const cur = sumBox && sumBox.last;
        if (!cur) return;
        saveRead(cur.r, cur.cash, () => {
          ok.textContent = '✓ Guardado en Casas y saldos' + (cur.cash ? '' : ' (sin saldo: escríbelo allí)');
          setTimeout(() => { ok.textContent = ''; }, 4000);
        });
      });
      (document.body || document.documentElement).appendChild(host);
      sumBox = { host, c: root.querySelector('.c'), ok, key: '', last: null };
    }
    const cash = currentCash();
    sumBox.last = { r, cash };
    const m = (v) => v.toFixed(2).replace('.', ',') + ' €';
    const key = JSON.stringify([r, cash]);
    if (key === sumBox.key) return;
    sumBox.key = key;
    if (r.cashOnly) { sumBox.c.innerHTML = (cash ? 'Saldo <b>' + m(cash.eur) + '</b>' : '<span class="h">saldo no encontrado</span>') + (r.note ? ' <span class="p">' + r.note + '</span>' : ''); return; }
    let html = 'En juego <b>' + m(r.eur) + '</b> (' + r.n + ')';
    html += cash ? ' · Saldo <b>' + m(cash.eur) + '</b>' + (cash.generic ? '<span class="h"> (compruébalo)</span>' : '') + ' · Total <b class="t">' + m(cash.eur + r.eur) + '</b>'
      : ' · <span class="h">saldo no encontrado</span>';
    if (r.partial) html += ' <span class="p">parcial: carga todas las apuestas</span>';
    else if (r.hint) html += ' <span class="h">' + r.hint + '</span>';
    sumBox.c.innerHTML = html;
  }

  // You went to the next casa before this one's receipt came out: it is read all the same
  // (only the receipt of this casa's own bet; nothing else is done in a page you aren't looking at).
  function receiptBehind() {
    if (!bookie.receipt || !cfg.bookieCopy || !isMine(pending) || pending.bookie !== bookieKey || pendingAge(pending) > PENDING_MAX_AGE) return;
    const rc = bookie.receipt(pending);
    if (rc) { slipBack = 0; placedReading(rc); }
  }
  function tick() {
    if (!cfg || !cfg.enabled) return;
    // (asked to read its balance, behind too)
    if (cfg.autoCash !== false && (!document.hidden || Date.now() - readReqTs < READ_WINDOW)) {
      const r = readPending();
      if (window === window.top) { renderSummary(r || (Date.now() - frameSumTs < 4000 ? frameSum : null)); autoSave(); checkLogin(); }
      else if (r) sendToTop(r);
    }
    if (document.hidden) { receiptBehind(); return; }
    if (bookieKey === 'pokerstars') findCardsMarket();
    renderOverlay();
    if (!bookieKey) {
      // Bookmaker without a known slip: let the card try the generic search.
      if (window === window.top && overlayWanted()) {
        const g = findSlipOdds(pending.price);
        if (g !== slipOdds) { slipOdds = g; renderOverlay(); }
      }
      return;
    }
    if (!cfg.bookieCopy) return;
    if (!pending || pending.bookie !== bookieKey || pendingAge(pending) > PENDING_MAX_AGE) {
      status('sin-enlace', pending ? 'enlace de hace más de 30 min o de otra casa' : 'no se ha pulsado ningún enlace de ' + bookie.name + ' en OddsHub');
      return;
    }
    const rc = bookie.receipt ? bookie.receipt(pending) : null;
    if (rc) { slipBack = 0; placedReading(rc); return; }
    // said by hand: the slip still there with it is that bet, not one more to put
    if (!pending.rule && puts && puts.ts === pending.ts && puts.st === 'manual') { placedFor = pending.ts; return; }
    placedFor = null;
    let odds = null;
    let known = { none: true };
    if (bookie.selections) {
      if (!ensureBase()) return;
      const sels = bookie.selections();
      if (updateBase(sels)) {
        status('esperando', 'mirando qué había ya en el boleto');
        return;
      }
      known = pickSelection(pending, sels, base.ids);
      // (PokerStars' cards: the match's own search box, beside other odds, is not a slip)
      if (known.none && (bookie.noGeneric || cardsTarget(pending) || document.querySelector(bookie.slipWidget))) known = { empty: true };
    }
    // the bet in the slip again after its receipt, for a while: the next receipt is another bet
    if (puts && puts.ts === pending.ts && puts.st === 'receipt' && (known.odds || known.leftover)) {
      if (!slipBack) slipBack = Date.now();
      else if (Date.now() - slipBack > 1500) savePuts({ ...puts, st: 'closed' });
    }
    // the slip emptied, with the live card: back to the best line of the page
    if (known.empty && pending.live && slipOdds) { slipOdds = null; slipLine = null; lastSent = ''; if (ov) ov.fairKey = null; renderOverlay(); }
    if (!known.odds && slipLine) { slipLine = null; if (ov) ov.fairKey = null; }     // no selection read: no line either
    if (known.odds) {
      odds = known.odds;
    } else if (known.leftover) {
      status('previa', 'ya estaba en el boleto antes de abrir el enlace: quítala y añádela de nuevo para copiar (' + known.leftover + ')');
      return;
    } else if (known.empty) {
      status('buscando', 'boleto vacío');
      return;
    } else if (known.mismatch) {
      status('otro-evento', 'el boleto no tiene la apuesta del enlace: ' + known.mismatch);
      return;
    } else if (known.suspended) {
      status('suspendida', 'selección suspendida en el boleto: ' + known.suspended);
      return;
    } else if (!bookie.noGeneric) {
      odds = findSlipOdds(pending.price); // unknown layout: generic search
    }
    if (!odds) {
      if (window === window.top || document.querySelector('input')) status('buscando', survey(pending.price));
      return;
    }
    const ln = lineIn(known.text, pending) || lineByOdds(known);
    if (ln) seenLine = { ts: pending.ts, hdp: ln.hdp };
    const was = slipLine;
    slipLine = ln ? { ts: pending.ts, ...ln, push: pushAt(ln.hdp), id: known.id } : null;
    if (JSON.stringify(was) !== JSON.stringify(slipLine) && ov) ov.fairKey = null;     // the card's fair and EV again
    status('leida', 'cuota ' + odds + (ln && ln.hdp !== pending.line.hdp ? ' · línea ' + lineTxt(pending.line, ln.hdp) : '') + (known.event ? ' (' + known.event + ')' : ''));
    slipOdds = odds;
    renderOverlay();
    const s = computeStake(odds);
    const key = odds + '|' + s.units + '|' + s.euros + '|' + pending.ts;
    if (key !== lastSent) {
      lastSent = key;
      lastStake = undefined;               // the new reading carries no typed stake yet
      chrome.runtime.sendMessage({
        type: 'bookieReading',
        reading: {
          bookie: bookieKey, name: bookie.name, odds, fair: pending.fair,
          ev: s.ev, units: s.units, euros: s.euros, copyText: s.copyText, covered: s.covered,
          currency: plan.unitValue > 0 ? plan.currency || '€' : cfg.currency,
          match: pending.match || '', bet: pending.bet || '', fromAlert: !!pending.rule, akey: (pending.alert && pending.alert.key) || '', readsReceipt: !!bookie.receipt, group: pending.group || null,
          ts: Date.now(), pendingTs: pending.ts,
          // the line in the slip when the casa has moved it (OddsHub's terms), for «📡 Alertas»
          slipHdp: slipLine && slipLine.ts === pending.ts ? slipLine.hdp : null,
        },
      });
    }
    // What you typed in the slip goes to OddsHub instead of the amount copied.
    const typed = slipStake();
    if (typed > 0) typedHere = { ts: pending.ts, at: Date.now(), odds, euros: typed };
    if (typed !== lastStake) {
      lastStake = typed;
      chrome.runtime.sendMessage({ type: 'bookieStake', pendingTs: pending.ts, euros: typed });
      if (typed > 0 && (pending.bet || pending.live)) chrome.runtime.sendMessage({ type: 'slipTyped', slip: { id: pending.ts + '#1', ts: Date.now(), pendingTs: pending.ts, group: pending.group || null, match: pending.match || '', bet: pending.bet || '',
        live: liveOf(pending), ev: pending.bookie === 'kambi' ? pending.eventId || null : null, moved: slipLine && pending.line && Math.abs(slipLine.hdp - pending.line.hdp) > 1e-9 ? slipLine.hdp : null, fair: pending.fair, book: bookName(), odds, euros: typed, units: null, placed: true, alert: !!pending.rule, akey: (pending.alert && pending.alert.key) || '', saved: false } });
      showOwnStake(typed, s);
    }
  }
  // The bet is placed: its receipt's odds and stake go to OddsHub.
  let placedFor = null;     // pending.ts of a bet whose receipt was read
  // Which of the bets placed from this link a receipt is (kept: the page may be loaded again
  // with it still there): the same one until the slip had the bet again. By hand («La he
  // metido»), a receipt read after it is that same bet, with its real numbers.
  let puts;                 // undefined: not loaded; null | { ts, n, st: receipt | manual | closed }
  let slipBack = 0, seenLine = null;
  const savePuts = (x) => { puts = x; chrome.storage.local.set({ [slotKey('puts')]: x }); };
  function putNo(manual) {
    const p = puts && puts.ts === pending.ts ? puts : { ts: pending.ts, n: 0, st: 'closed' };
    const n = manual || p.st === 'closed' ? p.n + 1 : p.n, st = manual ? 'manual' : 'receipt';
    if (p.n !== n || p.st !== st) savePuts({ ts: p.ts, n, st });
    return p.ts + '#' + n;
  }
  const liveOf = (p) => (p.live && p.live.id ? { id: p.live.id, market: p.live.market, side: p.live.side } : null);
  // fix: the numbers of the one said by hand before, corrected (not another bet)
  function placedReading(rc, manual, fix) {
    if (puts === undefined) return;
    const betId = fix ? puts.ts + '#' + puts.n : putNo(manual);
    const inPick = rc.pick ? lineIn(rc.pick, pending) : null;
    const hdp = rc.hdp != null ? rc.hdp : inPick ? inPick.hdp : seenLine && seenLine.ts === pending.ts ? seenLine.hdp
      : live && live.pick != null ? live.pick : pending.live ? pending.live.hdp : null;
    placedFor = pending.ts;
    status('leida', 'apuesta hecha: cuota ' + rc.odds + ', ' + rc.euros + ' €');
    slipOdds = rc.odds;
    renderOverlay();
    const s = computeStake(rc.odds);
    const key = 'placed|' + rc.odds + '|' + rc.euros + '|' + betId;
    if (key !== lastSent) {
      lastSent = key;
      lastStake = rc.euros;
      chrome.runtime.sendMessage({
        type: 'bookieReading',
        reading: {
          bookie: bookieKey, name: bookie.name || pending.bookName || SITE, odds: rc.odds, fair: pending.fair,
          ev: s.ev, units: s.units, euros: s.euros, copyText: s.copyText, betEuros: rc.euros, placed: true,
          currency: plan.unitValue > 0 ? plan.currency || '€' : cfg.currency,
          match: pending.match || '', bet: pending.bet || '',
          ts: Date.now(), pendingTs: pending.ts, pick: rc.pick || '',
          group: pending.group || null, part: { id: betId, ts: Date.now(), pendingTs: pending.ts, group: pending.group || null, match: pending.match || '', bet: pending.bet || '', live: liveOf(pending), ev: pending.bookie === 'kambi' ? pending.eventId || null : null, fair: pending.fair, book: bookName(),
            moved: hdp != null && pending.line && Math.abs(hdp - pending.line.hdp) > 1e-9 ? hdp : null, odds: rc.odds, euros: rc.euros, units: s.units, placed: true, alert: !!pending.rule, akey: (pending.alert && pending.alert.key) || '', saved: false },
          slipHdp: hdp, live: pending.live || null, book: pending.bookName || '', betId, alert: pending.alert || null, fromAlert: !!pending.rule,
        },
      });
    }
    showOwnStake(rc.euros, s, true);
  }
  // «La he metido»: for the casas whose receipt isn't read (or when it wasn't): the line, the
  // odds and the stake, as in the slip, to correct them before saving
  function drawPut() {
    // (OddsHub's bet: only odds and stake, and they go to its Track; an alert's, to the tracker)
    const box = ov.el.put, p = pending, oh = !p.rule && !!p.bet, on = (oh || !!(p.alert && p.live)) && puts !== undefined;
    const mine = on && puts && puts.ts === p.ts && puts.st !== 'closed' ? puts : null;
    const e = mine && betLog.find((x) => x.id === mine.ts + '#' + mine.n);
    const key = !on ? '' : ov.putOpen === p.ts ? 'form' : mine && oh ? 'oh|' + mine.st : mine ? 'in|' + (e ? e.state + '|' + (e.err || '') + '|' + (e.tipster || '') : '') : 'btn';
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.textContent = '';
    if (!key) return;
    const btn = (t, f, c) => { const b = document.createElement('button'); b.textContent = t; if (c) b.className = c; b.addEventListener('click', f); return b; };
    const open = () => { ov.putOpen = p.ts; drawPut(); };
    if (key === 'btn') { box.append(btn('La he metido', open)); return; }
    if (key.startsWith('oh|')) { if (mine.st === 'manual') box.append(btn('Corregir', open, 'lnk')); return; }
    if (key !== 'form') {
      const d = document.createElement('div');
      d.className = 'sv' + (e && e.state === 'ok' ? ' ok' : '');
      d.textContent = !e ? 'Guardando en el tracker…' : e.state === 'ok' ? '✓ En el tracker' + (e.tipster ? ' (' + e.tipster + ')' : ', sin tipster') : e.state === 'bad' ? 'No guardada en el tracker: ' + e.err
        : e.state === 'wait' ? 'Sin guardar aún en el tracker' + (e.err ? ': ' + e.err : '…') : 'Quitada del tracker';
      box.append(d);
      if (mine.st === 'manual') box.append(btn('He metido otra', open, 'lnk'));
      return;
    }
    const away = !oh && /spread/i.test(p.live.market) && p.live.side === 'b', cl = lineNow(), s = slipStake() || (typedHere && typedHere.ts === p.ts ? typedHere.euros : null);
    const h = oh ? null : cl ? cl.hdp : seenLine && seenLine.ts === p.ts ? seenLine.hdp : p.live.hdp, o = parseNum(ov.el.input.value), c = o > 1 ? computeStake(o) : null;
    const f = document.createElement('form'), inp = {};
    for (const [k, t, v] of [...(oh ? [] : [['line', 'Línea', h == null ? '' : (away ? -h || 0 : h)]]), ['odds', 'Cuota', o > 1 ? o : ''], ['eur', '€', s || (c && c.euros) || '']]) {
      const l = document.createElement('label'), i = inp[k] = document.createElement('input');
      i.name = k; i.inputMode = 'decimal'; i.autocomplete = 'off'; i.value = v === '' ? '' : String(v).replace('.', ',');
      l.append(t, i); f.append(l);
    }
    const bad = document.createElement('div'); bad.className = 'sv';
    const ok = btn('Guardar', () => {}); ok.type = 'submit';
    f.append(ok, btn('Cancelar', (x) => { x.preventDefault(); ov.putOpen = null; drawPut(); }, 'lnk'), bad);
    f.addEventListener('submit', (x) => {
      x.preventDefault();
      const num = (i) => { const t = i.value.replace(/[\s€+]/g, '').replace(/\u2212/g, '-').replace(',', '.'); return /^-?\d+(\.\d+)?$/.test(t) ? +t : NaN; };
      const line = oh ? null : num(inp.line), odds = num(inp.odds), euros = num(inp.eur);
      bad.textContent = Number.isNaN(line) ? 'Falta la línea' : !(odds > 1) ? 'Falta la cuota' : !(euros > 0) ? 'Falta el importe' : '';
      if (bad.textContent || pending !== p && pending.ts !== p.ts) return;
      ov.putOpen = null;
      placedReading({ odds, euros, hdp: away ? -line || 0 : line }, true, oh && mine && mine.st === 'manual');
      renderOverlay();
    });
    // what you type is for this form, not for the casa's keyboard shortcuts
    for (const t of ['keydown', 'keyup', 'keypress']) f.addEventListener(t, (x) => x.stopPropagation());
    box.append(f);
  }
  // «Apostar en segunda casa»: once it is in here, the same bet at your other casas (their rows in
  // OddsHub, or in the alert). One opened from here is this bet, whatever each casa calls it.
  const bookId = (n) => String(n || '').toLowerCase().replace(/\s+es$/, '').replace(/[^a-z0-9]/g, '');
  const KAMBI_AT = { paf: ['PAF ES', 'https://www.paf.es/apuestas#event/'], speedybet: ['Speedybet ES', 'https://www.speedybet.es/betting#event/'] };
  function nextCasas(p) {
    const list = (p.mates || []).filter((m) => m && /^https?:/i.test(m.href || '') && !(m.price > 1 && m.price <= (m.fair || p.fair)));
    // Paf and Speedybet have the same matches, with the same number: also when OddsHub lists only one
    if (p.bookie === 'kambi' && p.eventId) for (const [k, [name, url]] of Object.entries(KAMBI_AT)) {
      if (!(p.mates || []).some((m) => bookId(m.bookName) === k)) list.push({ bookie: 'kambi', bookName: name, href: url + p.eventId, host: new URL(url).host, eventId: p.eventId, price: null, searchTerms: null });
    }
    const here = [bookId(p.bookName), bookId(bookName()), SLOT], there = placedElsewhere(p).parts.map((x) => bookId(x.book));
    return list.filter((m, i) => !here.includes(bookId(m.bookName)) && !there.includes(bookId(m.bookName)) && list.findIndex((x) => bookId(x.bookName) === bookId(m.bookName)) === i)
      .sort((a, b) => (b.price || 0) - (a.price || 0)).slice(0, 6);
  }
  const isIn = (p) => placedFor === p.ts || !!(puts && puts.ts === p.ts && puts.st !== 'closed');
  function drawNext() {
    const box = ov.el.next, p = pending, typed = !p.rule && typedHere && typedHere.ts === p.ts && typedHere.euros > 0 && typedHere.odds > 1;
    const list = p.bet && (isIn(p) || typed) ? nextCasas(p) : [];
    const more = placedElsewhere(p).parts.length > 0, key = !list.length ? '' : [p.ts, isIn(p), more, ...list.map((m) => m.bookName + m.price)].join('|');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.textContent = '';
    if (!key) return;
    const t = document.createElement('div');
    t.textContent = (isIn(p) ? '' : 'Ya la he metido. ') + 'Apostar en ' + (more ? 'otra' : 'segunda') + ' casa:';
    box.append(t);
    for (const m of list) {
      const b = document.createElement('button');
      b.textContent = String(m.bookName).replace(/ ES$/, '') + (m.price > 1 ? ' ' + fmtN(m.price) : '');
      b.addEventListener('click', () => openNext(m));
      box.append(b);
    }
  }
  function openNext(m) {
    const p = pending, s = typedHere;
    // its receipt not seen: you say it is in, as with «La he metido» (a receipt after it corrects it)
    if (!isIn(p) && s && s.ts === p.ts) placedReading({ odds: s.odds, euros: slipStake() || s.euros }, true);
    const { mates, upd, gone, guess, from, ...bet } = p;
    const me = { bookie: p.bookie, bookName: p.bookName || bookName(), href: p.href, host: p.host, eventId: p.eventId, price: p.price, fair: p.fair, searchTerms: p.searchTerms, live: p.live, line: p.line, rule: p.rule };
    const next = { ...bet, ...m, ts: Date.now(), group: p.group || p.ts, mates: [me, ...(mates || []).filter((x) => x.bookName !== m.bookName)] };
    // (from the card, without waiting: the new tab reads it as it opens)
    chrome.storage.local.set({ pendingBet: next });
    if (next.searchTerms && next.searchTerms.length) chrome.runtime.sendMessage({ type: 'copyText', text: next.searchTerms[0] }, () => void chrome.runtime.lastError);
    window.open(next.href, '_blank', 'noopener');
    renderOverlay();
  }
  let betLog = [];
  // the bet placed: with what was on it before, and what of it goes to OddsHub
  function ownTotal(euros) {
    const all = pending ? placedElsewhere(pending).parts : [], cur = curName();
    const before = all.filter((x) => x.euros > 0 && x.odds > 1), alert = !!(pending && pending.rule);
    const t = before.length ? SPLIT.sum([...before, { euros, odds: slipOdds }]) : null;
    const total = t ? '. En total ' + SPLIT.n2(t.euros) + ' ' + cur + ' a ' + SPLIT.n2(t.odds) + ' de media' : '';
    if (alert) return total;
    const open = before.filter((x) => !x.saved && !x.alert);
    return total + (!before.length ? ' — esto es lo que pasará a OddsHub' : open.length === before.length ? ' — pasará a OddsHub sumado'
      : ' — ' + before.filter((x) => !open.includes(x)).map((x) => x.book).join(' y ') + ' ya está guardado: a OddsHub pasa el resto');
  }
  function showOwnStake(typed, s, placed) {
    if (placed && ov && ov.el.own) {
      ov.el.own.textContent = '✓ Apuesta hecha: ' + fmtN(typed) + ' ' + (plan.unitValue > 0 ? plan.currency || '€' : cfg.currency) +
        ' a ' + fmtN(slipOdds || 0) + ownTotal(typed);
      return;
    }
    if (!ov || !ov.el.own) return;
    const own = typed != null && (s.euros == null || Math.abs(typed - s.euros) > 0.004);
    ov.el.own.textContent = own ? 'En el boleto: ' + fmtN(typed) + ' ' + (plan.unitValue > 0 ? plan.currency || '€' : cfg.currency) +
      (pending && pending.rule ? ' (lo que has puesto tú)' : ' — esto es lo que pasará a OddsHub') : '';
  }

  // ---------- bet card (overlay) ----------
  // A small card in the corner with the bet opened from OddsHub, its prices
  // and a stake calculator for the odds on offer here. It lives in a closed
  // shadow root: nothing of the page is read or changed by it.
  let slipOdds = null;      // odds read from the slip, if any
  let ov = null;            // { host, root, el: {...}, pendingTs, edited }
  let dismissedTs = 0;      // pending.ts of a card the user closed
  let minimized = false;
  // Card position for this bookmaker: distance to the right and bottom edges,
  // stored per site so each bookmaker keeps its own spot.
  const SITE = baseDomain(location.hostname);
  const POS_DEFAULT = { right: 16, bottom: 16 };
  let pos = { ...POS_DEFAULT };

  const fmtN = (v, d = 2) => String(parseFloat(v.toFixed(d)));
  const moneyText = (s) => (s.euros == null ? '' : ' · ' + eurosText(s.euros) + ' ' + (plan.unitValue > 0 ? plan.currency || '€' : cfg.currency));

  function removeOverlay() {
    if (ov) ov.host.remove();
    ov = null;
  }

  function overlayWanted() {
    return window === window.top && cfg && cfg.enabled && cfg.overlay !== false && forThisSite(pending) &&
      pending.fair > 1 && pendingAge(pending) <= PENDING_MAX_AGE && dismissedTs !== pending.ts;
  }

  const CSS = `
    :host { all: initial; }
    .card { position: fixed; right: 16px; bottom: 16px; z-index: 2147483647; width: 270px;
      background: #15171c; color: #e8e8e8; border: 1px solid #2c313a; border-radius: 10px;
      box-shadow: 0 8px 24px rgba(0,0,0,.45); font: 13px/1.35 system-ui, -apple-system, Segoe UI, sans-serif; }
    .hd { display: flex; align-items: center; gap: 6px; padding: 8px 10px; border-bottom: 1px solid #2c313a;
      cursor: move; user-select: none; touch-action: none; }
    .hd .t { flex: 1; font-size: 11px; letter-spacing: .06em; text-transform: uppercase; color: #9aa3ad; }
    .hd button { all: unset; cursor: pointer; color: #9aa3ad; padding: 0 4px; font-size: 15px; }
    .hd button:hover { color: #fff; }
    .bd { padding: 10px; display: grid; gap: 6px; }
    .bet { font-weight: 600; font-size: 14px; color: #fff; }
    .match { color: #9aa3ad; font-size: 12px; }
    .ref { font-size: 12px; color: #c9ced6; }
    .ref b { color: #fff; }
    .rule { font-size: 12px; line-height: 1.35; color: #f5a623; border-left: 2px solid #f5a623; padding-left: 7px; }
    .rule:empty { display: none; }
    .rule div + div { margin-top: 4px; }
    .rule b { color: #ffc861; }
    .row { display: flex; align-items: center; gap: 8px; margin-top: 2px; }
    .row label { font-size: 12px; color: #9aa3ad; }
    .row input { all: unset; width: 70px; padding: 4px 8px; border: 1px solid #3a414c; border-radius: 6px;
      background: #0e1014; color: #fff; font-size: 14px; text-align: right; }
    .res { font-size: 13px; }
    .res b { font-size: 15px; color: #3ec5e0; }
    .res.no b { color: #ff6b6b; }
    .split { font-size: 12px; color: #f0b840; margin-top: 3px; }
    .split:empty { display: none; }
    .split .forget { all: unset; cursor: pointer; text-decoration: underline; color: #3ec5e0; }
    .hint { font-size: 11px; color: #7d8691; }
    .src { font-size: 11px; color: #9aa3ad; margin-top: -2px; }
    .src.ok { color: #3ecf8e; }
    .src.warn { color: #f5a623; }
    .cp { font-size: 12px; font-weight: 600; }
    .cp.ok { color: #3ecf8e; } .cp.bad { color: #f5a623; }
    .cp:empty { display: none; }
    .own { font-size: 12px; font-weight: 600; color: #3ec5e0; }
    .own:empty { display: none; }
    .put:empty, .next:empty { display: none; }
    .next { display: flex; flex-wrap: wrap; gap: 6px; font-size: 12px; color: #c9ced6; }
    .next div { flex: 1 1 100%; }
    .next button { all: unset; cursor: pointer; flex: 1 1 auto; text-align: center; padding: 6px 10px; border-radius: 6px; background: #2563eb; color: #fff; font-weight: 600; }
    .next button:hover { background: #1d4ed8; }
    .next button:focus-visible { outline: 2px solid #3ec5e0; outline-offset: 1px; }
    .put button { all: unset; cursor: pointer; box-sizing: border-box; display: block; width: 100%; text-align: center; padding: 6px 8px; border: 1px solid #3a414c; border-radius: 6px; color: #fff; font-weight: 600; font-size: 12px; }
    .put button:hover { background: #232833; }
    .put button.lnk:hover { background: none; color: #c8cdd6; }
    .put button:focus-visible, .put input:focus { outline: 2px solid #3ec5e0; outline-offset: 1px; }
    .put button.lnk { border: 0; width: auto; padding: 2px 0; font-weight: 400; color: #8a93a3; text-decoration: underline; }
    .put form { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; align-items: end; margin: 0; }
    .put form > button, .put form .sv { grid-column: 1 / -1; }
    .put label { display: grid; gap: 2px; font-size: 11px; color: #9aa3ad; min-width: 0; }
    .put input { all: unset; box-sizing: border-box; width: 100%; min-width: 0; padding: 4px 6px; border: 1px solid #3a414c; border-radius: 6px; background: #0e1014; color: #fff; font-size: 14px; text-align: right; }
    .put .sv { font-size: 12px; color: #f5a623; } .put .sv.ok { color: #3ecf8e; } .put .sv:empty { display: none; }
    .find { font-size: 12px; color: #9aa3ad; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
    .find button { all: unset; cursor: pointer; padding: 2px 8px; border-radius: 999px; background: #232833; color: #fff; font-weight: 600; }
    .find button:hover { background: #2f3644; }
    .go button { all: unset; cursor: pointer; display: block; text-align: center; padding: 6px 8px; border-radius: 6px; background: #2563eb; color: #fff; font-weight: 600; }
    .go button:hover { background: #1d4ed8; }
    .cards { font-size: 12px; color: #9aa3ad; }
    .cards b { color: #e8e8e8; font-weight: 600; }
    .cards .ok { color: #3ecf8e; }
    .cards button { all: unset; cursor: pointer; margin-left: 4px; padding: 1px 8px; border-radius: 999px; background: #232833; color: #fff; font-weight: 600; }
    .copy { all: unset; cursor: pointer; text-align: center; padding: 6px; border-radius: 6px;
      background: #2563eb; color: #fff; font-weight: 600; font-size: 12px; }
    .copy[disabled] { opacity: .4; cursor: default; }
    .snap { all: unset; cursor: pointer; display: block; text-align: center; margin-top: 6px; font-size: 11px; color: #8a93a3; text-decoration: underline; }
    .snap:hover { color: #c8cdd6; }
    .pill { position: fixed; right: 16px; bottom: 16px; z-index: 2147483647; cursor: pointer; user-select: none; touch-action: none;
      background: #15171c; color: #e8e8e8; border: 1px solid #2c313a; border-radius: 999px;
      padding: 6px 12px; font: 12px system-ui, sans-serif; box-shadow: 0 4px 14px rgba(0,0,0,.4); }
    .pill b { color: #3ec5e0; }
    .card.on { width: 300px; }
    .on .match { display: none; }
    .on .bet { font-size: 16px; font-weight: 700; line-height: 1.3; }
    .on .bet .pt { color: #9aa3ad; font-size: 12px; font-weight: 400; }
  `;

  function buildOverlay() {
    const host = document.createElement('div');
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `<style>${CSS}${OHLive.CSS}${BETNAME.CSS}</style>
      <div class="card"><div class="hd"><span class="t"></span><button class="min" title="Minimizar">–</button><button class="x" title="Cerrar">×</button></div>
      <div class="bd"><div class="bet"></div><div class="live"></div><div class="match"></div><div class="find"></div><div class="go"></div><div class="cards"></div><div class="ref"></div><div class="rule"></div>
      <div class="row"><label>Cuota aquí</label><input inputmode="decimal" autocomplete="off"></div>
      <div class="src"></div><div class="res"></div><div class="split"></div><div class="cp"></div><div class="own"></div><div class="put"></div><div class="next"></div><div class="hint"></div><button class="copy">Copiar importe</button><button class="snap" title="Copia cómo es el boleto de esta casa (sin saldo, usuario ni datos personales) para mandárselo a Claude y que lo lea bien">Copiar boleto (diagnóstico)</button></div></div>
      <div class="pill"></div>`;
    const q = (s) => root.querySelector(s);
    const el = { card: q('.card'), t: q('.t'), bet: q('.bet'), match: q('.match'), ref: q('.ref'), rule: q('.rule'),
      input: q('input'), res: q('.res'), hint: q('.hint'), src: q('.src'), copy: q('.copy'), pill: q('.pill'), find: q('.find'), go: q('.go'), cards: q('.cards'),
      cp: q('.cp'), own: q('.own'), split: q('.split'), put: q('.put'), next: q('.next'), snap: q('.snap'), live: q('.live') };
    const o = { host, root, el, pendingTs: null, edited: false, copyText: null };
    o.live = OHLive.mount(el.live, { pick: pickLine, over: (h) => markLine(h, false) });
    el.input.addEventListener('input', () => { o.edited = true; updateCalc(); });
    q('.min').addEventListener('click', (e) => { e.stopPropagation(); setMin(true); });
    makeDraggable(q('.hd'), el.card, null);
    makeDraggable(el.pill, el.pill, () => setMin(false)); // a click (no drag) on the pill expands it
    q('.hd').addEventListener('dblclick', (e) => {
      if (e.target.closest('button')) return;
      savePos({ ...POS_DEFAULT }); // double click on the bar: back to the corner
    });
    q('.x').addEventListener('click', (e) => {
      e.stopPropagation();
      dismissedTs = pending.ts;
      chrome.storage.local.set({ [slotKey('overlayDismissed')]: pending.ts });
      removeOverlay();
    });
    el.copy.addEventListener('click', () => {
      if (!o.copyText) return;
      chrome.runtime.sendMessage({ type: 'copyText', text: o.copyText }, () => {
        void chrome.runtime.lastError;
        el.copy.textContent = 'Copiado ' + o.copyText;
        setTimeout(() => { el.copy.textContent = 'Copiar importe'; }, 1500);
      });
    });
    el.snap.addEventListener('click', () => {
      const text = slipSnapshot();
      chrome.runtime.sendMessage({ type: 'copyText', text }, () => {
        void chrome.runtime.lastError;
        el.snap.textContent = 'Copiado (' + Math.round(text.length / 1000) + ' KB): pégaselo a Claude';
        setTimeout(() => { el.snap.textContent = 'Copiar boleto (diagnóstico)'; }, 2500);
      });
    });
    (document.body || document.documentElement).appendChild(host);
    return o;
  }

  // ---------- slip snapshot (diagnostics) ----------
  // The slip's structure (tags, classes, data-/aria- attributes, short texts,
  // inputs and their values) around the stake fields and any "bet placed"
  // receipt, so a reader for this casa can be written. Never balances,
  // user names, e-mails, phone or document numbers.
  const PRIVATE = /saldo|balance|usuario|user ?name|mi cuenta|my account|hola,|bienvenid|e-?mail|correo|tel[eé]fono|dni|nie|iban|direcci[oó]n/i;
  const RECEIPT = /apuesta (realizada|aceptada|confirmada|colocada|efectuada)|apuesta[s]? hecha|bet placed|bet accepted|tu apuesta se ha|ticket (aceptado|confirmado)|recibo|referencia|n[ºo°]\.? de (apuesta|ticket)/i;
  function scrub(t) {
    return String(t).replace(/[\w.+-]+@[\w-]+\.[\w.]+/g, '[email]').replace(/\b\d{9,}\b/g, (d) => d.slice(0, 3) + '…');
  }
  const SNAP_LINES = 260;
  const hasStakeField = (el) => [...el.querySelectorAll('input')].some((i) =>
    /^(text|number|tel|)$/i.test(i.type) && visible(i) && !SKIP_INPUT.test(tagOf(i)));
  function snapNode(el, depth, out) {
    if (out.length > SNAP_LINES || depth > 40) return;
    const tag = el.tagName.toLowerCase();
    if (/^(script|style|svg|path|noscript|iframe|canvas|video|picture|source|link|meta)$/.test(tag)) return;
    if (!visible(el) && tag !== 'input') return;
    const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.nodeValue.trim()).filter(Boolean).join(' ');
    if (PRIVATE.test(own) || PRIVATE.test(el.getAttribute('aria-label') || '')) { out.push('  '.repeat(depth) + '<' + tag + '> [oculto]'); return; }
    const attrs = [];
    if (el.id) attrs.push('#' + el.id);
    const cls = typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 6) : [];
    if (cls.length) attrs.push('.' + cls.join('.'));
    for (const a of el.attributes) {
      if (/^(data-|aria-label|aria-disabled|role|name|type|placeholder|title|disabled|readonly)/.test(a.name) && !/^data-(reactid|v-|testid-hash)/.test(a.name)) {
        attrs.push(a.name + '="' + scrub(a.value).slice(0, 60) + '"');
      }
    }
    if (tag === 'a' && el.getAttribute('href')) attrs.push('href="' + scrub(el.getAttribute('href').split('?')[0]).slice(0, 120) + '"');
    if (tag === 'input' || tag === 'textarea' || tag === 'select') attrs.push('value="' + scrub(el.value).slice(0, 30) + '"');
    out.push('  '.repeat(depth) + '<' + tag + (attrs.length ? ' ' + attrs.join(' ') : '') + '>' + (own ? ' ' + scrub(own).slice(0, 100) : ''));
    for (const c of el.children) {
      // a market list or menu: one line (the selected pick, if any, kept)
      const text = c.textContent || '';
      if (depth > 0 && text.length > 1500 && !hasStakeField(c) && !RECEIPT.test(text)) {
        const sel = c.querySelector('[class*="selected" i], [aria-pressed="true"], [data-test-id*="selected"]');
        const cl = typeof c.className === 'string' ? c.className.trim().split(/\s+/).filter(Boolean).slice(0, 3).join('.') : '';
        out.push('  '.repeat(depth + 1) + '<' + c.tagName.toLowerCase() + (c.id ? ' #' + c.id : '') + (cl ? ' .' + cl : '') + '> […' + text.length + ' letras sin campo de importe]');
        if (sel && visible(sel)) snapNode(sel.closest('li') || sel, depth + 2, out);
        continue;
      }
      snapNode(c, depth + 1, out);
    }
    if (el.shadowRoot) for (const c of el.shadowRoot.children) snapNode(c, depth + 1, out);
  }
  // The smallest box that still holds odds and the stake field (or the
  // receipt's words), kept under ~8000 characters of text.
  function slipRoots() {
    const roots = new Set();
    const grow = (start, ok) => {
      let box = start, best = null;
      for (let i = 0; box && box !== document.body && i < 14; i++, box = box.parentElement) {
        if ((box.textContent || '').length > 8000) break;
        if (ok(box)) best = box;
        if (best && (box.textContent || '').length > 2500) break;
      }
      return best;
    };
    const hasOdds = (b) => /(^|[^\d.,])\d{1,3}[.,]\d{2,3}(?!\d)/.test(b.textContent || '');
    if (bookie.slipWidget) document.querySelectorAll(bookie.slipWidget).forEach((b) => roots.add(b.matches('input') ? grow(b, hasOdds) || b : b));
    for (const i of document.querySelectorAll('input')) {
      if (!/^(text|number|tel|)$/i.test(i.type) || !visible(i) || SKIP_INPUT.test(tagOf(i))) continue;
      const b = grow(i, hasOdds);
      if (b) roots.add(b);
    }
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeValue.length < 200 && RECEIPT.test(n.nodeValue) && n.parentElement && visible(n.parentElement)) {
        const b = grow(n.parentElement, hasOdds);
        if (b) roots.add(b);
      }
    }
    roots.delete(null);
    // drop boxes inside another one
    return [...roots].filter((r) => ![...roots].some((o) => o !== r && o.contains(r)));
  }
  function slipSnapshot() {
    const p = pending || {};
    const head = ['Boleto de ' + location.hostname + location.pathname.split('?')[0].slice(0, 80) + ' · ' + new Date().toLocaleString(),
      'Extensión ' + chrome.runtime.getManifest().version + ' · lector: ' + (bookieKey || 'genérico') + ' · estado: ' + JSON.stringify(lastState),
      'OddsHub: ' + [p.bet, p.match, p.price && '@ ' + p.price].filter(Boolean).join(' · '), ''];
    if (p.live && live) {
      head.push('Líneas leídas: ' + (live.rows.map((r) => r.hdp + ' @ ' + r.odds + (r.far ? ' (slider)' : '')).join(' · ') || 'ninguna') + (onMatchPage(p) ? '' : ' (no reconozco la página del partido)') + (live.casaError ? ' · las del slider: ' + live.casaError : ''),
        ...(live.why || []).slice(0, 15).map((w) => '  descartada ' + w.hdp + ' @ ' + w.odds + ': ' + w.why + (w.title ? ' («' + scrub(w.title).slice(0, 60) + '»)' : '')),
        'Texto junto al mercado:', ...OHLines.sample({ kind: p.line && p.line.kind, hdp: p.live.hdp }).split('\n').filter((t) => t && !PRIVATE.test(t)).map((t) => '  ' + scrub(t).slice(0, 80)).slice(0, 80), '');
    }
    if (!p.live && p.bet && spot.want) head.push('Recuadro verde: ' + (spotEl() ? 'puesto' : 'no'), ...spot.why.slice(0, 15).map((w) => '  descartada ' + w.hdp + ' @ ' + w.odds + ': ' + w.why + (w.title ? ' («' + scrub(w.title).slice(0, 60) + '»)' : '')), '');
    const roots = slipRoots();
    if (!roots.length) return head.join('\n') + 'No encuentro ningún boleto en la página (¿está abierto?).';
    // the slip (a stake field) first, each box with its own line budget
    roots.sort((a, b) => hasStakeField(b) - hasStakeField(a));
    const out = [];
    roots.slice(0, 4).forEach((r, k) => {
      const part = [];
      snapNode(r, 0, part);
      if (part.length > SNAP_LINES) part.push('… (cortado)');
      out.push('--- caja ' + (k + 1) + ' ---', ...part);
    });
    return head.join('\n') + out.join('\n');
  }

  // Keep the card on screen whatever the window size.
  function clampPos(p, el) {
    const w = (el && el.offsetWidth) || 270;
    const h = (el && el.offsetHeight) || 40;
    return {
      right: Math.max(0, Math.min(p.right, window.innerWidth - w)),
      bottom: Math.max(0, Math.min(p.bottom, window.innerHeight - Math.min(h, 60))),
    };
  }

  function applyPos() {
    if (!ov) return;
    for (const el of [ov.el.card, ov.el.pill]) {
      const p = clampPos(pos, el.style.display === 'none' ? null : el);
      el.style.left = el.style.top = '';
      el.style.right = p.right + 'px';
      el.style.bottom = p.bottom + 'px';
    }
  }

  function savePos(p) {
    pos = p;
    applyPos();
    chrome.storage.local.get('cardPos', (o) => {
      const all = o.cardPos || {};
      all[SITE] = p;
      chrome.storage.local.set({ cardPos: all });
    });
  }

  // Drag `target` by `handle`; on release the new spot is saved for this site.
  // `onClick` runs instead when the pointer did not really move.
  function makeDraggable(handle, target, onClick) {
    let start = null;
    handle.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button')) return;
      const r = target.getBoundingClientRect();
      start = { x: e.clientX, y: e.clientY, left: r.left, top: r.top, w: r.width, h: r.height, moved: false };
      handle.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    handle.addEventListener('pointermove', (e) => {
      if (!start) return;
      const dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!start.moved && Math.abs(dx) + Math.abs(dy) < 4) return;
      start.moved = true;
      const left = Math.max(0, Math.min(start.left + dx, window.innerWidth - start.w));
      const top = Math.max(0, Math.min(start.top + dy, window.innerHeight - Math.min(start.h, 60)));
      target.style.right = target.style.bottom = 'auto';
      target.style.left = left + 'px';
      target.style.top = top + 'px';
    });
    const end = (e) => {
      if (!start) return;
      const s = start;
      start = null;
      try { handle.releasePointerCapture(e.pointerId); } catch (err) { /* already released */ }
      if (!s.moved) { if (onClick) onClick(); return; }
      const r = target.getBoundingClientRect();
      savePos({ right: Math.round(window.innerWidth - r.right), bottom: Math.round(window.innerHeight - r.bottom) });
    };
    handle.addEventListener('pointerup', end);
    handle.addEventListener('pointercancel', end);
  }

  window.addEventListener('resize', applyPos);

  function setMin(v) {
    minimized = v;
    chrome.storage.local.set({ overlayMin: v });
    renderOverlay();
  }

  // «Ya llevas 5 € en Paf a 2,5»: only a note, never a block, and a way to forget it
  function splitNote(what) {
    const box = ov.el.split, parts = pending && (pending.bet || pending.live) ? placedElsewhere(pending).parts : [];
    const maybe = pending && !parts.length && placedFor !== pending.ts && (pending.bet || pending.live) ? typedElsewhere(pending) : [];
    const others = pending && !parts.length && !maybe.length ? otherBets(pending) : [];
    const text = others.length ? 'Ya tienes apuesta en este partido: ' + others.map((x) => (x.bet ? x.bet + ', ' : '') + SPLIT.say([x], curName())).join('; ')
      : parts.length ? 'Ya llevas ' + SPLIT.say(parts, curName()) + '. ' + (what ? what + ' ' : '')
      : maybe.length ? 'Escribiste ' + SPLIT.say(maybe, curName()) + ' y no he visto el recibo. ' : '';
    if (box.dataset.text === text) return;
    box.dataset.text = text;
    box.textContent = text;
    if (!text || others.length) return;
    if (maybe.length) {
      const yes = document.createElement('button');
      yes.className = 'forget yes';
      yes.textContent = 'La metí';
      yes.addEventListener('click', () => { for (const x of maybe) chrome.runtime.sendMessage({ type: 'splitAdd', part: x }).catch(() => {}); });
      box.append(yes, ' · ');
    }
    const forget = document.createElement('button');
    forget.className = 'forget';
    forget.textContent = 'No la metí';
    forget.title = 'Olvida lo apuntado en ' + (parts.length ? parts : maybe).map((x) => x.book).join(' y ') + ' para esta apuesta: vuelve el stake entero';
    forget.addEventListener('click', () => forgetSplit(pending));
    box.append(forget);
  }
  function updateCalc() {
    const o = ov;
    splitNote('');
    const odds = parseNum(o.el.input.value);
    o.copyText = null;
    o.el.res.classList.remove('no');
    o.el.cp.textContent = '';
    if (pending.live && live.at && !slipOdds && !o.edited && !lineNow()) {      // no line worth it (or old data): nothing to copy
      o.el.res.classList.add('no');
      o.el.res.innerHTML = '<b>No apuestes ahora</b>';
      o.el.copy.setAttribute('disabled', '');
      return;
    }
    if (!(odds > 1)) {
      o.el.res.textContent = 'Escribe la cuota que ves aquí';
      o.el.copy.setAttribute('disabled', '');
      return;
    }
    const s = computeStake(odds);
    if (s.covered && placedFor !== pending.ts) {
      o.el.res.classList.add('no');
      o.el.res.innerHTML = '<b>Ya la tienes puesta</b> (el stake a esta cuota son ' + fmtN(s.full) + 'u)';
      o.el.copy.setAttribute('disabled', '');
      splitNote('');
      return;
    }
    if (!(s.units > 0)) {
      o.el.res.classList.add('no');
      o.el.res.innerHTML = s.belowMin
        ? '<b>No apuestes:</b> EV +' + fmtN(s.ev * 100, 1) + '%, por debajo del ' + evMinOf(pending, odds) + ' %'
        : '<b>Sin valor</b> a esta cuota (EV ' + fmtN(s.ev * 100, 1) + '%)';
      o.el.copy.setAttribute('disabled', '');
      return;
    }
    o.el.res.innerHTML = '→ <b></b> <span></span>';
    o.el.res.querySelector('b').textContent = fmtN(s.units) + 'u' + moneyText(s);
    o.el.res.querySelector('span').textContent = '(EV ' + (s.ev >= 0 ? '+' : '') + fmtN(s.ev * 100, 1) + '%' + (s.rule ? ' · stake de alerta' : '') + ')';
    if (s.done.parts.length) splitNote(placedFor === pending.ts ? '' : 'Arriba, lo que falta.');
    o.copyText = s.copyText;
    if (o.copyText) o.el.copy.removeAttribute('disabled'); else o.el.copy.setAttribute('disabled', '');
    copyLine(odds, s);
  }

  // Whether the amount for the odds read from the slip was copied on its own.
  let lastCopy = null;
  function copyLine(odds, s) {
    const cp = ov.el.cp;
    cp.className = 'cp';
    cp.textContent = '';
    if (s.units > 0 && s.euros == null) {
      cp.classList.add('bad');
      cp.textContent = 'Pon "1 unit is worth" en OddsHub (Staking plan) para calcular y copiar el importe';
      return;
    }
    // Only for odds read from the slip of a known bookmaker (copied automatically).
    if (!bookieKey || ov.edited || !slipOdds || Math.abs(odds - slipOdds) > 1e-9 || placedFor === pending.ts) return;
    const c = lastCopy;
    if (!c || c.pendingTs !== pending.ts || Math.abs(c.odds - slipOdds) > 1e-9) {
      cp.textContent = 'Copiando el importe…';
      return;
    }
    if (c.state === 'ok') { cp.classList.add('ok'); cp.textContent = '✓ Copiado ' + c.text + ' — pega con Ctrl+V'; }
    else if (c.state === 'failed') { cp.classList.add('bad'); cp.textContent = 'No se pudo copiar solo: pulsa "Copiar importe"'; }
    else if (c.state === 'tiny') { cp.classList.add('bad'); cp.textContent = 'Importe menor de 1: no se copia'; }
  }

  function renderOverlay() {
    if (!overlayWanted()) { removeOverlay(); return; }
    if (!ov || !ov.host.isConnected) { removeOverlay(); ov = buildOverlay(); }
    const p = pending;
    const fresh = ov.pendingTs !== p.ts;
    if (fresh) {
      ov.pendingTs = p.ts;
      ov.edited = false;
      const name = p.bookName || bookie.name || location.hostname.replace(/^www\./, '');
      ov.el.t.textContent = fromName(p) + ' · ' + name;
      ov.el.bet.textContent = p.bet || '(apuesta sin nombre)';
      ov.el.match.textContent = p.match || '';
      // Betfair: search terms to find the event (the first one is already copied).
      ov.el.find.textContent = '';
      ov.el.find.style.display = p.searchTerms && p.searchTerms.length ? '' : 'none';
      if (p.searchTerms && p.searchTerms.length) {
        ov.el.find.append('Buscar:');
        for (const term of p.searchTerms) {
          const b = document.createElement('button');
          b.textContent = term;
          b.title = 'Copiar para pegar en el buscador';
          b.addEventListener('click', () => {
            chrome.runtime.sendMessage({ type: 'copyText', text: term }, () => {
              void chrome.runtime.lastError;
              b.textContent = 'Copiado';
              setTimeout(() => { b.textContent = term; }, 1200);
            });
          });
          ov.el.find.append(b);
        }
      }
      ov.el.input.value = '';
    }
    ov.el.card.classList.toggle('on', !!p.live);
    ov.el.live.style.display = p.live ? '' : 'none';
    if (p.live) drawLive();
    const cl = lineNow();
    // what the bet is, always: also when OddsHub doesn't answer and there is no line to list
    if (p.live) {
      const n = BETNAME.of({ ...p.live, hdp: cl ? cl.hdp : p.live.hdp }), key = [n.tag, n.say, n.part].join('|');
      if (fresh || ov.nameKey !== key) {
        ov.nameKey = key;
        const tag = document.createElement('span'), part = document.createElement('span');
        tag.className = 'bn ' + n.cls; tag.textContent = n.tag;
        part.className = 'pt'; part.textContent = n.part ? ' ' + n.part : '';
        ov.el.bet.replaceChildren(tag, ' ' + n.say, part);
      }
    }
    const listed = !p.live || rowsNow().length > 0;
    // OddsHub's price and fair: again whenever they change (live from «📡 Alertas»)
    const sl = slipLine && slipLine.ts === p.ts ? slipLine : null;
    const fk = (listed ? 1 : 0) + '|' + (cl ? cl.hdp + '/' + cl.fair : '') + '|' + (p.live ? 1 : 0) + '|' + p.price + '|' + p.fair + '|' + (p.gone ? 1 : 0) + '|' + (sl ? sl.hdp + '/' + sl.fair + '/' + slipOdds : '');
    if (fresh || ov.fairKey !== fk) {
      ov.fairKey = fk;
      const ev = p.price > 1 ? p.price / p.fair - 1 : null;
      ov.el.ref.innerHTML = '';
      ov.el.ref.style.display = p.live && listed ? 'none' : '';
      ov.el.ref.append(fromName(p) + ' ');
      const b = document.createElement('b'); b.textContent = p.price ? fmtN(p.price) : '—';
      ov.el.ref.append(b, ' · fair ' + fmtN(p.fair) + (ev != null ? ' · EV ' + (ev >= 0 ? '+' : '') + fmtN(ev * 100, 1) + '%' : ''));
      if (p.upd) ov.el.ref.append(p.gone ? ' · ⚠️ ya no está en ' + (p.rule ? 'la alerta' : 'OddsHub') : ' · 🔄 en directo');
      if (sl && p.line && Math.abs(sl.hdp - p.line.hdp) > 1e-9) {
        // the casa moved the line: what its slip says, with Pinnacle's fair for it
        // «Tu boleto: -16,5 → fair 1,80 · EV +2,6 %»: the fair of the line you have, not the alert's
        const d = document.createElement('div');
        const so = slipOdds || p.price;
        const ev2 = so > 1 ? so / sl.fair - 1 : null;
        const lb = document.createElement('b');
        lb.textContent = 'Tu boleto: ' + lineTxt(p.line, sl.hdp) + ' → fair ' + sl.fair.toFixed(2).replace('.', ',') +
          (ev2 != null ? ' · EV ' + (ev2 >= 0 ? '+' : '') + fmtN(ev2 * 100, 1) + ' %' : '');
        d.append(lb, ' (la de ' + (p.rule ? 'la alerta' : 'OddsHub') + ' era ' + lineTxt(p.line, p.line.hdp) + ')');
        ov.el.ref.append(d);
      }
      const hr = houseRule(p);
      ov.el.rule.textContent = '';
      if (hr) {
        for (const n of hr.notes) { const d = document.createElement('div'); d.textContent = n; ov.el.rule.append(d); }
      }
      const [minOdds, evMin, highOdds, highEv] = minOddsOf(p);
      ov.el.hint.textContent = (hr && hr.info ? hr.info + ' · ' : '') + 'Cuota mínima para apostar: ' + fmtN(minOdds) +
        (evMin > 0 ? ' (EV ' + evMin + ' %)' : '') + (highOdds ? '; por encima de 3, ' + fmtN(highOdds) + ' (EV ' + highEv + ' %)' : '') + '.' + (p.rule ? ' Stake de la alerta (Kelly ' + Math.round(p.rule.kelly * 100) +
        ' % sobre ' + (p.rule.bank > 0 ? 'tu banca' : '100 u') + ', tope por EV), no el plan de OddsHub.' : '');
      if (p.live) ov.el.hint.textContent = 'Mínima para apostar a ' + lineName(p, cl ? cl.hdp : p.live.hdp) + ': ' + fmtN(minOdds).replace('.', ',') + ' (EV ' + evMin + ' %)';
    }
    // Odds field: the slip's odds if read, else OddsHub's price, until the user types.
    if (!ov.edited) {
      const pr = !slipOdds && p.live ? (rowsNow().find((r) => cl && Math.abs(r.hdp - cl.hdp) < 1e-9) || {}).odds : null;
      const want = slipOdds || pr || (p.guess ? null : pending.price);
      if (!want && p.guess && ov.el.input.value) ov.el.input.value = '';
      if (want && parseNum(ov.el.input.value) !== want) ov.el.input.value = fmtN(want);
    }
    // Where the odds come from, or why the slip could not be read.
    const src = ov.el.src;
    src.className = 'src';
    if (ov.edited) {
      src.textContent = 'Cuota escrita por ti';
    } else if (slipOdds) {
      src.textContent = p.live && slipLine ? '✓ En tu boleto: ' + lineName(p, slipLine.hdp) : placedFor === p.ts ? (puts && puts.st === 'manual' ? '✓ Cuota que has apuntado' : '✓ Cuota de tu recibo') : bookieKey ? '✓ Cuota leída del boleto' : '✓ Cuota leída de la página (compruébala)';
      src.classList.add('ok');
      if (p.live && !slipLine && fromPage() && placedFor !== p.ts) {
        src.textContent = 'No sé qué línea has metido: púlsala en la lista';
        src.className = 'src warn';
      }
    } else if (!bookieKey) {
      src.textContent = 'Añade la apuesta al boleto o escribe la cuota que ves';
    } else {
      const st = lastState ? lastState.state : null;
      const why = {
        'esperando': 'Mirando lo que ya había en el boleto…',
        'previa': 'Ya estaba en el boleto antes del enlace: quítala y vuelve a añadirla',
        'otro-evento': 'El boleto no tiene esta apuesta (o la cuota es muy distinta)',
        'suspendida': 'Selección suspendida en el boleto',
        'buscando': 'Añade la apuesta al boleto',
      }[st] || (cfg.bookieCopy === false ? 'Lectura del boleto desactivada en el icono' : 'Añade la apuesta al boleto');
      src.textContent = why + (p.guess ? ' o escribe la cuota que ves' : p.live ? '' : ' · usando la cuota de ' + (p.rule ? 'la alerta' : 'OddsHub'));
      if (st === 'previa' || st === 'otro-evento' || st === 'suspendida') src.classList.add('warn');
    }
    // PAF / LeoVegas: back to the bet's page after logging in.
    const back = betUrlFor(p) && !onBetPage(p) ? betUrlFor(p) : null;
    if ((ov.el.go.dataset.url || '') !== (back || '')) {
      ov.el.go.dataset.url = back || '';
      ov.el.go.textContent = '';
      if (back) {
        const b = document.createElement('button');
        b.textContent = '↩ Volver a la apuesta';
        b.title = 'Abre otra vez el partido del enlace';
        b.addEventListener('click', () => { location.href = back; });
        ov.el.go.append(b);
      }
    }
    ov.el.go.style.display = back ? '' : 'none';
    // PokerStars card points markets: what to look for, and whether it is found.
    const ct = cardsTarget(p);
    ov.el.cards.style.display = ct ? '' : 'none';
    if (ct) {
      const found = Date.now() - cardsFoundTs < 3000;
      const key = ct.label + '|' + ct.side + '|' + found;
      if (ov.el.cards.dataset.key !== key) {
        ov.el.cards.dataset.key = key;
        ov.el.cards.textContent = '';
        const b1 = document.createElement('b'); b1.textContent = ct.label;
        const b2 = document.createElement('b'); b2.textContent = ct.side === 'over' ? 'Más' : 'Menos';
        if (found) {
          const ok = document.createElement('span'); ok.className = 'ok'; ok.textContent = '✓ Marcado en la página: ';
          ov.el.cards.append(ok, b1, ' → ', b2);
          const again = document.createElement('button'); again.textContent = 'Ir';
          again.title = 'Volver a llevarte al mercado';
          again.addEventListener('click', () => { cardsScrolledFor = null; });
          ov.el.cards.append(again);
        } else {
          ov.el.cards.append('Pega «tarjetas» en el buscador del partido (ya copiado) y te llevo a ', b1, ' → ', b2);
          const cp = document.createElement('button'); cp.textContent = 'Copiar «tarjetas»';
          cp.title = 'Copiar para pegar en el buscador del partido';
          cp.addEventListener('click', () => copyCardsWord(cp));
          ov.el.cards.append(cp);
        }
      }
      // Copied every time the match opens, tried again until it is; not once the bet is in the
      // slip: it would replace its stake.
      if (cardsCopiedFor !== p.ts && slipOdds == null) {
        cardsCopiedFor = p.ts;
        chrome.storage.local.get('lastCopy', ({ lastCopy: l }) => {
          if (l && l.pendingTs === p.ts) return;
          copyCardsWord(null, (ok) => { if (!ok && cardsCopiedFor === p.ts) cardsCopiedFor = null; });
        });
      }
    }
    updateCalc();
    drawPut();
    drawNext();
    ov.el.card.style.display = minimized ? 'none' : '';
    ov.el.pill.style.display = minimized ? '' : 'none';
    applyPos();
    ov.el.pill.textContent = '';
    const top = p.live && live.best;
    ov.el.pill.append((p.live ? lineName(p, top ? top.hdp : p.live.hdp) : p.bet || 'Apuesta') + ' · ');
    const pb = document.createElement('b'); pb.textContent = top ? '@' + fmtN(top.odds) + ' · EV +' + fmtN(top.ev * 100, 1) + ' %' : p.live && live.at ? 'sin valor ahora' : '@' + (p.price ? fmtN(p.price) : '—');
    ov.el.pill.append(pb);
  }

  // ---------- Back to the bet after logging in (every bookmaker) ----------
  // Logging in often lands on the home page and the event the OddsHub link
  // opened is lost. Within 10 minutes of opening the link, landing on the
  // site's home page (not on the bet's page) sends you back to the bet: at
  // most twice per bet, never twice within 5 s, so it can never loop. Never
  // while a password box is on screen (logging in) or the address is about
  // logging in, signing up or paying; not if the card was closed; not when
  // the link does not point at an event (Betfair ES, Luckia: their home page).
  // PAF / LeoVegas / Speedybet (Kambi) go back from any page they land on,
  // as before. The card also has a "Volver a la apuesta" button.
  const RETURN_SITES = new Set(['paf.es', 'leovegas.es', 'speedybet.es']);
  const RETURN_WINDOW = 10 * 60 * 1000;
  // Never here: their OddsHub links do not open the event anyway.
  const NO_RETURN = new Set(['luckia.es']);
  // OddsHub's «Betfair Sportsbook» link is betfair.com's, which opens the match on
  // betfair.es: the same casa. The address it ended up at is kept (`betSeen`) and is
  // the one to go back to; OddsHub's link, while it isn't known.
  const ABROAD = { 'betfair.es': 'betfair.com' };
  let betSeen = null;                                   // { ts: the bet's, url }
  if (ABROAD[SITE]) {
    try {
      chrome.storage.local.get(slotKey('betSeen'), (o) => { betSeen = betSeen || (o && o[slotKey('betSeen')]) || null; });
      chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch[slotKey('betSeen')]) betSeen = ch[slotKey('betSeen')].newValue || null; });
    } catch (e) { /* orphaned */ }
  }
  const seenUrl = (p) => (p && betSeen && betSeen.ts === p.ts ? betSeen.url : null);
  function keepBetPage() {
    const p = pending;
    if (!ABROAD[SITE] || !p || !cfg || Date.now() - p.ts > PENDING_MAX_AGE || seenUrl(p) === location.href || !betUrlFor(p)) return;
    if (AUTH_URL.test(location.pathname) || onHomePage() || !onMatchPage(p)) return;
    betSeen = { ts: p.ts, url: location.href };
    try { chrome.storage.local.set({ [slotKey('betSeen')]: betSeen }); } catch (e) { /* orphaned */ }
  }
  function betUrlFor(p) {
    if (!p || !p.href || NO_RETURN.has(SITE)) return null;
    if (seenUrl(p)) return seenUrl(p);
    try {
      const u = new URL(p.href, location.origin);
      const from = baseDomain(u.hostname);
      if (from !== SITE && from !== ABROAD[SITE]) return null;
      // Must point at an event: an id, or a path / hash route past the home page.
      const segs = u.pathname.split('/').filter(Boolean);
      const specific = p.eventId || /\d{4,}/.test(u.pathname + u.hash) || segs.length >= 3 || /#\/?(event|match|evento|partido)/i.test(u.hash);
      return specific ? u.href : null;
    } catch (e) { return null; }
  }
  const sameUrl = (a, b) => String(a).replace(/\/+(?=[?#]|$)/, '') === String(b).replace(/\/+(?=[?#]|$)/, '');
  const onBetPage = (p) => (p.eventId && location.href.includes(p.eventId)) || sameUrl(location.href, betUrlFor(p));
  // The site's home page: "/", "/es", "/apuestas", "/apuestas-deportivas"… (Kambi: "#/home").
  const HOME_SEG = /^(es|es-es|es_es|apuestas|apuestas-deportivas|deportes|deportiva|sport|sports|sportsbook|betting|home|inicio|index\.html?)$/i;
  function onHomePage() {
    const segs = location.pathname.split('/').filter(Boolean);
    if (segs.length > 2 || !segs.every((x) => HOME_SEG.test(x))) return false;
    const h = location.hash.replace(/^#\/?/, '');
    return !h || /^(home|inicio|sports?|deportes|apuestas)?\/?$/i.test(h);
  }
  const AUTH_URL = /log-?in|sign-?in|sign-?up|registr|regist|acceso|entrar|deposit|ingres|cajero|cashier|payment|pago|retir|withdraw|verific|password|contrase/i;
  const loggingIn = () => [...document.querySelectorAll('input[type="password"]')].some((el) => visible(el));
  // Same for "Leer" in Casas y saldos: back to "Mis apuestas" after logging in.
  const kambiDay = () => { const d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
  const READ_PAGE = {
    'paf.es': () => 'https://www.paf.es/apuestas#/bethistory/' + kambiDay() + '/open',
    'leovegas.es': () => 'https://www.leovegas.es/apuestas-deportivas#bethistory',
  };
  let returnBusy = false;
  function tryReturn(onLoad) {
    if (window !== window.top || returnBusy) return;
    returnBusy = true;
    chrome.storage.local.get(['pendingBet', slotKey('bet'), slotKey('betReturn'), slotKey('overlayDismissed'), 'readRequest'], (o) => {
      returnBusy = false;
      const now = Date.now();
      const p = chooseBet(o.pendingBet, o[slotKey('bet')]), url = betUrlFor(p), back = o[slotKey('betReturn')];
      const readTs = (o.readRequest || {})[SITE] || 0;
      const go = (ts, target) => {
        const r = back && back.ts === ts ? back : { ts, n: 0, last: 0 };
        if (r.n >= 2 || now - r.last < 5000) return;
        chrome.storage.local.set({ [slotKey('betReturn')]: { ts, n: r.n + 1, last: now } }, () => location.replace(target));
      };
      // The latest of the two wins: a "Leer" after opening the bet is about Mis apuestas.
      if (readTs > ((p && p.ts) || 0)) {
        const read = READ_PAGE[SITE] && READ_PAGE[SITE]();
        if (!read || !onLoad || now - readTs > RETURN_WINDOW || /bethistory/i.test(location.hash + location.pathname)) return;
        go(readTs, read);
        return;
      }
      // the link itself may end at the home page: only back to a match it did open
      if (ABROAD[SITE] && !seenUrl(p)) return;
      if (!url || now - p.ts > RETURN_WINDOW || onBetPage(p) || o[slotKey('overlayDismissed')] === p.ts) return;
      if (AUTH_URL.test(location.pathname + location.search + location.hash) || loggingIn()) return;
      if (!(onLoad && RETURN_SITES.has(SITE)) && !onHomePage()) return;
      go(p.ts, url);
    });
  }
  // On load (after the page has had time to show a login box), each time the
  // address changes without a reload, and when a login box closes on the
  // home page (sites that log in without reloading).
  let lastHref = location.href, hadPassword = false;
  // PokerStars, a match in play: this address, without «en-directo», doesn't open it
  function toRightPage() {
    const p = pending, href = String((p && p.href) || '');
    if (!p || Date.now() - p.ts > 2 * 60e3 || !/\/en-directo\//.test(href)
      || !sameUrl(location.origin + location.pathname, href.split(/[?#]/)[0].replace('/en-directo/', '/'))) return;
    if (sessionStorage.getItem('osc-directo') === String(p.ts)) return;
    sessionStorage.setItem('osc-directo', String(p.ts));
    location.replace(href);
  }
  if (window === window.top) {
    if (bookieKey === 'pokerstars') setInterval(() => { try { toRightPage(); } catch (e) { /* next time */ } }, 500);
    setTimeout(() => { lastHref = location.href; tryReturn(true); }, 1500);
    setInterval(() => {
      try { keepBetPage(); } catch (e) { /* next time */ }
      const pw = loggingIn();
      const loggedIn = hadPassword && !pw;
      hadPassword = pw;
      if (location.href === lastHref && !loggedIn) return;
      lastHref = location.href;
      setTimeout(() => tryReturn(false), 1500);
    }, 1000);
  }

  // ---------- PokerStars: find the card points market ----------
  // OddsHub "Over 5.5 Bookings" is PokerStars' "MÁS/MENOS DE 5.5 PUNTOS POR
  // TARJETAS (MÁX. 2 POR JUGADOR)"; for one team, "EQUIPO 1: MÁS/MENOS DE …"
  // (home) or "EQUIPO 2: …" (away). Once you search "tarjetas" in the event,
  // the market is framed in blue and scrolled into view, with the Más/Menos
  // option framed too. Nothing on the page is clicked or changed.
  const plain = (t) => String(t).normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/\s+/g, ' ').trim().toUpperCase();
  function cardsTarget(p) {
    if (bookieKey !== 'pokerstars' || !p || !p.bet) return null;
    const t = p.bet;
    if (!/booking|card|tarjeta/i.test(t)) return null;
    const m = t.match(/\b(over|under|m[aá]s de|menos de)\s*(\d+(?:[.,]\d+)?)/i);
    if (!m) return null;
    const side = /^(over|m)/i.test(m[1]) && !/^menos/i.test(m[1]) ? 'over' : 'under';
    const line = m[2].replace(',', '.');
    let team = /\bhome\b|\blocal\b/i.test(t) ? 1 : /\baway\b|\bvisitante\b/i.test(t) ? 2 : 0;
    if (!team && p.match) {
      // "Stoke City Over 2.5 Bookings": the team named before the line.
      const before = plain(t.slice(0, m.index));
      const teams = String(p.match).split(/\s+(?:v|vs\.?|-)\s+/i).map(plain);
      if (before.length >= 3) teams.forEach((name, i) => { if (!team && i < 2 && (name.startsWith(before) || before.startsWith(name.slice(0, 5)))) team = i + 1; });
    }
    const lineRe = line.replace('.', '[.,]');
    return {
      side, line, team,
      label: (team ? 'EQUIPO ' + team + ': ' : '') + 'MÁS/MENOS DE ' + line + ' PUNTOS POR TARJETAS',
      re: new RegExp('^' + (team ? 'EQUIPO ' + team + ' ?: ?' : '') + 'MAS ?/ ?MENOS DE ' + lineRe + ' PUNTOS POR TARJETAS'),
    };
  }
  // ---------- rules that differ from Pinnacle ----------
  // PokerStars' cards: the maths is in cardsrule.js (shared with OddsHub's rows).
  const pokerstarsCardsFair = (ct, fair) => OHCards.fair(ct.side, ct.line, ct.team, fair);
  // What this casa settles differently, for the bet on the card: notes to
  // show and, for PokerStars' cards, the fair the stake should use.
  let ruleCache = null;
  function houseRule(p) {
    if (!p || !cfg) return null;
    const key = p.ts + '|' + p.fair + '|' + JSON.stringify(cfg.houseRules || []) + cfg.cardsRule + cfg.cardsRuleStake;
    if (ruleCache && ruleCache.key === key) return ruleCache.r;
    const r = { notes: [], fair: null, info: '' };
    const ct = cfg.cardsRule !== false ? cardsTarget(p) : null;
    if (ct) {
      const f = pokerstarsCardsFair(ct, p.fair);
      if (f) {
        const lower = f > p.fair;            // a higher fair = less value
        r.info = 'Fair en PokerStars ≈ ' + fmtN(f);
        // only made smaller: the red-card rate is a guess, so it never raises a stake
        if (lower && cfg.cardsRuleStake !== false) r.fair = f;
      }
    }
    const where = (location.hostname + ' ' + (p.bookName || '')).toLowerCase();
    const what = ((p.bet || '') + ' ' + (p.match || '')).toLowerCase();
    for (const u of cfg.houseRules || []) {
      const casa = String(u.casa || '').trim().toLowerCase();
      const terms = String(u.has || '').toLowerCase().split(',').map((x) => x.trim()).filter(Boolean);
      if (!u.text || !terms.length || (casa && !where.includes(casa))) continue;
      if (terms.some((x) => what.includes(x))) r.notes.push(String(u.text));
    }
    ruleCache = { key, r: r.notes.length || r.info ? r : null };
    return ruleCache.r;
  }
  const fairFor = (p) => {
    // the line in the slip (read from your casa), with Pinnacle's fair for it
    const cl = p === pending ? lineNow() : null;
    if (cl) return cl.fair;
    const r = houseRule(p);
    return (r && r.fair) || p.fair;
  };

  let cardsFoundTs = 0, cardsScrolledFor = null, cardsFrame = null, cardsEls = null, cardsCopiedFor = null;
  function copyCardsWord(btn, done) {
    chrome.runtime.sendMessage({ type: 'copyText', text: 'tarjetas' }, (ok) => {
      const lost = chrome.runtime.lastError;
      if (done) done(!lost && ok);
      if (!btn) return;
      btn.textContent = 'Copiado';
      setTimeout(() => { btn.textContent = 'Copiar «tarjetas»'; }, 1200);
    });
  }
  // …and again when you go to a search box, whatever was copied since (a stake, a password)
  document.addEventListener('focusin', (e) => {
    const i = e.target;
    if (!i || i.tagName !== 'INPUT' || !/^(text|search|)$/i.test(i.type) || /numeric|decimal/i.test(i.inputMode || '') || slipOdds != null) return;
    if (!cfg || !cfg.enabled || !cardsTarget(pending) || !forThisSite(pending) || pendingAge(pending) > PENDING_MAX_AGE || Date.now() - cardsFoundTs < 3000) return;
    if (i.closest(bookie.slipWidget) || (i.form && i.form.querySelector('input[type=password]')) || /user|usuario|mail|correo/i.test([i.name, i.id, i.autocomplete].join(' '))) return;
    copyCardsWord(null);
  }, true);
  function findCardsMarket() {
    const ct = cardsTarget(pending);
    if (!ct || !forThisSite(pending) || Date.now() - pending.ts > PENDING_MAX_AGE) { hideCardsFrame(); return; }
    let head = null;
    const w = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT,
      { acceptNode: (n) => /TARJETAS/i.test(n.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP });
    for (let n = w.nextNode(); n && !head; n = w.nextNode()) {
      for (let el = n.parentElement, i = 0; el && i < 3; el = el.parentElement, i++) {
        const tx = plain(el.textContent);
        if (tx.length > 140) break;
        if (ct.re.test(tx)) { head = el; break; }
      }
    }
    if (!head) { hideCardsFrame(); return; }
    // The option: inside the market's block, the smallest element starting
    // with "Más" / "Menos" (not the title itself).
    let opt = null, market = null;
    const want = ct.side === 'over' ? /^(MAS|OVER)(?![A-Z])/ : /^(MENOS|UNDER)(?![A-Z])/;
    for (let box = head.parentElement, i = 0; box && i < 6 && !opt; box = box.parentElement, i++) {
      if (plain(box.textContent).length > 600) break;
      const c = [...box.querySelectorAll('button, [role="button"], span, div')]
        .filter((e) => !head.contains(e) && !e.contains(head) && want.test(plain(e.textContent)) && plain(e.textContent).length < 40);
      c.sort((a, b) => a.textContent.length - b.textContent.length);
      opt = c[0] || null;
      if (opt) { market = box; opt = wholeOption(opt, box, head, want, ct.line); }
    }
    cardsEls = { head, opt, market };
    if (!cardsFoundTs || Date.now() - cardsFoundTs > 1000) {
      cardsFoundTs = Date.now();
      if (window !== window.top) chrome.runtime.sendMessage({ type: 'cardsFound' }, () => void chrome.runtime.lastError);
    }
    if (cardsScrolledFor !== pending.ts) {
      cardsScrolledFor = pending.ts;
      head.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    drawCardsFrame();
  }
  // «Menos» and its odds are drawn apart: from the word up to the piece that holds both, and
  // nothing of the title or of the other option.
  function wholeOption(word, market, head, want, line) {
    const other = want.test('MAS') ? /\b(MENOS|UNDER)/ : /\b(MAS|OVER)/;
    for (let el = word; el && el !== market; el = el.parentElement) {
      const tx = plain(el.textContent);
      if (el.contains(head) || !want.test(tx) || tx.length > 60 || other.test(tx)) break;
      const nums = [];
      const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) if (/^\s*\d{1,3}([.,]\d{1,3})?\s*$/.test(n.nodeValue)) nums.push(n.nodeValue.trim().replace(',', '.'));
      if (nums[0] === line && nums.length > 1) nums.shift();        // (the line, on its own)
      if (nums.length && nums[0] !== line) {
        const b = el.closest('button, a, [role="button"]');
        return b && market.contains(b) && !b.contains(head) && !other.test(plain(b.textContent)) ? b : el;
      }
    }
    return word;
  }
  let cardsLoop = false;
  function hideCardsFrame() {
    cardsEls = null;
    if (cardsFrame) cardsFrame.host.style.display = 'none';
  }
  function drawCardsFrame() {
    if (!cardsEls || !cardsEls.head.isConnected) { hideCardsFrame(); return; }
    if (!cardsFrame) {
      const host = document.createElement('div');
      host.style.cssText = 'all:initial;position:fixed;inset:0;pointer-events:none;z-index:2147483646';
      const root = host.attachShadow({ mode: 'closed' });
      root.innerHTML = '<style>.f{position:fixed;box-sizing:border-box;border:2px solid #3b82f6;border-radius:6px;box-shadow:0 0 0 4px rgba(59,130,246,.25);pointer-events:none}.f.o{border-color:#3ecf8e;box-shadow:0 0 0 4px rgba(62,207,142,.3)}</style><div class="f h"></div><div class="f o"></div>';
      cardsFrame = { host, h: root.querySelector('.h'), o: root.querySelector('.o') };
      document.documentElement.append(host);
    }
    if (!cardsLoop) {                    // follows the cards while they are shown, then stops
      cardsLoop = true;
      const loop = () => {
        if (!cardsEls || !cardsEls.head.isConnected) { cardsLoop = false; return; }
        place();
        requestAnimationFrame(loop);
      };
      requestAnimationFrame(loop);
    }
    if (!cardsFrame.host.isConnected) document.documentElement.append(cardsFrame.host);
    cardsFrame.host.style.display = '';
    place();
    function place() {
      if (!cardsEls || !cardsEls.head.isConnected) return;
      const at = (el, by) => {
        const r = el && el.isConnected ? el.getBoundingClientRect() : null;
        return r && r.width ? { l: r.left - by, t: r.top - by, r: r.right + by, b: r.bottom + by } : null;
      };
      const h = at(cardsEls.head, 4), o = at(cardsEls.opt, 3);
      // side by side: the title's frame as high as the option's (what is under the title goes in
      // too) and ending before it (10: both glows and a gap)
      if (h && o && h.t < o.b && o.t < h.b) {
        h.t = Math.min(h.t, o.t); h.b = Math.max(h.b, o.b);
        if (h.l < o.l) h.r = Math.min(h.r, o.l - 10); else if (h.r > o.r) h.l = Math.max(h.l, o.r + 10);
      }
      for (const [box, x] of [[cardsFrame.h, h], [cardsFrame.o, o]]) {
        if (!x || x.r <= x.l) { box.style.display = 'none'; continue; }
        box.style.display = '';
        Object.assign(box.style, { left: x.l + 'px', top: x.t + 'px', width: (x.r - x.l) + 'px', height: (x.b - x.t) + 'px' });
      }
    }
  }
  if (window === window.top) chrome.runtime.onMessage.addListener((msg) => { if (msg && msg.type === 'cardsTop') { cardsFoundTs = Date.now(); renderOverlay(); } });

  // Picking an option of the cards market (Más/Menos) takes you up to the
  // slip, where the stake goes. It only listens and scrolls: the click is yours.
  const PICK_RX = /^(MAS|MENOS|OVER|UNDER)(?![A-Z])/;
  document.addEventListener('click', (e) => {
    const m = cardsEls && cardsEls.market;
    if (bookieKey !== 'pokerstars' || !m || !m.isConnected || !m.contains(e.target) || cardsEls.head.contains(e.target)) return;
    let hit = false;
    for (let el = e.target; el && el !== m; el = el.parentElement) {
      const tx = plain(el.textContent);
      if (tx.length < 40 && PICK_RX.test(tx)) { hit = true; break; }
    }
    if (!hit) return;
    goToSlip(window === window.top);
    if (window !== window.top) chrome.runtime.sendMessage({ type: 'cardsPicked' }, () => void chrome.runtime.lastError);
  }, true);
  if (window === window.top) chrome.runtime.onMessage.addListener((msg) => { if (msg && msg.type === 'cardsSlip') goToSlip(true); });
  function slipInput() {
    for (const b of document.querySelectorAll(bookie.slipWidget || 'none')) {
      const ins = b.matches('input') ? [b] : [...b.querySelectorAll('input')];
      const i = ins.find((x) => /^(text|number|tel|)$/i.test(x.type) && visible(x) && !SKIP_INPUT.test(tagOf(x)));
      if (i) return i;
    }
    return null;
  }
  let slipTimer = null;
  function goToSlip(topFallback) {
    clearTimeout(slipTimer);
    const t0 = Date.now();
    const step = () => {
      const i = slipInput();
      if (i) {
        const r = i.getBoundingClientRect();
        if (r.top < 0 || r.bottom > innerHeight) i.scrollIntoView({ block: 'center', behavior: 'smooth' });
        return;
      }
      // the slip takes a moment to show the new selection
      if (Date.now() - t0 < 2500) { slipTimer = setTimeout(step, 200); return; }
      if (!topFallback) return;
      window.scrollTo({ top: 0, behavior: 'smooth' });
      for (let el = cardsEls && cardsEls.head; el && el !== document.body; el = el.parentElement) {
        if (el.scrollTop > 0 && el.scrollHeight > el.clientHeight) el.scrollTo({ top: 0, behavior: 'smooth' });
      }
    };
    slipTimer = setTimeout(step, 300);
  }

  const DEFAULTS = { unitValue: 0, currency: '€', enabled: true, evCap: 20, evMin: 5, evMinHigh: 10, bookieCopy: true, overlay: true, autoCash: true, hideRegBanners: true,
    cardsRule: true, cardsRuleStake: true, houseRules: [], roundEuros: true };
  const setPlan = (p) => { plan = { ...PLAN_DEFAULTS, ...(p || {}) }; };
  chrome.storage.sync.get(DEFAULTS, (c) => { cfg = c; });
  chrome.storage.local.get(['pendingBet', slotKey('bet'), 'ohPlan', slotKey('overlayDismissed'), 'overlayMin', 'cardPos', 'splitParts', 'slipTyped', slotKey('puts'), 'betLog'], (o) => {
    puts = o[slotKey('puts')] || null;
    betLog = o.betLog || [];
    splitParts = o.splitParts || []; slipTyped = o.slipTyped || [];
    pos = { ...POS_DEFAULT, ...((o.cardPos || {})[SITE] || {}) };
    lastBet = o.pendingBet || null; ownBet = o[slotKey('bet')] || null;
    pending = chooseBet(lastBet, ownBet) || null;
    newLive();
    setPlan(o.ohPlan);
    dismissedTs = o[slotKey('overlayDismissed')] || 0;
    minimized = !!o.overlayMin;
  });
  chrome.storage.onChanged.addListener((ch, area) => {
    if (area === 'sync') for (const k of Object.keys(ch)) cfg && (cfg[k] = ch[k].newValue);
    if (area === 'sync' && (ch.houseRules || ch.cardsRule || ch.cardsRuleStake || ch.roundEuros) && ov) ov.pendingTs = null;
    if (area === 'local' && ch.ohPlan) { setPlan(ch.ohPlan.newValue); lastSent = ''; }
    if (area === 'local' && ch.splitParts) { splitParts = ch.splitParts.newValue || []; if (!(pending && placedFor === pending.ts)) lastSent = ''; if (ov) updateCalc(); }
    if (area === 'local' && ch.slipTyped) { slipTyped = ch.slipTyped.newValue || []; if (ov) updateCalc(); }
    if (area === 'local' && (ch.pendingBet || ch[slotKey('bet')])) {
      if (ch.pendingBet) lastBet = ch.pendingBet.newValue || null;
      if (ch[slotKey('bet')]) ownBet = ch[slotKey('bet')].newValue || null;
      if (isMine(lastBet) && !(ownBet && ownBet.ts > lastBet.ts)) ownBet = lastBet;
      const nv = chooseBet(lastBet, ownBet) || null;
      const same = !!(nv && pending && nv.ts === pending.ts);    // the same bet, its price / fair updated live
      pending = nv;
      if (!same) { lastSent = ''; slipOdds = null; if (nv && nv.live) slipLine = null; newLive(); } else seedLive();
      applyLive();
    }
    if (area === 'local' && ch[slotKey('overlayDismissed')]) dismissedTs = ch[slotKey('overlayDismissed')].newValue || 0;
    if (area === 'local' && ch[slotKey('puts')]) puts = ch[slotKey('puts')].newValue || null;
    if (area === 'local' && ch.betLog) betLog = ch.betLog.newValue || [];
    if (area === 'local' && ch.overlayMin) minimized = !!ch.overlayMin.newValue;
    if (area === 'local' && ch.lastCopy) lastCopy = ch.lastCopy.newValue || null;
    if (area === 'local' && ch.cardPos) pos = { ...POS_DEFAULT, ...((ch.cardPos.newValue || {})[SITE] || {}) };
    if (cfg && !document.hidden) renderOverlay();
  });
  // A casa you opened yourself, on the page of the match whose bet you opened last at
  // another one: the same bet, here (its odds: this page's, never the other casa's).
  function adoptBet() {
    const l = lastBet;
    if (window !== window.top || document.hidden || !cfg || !cfg.enabled || cfg.overlay === false || !l || isMine(l) || !(l.fair > 1) || pendingAge(l) > PENDING_MAX_AGE) return;
    if (ownBet && (ownBet.from === l.ts || (pendingAge(ownBet) <= PENDING_MAX_AGE && onMatchPage(ownBet)))) return;
    if (!onMatchPage({ ...l, eventId: l.bookie === 'kambi' && bookieKey === 'kambi' ? l.eventId : null, href: null })) return;
    const ev = bookieKey === 'kambi' ? (location.href.match(/event\/(\d{6,})/) || [])[1] || null : null;
    // its own number: the same in this casa's tabs and frames, another in each casa
    const n = [...SLOT].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 97, 7) + 1;
    ownBet = { ...l, ts: l.ts + n / 100, from: l.ts, bookie: bookieKey, host: location.hostname, href: location.href, eventId: ev, searchTerms: null,
      bookName: DOMAIN_NAMES[SITE] || bookie.name || SITE, guess: true };
    chrome.storage.local.set({ [slotKey('bet')]: ownBet });
  }
  if (window === window.top) setInterval(() => { try { adoptBet(); } catch (e) { /* next time */ } }, 1000);
  // back at this casa's tab after reading another's slip: this one's odds and stake count again
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !lastSent || !pending) return;
    try { chrome.storage.local.get('bookieReading', (o) => { if (o.bookieReading && pending && o.bookieReading.pendingTs !== pending.ts && placedFor !== pending.ts) lastSent = ''; }); } catch (e) { /* orphaned */ }
  });
  // ---------- the alert's bet, live ----------
  // The card asks OddsHub (background.js) for the score and Pinnacle's chances every 2 s
  // while the page is in front, and reads the lines the page shows as soon as they change
  // (lines.js). -> the best line of the casa, now.
  let live = null;
  function newLive() {
    live = { ts: pending && pending.ts, at: 0, on: !!(pending && pending.live && pending.live.on), scores: null, scoreAt: 0, clock: '', chances: null, casa: [],
      rows: [], frames: {}, rowsAt: 0, hadRows: false, why: [], pick: null, best: null, error: '', wait: 0, busy: false, asked: 0, marked: null };
    frameFairs = null;
    showMark(null);
    seedLive();
  }
  // what «📡 Alertas» read of the bet comes with it (and again as it reads it): the card has the fair
  // odds from the start, without waiting for OddsHub, and goes on with them as long as they are recent
  function seedLive() {
    const p = pending, l = p && p.live && p.line;
    if (!live || live.ts !== (p && p.ts) || !l || !l.chances || !(l.at > live.at)) return;
    Object.assign(live, { at: l.at, chances: l.chances, casa: p.guess || p.gone || !(p.price > 1) ? live.casa : [{ hdp: p.live.hdp, odds: p.price }] });
    if (live.wait <= Date.now()) live.error = '';
    if (window === window.top) soon();
  }
  const liveOn = () => !!(pending && pending.live && live && live.ts === pending.ts && cfg && cfg.enabled && cfg.overlay !== false && forThisSite(pending) &&
    dismissedTs !== pending.ts && pendingAge(pending) <= PENDING_MAX_AGE);
  const same = (a, b) => Math.abs(a - b) < 1e-9;
  const key4 = (h) => String(Math.round(h * 4) / 4);
  const pushAt = (h) => { const c = live && live.chances && live.chances[key4(h)]; return c ? c[1] : null; };
  const comma = (v) => fmtN(v).replace('.', ',');
  // «Más 181,5», «Lakers -5,5»
  function lineName(p, hdp) {
    const L = p.live;
    if (L.market && /total/i.test(L.market)) return (L.side === 'a' ? 'Más ' : 'Menos ') + comma(hdp);
    const v = L.side === 'b' ? -hdp : hdp;
    return (L.side === 'a' ? L.home : L.away) + ' ' + (v > 0 ? '+' : '') + comma(v);
  }
  const shortName = (p, hdp) => (/total/i.test(p.live.market) ? lineName(p, hdp) : lineName(p, hdp).replace(/^.* /, ''));
  // the lines to choose from: the page's; not readable there, OddsHub's of this casa
  const fromPage = () => live.rows.length > 0;
  function rowsNow() {
    if (!live) return [];
    const src = fromPage() ? live.rows : live.casa;
    return src.map((r) => {
      const c = live.chances && live.chances[key4(r.hdp)];
      return c ? { ...r, win: c[0], push: c[1], exact: c[2], fair: (1 - c[1]) / c[0], ev: c[0] * r.odds + c[1] - 1 } : null;
    }).filter(Boolean).sort((a, b) => a.hdp - b.hdp);
  }
  const STALE = () => (live.on ? 20e3 : 90e3);
  const isStale = () => !live.at || Date.now() - live.at > STALE();
  // the line the stake is for: the slip's, the one you chose, or the best
  function lineNow() {
    if (!pending) return null;
    if (slipLine && slipLine.ts === pending.ts) return slipLine;
    if (!pending.live || !live || slipOdds) return null;
    const h = live.pick != null ? live.pick : live.best ? live.best.hdp : null;
    const r = h == null ? null : rowsNow().find((x) => same(x.hdp, h));
    return r ? { hdp: r.hdp, fair: r.fair, push: r.push } : null;
  }
  // the slip says no line: the one on the page at those odds (kept while it's the same selection)
  function lineByOdds(known) {
    if (!pending.live || !live.rows.length) return null;
    const rows = rowsNow(), mk = (r, sure) => ({ hdp: r.hdp, fair: r.fair, guess: sure });
    if (slipLine && slipLine.guess && slipLine.id === known.id) { const r = rows.find((x) => same(x.hdp, slipLine.hdp) && Math.abs(x.odds - known.odds) / known.odds < 0.06); if (r) return mk(r, true); }
    const at = rows.filter((r) => same(r.odds, known.odds));
    const r = at.find((x) => live.pick != null && same(x.hdp, live.pick)) || (at.length === 1 ? at[0] : null) || at.find((x) => same(x.hdp, pending.live.hdp))
      || rows.find((x) => live.pick != null && same(x.hdp, live.pick) && Math.abs(x.odds - known.odds) / known.odds < 0.06);
    return r ? mk(r, true) : null;
  }
  // what was read, into the bet: its fair, its line's fairs (every part of the card uses them)
  function applyLive() {
    if (!pending || !pending.live || !live || live.ts !== pending.ts || !live.chances || !(live.at > (pending.upd || 0))) return;
    const fairs = {};
    for (const [k, c] of Object.entries(live.chances)) fairs[k] = Math.round((1 - c[1]) / c[0] * 1000) / 1000;
    const own = live.casa.find((r) => same(r.hdp, pending.live.hdp)), f = fairs[key4(pending.live.hdp)];
    pending = { ...pending, upd: live.at, gone: false, fair: f || pending.fair, price: own ? own.odds : pending.price, guess: pending.guess && !own, line: pending.line ? { ...pending.line, fairs } : pending.line };
    if (slipLine && fairs[key4(slipLine.hdp)]) slipLine = { ...slipLine, fair: fairs[key4(slipLine.hdp)], push: pushAt(slipLine.hdp) };
  }
  async function askLive() {
    if (window !== window.top || document.hidden || !liveOn() || live.busy) return;
    const now = Date.now(), old = now - pending.ts > 15 * 60e3 || minimized;
    const every = placedFor === pending.ts ? 10e3 : live.on ? (old ? 4000 : 2000) : 5000;
    if (now < live.wait || now - live.asked < every) return;
    const me = live, L = pending.live;
    me.busy = true; me.asked = now;
    let r = null;
    try {
      r = await Promise.race([chrome.runtime.sendMessage({ type: 'liveBet', bet: { ...L, on: me.on, book: pending.bookName } }), new Promise((ok) => setTimeout(() => ok({ error: 'OddsHub no contesta' }), 25e3))]);
    } catch (e) { r = { error: 'Recarga esta página: la extensión se ha actualizado' }; }
    me.busy = false;
    if (me !== live) return;
    if (!r || r.error) {
      me.error = !r ? 'OddsHub no contesta' : r.limited ? 'OddsHub pide esperar un poco' : r.error;
      me.wait = Date.now() + (r && r.limited ? 8000 : 3000);
    } else {
      Object.assign(me, { error: '', wait: 0, at: r.at, on: r.on, scores: r.scores || me.scores, scoreAt: r.scoreAt, clock: r.clock, chances: r.chances, casa: r.casa });
      applyLive();
      if (document.querySelector('iframe, frame')) tellFrames({ fairs: pending.line && pending.line.fairs });
      scanLines();
    }
    renderOverlay();
  }

  // is this the match's own page (and not a list of matches)?
  const bare = (s) => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  function onMatchPage(p) {
    let url = location.href.slice(0, 600);
    try { url = decodeURI(url); } catch (e) { /* as it is */ }
    url = bare(url);
    if (p.eventId && new RegExp('(^|\\D)' + p.eventId + '(\\D|$)').test(url)) return true;
    const slug = slugOf(p.href);
    if (slug && slug.length > 10 && /-/.test(slug) && location.pathname.toLowerCase().includes(slug)) return true;
    const w = (n) => bare(n).split(/[^a-z0-9]+/).filter((x) => x.length >= 4);
    const [home, away] = p.live ? [p.live.home, p.live.away] : String(p.match || '').split(/\s+(?:v|vs\.?|-)\s+/i);
    const H = w(home), A = w(away), h = H.filter((x) => !A.includes(x)), a = A.filter((x) => !H.includes(x));
    if (!h.length || !a.length) return false;
    const has = (t) => { const s = bare(t); return h.some((x) => s.includes(x.slice(0, 6))) && a.some((x) => s.includes(x.slice(0, 6))); };
    if (has(url) || has(document.title)) return true;
    return [...document.querySelectorAll('h1, h2, [class*="scoreboard" i], [class*="event-header" i], [class*="eventheader" i], [class*="match-header" i]')].slice(0, 20)
      .some((e) => (e.textContent || '').length < 300 && has(e.textContent));
  }
  let scanTimer = null, scanCost = 0, scanAt = 0, frameFairs = null;
  function scanLines() {
    clearTimeout(scanTimer); scanTimer = null;
    if (document.hidden || !liveOn()) return;
    const top = window === window.top, L = pending.live, kind = pending.line && pending.line.kind;
    if (!kind) return;
    if (!top && !/\d[.,]\d/.test((document.body && document.body.textContent) || '')) return;
    const chances = {};
    for (const [k, f] of Object.entries((!top && frameFairs) || (pending.line && pending.line.fairs) || {})) if (f > 1) chances[k] = [1 / f, 0];
    const t0 = performance.now();
    let rows = [], why = [];
    if (!top || onMatchPage(pending)) ({ rows, why } = OHLines.scan({ kind, side: L.side, hdp: L.hdp, market: L.market, home: L.home, away: L.away, chances: (top && live.chances) || chances, casa: live.casa }));
    scanCost = performance.now() - t0; scanAt = Date.now();
    live.why = why; live.els = rows;
    if (!top) {
      const plainRows = rows.map(({ hdp, odds, other }) => ({ hdp, odds, other }));
      const k = JSON.stringify(plainRows);
      if (k !== live.sentRows || (plainRows.length && scanAt - (live.sentAt || 0) > 2500)) { live.sentRows = k; live.sentAt = scanAt; chrome.runtime.sendMessage({ type: 'linesFrame', rows: plainRows, ts: pending.ts }).catch(() => {}); }
      return;
    }
    mergeRows();
  }
  // Paf and Speedybet: the match's lines with their slider are in a folded section («Partido»).
  // Unfolded once for each bet: if you fold it again, it stays so.
  let unfolded = null, opening = null;
  function unfold(kind, market) {
    const key = pending.ts + '|' + location.href;
    if (unfolded === key || !kind || !onMatchPage(pending)) return;
    if (baseDomain(location.hostname) === 'winamax.es') {     // the list instead of the slider, and all of it
      const w = OHLines.winamax({ kind, market }), was = opening && opening.key === key ? opening : null;
      if (!w) return;
      if (!was) opening = { key, did: [], at: Date.now() };
      if (w.step && !opening.did.includes(w.step)) {
        opening.did.push(w.step); opening.at = Date.now();
        w.el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window }));
      } else if (opening.did.includes('más') || Date.now() - opening.at > 1500) unfolded = key;
      return;
    }
    const s = OHLines.section({ kind, market });
    if (!s) return;
    unfolded = key;
    if (!s.open) s.button.click();
  }
  // a line chosen in the card that isn't in view: its slider is moved there (unfolding its
  // section if you had folded it); done when the page shows that line
  let going = null;                                     // { ts, hdp, until, tries, at }
  function goToLine() {
    const g = going;
    if (!g) return;
    if (!liveOn() || g.ts !== pending.ts || live.pick == null || !same(live.pick, g.hdp)) { going = null; return; }
    const row = live.rows.find((r) => same(r.hdp, g.hdp));
    if (row && !row.far) { going = null; live.stuck = null; markLine(g.hdp, true, true); renderOverlay(); return; }
    if (Date.now() > g.until) { going = null; live.stuck = g.hdp; renderOverlay(); return; }
    if (!row || Date.now() < g.at) return;
    const want = { kind: pending.line && pending.line.kind, market: pending.live.market }, s = OHLines.slider(want);
    g.at = Date.now() + 900;
    if (!s) { const sec = OHLines.section(want); if (sec && !sec.open && !g.opened) { g.opened = true; g.at = Date.now() + 200; sec.button.click(); } return; }
    if (g.tries++ < 3) { OHLines.slide(s.input, row.at); soon(); }
  }
  // Paf and Speedybet (Kambi) show one line, with a slider for the others: all of them, asked
  // to where their page gets them (public odds, nothing of your account; 4 KB each time)
  const KAMBI = { 'paf.es': 'pafes', 'speedybet.es': 'pafspeedybetes' };
  async function askCasa() {
    const op = KAMBI[baseDomain(location.hostname)];
    if (!op || window !== window.top || document.hidden || !liveOn() || !live.chances || live.casaBusy || !onMatchPage(pending)) return;
    const now = Date.now(), slow = now - pending.ts > 15 * 60e3 || minimized || placedFor === pending.ts;
    if (now < (live.casaWait || 0) || now - (live.casaAsked || 0) < (live.on ? (slow ? 8000 : 3000) : 10e3)) return;
    const id = (location.href.match(/event\/(\d{6,})/) || [])[1] || pending.eventId;
    if (!id) return;
    const me = live, L = pending.live, kind = pending.line && pending.line.kind;
    me.casaBusy = true; me.casaAsked = now;
    try {
      const r = await fetch('https://eu-offering-api.kambicdn.com/offering/v2018/' + op + '/betoffer/event/' + id + '.json?lang=es_ES&market=ES&includeParticipants=false',
        { credentials: 'omit', referrerPolicy: 'no-referrer', cache: 'no-store', signal: AbortSignal.timeout(6000) });
      if (!r.ok) throw new Error('→ ' + r.status);
      me.casaAll = { asked: now, data: await r.json(), kind, L };
      me.casaError = ''; me.casaBack = 0;
    } catch (e) {
      me.casaError = String((e && e.message) || e);
      me.casaBack = Math.min((me.casaBack || 5000) * 2, 120e3);
      me.casaWait = Date.now() + me.casaBack;
    }
    me.casaBusy = false;
    if (me === live) scanLines();
  }
  // those of them that aren't on the page
  function hiddenRows(shown) {
    if (shown.length) live.goneAt = 0; else live.goneAt = live.goneAt || Date.now();
    const c = live.casaAll;
    if (!c || Date.now() - c.asked > (live.on ? 12e3 : 25e3)) return [];
    // nothing on the page: it may have just closed; only what was asked after that
    if (!shown.length && c.asked < live.goneAt + 1500) return [];
    const all = OHLines.kambi(c.data, { kind: c.kind, side: c.L.side, market: c.L.market, home: c.L.home, away: c.L.away, chances: live.chances });
    // the page already moved on from it: wait for the next one
    if (shown.some((r) => { const x = all.find((y) => same(y.hdp, r.hdp)); return x && Math.abs(x.odds - r.odds) / r.odds > 0.06; })) return [];
    return all.filter((r) => !shown.some((x) => same(x.hdp, r.hdp))).map((r) => ({ ...r, far: true }));
  }
  // the page's own lines, else those of the frame with most of them
  function mergeRows() {
    let rows = (live.els || []).map(({ hdp, odds, other }) => ({ hdp, odds, other }));
    if (!rows.length && onMatchPage(pending)) for (const [id, f] of Object.entries(live.frames)) {
      if (Date.now() - f.at > 7000) { delete live.frames[id]; continue; }
      if (f.rows.length > rows.length) rows = f.rows;
    }
    rows = rows.concat(hiddenRows(rows)).sort((a, b) => a.hdp - b.hdp);
    // a page redrawing itself: empty for a moment isn't closed
    if (rows.length) live.emptyAt = 0;
    else if (live.rows.length) { live.emptyAt = live.emptyAt || Date.now(); if (Date.now() - live.emptyAt < 1000) { setTimeout(soon, 300); return; } }
    const k = JSON.stringify(rows);
    if (rows.length) { live.hadRows = true; live.rowsAt = Date.now(); live.lastRows = rows; }
    if (k === live.rowsKey) return;
    live.rowsKey = k; live.rows = rows;
    renderOverlay();
  }
  // the page changed: read again at once (never more than an eighth of the time)
  const soon = () => { if (!scanTimer) scanTimer = setTimeout(scanLines, Math.max(120, scanAt + scanCost * 8 - Date.now())); };
  if (document.body) new MutationObserver(() => { if (pending && pending.live && !document.hidden) soon(); }).observe(document.body, { childList: true, subtree: true, characterData: true });

  const farTxt = (r) => (live.stuck != null && same(live.stuck, r.hdp) ? 'mueve tú el slider' : going && same(going.hdp, r.hdp) ? 'moviendo el slider…' : 'púlsala y muevo el slider');
  function drawLive() {
    const p = pending, rows = rowsNow(), min = (r) => evMinOf(p, r.odds) / 100, stale = isStale();
    const closed = !fromPage() && live.hadRows;           // it was reading them: the casa has closed the market (or you left it)
    const usable = !stale && !closed;
    const best = usable ? rows.filter((r) => r.ev >= min(r) - 1e-9).sort((a, b) => b.ev - a.ev)[0] || null : null;
    live.best = best;
    const slip = slipLine && slipLine.ts === p.ts ? slipLine.hdp : null, mine = slip != null ? slip : live.pick;
    const show = closed && live.lastRows ? live.lastRows.map((r) => ({ ...r, ev: ((live.chances || {})[key4(r.hdp)] || [0, 0])[0] * r.odds + ((live.chances || {})[key4(r.hdp)] || [0, 0])[1] - 1 })) : rows;
    let say = '', warn = false;
    if (live.error && stale) { say = live.error; warn = true; }
    else if (!live.at) say = '';
    else if (stale) { say = 'Datos viejos: espera a que se actualicen'; warn = true; }
    else if (closed) { say = 'La casa tiene el mercado cerrado o no está a la vista'; warn = true; }
    else if (!rows.length) { say = onMatchPage(p) ? 'No veo las líneas en la página: abre ' + (/total/i.test(p.live.market) ? 'el total' : 'el hándicap') : 'Abre el partido para leer sus líneas'; }
    else if (!fromPage()) { say = (onMatchPage(p) ? 'No puedo leer las líneas de la página' : 'Abre el partido para leer sus líneas') + '. Estas son las de OddsHub'; warn = !!best; }
    else if (!best) say = 'Ninguna línea llega al ' + evMinOf(p) + ' % de EV ahora';
    ov.live.draw({ home: p.live.home, away: p.live.away, scores: live.scores || p.live.scores, scoreAt: live.on ? live.scoreAt : 0, clock: live.clock || p.live.clock, on: live.on, at: live.at,
      say, warn, dim: !!(live.at && !usable),
      rows: show.map((r) => {
        const s = usable && r.fair && p.rule ? alertStake(r.odds, p.rule, r) : null;
        const b = !!best && same(best.hdp, r.hdp), me = mine != null && same(mine, r.hdp);
        return { hdp: r.hdp, name: shortName(p, r.hdp), odds: r.odds, ev: r.ev, money: s && s.euros != null ? s.copyText + ' €' : '', ok: r.ev >= min(r) - 1e-9, best: b, pick: me,
          tag: b && !fromPage() ? 'La mejor según OddsHub' : b ? (slip != null && me ? 'Apuesta a esta · en tu boleto' : r.far ? 'Apuesta a esta · ' + farTxt(r) : 'Apuesta a esta') : me ? (slip != null ? 'En tu boleto' : r.far ? 'Elegida por ti · ' + farTxt(r) : 'Elegida por ti') : '',
          title: r.fair ? 'Justa ' + comma(r.fair) + (r.exact ? ' (Pinnacle tiene esta línea)' : ' (calculada con las líneas de Pinnacle)') : '' };
      }) });
    // no line worth it: the one you opened, as with OddsHub's bets (the card says it has no value)
    const h = live.over != null ? live.over : mine != null ? mine : best ? best.hdp : placedFor !== p.ts ? p.live.hdp : null;
    // the page goes to it once (and to the first one with value, if it comes later); not with the bet
    // in the slip, nor to a line you chose or point at, nor while Winamax's list is being opened
    const page = location.href + (best ? '|best' : ''), busy = opening && opening.key === p.ts + '|' + location.href && unfolded !== opening.key;
    const go = !busy && live.went !== page && live.went !== location.href + '|best' && h != null && live.over == null && mine == null && slipOdds == null && live.rows.some((r) => same(r.hdp, h));
    if (go) live.went = page;
    if (h !== live.marked || go) markLine(h, go, true);
  }
  // a line clicked in the card: its stake, and the page goes to it (you press it there)
  function pickLine(hdp) {
    const far = live.rows.some((r) => r.far && same(r.hdp, hdp));
    live.pick = live.pick != null && same(live.pick, hdp) && !far ? null : hdp;
    live.stuck = null;
    going = far ? { ts: pending.ts, hdp, until: Date.now() + 5000, tries: 0, at: 0 } : null;
    if (ov) { ov.edited = false; ov.fairKey = null; }
    live.over = null;
    markLine(live.pick != null ? hdp : null, live.pick != null, true);
    goToLine();
    renderOverlay();
  }
  function tellFrames(m) { chrome.runtime.sendMessage({ type: 'linesMark', key: live.marked, ...m }).catch(() => {}); }
  // frames the line on the casa's page: nothing there is pressed or changed
  let mark = null;
  function markLine(hdp, scroll, set) {
    if (!live) return;
    if (!set && window === window.top) { live.over = hdp; if (hdp == null && ov) { drawLive(); return; } }
    live.marked = hdp;
    showMark(hdp, scroll);
    if (window === window.top && document.querySelector('iframe, frame') && pending && pending.live) tellFrames({ scroll });
  }
  // where a line is on the page; one that isn't in view: the slider to move
  function placeOf(hdp) {
    if (hdp == null) return null;
    const row = (live.els || []).find((r) => same(r.hdp, hdp));
    if (row) return row;
    const L = pending && pending.live, el = L && live.rows.some((r) => r.far && same(r.hdp, hdp)) && OHLines.slider({ kind: pending.line && pending.line.kind, market: L.market });
    return el ? { el: el.box } : null;
  }
  function showMark(hdp, scroll) {
    const row = placeOf(hdp);
    if (!row) {
      if (mark) mark.host.style.display = 'none';
      const near = scroll && hdp != null && (live.els || [])[0];        // not in view: to its market
      if (near) near.el.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
      return;
    }
    frameOn(() => (live && live.marked != null && liveOn() && placeOf(live.marked) || {}).el, scroll);
  }
  // the green frame: follows get()'s element while there is one
  function frameOn(get, scroll) {
    const row = { el: get() };
    if (!row.el) return;
    if (!mark) {
      const host = document.createElement('div');
      host.style.cssText = 'all:initial;position:fixed;inset:0;pointer-events:none;z-index:2147483646';
      const root = host.attachShadow({ mode: 'closed' });
      root.innerHTML = '<style>div{position:fixed;border:2px solid #3ecf8e;border-radius:6px;box-shadow:0 0 0 4px rgba(62,207,142,.3)}div.p{animation:p .6s ease-out 2}@keyframes p{0%{box-shadow:0 0 0 0 rgba(62,207,142,.8)}100%{box-shadow:0 0 0 16px rgba(62,207,142,0)}}@media (prefers-reduced-motion:reduce){div.p{animation:none}}</style><div></div>';
      mark = { host, box: root.querySelector('div'), on: false };
    }
    mark.get = get;
    if (!mark.host.isConnected) document.documentElement.append(mark.host);
    mark.host.style.display = '';
    if (scroll) { row.el.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); mark.box.classList.remove('p'); void mark.box.offsetWidth; mark.box.classList.add('p'); }
    if (mark.on) return;
    mark.on = true;
    const step = () => {
      const r = { el: mark.get() };
      if (!r.el || !r.el.isConnected) { mark.on = false; mark.host.style.display = 'none'; return; }
      const b = r.el.getBoundingClientRect();
      Object.assign(mark.box.style, { left: b.left - 4 + 'px', top: b.top - 4 + 'px', width: b.width + 4 + 'px', height: b.height + 4 + 'px', display: b.width ? '' : 'none' });
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg || !live || !pending || !pending.live) return;
    if (msg.type === 'linesTop' && window === window.top && msg.ts === pending.ts) { live.frames[msg.frame] = { rows: msg.rows || [], at: Date.now() }; mergeRows(); }
    if (msg.type === 'linesMark' && window !== window.top) { if (msg.fairs) frameFairs = msg.fairs; live.marked = msg.key; showMark(msg.key, msg.scroll); }
  });
  setInterval(() => {
    askLive();
    askCasa();
    if (window === window.top && !document.hidden && liveOn()) { if (live.at) unfold(pending.line && pending.line.kind, pending.live.market); goToLine(); }
    if (!liveOn() && spotEl()) return;
    if (!liveOn() || document.hidden) { if (mark) mark.host.style.display = 'none'; return; }
    if (Date.now() - scanAt > 2000) soon();                 // what changes without changing the page (a tab shown, its address)
    if (window === window.top && live.marked != null && (!mark || !mark.on)) showMark(live.marked, false);
  }, 250);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && live) { live.asked = 0; askLive(); soon(); } });

  // ---------- a bet opened from OddsHub: its option framed on the page ----------
  // As the alerts' ones, with what OddsHub's row says («Over 2.5», «Lakers -5.5», «Monaco to win»):
  // only that line, in that market and near its fair odds; not sure, no frame. PokerStars' cards
  // have their own (findCardsMarket).
  let spot = { key: '', want: null, el: null, why: [], at: 0, cost: 0, went: '' };
  const spotOn = () => !!(pending && !pending.live && pending.bet && pending.fair > 1 && cfg && cfg.enabled && cfg.overlay !== false && !document.hidden && forThisSite(pending) &&
    placedFor !== pending.ts && dismissedTs !== pending.ts && pendingAge(pending) <= PENDING_MAX_AGE && !cardsTarget(pending));
  const spotEl = () => (spotOn() && spot.key.startsWith(pending.ts + '|') && spot.el && spot.el.isConnected ? spot.el : null);
  function spotWant(p) {
    // (from «Track bet» the market comes behind the bet: «Lakers -5.5 · Spread»)
    const [bet, ...more] = String(p.bet).split(' · '), b = OHCheck.parseBet(bet, [p.market, ...more].filter(Boolean).join(' '), p.match);
    if (b.why) return { why: b.why };
    const [home, away] = String(p.match).split(/\s+(?:vs?\.?|@|-)\s+/i);
    const w = { exact: true, tol: 0.1, home, away, period: b.period, stat: b.stat, team: b.team, unit: b.unit, reg: b.reg, fair: p.fair, price: p.price, market: b.period === 'H1' ? 'HT' : '' };
    if (b.kind === 'ML' || b.kind === 'DNB') return { ...w, kind: 'win', pick: b.pick, dnb: b.kind === 'DNB' };
    const hdp = b.kind === 'SPREAD' && b.pick === 'away' ? -b.line : b.line;
    return { ...w, kind: b.kind === 'TOTAL' ? 'total' : 'spread', side: b.pick === 'over' || b.pick === 'home' ? 'a' : 'b', hdp, plain: !b.stat && !b.team && !b.unit && (!b.period || b.period === 'H1'),
      chances: { [key4(hdp)]: [1 / p.fair, 0] }, casa: p.price > 1 ? [{ hdp, odds: p.price }] : [] };
  }
  function findSpot() {
    if (!spotOn()) { spot.el = null; return; }
    if (Date.now() - spot.at < Math.max(600, spot.cost * 8)) return;
    const key = [pending.ts, pending.fair, pending.price].join('|');
    if (spot.key !== key) Object.assign(spot, { key, want: spotWant(pending), el: null });
    const w = spot.want, top = window === window.top;
    if (w.why) { spot.why = [{ hdp: '', odds: '', why: w.why }]; return; }
    const t0 = performance.now();
    let r = { rows: [], why: [] };
    if (top ? onMatchPage(pending) : bothTeams(w)) {
      if (top && w.plain) unfold(w.kind, w.market);
      r = w.kind === 'win' ? OHLines.winner(w) : OHLines.scan(w);
      // one line in view and a slider for the others (Paf, Speedybet): the slider
      if (!r.rows.length && w.plain) { const s = OHLines.slider(w); if (s) r.rows = [{ el: s.box }]; }
    } else r.why = [{ hdp: '', odds: '', why: 'no reconozco la página del partido' }];
    spot.cost = performance.now() - t0; spot.at = Date.now(); spot.why = r.why;
    spot.el = r.rows.length ? r.rows[0].el : null;
    if (!spot.el) return;
    // to it, once for each bet and page; not with the bet in the slip already
    const page = pending.ts + '|' + location.href, go = spot.went !== page && slipOdds == null;
    spot.went = page;
    if (go || !mark || !mark.on) frameOn(spotEl, go);
  }
  function bothTeams(w) {
    const tx = bare((document.body && document.body.textContent) || ''), has = (n) => bare(n).split(/[^a-z0-9]+/).some((x) => x.length >= 4 && tx.includes(x));
    return /\d[.,]\d/.test(tx) && has(w.home) && has(w.away);
  }
  setInterval(() => { try { findSpot(); } catch (e) { spot.el = null; } }, 300);

  setInterval(tick, 700);
  // Copying needs a focused window: send the figure again when it gets focus.
  window.addEventListener('focus', () => { lastSent = ''; tick(); });
})();
