"""OddsHub (oddshub.io) bet export: a CSV with one bet per row, read directly
(no AI). Every bet is stored under the tipster "OddsHub", with its closing
odds and CLV.

Header: Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,
Result,Profit,Closing Odds,CLV %,... (dates in UTC, ISO 8601)."""

import csv
import io
import re
from datetime import datetime, timezone

from .betlogic import norm_text
from .config import LOCAL_TZ
from .export_betanalytix import SPORTS

TIPSTER = "OddsHub"
REQUIRED = ("Date", "Event", "Market", "Selection", "Odds", "Stake", "Result")

SPORT_ALIASES = {"soccer": "Football", "ice hockey": "Ice hockey", "hockey": "Ice hockey",
                 "american football": "American football", "e-sports": "Esports", "esports": "Esports",
                 "table tennis": "Table tennis", "mma": "MMA", "boxing": "Boxing", "darts": "Darts",
                 "futsal": "Futsal", "volleyball": "Volleyball", "handball": "Handball",
                 "baseball": "Baseball", "rugby union": "Rugby", "rugby league": "Rugby"}
RESULTS = {"won": "won", "win": "won", "lost": "lost", "loss": "lost", "lose": "lost",
           "void": "void", "push": "void", "refund": "void", "refunded": "void", "cancelled": "void",
           "half won": "half_won", "half_won": "half_won", "half-won": "half_won",
           "half lost": "half_lost", "half_lost": "half_lost", "half-lost": "half_lost",
           "cashout": "cashout", "cashed out": "cashout", "cash out": "cashout",
           "pending": "pending", "open": "pending", "": "pending"}


def looks_like(text):
    """True when the text is an OddsHub export (its header line)."""
    first = (text or "").lstrip("﻿").lstrip().split("\n", 1)[0]
    cols = [c.strip() for c in first.split(",")]
    return all(c in cols for c in REQUIRED) and "Closing Odds" in cols and "Bookmaker" in cols


def _num(v):
    try:
        return float(str(v).strip().replace(",", ".")) if str(v).strip() else None
    except ValueError:
        return None


def _local(iso):
    """'2026-11-11T01:03:57.768Z' -> '2026-11-11 02:03' (Europe/Madrid)."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.strip().replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(LOCAL_TZ) if LOCAL_TZ else dt).strftime("%Y-%m-%d %H:%M")


WINTER = re.compile(r"\s*(alpine|cross[- ]country|biathlon|ski jumping|nordic combined|freestyle ski|snowboard|speed skating|luge|bobsle|skeleton)", re.I)


def _sport(s, league=""):
    s = (s or "").strip()
    if WINTER.match(s) or s.lower() not in {x.lower() for x in SPORTS[:-1]} and WINTER.match(league or ""):
        return "Winter sports"
    for name in SPORTS:
        if name.lower() == s.lower():
            return name
    return SPORT_ALIASES.get(s.lower(), "Other")


def _bookmaker(s):
    """'PokerStars ES' -> 'PokerStars' (the country suffix says nothing here);
    'Betfair Sportsbook' -> 'Betfair' (OddsHub lists Betfair twice, as 'Betfair
    ES' and 'Betfair Sportsbook': one account)."""
    s = re.sub(r"\s+[A-Z]{2}$", "", (s or "").strip())
    return re.sub(r"\s+sportsbook$", "", s, flags=re.I) or None


def _fmt_line(x):
    return ("%+g" % x) if x is not None else ""


# a part of the match, or a count other than goals/points: not a full-match market
PERIOD = re.compile(r"1st|2nd|3rd|4th|first|second|\bhalf\b|\b[12]h\b|quarter|\bq[1-4]\b|period|\bsets?\b|"
                    r"inning|\bmap\b|\bht\b", re.I)
STATS = re.compile(r"corner|card|booking|shot|foul|offside|rebound|assist|three", re.I)


def _pick(market, selection, line, home, away):
    """(market_type, team_side, selection text, line) from OddsHub's market
    names: ML, Totals, Spread, Draw No Bet, Player Props, Team Totals..."""
    m, s = (market or "").strip().lower(), (selection or "").strip()
    side = s.lower()
    team = {"home": home, "away": away, "draw": "Empate"}.get(side)
    num = "" if line is None else ("%g" % line)
    spread = "spread" in m or "handicap" in m or m in ("ah", "run line", "puck line")
    if spread and side == "away" and line is not None:
        line = -line + 0.0      # OddsHub writes the home side's handicap: "away -11.5" is the away team +11.5
        num = "%+g" % line
    if (PERIOD.search(m) or STATS.search(m)) and re.fullmatch(r"(home|away)\s+(over|under)", side):
        # "Bookings Totals" / "away over": the away team's cards, over
        who, side = side.split()
        return "OTHER", side, ("%s %s: %s %s" % (market, who.capitalize(), s.split()[1], num)).strip(), line
    if PERIOD.search(m) or STATS.search(m):
        # a part of the match or a stat ("1st Half Totals", "Corners"): its own market, with its line
        return "OTHER", side if side in ("home", "away", "draw", "over", "under") else "other", \
            ("%s: %s %s" % (market, team or s, num)).strip(), line
    if "team total" in m:
        m = "team totals"
    elif "moneyline" in m or "match winner" in m or "match result" in m:
        m = "ml"
    elif "draw no bet" in m:
        m = "dnb"
    elif spread:
        m = "spread"
    elif "total" in m or "over/under" in m:
        m = "totals"
    if m in ("ml", "moneyline", "1x2", "match winner", "winner"):
        return "MATCH_1X2", side if team else "other", team or s, None
    if m in ("draw no bet", "dnb"):
        return "DNB", side if team else "other", (team or s) + " (empate no válido)", None
    if "double chance" in m:                    # «1X», «Home or Draw», «Draw/Away»
        who = frozenset({"1": "home", "x": "draw", "2": "away"}.get(w, w) for w in
                        re.findall(r"home|draw|away|[1x2]", side.replace(norm_text(home) or "\0", "home").replace(norm_text(away) or "\0", "away")))
        for two, name in ((("home", "draw"), "home_draw"), (("draw", "away"), "draw_away"), (("home", "away"), "home_away")):
            if who == frozenset(two):
                return "DOUBLE_CHANCE", name, " o ".join({"home": home, "draw": "empate", "away": away}[w] for w in
                                                         sorted(two, key=lambda w: w == "draw")), None
    if m in ("spread", "handicap", "asian handicap", "ah", "run line", "puck line"):
        return "ASIAN_HANDICAP", side if side in ("home", "away") else "other", \
            "%s %s" % (team or s, _fmt_line(line)), line
    if m in ("totals", "total", "over/under", "goals", "points"):
        if side in ("over", "under"):
            word = "Más de" if side == "over" else "Menos de"
            mt = "ASIAN_TOTAL" if line is not None and abs(line * 4 - round(line * 4)) < 1e-9 \
                and round(line * 4) % 2 == 1 else "TOTAL"
            return mt, side, "%s %s" % (word, num), line
    if m in ("team totals", "team total"):
        where = side + " " + (market or "").lower()         # "Team Totals" / "home over", or "Team Total Home" / "over"
        who = home if "home" in where else away if "away" in where else ""
        if not who:                             # "Miami Heat Over": the team is in the selection
            low = norm_text(s)
            who = next((t for t in (home, away) if t and norm_text(t) and norm_text(t) in low), "")
        word = "Más de" if "over" in side else "Menos de" if "under" in side else s
        return "TEAM_TOTAL", "over" if "over" in side else "under" if "under" in side else "other", \
            ("%s %s %s" % (who, word, num)).strip(), line
    if m in ("btts", "both teams to score"):
        return "BTTS", "yes" if side in ("yes", "si", "sí") else "no", "Ambos marcan: " + s, None
    if "prop" in m:
        # "Pelle Larsson (Points)" with line 13.5: OddsHub doesn't say over/under here
        return "PLAYER_PROP", "other", ("%s %s" % (s, num)).strip(), line
    return "OTHER", side if side in ("home", "away", "draw", "over", "under") else "other", \
        ("%s: %s %s" % (market, team or s, num)).strip(), line


def parse(text):
    """Bets in the shape clean_extracted() takes, plus closing odds and CLV."""
    rows = csv.DictReader(io.StringIO((text or "").lstrip("﻿")))
    out = []
    for r in rows:
        # a row with an unquoted comma has more fields than the header: they come under None
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items() if k is not None and isinstance(v, (str, type(None)))}
        if not r.get("Event") or not r.get("Odds"):
            continue
        parts = re.split(r"\s+v(?:s\.?)?\s+", r["Event"], maxsplit=1)
        home, away = (parts + [""])[:2] if len(parts) == 2 else ("", "")
        line = _num(r.get("Line"))
        mtype, side, label, line = _pick(r.get("Market"), r.get("Selection"), line, home, away)
        status = RESULTS.get(r.get("Result", "").lower(), "pending")
        stake, profit = _num(r.get("Stake")), _num(r.get("Profit"))
        payout = None
        if status != "pending" and stake is not None and profit is not None:
            payout = round(stake + profit, 2) if status != "lost" else 0.0
        out.append({
            "placed_at": _local(r.get("Date")), "kickoff": _local(r.get("Kickoff")),
            "sport": _sport(r.get("Sport"), r.get("League")), "competition": r.get("League") or None,
            "event": "%s vs %s" % (home, away) if home and away else r["Event"],
            "home": home or None, "away": away or None,
            "market_raw": ("%s · %s%s" % (r.get("Market"), r.get("Selection"),
                                          " " + r["Line"] if r.get("Line") else "")),
            "market_type": mtype, "team_side": side, "selection": label,
            "line": line if mtype not in ("MATCH_1X2", "DNB", "BTTS") else None,
            "home_handicap": None,
            "odds": _num(r.get("Odds")), "stake": stake, "currency": r.get("Max Bet Currency") or "EUR",
            "is_freebet": False, "status": status, "payout": payout,
            "is_parlay": False, "legs": [], "confidence": 1.0, "doubts": None,
            "_bookmaker": _bookmaker(r.get("Bookmaker")),
            "_closing": _num(r.get("Closing Odds")),
            "_clv": _num(r.get("CLV %")),
            "_oh": {"date": _local(r.get("Date")), "stake": stake, "profit": profit, "odds": _num(r.get("Odds")), "status": status,
                    "ev": _num(r.get("EV %")), "fair": _num(r.get("Fair At Track")),
                    "closing_fair": _num(r.get("Closing Fair")), "profile": r.get("Profile") or None,
                    "verdict": r.get("Verdict At Track") or None},
        })
    return out
