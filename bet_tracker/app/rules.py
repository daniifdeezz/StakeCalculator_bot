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
    words = set(norm_text(name).split())                # «Sichuan», of «Sichuan Blue Whales»
    x, y = (words <= set(norm_text(t).split()) for t in (home, away))
    if words and x != y:
        return "home" if x else "away"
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
    elif market == "DOUBLE_CHANCE":
        won = ("home" if h > a else "away" if a > h else "draw") in side.split("_")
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

KB_STATUS = {"ganada": "won", "perdida": "lost", "nula": "void", "pendiente": "pending", "cobro de apuesta confirmado": "cashout"}
KB_LEGS = {"sencilla": 1, "doble": 2, "triple": 3, "cuádruple": 4, "quíntuple": 5, "séxtuple": 6, "séptuple": 7, "óctuple": 8}
# (bets on several games print the odds below, "Cuotas: 27.79")
KB_HEAD = r"(%s) ?(?:@ ?\(?(%s)\)?)? ?•? ?(%s)s?" % ("|".join(KB_LEGS), NUM, "|".join(KB_STATUS))
KB_SKI = re.compile(r"\b(?:slalom|eslalom|super ?-?g|descenso|downhill|combinada alpina)\b.*\b(?:copa del mundo|world cup)\b|\b(?:FIS|IBU)\b", re.I)
# the sport, as an unfolded bet says it ("Baloncesto / NCAAB")
KB_SPORTS = {"futbol": "Football", "baloncesto": "Basketball", "tenis": "Tennis", "tenis de mesa": "Table tennis", "e sports": "Esports", "esports": "Esports",
             "esports baloncesto": "Esports", "balonmano": "Handball", "bandy": "Other", "bolos": "Other", "deportes gaelicos": "Other", "lacrosse": "Other",
             "vela": "Other", "boxeo": "Boxing", "beisbol": "Baseball", "ciclismo": "Cycling", "criquet": "Cricket", "dardos": "Darts",
             "deportes de motor": "Motorsport", "formula 1": "Motorsport", "deportes invierno": "Winter sports", "deportes de invierno": "Winter sports",
             "floorball": "Floorball", "futbol americano": "American football", "futbol australiano": "Aussie rules", "futbol sala": "Futsal", "golf": "Golf",
             "hockey sobre hielo": "Ice hockey", "rugby league": "Rugby", "rugby union": "Rugby", "snooker": "Snooker", "ufc mma": "MMA",
             "voleibol": "Volleyball", "badminton": "Badminton", "waterpolo": "Water polo"}
NFL = re.compile(r"\b(?:cardinals|falcons|ravens|bills|panthers|bears|bengals|browns|cowboys|broncos|lions|packers|texans|colts|jaguars|"
                 r"chiefs|raiders|chargers|rams|dolphins|vikings|patriots|saints|giants|jets|eagles|steelers|49ers|seahawks|buccaneers|"
                 r"titans|commanders)\b", re.I)


def _kb_leg(market, sel, under, told=None):
    """One selection: {sport, event, home, away, market_type, team_side, line, selection}.
    `told`: its sport, when the bet was unfolded. If not, the market's, or None
    when that market is of more than one (handball and football print the same words)."""
    mk = norm_text(re.sub(r"\(Resuelta usando [^)]*\)", "", market, flags=re.I))
    new = "mercado «%s»" % market
    m = re.fullmatch(r"(.+?) \((.+)\)", sel)
    if mk == "mejor posicion final":                    # two racers, who ends better; under it, the race
        pair = need(m, "carrera").group(2).split(" - ")
        need(len(pair) == 2 and pair.count(m.group(1)) == 1 and (told or KB_SKI.search(under)), "carrera")
        return dict(sport=told or "Winter sports", competition=under, home=pair[0], away=pair[1], market_type="MATCH_1X2",
                    team_side="home" if m.group(1) == pair[0] else "away", line=None, selection=m.group(1))
    pair = under.split(" - ")
    need(len(pair) == 2 and all(pair) and pair[0] != pair[1], "equipos")
    b = dict(home=pair[0], away=pair[1], sport=told or "Football", line=None)
    ou = re.fullmatch(r"(?:(.+) - )?(Más|Menos) de (%s)" % NUM, sel, re.I)
    if ou:
        who, line = ou.group(1), num(ou.group(3))
        what = "%s de %s" % (ou.group(2).capitalize(), show(line))
        b.update(line=line, team_side="over" if ou.group(2).lower() != "menos" else "under", market_type="OTHER")
        shots = {"disparos del jugador": "tiros", "disparos a puerta del jugador": "tiros a puerta"}.get(mk)
        if who:
            return dict(b, market_type="PLAYER_PROP", selection="%s %s %s" % (who, what, need(shots, new)))
        count = {"total de tiros": "tiros", "total de tarjetas": "tarjetas", "total de tiros de esquina": "córners"}.get(mk)
        if count:
            return dict(b, selection="%s %s" % (what, count))
        # (more goals than football's: futsal, floorball, bandy… or, that many, only handball)
        goals = lambda few, many: told or ("Football" if line <= few else "Handball" if line >= many else None)
        of = re.fullmatch(r"Total de (Tiros de Esquina a favor|goles|puntos) (?:de|por) (.+?)( - Prórroga incluida| - Incluyendo prórroga)?", market, re.I)
        if of:
            kind = of.group(1).lower()
            need(of.group(2) in pair and bool(of.group(3)) == (kind == "puntos"), "equipo")
            if kind.startswith("tiros"):
                return dict(b, selection="%s %s córners" % (of.group(2), what))
            return dict(b, sport=told if kind == "puntos" else goals(5.5, 20), market_type="TEAM_TOTAL", selection="%s %s" % (of.group(2), what))
        total = "TOTAL" if line * 2 == int(line * 2) else "ASIAN_TOTAL"
        if mk == "total de goles":
            return dict(b, sport=goals(5.5, 40), market_type=total, selection=what)
        if mk == "total asiatico":                      # (football only)
            return dict(b, market_type=total, selection=what)
        need(mk == "total de puntos prorroga incluida" and (told or line >= 100), new)
        return dict(b, sport=told or "Basketball", market_type="TOTAL", selection=what)

    yes = {"si": "yes", "no": "no"}
    if mk in ("ambos equipos marcaran", "ambos equipos marcaran 1 a parte"):
        half = mk.endswith("parte")
        return dict(b, market_type="OTHER" if half else "BTTS", team_side=need(yes.get(norm_text(sel)), new),
                    selection="Ambos marcan: %s%s" % (sel, " (1ª parte)" if half else ""))
    if mk == "marca o da una asistencia":
        m = need(re.fullmatch(r"(.+) - (Sí|No)", sel, re.I), new)
        return dict(b, market_type="PLAYER_PROP", team_side=yes[norm_text(m.group(2))],
                    selection="%s marca o da una asistencia%s" % (m.group(1), "" if yes[norm_text(m.group(2))] == "yes" else ": No"))
    if mk == "doble oportunidad":
        both = {frozenset((x, y)): side for x, y, side in ((pair[0], "Empate", "home_draw"), (pair[0], pair[1], "home_away"), ("Empate", pair[1], "draw_away"))}
        side = next((v for k, v in both.items() if sel in (" o ".join(k), " o ".join(reversed(list(k))))), None)
        return dict(b, sport=told, market_type="DOUBLE_CHANCE", team_side=need(side, "equipo"), selection=sel)

    m = re.fullmatch(r"(.+) ([+-]%s)" % NUM, sel)
    if m:                                               # a handicap of points
        half = mk == "handicap 1 a parte"
        need((half or mk == "handicap de puntos prorroga incluida") and m.group(1) in pair and (told or not NFL.search(under)), new)
        return dict(b, sport=told or (None if half else "Basketball"), market_type="OTHER" if half else "ASIAN_HANDICAP",
                    team_side="home" if m.group(1) == pair[0] else "away", line=num(m.group(2)), selection=sel + (" (1ª parte)" if half else ""))

    # …and the ones of a team, or the draw
    side = "home" if sel == pair[0] else "away" if sel == pair[1] else "draw" if sel.lower() == "empate" else None
    b["team_side"] = side
    m = re.fullmatch(r"Hándicap 3-Way, Comienza (\d+)-(\d+)", market, re.I)
    if m:                                               # "0-2": the home team starts two goals down
        up = int(m.group(1)) - int(m.group(2))
        who = "%s (%%+d)" % (pair[0] if side == "draw" else sel) % (-up if side == "away" else up)
        return dict(b, sport=told, market_type="EURO_HANDICAP", team_side=need(side, "equipo"), home_handicap=up,
                    selection=("Empate (%s) EH" % who.replace(" (", " ").rstrip(")") if side == "draw" else who + " EH"))
    # market: (type, its sport when it is only one's, whether it has a draw, what goes after the name)
    kind, sport, draw, after = need({
        "resultado final": ("MATCH_1X2", None, True, ""), "resultado final pago anticipado 2 goles": ("MATCH_1X2", "Football", True, ""),
        "apuesta sin empate": ("DNB", None, False, " sin empate (DNB)"),
        "apuesta sin empate tiempo reglamentario": ("DNB", "Ice hockey", False, " sin empate (DNB)"),
        "cuotas del partido": ("MATCH_1X2", None, False, ""), "cuotas del partido tiempo reglamentario": ("MATCH_1X2", "Ice hockey", True, ""),
        "ganador prorroga incluida": ("MATCH_1X2", None, False, ""), "descanso": ("OTHER", None, True, " (descanso)"),
        "mas tarjetas": ("OTHER", "Football", True, " más tarjetas"), "mas tiros de esquina": ("OTHER", "Football", True, " más córners"),
    }.get(mk), new)
    need(side and (draw or side != "draw"), "equipo")
    return dict(b, sport=told or sport, market_type=kind, selection=sel + (": " + after.strip() if side == "draw" and "más" in after else after))


def _kb_unfolded(t, printed):
    """What a bet says once unfolded, under the rest: each selection again, with the
    match's date, its sport and what came out. [{sport, competition, kickoff}]"""
    out, at = [{} for _ in printed], None
    head = lambda l: next((k for k, (market, sel, _) in enumerate(printed) if not out[k] and re.fullmatch(
        re.escape("%s: %s" % (market, sel)) + r"(?: ?@ ?\(?%s\)?)?" % NUM, l, re.I)), None)
    while t.peek():
        l = t.peek()
        k = head(l)
        if k is not None:
            t.next()
            t.maybe(r"@ ?\(?%s\)?" % NUM)
            need(t.next() == printed[k][2], "detalle")
            at, out[k] = k, {"seen": True}
        elif re.fullmatch(r"\d{1,2}", l) and head(t.peek(1)) is not None or re.fullmatch(r"(?:Mostrar|Ocultar) (?:historial de transacciones|detalles)", l, re.I):
            t.next()
        elif at is None:
            break
        else:
            date = re.match(r"(\d{1,2}) ([a-z]{3,4})\.? (\d{4}), (\d{1,2}):(\d{2})(?: - |$)", l, re.I)
            sport = re.fullmatch(r"([^/]+(?:/[^/ ]+)?) / (.+)", l)
            if date and "kickoff" not in out[at]:
                out[at]["kickoff"] = "%s-%02d-%02d %02d:%s" % (date.group(3), need(MONTHS.get(date.group(2)[:3].lower()), "mes"),
                                                               int(date.group(1)), int(date.group(4)), date.group(5))
            elif sport and "sport" not in out[at]:
                out[at].update(sport=need(KB_SPORTS.get(norm_text(sport.group(1))), "deporte «%s»" % sport.group(1)), competition=sport.group(2))
                if out[at]["sport"] == "Football" and re.search(r"\bfutsal\b|f[uú]tbol sala", l, re.I):
                    out[at]["sport"] = "Futsal"
            elif re.fullmatch(r"(?:Resultado|Marcador)[^:€]*:", l, re.I):
                t.next()                                # its value, on the next line
                need(len(t.peek()) <= 40 and "€" not in t.peek(), "detalle")
            elif BETLIKE.search(l) and not re.match(r"(?:Resultado|Marcador)[^:€]*: [^€]+$", l, re.I):
                break
            if t.peek():
                t.next()
    return out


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
    printed = []
    while not re.match(r"(?:Apuesta|Cuotas):", t.peek(), re.I):
        m = t.take(r"([^:]+): (.+)", "mercado")
        printed.append((m.group(1), m.group(2), t.next()))
    need(len(printed) == KB_LEGS[head.group(1).lower()], "selecciones")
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
    more = _kb_unfolded(t, printed)
    legs = [_kb_leg(*p, told=d.get("sport")) for p, d in zip(printed, more)]
    # a combined bet's sport: the one of the selections that say it
    sports = {l["sport"] for l in legs if l["sport"]}
    need(sports, "sin deporte «%s»" % printed[0][0])
    need(len(sports) == 1, "varios deportes")
    games = list(dict.fromkeys("%s vs %s" % (l["home"], l["away"]) for l in legs))
    b = dict(legs[0], sport=sports.pop(), market_raw=printed[0][0])
    if len(games) == 1 and more[0].get("kickoff"):
        b.update(kickoff=more[0]["kickoff"], is_live=placed >= more[0]["kickoff"])
    if len(games) == 1 and more[0].get("competition") and not b.get("competition"):
        b["competition"] = more[0]["competition"]
    if len(legs) > 1:
        if len(games) > 1:
            b.update(home=None, away=None)
        b.update(market_type="OTHER", team_side="other", line=None, is_parlay=True, market_raw=" + ".join("%s: %s" % p[:2] for p in printed)[:300],
                 selection=" + ".join(l["selection"] for l in legs)[:200],
                 legs=[{"event": "%s vs %s" % (l["home"], l["away"]), "selection": l["selection"], "odds": None} for l in legs])
    event = games[0] if len(games) == 1 else ("Combinada: " + ", ".join(g.replace(" vs ", "/") for g in games))[:200]
    return ticket(bookmaker="Paf", ticket_id=ref, placed_at=placed, event=event, odds=odds, stake=stake,
                  is_freebet=free, status=status, status_raw=head.group(3), payout=payout, **b), t.rest()


# ── the sport, on the casas that don't print it ─────────────────────────

# words of a league or a club that are of one sport only
HINTS = (
    ("Basketball", r"NBA|WNBA|NBB|ACB|LNB|SLB|NBL|LEB|FEB|FIBA|KBL|euroliga|euroleague|eurocup|eurobasket|basket(?:ball|bol)?|baloncesto"),
    ("Handball", r"handball|haandbold|handboll|balonmano|EHF|LNH|HV|BM"),
    ("Ice hockey", r"WHL|OHL|QMJHL|VHL|KHL|NHL|AHL|SHL|MHL|ECHL|ICEHL|hockey (?:sobre )?hielo|ice hockey"),
    ("Futsal", r"futsal|f[uú]tbol sala"),
    ("Football", r"RFEF|laliga|bolivia division profesional|(?:inglaterra|england) - (?:premier league|championship|league one|league two)"),
)
HINTS = tuple((s, re.compile(r"\b(?:%s)\b" % rx, re.I)) for s, rx in HINTS)
COURT = re.compile(r"\b(?:KK|BC|CB)\b", re.I)            # basketball clubs, where the market has overtime
CLUB = re.compile(r"\b(?:FC|CF|AFC|UD|CD|SD|Real|Athletic|Atl[eé]tico)\b", re.I)     # football clubs, where the score is a few goals
CUPS = re.compile(r"copa de francia|coupe de france|dfb.?pokal|fa cup", re.I)


def _hint(*words):
    """The sport these words say, or None (none, or two)."""
    found = {s for s, rx in HINTS if any(rx.search(w or "") for w in words)}
    if found == {"Football", "Futsal"}:
        return "Futsal"
    return found.pop() if len(found) == 1 else None


def _by_total(line, *words, goals=False):
    """…or the size of a total does: nobody scores 160 but in basketball. (5.5 goals may
    be hockey's, and a 2.5 that doesn't say of what, sets.)"""
    said = _hint(*words)
    size = "Basketball" if line >= 100 else "Handball" if goals and 40 <= line < 80 else "Football" if goals and line <= 3.5 else None
    if said or size:
        return said or size
    return "Football" if line <= 7.5 and any(CUPS.search(w) for w in words) else None


def _over(word, line, count=""):
    over = norm_text(word).startswith(("mas", "+"))
    return dict(team_side="over" if over else "under", line=line,
                selection="%s de %s%s" % ("Más" if over else "Menos", show(line), count))


def _total(line):
    return "TOTAL" if line * 2 == int(line * 2) else "ASIAN_TOTAL"


def _near(day, month, clock, placed):
    """A match's date printed without its year: the one next to when it was bet."""
    year = int(placed[:4]) + (1 if int(month) < 3 and placed[5:7] in ("11", "12") else 0)
    return "%d-%02d-%02d%s" % (year, int(month), int(day), " %05s" % clock.zfill(5) if clock else "")


# ── Winamax ─────────────────────────────────────────────────────────────

WX_STATUS = {"ganada": "won", "perdida": "lost", "reembolsada": "void", "reembolsado has cancelado esta apuesta": "void"}
WX_REF = r"Ref: ([A-Z0-9]{8} ?/ ?\d{8,12})"
WX_PROMO = r".{3,40} - Día \d{1,2}"
# «Crea tu apuesta»: a line per selection, all of them football's
WX_LEG = re.compile(r"(?:Realiza|Comete|Recibe) \d+ o más (?:remates(?: a puerta)?|faltas) .+|El jugador recibe una o más tarjetas .+"
                    r"|Número total de (?:tarjetas|córners|saques de esquina) (?:Más|Menos) de %s" % NUM, re.I)


def _wx_pick(market, sel, home, away, score):
    mk, new = norm_text(market), "mercado «%s»" % market
    points = "Basketball" if score and sum(score) >= 100 else None
    m = re.fullmatch(r"(Más|Menos) de (%s)" % NUM, sel, re.I)
    if m:
        need(mk == "numero total de puntos", new)
        line = num(m.group(2))
        b = _over(m.group(1), line)
        return dict(b, sport=points, market_type=_total(line)), ("TOTAL", b["team_side"], line)
    if mk == "handicap de puntos handicap":
        m = need(re.fullmatch(r"(.+) ([+-]%s)" % NUM, sel), new)
        side, line = side_named(m.group(1), home, away), num(m.group(2))
        return dict(sport=points, market_type="ASIAN_HANDICAP", team_side=side, line=line, selection=sel.replace(",", ".")), ("ASIAN_HANDICAP", side, line)
    m = re.fullmatch(r"(Mapa \d+) - Ganador(?: \(incl\. prórroga\))?", market, re.I)
    if m:
        return dict(sport="Esports", market_type="OTHER", team_side=side_named(sel, home, away), selection="%s (%s)" % (sel, m.group(1).lower())), None
    # (few goals are football's or hockey's: with no football club in it, the AI says)
    goals = "Football" if score and sum(score) <= 5 and CLUB.search(home + " / " + away) else None
    if mk == "doble oportunidad":
        m = need(re.fullmatch(r"(.+) o (.+)", sel, re.I), new)
        who = frozenset("draw" if norm_text(x) in ("empate", "el empate") else side_named(x, home, away) for x in m.groups())
        side = need({frozenset(("home", "draw")): "home_draw", frozenset(("home", "away")): "home_away",
                     frozenset(("draw", "away")): "draw_away"}.get(who), new)
        return dict(sport=goals, market_type="DOUBLE_CHANCE", team_side=side, selection=sel), ("DOUBLE_CHANCE", side, None)
    need(mk in ("resultado", "ganador", "ganador incl prorroga"), new)
    side = "draw" if norm_text(sel) in ("empate", "el empate") else side_named(sel, home, away)
    return dict(sport=goals if mk == "resultado" else points, market_type="MATCH_1X2", team_side=side, selection=sel), ("MATCH_1X2", side, None)


def winamax(lines):
    """A single, or a «Crea tu apuesta» on one match, of «Finalizadas»."""
    t = Lines(lines)
    t.take("Simple", "no es una simple")
    printed = t.next()
    status = need(WX_STATUS.get(norm_text(printed)), "estado «%s»" % printed)
    special = t.maybe(r"La Gran Supercuota: (.+?) - (.+)")
    score = clock = day = None
    if special:
        home, away = special.groups()
    else:
        day = t.take(r"(\d{2})/(\d{2})", "fecha")
        home, m = t.next(), t.take(r"(\d{1,3})|(\d{1,2}:\d{2})", "marcador")
        if m.group(1):
            score = (int(m.group(1)), int(t.take(r"\d{1,3}", "marcador").group()))
        else:
            clock = m.group(2)                          # (esports: the time, and no score)
        away = t.next()
    head, market, legs = t.i, "", []
    if special:
        market = "La Gran Supercuota"
        sel = t.next()
        need(re.search(r"\b(?:remates|tarjetas?|córners|faltas)\b", sel, re.I), "sin deporte «%s»" % sel)
        b, check = dict(sport="Football", market_type="OTHER", team_side="other", selection=sel), None
        odds = num(t.take("(%s)" % NUM, "cuota").group(1))
    elif re.fullmatch(NUM, t.peek()):
        odds = num(t.next())
        while WX_LEG.fullmatch(t.peek()):
            legs.append(t.next())
        need(len(legs) > 1, "mercado «%s»" % t.peek())
        market = " + ".join(legs)[:300]
        b, check = dict(sport="Football", market_type="OTHER", team_side="other", selection=" + ".join(legs)[:200], is_parlay=True,
                        legs=[{"event": "%s vs %s" % (home, away), "selection": l, "odds": None} for l in legs]), None
    else:
        market, sel = t.next(), t.next()
        odds = num(t.take("(%s)" % NUM, "cuota").group(1))
        b, check = _wx_pick(market, sel, home, away, score)
    need(t.i > head)
    if status == "void":
        t.maybe(r"1,00")                                # what it is worth once given back
    if re.fullmatch(r"\d{1,3}", t.peek()) and re.fullmatch(NUM, t.peek(1)):
        t.next(), t.next()                              # how the total went, live
    t.maybe(WX_PROMO)
    free = False
    if status == "void":
        t.take("Apuesta reembolsada")
        stake = payout = money(t.take(EUR, "importe").group(1))
    else:
        free = bool(t.maybe("Apuesta Freebets"))
        free or t.take("Importe")
        stake = money(t.take(EUR, "importe").group(1))
        t.take("Ganancias")
        payout = money(t.take(EUR, "ganancias").group(1))
    ref = t.take(WX_REF, "referencia").group(1)
    m = t.take(r"(\d{1,2}):(\d{2}) - (\d{1,2}) ([a-záéíóú]+) (\d{4})", "fecha")
    placed = "%s-%02d-%02d %02d:%s" % (m.group(5), need(MONTHS.get(m.group(4)[:3].lower()), "mes"), int(m.group(3)), int(m.group(1)), m.group(2))
    need((free and status == "lost" and not payout) or not free and pays(status, odds, stake, payout), "el cobro no cuadra")
    if check and score:
        check_score(*check, status, score)
    need(b["sport"], "sin deporte «%s»" % market)
    return ticket(bookmaker="Winamax", ticket_id=ref, placed_at=placed, event="%s vs %s" % (home, away), home=home, away=away,
                  kickoff=_near(*day.groups(), clock, placed) if day else None, market_raw=market, odds=odds, stake=stake, status=status, status_raw=printed,
                  payout=payout, is_freebet=free, **b), t.rest()


# ── PokerStars ──────────────────────────────────────────────────────────

PS_OU = r"(?:MÁS/MENOS|MENOS/MÁS) DE (%s)" % NUM


def _ps_pick(market, sel, home, away, league, score):
    new = "mercado «%s»" % market
    m = re.fullmatch(r"(?:EQUIPO ([12]): )?%s(?: (PUNTOS POR TARJETAS \(MÁX\. 2 POR JUGADOR\)|CÓRNERE?S))?(?: - EQUIPO ([12]))?" % PS_OU, market, re.I)
    if m:
        word = need(re.fullmatch(r"(MÁS|MENOS) DE", sel, re.I), "selección").group(1)
        line, count, team = num(m.group(2)), m.group(3), m.group(1) or m.group(4)
        what = _over(word, line, "" if not count else " tarjetas" if "TARJETAS" in count.upper() else " córners")
        if team:
            what["selection"] = "%s %s" % (home if team == "1" else away, what["selection"])
        if count:
            return dict(what, sport="Football", market_type="OTHER"), None
        if team:
            return dict(what, sport=_hint(league, home, away), market_type="TEAM_TOTAL"), None
        sport = _by_total(line, league, home, away)     # (a volleyball match has that many points too, and its score is in sets)
        need(line < 100 or score and sum(score) >= 100 or _hint(league, home, away), "sin deporte «%s»" % league)
        return dict(what, sport=sport, market_type=_total(line)), ("TOTAL", what["team_side"], line)
    sport = "Basketball" if score and sum(score) >= 100 else _hint(league, home, away)
    side = need({"1": "home", "X": "draw", "2": "away"}.get(sel.upper()), new)
    name = {"home": home, "draw": "Empate", "away": away}[side]
    m = re.fullmatch(r"ENFRENTAMIENTO DIRECTO CON HÁNDICAP \(([+-]?%s)\)" % NUM, market, re.I)
    if m:                                               # (whose line it is, with a «2», I haven't seen)
        need(side == "home", new)
        line = num(m.group(1))
        return dict(sport=sport, market_type="ASIAN_HANDICAP", team_side=side, line=line, selection="%s %+g" % (name, line)), ("ASIAN_HANDICAP", side, line)
    need(norm_text(market) in ("ganador resultado", "resultado del partido", "enfrentamiento directo"), new)
    return dict(sport=sport, market_type="MATCH_1X2", team_side=side, selection=name), ("MATCH_1X2", side, None)


def pokerstars(lines):
    """A single, with its details open."""
    t = Lines(lines)
    t.maybe(r"\d{2}/\d{2}/\d{4} \| \d{1,2}:\d{2}")
    if t.maybe(r"Individual \(1\)"):
        t.take("1")
    t.take("Apuesta total:", "no es una simple")
    stake = money(t.take(EUR, "importe").group(1))
    t.take("Ganancia:")
    got = t.take(r"No has ganado|" + EUR, "estado").group(1)
    t.take("Ver detalle")
    t.take("Detalle de la hoja de apuesta")
    t.take("Individual", "no es una simple")
    t.take("1"), t.take("/1")
    t.take(r"\d{1,2}/\d{2}/\d{4} \d{1,2}:\d{2}:\d{2}", "fecha")
    printed = t.next()
    m = need(re.fullmatch(r"No has ganado|Has ganado " + EUR, printed, re.I), "estado «%s»" % printed)
    need(bool(m.group(1)) == bool(got) and m.group(1) == got, "dos estados")
    status, payout = ("won", money(got)) if got else ("lost", 0.0)
    league = t.next()
    t.take(r"\d{5,9}", "partido")
    home, away = t.next(), t.next()
    begins = t.take(r"(\d{1,2})/(\d{1,2}) (\d{1,2}:\d{2})", "fecha del partido")
    score = None
    if re.fullmatch(r"\d{1,3}", t.peek()):
        score = (int(t.next()), int(t.take(r"\d{1,3}", "marcador").group()))
    market = t.next()
    sel = t.take(r"(.+?) \(%s\)" % NUM, "selección").group(1)
    m = t.maybe(r"Informe: (.+)")                       # what happened, not the bet
    t.take("Apuesta Total:")
    need(money(t.take(EUR, "importe").group(1)) == stake, "dos importes")
    t.take("Cuota:")
    odds = num(t.take("(%s)" % NUM, "cuota").group(1))
    t.take("Ganancia:" if got else "Ganancia potencial:")
    need(pays("won", odds, stake, money(t.take(EUR, "ganancia").group(1))), "el cobro no cuadra")
    need(not m or (m.group(1).lower() == sel.lower()) == (status == "won"), "el resultado no da %s" % status)
    t.take("Información de la hoja de apuesta")
    ref = t.take(r"Código de la hoja de apuesta ([A-Z0-9]{8,})", "referencia").group(1)
    t.maybe(r"Número de cuenta.*")
    m = t.take(r"Fecha de venta (\d{2})/(\d{2})/(\d{4}) - (\d{2}:\d{2})(?::\d{2})?", "fecha")
    placed = "%s-%s-%s %s" % (m.group(3), m.group(2), m.group(1), m.group(4))
    t.maybe(r"Fecha de caducidad .+")
    t.maybe("Hoja de apuesta anterior")
    t.maybe("Entrada siguiente")
    b, check = _ps_pick(market, sel, home, away, league, score)
    need(b["sport"], "sin deporte «%s»" % league)
    if check and score:
        check_score(*check, status, score)
    kickoff = _near(*begins.groups(), placed)
    return ticket(bookmaker="PokerStars", ticket_id=ref, placed_at=placed, kickoff=kickoff, is_live=placed >= kickoff, competition=league,
                  event="%s vs %s" % (home, away), home=home, away=away, market_raw=market, odds=odds, stake=stake, status=status, status_raw=printed,
                  payout=payout, **b), t.rest()


# ── Luckia ──────────────────────────────────────────────────────────────

LK_STATUS = {"ganada": "won", "perdida": "lost", "cancelada": "void", "anulada": "void", "nula": "void"}
LK_HCAP = r"(?:([12]ª mitad) - )?Hándicap(?: puntos)? ([+-]?%s)(?: \(incl\. prórroga\))?" % NUM


def _lk_side(sel, home, away):
    """«1», «X», «2», or a team's name, cut when it is long («Racing de Chivi...»)."""
    side = {"1": "home", "X": "draw", "2": "away"}.get(sel.upper())
    if side:
        return side
    if sel.endswith(("...", "…")):
        cut = sel.rstrip(".… ").lower()
        h, a = (x.lower().startswith(cut) for x in (home, away))
        need(h != a and len(cut) >= 4, "equipo «%s»" % sel)
        return "home" if h else "away"
    return "draw" if sel.lower() == "empate" else side_named(sel, home, away)


def _lk_pick(market, sel, home, away, league):
    new = "mercado «%s»" % market
    m = re.fullmatch(r"(?:Menos/Más|Más/Menos) (%s) (goles|puntos)( \(incl\. prórroga\))?" % NUM, market, re.I)
    if m:
        line = num(m.group(1))
        said = need(re.fullmatch(r"(Más|Menos)(?: (?:de )?(%s))?" % NUM, sel, re.I), "selección")
        need(not said.group(2) or num(said.group(2)) == line, "dos líneas")
        sport = _by_total(line, league, home, away, goals=m.group(2).lower() == "goles")
        need(m.group(2).lower() == "goles" or sport == "Basketball" and (m.group(3) or _hint(league, home, away)), "sin deporte «%s»" % league)
        return dict(_over(said.group(1), line), sport=sport, market_type=_total(line))
    side, sport = _lk_side(sel, home, away), _hint(league, home, away)
    name = {"home": home, "draw": "Empate", "away": away}[side]
    m = re.fullmatch(LK_HCAP, market, re.I)
    if m:                                               # the line printed is the home side's: «2 · Hándicap 1.5» is the away team -1.5
        need(side != "draw", new)
        line, half = num(m.group(2)) * (1 if side == "home" else -1) + 0.0, m.group(1)
        return dict(sport=sport, market_type="OTHER" if half else "ASIAN_HANDICAP", team_side=side, line=line,
                    selection="%s %+g%s" % (name, line, " (%s)" % half if half else ""))
    mk = norm_text(market)
    if mk == "ganador sin empate":
        need(side != "draw", new)
        return dict(sport=sport, market_type="DNB", team_side=side, selection=name + " sin empate (DNB)")
    need(mk == "1x2" or mk.startswith("ganador del partido"), new)
    return dict(sport=sport, market_type="MATCH_1X2", team_side=side, selection=name)


def luckia(lines):
    """A single, as its window prints it."""
    t = Lines(lines)
    t.maybe("Volver")
    t.maybe(r"Uno o varios eventos han sido cancelados\..*")
    t.take("SIMPLE", "no es una simple")
    m = t.take(r"(\d{2})/(\d{2})/(\d{4}) (\d{2}:\d{2})", "fecha")
    placed = "%s-%s-%s %s" % (m.group(3), m.group(2), m.group(1), m.group(4))
    printed = t.next()
    status = need(LK_STATUS.get(printed.lower()), "estado «%s»" % printed)
    teams = t.next().split(" - ")
    need(len(teams) == 2, "equipos")
    home, away = (x.strip() for x in teams)
    sel = t.next()
    odds = num(t.take("(%s)" % NUM, "cuota").group(1))
    market = t.next()
    m = t.take(r"(.+) - (\d{2}:\d{2}) - (\d{2})/(\d{2})/(\d{4})", "fecha del partido")
    league, kickoff = m.group(1), "%s-%s-%s %s" % (m.group(5), m.group(4), m.group(3), m.group(2))
    t.maybe("Ver resultado")
    m = t.take(r"PIN:(?: (\d{10,}))?", "PIN")
    ref = m.group(1) or t.take(r"\d{10,}", "PIN").group()

    def amount(label, rx):
        m = t.take(r"%s:(?: (.+))?" % label, label)
        return need(re.fullmatch(rx, m.group(1) or t.next()), label).group(1)
    need(num(amount("Cuota total", "(%s)" % NUM)) == odds, "dos cuotas")
    stake, payout = money(amount("Importe apostado", EUR)), money(amount("Ganancias totales", EUR))
    need(pays(status, odds, stake, payout), "el cobro no cuadra")
    b = _lk_pick(market, sel, home, away, league)
    need(b["sport"], "sin deporte «%s»" % league)
    return ticket(bookmaker="Luckia", ticket_id=ref, placed_at=placed, kickoff=kickoff, is_live=placed >= kickoff, competition=league,
                  event="%s vs %s" % (home, away), home=home, away=away, market_raw=market, odds=odds, stake=stake,
                  status=status, status_raw=printed, payout=payout, **b), t.rest()


def luckia_handicaps(text):
    """{PIN: (side, line)} of the singles on a handicap, for the ones the AI reads
    (their league doesn't say the sport): it takes the line printed as the chosen team's."""
    out, lines = {}, _lines(text or "")
    for i, l in enumerate(lines):
        m = re.fullmatch(LK_HCAP, l, re.I)
        teams = lines[i - 3].split(" - ") if m and i >= 3 else ()
        ref = m and re.search(r"PIN:\s*(\d{10,})", "\n".join(lines[i:i + 6]))
        if len(teams) != 2 or not ref or not re.fullmatch(NUM, lines[i - 1]):
            continue
        try:
            side = _lk_side(lines[i - 2], teams[0].strip(), teams[1].strip())
        except Unknown:
            continue
        if side != "draw":
            out[ref.group(1)] = side, num(m.group(2)) * (1 if side == "home" else -1) + 0.0
    return out


# ── Sportium (and Versus, the same page) ────────────────────────────────

TA_STATUS = {"ganada": "won", "perdida": "lost", "anulada": "void", "nula": "void", "cash out cobrado": "cashout"}
TA_REF = re.compile(r"\b(?:ID de la apuesta|N[úu]mero de apuesta):\s*(\d{6,})", re.I)
TA_DATE = r"(\d{1,2})/(\d{1,2})/(\d{4}), (\d{1,2}):(\d{2})"


def _ta_pick(market, sel, home, away):
    mk, new = norm_text(re.sub(r"\(", " (", market)), "mercado «%s»" % market
    m = re.fullmatch(r"([+-]) ?de (%s)" % NUM, sel, re.I)
    if m:
        need(mk == "puntos totales prorroga incl", new)
        line = num(m.group(2))
        return dict(_over("más" if m.group(1) == "+" else "menos", line), sport=_by_total(line, home, away) if line >= 100 else _hint(home, away),
                    market_type=_total(line))
    said = _hint(home, away)
    if mk == "ganador con handicap prorroga incl":
        m = need(re.fullmatch(r"(.+) ([+-]%s)" % NUM, sel), new)
        line = num(m.group(2))
        return dict(sport=said or ("Basketball" if COURT.search(home + " / " + away) else None), market_type="ASIAN_HANDICAP",
                    team_side=side_named(m.group(1), home, away), line=line, selection="%s %+g" % (m.group(1), line))
    kind, after = need({"empate no cuenta": ("DNB", " sin empate (DNB)"), "ganador del partido": ("MATCH_1X2", "")}.get(mk), new)
    return dict(sport=said, market_type=kind, team_side=side_named(sel, home, away), selection=sel + after)


def sportium(lines):
    """A single: its card among the last ones settled, or its page of the whole history."""
    t = Lines(lines)
    t.take("Simple", "no es una simple")
    m = t.maybe(TA_DATE)
    printed = t.next()
    status = need(TA_STATUS.get(printed.lower()), "estado «%s»" % printed)
    m = m or t.take(TA_DATE, "fecha")
    placed = "%s-%02d-%02d %02d:%s" % (m.group(3), int(m.group(2)), int(m.group(1)), int(m.group(4)), m.group(5))

    def money_lines():
        t.take("Apuesta total")
        stake = money(t.take(EUR, "importe").group(1))
        t.take("Ganancias")
        return stake, money(t.take(EUR, "ganancias").group(1))
    price, kickoff = "(%s)" % NUM, None
    whole = t.maybe(r"N[úu]mero de apuesta:(?: (\d{6,}))?")
    if whole:
        ref = whole.group(1) or t.take(r"\d{6,}", "referencia").group()
        if t.maybe(r"Canal:"):
            t.next()
        if t.maybe(r"Saldada:"):
            t.take(TA_DATE, "fecha")
        else:
            t.maybe(r"Saldada: ?" + TA_DATE)
        t.take(r"Apuesta: ?%s x 1" % EUR, "importe")
        stake, payout = money_lines()
        t.take("Detalles")
        sel, odds = t.next(), num(t.take(price, "cuota").group(1))
        market, event = t.next(), t.next()
        m = t.maybe(r"Fecha inicio: ?(\d{1,2}) ([a-z]{3,4})\.?, (\d{1,2}:\d{2})")
        if m:
            kickoff = _near(m.group(1), need(MONTHS.get(m.group(2)[:3].lower()), "mes"), m.group(3), placed)
        while t.maybe(r"Fecha (?:fin|saldado): ?.+"):
            pass
    else:
        sel, market, event = t.next(), t.next(), t.next()
        odds = num(t.take(price, "cuota").group(1))
        stake, payout = money_lines()
        t.maybe("Comparte")
        ref = t.take(TA_REF.pattern, "referencia").group(1)
    teams = event.split(" v ")
    need(len(teams) == 2, "equipos")
    home, away = (x.strip() for x in teams)
    need(pays(status, odds, stake, payout), "el cobro no cuadra")
    b = _ta_pick(market, sel, home, away)
    need(b["sport"], "sin deporte «%s»" % market)
    # (which of the two casas it is, the copy says at the top)
    return ticket(bookmaker=None, ticket_id=ref, placed_at=placed, kickoff=kickoff, is_live=bool(kickoff and placed >= kickoff),
                  event="%s vs %s" % (home, away), home=home, away=away, market_raw=market, odds=odds, stake=stake, status=status,
                  status_raw=printed, payout=payout, **b), t.rest()


# ── a whole history ─────────────────────────────────────────────────────

CASAS = ((re.compile(r"\b%s\b" % BF_REF), betfair), (re.compile(r"(?<![A-Za-z])N\s*[º°o]\.?\s*de\s+boleto\b", re.I), retabet),
         (re.compile(r"\bID\s+del\s+cup[oó]n\b", re.I), kambi), (re.compile(r"^\s*%s\s*$" % WX_REF, re.M), winamax),
         (re.compile(r"\bC[oó]digo\s+de\s+la\s+hoja\s+de\s+apuesta\b", re.I), pokerstars),
         (re.compile(r"^\s*PIN:", re.M), luckia), (TA_REF, sportium))
# what may be a bet, or part of one: never thrown away as the page's own words
BETLIKE = re.compile(r"€|@|\d[.,]\d|\b(?:simple|doble|triple|combinada|m[uú]ltiple|sistema|apuesta|apostad[ao]|cuota|"
                     r"bono|gratis|free ?bet|ganada|perdida|premiado|nula|anulad[ao]|cash ?out|retirada|abierta|pendiente|activo|sencilla|cup[oó]n|resultado|boleto|vs?)\b|\S - \S", re.I)
# before the first ticket (menus, the balance…): the end of one cut in two
CUT = re.compile(r"\b%s\b|de boleto|(?:cantidad|importe) apostad[ao]|del cup[oó]n|simple|sencilla|combinada|@ ?\d|cuota|realizada" % BF_REF, re.I)


def _lines(text):
    return [l for l in (" ".join(re.sub("[\u200b-\u200d\u2060\ufeff]", "", l).split()) for l in text.splitlines()) if l]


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

RULED = ("Betfair", "Retabet", "Paf", "Speedybet", "Winamax", "PokerStars", "Luckia", "Sportium", "Versus")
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
