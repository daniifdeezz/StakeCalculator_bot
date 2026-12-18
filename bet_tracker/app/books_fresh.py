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
Bets typed in the chat and OddsHub's own rows don't count: only what was read
from the casa."""
import json
import re
from datetime import datetime

from . import db
from .betlogic import bet_book, canonical_book
from .config import now_local

# How each casa's history is ordered (the user can switch it in the web).
SETTLED_FIRST = {"betfair", "888sport"}   # 888: its «Asentadas» page
SETTING = "book_order"
# How a casa is written where it is listed ("Paf" is how the bot names it).
SHOWN = {"paf": "PAF"}
# Accounts closed (banned): no reminder to read their history unless a bet
# there is still pending.
CLOSED = {"leovegas"}


def book_name(name):
    """'PokerStars ES' -> 'PokerStars', 'Betfair Sportsbook' -> 'Betfair'."""
    n = re.sub(r"\s+es$", "", " ".join((name or "").split()), flags=re.I)
    n = canonical_book(n) if n else None
    return SHOWN.get(n.lower(), n) if n else None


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
                 "(SELECT id FROM batches WHERE user_id=? AND source='typed'))", (user_id,))
    chosen = orders(user_id)
    now = now_local()
    books = {}
    for b in rows:
        name = book_name(bet_book(b))
        if not name:
            continue
        books.setdefault(name.lower(), {"book": name, "bets": []})["bets"].append(b)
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
                    "oldest_pending": pend[0] if pend else None})
    out.sort(key=lambda x: (x["days"] is None, -(x["days"] or 0), x["book"].lower()))
    return out
