"""Tipsters' picks, and which pick each new bet comes from.

Picks get in two ways: a message forwarded from the tipster's Telegram channel
(its channel says whose it is, its date when it was posted), or a list pasted
in for tipsters whose channel can't be forwarded. When bets are read later
(screenshot or copied history), each one is looked up among the picks: the
same match, posted before the bet, in a compatible market. That pick's tipster
is offered as the bet's, so the user doesn't have to remember it.

Everything here is deterministic: the AI only reads the picks (extract_picks)."""

import re
import unicodedata
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from functools import lru_cache

from . import db
from .betlogic import norm_text
from .config import now_local
from .matching import TRANSLIT, _token_match, team_key, teams_of
# a women's side the pick or the export doesn't mark is the same team
from .matching import loose_same_team as same_team

# Channel title -> tipster, for the channels the user follows. Anything else
# is asked once.
KNOWN = [
    ("Gamester", re.compile(r"gamester|reglas\s+del\s+juego", re.I)),
    ("Betinum", re.compile(r"betinum", re.I)),
    ("BetAlert", re.compile(r"betalert|\b(hard|soft|medium)\b|\bdrops\b|\barbs\b|divergence|prelive|"
                            r"late\s+prematch|teams\s+tracker", re.I)),
]

EARLY = timedelta(days=3)            # a pick's time is its message's (forwarded or written later): bets up to 3 days before count
LATE = timedelta(days=4)             # a bet this long after the pick is not from it
LIST_BEFORE = timedelta(days=3)      # list picks carry a day (often the match's): bets up to 3 days earlier
LIST_AFTER = timedelta(days=1)

# Market families, most specific first: a text's first family is its market.
# Two bets of different families on the same match are different bets.
FAMILIES = [
    ("fouls", r"\bfaltas?\b|\bfouls?\b|infracci"),
    ("offsides", r"fueras?\s+de\s+juego|\boffsides?\b"),
    ("corners", r"c[oó]rner|esquina"),
    ("btts", r"ambos\s+(equipos\s+)?marcan|\bbtts\b|both\s+teams"),
    ("nth_goal", r"\b[2-9]\s*(?:º|ª|er|ro|do|o|to|nd|rd|th)?\s*(?:gol|goal)\b|\b(?:segundo|tercer|cuarto|quinto)\s+gol\b|"
                 r"\b(?:second|third|fourth|fifth|next)\s+goal\b|\b(?:siguiente|pr[oó]ximo)\s+gol\b"),
    ("scorer", r"goleador|\bscorer\b|(?<!teams\s)to\s+score|anytime|marca\s+(un\s+)?gol|marcar[áa]\b|"
               r"cualquier\s+momento|primer\s+gol|first\s+goal"),
    ("assists", r"asistencias?\b|\bassists?\b"),
    ("rebounds", r"\brebotes?\b|\brebounds?\b"),
    ("threes", r"\btriples?\b|\b3\s?pt\b|\bthrees\b|three[\s-]pointers?"),
    ("saves", r"\bparadas\b|\bsaves\b"),
    ("sot", r"a\s+puerta\b|a\s+porta\b|on\s+target|\bsot\b|entre\s+(los\s+)?tres\s+palos"),
    ("shots", r"\btiros?\b(?!\s+(?:de\s+esquina|libres?))|\bremates?\b|\bshots?\b|\bdisparos?\b|\btirs?\b"),
    ("cards", r"\btarjetas?\b|\bcards?\b|amonesta|\bamarillas?\b|booking"),
    ("correct_score", r"resultado\s+(exacto|correcto)|marcador\s+exacto|correct\s+score|exact\s+score"),
    ("htft", r"descanso\s*/\s*final|\bht\s*/\s*ft\b|medio\s+tiempo\s*/\s*final|half\s*time\s*/\s*full\s*time"),
    ("qualify", r"clasifica|to\s+qualify|pasa\s+(de\s+)?ronda|to\s+advance"),
    ("win_to_nil", r"sin\s+encajar|to\s+nil\b|porter[ií]a\s+a\s+cero|clean\s+sheet|valla\s+invicta"),
    ("margin", r"margen\s+de\s+victoria|winning\s+margin"),
    ("handicap", r"h[aá]ndicap|\bspread\b|\b[ae]h\b|run\s+line|puck\s+line|l[ií]nea\s+de\s+carreras"),
    ("total", r"m[aá]s\s+de|(?<!al\s)menos\s+de|\bover\b|\bunder\b|\btotal(es)?\b|\b[ou]\s?\d+[.,]\d+\b|"
              r"m[aá]s\s*/\s*menos|\bm[aá]s\s+\+?\d|(?<!al\s)\bmenos\s+\+?\d|\bo/u\b|"
              r"\d\s+(?:goles|goals|puntos|points|pts)\b|l[ií]nea\s+de\s+gol"),
    # a team and a signed number, nothing else: "Real Madrid -1.5"
    ("handicap", r"(?<![\w.,+-])[+-]\d{1,2}(?:[.,](?:0|25|5|75))?(?![\d.,])"),
    ("winner", r"ganador|\b1x2\b|\bx2\b|\b1x\b|home\s+win|away\s+win|\bdraw\b|empate|moneyline|"
               r"resultado|doble\s+oportunidad|double\s+chance|sin\s+empate|\bdnb\b|\bml\b|"
               r"cuotas?\s+de\s+partido|match\s+odds|\bgana(r|dor)?\b|victoria|\bwinner\b|to\s+win|"
               r"(full\s+time|match)\s+result"),
]
FAMILIES = [(n, re.compile(rx, re.I)) for n, rx in FAMILIES]
# When the bookmaker's words name no family ("Real Madrid" under Betfair's
# "Cuotas de partido"), the market type read from the slip does.
TYPE_FAMILY = {"MATCH_1X2": "winner", "DNB": "winner", "DOUBLE_CHANCE": "winner",
               "ASIAN_HANDICAP": "handicap", "EURO_HANDICAP": "handicap",
               "TOTAL": "total", "ASIAN_TOTAL": "total", "TEAM_TOTAL": "total", "BTTS": "btts",
               "CORRECT_SCORE": "correct_score"}
# "Goztepe más de 2.5" (the goals of one team) is not "más de 3.5" (the match's)
ONE_TEAM = re.compile(r"team\s*total|\b(home|away)\s+(team\s+)?(total|over|under|goals)|goles\s+del?\s+(local|visitante)|"
                      r"\b(local|visitante)\s+(m[aá]s|menos)|\b(over|under|m[aá]s|menos)\s+(del?\s+)?(local|visitante|home|away)\b|\btt\b|\b(it|tt|ti)\s?[12](?![.,\d]|\s*-\s*way)|"
                      r"\btotal\s+[12](?![.,\d]|\s*-\s*way)|(total|goles)\s+individual|\btotals?\s+(home|away)\b", re.I)
COUNTED = {"total", "shots", "sot", "corners", "cards", "fouls", "offsides"}
# counted things with a line, one way or the other: más / menos
OVER_UNDER = COUNTED | {"assists", "rebounds", "threes", "saves"}
# what a player does (or a team: then the team is named, not a person)
PLAYERISH = OVER_UNDER | {"scorer"}


def guess_tipster(title):
    for name, rx in KNOWN:
        if rx.search(title or ""):
            return name
    return None


def tipster_named(user_id, name):
    """The user's tipster with that name (any case), created if missing."""
    for t in db.tipsters(user_id):
        if t["name"].lower() == name.lower():
            return t["id"]
    return db.add_tipster(user_id, name)


def tipster_of_channel(user_id, title):
    """The channel's tipster: remembered, else guessed from its name (and then
    remembered). None if it has to be asked."""
    tid = db.channel_tipster(user_id, title)
    if tid:
        return tid
    name = guess_tipster(title)
    if not name:
        return None
    tid = tipster_named(user_id, name)
    db.set_channel_tipster(user_id, title, tid)
    return tid


def _clean(s):
    s = (s or "").strip()
    return s[:120] or None


# BetAlert's line alerts: "Total Over (3.0) Bet365\nPinnacle (4.25)\nΔ 1.25": lines, not odds
DIVERGENCE = re.compile(r"\(([-+]?\d+(?:[.,]\d+)?)\)[^\n(]*\n\s*pinnacle\s*\(([-+]?\d+(?:[.,]\d+)?)\)", re.I)


def _line_alerts(text):
    """[(label, first, pinnacle)] of the blocks of a line alert. A block is one
    when its Δ is the gap between the two numbers ("Δ 1.25" for 3.0 / 4.25),
    or, without a Δ, when it is about a line (total, spread, handicap): an
    odds alert ("Home win (2.10) Bet365 / Pinnacle (1.95)", "Δ 7%") is not."""
    text = text or ""
    blocks = list(DIVERGENCE.finditer(text))
    out = []
    for i, m in enumerate(blocks):
        label = text[text.rfind("\n", 0, m.start()) + 1:m.start()]
        first, pin = _f(m.group(1)), _f(m.group(2))
        tail = text[m.end():blocks[i + 1].start() if i + 1 < len(blocks) else len(text)]
        d = re.match(r"\s*\n?\s*Δ\s*([-+]?\d+(?:[.,]\d+)?)\s*(%?)", tail)
        about_line = re.search(r"total|over|under|spread|h[aá]ndicap|\bline\b|l[ií]nea", label, re.I)
        if d:
            # a Δ in % is an odds alert; a Δ that is not the gap, a line alert only if
            # it is about a line (BetAlert's Δ can lag: "+1.5 / -4.0, Δ 3.5")
            if d.group(2) or (abs(abs(pin - first) - _f(d.group(1))) > 0.01 and not about_line):
                continue
        elif not about_line:
            continue
        out.append((label, first, pin))
    return out


def fix_divergence(p, text):
    """A line alert read with a line taken for the odds: the bookmaker's line
    is the pick's line, and there are no odds. With several blocks, the one
    of the pick's market."""
    alerts = _line_alerts(text)
    if not alerts:
        return p
    if len(alerts) > 1:
        mine = [a for a in alerts if p.get("market") and (
            _family(a[0]) == _family(p["market"]) and _direction(a[0]) == _direction(p["market"])
            and _side_in(a[0], {}, {}) == _side_in(p["market"], {}, {}))]
        mine = mine or [a for a in alerts if any(v is not None and min(abs(v - a[1]), abs(v - a[2])) < 1e-6
                                                for v in (p.get("line"), p.get("odds")))]
        if len(mine) != 1:
            return p
        alerts = mine
    _, first, pin = alerts[0]
    p = dict(p)
    if p.get("odds") is not None and min(abs(p["odds"] - first), abs(p["odds"] - pin)) < 1e-6:
        p["odds"] = None
    if p.get("line") is None or abs(p["line"] - pin) < 1e-6:
        p["line"] = first
    return p


def repair_divergence():
    """Line alerts saved before fix_divergence: their 'odds' were a line."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id, user_id, odds, line, text FROM picks WHERE text LIKE '%innacle (%'").fetchall()]
    for r in rows:
        f = fix_divergence(r, r["text"])
        if f["odds"] != r["odds"] or f["line"] != r["line"]:
            db.update_pick(r["user_id"], r["id"], odds=f["odds"], line=f["line"])


def drop_betalert_refs():
    """BetAlert alerts stored before only their first line counted: the other
    lines of the same alert (references) stop being picks, unless a bet of
    yours is linked to one."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT p.id, p.user_id, p.channel, p.posted_at, p.text FROM picks p JOIN tipsters t ON t.id=p.tipster_id "
            "WHERE LOWER(t.name)='betalert' AND p.text IS NOT NULL ORDER BY p.id").fetchall()]
        linked = {r[0] for r in c.execute("SELECT DISTINCT pick_id FROM bets WHERE pick_id IS NOT NULL")}
    first, n = set(), 0
    for r in rows:
        key = (r["user_id"], r["channel"], r["posted_at"], r["text"])
        if key not in first:
            first.add(key)
            continue
        if r["id"] not in linked:
            n += db.delete_pick(r["user_id"], r["id"])
    return n


def _is_betalert(tipster_id, channel):
    name = (db.tipster(tipster_id) or {}).get("name", "") if tipster_id else ""
    return name.lower() == "betalert" or guess_tipster(channel or "") == "BetAlert"


def store(user_id, read, tipster_id, channel, posted_at, text, dated=False):
    """Save the picks read from one message (or list). `read` is what
    extract_picks returned; when it found nothing the message is still kept,
    so it can be matched on its words. Returns the pick ids."""
    ids = []
    # BetAlert: the first (bold) line is the bet to place; the other lines of
    # the alert are only references (the other side, other books' prices)
    if read and len(read) > 1 and _is_betalert(tipster_id, channel):
        read = read[:1]
    for p in read or [{}]:
        p = fix_divergence(p, text)
        if p.get("odds") is not None and not 1.01 <= p["odds"] <= 1000:
            p = dict(p, odds=None)                   # not odds: a line, a percentage...
        when = posted_at
        if dated and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.get("date") or ""):
            when = p["date"]                         # a list: the day written next to the pick
        home, away = _clean(p.get("home")), _clean(p.get("away"))
        ids.append(db.add_pick(
            user_id, tipster_id=tipster_id, channel=channel, posted_at=when,
            sport=_clean(p.get("sport")), home=home, away=away,
            event=" vs ".join(x for x in (home, away) if x) or None,
            market=_clean(p.get("market")), line=p.get("line"), odds=p.get("odds"),
            text=(text or "")[:2000] or None))
    return ids


# ── matching ────────────────────────────────────────────────────────────

def _parse(s):
    """(datetime, has_time) of "YYYY-MM-DD[ HH:MM]"; (None, False) if not a date."""
    return _parse_str((s or "").strip()) if isinstance(s, str) or s is None else _parse_str(str(s).strip())


@lru_cache(maxsize=200000)
def _parse_str(s):
    # every bet is matched against every pick: the same dates are read over and over
    for fmt, timed in (("%Y-%m-%d %H:%M", True), ("%Y-%m-%d", False)):
        try:
            return datetime.strptime(s[:16] if timed else s[:10], fmt), timed
        except ValueError:
            continue
    return None, False


def bet_time(b):
    for k in ("placed_at", "kickoff", "created_at"):
        t, timed = _parse(b.get(k))
        if t:
            return t, timed
    return None, False


def in_window(bt, b_timed, p):
    pt, p_timed = _parse(p["posted_at"])
    if not (bt and pt):
        return False
    if not p_timed:                                   # a list pick: a day
        return pt.date() - LIST_BEFORE <= bt.date() <= (pt + LIST_AFTER).date()
    if not b_timed:
        return pt.date() <= bt.date() <= (pt + LATE).date()
    return pt - EARLY <= bt <= pt + LATE


# "Over 4.75 AH", "Under 2.25 asiático": an Asian total, not a handicap
ASIAN_TOTAL = re.compile(r"\b((?:over|under|m[aá]s\s+de|menos\s+de)\s*\(?\s*\d+(?:[.,]\d+)?\s*\)?)\s*"
                         r"(?:ah|al|asian|asi[aá]tic[oa])\b", re.I)


@lru_cache(maxsize=100000)
def families(text):
    out = []
    text = ASIAN_TOTAL.sub(r"\1", text or "")
    for name, rx in FAMILIES:
        if name not in out and rx.search(text):
            out.append(name)
    return tuple(out)


@lru_cache(maxsize=100000)
def _words(text):
    return frozenset(norm_text((text or "").translate(TRANSLIT)).split())


def _named_in(team, words, strict=False):
    """Every word of the team's name is in the text (written its own way:
    'Atl.' for 'Atlético', 'CLE' for 'Cleveland'). Strict, for prose: the
    word itself, or the text's word a short start of it ("interesante" is
    not "Inter")."""
    quals, core = team_key(team)
    if strict:
        return bool(core) and all(any(w == t or (len(w) >= 3 and t.startswith(w)) for w in words) for t in core)
    return bool(core) and all(any(_token_match(t, w) for w in words) for t in core)


# words many clubs share: not enough to say two names are the same club
COMMON = {"united", "utd", "city", "real", "sporting", "athletic", "atletico", "club", "academy", "academia",
          "deportivo", "racing", "inter", "dynamo", "dinamo", "olympic", "olympique", "union", "town", "rovers",
          "wanderers", "county", "state", "university", "universidad", "stars", "rangers", "women", "youth"}


# words that describe a club, not tell it apart ("APEJES Academy" / "Apejes de Mfou")
LABELS = {"academy", "academia", "club"}


def _half_same(x, y):
    """The other team of a match whose first team is the same: one word of
    its own in common is enough ("APEJES Academy" / "Apejes de Mfou")."""
    qa, a = team_key(x)
    qb, b = team_key(y)
    if qa - {"women"} != qb - {"women"}:
        return False
    shared = [(t, u) for t in a for u in b if len(t) >= 4 and t not in COMMON and u not in COMMON and _token_match(t, u)]
    if not shared:
        return False
    # the words that are not shared must not tell them apart: "Real Madrid" / "Atlético
    # Madrid", "Man City" / "Man United", "Zverev A." / "Zverev M."
    rest_a = [t for t in a if t not in LABELS and not any(_token_match(t, u) for u in b)]
    rest_b = [u for u in b if u not in LABELS and not any(_token_match(t, u) for t in a)]
    return not (rest_a and rest_b)


def same_fixture(b, p):
    """2: the pick names both teams of the bet's match; 1: found in its text,
    or the pick names one side of it (tennis, a one-team alert); 0: no."""
    bh, ba = teams_of(b)
    if not (bh and ba):
        return 0
    ph, pa = p.get("home"), p.get("away")
    if ph and pa and ((same_team(ph, bh) and same_team(pa, ba)) or (same_team(ph, ba) and same_team(pa, bh))):
        return 2
    if ph and pa and ((same_team(ph, bh) and _half_same(pa, ba)) or (same_team(pa, ba) and _half_same(ph, bh))
                      or (same_team(ph, ba) and _half_same(pa, bh)) or (same_team(pa, bh) and _half_same(ph, ba))):
        return 1                                       # "APEJES Academy" / "Apejes de Mfou"
    if not (ph or pa):
        # the pick's teams weren't read: both of the bet's on one line of its message
        for row in (p.get("text") or "").splitlines():
            words = _words(row)
            if _named_in(bh, words, strict=True) and _named_in(ba, words, strict=True):
                return 1
    one = ph if ph and not pa else None
    if one and (same_team(one, bh) or same_team(one, ba)):
        return 1
    return 0


def _sides_named(text, b, p):
    """How many sides of the match the text names: 0, 1 or 2."""
    words = _words(text)
    teams = {t for t in (*teams_of(b), p.get("home"), p.get("away")) if t}
    return len({same_team(t, teams_of(b)[0]) for t in teams if _named_in(t, words)})


# A match winner is a handicap line: -0.5 (1X2, Betfair's 3-way "0"), 0 (DNB),
# +0.5 (double chance: the team or the draw).
WINNER_LINE = {"MATCH_1X2": -0.5, "DNB": 0.0, "DOUBLE_CHANCE": 0.5}
DC = re.compile(r"doble\s+oportunidad|double\s+chance|\b1x\b|\bx2\b|\bo\s+empate\b|\bor\s+draw\b|"
                r"\bempate\s+o\b|\bdraw\s+or\b", re.I)
DNB = re.compile(r"sin\s+empate|\bdnb\b|draw\s+no\s+bet|empate\s+no\s+v[aá]lido|apuesta\s+sin", re.I)
DRAW = re.compile(r"\bempate\b|\bdraw\b|\bx\b", re.I)
OVER = re.compile(r"\bover\b|m[aá]s\s+de|\bm[aá]s\s+\+?\d|\bo\s?\d+[.,]\d|\d\s*\+(?!\d)|\bo\s+m[aá]s\b|"
                  r"\bor\s+more\b|\bal\s+menos\b|\bm[ií]nimo\b|\bsuperior\b|\bplus\s+de\b", re.I)
UNDER = re.compile(r"\bunder\b|(?<!al\s)menos\s+de|(?<!al\s)\bmenos\s+\+?\d|\bu\s?\d+[.,]\d|\bo\s+menos\b|"
                   r"\bor\s+less\b|\bm[aá]ximo\b|\binferior\b|\bmoins\s+de\b", re.I)
# the part of the match: "1ª parte", "2nd half", "1er cuarto", "Q3", "2º set", "mapa 1"...
H1 = re.compile(r"\b1\s*[ªaº]?\s*(?:parte|mitad)|\b1\s*(?:er|º)?\s*tiempo|primer[ao]?\s+(?:parte|mitad|tiempo)|"
                r"\b(?:1st|first)\s+half|\b1h\b|\bht\b(?!\s*/)|descanso(?!\s*/)|half[\s-]?time(?!\s*/)", re.I)
H2 = re.compile(r"\b2\s*[ªaº]?\s*(?:parte|mitad)|\b2\s*º?\s*tiempo|segund[ao]\s+(?:parte|mitad|tiempo)|"
                r"\b(?:2nd|second)\s+half|\b2h\b", re.I)
ORD = r"(?:º|ª|er|ro|do|o|to|st|nd|rd|th)"
ORDINALS = {"primer": 1, "first": 1, "segundo": 2, "second": 2, "tercer": 3, "third": 3, "cuarto": 4, "fourth": 4}
PARTS = [
    ("q", re.compile(r"\b([1-4])\s*%s?\s*(?:cuarto|quarter)\b|\bq([1-4])\b|\b([1-4])q\b|"
                     r"\b(primer|segundo|tercer|cuarto|first|second|third|fourth)\s+(?:cuarto|quarter)\b" % ORD, re.I)),
    ("p", re.compile(r"\b([1-3])\s*%s?\s*(?:periodo|period)\b|"
                     r"\b(primer|segundo|tercer|first|second|third)\s+(?:periodo|period)\b" % ORD, re.I)),
    ("s", re.compile(r"\b([1-5])\s*%s\s*set\b|\bset\s*([1-5])\b(?![.,]\d)|"
                     r"\b(primer|segundo|tercer|cuarto|first|second|third|fourth)\s+set\b" % ORD, re.I)),
    ("m", re.compile(r"\bmapa?\s*([1-5])\b(?![.,]\d)|\b([1-5])\s*%s\s*mapa?\b|"
                     r"\b(primer|segundo|tercer|first|second|third)\s+mapa?\b" % ORD, re.I)),
    ("min", re.compile(r"\bprimeros?\s+(\d{1,2})\s*min|\bfirst\s+(\d{1,2})\s*min|\b0\s*-\s*(\d{1,2})\s*min", re.I)),
]
UNITS = [("sets", re.compile(r"\bsets\b|h[aá]ndicap\s+(?:de\s+)?sets?\b|total\s+(?:de\s+)?sets?\b|"
                             r"n[uú]mero\s+de\s+sets?\b|\bset\s+(?:handicap|betting)", re.I)),
         ("games", re.compile(r"\bjuegos\b|\bgames\b", re.I)),
         ("maps", re.compile(r"\bmapas\b|\bmaps\b", re.I))]


@lru_cache(maxsize=100000)
def _period(text):
    """'1h', '2h', 'q3', 's1', 'm2', 'min10'... or None: the whole match."""
    t = text or ""
    if H1.search(t):
        return "1h"
    if H2.search(t):
        return "2h"
    for name, rx in PARTS:
        m = rx.search(t)
        if m:
            g = next(x for x in m.groups() if x)
            return name + str(ORDINALS.get(g.lower(), g))
    return None


@lru_cache(maxsize=100000)
def _unit(text):
    for name, rx in UNITS:
        if rx.search(text or ""):
            return name
    return None


@lru_cache(maxsize=100000)
def _direction(text):
    o, u = OVER.search(text or ""), UNDER.search(text or "")
    return "over" if o and not u else "under" if u and not o else None


@lru_cache(maxsize=100000)
def _family(text):
    """The text's market: its first family; a combination ("ambos marcan y
    más de 2.5") is a market of its own."""
    fams = families(text)
    core = [f for f in ("winner", "btts", "total") if f in fams]
    if len(core) >= 2 and re.search(r"\s(?:y|and|&|\+)\s", text or "", re.I):
        return "+".join(core)
    return fams[0] if fams else None


def _bet_text(b):
    return " ".join(x for x in (b.get("market_raw"), b.get("selection")) if x)


def _bet_family(b):
    return _family(_bet_text(b)) or TYPE_FAMILY.get(b.get("market_type"))


def _pick_text(p):
    return p.get("market") or ((p.get("text") or "") if len(p.get("text") or "") < 400 else "")


def _team_sides(b, p):
    """[(name, 'home'|'away')] for the bet's teams and the pick's, as the bet has them."""
    bh, ba = teams_of(b)
    out = [(bh, "home"), (ba, "away")]
    for t in (p.get("home"), p.get("away")):
        if t:
            side = "home" if bh and same_team(t, bh) else "away" if ba and same_team(t, ba) else None
            if side:
                out.append((t, side))
    return [(t, s) for t, s in out if t]


def _side_in(text, b, p):
    """Which side of the match the words back: 'home', 'away', or None
    (none, or both)."""
    t = text or ""
    m = re.search(r"h[aá]ndicap\s+([12])\b(?![.,]\d)", t, re.I)        # BetAlert: "Handicap 2 (-0.75)"
    if m:
        return "home" if m.group(1) == "1" else "away"
    sides = set()
    if re.search(r"\b1x\b", t, re.I):
        sides.add("home")
    if re.search(r"\bx2\b", t, re.I):
        sides.add("away")
    if re.search(r"\b(home|local|locales)\b", t, re.I):
        sides.add("home")
    if re.search(r"\b(away|visitante|visitantes|visitor)\b", t, re.I):
        sides.add("away")
    words = _words(re.sub(r"\b(m[aá]s|menos)\b", " ", t, flags=re.I))    # "Más/Menos" is not "Man(chester)"
    for name, side in _team_sides(b, p):
        if _named_in(name, words):
            sides.add(side)
    return sides.pop() if len(sides) == 1 else None


def _winner_line(text):
    return 0.5 if DC.search(text or "") else 0.0 if DNB.search(text or "") else -0.5


def _bet_position(b, fam, p):
    """(side, line as a handicap) of a winner or handicap bet."""
    ts, mt = b.get("team_side"), b.get("market_type")
    if mt == "DOUBLE_CHANCE" or ts in ("home_draw", "draw_away", "home_away"):
        return {"home_draw": ("home", 0.5), "draw_away": ("away", 0.5)}.get(ts, (None, None))
    if mt == "EURO_HANDICAP":
        hh = b.get("home_handicap")
        if ts == "draw":
            return "draw", None
        if ts in ("home", "away") and hh is not None:
            return ts, (hh - 0.5 if ts == "home" else -hh - 0.5)
        return (ts if ts in ("home", "away") else None), None
    side = ts if ts in ("home", "away", "draw") else _side_in(b.get("selection") or _bet_text(b), b, p)
    if fam == "winner":
        if side == "draw":
            return "draw", None
        line = WINNER_LINE.get(mt)
        return side, (_winner_line(_bet_text(b)) if line is None else line)
    return side, b.get("line")


def _pick_position(text, fam, p, b):
    """(side, line as a handicap, sign known) of a winner or handicap pick."""
    side = _side_in(text, b, p)
    if side is None:
        # a pick naming one team ("Mashhad" · "Apuesta sin empate"): that team
        one = [t for t in (p.get("home"), p.get("away")) if t]
        if len(one) == 1 and b:
            side = _side_in(one[0], b, p)
    if fam == "winner":
        # "sin empate" names the draw only to rule it out
        if side is None and not DC.search(text) and not DNB.search(text) and DRAW.search(text):
            return "draw", None, True
        return side, _winner_line(text), True
    line = pick_line(p)
    return side, line, line is None or line <= 0 or "+" in text


def _person(text, b, p):
    """The words naming someone who is neither team: a player ('Lamine
    Yamal'), for markets where players are counted."""
    teams = [w for name, _ in _team_sides(b, p) for w in team_key(name)[1]]
    out = set()
    for w in re.findall(r"\b[A-ZÁÉÍÓÚÑÖÜÇ][\w'.-]{2,}", (text or "").translate(TRANSLIT)):
        n = norm_text(w)
        if not n or n in MARKET_WORDS or n.isdigit() or any(_token_match(n, t) for t in teams):
            continue
        out.add(n)
    return out


def _is_player(text, fam, b, p, typed=False):
    if typed or PLAYER_RX.search(text or ""):
        return True
    if fam in PLAYERISH and (fam != "total" or re.search(r"puntos|points|\bpts\b", text or "", re.I)):
        return bool(_person(text, b, p))
    return False


# a player's bet or pick: "Lamine Yamal 2+ faltas", "Realiza 2 o más remates Frattesi", "Jugador X: tiros"
# ("máx. 2 por jugador" in PokerStars' card points is a rule of the team's market, not a player)
PLAYER_RX = re.compile(r"\b\d+\+(?!\d)|(?<!por )(?<!per )\bjugador|(?<!por )(?<!per )\bplayer\b|escalera|\b\d+\s+o\s+m[aá]s\b|\bal\s+menos\s+\d|"
                       r"\bor\s+more\b|\brealiza\b|\beffectue\b", re.I)
# capitalised words of markets, not of people
MARKET_WORDS = set("""
mas menos over under total totales numero tiros tiro remates remate disparos shots shot corners corner
esquina esquinas saques tarjetas tarjeta amarillas booking bookings cards card faltas fouls asistencias
assists rebotes rebounds triples threes paradas saves puntos points pts goles gol goals goal handicap
asiatico asiatica europeo spread moneyline ml linea ganador gana ganar winner win ambos equipos marcan
btts both teams team empate draw doble oportunidad double chance sin dnb resultado final exacto correcto
partido match game equipo jugador player primera primer segunda segundo parte mitad tiempo descanso half
set sets juegos games mapa mapas cuarto quarter periodo period local visitante home away yes no si
cuotas cuota odds alternativo alternativa alt asian european goleador scorer anytime first last puerta
target on to score the de del la el los las y and or o en at in a por un una realiza al menos total
apuesta pick stake unidades fuera fueras juego offsides lineas carreras run puck line runs vs pinnacle
bet365 betfair winamax bwin codere sportium pick live prematch hard soft medium drops arbs divergence
totals max maximo maxima per
""".split())


def pick_line(p):
    """The pick's line, or the one in its market when it wasn't read apart:
    "Total Over (2.5)" -> 2.5, "Over 2.5 goles 1ª parte @1.90 (2u)" -> 2.5,
    "Hándicap -0,5/-1" -> -0.75."""
    if p.get("line") is not None:
        return p["line"]
    return line_in(p.get("market") or "")


NUMBER = r"[-+]?\d+(?:[.,]\d+)?"


@lru_cache(maxsize=100000)
def line_in(text):
    t = text or ""
    t = re.sub(r"(?:@|\bx|\bcuota:?|\bc\.)\s*\d+(?:[.,]\d+)?", " ", t, flags=re.I)              # odds
    t = re.sub(r"\(\s*\d+(?:[.,]\d+)?\s*u(?:nidades?|ds?)?\s*\)|\bstake\s*\S+|"
               r"\b\d+(?:[.,]\d+)?\s*(?:u|uds?|unidades?)\b|\b\d+\s*(?:ª|º|er|st|nd|rd|th)(?!\w)|"
               r"\b[1-4][hq]\b|\bq[1-4]\b|\d+\s*'|\b\d+\s*-\s*\d+\b(?![.,])|\b\d+\s*/\s*\d+\b(?![.,])|"
               r"\btop\s*\d+|(?:->|→|=>)\s*\S+", " ", t, flags=re.I)
    m = re.search(r"(%s)\s*(?:/|,\s+)\s*(%s)" % (NUMBER, NUMBER), t)
    if m:                                                                     # a split line: "0, -0.5"
        a, c = _f(m.group(1)), _f(m.group(2))
        if abs(abs(a) - abs(c)) == 0.5 and (a <= 0) == (c <= 0) or a == 0 or c == 0:
            return (a + c) / 2
    m = re.search(r"(?:over|under|m[aá]s\s+de|menos\s+de|\bo|\bu|h[aá]ndicap(?:\s+[12x](?=\s*\())?|spread)"
                  r"\s*\(?\s*(%s)" % NUMBER, t, re.I)
    if m:
        return _f(m.group(1))
    m = re.search(r"(?<![\w.])[+-]\d+(?:[.,]\d+)?", t)
    if m:
        return _f(m.group(0))
    nums = re.findall(NUMBER, t)
    return _f(nums[-1]) if nums else None


def _f(s):
    return float(s.replace(",", "."))


def _bet_one_team(b, p):
    """True: the bet is on one team's total; False: the match's."""
    if b.get("market_type") == "TEAM_TOTAL":
        return True
    text = _bet_text(b)
    return bool(ONE_TEAM.search(text)) or _sides_named(text, b, p) == 1


MATCH_TOTAL = re.compile(r"total\s+(del\s+)?partido|goles\s+del\s+partido|match\s+total|game\s+total|"
                         r"total\s+(goals|points)\b", re.I)


def _pick_one_team(p, b):
    """The same for a pick, from its market (or the alert's words when it has
    none: "Home total over"); None when it doesn't say, as when it only names
    the match (then the line and the other bets of the match decide)."""
    market = p.get("market") or ""
    text = market or (p.get("text") or "")[:600]
    if ONE_TEAM.search(text):
        return True
    if market and _sides_named(market, b, p) == 1:
        return True
    if MATCH_TOTAL.search(text):
        return False
    return None


def _which_team(text, b, p):
    """For a team total: whose goals ('home' / 'away'), if it says."""
    return _side_in(text, b, p)


GOAL_NO = re.compile(r"\b([2-9])\s*(?:º|ª|er|ro|do|o|to|nd|rd|th)?\s*(?:gol|goal)\b|"
                     r"\b(segundo|tercer|cuarto|quinto|second|third|fourth|fifth|next|siguiente|pr[oó]ximo)\s+(?:gol|goal)\b", re.I)
GOAL_WORDS = {"segundo": 2, "second": 2, "tercer": 3, "third": 3, "cuarto": 4, "fourth": 4, "quinto": 5, "fifth": 5}


def _goal_no(text):
    """2 for "marca el 2º gol"; 'next' for "siguiente gol"; None."""
    m = GOAL_NO.search(text or "")
    if not m:
        return None
    if m.group(1):
        return int(m.group(1))
    return GOAL_WORDS.get(m.group(2).lower(), "next")


def market_fit(b, p):
    """None: the markets are different bets (another market, the other side,
    the other half, another player...); else a bonus for agreeing."""
    btext, ptext = _bet_text(b), _pick_text(p)
    bfam = _bet_family(b)
    pfam = _family(ptext)
    if ptext and not pfam:
        # a pick naming only a team ("Real Madrid", "Gana Alcaraz"): the winner
        if bfam and _side_in(ptext, b, p) and not re.search(r"\d", ptext):
            pfam = "winner"
        else:
            return None                          # words of a market not known: you look at it
    if not pfam:
        return 0 if not ptext else None          # the pick only names the match
    sel = b.get("selection") or ""
    if not bfam and (b.get("team_side") in ("home", "away", "draw") or _side_in(sel, b, p)) and not re.search(r"\d", sel):
        bfam = "winner"                          # "St. Patrick F.C. (descanso)": a team alone wins
    if not bfam:
        return None                              # a market not known (fouls of a player...) is not the pick's
    cross = {bfam, pfam} == {"winner", "handicap"}
    if bfam != pfam and not cross:
        return None
    if _period(btext) != _period(ptext):
        return None                              # the 1st half is not the match
    bu, pu = _unit(btext), _unit(ptext)
    if bu and pu and bu != pu:
        return None                              # games are not sets
    bplayer = _is_player(btext, bfam, b, p, typed=b.get("market_type") == "PLAYER_PROP")
    pplayer = _is_player(ptext, pfam, b, p)
    if bplayer != pplayer:
        return None                              # a player's shots are not the match's shots
    if bplayer and pplayer:
        bp, pp = _person(btext, b, p), _person(ptext, b, p)
        if bp and pp and not any(_token_match(x, y) for x in bp for y in pp):
            return None                          # another player
    score = 1
    if bfam in ("winner", "handicap"):
        bside, bl = _bet_position(b, bfam, p)
        pside, pl, signed = _pick_position(ptext, pfam, p, b)
        if bside and pside and bside != pside:
            return None                          # the other team, or the draw
        if bl is not None and pl is not None:
            d = abs(bl - pl) if signed else min(abs(bl - pl), abs(bl + pl))
            if bfam == pfam == "handicap":
                # a ladder of the alert's line (-1.5 and -2.5 for -1) is its bet; the other sign is not
                if bl * pl < 0 and d > 0.5 + 1e-9:
                    return None
            elif d > (0.5 if bfam == pfam else 0.25) + 1e-9:
                return None                      # 1X2 is not the double chance, nor -1.5
            if d < 0.01:
                score += 1
        return score
    if bfam == "nth_goal":
        if _goal_no(btext) != _goal_no(ptext):
            return None                          # the 2nd goal is not the 3rd
        ts = b.get("team_side")
        bside = ts if ts in ("home", "away") else _side_in(b.get("selection") or btext, b, p)
        pside = _side_in(ptext, b, p)
        if bside and pside and bside != pside:
            return None                          # the other team scores it
        return score + 1 if bside and pside else score
    if bfam == "btts":
        ts = b.get("team_side")
        byes = ts if ts in ("yes", "no") else ("no" if re.search(r"\bno\b", b.get("selection") or "", re.I)
                                                else "yes" if re.search(r"\bs[ií]\b|\byes\b", b.get("selection") or "", re.I)
                                                else None)
        pyes = "no" if re.search(r"\bno\b", ptext, re.I) else "yes"
        return None if byes and byes != pyes else score
    if bfam in OVER_UNDER:
        ts = b.get("team_side")
        bdir = ts if ts in ("over", "under") else (_direction(b.get("selection")) or _direction(btext))
        pdir = _direction(ptext)
        if bdir and pdir and bdir != pdir:
            return None                          # más is not menos
        if bfam in COUNTED and not bplayer:
            theirs_one = _pick_one_team(p, b)
            mine_one = _bet_one_team(b, p)
            if theirs_one is not None and theirs_one != mine_one:
                return None
            if mine_one and theirs_one:
                bw, pw = _which_team(btext, b, p), _which_team(ptext, b, p)
                if bw and pw and bw != pw:
                    return None                  # the other team's goals
        pl = pick_line(p)
        if b.get("line") is not None and pl is not None:
            if abs(abs(b["line"]) - abs(pl)) < 0.01:
                score += 1
        return score
    pl = pick_line(p)
    if b.get("line") is not None and pl is not None and abs(abs(b["line"]) - abs(pl)) < 0.01:
        score += 1
    return score


OTHER_MARKET = -10      # same match, another market: still offered (the market you wanted may not be open)


# a player plays several matches in a few days (tennis, darts...): one name is not the match
INDIVIDUAL = re.compile(r"tennis|tenis|table|darts|dardos|snooker|mma|boxing|boxeo|badminton|esports|chess|golf", re.I)
ONE_TEAM_GAP = timedelta(hours=24)


def _one_team_near(b, p, bt):
    """0.5 when one team is the same and the other is named another way the
    names don't tell ('Kachin United FC' / 'Manaw FC'), the bet within 24 hours
    of the pick, in a team sport: a club plays one match a day.
    Scores below a match with both teams named alike."""
    if INDIVIDUAL.search((b.get("sport") or "") + " " + (p.get("sport") or "")):
        return 0
    bh, ba = teams_of(b)
    ph, pa = p.get("home"), p.get("away")
    if not (bh and ba and ph and pa):
        return 0
    pt = _parse(p.get("posted_at"))[0]
    if not (bt and pt) or abs(bt - pt) > ONE_TEAM_GAP:
        return 0
    others = [(o, q) for t, u, o, q in ((ph, bh, pa, ba), (pa, ba, ph, bh), (ph, ba, pa, bh), (pa, bh, ph, ba))
              if same_team(t, u)]
    if not others:
        return 0
    # the other team a word alike but not the same ('Real Madrid' / 'Real Sociedad'):
    # another club, not another name of the same one; unless the word is its own
    # (a town, not 'Real'): 'Geneve Elite Basket' / 'Ravens de Geneve', a club a day
    o, q = others[0]
    shared = [x for x in team_key(o)[1] for y in team_key(q)[1] if _token_match(x, y)]
    if shared:
        return 1 if any(len(x) >= 4 and x not in COMMON for x in shared) else 0
    return 0.5


def candidates(b, picks):
    """[(score, -seconds after the pick, pick)] best first. A pick of the same
    match in another market scores below zero: never taken for sure, but
    offered (an alert for "Team -1.5" you took as "Team over 1.5")."""
    bt, timed = bet_time(b)
    out = []
    for p in picks:
        if not p.get("tipster_id") or not in_window(bt, timed, p):
            continue
        fx = same_fixture(b, p) or _one_team_near(b, p, bt)
        if not fx:
            continue
        mf = market_fit(b, p)
        if mf is None and _same_numbers(b, p):
            mf = 1                               # the line and odds you wrote for it: the slip read its market oddly
        pt = _parse(p["posted_at"])[0]
        out.append((fx * 2 + (OTHER_MARKET if mf is None else mf), -abs((bt - pt).total_seconds()), p))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return out


def _same_numbers(b, p):
    """The bet has the pick's line and odds exactly ("Under 167.5@1.71" forwarded
    with the alert), the same way (más / menos, the sign)."""
    po, bo, pl, bl = p.get("odds"), b.get("odds"), pick_line(p), b.get("line")
    if None in (po, bo, pl, bl) or abs(po - bo) > 0.005 or abs(abs(pl) - abs(bl)) > 0.01:
        return False
    pd, bd = _direction(_pick_text(p)), _direction(b.get("selection")) or _direction(_bet_text(b))
    if pd and bd and pd != bd:
        return False
    return not (pd is None and bd is None and pl * bl < 0)


def name_doubts(b, picks):
    """Picks that would be the bet's if its team names were the same clubs
    (the names don't tell): one team alike, or a word of its own in common in
    each (matching.name_gaps). Two matches that share nothing but the hour and
    the odds are no doubt. Best first, at most 3."""
    from .matching import name_gaps
    bt, timed = bet_time(b)
    bh, ba = teams_of(b)
    if not (bt and bh and ba):
        return []
    out = []
    for p in picks:
        if not p.get("tipster_id") or not in_window(bt, timed, p):
            continue
        ph, pa = p.get("home"), p.get("away")
        if not (ph or pa) or same_fixture(b, p) or _one_team_near(b, p, bt):
            continue
        mf = market_fit(b, p)
        pt = _parse(p["posted_at"])[0]
        if not name_gaps((bh, ba), (ph, pa), swap=True):
            continue
        out.append((OTHER_MARKET if mf is None else mf, -abs((bt - pt).total_seconds()) if pt else 0, p))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p for _, _, p in out[:3]]


def suggestions(user_id, bets):
    """{bet id: {tipster_id, pick_id, channel, sure, others, other_market}}
    for the bets a pick explains. `sure` is False when picks of several
    tipsters fit equally well (then `others` lists them all, best first) or
    when the only pick is of the same match but another market."""
    bets = [b for b in bets if b.get("event") or b.get("home")]
    times = [t for t in (bet_time(b)[0] for b in bets) if t]
    if not times:
        return {}
    start = (min(times) - LATE - timedelta(days=1)).strftime("%Y-%m-%d")
    end = (max(times) + LIST_BEFORE + timedelta(days=1)).strftime("%Y-%m-%d 23:59")
    picks = db.picks_between(user_id, start, end)
    if not picks:
        return {}
    out = {}
    tops = {}
    for b in bets:
        c = candidates(b, picks)
        if not c:
            continue
        top = c[0]
        tips = []
        for score, _, p in c:
            if p["tipster_id"] not in tips:
                tips.append(p["tipster_id"])
        rivals = [x for x in c[1:] if x[2]["tipster_id"] != top[2]["tipster_id"] and x[0] == top[0]]
        other = top[0] < 0
        out[b["id"]] = {"tipster_id": top[2]["tipster_id"], "pick_id": top[2]["id"],
                        "channel": top[2].get("channel"), "sure": not rivals and not other,
                        "others": tips if rivals else [top[2]["tipster_id"]], "other_market": other,
                        "doubt": False}
        tops[b["id"]] = (top[0], top[2])
    _doubts(user_id, bets, times, out, tops, picks)
    _covers(user_id, bets, out)
    return out


def _covers(user_id, bets, out):
    """A bet that, with another one of the same pick, makes up that pick's
    bet exactly is the pick's too: "Betis sin empate" placed as Betis 1X2
    plus a draw sized to refund it (7.5 @ 2.10 + 3 @ 3.50 = AH 0 @ 1.50).
    The draw alone looks like another market; together they are the pick."""
    from .equivalence import fit
    byid = {b["id"]: b for b in bets}
    for bid, s in out.items():
        if s["sure"] or not s.get("pick_id"):
            continue
        b = byid.get(bid)
        if not b or b.get("odds") is None or b.get("stake") is None:
            continue
        mates = [byid[i] for i, o in out.items() if i != bid and o["sure"] and o.get("pick_id") == s["pick_id"]]
        mates += [m for m in db.bets_where(user_id, "pick_id=? AND state='saved'", (s["pick_id"],))
                  if m["id"] != bid and m["id"] not in byid]
        for m in mates:
            if m.get("odds") is None or m.get("stake") is None:
                continue
            f = fit([m, b])
            if f and f.exact and f.side == m.get("team_side"):
                s.update(tipster_id=m.get("tipster_id") or s["tipster_id"], sure=True, other_market=False,
                         doubt=False, others=[m.get("tipster_id") or s["tipster_id"]], covers=m["id"])
                break


def _kind(b, p):
    """What kind of bet, whatever the slip's reading called it: the market
    family and, for counted markets, más or menos and whose ("Goztepe más de
    2.5" read as TOTAL is still a team total)."""
    fam = _bet_family(b) or b.get("market_type") or ""
    if fam not in COUNTED:
        return (fam, None, None, None)
    ts = b.get("team_side")
    one = _bet_one_team(b, p)
    return (fam, one, ts if ts in ("over", "under") else _direction(b.get("selection")),
            _which_team(_bet_text(b), b, p) if one else None)


def _same_team_parts(b, o, p):
    """Two bets backing the same team in winner / handicap markets that both
    fit the pick: parts of its one bet (a double chance and a draw no bet
    for +0.25, 1X2 and -1.5 for -1), not two bets competing for it."""
    fb, fo = _kind(b, p)[0], _kind(o, p)[0]
    if fb not in ("winner", "handicap") or fo not in ("winner", "handicap"):
        return False
    sb, so = _bet_position(b, fb, p)[0], _bet_position(o, fo, p)[0]
    return bool(sb) and sb == so and sb != "draw" and market_fit(o, p) is not None


def _doubts(user_id, bets, times, out, tops, picks):
    """One pick, several bets of its match: the one that fits it best is its
    ("Goztepe más de 2.5" for "Goztepe over 2.5", not the match's "más de
    3.5"); any that fits it worse is left in doubt, for you to look at, never
    saved with it on its own. Lines of the same market and side (a handicap
    split in -1.5 and -2.5) are one bet, merged: they stay."""
    sure = {bid for bid, s in out.items() if s["sure"]}
    if not sure:
        return
    lo = (min(times) - timedelta(days=1)).strftime("%Y-%m-%d")
    hi = (max(times) + timedelta(days=1)).strftime("%Y-%m-%d 23:59")
    pool = {b["id"]: b for b in db.bets_where(
        user_id, "state IN ('draft','saved') AND COALESCE(NULLIF(placed_at,''), NULLIF(kickoff,''), created_at) "
                 "BETWEEN ? AND ?", (lo, hi))}
    pool.update({b["id"]: b for b in bets})
    timed = sorted((t, o["id"]) for o in pool.values() for t in [bet_time(o)[0]] if t)
    keys = [t for t, _ in timed]
    for bid in sure:
        b = pool[bid]
        score, p = tops[bid]
        bt = bet_time(b)[0]
        near = timed[bisect_left(keys, bt - timedelta(days=1)):bisect_right(keys, bt + timedelta(days=1))]
        for o in (pool[i] for _, i in near):
            if o["id"] == bid or (b.get("group_id") and o.get("group_id") == b["group_id"]):
                continue
            if o.get("pick_id") == p["id"]:
                continue                               # already saved with it: the same bet, split
            if _kind(o, p) == _kind(b, p) and (o.get("team_side") or "") == (b.get("team_side") or "") \
                    and (_kind(b, p)[0] in ("handicap", "total") or o.get("line") == b.get("line")):
                continue                               # the same bet at two bookmakers, or lines of one (-1.5 / -2.5)
            if _same_team_parts(b, o, p):
                continue                               # "Ceuta o empate" + "Ceuta sin empate" for Ceuta +0.25
            c = candidates(o, [p])
            if not c or c[0][0] < score:
                continue                               # fits it worse: this one is the pick's
            best = candidates(o, picks)
            if best and best[0][2]["id"] != p["id"]:
                continue                               # it is another pick's bet
            out[bid].update(sure=False, doubt=True)    # fits it as well or better: you decide
            break


BET_TIME = "COALESCE(NULLIF(placed_at,''), NULLIF(kickoff,''), created_at)"


def late_link(user_id, pick_ids):
    """A pick that arrives AFTER its bet: the bets it now explains, whatever
    you did with them meanwhile.
    - saved with that tipster: they get the pick (and channel) silently;
    - marked as OddsHub from a history (no pick existed then): back to waiting;
    - still waiting, or saved by hand with another tipster: returned, to offer
      saving them with the pick's tipster.
    Only bets of the new picks' days, and that the new picks explain (not
    those an older pick of the same tipster explained). Returns (bets, tipster_id)."""
    new = [p for p in (db.get_pick(user_id, i) for i in pick_ids) if p and p.get("tipster_id")]
    if not new:
        return [], None
    tips = {p["tipster_id"] for p in new}
    times = [t for t in (_parse(p["posted_at"])[0] for p in new) if t]
    if not times:
        return [], None
    lo = (min(times) - LIST_BEFORE - timedelta(days=1)).strftime("%Y-%m-%d")
    hi = (max(times) + LATE + timedelta(days=1)).strftime("%Y-%m-%d 23:59")
    near = " AND %s BETWEEN ? AND ?" % BET_TIME

    def explained(bets):
        return [b for b in bets if (lambda c: c and c[0][0] >= 0)(candidates(b, new))]

    qs = ",".join("?" * len(tips))
    stamp(user_id, [b["id"] for b in explained(db.bets_where(
        user_id, "state='saved' AND pick_id IS NULL AND tipster_id IN (%s)" % qs + near, (*tips, lo, hi)))])
    # an OddsHub mark you made in a history (not the OddsHub file itself): undone if a pick explains it
    marked = explained(db.bets_where(user_id, "state='oddshub' AND COALESCE(oddshub_claimed,0)=0 AND batch_id IN "
                                              "(SELECT id FROM batches WHERE COALESCE(source,'')!='oddshub')" + near,
                                     (lo, hi)))
    for b in marked:
        s = suggestions(user_id, [b]).get(b["id"])
        if s and s["tipster_id"] in tips and s["sure"]:
            for leg in [b] + ([o for o in db.bets_where(user_id, "group_id=?", (b["group_id"],)) if o["id"] != b["id"]]
                              if b.get("group_id") else []):
                db.update_bet(user_id, leg["id"], state="draft", tipster_id=None)
    waiting = explained(db.bets_where(user_id, "state='draft'" + near, (lo, hi)))
    # saved by hand with another tipster, or with a pick that is not their tipster's
    by_hand = explained(db.bets_where(
        user_id, "state='saved' AND tipster_id IS NOT NULL AND (pick_id IS NULL OR pick_id NOT IN "
                 "(SELECT id FROM picks WHERE picks.tipster_id=bets.tipster_id))" + near, (lo, hi)))
    sugg = suggestions(user_id, waiting + by_hand)
    ids = {p["id"] for p in new}
    found = []
    for b in waiting + by_hand:
        s = sugg.get(b["id"])
        if not s:
            continue
        mine = [t for t in s["others"] if t in tips]
        if not mine or (b["state"] == "saved" and (not s["sure"] or b["tipster_id"] == mine[0]
                                                   or s["pick_id"] not in ids)):
            continue
        found.append((mine[0], b))
    if not found:
        return [], None
    count = {}
    for t, _ in found:
        count[t] = count.get(t, 0) + 1
    tid = max(count, key=count.get)
    return [b for t, b in found if t == tid], tid


def review(user_id):
    """«Revisar todos los picks»: what sending each one again would find, all at once.
    Bets saved with their tipster get their pick here; the rest is only told, to
    be saved by you: {linked, found: [{bet, pick, tipster_id}], unsure} (`unsure`:
    waiting bets that picks of several tipsters explain)."""
    bare = [b["id"] for b in db.bets_where(user_id, "state='saved' AND tipster_id IS NOT NULL AND pick_id IS NULL")]
    stamp(user_id, bare)
    linked = sum(1 for i in bare if db.get_bet(user_id, i).get("pick_id"))
    rows = db.bets_where(
        user_id, "state='draft' OR (state='oddshub' AND COALESCE(oddshub_claimed,0)=0 AND batch_id IN "
                 "(SELECT id FROM batches WHERE COALESCE(source,'')!='oddshub')) OR (state='saved' AND tipster_id IS NOT NULL AND "
                 "(pick_id IS NULL OR pick_id NOT IN (SELECT id FROM picks WHERE picks.tipster_id=bets.tipster_id)))", order="id DESC")
    sugg, found, unsure = suggestions(user_id, rows), [], 0
    for b in rows:
        s = sugg.get(b["id"])
        if not s or s["other_market"] or not s["tipster_id"] or b["tipster_id"] == s["tipster_id"] and b["state"] == "saved":
            continue
        if s["sure"]:
            found.append({"bet": b, "pick": db.get_pick(user_id, s["pick_id"]), "tipster_id": s["tipster_id"]})
        elif b["state"] == "draft" and len(s["others"]) > 1:
            unsure += 1
    return {"linked": linked, "found": found, "unsure": unsure}


def unread(user_id, limit=20):
    """The latest picks whose message was kept but never read (the AI failed): to read them again."""
    since = (now_local() - timedelta(days=14)).strftime("%Y-%m-%d")
    return [p for p in db.recent_picks(user_id, 400) if not p.get("home") and not p.get("market") and (p.get("text") or "").strip()
            and p.get("tipster_id") and (p.get("posted_at") or "") >= since][:limit]


def fill(user_id, pick_id, read):
    """An unread() pick with what its message says, now read; its other picks are added next to it."""
    old = db.get_pick(user_id, pick_id)
    if not old or not read:
        return []
    ids = store(user_id, read, old["tipster_id"], old.get("channel"), old["posted_at"], old.get("text"))
    new = db.get_pick(user_id, ids[0])
    db.update_pick(user_id, pick_id, **{f: new[f] for f in db.PICK_FIELDS if new.get(f) is not None})
    db.delete_pick(user_id, ids[0])
    return [pick_id] + ids[1:]


def _when_text(t):
    return t.strftime("%d/%m %H:%M") if t else "?"


def why_not(user_id, pick):
    """Why a pick finds no bet to offer: the bet of its match nearest in time
    and what keeps them apart, in a sentence for you."""
    return why_not_offer(user_id, pick)[0]


def why_not_offer(user_id, pick):
    """(why_not's sentence, the bet to offer anyway or None). Offered when only
    the time keeps them apart and the bet is at most a day before the pick
    (a pick's time is the message's: forwarded later, a clock off, a bet
    placed on a tip before the alert came), or when it is the only bet of
    that match and market saved with another tipster or as OddsHub."""
    if not pick.get("tipster_id"):
        return "El pick no tiene tipster: elígelo primero.", None
    pt, _ = _parse(pick.get("posted_at"))
    if not pt:
        return "El pick no tiene fecha.", None
    lo = (pt - timedelta(days=7)).strftime("%Y-%m-%d")
    hi = (pt + timedelta(days=7)).strftime("%Y-%m-%d 23:59")
    rows = db.bets_where(user_id, "state IN ('draft','saved','oddshub') AND %s BETWEEN ? AND ?" % BET_TIME, (lo, hi))
    same = [b for b in rows if same_fixture(b, pick)]
    match = pick.get("event") or " vs ".join(x for x in (pick.get("home"), pick.get("away")) if x) or "ese partido"
    if not same:
        return "No encuentro ninguna apuesta de %s en la semana del pick (mira que los equipos se llamen parecido)." % match, None
    far = lambda b: abs(((bet_time(b)[0] or pt) - pt).total_seconds())
    fits = [b for b in same if in_window(*bet_time(b), pick) and market_fit(b, pick) is not None]
    b = min(fits or same, key=far)
    name = "#%d %s" % (b["id"], (b.get("selection") or b.get("market_raw") or "").strip())
    bt, btimed = bet_time(b)
    if not in_window(bt, btimed, pick):
        early = bt and bt < pt and pt - bt <= timedelta(days=1) and market_fit(b, pick) is not None \
            and not (b["state"] == "saved" and b.get("pick_id") == pick["id"])
        return ("La apuesta %s es del %s y el pick del %s: solo cuentan las apuestas de 3 días antes del pick "
                "a 4 días después." % (name, _when_text(bt), _when_text(pt))
                + (" Si es suya igualmente, guárdala con el botón." if early else "")), b if early else None
    if market_fit(b, pick) is None:
        return "La apuesta %s es de otro mercado, del otro lado o de otra línea que el pick (%s)." % (
            name, pick.get("market") or "sin mercado"), None
    if b["state"] == "saved" and b.get("pick_id") == pick["id"]:
        return "Ya está enlazada: apuesta %s." % name, None
    if b["state"] == "saved":
        who = (db.tipster(b["tipster_id"], user_id) or {}).get("name", "?")
        if b["tipster_id"] == pick["tipster_id"]:
            return "La apuesta %s ya está guardada con %s, con otro pick suyo." % (name, who), None
        return "La apuesta %s está guardada con %s, y otro pick encaja igual o mejor. Si es de este, guárdala con el botón." % (name, who), b
    if b["state"] == db.OUTSIDE:
        return "La apuesta %s está como OddsHub (de su CSV). Si es de este pick, guárdala con el botón." % name, b
    return "La apuesta %s encaja, pero otro pick de otro tipster encaja igual de bien. Si es de este, guárdala con el botón." % name, b


def stamp(user_id, bet_ids):
    """Saved bets get the pick of their tipster that explains them, and its
    channel (stats per BetAlert channel): the best one, or, when another
    tipster's fits better, their own tipster's best."""
    bets = [b for b in (db.get_bet(user_id, i) for i in bet_ids) if b and b.get("tipster_id")]
    sugg = suggestions(user_id, bets)
    picks = None
    for b in bets:
        s = sugg.get(b["id"])
        if not s:
            continue
        if s["tipster_id"] == b["tipster_id"] and not s.get("other_market"):
            pick_id, channel = s["pick_id"], s["channel"]
        else:
            if picks is None:
                times = [t for t in (bet_time(x)[0] for x in bets) if t]
                picks = db.picks_between(user_id, (min(times) - LATE - timedelta(days=1)).strftime("%Y-%m-%d"),
                                         (max(times) + LIST_BEFORE + timedelta(days=1)).strftime("%Y-%m-%d 23:59"))
            mine = [p for score, _, p in candidates(b, picks) if p["tipster_id"] == b["tipster_id"] and score >= 0]
            if not mine:
                continue                               # a pick of another market is not this bet's
            pick_id, channel = mine[0]["id"], mine[0].get("channel")
        db.update_bet(user_id, b["id"], pick_id=pick_id, channel=channel)


def unlink_wrong_picks():
    """Saved bets linked to a pick that is not theirs: gone, of another
    tipster, of another match, or of another market (before markets such as
    a player's fouls, or más and menos, were told apart). The link goes; the
    tipster stays, and their own pick is looked for again."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM bets WHERE state='saved' AND pick_id IS NOT NULL")]
    n = 0
    again = {}
    for b in rows:
        p = db.get_pick(b["user_id"], b["pick_id"])
        if p and p.get("tipster_id") == b.get("tipster_id") and same_fixture(b, p) and (
                market_fit(b, p) is not None or not _family(_pick_text(p))):
            continue                                   # its own, or a pick whose market isn't known: left as it is
        db.update_bet(b["user_id"], b["id"], pick_id=None,
                      channel=None if not p or b.get("channel") == p.get("channel") else b.get("channel"))
        again.setdefault(b["user_id"], []).append(b["id"])
        n += 1
    for u, ids in again.items():
        stamp(u, ids)
    return n


NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def parse_edit(text):
    """What you actually took, written your way -> (market, line, odds):
    'Over 229.5 @ 1.85' -> ('Over 229.5', 229.5, 1.85); 'Más de 2,5 1,90' ->
    ('Más de 2,5', 2.5, 1.9); 'Home win 1.70' -> ('Home win', None, 1.7);
    'Real Madrid -1 2' -> ('Real Madrid -1', -1, 2.0); '1X 1.30' -> ('1X', None, 1.3);
    'Emlak + 19.5' -> ('Emlak +19.5', 19.5, None)."""
    t = " ".join((text or "").split())
    # "Emlak + 19.5" is the line +19.5 (not the odds 19.5); "Madrid - 1.5" too,
    # when it is the only number and looks like a line
    t = re.sub(r"(^|\s)\+\s+(?=\d)", r"\1+", t)
    lone = re.fullmatch(r"(.*?\s)-\s+(\d+(?:[.,](?:0|00|25|5|50|75))?)", t)
    if lone and not NUM.search(lone.group(1)):
        t = lone.group(1) + "-" + lone.group(2)
    odds = None
    m = re.search(r"(?:@|\bcuota\b:?|\bx(?=\d+[.,]\d))\s*(\d+(?:[.,]\d+)?)", t, re.I)
    if m:
        odds = _f(m.group(1))
        t = (t[:m.start()] + t[m.end():]).strip()
    else:
        nums = NUM.findall(t)
        last = nums[-1] if nums else None
        lined = {"total", "handicap"} & set(families(t))
        if last and re.fullmatch(r"\d+(?:[.,]\d+)?", last) and 1.01 <= _f(last) <= 100 \
                and (len(nums) >= 2 or (not lined and "." in last.replace(",", "."))) \
                and t.rstrip().endswith(last):
            odds = _f(last)
            cut = t.rfind(last)
            t = (t[:cut] + t[cut + len(last):]).strip()
    t = re.sub(r"\s+\d{1,3}:\d{1,3}$", "", t)        # the score when you took it: "Home -1.5@1.80 21:26"
    line = line_in(t) if {"total", "handicap"} & set(families(t)) else None
    return t.strip(" -·@,") or None, line, odds


def edit(user_id, pick_id, text):
    """Change a pick to what you actually took (another line, other odds).
    The match stays, so the bet is still found."""
    market, line, odds = parse_edit(text)
    if not market and odds is None:
        return None
    changes = {}
    if market:                                   # only the odds ("@ 1.85"): the line stays
        changes.update(market=market[:120], line=line)
    if odds is not None:
        changes["odds"] = odds
    db.update_pick(user_id, pick_id, **changes)
    return db.get_pick(user_id, pick_id)


def _same_name(a, b):
    f = lambda s: " ".join(unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower().split())
    a, b = f(a), f(b)
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def rewrite(user_id, pick_id, p, text):
    """The pick as you wrote it again (✏️ Corregir): match, market, line and
    odds from what you wrote. It stays where it was (its tipster, channel and
    date), so its bets are still found. One team written that is one of the
    match's keeps the match; odds left out keep the old ones."""
    old = db.get_pick(user_id, pick_id)
    if not old:
        return None
    p = fix_divergence(p, text)
    home, away = _clean(p.get("home")), _clean(p.get("away"))
    if home and not away and any(_same_name(home, x) for x in (old.get("home"), old.get("away"))):
        home, away = old.get("home"), old.get("away")
    odds = p.get("odds") if p.get("odds") is not None and 1.01 <= p["odds"] <= 1000 else old.get("odds")
    db.update_pick(user_id, pick_id, home=home, away=away, event=" vs ".join(x for x in (home, away) if x) or None,
                   sport=_clean(p.get("sport")) or old.get("sport"), market=_clean(p.get("market")),
                   line=p.get("line"), odds=odds,
                   text=(((old.get("text") or "") + "\n✏️ " + text).strip())[:2000])
    return db.get_pick(user_id, pick_id)


def describe(p):
    """One line: 'FC Barcelona vs Atl. Madrid · Número de tiros Menos de 29,5 @ 1.72'."""
    parts = [p.get("event") or ""]
    if p.get("market"):
        parts.append(p["market"])
    line = " · ".join(x for x in parts if x)
    if p.get("odds"):
        line += " @ %s" % ("%.2f" % p["odds"]).rstrip("0").rstrip(".")
    return line
