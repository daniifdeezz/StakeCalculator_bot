"""Per-tipster statistics, shared by the bot and the web panel.

A synthetic group (EH + EH = AH) counts as ONE bet with the group's stake and
odds, exactly as it is exported, so counts, hit rate and average odds match
what Bet-Analytix shows."""

from collections import OrderedDict
from datetime import timedelta

from . import db
from .betlogic import MONEY_EPS, realized_profit
from .books_fresh import book_names
from .config import now_local

EPS = MONEY_EPS


def _date(b):
    return b.get("placed_at") or b.get("kickoff") or b.get("created_at") or ""


def units(user_id):
    """(settled, pending): settled units sorted by date, each a dict with
    id (its row, or its first line's), tipster_id, date, stake (money at risk),
    odds, profit, label."""
    bets = db.bets_where(user_id, "state='saved'")
    settled, pending, groups = [], [], OrderedDict()
    for b in bets:
        if b.get("group_id"):
            groups.setdefault(b["group_id"], []).append(b)
        elif b["status"] == "pending":
            pending.append({"id": b["id"], "tipster_id": b["tipster_id"], "stake": b["stake"] or 0.0, "date": _date(b),
                            "sport": b.get("sport") or "", "event": b.get("event") or "",
                            "label": b.get("selection") or "", "odds": b.get("odds") or 0.0,
                            "book": b.get("bookmaker") or "", "channel": b.get("channel") or ""})
        else:
            settled.append({
                "id": b["id"], "tipster_id": b["tipster_id"], "book": b.get("bookmaker") or "", "sport": b.get("sport") or "",
                "channel": b.get("channel") or "",
                "date": _date(b), "odds": b["odds"] or 0.0,
                "stake": 0.0 if b.get("is_freebet") else (b["stake"] or 0.0),
                "profit": realized_profit(b), "label": b.get("selection") or "",
                "clv": b.get("clv"), "event": b.get("event") or "", "status": b["status"],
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
            pending.append({"id": legs[0]["id"], "tipster_id": legs[0]["tipster_id"], "stake": g["stake"],
                            "event": legs[0].get("event") or "", "label": g["label"], "odds": g["odds"],
                            "date": min(_date(l) for l in legs), "sport": legs[0].get("sport") or "",
                            "book": legs[0].get("bookmaker") or "",
                            "channel": next((l["channel"] for l in legs if l.get("channel")), ""),
                            "parts": [{"book": k, "stake": sum(l["stake"] or 0.0 for l in v),
                                       "date": min(_date(l) for l in legs), "tipster_id": legs[0]["tipster_id"],
                                       "event": legs[0].get("event") or "", "label": g["label"], "odds": g["odds"]}
                                      for k, v in by_book.items()]})
            continue
        date = min(_date(l) for l in legs)
        settled.append({
            "id": legs[0]["id"], "tipster_id": legs[0]["tipster_id"], "book": legs[0].get("bookmaker") or "", "sport": legs[0].get("sport") or "",
            "channel": next((l["channel"] for l in legs if l.get("channel")), ""),
            "date": date,
            "odds": g["odds"], "stake": g["stake"],
            "profit": sum(realized_profit(l) for l in legs), "label": g["label"],
            "event": legs[0].get("event") or "",
            "parts": [{"book": k, "date": date, "tipster_id": legs[0]["tipster_id"], "label": g["label"],
                       "event": legs[0].get("event") or "",
                       "stake": sum(l["stake"] or 0.0 for l in v),
                       "odds": (sum((l["stake"] or 0.0) * (l["odds"] or 0.0) for l in v)
                                / (sum(l["stake"] or 0.0 for l in v) or 1.0)),
                       "profit": sum(realized_profit(l) for l in v)} for k, v in by_book.items()],
        })
    settled.sort(key=lambda u: u["date"])
    return settled, pending


def _oh_rows(user_id, outside_only=False):
    import json
    where = "oh IS NOT NULL AND state = '%s'" % db.OUTSIDE if outside_only else "oh IS NOT NULL AND state != 'discarded'"
    for b in db.bets_where(user_id, where):
        try:
            yield b, json.loads(b["oh"])
        except ValueError:
            continue


def oh_date(b, oh):
    """When OddsHub says the bet was placed (the export's own date), else the bet's."""
    return oh.get("date") or _date(b)


def oddshub_steps(user_id):
    """The unit's history pasted from the extension: [(from, euros)], or []."""
    from . import unit_table
    return unit_table.load(user_id)


def oddshub_units(user_id, steps=None):
    """OddsHub's settled bets, one per export row, with EV, fair odds, CLV and
    profile. Stake and profit as the export has them (units), or, with the
    unit's history (`steps`, from the extension), in euros: units × the value
    of one unit on the bet's date, exactly as the extension's CSV for
    Bet-Analytix."""
    from .unit_table import unit_at
    out = []
    for b, oh in _oh_rows(user_id):
        if oh.get("status") in (None, "pending") or oh.get("profit") is None:
            continue
        date = oh_date(b, oh)
        k = unit_at(steps, date) if steps else 1.0
        out.append({"tipster_id": None, "book": b.get("bookmaker") or "", "sport": b.get("sport") or "",
                    "date": date, "odds": oh.get("odds") or b.get("odds") or 0.0,
                    "stake": (oh.get("stake") or 0.0) * k, "profit": oh["profit"] * k, "unit": k,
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


def monthly_units(us):
    by = OrderedDict()
    for u in us:
        by.setdefault(u["date"][:7] or "sin fecha", []).append(u)
    return by


def monthly(us):
    return OrderedDict((m, summarize(v)) for m, v in monthly_units(us).items())


def curve(us):
    """[(date 'YYYY-MM-DD HH:MM', cumulative profit)] in bet order, starting
    from 0 at the first bet's date so the line shows the first result too."""
    out, cum = ([(us[0]["date"], 0.0)] if us else []), 0.0
    for u in us:
        cum += u["profit"]
        out.append((u["date"], round(cum, 2)))
    return out


def oddshub_as_tipster(user_id):
    """OddsHub's bets as its tipster's, in euros, for the web's stats:
    (settled, pending, info). Its bets are kept in OddsHub, so they come from
    its export (one per row) × the value of the unit on each bet's date, as
    the extension's CSV for Bet-Analytix. Without that value (never pasted)
    nothing is added and info says so: units and euros don't add up."""
    tid = next((t["id"] for t in db.tipsters(user_id) if t["name"].lower() == db.OUTSIDE), None)
    if not tid:
        return [], [], None
    rows = list(_oh_rows(user_id, outside_only=True))
    steps = oddshub_steps(user_id)
    info = {"tipster_id": tid, "rows": len(rows), "unit": bool(steps)}
    if not steps:
        return [], [], info
    from .unit_table import unit_at
    settled, pending = [], []
    for b, oh in rows:
        date = oh_date(b, oh)
        k = unit_at(steps, date)
        base = {"id": b["id"], "tipster_id": tid, "book": b.get("bookmaker") or "", "sport": b.get("sport") or "",
                "channel": b.get("channel") or "", "date": date, "event": b.get("event") or "",
                "label": b.get("selection") or ""}
        if oh.get("status") in (None, "pending") or oh.get("profit") is None:
            pending.append(dict(base, stake=(oh.get("stake") or 0.0) * k))
            continue
        settled.append(dict(base, odds=oh.get("odds") or b.get("odds") or 0.0,
                            stake=(oh.get("stake") or 0.0) * k, profit=oh["profit"] * k,
                            clv=b.get("clv"), status=oh.get("status")))
    return settled, pending, info


def report(user_id, tipster_id=None, month=None, sport=None, with_oddshub=False):
    """Everything the bot and the web need. tipster_id None = all tipsters;
    month 'YYYY-MM' and sport narrow it to that month / sport. with_oddshub:
    OddsHub's bets (kept in OddsHub, see db.OUTSIDE) count as its tipster's,
    in euros (the web)."""
    settled, pending = units(user_id)
    oh_info, oh_recent = None, []
    if with_oddshub:
        oh_s, oh_p, oh_info = oddshub_as_tipster(user_id)
        settled = sorted(settled + oh_s, key=lambda u: u["date"])
        pending = pending + oh_p
        if oh_info and tipster_id == oh_info["tipster_id"]:
            # its latest bets, for its page (they are not in the bets list)
            oh_recent = [{"date": u["date"], "event": u["event"], "selection": u["label"],
                          "odds": u.get("odds"), "stake": round(u["stake"], 2),
                          "status": u.get("status") or "pending",
                          "profit": round(u["profit"], 2) if "profit" in u else None}
                         for u in sorted(oh_s + oh_p, key=lambda u: u["date"], reverse=True)[:8]]
    months_all = sorted({u["date"][:7] for u in settled + pending if len(u.get("date") or "") >= 7}, reverse=True)
    sports_all = sorted({u.get("sport") or "" for u in settled + pending} - {""})
    # every month, whatever month is chosen: the month-by-month bars, with each tipster's share
    every = [u for u in settled if (not sport or u.get("sport") == sport) and (not tipster_id or u["tipster_id"] == tipster_id)]
    by_month = []
    for m, us in monthly_units(every).items():
        s = summarize(us)
        s.update(month=m, by={str(t or 0): round(sum(u["profit"] for u in us if u["tipster_id"] == t), 2)
                              for t in {u["tipster_id"] for u in us}})
        by_month.append(s)
    if month:
        settled = [u for u in settled if (u.get("date") or "").startswith(month)]
        pending = [u for u in pending if (u.get("date") or "").startswith(month)]
    if sport:
        settled = [u for u in settled if u.get("sport") == sport]
        pending = [u for u in pending if u.get("sport") == sport]
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    for u in settled + pending:
        if u["tipster_id"] not in tips:
            t = db.tipster(u["tipster_id"], user_id) if u["tipster_id"] else None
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
        shown = book_names([u["book"] for u in by_book_s + by_book_p])       # OddsHub writes them its own way
        for book in sorted(set(shown.values())):
            s = summarize([u for u in by_book_s if shown[u["book"]] == book])
            s.update(name=book or "Sin casa", pending=sum(1 for u in by_book_p if shown[u["book"]] == book))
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
        "by_month": by_month,
        "curve": curve(settled),
        "pending": len(pending),
        "at_risk": round(sum(u["stake"] for u in pending), 2),
        "tipsters": per_tipster,
        "books": per_book,
        "channels": per_channel,
        "color_order": sorted(tips, key=lambda t: t or 0),
        "all_months": months_all,
        "oddshub": oh_info,
        "recent": oh_recent,
        "all_sports": sports_all,
        "per_sport": [dict(summarize([u for u in settled if u.get("sport") == sp]), name=sp,
                           pending=sum(1 for u in pending if u.get("sport") == sp))
                      for sp in sorted({u.get("sport") or "" for u in settled + pending} - {""})],
    }
