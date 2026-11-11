"""Bet-Analytix CSV export, ported from StakeCalculator_bot's
build_betanalytix_csv (columns, order and codes match the official
Import-Bet-Analytix-Template.csv).

Bookmaker, Tipster, Category, Competition and BetType must match an entry that
already exists in the Bet-Analytix account exactly, or the row is rejected, so
they stay blank: the split by tipster is done with one file per tipster.
Comment stays empty unless the row differs from the slip (half results,
cashouts, freebets, grouped legs), so the adjusted odds/stake are explained.
"""

import csv
import io
import re
from datetime import datetime

from .betlogic import MONEY_EPS, realized_profit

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

EPS = MONEY_EPS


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


def bet_row(b):
    """CSV row for a single (ungrouped) settled bet."""
    profit = realized_profit(b)
    label = b.get("selection") or b.get("market_raw") or "?"
    if b.get("is_parlay") and b.get("legs"):
        label = "Combinada: " + " / ".join(
            (l.get("selection") or "?") + (" (" + l["event"] + ")" if l.get("event") else "")
            for l in b["legs"])
    elif b.get("event") and not _names_team(label, b):
        label += " (" + b["event"] + ")"
    notes = []
    if b.get("is_freebet"):
        notes.append("Freebet")
    if b.get("status") == "cashout":
        notes.append("Cashout %.2f" % (b.get("payout") or 0))
    return _row(b.get("placed_at"), b.get("kickoff"), b.get("created_at"),
                b.get("sport"), label, b["odds"], b["stake"], profit, notes, closing=b.get("closing_odds"))


LEG_RESULT = {"won": "ganada", "lost": "perdida", "void": "nula", "half_won": "½ ganada",
              "half_lost": "½ perdida", "cashout": "cashout", "pending": "pendiente"}


def leg_note(l):
    """'Más de 158.5 @1.82 15.00€ ganada (+12.30)'"""
    p = realized_profit(l)
    return "%s @%.2f %.2f€ %s%s" % (
        l.get("selection") or l.get("market_raw") or "?", l["odds"], l["stake"],
        LEG_RESULT.get(l["status"], l["status"]), "" if p is None else " (%+.2f)" % p)


def group_row(group, legs):
    """CSV row for a group of legs exported as one bet: the Asian line they
    form, or a position of several lines on one match. The comment lists every
    leg with its stake and result."""
    profit = sum(realized_profit(l) for l in legs)
    legs = sorted(legs, key=lambda l: (l.get("line") is None, l.get("line") or 0, l["id"]))
    first = min(legs, key=lambda l: l.get("placed_at") or l.get("created_at") or "")
    label = group["label"]
    if first.get("event"):
        label += " (" + first["event"] + ")"
    # placed at more than one bookmaker: say where each line was
    mixed = len({l.get("bookmaker") for l in legs if l.get("bookmaker")}) > 1
    notes = ["%d apuestas: %s" % (len(legs), " | ".join(
        leg_note(l) + (" [%s]" % l["bookmaker"] if mixed and l.get("bookmaker") else "") for l in legs))]
    if group.get("kind", "asian") == "asian" and not group.get("exact"):
        notes.append("línea aproximada")
    return _row(first.get("placed_at"), first.get("kickoff"), first.get("created_at"),
                first.get("sport"), label, group["odds"], group["stake"], profit, notes)


def _names_team(label, b):
    low = label.lower()
    return any(t and t.lower() in low for t in (b.get("home"), b.get("away")))


def _row(placed, kickoff, created, sport, label, odds, stake, profit, notes, closing=None):
    state, x_odds, x_stake, note = export_state(stake, odds, profit)
    comment = " | ".join(notes + ([note] if note else []))
    return [
        _fmt_date(placed, kickoff, created), "Simple", to_betanalytix_sport(sport),
        label, "%.3f" % x_odds, "%.2f" % x_stake, state,
        "", "", "", "", "",
        "%.3f" % closing if closing and closing > 1 else "",       # Closing: closing odds (CLV)
        "", "", "", "", "", "", comment,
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
