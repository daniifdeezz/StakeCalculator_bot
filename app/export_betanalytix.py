"""Bet-Analytix CSV export, ported from StakeCalculator_bot's
build_betanalytix_csv (columns, order and codes match the official
Import-Bet-Analytix-Template.csv).

Bookmaker, Tipster, Category, Competition and BetType must match an entry that
already exists in the Bet-Analytix account exactly, or the row is rejected, so
they stay blank: the split by tipster is done with one file per tipster, and
tipster/bookmaker/fixture go in Comment.
"""

import csv
import io
import re
from datetime import datetime

from .betlogic import realized_profit

HEADER = [
    "Date", "Type", "Sport", "Label", "Odds", "Stake", "State",
    "Bookmaker", "Tipster", "Category", "Competition", "BetType",
    "Closing", "EstimatedProbability", "Commission", "Live",
    "Freebet", "Cashout", "EachWay", "Comment",
]

# Exact sport strings Bet-Analytix accepts (keys are the names the extractor
# is told to use). Unknown -> "Football", the safe default.
BET_ANALYTIX_SPORTS = {
    "Football": "Football", "Tennis": "Tennis", "Basketball": "Basketball",
    "Rugby": "Rugby", "Handball": "Handball", "Volleyball": "Volleyball",
    "Ice hockey": "Ice hockey", "American football": "US Football",
    "Canadian football": "Canadian Football", "Aussie rules": "Australian Football",
    "Baseball": "Baseball", "Boxing": "Boxe", "Badminton": "Badminton",
    "Golf": "Golf", "Darts": "Dart", "Snooker": "Snooker", "Cycling": "Cycling",
    "Table tennis": "Table tennis", "Horse racing": "Horse racing",
    "Esports": "eSport", "Cricket": "Cricket", "MMA": "MMA", "Futsal": "Futsal",
    "Water polo": "Water Polo", "Floorball": "Floorball",
    "Motorsport": "Car-Motorbike", "Winter sports": "Alpine Skiing",
}
SPORTS = list(BET_ANALYTIX_SPORTS) + ["Other"]

EPS = 0.01


def to_betanalytix_sport(sport):
    return BET_ANALYTIX_SPORTS.get(sport or "") or "Football"


def export_state(stake, odds, profit):
    """(state, odds, stake, note) that makes Bet-Analytix compute exactly the
    realized profit using only the W / L / C codes the import is known to
    accept. Half results, cashouts and inexact synthetic lines are expressed
    as a win at the effective odds or a loss of the amount actually lost, and
    described in the note."""
    if abs(profit - stake * (odds - 1)) <= EPS:
        return "W", odds, stake, ""
    if abs(profit) <= EPS:
        return "C", odds, stake, ""
    if abs(profit + stake) <= EPS:
        return "L", odds, stake, ""
    if profit > 0:
        return "W", round(1 + profit / stake, 3), stake, (
            "Resultado parcial: cuota real %.3f, stake %.2f" % (odds, stake))
    return "L", odds, round(-profit, 2), (
        "Pérdida parcial: stake real %.2f, perdido %.2f" % (stake, -profit))


def _fmt_date(*candidates):
    for raw in candidates:
        raw = (raw or "").strip()
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(raw[:19], fmt).strftime("%d/%m/%Y %H:%M")
            except ValueError:
                continue
    return ""


def bet_month(*candidates):
    """'YYYY-MM' of the first parsable date, or '' if none."""
    for raw in candidates:
        m = re.match(r"(\d{4})-(\d{2})", (raw or "").strip())
        if m:
            return m.group(1) + "-" + m.group(2)
    return ""


def bet_row(b, tipster):
    """CSV row for a single (ungrouped) settled bet."""
    profit = realized_profit(b)
    label = b.get("selection") or b.get("market_raw") or "?"
    if b.get("is_parlay") and b.get("legs"):
        label = "Combinada: " + " / ".join(
            (l.get("selection") or "?") + (" (" + l["event"] + ")" if l.get("event") else "")
            for l in b["legs"])
    elif b.get("event") and not _names_team(label, b):
        label += " (" + b["event"] + ")"
    tags = []
    if b.get("is_live"):
        tags.append("LIVE")
    if b.get("is_freebet"):
        tags.append("FREEBET")
    if b.get("status") == "cashout":
        tags.append("CASHOUT %.2f" % (b.get("payout") or 0))
    return _row(b.get("placed_at"), b.get("kickoff"), b.get("created_at"),
                b.get("sport"), label, b["odds"], b["stake"], profit,
                tipster, b.get("bookmaker"), b.get("event"), b.get("market_raw"), tags)


def group_row(group, legs, tipster):
    """CSV row for a group of legs exported as the single Asian line it is."""
    profit = sum(realized_profit(l) for l in legs)
    first = min(legs, key=lambda l: l.get("placed_at") or l.get("created_at") or "")
    label = group["label"]
    if first.get("event"):
        label += " (" + first["event"] + ")"
    tags = ["GRUPO #%d: %s" % (group["id"], " + ".join(
        "%s @%.2f %.2f€" % (l.get("selection") or l.get("market_raw"), l["odds"], l["stake"])
        for l in legs))]
    if not group.get("exact"):
        tags.append("línea aproximada")
    return _row(first.get("placed_at"), first.get("kickoff"), first.get("created_at"),
                first.get("sport"), label, group["odds"], group["stake"], profit,
                tipster, first.get("bookmaker"), first.get("event"), "", tags)


def _names_team(label, b):
    low = label.lower()
    return any(t and t.lower() in low for t in (b.get("home"), b.get("away")))


def _row(placed, kickoff, created, sport, label, odds, stake, profit,
         tipster, bookmaker, event, market_raw, tags):
    state, x_odds, x_stake, note = export_state(stake, odds, profit)
    parts = ["Tipster: " + tipster] if tipster else []
    for p in (bookmaker, event, market_raw):
        if p:
            parts.append(p)
    if note:
        parts.append(note)
    comment = " | ".join(parts)
    if tags:
        comment += " [" + "][".join(tags) + "]"
    return [
        _fmt_date(placed, kickoff, created), "Simple", to_betanalytix_sport(sport),
        label, "%.3f" % x_odds, "%.2f" % x_stake, state,
        "", "", "", "", "", "", "", "", "", "", "", "", comment,
    ]


def build_csv(rows):
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    w.writerow(HEADER)
    for r in rows:
        w.writerow(r)
    return out.getvalue().encode("utf-8")


def safe_filename(s):
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", s or "").strip("_")
    return s or "sin_tipster"
