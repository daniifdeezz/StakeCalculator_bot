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
        need(m, "%s: %r" % (why or rx, self.peek()))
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
    need(max(x, y) >= 0.7 and abs(x - y) >= 0.25, "equipo %r" % name)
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
        need(mk == "total de puntos prorroga incluida" and line >= 100 and min(score) >= 30, "mercado %r" % market)
        return dict(sport="Basketball", market_type="TOTAL", team_side=side, line=line, selection=what), ("TOTAL", side, line, score)
    if mk == "handicap resultado del partido":
        m = need(re.fullmatch(r"(.+?) ([+-]%s)" % NUM, sel), "hándicap")
        side, line = side_named(m.group(1), home, away), num(m.group(2))
        need(total <= 15 and line == int(line), "hándicap")
        return dict(football, market_type="ASIAN_HANDICAP", team_side=side, line=line, selection=sel), ("ASIAN_HANDICAP", side, line, score)
    need(mk in ("cuotas de partido", "descanso") and total <= 15, "mercado %r" % market)
    side = "draw" if norm_text(sel) in ("empate", "el empate") else side_named(sel, home, away)
    if mk == "descanso":                                # who leads at half time: the final score says nothing
        return dict(football, market_type="OTHER", team_side=side, selection="%s (descanso)" % sel), None
    return dict(football, market_type="MATCH_1X2", team_side=side, selection=sel), ("MATCH_1X2", side, None, score)


def betfair(lines):
    """A single, settled and with its details open."""
    t = Lines(lines)
    printed = t.next()
    status = need(BF_STATUS.get(printed.lower()), "estado %r" % printed)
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

RT_STATUS = {"premiado": "won", "no premiado": "lost"}
RT_SPORTS = {"futbol": "Football", "baloncesto": "Basketball", "balonmano": "Handball", "tenis": "Tennis"}
RT_DATE = r"(\d{2})/(\d{2})/(\d{4}) - (\d{2}:\d{2})"


def _rt_date(m):
    return "%s-%s-%s %s" % (m.group(3), m.group(2), m.group(1), m.group(4))


def _rt_pick(market, sel, home, away):
    mk = norm_text(market)
    ou = re.fullmatch(r"([+-]) de (%s)" % NUM, sel)
    if ou and mk in ("mas menos goles", "mas menos puntos"):
        line = num(ou.group(2))
        return dict(market_type="TOTAL" if line * 2 == int(line * 2) else "ASIAN_TOTAL", team_side="over" if ou.group(1) == "+" else "under",
                    line=line, selection="%s de %s" % ("Más" if ou.group(1) == "+" else "Menos", show(line)))
    if mk in ("ganador partido", "1 x 2") and sel in ("1", "X", "2"):
        return dict(market_type="MATCH_1X2", team_side={"1": "home", "X": "draw", "2": "away"}[sel],
                    selection={"1": home, "X": "Empate", "2": away}[sel])
    m = re.fullmatch(r"(.+) \(([+-]?%s)\)" % NUM, sel)
    need(m and mk == "handicap" and m.group(1) in (home, away) and home != away, "mercado %r" % market)
    line = num(m.group(2))
    return dict(market_type="ASIAN_HANDICAP", team_side="home" if m.group(1) == home else "away", line=line,
                selection="%s %+g" % (m.group(1), line))


def retabet(lines):
    """A settled ticket on one match."""
    t = Lines(lines)
    printed = t.next()
    status = need(RT_STATUS.get(printed.lower()), "estado %r" % printed)
    placed = _rt_date(t.take(RT_DATE, "fecha"))
    ref = t.take(r"N[º°o]\.? de boleto: (\d{5,})", "boleto").group(1)
    live = bool(t.maybe("LIVE"))
    sport = need(RT_SPORTS.get(norm_text(t.next())), "deporte")
    league = t.next()
    kickoff = _rt_date(t.take(RT_DATE, "fecha del partido"))
    teams = t.next().split(" - ")
    need(len(teams) == 2, "equipos")
    home, away = (x.strip() for x in teams)
    m = t.take(r"([^:]+): (.+)", "mercado")
    market, sel = m.group(1), m.group(2)
    came = t.take(r"Resultado: (.+)", "resultado").group(1)
    odds = num(t.take(r"Cuota: (%s)" % NUM).group(1))
    t.take("Importe apostado")
    stake = money(t.take(EUR, "importe").group(1))
    t.take("Ganancia" if status == "won" else "Ganancia máxima")      # lost: what it would have paid
    payout = money(t.take(EUR, "ganancia").group(1))
    need(pays("won", odds, stake, payout), "el cobro no cuadra")
    need((came == sel) == (status == "won"), "el resultado no da %s" % status)
    return ticket(bookmaker="Retabet", ticket_id=ref, placed_at=placed, kickoff=kickoff, sport=sport, competition=league, is_live=live,
                  event="%s vs %s" % (home, away), home=home, away=away, market_raw=market, odds=odds, stake=stake,
                  status=status, status_raw=printed, payout=payout if status == "won" else 0.0,
                  **_rt_pick(market, sel, home, away)), t.rest()


# ── a whole history ─────────────────────────────────────────────────────

CASAS = ((re.compile(r"\b%s\b" % BF_REF), betfair), (re.compile(r"\bN\s*[º°o]\.?\s*de\s+boleto\b", re.I), retabet))
# what may be a bet, or part of one: never thrown away as the page's own words
BETLIKE = re.compile(r"€|@|\d[.,]\d|\b(?:simple|doble|triple|combinada|m[uú]ltiple|sistema|apuesta|apostad[ao]|cuota|"
                     r"bono|gratis|free ?bet|ganada|perdida|premiado|nula|anulad[ao]|cash ?out|retirada|abierta|pendiente|resultado|boleto|vs?)\b|\S - \S", re.I)
# before the first ticket (menus, the balance…): the end of one cut in two
CUT = re.compile(r"\b%s\b|de boleto|(?:cantidad|importe) apostad[ao]|simple|combinada|@ ?\d|cuota|realizada" % BF_REF, re.I)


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


def read(text):
    """(bets, text left). Every bet carries `_rule`, and its place in `text` in `_at`."""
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
        except Unknown as e:
            log.info("ticket for the AI: %s", e)
            left.append("\n".join(block).strip())
            continue
        bets.append(dict(b, _rule=True, _at=a))
    if not bets:
        return [], text
    return bets, ("\n\n%s\n\n" % CARD_MARK).join(left)
