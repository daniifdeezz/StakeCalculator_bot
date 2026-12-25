"""What each tipster's subscription costs, against what their bets have won.

A subscription is a price in euros, how often it is charged and the day it
started: the charges so far follow from that (the same day each month, or the
month's last one if it has no such day). `ended` is the day access ends: no
charge from then on. Net = profit of the tipster's settled bets placed while
subscribed − charged so far."""

import calendar
from datetime import date, timedelta

from . import casas, db, stats
from .config import now_local, now_str

EVERY = {"week": 0, "month": 1, "quarter": 3, "half": 6, "year": 12, "once": 0}      # months
MONTHLY = {"week": 365.25 / 12 / 7, "month": 1, "quarter": 1 / 3, "half": 1 / 6, "year": 1 / 12, "once": 0}


class Bad(ValueError):
    """What is wrong with the data given, in words for the user."""


def rows(user_id):
    with db.conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM subscriptions WHERE user_id=? ORDER BY started, id", (user_id,))]


def get(user_id, sub_id):
    return next((s for s in rows(user_id) if s["id"] == sub_id), None)


def _day(text):
    d = casas._when(text)
    try:
        return date.fromisoformat(d[:10]) if d else None
    except ValueError:                                 # 31/02
        return None


def _nth(s, k):
    """The day of its charge number k (0: the first)."""
    d = date.fromisoformat(s["started"])
    if s["every"] == "week":
        return d + timedelta(days=7 * k)
    m = d.month - 1 + EVERY[s["every"]] * k
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def charges(s, today):
    """(how many so far, the day of the next one or None)."""
    if s["every"] == "once":
        d = date.fromisoformat(s["started"])
        return (1, None) if d <= today else (0, d)
    end = date.fromisoformat(s["ended"]) if s["ended"] else None
    n = 0
    while True:
        d = _nth(s, n)
        if end and d >= end:
            return n, None
        if d > today:
            return n, d
        n += 1


def save(user_id, data, sub_id=None):
    """Add one, or change `sub_id`. -> its id."""
    try:
        amount = round(float(str(data.get("amount")).replace("€", "").strip().replace(",", ".")), 2)
    except ValueError:
        amount = 0
    if not 0 < amount < 100000:
        raise Bad("Pon el precio en euros.")
    tid = data.get("tipster_id")
    if not str(tid or "").isdecimal() or not db.tipster(int(tid), user_id):
        raise Bad("Elige el tipster.")
    every = data.get("every")
    if every not in EVERY:
        raise Bad("Elige cada cuánto se paga.")
    started = _day(data.get("started"))
    if not started:
        raise Bad("Pon desde qué día la pagas.")
    ended = None
    if every != "once" and str(data.get("ended") or "").strip():
        ended = _day(data["ended"])
        if not ended:
            raise Bad("La fecha de baja no es válida.")
        if ended <= started:
            raise Bad("La baja tiene que ser después del alta.")
    vals = (int(tid), amount, every, started.isoformat(), ended and ended.isoformat())
    with db.conn() as c:
        if sub_id is None:
            return c.execute("INSERT INTO subscriptions (tipster_id, amount, every, started, ended, user_id, created_at) "
                             "VALUES (?,?,?,?,?,?,?)", vals + (user_id, now_str())).lastrowid
        if not c.execute("UPDATE subscriptions SET tipster_id=?, amount=?, every=?, started=?, ended=? "
                         "WHERE id=? AND user_id=?", vals + (sub_id, user_id)).rowcount:
            raise Bad("Esa suscripción ya no está.")
    return sub_id


def cancel(user_id, sub_id):
    """Not renewed: it ends the day its next charge would come. -> that day."""
    s = get(user_id, sub_id)
    if not s:
        raise Bad("Esa suscripción ya no está.")
    n, nxt = charges(s, now_local().date())
    if s["every"] == "once" or not nxt:
        raise Bad("Esa suscripción ya no se renueva.")
    if not n:
        raise Bad("Aún no ha empezado: bórrala.")
    with db.conn() as c:
        c.execute("UPDATE subscriptions SET ended=? WHERE id=? AND user_id=?", (nxt.isoformat(), sub_id, user_id))
    return nxt.isoformat()


def delete(user_id, sub_id):
    with db.conn() as c:
        return c.execute("DELETE FROM subscriptions WHERE id=? AND user_id=?", (sub_id, user_id)).rowcount


def overview(user_id):
    """Every tipster with a subscription: what is paid, what their bets made meanwhile, the net."""
    today = now_local().date()
    by = {}
    for s in rows(user_id):
        n, nxt = charges(s, today)
        by.setdefault(s["tipster_id"], []).append(dict(
            {k: s[k] for k in ("id", "tipster_id", "amount", "every", "started", "ended")},
            paid=round(s["amount"] * n, 2), charges=n, next=nxt and nxt.isoformat(),
            over=bool(s["ended"] and date.fromisoformat(s["ended"]) <= today)))
    if not by:
        return {"tipsters": [], "total": None, "first_bet": None}
    settled, _ = stats.units(user_id)
    oh, _, info = stats.oddshub_as_tipster(user_id)
    settled = settled + oh
    out = []
    for tid, subs in by.items():
        # a bet under two subscriptions of the same tipster counts once
        mine = [u for u in settled if u["tipster_id"] == tid
                and any(s["started"] <= u["date"][:10] and (not s["ended"] or u["date"][:10] <= s["ended"]) for s in subs)]
        no_unit = bool(info and info["tipster_id"] == tid and not info["unit"] and info["rows"])      # in units: euros unknown
        paid = round(sum(s["paid"] for s in subs), 2)
        profit = None if no_unit else round(sum(u["profit"] for u in mine), 2)
        out.append({"tipster_id": tid, "name": (db.tipster(tid, user_id) or {}).get("name", "?"),
                    "subs": subs, "paid": paid, "n": len(mine), "profit": profit,
                    "net": None if no_unit else round(profit - paid, 2)})
    out.sort(key=lambda t: (all(s["over"] for s in t["subs"]), t["name"].lower()))
    known = all(t["net"] is not None for t in out)
    live = [s for t in out for s in t["subs"] if s["next"] and s["charges"]]
    return {"tipsters": out,
            "total": {"monthly": round(sum(s["amount"] * MONTHLY[s["every"]] for s in live), 2),
                      "paid": round(sum(t["paid"] for t in out), 2),
                      "profit": round(sum(t["profit"] for t in out), 2) if known else None,
                      "net": round(sum(t["net"] for t in out), 2) if known else None},
            "first_bet": min((u["date"][:10] for u in settled if u.get("date")), default=None)}
