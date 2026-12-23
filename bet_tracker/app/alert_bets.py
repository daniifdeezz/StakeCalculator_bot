"""Bets placed from an alert, saved by the extension as they go in: when the
casa's receipt is read, or with «La he metido».

    POST /api/ext/bet   (web.py)   {id, event, market, side, hdp, book, odds, stake, at, key, alert, channel}

They are saved with the alert's tipster (without one that is sure, they wait for
it in «Sin tipster») and without the casa's reference: its history, read later,
completes and settles them (db.find_existing; failing that, twin()).
"""

import hashlib
import math
from datetime import datetime, timedelta

from . import db, live_alerts, oddshub, picks, service
from .betlogic import canonical_book, clean_extracted, dedup_key
from .config import LOCAL_TZ, now_local

SOURCE = "alert"               # its batches: the bets that remove() may delete
MARKETS = ("Totals", "Spread")
TWIN_MINUTES = 15              # the receipt is read as the bet is placed: the history says about the same time


def _num(v, low, high):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) and low <= x <= high else None


def _text(v, n):
    return " ".join(str(v or "").split())[:n]


def _when(ms):
    """The extension's time (epoch ms) here; a wrong clock or none: now."""
    now = now_local()
    ms = _num(ms, 0, 1e14)
    if ms is None:
        return now
    t = datetime.fromtimestamp(ms / 1000, LOCAL_TZ).replace(tzinfo=None)
    return t if now - timedelta(days=8) < t < now + timedelta(minutes=5) else now


def _read(body):
    ev = body.get("event") if isinstance(body.get("event"), dict) else {}
    home, away = _text(ev.get("home"), 80), _text(ev.get("away"), 80)
    odds, stake = _num(body.get("odds"), 1.001, 1000), _num(body.get("stake"), 0.01, 100000)
    hdp = _num(body.get("hdp"), -1000, 1000)
    market, side = _text(body.get("market"), 60), body.get("side")
    book = canonical_book(oddshub._bookmaker(_text(body.get("book"), 40)))
    if not (home and away):
        raise ValueError("Falta el partido.")
    if not odds or not stake:
        raise ValueError("Falta la cuota o el importe.")
    if market not in MARKETS or side not in ("a", "b") or hdp is None:
        raise ValueError("Falta el mercado o la línea.")
    if not book:
        raise ValueError("Falta la casa.")
    who = ("over", "under") if market == "Totals" else ("home", "away")
    mtype, team_side, label, line = oddshub._pick(market, who[side == "b"], hdp, home, away)
    b = clean_extracted({
        "placed_at": _when(body.get("at")).strftime("%Y-%m-%d %H:%M"), "event": "%s vs %s" % (home, away), "home": home, "away": away,
        "sport": oddshub._sport(_text(ev.get("sport"), 40).replace("-", " ")), "competition": _text(ev.get("league"), 80) or None,
        "is_live": bool(body.get("live")), "market_raw": market, "market_type": mtype, "team_side": team_side,
        "selection": label, "line": line, "odds": round(odds, 3), "stake": round(stake, 2), "currency": "EUR",
        "status": "pending", "confidence": 1.0})
    b["bookmaker"] = book
    return b


def _pick_of(user_id, body):
    """(pick, tipster id) of the alert: its message's, else its channel's or, by
    its shape, BetAlert's. (None, None) when it isn't sure."""
    if body.get("key"):
        st = live_alerts._load(user_id, hashlib.sha1(str(body["key"]).encode()).hexdigest()[:20])
        p = db.get_pick(user_id, st["pick_id"]) if st.get("pick_id") else None
        if p and p.get("tipster_id"):
            return p, p["tipster_id"]
    text, channel = str(body.get("alert") or ""), _text(body.get("channel"), 80)
    if channel:
        tid = picks.tipster_of_channel(user_id, channel)
        if tid:
            return None, tid
    if text and live_alerts.followed(user_id, None, text):
        return None, picks.tipster_named(user_id, "BetAlert")
    return None, None


def _by_id(user_id, aid):
    rows = db.bets_where(user_id, "alert_id=?", (aid,))
    return rows[0] if rows else None


def _out(user_id, bet_id, state):
    b = db.get_bet(user_id, bet_id)
    t = db.tipster(b["tipster_id"], user_id) if b and b.get("tipster_id") else None
    return {"ok": True, "state": state, "id": bet_id, "tipster": (t or {}).get("name")}


def _aid(v):
    aid = _text(v, 60)
    if not aid:
        raise ValueError("Falta el identificador.")
    return aid


def save(user_id, body):
    """-> {ok, state: new | updated | known | trash, id, tipster}"""
    aid, b = _aid(body.get("id")), _read(body)
    old = _by_id(user_id, aid)
    if old:                                            # sent again (no answer came, or the receipt says more)
        if old["state"] == "discarded":
            return _out(user_id, old["id"], "trash")
        new = {f: b[f] for f in ("odds", "stake", "line", "selection", "market_type", "team_side", "bookmaker") if b[f] != old.get(f)}
        if not new or old["status"] != "pending" or old.get("ticket_id") or not _ours(user_id, old):
            return _out(user_id, old["id"], "known")
        db.update_bet(user_id, old["id"], **dict(new, dedup_key=dedup_key(dict(old, **new))))
        if old.get("group_id"):
            service.rebuild_group(user_id, old["group_id"])
        return _out(user_id, old["id"], "updated")
    # the casa's history was read first; never another alert's bet (the same line twice is two bets)
    mine = [x["id"] for x in db.bets_where(user_id, "alert_id IS NOT NULL")]
    twin = db.find_existing(user_id, b, exclude=mine)
    if twin and not _same_time(b, twin):               # the same line taken before: another bet
        twin = None
    twin = twin or db.find_unit_twin(user_id, b, db.OUTSIDE, exclude=mine)
    p, tid = _pick_of(user_id, body)
    if twin:
        db.update_bet(user_id, twin["id"], alert_id=aid)
        bid, state = twin["id"], "known"
    else:
        bid, state = db.insert_bet(user_id, db.new_batch(user_id, SOURCE), b), "new"
        db.update_bet(user_id, bid, alert_id=aid)
    row = db.get_bet(user_id, bid)
    if tid and row["state"] == "draft":
        db.save_batch(user_id, row["batch_id"], tid, only_bet=bid)
        if p:
            db.update_bet(user_id, bid, pick_id=p["id"], channel=p.get("channel"))
        else:
            picks.stamp(user_id, [bid])
        service.auto_merge(user_id, [bid])
    return _out(user_id, bid, state)


def _same_time(b, row):
    x, y = b.get("placed_at") or "", row.get("placed_at") or ""
    if len(x) < 16 or len(y) < 16:                     # a date without its time
        return not y or x[:10] == y[:10]
    return abs(db._when(b) - db._when(row)) <= timedelta(minutes=TWIN_MINUTES)


def _ours(user_id, b):
    """Added here (not a bet of the casa's history that was there already)."""
    with db.conn() as c:
        r = c.execute("SELECT source FROM batches WHERE id=? AND user_id=?", (b.get("batch_id"), user_id)).fetchone()
    return bool(r and r["source"] == SOURCE)


def remove(user_id, aid):
    """«Quitar marca»: it wasn't placed. Deleted outright, not to the Papelera
    (from there it would keep out the real one, if the history brings it), and
    only while nothing else has confirmed it."""
    b = _by_id(user_id, _aid(aid))
    if not b or not _ours(user_id, b) or b.get("ticket_id") or b["status"] != "pending":
        return {"ok": True, "state": "kept" if b else "none"}
    if b.get("group_id"):
        db.ungroup(user_id, b["group_id"], by_user=False)
    with db.conn() as c:
        c.execute("DELETE FROM bets WHERE id=? AND user_id=?", (b["id"], user_id))
    return {"ok": True, "state": "removed"}


def twin(user_id, b, exclude=()):
    """The alert's bet that `b` (read from its casa) is, when the names of the
    teams don't tell (OddsHub writes «Germany», the casa «Alemania»): the only one
    of that casa with its stake, odds and line, placed within minutes (names
    alike in nothing: the same minutes and the very same odds)."""
    from .matching import loose_orientation, side_of
    t = db._when(b)
    if b.get("is_parlay") or not b.get("stake") or not t or len(b.get("placed_at") or "") < 16 or not b.get("bookmaker"):
        return None
    span = [(t + timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M") for m in (-TWIN_MINUTES, TWIN_MINUTES)]
    hits, sure = [], []
    for r in db.bets_where(user_id, "alert_id IS NOT NULL AND state!='discarded' AND COALESCE(ticket_id,'')='' "
                           "AND stake > ? AND stake < ? AND placed_at BETWEEN ? AND ?",
                           (b["stake"] - 0.011, b["stake"] + 0.011, *span)):
        if r["id"] in exclude or db._conflict(b, r) or not r.get("bookmaker"):
            continue
        if b.get("odds") and r.get("odds") and abs(b["odds"] - r["odds"]) > 0.02:
            continue
        lb, lr = b.get("line"), r.get("line")
        if lb is not None and lr is not None and abs(abs(lb) - abs(lr)) > 0.01:
            continue
        if not b.get("odds") and lb is None:
            continue                                   # nothing but the stake and the time
        sb, sr = side_of(b), side_of(r)
        if "over" in (sb, sr) or "under" in (sb, sr):
            if sb != sr and "other" not in (sb, sr):
                continue
        if loose_orientation(b, r) == 1:
            sure.append(r)
        elif abs(db._when(r) - t) <= timedelta(minutes=5) and (not b.get("odds") or abs(b["odds"] - r["odds"]) < 0.011):
            hits.append(r)
    hits = sure or hits
    return hits[0] if len(hits) == 1 else None
