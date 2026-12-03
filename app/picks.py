"""Tipsters' picks, and which pick each new bet comes from.

Picks get in two ways: a message forwarded from the tipster's Telegram channel
(its channel says whose it is, its date when it was posted), or a list pasted
in for tipsters whose channel can't be forwarded. When bets are read later
(screenshot or copied history), each one is looked up among the picks: the
same match, posted before the bet, in a compatible market. That pick's tipster
is offered as the bet's, so the user doesn't have to remember it.

Everything here is deterministic: the AI only reads the picks (extract_picks)."""

import re
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from . import db
from .betlogic import norm_text
from .matching import TRANSLIT, _token_match, same_team, team_key, teams_of

# Channel title -> tipster, for the channels the user follows. Anything else
# is asked once.
KNOWN = [
    ("Gamester", re.compile(r"gamester|reglas\s+del\s+juego", re.I)),
    ("Betinum", re.compile(r"betinum", re.I)),
    ("BetAlert", re.compile(r"betalert|\b(hard|soft|medium)\b|\bdrops\b|\barbs\b|divergence|prelive|"
                            r"late\s+prematch|teams\s+tracker", re.I)),
]

EARLY = timedelta(minutes=30)        # clocks differ: a bet "before" the pick by this much still counts
LATE = timedelta(days=4)             # a bet this long after the pick is not from it
LIST_BEFORE = timedelta(days=3)      # list picks carry a day (often the match's): bets up to 3 days earlier
LIST_AFTER = timedelta(days=1)

# Market families, most specific first. Two bets of different families on the
# same match are different bets (shots vs the winner).
FAMILIES = [
    ("fouls", re.compile(r"\bfaltas?\b|\bfouls?\b|infracci", re.I)),
    ("offsides", re.compile(r"fueras?\s+de\s+juego|\boffsides?\b", re.I)),
    ("scorer", re.compile(r"goleador|\bscorer\b|to\s+score|anytime|marca\s+(un\s+)?gol|primer\s+gol", re.I)),
    ("assists", re.compile(r"asistencias?\b|\bassists?\b", re.I)),
    ("shots", re.compile(r"\btiros?\b|remate|\bshots?\b|disparo|\btirs?\b", re.I)),
    ("corners", re.compile(r"c[oó]rner|esquina", re.I)),
    ("cards", re.compile(r"tarjeta|\bcards?\b|amonesta", re.I)),
    ("btts", re.compile(r"ambos\s+(equipos\s+)?marcan|\bbtts\b|both\s+teams", re.I)),
    ("handicap", re.compile(r"h[aá]ndicap|handicap|\bspread\b|\b[ae]h\b", re.I)),
    ("total", re.compile(r"m[aá]s\s+de|menos\s+de|\bover\b|\bunder\b|\btotal\b", re.I)),
    ("winner", re.compile(r"ganador|\b1x2\b|\bx2\b|\b1x\b|home\s+win|away\s+win|\bdraw\b|empate|moneyline|"
                          r"resultado|doble\s+oportunidad|sin\s+empate|\bdnb\b|\bml\b|"
                          r"cuotas?\s+de\s+partido|match\s+odds", re.I)),
]
# When the bookmaker's words name no family ("Real Madrid" under Betfair's
# "Cuotas de partido"), the market type read from the slip does.
TYPE_FAMILY = {"MATCH_1X2": "winner", "DNB": "winner", "DOUBLE_CHANCE": "winner",
               "ASIAN_HANDICAP": "handicap", "EURO_HANDICAP": "handicap",
               "TOTAL": "total", "ASIAN_TOTAL": "total", "TEAM_TOTAL": "total", "BTTS": "btts"}
# "Goztepe más de 2.5" (the goals of one team) is not "más de 3.5" (the match's)
ONE_TEAM = re.compile(r"team\s*total|\b(home|away)\s+(team\s+)?(total|over|under|goals)|goles\s+del?\s+(local|visitante)|"
                      r"\b(local|visitante)\s+(m[aá]s|menos)|\btt\b|\b(it|tt|ti)\s?[12]\b|\btotal\s+[12]\b|"
                      r"individual", re.I)
COUNTED = {"total", "shots", "corners", "cards"}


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


def fix_divergence(p, text):
    """A line alert read with a line taken for the odds: the bookmaker's line
    is the pick's line, and there are no odds."""
    m = DIVERGENCE.search(text or "")
    if not m:
        return p
    first, pin = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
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


def store(user_id, read, tipster_id, channel, posted_at, text, dated=False):
    """Save the picks read from one message (or list). `read` is what
    extract_picks returned; when it found nothing the message is still kept,
    so it can be matched on its words. Returns the pick ids."""
    ids = []
    for p in read or [{}]:
        p = fix_divergence(p, text)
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
    s = (s or "").strip()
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


def families(text):
    return [name for name, rx in FAMILIES if rx.search(text or "")]


def _words(text):
    return set(norm_text((text or "").translate(TRANSLIT)).split())


def _named_in(team, words):
    """Every word of the team's name is in the text (written its own way:
    'Atl.' for 'Atlético', 'CLE' for 'Cleveland')."""
    quals, core = team_key(team)
    return bool(core) and all(any(_token_match(t, w) for w in words) for t in core)


# words many clubs share: not enough to say two names are the same club
COMMON = {"united", "utd", "city", "real", "sporting", "athletic", "atletico", "club", "academy", "academia",
          "deportivo", "racing", "inter", "dynamo", "dinamo", "olympic", "olympique", "union", "town", "rovers",
          "wanderers", "county", "state", "university", "universidad", "stars", "rangers", "women", "youth"}


def _half_same(x, y):
    """The other team of a match whose first team is the same: one word of
    its own in common is enough ("APEJES Academy" / "Apejes de Mfou")."""
    qa, a = team_key(x)
    qb, b = team_key(y)
    return qa == qb and any(len(t) >= 4 and t not in COMMON and any(
        u not in COMMON and _token_match(t, u) for u in b) for t in a)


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
    words = _words(" ".join(x for x in (p.get("text"), ph, pa) if x))
    if _named_in(bh, words) and _named_in(ba, words):
        return 1
    one = ph if ph and not pa else None
    if one and (same_team(one, bh) or same_team(one, ba)):
        return 1
    return 0


# A match winner is a handicap line: -0.5 (1X2, Betfair's 3-way "0") or 0 (DNB).
WINNER_LINE = {"MATCH_1X2": -0.5, "DNB": 0.0}


def _winner_for_handicap(b, mine, theirs, p):
    """A winner bet taken for a handicap alert one step away ("Handicap 2
    (-0.75)" -> the team to win @ 1.60), or a -0.5 / -0.25 / -0.75 handicap
    for a winner pick. Not for -1 or more: that is another bet."""
    if mine == "winner" and "handicap" in theirs:
        eq, line = WINNER_LINE.get(b.get("market_type")), p.get("line")
    elif mine == "handicap" and "winner" in theirs:
        eq, line = -0.5, b.get("line")
    else:
        return False
    return eq is not None and line is not None and abs(line - eq) <= 0.25 + 1e-9


def _sides_named(text, b, p):
    """How many sides of the match the text names: 0, 1 or 2."""
    words = _words(text)
    teams = {t for t in (*teams_of(b), p.get("home"), p.get("away")) if t}
    return len({same_team(t, teams_of(b)[0]) for t in teams if _named_in(t, words)})


def _bet_one_team(b, p):
    """True: the bet is on one team's total; False: the match's."""
    if b.get("market_type") == "TEAM_TOTAL":
        return True
    text = " ".join(x for x in (b.get("market_raw"), b.get("selection")) if x)
    return bool(ONE_TEAM.search(text)) or _sides_named(text, b, p) == 1


MATCH_TOTAL = re.compile(r"total\s+(del\s+)?partido|goles\s+del\s+partido|match\s+total|game\s+total|"
                         r"total\s+(goals|points)\b", re.I)


def _pick_one_team(p, b):
    """The same for a pick, from its market or the alert's words ("Home total
    over"); None when it doesn't say, as when it only names the match (then
    the line and the other bets of the match decide)."""
    market, text = p.get("market") or "", (p.get("text") or "")[:600]
    if ONE_TEAM.search(market) or ONE_TEAM.search(text):
        return True
    if _sides_named(market, b, p) == 1:
        return True
    if MATCH_TOTAL.search(market) or MATCH_TOTAL.search(text):
        return False
    return None


def pick_line(p):
    """The pick's line, or the last number of its market when it wasn't read
    apart ("Total Over (2.5)" -> 2.5; "Erciyes 38 Over 2.5" -> 2.5)."""
    if p.get("line") is not None:
        return p["line"]
    nums = re.findall(r"[-+]?\d+(?:[.,]\d+)?", p.get("market") or "")
    return float(nums[-1].replace(",", ".")) if nums else None


# a player's bet: "Lamine Yamal 2+ faltas", "Baumgartner 3+ tiros"; a pick about players: "3 de Baumgartner"
PLAYER_BET = re.compile(r"\b\d+\+(?!\d)|\bjugador|\bplayer\b", re.I)
PLAYER_PICK = re.compile(r"\b\d+\+(?!\d)|\bjugador|\bplayer\b|escalera", re.I)


def _is_player(b):
    return b.get("market_type") == "PLAYER_PROP" or bool(PLAYER_BET.search(
        " ".join(x for x in (b.get("market_raw"), b.get("selection")) if x)))


def market_fit(b, p):
    """None: the markets are different bets; else a bonus for agreeing."""
    mine = families(" ".join(x for x in (b.get("market_raw"), b.get("selection")) if x))
    if not mine and TYPE_FAMILY.get(b.get("market_type")):
        mine = [TYPE_FAMILY[b["market_type"]]]
    text = p.get("market") or ((p.get("text") or "") if len(p.get("text") or "") < 400 else "")
    theirs = families(text)
    if mine and theirs and mine[0] not in theirs and not _winner_for_handicap(b, mine[0], theirs, p):
        return None
    if theirs and not mine:
        return None                    # a market not known (fouls of a player...) is not the pick's on its own
    if p.get("market") and _is_player(b) != bool(PLAYER_PICK.search(p["market"])):
        return None                    # a player's shots are not the match's shots
    if mine and mine[0] in COUNTED:
        theirs_one = _pick_one_team(p, b)
        if theirs_one is not None and theirs_one != _bet_one_team(b, p):
            return None
    score = 1 if mine and theirs else 0
    pl = pick_line(p)
    if b.get("line") is not None and pl is not None and abs(abs(b["line"]) - abs(pl)) < 0.01:
        score += 1
    return score


OTHER_MARKET = -10      # same match, another market: still offered (the market you wanted may not be open)


def candidates(b, picks):
    """[(score, -seconds after the pick, pick)] best first. A pick of the same
    match in another market scores below zero: never taken for sure, but
    offered (an alert for "Team -1.5" you took as "Team over 1.5")."""
    bt, timed = bet_time(b)
    out = []
    for p in picks:
        if not p.get("tipster_id") or not in_window(bt, timed, p):
            continue
        fx = same_fixture(b, p)
        if not fx:
            continue
        mf = market_fit(b, p)
        pt = _parse(p["posted_at"])[0]
        out.append((fx * 2 + (OTHER_MARKET if mf is None else mf), -abs((bt - pt).total_seconds()), p))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return out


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
    return out


def _kind(b, p):
    """What kind of bet, whatever the slip's reading called it: the market
    family, and for totals whether it is one team's ("Goztepe más de 2.5" read
    as TOTAL is still a team total)."""
    mine = families(" ".join(x for x in (b.get("market_raw"), b.get("selection")) if x))
    fam = mine[0] if mine else TYPE_FAMILY.get(b.get("market_type")) or b.get("market_type") or ""
    return (fam, _bet_one_team(b, p) if fam in COUNTED else None)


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
        user_id, "state IN ('draft','saved') AND COALESCE(placed_at, kickoff, created_at) BETWEEN ? AND ?", (lo, hi))}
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
            if _kind(o, p) == _kind(b, p) and (o.get("team_side") or "") == (b.get("team_side") or "") \
                    and _kind(b, p)[0] in ("handicap", "total"):
                continue                               # lines of one bet, merged into one (-1.5 / -2.5)
            c = candidates(o, [p])
            if not c or c[0][0] < score:
                continue                               # fits it worse: this one is the pick's
            best = candidates(o, picks)
            if best and best[0][0] > c[0][0]:
                continue                               # it is another pick's bet
            out[bid].update(sure=False, doubt=True)    # fits it as well or better: you decide
            break


def late_link(user_id, pick_ids):
    """A pick that arrives AFTER its bet: the bets it now explains, whatever
    you did with them meanwhile.
    - saved with that tipster: they get the pick (and channel) silently;
    - marked as OddsHub from a history (no pick existed then): back to waiting;
    - still waiting, or saved by hand with another tipster: returned, to offer
      saving them with the pick's tipster.
    Returns (bets, tipster_id)."""
    tips = {p["tipster_id"] for p in (db.get_pick(user_id, i) for i in pick_ids) if p and p.get("tipster_id")}
    if not tips:
        return [], None
    for t in tips:
        stamp(user_id, [b["id"] for b in db.bets_where(
            user_id, "state='saved' AND pick_id IS NULL AND tipster_id=?", (t,))])
    # an OddsHub mark you made in a history (not the OddsHub file itself): undone if a pick explains it
    marked = db.bets_where(user_id, "state='oddshub' AND batch_id IN "
                                    "(SELECT id FROM batches WHERE COALESCE(source,'')!='oddshub')")
    for b in marked:
        s = suggestions(user_id, [b]).get(b["id"])
        if s and s["tipster_id"] in tips and s["sure"]:
            for leg in [b] + ([o for o in db.bets_where(user_id, "group_id=?", (b["group_id"],)) if o["id"] != b["id"]]
                              if b.get("group_id") else []):
                db.update_bet(user_id, leg["id"], state="draft", tipster_id=None)
    waiting = db.bets_where(user_id, "state='draft'")
    by_hand = db.bets_where(user_id, "state='saved' AND pick_id IS NULL AND tipster_id IS NOT NULL")
    sugg = suggestions(user_id, waiting + by_hand)
    found = []
    for b in waiting + by_hand:
        s = sugg.get(b["id"])
        if not s:
            continue
        mine = [t for t in s["others"] if t in tips]
        if not mine or (b["state"] == "saved" and (not s["sure"] or b["tipster_id"] == mine[0])):
            continue
        found.append((mine[0], b))
    if not found:
        return [], None
    count = {}
    for t, _ in found:
        count[t] = count.get(t, 0) + 1
    tid = max(count, key=count.get)
    return [b for t, b in found if t == tid], tid


def stamp(user_id, bet_ids):
    """Saved bets whose tipster is the one a pick pointed to keep that pick and
    its channel (stats per BetAlert channel)."""
    bets = [b for b in (db.get_bet(user_id, i) for i in bet_ids) if b and b.get("tipster_id")]
    sugg = suggestions(user_id, bets)
    picks = None
    for b in bets:
        s = sugg.get(b["id"])
        if not s or s.get("other_market") or b["tipster_id"] not in s["others"]:
            continue                                   # a pick of another market is not this bet's
        pick_id, channel = s["pick_id"], s["channel"]
        if s["tipster_id"] != b["tipster_id"]:          # chose the other tipster: its own pick
            picks = picks if picks is not None else db.picks_between(user_id, "0000", "9999")
            mine = [p for score, _, p in candidates(b, picks) if p["tipster_id"] == b["tipster_id"] and score >= 0]
            if not mine:
                continue
            pick_id, channel = mine[0]["id"], mine[0].get("channel")
        db.update_bet(user_id, b["id"], pick_id=pick_id, channel=channel)


def unlink_wrong_picks():
    """Saved bets linked to a pick of another market (before markets such as
    a player's fouls were told apart): the link goes; the tipster stays."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM bets WHERE state='saved' AND pick_id IS NOT NULL")]
    n = 0
    for b in rows:
        p = db.get_pick(b["user_id"], b["pick_id"])
        if p and market_fit(b, p) is None:
            db.update_bet(b["user_id"], b["id"], pick_id=None,
                          channel=None if b.get("channel") == p.get("channel") else b.get("channel"))
            n += 1
    return n


NUM = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _f(s):
    return float(s.replace(",", "."))


def parse_edit(text):
    """What you actually took, written your way -> (market, line, odds):
    'Over 229.5 @ 1.85' -> ('Over 229.5', 229.5, 1.85); 'Más de 2,5 1,90' ->
    ('Más de 2,5', 2.5, 1.9); 'Home win 1.70' -> ('Home win', None, 1.7)."""
    t = " ".join((text or "").split())
    odds = None
    m = re.search(r"(?:@|\bcuota\b:?)\s*(\d+(?:[.,]\d+)?)", t, re.I)
    if m:
        odds = _f(m.group(1))
        t = (t[:m.start()] + t[m.end():]).strip()
    else:
        nums = NUM.findall(t)
        last = nums[-1] if nums else None
        lined = {"total", "handicap"} & set(families(t))
        if last and re.fullmatch(r"\d+[.,]\d+", last) and 1.01 <= _f(last) <= 100 and (len(nums) >= 2 or not lined):
            odds = _f(last)
            cut = t.rfind(last)
            t = (t[:cut] + t[cut + len(last):]).strip()
    m = NUM.search(t)
    line = _f(m.group(0)) if m else None
    return t.strip(" -·@,") or None, line, odds


def edit(user_id, pick_id, text):
    """Change a pick to what you actually took (another line, other odds).
    The match stays, so the bet is still found."""
    market, line, odds = parse_edit(text)
    if not market and odds is None:
        return None
    changes = {"line": line}
    if market:
        changes["market"] = market[:120]
    if odds is not None:
        changes["odds"] = odds
    db.update_pick(user_id, pick_id, **changes)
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
