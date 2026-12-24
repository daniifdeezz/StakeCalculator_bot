"""How far each bookmaker's bets have been read: the date of the last bet of
each casa, so you know which ones are behind and from where to read their
history again.

A casa's history lists its bets either in the order they were placed
(realización) or in the order they were settled (finalización). Its last bet
is taken in that same order, so «hasta aquí» is where you stop reading:

- placed: the newest placed_at of its bets, pending ones too (they are in the
  list where they were placed);
- settled: the newest settled bet by when its match was played (kickoff, else
  when it was placed): the casa's own settlement time is not on the slips we
  keep, and a bet settles when its match ends.

Pending bets are listed apart: they have to be read again once they settle.
Bets typed in the chat and OddsHub's own rows (its CSV) don't count: only what
was read from the casa.

Each casa also says when its history was copied last (`copied`): any upload of
its history (the copier, a paste, captures) that read bets of it, even if all of
them were already saved. Before that was kept: the newest upload that saved a
bet of it."""
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime

from . import db
from .betlogic import bet_book, canonical_book
from .config import now_local

# How each casa's history is ordered (the user can switch it in the web).
SETTLED_FIRST = {"betfair", "888sport"}   # 888: its «Asentadas» page
SETTING = "book_order"
COPIED = "book_copied"     # {casa: "YYYY-MM-DD HH:MM"}: its history copied last
# How a casa is written where it is listed ("Paf" is how the bot names it).
SHOWN = {"paf": "PAF"}
# Accounts closed (banned): no reminder to read their history unless a bet
# there is still pending.
CLOSED = {"leovegas"}


def book_name(name):
    """'PokerStars ES' -> 'PokerStars', 'Betfair Sportsbook' -> 'Betfair'."""
    n = "".join(c for c in unicodedata.normalize("NFKC", name or "") if unicodedata.category(c) != "Cf")    # (nothing you can't see)
    n = re.sub(r"\s+es$", "", " ".join(n.split()), flags=re.I)
    n = canonical_book(n) if n else None
    return SHOWN.get(n.lower(), n) if n else None


def book_names(names):
    """{name as kept: how to show it}: one for each casa, however it is written
    ("PAF" and "Paf", "888Sport" and "888sport"); a casa we don't know, as it is written most."""
    n = Counter(b for b in (book_name(x) for x in names) if b)
    best = {}
    for b, _ in sorted(n.items(), key=lambda x: (-x[1], x[0])):
        best.setdefault(b.lower(), b)
    return {x: best.get((book_name(x) or "").lower(), "") for x in set(names)}


def orders(user_id):
    try:
        return json.loads(db.setting(user_id, SETTING) or "{}")
    except ValueError:
        return {}


def set_order(user_id, book, mode):
    o = orders(user_id)
    key = (book_name(book) or "").lower()
    if not key or mode not in ("placed", "settled"):
        return None
    default = "settled" if key in SETTLED_FIRST else "placed"
    if mode == default:
        o.pop(key, None)
    else:
        o[key] = mode
    db.set_setting(user_id, SETTING, json.dumps(o) if o else None)
    return mode


def copied(user_id, books, at=None):
    """An upload read bets of these casas (names as the bets have them): now. Or you
    set it by hand («Al día»: read, nothing new; or another date and time), `at`
    "YYYY-MM-DD HH:MM". -> the date kept, None if no casa."""
    keys = {(book_name(b) or "").lower() for b in books if b}
    keys.discard("")
    if not keys:
        return None
    from .config import now_str
    when = at or now_str()
    try:
        o = json.loads(db.setting(user_id, COPIED) or "{}")
    except ValueError:
        o = {}
    for k in keys:
        o[k] = when
    db.set_setting(user_id, COPIED, json.dumps(o))
    return when


def copied_at(user_id, key):
    try:
        return json.loads(db.setting(user_id, COPIED) or "{}").get(key)
    except ValueError:
        return None


def put_copied(user_id, key, when):
    """Back to what it was before a reading (None: never copied)."""
    try:
        o = json.loads(db.setting(user_id, COPIED) or "{}")
    except ValueError:
        o = {}
    if when:
        o[key] = when
    else:
        o.pop(key, None)
    db.set_setting(user_id, COPIED, json.dumps(o))


def _copied_all(user_id, bets_by_book):
    """{casa: when its history was copied last}: kept since uploads say so, else the
    newest upload (batch) with a bet of it."""
    try:
        o = json.loads(db.setting(user_id, COPIED) or "{}")
    except ValueError:
        o = {}
    with db.conn() as c:
        when = {r["id"]: r["created_at"] for r in c.execute(
            "SELECT id, created_at FROM batches WHERE user_id=? AND source NOT IN ('typed','oddshub')", (user_id,))}
    for key, bets in bets_by_book.items():
        if key in o:
            continue
        ts = [when[b["batch_id"]] for b in bets if b.get("batch_id") in when]
        if ts:
            o[key] = max(ts)
    return o


def _when(s):
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", s or "")
    return (m.group(1) + (" " + m.group(2) if m.group(2) else "")) if m else None


def _age(when, now):
    try:
        d = datetime.strptime(when[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None
    return (now.date() - d).days


def freshness(user_id):
    """[{book, mode, last, event, days, n, pending, oldest_pending}] for each
    casa with bets read from it, the most behind first."""
    rows = db.bets_where(
        user_id, "state IN ('saved','draft') AND (batch_id IS NULL OR batch_id NOT IN "
                 "(SELECT id FROM batches WHERE user_id=? AND source IN ('typed','oddshub')))", (user_id,))
    chosen = orders(user_id)
    now = now_local()
    books = {}
    for b in rows:
        name = book_name(bet_book(b))
        if not name:
            continue
        books.setdefault(name.lower(), {"book": name, "bets": []})["bets"].append(b)
    cp = _copied_all(user_id, {k: g["bets"] for k, g in books.items()})
    out = []
    for key, g in books.items():
        mode = chosen.get(key) or ("settled" if key in SETTLED_FIRST else "placed")
        last, event, pend = None, "", []
        for b in g["bets"]:
            placed = _when(b.get("placed_at"))
            if b.get("status") == "pending":
                pend.append(placed or _when(b.get("kickoff")) or "")
                if mode == "settled":
                    continue
            when = placed if mode == "placed" else (_when(b.get("kickoff")) or placed)
            if when and (last is None or when > last):
                last, event = when, b.get("event") or b.get("selection") or ""
        pend = sorted(p for p in pend if p)
        if key in CLOSED and not pend:
            continue
        out.append({"book": g["book"], "mode": mode, "last": last, "event": event,
                    "days": _age(last, now) if last else None, "n": len(g["bets"]),
                    "pending": len([b for b in g["bets"] if b.get("status") == "pending"]),
                    "oldest_pending": pend[0] if pend else None,
                    "copied": cp.get(key), "copied_days": _age(cp[key], now) if cp.get(key) else None})
    # copied longest ago first (never: first of all), then the last bet longest ago
    out.sort(key=lambda x: (-(x["copied_days"] if x["copied_days"] is not None else 10 ** 6),
                            x["days"] is None, -(x["days"] or 0), x["book"].lower()))
    return out
