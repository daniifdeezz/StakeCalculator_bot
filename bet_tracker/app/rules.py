"""Reading a copied history without the AI: one rule per casa.

A ticket is read here only when EVERY line of it is one the rule knows, the
money adds up (odds × stake = what it paid) and, where the page prints the
final score, the score gives the printed result. Anything else (a combined
bet, a cash-out with lines not seen before, a market whose sport isn't
certain…) is not guessed: that ticket goes to the AI, as all of them did.

read(text) -> (bets as extract() returns them, the text left for the AI)."""

import logging
import re
from difflib import SequenceMatcher

from .betlogic import norm_text

log = logging.getLogger("bettracker")
MONTHS = {m: i for i, m in enumerate("ene feb mar abr may jun jul ago sep oct nov dic".split(), 1)}


class Unknown(Exception):
    """A ticket this rule can't account for."""


def need(ok, why="?"):
    if not ok:
        raise Unknown(why)
    return ok


class Lines:
    """The ticket's lines, taken in order."""

    def __init__(self, lines):
        self.l, self.i = lines, 0

    def peek(self, k=0):
        return self.l[self.i + k] if self.i + k < len(self.l) else ""

    def next(self):
        need(self.i < len(self.l), "faltan líneas")
        self.i += 1
        return self.l[self.i - 1]

    def take(self, rx, why=None):
        m = re.fullmatch(rx, self.peek(), re.I)
        need(m, "%s: «%s»" % (why or rx, self.peek()))
        self.i += 1
        return m

    def maybe(self, rx):
        m = re.fullmatch(rx, self.peek(), re.I)
        if m:
            self.i += 1
        return m

    def rest(self):
        return self.l[self.i:]


NUM = r"\d+(?:[.,]\d+)?"
EUR = r"(\d{1,3}(?:\.\d{3})+,\d{2}|\d+[.,]\d{2})\s*€"


def money(s):
    return float(re.sub(r"[.,](?=.*[.,])", "", s).replace(",", "."))


def num(s):
    return float(s.replace(",", "."))


def show(x):
    return "%g" % x


def pays(status, odds, stake, payout):
    """What was paid is what this result pays (odds are printed cut to two decimals)."""
    if status == "won":
        return abs(payout - odds * stake) <= 0.011 * stake + 0.02
    if status == "lost":
        return payout == 0
    if status == "void":
        return abs(payout - stake) <= 0.01
    return status == "cashout" and payout > 0


def _squash(name):
    words = [w for w in norm_text(name).split() if w not in ("fc", "cf", "cd", "sc", "ac", "bc", "club")]
    return "".join(words) or norm_text(name).replace(" ", "")


def side_named(name, home, away):
    """home / away: the team `name` is («Kasem Bundit Uni U21» in «Kasembundit
    University FC U21 - Kanchanaburi Power FC U21»). Unknown when not clear."""
    n, h, a = _squash(name), _squash(home), _squash(away)
    if n == h != a:
        return "home"
    if n == a != h:
        return "away"
    x, y = (SequenceMatcher(None, n, t).ratio() for t in (h, a))
    need(max(x, y) >= 0.7 and abs(x - y) >= 0.25, "equipo «%s»" % name)
    return "home" if x > y else "away"


def check_score(market, side, line, status, score):
    """The final score gives the printed result (won / lost only)."""
    if status not in ("won", "lost"):
        return
    h, a = score
    if market == "MATCH_1X2":
        won = side == ("home" if h > a else "away" if a > h else "draw")
    elif market == "ASIAN_HANDICAP":                    # on a whole line, Betfair's: a push loses
        won = (h - a if side == "home" else a - h) + line > 0
    else:
        won = h + a > line if side == "over" else h + a < line
    need(won == (status == "won"), "el marcador %d-%d no da %s" % (h, a, status))


def ticket(**kw):
    return dict({"sport": None, "competition": None, "kickoff": None, "is_live": False, "line": None, "home_handicap": None,
                 "currency": "EUR", "is_freebet": False, "is_parlay": False, "legs": [], "confidence": 1.0, "doubts": None}, **kw)


# ── Betfair ─────────────────────────────────────────────────────────────

BF_STATUS = {"ganada": "won", "perdida": "lost", "nula": "void", "anulada": "void", "reembolsada": "void",
             "apuesta retirada": "cashout", "cash out": "cashout", "cashout": "cashout"}
BF_REF = r"O/\d{6,}/\d+"
BF_DATE = r"(\d{1,2}) de ([a-záéíóú]+) de (\d{4}) a las (\d{1,2}):(\d{2})"


def _bf_date(m):
    month = need(MONTHS.get(m.group(2)[:3].lower()), "mes")
    return "%s-%02d-%02d %02d:%s" % (m.group(3), month, int(m.group(1)), int(m.group(4)), m.group(5))


def _bf_market(market, sel, home, away, score):
    """{sport, market_type, team_side, line, selection} of a Betfair market. The page
    doesn't print the sport: only markets that belong to one are read."""
    mk, total = norm_text(market), sum(score)
    football = dict(sport="Football")
    ou = re.fullmatch(r"(m[aá]s|menos)\s+(?:de\s+)?\+?(\d+[.,]5)(?:\s+(?:goles|puntos))?", sel, re.I)
    if ou:
        side, line = ("over" if ou.group(1).lower() != "menos" else "under"), num(ou.group(2))
        what = "%s de %s" % ("Más" if side == "over" else "Menos", show(line))
        said = re.fullmatch(r"(?:equipo (local|visitante) - )?m[aá]s/menos de (%s) goles" % NUM, market, re.I)
        if said:
            need(num(said.group(2)) == line and total <= 15, "línea")
            if not said.group(1):
                check = ("TOTAL", side, line, score)
                return dict(football, market_type="TOTAL", team_side=side, line=line, selection=what), check
            local = said.group(1).lower() == "local"
            return (dict(football, market_type="TEAM_TOTAL", team_side=side, line=line, selection="%s %s" % (home if local else away, what)),
                    ("TOTAL", side, line, (score[0 if local else 1], 0)))
        need(mk == "total de puntos prorroga incluida" and line >= 100 and min(score) >= 30, "mercado «%s»" % market)
        return dict(sport="Basketball", market_type="TOTAL", team_side=side, line=line, selection=what), ("TOTAL", side, line, score)
    if mk == "handicap resultado del partido":
        m = need(re.fullmatch(r"(.+?) ([+-]%s)" % NUM, sel), "hándicap")
        side, line = side_named(m.group(1), home, away), num(m.group(2))
        need(total <= 15 and line == int(line), "hándicap")
        return dict(football, market_type="ASIAN_HANDICAP", team_side=side, line=line, selection=sel), ("ASIAN_HANDICAP", side, line, score)
    need(mk in ("cuotas de partido", "descanso") and total <= 15, "mercado «%s»" % market)
    side = "draw" if norm_text(sel) in ("empate", "el empate") else side_named(sel, home, away)
    if mk == "descanso":                                # who leads at half time: the final score says nothing
        return dict(football, market_type="OTHER", team_side=side, selection="%s (descanso)" % sel), None
    return dict(football, market_type="MATCH_1X2", team_side=side, selection=sel), ("MATCH_1X2", side, None, score)


def betfair(lines):
    """A single, settled and with its details open."""
    t = Lines(lines)
    printed = t.next()
    status = need(BF_STATUS.get(printed.lower()), "estado «%s»" % printed)
    odds = num(t.take(r"Simple @ (%s)" % NUM, "no es una simple").group(1))
    sel = t.next()
    t.take("Cantidad apostada")
    stake = money(t.take(EUR, "importe").group(1))
    t.take("Devoluciones")
    payout = money(t.take(EUR, "devoluciones").group(1))
    t.take("Ocultar información de selección")
    need(t.next() == sel, "dos selecciones")
    market = t.next()
    need(num(t.take(r"@ (%s)" % NUM).group(1)) == odds, "dos cuotas")
    inside = need(BF_STATUS.get(t.next().lower()), "estado de la selección")
    need(inside == status or status == "cashout", "dos estados")
    if t.maybe(r"\d{1,3}"):                             # two loose numbers over the teams (not the score)
        t.take(r"\d{1,3}")
    teams = t.next().split(" - ")
    if len(teams) == 1:
        teams.append(t.next())
    need(len(teams) == 2 and all(re.search(r"[^\W\d_]{2}", x) and "@" not in x for x in teams), "equipos")
    home, away = (x.strip() for x in teams)
    t.take("FIN")
    score = tuple(int(t.take(r"\d{1,3}").group()) for _ in "ha")
    t.take("ID de Apuesta")
    ref = t.take(BF_REF, "referencia").group()
    t.take("Realizada")
    placed = _bf_date(t.take(BF_DATE, "fecha"))
    t.take("Asentadas?")
    t.take(BF_DATE, "fecha")
    need(pays(status, odds, stake, payout), "el cobro no cuadra")
    b, check = _bf_market(market, sel, home, away, score)
    if check:
        check_score(*check[:3], status, check[3])
    return ticket(bookmaker="Betfair", ticket_id=ref, placed_at=placed, event="%s vs %s" % (home, away), home=home, away=away,
                  market_raw=market, odds=odds, stake=stake, status=status, status_raw=printed, payout=payout, **b), t.rest()


# ── Retabet ─────────────────────────────────────────────────────────────

RT_STATUS = {"premiado": "won", "no premiado": "lost", "activo": "pending"}
RT_SPORTS = {"Fútbol": "Football", "Fútbol Sala": "Futsal", "Baloncesto": "Basketball", "Balonmano": "Handball", "Tenis": "Tennis",
             "Tenis de mesa": "Table tennis", "Voleibol": "Volleyball"}
RT_DATE = r"(\d{2})/(\d{2})/(\d{4}) - (\d{2}:\d{2})"
# Copied from the page, what is side by side comes together: "No premiado23/12/2026 -
# 18:09Nº de boleto: 745939079", "LiveBaloncestoFIBA Europe Cup", "Importe apostado16,00 €"
RT_GLUED = (re.compile(r"([^\W\d_][^\W\d_ ]*(?: premiado)?)(%s)(N[º°o]\.? de boleto: \d{5,})" % RT_DATE, re.I),
            re.compile(r"(Live|LIVE)?(%s)(?=[^\Wa-zà-ÿ]|\d)(.+)" % "|".join(sorted(RT_SPORTS, key=len, reverse=True))),
            re.compile(r"(Importe apostado|Ganancia(?: máxima)?|CASH OUT)(\d.*)", re.I))


def _rt_lines(lines):
    out = []
    for l in lines:
        l = re.sub(r"^[*•] ", "", l)
        l = re.sub(r"^\[(.*)\]\(https?://\S+\)$", r"\1", l)            # (a link, copied as markdown)
        a, b, c = (rx.fullmatch(l) for rx in RT_GLUED)
        out += [a.group(1), a.group(2), a.group(7)] if a else [x for x in b.groups() if x] if b else list(c.groups()) if c else [l]
    return out


def _rt_date(m):
    return "%s-%s-%s %s" % (m.group(3), m.group(2), m.group(1), m.group(4))


def _rt_pick(market, sel, home, away):
    half = re.fullmatch(r"([12]º tiempo): (.+)", market, re.I)
    mk = norm_text(half.group(2) if half else market)
    ou = re.fullmatch(r"([+-]) de (%s)" % NUM, sel)
    if ou and mk in ("mas menos goles", "mas menos puntos"):
        line = num(ou.group(2))
        return dict(market_type="OTHER" if half else "TOTAL" if line * 2 == int(line * 2) else "ASIAN_TOTAL",
                    team_side="over" if ou.group(1) == "+" else "under", line=line,
                    selection="%s de %s%s" % ("Más" if ou.group(1) == "+" else "Menos", show(line), " (%s)" % half.group(1) if half else ""))
    need(not half, "mercado «%s»" % market)
    if mk in ("ganador partido", "1 x 2") and sel in ("1", "X", "2"):
        return dict(market_type="MATCH_1X2", team_side={"1": "home", "X": "draw", "2": "away"}[sel],
                    selection={"1": home, "X": "Empate", "2": away}[sel])
    m = re.fullmatch(r"(.+) \(([+-]?%s)\)" % NUM, sel)
    need(m and mk == "handicap" and m.group(1) in (home, away) and home != away, "mercado «%s»" % market)
    line = num(m.group(2))
    return dict(market_type="ASIAN_HANDICAP", team_side="home" if m.group(1) == home else "away", line=line,
                selection="%s %+g" % (m.group(1), line))


def retabet(lines):
    """A ticket on one match, open or settled."""
    t = Lines(_rt_lines(lines))
    printed = t.next()
    status = need(RT_STATUS.get(printed.lower()), "estado «%s»" % printed)
    placed = _rt_date(t.take(RT_DATE, "fecha"))
    ref = t.take(r"N[º°o]\.? de boleto: (\d{5,})", "boleto").group(1)
    live = bool(t.maybe("LIVE"))
    sport = need({norm_text(k): v for k, v in RT_SPORTS.items()}.get(norm_text(t.next())), "deporte «%s»" % t.l[t.i - 1])
    league = t.next()
    kickoff = _rt_date(t.take(RT_DATE, "fecha del partido"))
    teams = t.next().split(" - ")
    need(len(teams) == 2, "equipos")
    home, away = (x.strip() for x in teams)
    m = t.take(r"(.+?): ([^:]+)", "mercado")
    market, sel = m.group(1), m.group(2)
    came = t.take(r"Resultado: (.+)", "resultado").group(1)
    odds = num(t.take(r"Cuota: (%s)" % NUM).group(1))
    if status == "pending" and t.maybe(r"Cash Out: Vende tu boleto.*"):              # what it offers now: not a cash-out
        t.take("CASH OUT")
        t.take(EUR)
    t.take("Importe apostado")
    stake = money(t.take(EUR, "importe").group(1))
    t.take("Ganancia" if status == "won" else "Ganancia máxima")      # not won: what it would pay
    payout = money(t.take(EUR, "ganancia").group(1))
    need(pays("won", odds, stake, payout), "el cobro no cuadra")
    need(came == "-" if status == "pending" else (came == sel) == (status == "won"), "el resultado no da %s" % status)
    return ticket(bookmaker="Retabet", ticket_id=ref, placed_at=placed, kickoff=kickoff, sport=sport, competition=league, is_live=live,
                  event="%s vs %s" % (home, away), home=home, away=away, market_raw=market, odds=odds, stake=stake,
                  status=status, status_raw=printed, payout={"won": payout, "lost": 0.0}.get(status),
                  **_rt_pick(market, sel, home, away)), t.rest()


# ── Paf, Speedybet (Kambi) ──────────────────────────────────────────────

KB_STATUS = {"ganada": "won", "perdida": "lost", "nula": "void", "pendiente": "pending"}
KB_LEGS = {"sencilla": 1, "doble": 2, "triple": 3, "cuádruple": 4, "quíntuple": 5, "séxtuple": 6, "séptuple": 7, "óctuple": 8}
# (bets on several games print the odds below, "Cuotas: 27.79")
KB_HEAD = r"(%s) ?(?:@ ?\(?(%s)\)?)? ?•? ?(%s)s?" % ("|".join(KB_LEGS), NUM, "|".join(KB_STATUS))
KB_SKI = re.compile(r"\b(?:slalom|eslalom|super ?-?g|descenso|downhill|combinada alpina)\b.*\b(?:fis|copa del mundo|world cup)\b", re.I)
NFL = re.compile(r"\b(?:cardinals|falcons|ravens|bills|panthers|bears|bengals|browns|cowboys|broncos|lions|packers|texans|colts|jaguars|"
                 r"chiefs|raiders|chargers|rams|dolphins|vikings|patriots|saints|giants|jets|eagles|steelers|49ers|seahawks|buccaneers|"
                 r"titans|commanders)\b", re.I)


def _kb_leg(market, sel, under):
    """One selection: {sport, event, home, away, market_type, team_side, line, selection}.
    The page doesn't print the sport: None when the market is of more than one."""
    mk = norm_text(re.sub(r"\(Resuelta usando [^)]*\)", "", market, flags=re.I))
    m = re.fullmatch(r"(.+?) \((.+)\)", sel)
    if mk == "mejor posicion final":                    # two racers, who ends better; under it, the race
        pair = need(m, "carrera").group(2).split(" - ")
        need(len(pair) == 2 and pair.count(m.group(1)) == 1 and KB_SKI.search(under), "carrera")
        return dict(sport="Winter sports", competition=under, home=pair[0], away=pair[1], market_type="MATCH_1X2",
                    team_side="home" if m.group(1) == pair[0] else "away", line=None, selection=m.group(1))
    pair = under.split(" - ")
    need(len(pair) == 2 and all(pair) and pair[0] != pair[1], "equipos")
    b = dict(home=pair[0], away=pair[1])
    ou = re.fullmatch(r"(?:(.+) - )?(Más|Menos) de (%s)" % NUM, sel, re.I)
    if ou:
        who, line = ou.group(1), num(ou.group(3))
        what = "%s de %s" % (ou.group(2).capitalize(), show(line))
        b.update(line=line, team_side="over" if ou.group(2).lower() != "menos" else "under", sport="Football", market_type="OTHER")
        shots = {"disparos del jugador": "tiros", "disparos a puerta del jugador": "tiros a puerta"}.get(mk)
        if who:
            return dict(b, market_type="PLAYER_PROP", selection="%s %s %s" % (who, what, need(shots, "mercado «%s»" % market)))
        if mk == "total de tiros":
            return dict(b, selection=what + " tiros")
        of = re.fullmatch(r"Total de (Tiros de Esquina a favor|goles) de (.+)", market, re.I)
        if of:
            need(of.group(2) in pair, "equipo")
            goals = of.group(1).lower() == "goles"
            if goals and line > 5.5:
                b["sport"] = None
            return dict(b, market_type="TEAM_TOTAL" if goals else "OTHER", selection="%s %s%s" % (of.group(2), what, "" if goals else " córners"))
        if mk == "total de goles":
            if line > 5.5:                              # (handball, futsal: more goals)
                b["sport"] = None
            return dict(b, market_type="TOTAL" if line * 2 == int(line * 2) else "ASIAN_TOTAL", selection=what)
        need(mk == "total de puntos prorroga incluida" and line >= 100, "mercado «%s»" % market)
        return dict(b, sport="Basketball", market_type="TOTAL", selection=what)
    if mk in ("resultado final", "apuesta sin empate"):  # (handball prints them with the same words)
        draw = mk == "resultado final" and sel.lower() == "empate"
        need(draw or sel in pair, "equipo")
        return dict(b, sport=None, market_type="DNB" if mk == "apuesta sin empate" else "MATCH_1X2", line=None,
                    team_side="draw" if draw else "home" if sel == pair[0] else "away", selection=sel + (" sin empate (DNB)" if mk == "apuesta sin empate" else ""))
    m = re.fullmatch(r"(.+) ([+-]%s)" % NUM, sel)
    need(m and mk == "handicap de puntos prorroga incluida" and m.group(1) in pair and not NFL.search(under), "mercado «%s»" % market)
    return dict(b, sport="Basketball", market_type="ASIAN_HANDICAP", team_side="home" if m.group(1) == pair[0] else "away",
                line=num(m.group(2)), selection=sel)


def kambi(lines):
    """A single, or several selections, of one match (or race) or of several."""
    head = next((m for m in (re.fullmatch(KB_HEAD, " ".join(lines[:k]), re.I) for k in range(1, 5)) if m), None)
    need(head, "cabecera")
    t = Lines(lines)
    while t.i < len(lines) and re.fullmatch(KB_HEAD, " ".join(lines[:t.i]), re.I) is None:
        t.i += 1
    status, odds = KB_STATUS[head.group(3).lower()], head.group(2) and num(head.group(2))
    m = t.take(r"(\d{1,2}) ([a-z]{3,4}) (\d{4}) • (\d{1,2}):(\d{2})", "fecha")
    placed = "%s-%02d-%02d %02d:%s" % (m.group(3), need(MONTHS.get(m.group(2)[:3].lower()), "mes"), int(m.group(1)), int(m.group(4)), m.group(5))
    ref = t.take(r"ID del cup[oó]n: (\d{5,})", "cupón").group(1)
    printed, legs = [], []
    while not re.match(r"(?:Apuesta|Cuotas):", t.peek(), re.I):
        m = t.take(r"([^:]+): (.+)", "mercado")
        printed.append(m.group())
        legs.append(_kb_leg(m.group(1), m.group(2), t.next()))
    need(len(legs) == KB_LEGS[head.group(1).lower()], "selecciones")
    # a combined bet's sport: the one of the selections that say it
    sports = {l["sport"] for l in legs if l["sport"]}
    need(sports, "sin deporte «%s»" % printed[0].split(": ")[0])
    need(len(sports) == 1, "varios deportes")
    first = dict(legs[0], sport=sports.pop())
    games = list(dict.fromkeys("%s vs %s" % (l["home"], l["away"]) for l in legs))
    m = re.match(r"Cuotas:", t.peek(), re.I)
    need(bool(m) != bool(odds), "cuota")
    if m:
        t.next()
        printed_odds = t.l[t.i - 1].split(":", 1)[1].strip() or t.next()
        odds = num(need(re.fullmatch(NUM, printed_odds), "cuota").group())

    def amount(label):
        t.take(label + r"(?: .*)?" if re.fullmatch(label, t.peek(), re.I) else r"(%s) ?.*" % label, label)
        same = t.l[t.i - 1].split(":", 1)[1].strip()    # "Apuesta: 2.85€" on one line
        return need(re.fullmatch(EUR + r"( Apuesta gratuita)?", same or t.next(), re.I), "importe")
    m = amount("Apuesta:")
    stake, free = money(m.group(1)), bool(m.group(2))
    payout = None
    if status == "pending":
        need(not free and pays("won", odds, stake, money(amount(r"Pago Pot\.:").group(1))), "el cobro no cuadra")
        if t.maybe("Cobrar apuesta"):                   # the button to cash it out now, and for how much
            t.maybe(EUR) and t.maybe("Cobrar apuesta")
    elif status == "lost":
        payout = 0.0
    else:
        payout = money(amount("Pago:").group(1))
        need(not free and pays(status, odds, stake, payout), "el cobro no cuadra")
    b = dict(first, market_raw=printed[0].split(": ")[0])
    if len(legs) > 1:
        if len(games) > 1:
            b.update(home=None, away=None)
        b.update(market_type="OTHER", team_side="other", line=None, is_parlay=True, market_raw=" + ".join(printed)[:300],
                 selection=" + ".join(l["selection"] for l in legs)[:200],
                 legs=[{"event": "%s vs %s" % (l["home"], l["away"]), "selection": l["selection"], "odds": None} for l in legs])
    event = games[0] if len(games) == 1 else ("Combinada: " + ", ".join(g.replace(" vs ", "/") for g in games))[:200]
    return ticket(bookmaker="Paf", ticket_id=ref, placed_at=placed, event=event, odds=odds, stake=stake,
                  is_freebet=free, status=status, status_raw=head.group(3), payout=payout, **b), t.rest()


# ── a whole history ─────────────────────────────────────────────────────

CASAS = ((re.compile(r"\b%s\b" % BF_REF), betfair), (re.compile(r"(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\b", re.I), retabet),
         (re.compile(r"\bID\s+del\s+cup[oó]n\b", re.I), kambi))
# what may be a bet, or part of one: never thrown away as the page's own words
BETLIKE = re.compile(r"€|@|\d[.,]\d|\b(?:simple|doble|triple|combinada|m[uú]ltiple|sistema|apuesta|apostad[ao]|cuota|"
                     r"bono|gratis|free ?bet|ganada|perdida|premiado|nula|anulad[ao]|cash ?out|retirada|abierta|pendiente|activo|sencilla|cup[oó]n|resultado|boleto|vs?)\b|\S - \S", re.I)
# before the first ticket (menus, the balance…): the end of one cut in two
CUT = re.compile(r"\b%s\b|de boleto|(?:cantidad|importe) apostad[ao]|del cup[oó]n|simple|sencilla|combinada|@ ?\d|cuota|realizada" % BF_REF, re.I)


def _lines(text):
    return [l for l in (" ".join(l.replace("\u200b", "").split()) for l in text.splitlines()) if l]


def _starts(lines):
    """Where each ticket starts. Betfair's state goes with the «Simple @» under it,
    also with a blank line between, or when it is a word not seen before."""
    from .extract import BETFAIR_HEAD, _site_starts
    out = set()
    for s in _site_starts(lines) or ():
        if BETFAIR_HEAD.match(lines[s]):
            j = s - 1
            while j > 0 and not lines[j].strip():
                j -= 1
            if j >= 0 and not re.fullmatch(BF_DATE, " ".join(lines[j].split()), re.I):
                s = j
        out.add(s)
    return sorted(out)


def read(text, odd=None):
    """(bets, text left). Every bet carries `_rule`, and its place in `text` in `_at`.
    `odd`: a list that gets why each ticket left can't be read."""
    odd = [] if odd is None else odd
    from .extract import CARD_MARK
    casas = [rule for rx, rule in CASAS if rx.search(text or "")]
    if len(casas) != 1:
        return [], text
    lines = text.splitlines()
    starts = _starts(lines)
    if not starts:
        return [], text
    cuts = sorted({0, *starts}) + [len(lines)]
    bets, left = [], []
    for a, z in zip(cuts, cuts[1:]):
        block = [l for l in lines[a:z] if l.strip() != CARD_MARK]
        clean = _lines("\n".join(block))
        if not clean or (a not in starts and lines[starts[0]].strip() != CARD_MARK and not any(CUT.search(l) for l in clean)):
            continue                                    # the page's menus
        try:
            b, rest = casas[0](clean)
            need(not any(BETLIKE.search(l) for l in rest), "sobran líneas")
        except Exception as e:                          # a slip in a rule: that ticket to the AI, never the whole paste lost
            log.log(logging.INFO if isinstance(e, Unknown) else logging.ERROR, "ticket for the AI: %s", e, exc_info=not isinstance(e, Unknown))
            odd.append(str(e))
            left.append("\n".join(block).strip())
            continue
        bets.append(dict(b, _rule=True, _at=a))
    if not bets:
        return [], text
    return bets, ("\n\n%s\n\n" % CARD_MARK).join(left)


# ── «Buscar las que no sé leer» ─────────────────────────────────────────

RULED = ("Betfair", "Retabet", "Paf", "Speedybet")
COMBINED = re.compile(r"^\W*(?:combinada|m[uú]ltiple|doble|triple|cu[aá]druple|qu[ií]ntuple|s[eé]xtuple|s[eé]ptuple|[oó]ctuple|sistema|trixie|yankee|crea tu apuesta|bet ?builder)(?:\b|(?=(?:ganad|perdid|pendient|nula|abiert)))(?!\s+oportunidad)", re.I | re.M)
FREE = re.compile(r"free ?bet|gratis|gratuita|\bbono\b", re.I)
CASHED = re.compile(r"cash ?out|cobro anticipado|apuesta retirada", re.I)
ODD = (("mercado", "mercado nuevo"), ("deporte", "deporte nuevo"), ("sin deporte", "no dice el deporte"), ("estado", "estado nuevo"))


def review(text, ruled=True):
    """One ticket, looked at and not saved: None when a rule reads it, else
    {kind, detail}: what is odd about it. `ruled`: its casa has rules."""
    odd = []
    if ruled:
        bets, _ = read(text, odd)
        if bets and not odd:
            return None
    why = odd[0] if odd else ""
    named = re.fullmatch(r"(.+?):? «(.*)»", why, re.S)
    kind = named and dict(ODD).get(named.group(1))
    detail = (named.group(2) if kind else why)[:120]
    if COMBINED.search(text) or len(re.findall(r"^\W*cuota: ", text, re.I | re.M)) > 1:
        return {"kind": "combinada", "detail": "%s: %s" % (kind, detail) if kind else detail if why.startswith("varios ") else ""}
    if FREE.search(text) and not kind:
        return {"kind": "apuesta gratis", "detail": ""}
    if CASHED.search(why if ruled else text):
        return {"kind": "cash out", "detail": ""}
    if not ruled:
        return {"kind": "sin reglas", "detail": ""}
    if why.startswith("el "):                           # "el cobro no cuadra", "el marcador 2-1 no da won"
        return {"kind": "no cuadra", "detail": "el cobro" if "cobro" in why else "el resultado"}
    return {"kind": kind or "formato nuevo", "detail": detail or "no veo dónde empieza la apuesta"}
