"""Per-tipster statistics, shared by the bot and the web panel.

A synthetic group (EH + EH = AH) counts as ONE bet with the group's stake and
odds, exactly as it is exported, so counts, hit rate and average odds match
what Bet-Analytix shows."""

from collections import OrderedDict
from datetime import timedelta

from . import db
from .betlogic import MONEY_EPS, realized_profit
from .config import now_local

EPS = MONEY_EPS


def _date(b):
    return b.get("placed_at") or b.get("kickoff") or b.get("created_at") or ""


def units(user_id):
    """(settled, pending): settled units sorted by date, each a dict with
    tipster_id, date, stake (money at risk), odds, profit, label."""
    bets = db.bets_where(user_id, "state='saved'")
    settled, pending, groups = [], [], OrderedDict()
    for b in bets:
        if b.get("group_id"):
            groups.setdefault(b["group_id"], []).append(b)
        elif b["status"] == "pending":
            pending.append({"tipster_id": b["tipster_id"], "stake": b["stake"] or 0.0, "date": _date(b),
                            "sport": b.get("sport") or "",
                            "book": b.get("bookmaker") or "", "channel": b.get("channel") or ""})
        else:
            settled.append({
                "tipster_id": b["tipster_id"], "book": b.get("bookmaker") or "", "sport": b.get("sport") or "",
                "channel": b.get("channel") or "",
                "date": _date(b), "odds": b["odds"] or 0.0,
                "stake": 0.0 if b.get("is_freebet") else (b["stake"] or 0.0),
                "profit": realized_profit(b), "label": b.get("selection") or "",
                "clv": b.get("clv"),
            })
    for gid, legs in groups.items():
        g = db.get_group(user_id, gid)
        if not g:
            continue
        # one pick, but its lines may sit at two bookmakers: `parts` keeps
        # each bookmaker's share for the per-bookmaker table
        by_book = OrderedDict()
        for l in legs:
            by_book.setdefault(l.get("bookmaker") or "", []).append(l)
        if any(l["status"] == "pending" for l in legs):
            pending.append({"tipster_id": legs[0]["tipster_id"], "stake": g["stake"],
                            "date": min(_date(l) for l in legs), "sport": legs[0].get("sport") or "",
                            "book": legs[0].get("bookmaker") or "",
                            "channel": next((l["channel"] for l in legs if l.get("channel")), ""),
                            "parts": [{"book": k, "stake": sum(l["stake"] or 0.0 for l in v)}
                                      for k, v in by_book.items()]})
            continue
        date = min(_date(l) for l in legs)
        settled.append({
            "tipster_id": legs[0]["tipster_id"], "book": legs[0].get("bookmaker") or "", "sport": legs[0].get("sport") or "",
            "channel": next((l["channel"] for l in legs if l.get("channel")), ""),
            "date": date,
            "odds": g["odds"], "stake": g["stake"],
            "profit": sum(realized_profit(l) for l in legs), "label": g["label"],
            "parts": [{"book": k, "date": date, "tipster_id": legs[0]["tipster_id"], "label": g["label"],
                       "stake": sum(l["stake"] or 0.0 for l in v),
                       "odds": (sum((l["stake"] or 0.0) * (l["odds"] or 0.0) for l in v)
                                / (sum(l["stake"] or 0.0 for l in v) or 1.0)),
                       "profit": sum(realized_profit(l) for l in v)} for k, v in by_book.items()],
        })
    settled.sort(key=lambda u: u["date"])
    return settled, pending


def _oh_rows(user_id):
    import json
    for b in db.bets_where(user_id, "oh IS NOT NULL AND state != 'discarded'"):
        try:
            yield b, json.loads(b["oh"])
        except ValueError:
            continue


def _in_euros(b, oh):
    """A bet read from a bookmaker and claimed by the export: its stake is in euros."""
    return bool(b.get("oddshub_claimed")) and (b.get("stake") or 0) > 0 and (oh.get("stake") or 0) > 0


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _half(v):
    return max(0.5, int(v * 2 + 0.5) / 2)          # to 0.50 €, halves up


def manual_steps(user_id):
    """The unit's history given with /unidad: [(from 'YYYY-MM-DD[ HH:MM]' or
    '' for the start, euros)], oldest first."""
    import json
    v = db.setting(user_id, "oddshub_unit")
    if not v:
        return []
    try:
        got = json.loads(v)
    except ValueError:
        return []
    if isinstance(got, (int, float)):               # one value, as first stored
        return [("", float(got))]
    return sorted((str(f), float(x)) for f, x in got)


def guessed_steps(user_id):
    """The unit's history read from the bets that are in OddsHub and in a
    bookmaker's history too (euros / units, to 0.50 €): a new value counts
    from the first of 3 bets in a row that agree on it (a bet under the
    bookmaker's limit, or one a bit off, changes nothing)."""
    pts = sorted((_date(b), b["stake"] / oh["stake"]) for b, oh in _oh_rows(user_id) if _in_euros(b, oh))
    if not pts:
        return []
    vals = [_half(r) for _, r in pts]
    smooth = [_half(_median(vals[max(0, i - 2):i + 3])) for i in range(len(vals))]
    steps = [("", smooth[0])]
    for i in range(1, len(smooth)):
        run = smooth[i:i + 3]
        if smooth[i] != steps[-1][1] and len(run) == 3 and len(set(run)) == 1:
            steps.append((pts[i][0], smooth[i]))
    return steps


def oddshub_steps(user_id):
    """(steps, how): the unit's history, 'set' with /unidad or 'guess'."""
    m = manual_steps(user_id)
    if m:
        return m, "set"
    g = guessed_steps(user_id)
    return (g, "guess") if g else ([], None)


def unit_at(steps, date):
    """Euros per unit on `date` (the step in force then; before the first, the first)."""
    v = steps[0][1] if steps else None
    for f, x in steps:
        if not f or f <= (date or ""):
            v = x
    return v


def oddshub_unit(user_id):
    """(the unit's euros now, how), or (None, None) when nothing tells."""
    steps, how = oddshub_steps(user_id)
    return (steps[-1][1], how) if steps else (None, None)


def oddshub_units(user_id, unit=None):
    """OddsHub's settled bets, one per export row, with EV, fair odds, CLV and
    profile. Stake and profit as the export has them (units), or in euros
    with `unit` (euros per unit, or its history as steps, each bet at the
    unit of its day): a bet also read from a bookmaker keeps what it really
    staked and won there."""
    out = []
    for b, oh in _oh_rows(user_id):
        if oh.get("status") in (None, "pending") or oh.get("profit") is None:
            continue
        stake, profit = oh.get("stake") or 0.0, oh["profit"]
        if unit:
            if _in_euros(b, oh):
                real = realized_profit(b) if b.get("status") not in (None, "pending") else None
                k = b["stake"] / oh["stake"]
                stake, profit = b["stake"], real if real is not None else profit * k
            else:
                k = unit_at(unit, _date(b)) if isinstance(unit, list) else unit
                stake, profit = stake * k, profit * k
        out.append({"tipster_id": None, "book": b.get("bookmaker") or "", "sport": b.get("sport") or "",
                    "date": _date(b), "odds": oh.get("odds") or b.get("odds") or 0.0,
                    "stake": stake, "profit": profit,
                    "label": b.get("selection") or "", "clv": b.get("clv"), "ev": oh.get("ev"),
                    "fair": oh.get("fair"), "profile": oh.get("profile"), "push": oh["status"] == "void"})
    out.sort(key=lambda u: u["date"])
    return out


def summarize(us):
    n = len(us)
    wins = sum(1 for u in us if u["profit"] > EPS)
    losses = sum(1 for u in us if u["profit"] < -EPS)
    staked = sum(u["stake"] for u in us)
    profit = sum(u["profit"] for u in us)
    odds = [u["odds"] for u in us if u["odds"]]
    streak_kind, streak = None, 0
    for u in reversed(us):                       # latest first, pushes skipped
        kind = "W" if u["profit"] > EPS else ("L" if u["profit"] < -EPS else None)
        if kind is None:
            continue
        if streak_kind in (None, kind):
            streak_kind, streak = kind, streak + 1
        else:
            break
    peak = cum = drawdown = 0.0
    for u in us:
        cum += u["profit"]
        peak = max(peak, cum)
        drawdown = max(drawdown, peak - cum)
    return {
        "n": n, "wins": wins, "losses": losses, "pushes": n - wins - losses,
        "staked": round(staked, 2), "profit": round(profit, 2),
        "yield": round(profit / staked * 100, 2) if staked else 0.0,
        "hit_rate": round(wins / (wins + losses) * 100, 1) if wins + losses else 0.0,
        "avg_odds": round(sum(odds) / len(odds), 3) if odds else 0.0,
        "streak": (streak_kind, streak) if streak_kind else None,
        "max_drawdown": round(drawdown, 2),
    }


def monthly(us):
    by = OrderedDict()
    for u in us:
        by.setdefault(u["date"][:7] or "sin fecha", []).append(u)
    return OrderedDict((m, summarize(v)) for m, v in by.items())


def curve(us):
    """[(date 'YYYY-MM-DD HH:MM', cumulative profit)] in bet order, starting
    from 0 at the first bet's date so the line shows the first result too."""
    out, cum = ([(us[0]["date"], 0.0)] if us else []), 0.0
    for u in us:
        cum += u["profit"]
        out.append((u["date"], round(cum, 2)))
    return out


def report(user_id, tipster_id=None, month=None, sport=None):
    """Everything the bot and the web need. tipster_id None = all tipsters;
    month 'YYYY-MM' and sport narrow it to that month / sport."""
    settled, pending = units(user_id)
    months_all = sorted({u["date"][:7] for u in settled + pending if len(u.get("date") or "") >= 7}, reverse=True)
    sports_all = sorted({u.get("sport") or "" for u in settled + pending} - {""})
    if month:
        settled = [u for u in settled if (u.get("date") or "").startswith(month)]
        pending = [u for u in pending if (u.get("date") or "").startswith(month)]
    if sport:
        settled = [u for u in settled if u.get("sport") == sport]
        pending = [u for u in pending if u.get("sport") == sport]
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    for u in settled + pending:
        if u["tipster_id"] not in tips:
            t = db.tipster(u["tipster_id"]) if u["tipster_id"] else None
            tips[u["tipster_id"]] = t["name"] if t else "Sin tipster"
    if tipster_id:
        settled = [u for u in settled if u["tipster_id"] == tipster_id]
        pending = [u for u in pending if u["tipster_id"] == tipster_id]
    since = (now_local() - timedelta(days=30)).strftime("%Y-%m-%d")
    per_tipster = []
    for tid in sorted({u["tipster_id"] for u in settled + pending}, key=lambda t: t or 0):
        us = [u for u in settled if u["tipster_id"] == tid]
        s = summarize(us)
        s.update(tipster_id=tid, name=tips.get(tid, "?"),
                 pending=sum(1 for u in pending if u["tipster_id"] == tid),
                 curve=curve(us))
        per_tipster.append(s)
    per_tipster.sort(key=lambda s: -s["profit"])
    # by bookmaker (only once the extension has marked some)
    per_book = []
    by_book_s = [p for u in settled for p in (u.get("parts") or [u])]
    by_book_p = [p for u in pending for p in (u.get("parts") or [u])]
    if any(u["book"] for u in by_book_s + by_book_p):
        for book in sorted({u["book"] for u in by_book_s + by_book_p}):
            s = summarize([u for u in by_book_s if u["book"] == book])
            s.update(name=book or "Sin casa", pending=sum(1 for u in by_book_p if u["book"] == book))
            per_book.append(s)
        per_book.sort(key=lambda s: (s["name"] == "Sin casa", -s["n"]))
    # by channel: which of a tipster's channels (BetAlert has many) the bets
    # came from, once some were recognised from forwarded picks
    per_channel = []
    if any(u.get("channel") for u in settled + pending):
        for ch in sorted({u.get("channel") or "" for u in settled + pending}):
            s = summarize([u for u in settled if (u.get("channel") or "") == ch])
            s.update(name=ch or "Sin canal", pending=sum(1 for u in pending if (u.get("channel") or "") == ch))
            per_channel.append(s)
        per_channel.sort(key=lambda s: (s["name"] == "Sin canal", -s["n"]))
    return {
        "tipster_id": tipster_id,
        "name": tips.get(tipster_id) if tipster_id else "Todos",
        "total": summarize(settled),
        "last30": summarize([u for u in settled if u["date"] >= since]),
        "months": monthly(settled),
        "curve": curve(settled),
        "pending": len(pending),
        "at_risk": round(sum(u["stake"] for u in pending), 2),
        "tipsters": per_tipster,
        "books": per_book,
        "channels": per_channel,
        "color_order": sorted(tips, key=lambda t: t or 0),
        "all_months": months_all,
        "all_sports": sports_all,
        "per_sport": [dict(summarize([u for u in settled if u.get("sport") == sp]), name=sp,
                           pending=sum(1 for u in pending if u.get("sport") == sp))
                      for sp in sorted({u.get("sport") or "" for u in settled + pending} - {""})],
    }
