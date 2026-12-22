"""«📥 Leer apuestas»: what the extension needs to know before reading a casa's
history, and the bets it hands over, checked one by one.

The tracker is the only memory of what has been read. For a casa it says which
tickets it has (and which are still pending) and down to which date its list
has to be read (`floor`):

- a list in the order the bets were PLACED (Winamax, PokerStars, Paf, Retabet,
  Luckia…): a bet that settles late shows up where it was placed, below others
  already read. Whatever was open at the last reading is not older than the
  oldest pending bet, so nothing below that one can have changed;
- a list in the order they SETTLED (Betfair): what settled since the last
  reading is above everything read then.

The bets come as cards, each with its reference. Every card gets an answer:
new, updated (it settled), dup (already here), unread (the AI couldn't: left in
«Por guardar» with its text) or failed (the AI didn't answer: read it again)."""

import asyncio
import json
import logging
import re
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import books_fresh, db, service, undo
from .betlogic import bet_book, clean_extracted
from .config import now_local
from .extract import CARD_MARK, ExtractError

log = logging.getLogger("bettracker")

RUNS = "read_runs"            # {casa: its last reading that saved something}, to undo it whole
STATE = "read_state"          # {casa: {"at": "YYYY-MM-DD HH:MM", "open": bool}}: its last whole reading
FIRST_DAYS = 30               # the first time: this far back, compared with what the tracker has
PENDING_DAYS = 120            # a bet pending for longer doesn't hold the reading back
OVERDUE_DAYS = 45             # the same in a list by settlement: a match played long ago
RETRIES = 4                   # cards read again alone at the same time
FMT = "%Y-%m-%d %H:%M"


def _dt(s):
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?", s or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + " " + (m.group(2) or "00:00"), FMT)
    except ValueError:
        return None


def _states(user_id):
    try:
        return json.loads(db.setting(user_id, STATE) or "{}")
    except ValueError:
        return {}


def order_of(user_id, book):
    key = (books_fresh.book_name(book) or "").lower()
    return books_fresh.orders(user_id).get(key) or ("settled" if key in books_fresh.SETTLED_FIRST else "placed")


def known(user_id, book, days=None, now=None):
    """{book, order, first, floor, tickets: [{id, pending, placed}], overdue: [{id, label}],
    noref, base}. `base`: the floor leaving out the pending ones it can recognise by
    their reference (in a list by the date placed; the extension stops there once it
    has seen them all). `overdue`: pending here with the match played: should be settled there.
    `days`: read again this many days, whatever was read before."""
    now = now or now_local()
    name = books_fresh.book_name(book)
    if not name:
        return None
    want, order = name.lower(), order_of(user_id, name)
    tickets, pending, overdue, noref = [], [], [], 0
    for b in db.bets_where(user_id, order="id DESC"):
        if (books_fresh.book_name(bet_book(b)) or "").lower() != want:
            continue
        waits = b.get("status") == "pending" and b["state"] in ("draft", "saved")
        if waits:
            pending.append(b)
        if not b.get("ticket_id"):
            noref += waits
        elif not service.is_unread(b):                  # left unread: it is taken again
            tickets.append({"id": b["ticket_id"], "pending": waits, "placed": b.get("placed_at") or ""})
    have = {t["id"] for t in tickets}
    tickets += [{"id": r["ref"], "pending": not r["settled"], "placed": ""}
                for r in db.read_refs(user_id, want) if r["ref"] not in have]
    st = _states(user_id).get(want)
    last = _dt(st["at"]) if st else None
    if days or not last:
        floor = now - timedelta(days=days or FIRST_DAYS)
    else:
        # bets open then and not seen (its open bets could not be read) may be days older
        floor = last - timedelta(days=1 if st.get("open") or order == "settled" else 10)
    base = floor
    for b in pending:
        placed = _dt(b.get("placed_at"))
        played = _dt(b.get("kickoff"))
        if b.get("ticket_id") and played and timedelta(days=1) < now - played <= timedelta(days=OVERDUE_DAYS):
            overdue.append({"id": b["ticket_id"], "label": (b.get("event") or b.get("selection") or "")[:80]})
        if order == "placed":
            if placed and now - placed <= timedelta(days=PENDING_DAYS):
                floor = min(floor, placed - timedelta(days=1))
            if placed and not b.get("ticket_id") and now - placed <= timedelta(days=FIRST_DAYS):
                base = min(base, placed - timedelta(days=1))
        else:
            played = _dt(b.get("kickoff")) or placed    # should be settled by now, and isn't here
            if played and timedelta(days=1) < now - played <= timedelta(days=OVERDUE_DAYS):
                floor = min(floor, played - timedelta(days=1))
    return {"book": name, "order": order, "first": not last, "floor": floor.strftime(FMT),
            "base": base.strftime(FMT) if order == "placed" else None,
            "tickets": tickets, "overdue": overdue, "noref": noref}


def finish(user_id, book, open_seen):
    """The casa was read whole: from here on, only down to its last reading."""
    name = books_fresh.book_name(book)
    if not name:
        return
    st = _states(user_id)
    st[name.lower()] = {"at": now_local().strftime(FMT), "open": bool(open_seen)}
    db.set_setting(user_id, STATE, json.dumps(st))
    books_fresh.copied(user_id, [name])


def _runs(user_id):
    try:
        return json.loads(db.setting(user_id, RUNS) or "{}")
    except ValueError:
        return {}


def _matters(data):
    """More than which upload a bet came in."""
    for t, part in data.items():
        if t == "batches":
            continue
        b, a = part["before"], part["after"]
        if set(b) != set(a) or any(c != "batch_id" and x != y for r in a for c, x, y in zip(part["cols"], b[r], a[r])):
            return True
    return False


@contextmanager
def run(user_id, book, name):
    """What the block saves belongs to the reading `name` of this casa. Yields a
    dict whose "undo" says, at the end, whether it saved anything."""
    key, out = (books_fresh.book_name(book) or "").lower(), {}
    if not key or not name:
        yield out
        return
    was = {"run": name, "ids": [], "refs": [], "state": _states(user_id).get(key),
           "copied": books_fresh.copied_at(user_id, key)}
    refs = {r["ref"] for r in db.read_refs(user_id, key)}
    made = []
    token = undo.MADE.set(made)
    try:
        yield out
    finally:
        undo.MADE.reset(token)
        new = sorted({r["ref"] for r in db.read_refs(user_id, key)} - refs)
        # a batch with nothing new only says it came again: not a reading to undo
        # (it would take the place of the one that did save something)
        made = [i for i in made if _matters(json.loads(undo.get(user_id, i)["data"]))]
        if made or new:
            all_ = _runs(user_id)
            r = all_[key] if (all_.get(key) or {}).get("run") == name else was
            r["ids"] += made
            r["refs"] += new
            all_[key] = r
            db.set_setting(user_id, RUNS, json.dumps(all_))
            out["undo"] = True


async def undo_run(user_id, book, name):
    """Undo everything that reading saved, newest first, and forget it was read:
    the next one goes down as far as it did. -> what was undone, in words."""
    key = (books_fresh.book_name(book) or "").lower()
    r = _runs(user_id).get(key)
    if not r or r["run"] != name:
        raise undo.UndoError("esa lectura ya no se puede deshacer")
    said = []

    def keep(rest):
        all_ = _runs(user_id)
        if rest is None:
            all_.pop(key, None)
        else:
            all_[key] = rest
        db.set_setting(user_id, RUNS, json.dumps(all_))
    while r["ids"]:
        a = undo.get(user_id, r["ids"][-1])
        if a and not a["undone_at"]:                    # (undone by hand in the web: done already)
            await undo.undo_locked(user_id, a["id"])
            said.append(a["summary"])
        elif not a:
            raise undo.UndoError("ha habido demasiados cambios después")
        r["ids"].pop()
        keep(r)
    db.drop_read_refs(user_id, key, r["refs"])
    st = _states(user_id)
    if r["state"]:
        st[key] = r["state"]
    else:
        st.pop(key, None)
    db.set_setting(user_id, STATE, json.dumps(st))
    books_fresh.put_copied(user_id, key, r["copied"])
    keep(None)
    return " · ".join(reversed(said)) or "ya estaba"


def _card_of(ticket, cards):
    return next((c for c in cards if c["ref"] and ticket and db.same_ticket(c["ref"], ticket)), None)


async def _read(book, cards):
    """The bets the AI reads in these cards."""
    text = "BETTRACKER_CASA: %s\n\n" % book + ("\n\n%s\n\n" % CARD_MARK).join(c["text"] for c in cards)
    parts = service.split_by_bookmaker(text)
    return (await service.extract(text=parts[-1][1]))[0]


async def ingest(user_id, book, cards):
    """Read these cards and store them. Returns {results: [{ref, state, id}] in
    the order of `cards`, new, updated, dups, unread, failed, ask_hcap}."""
    got = []                                            # (card, raw)
    # told apart by their reference; without one, a card is read alone from the start
    named = [c for c in cards if c["ref"]]
    raw = []
    if len(named) > 1:
        try:
            raw = await _read(book, named)
        except ExtractError as e:
            log.warning("%s: %d cards not read together: %s", book, len(named), e)
    seen = set()
    for r in raw:
        c = _card_of(r.get("ticket_id"), cards)
        if c and id(c) not in seen:                     # the same ticket twice: once
            seen.add(id(c))
            got.append((c, r))
    # Every card must come back. A bet without its reference, or with one that
    # is on no card, can't be told whose it is: its card is read again alone.
    missing = [c for c in cards if id(c) not in seen]
    fate = {}
    if missing:
        if raw:
            log.info("%s: %d of %d cards not read, one by one now", book, len(missing), len(cards))
        sem = asyncio.Semaphore(RETRIES)

        async def alone(c):
            async with sem:
                try:
                    bets = await _read(book, [c])
                except ExtractError as e:
                    log.warning("card not read: %s", e)
                    return c, [], True
            if not c["ref"]:
                return c, bets, False
            mine = [b for b in bets if b.get("ticket_id") and db.same_ticket(c["ref"], b["ticket_id"])]
            return c, mine[:1] or (bets if len(bets) == 1 else []), False
        for c, bets, err in await asyncio.gather(*(alone(c) for c in missing)):
            if bets:
                got += [(c, b) for b in bets]
            else:
                fate[id(c)] = {"state": "failed" if err else "unread", "id": None}
    order = {id(c): i for i, c in enumerate(cards)}
    got.sort(key=lambda x: order[id(x[0])])
    for c, r in got:
        if c["ref"]:
            r["ticket_id"] = c["ref"]                   # as the page prints it
        if c["open"]:
            r["status"], r["payout"] = "pending", None  # it is in its open bets
        r["_book"], r["_told"] = book, True
        r["_src"] = ("txt", order[id(c)])
    ask = {}
    async with undo.action(user_id, "web"):
        if got:
            text = "\n\n".join(c["text"] for c, _ in got)
            res = service._store_read(user_id, [r for _, r in got], 0, None, "web", text, ())
            ask = res.get("ask_hcap") or {}
            for (c, r), (state, bid) in zip(got, res["fates"]):
                if state == "outside":                  # OddsHub's bet: no row keeps this reference
                    if c["ref"]:
                        db.add_read_ref(user_id, book.lower(), c["ref"], r.get("status") != "pending")
                    state = "dup"
                fate.setdefault(id(c), {"state": state, "id": bid})
        for c in cards:
            f = fate[id(c)]
            if f["state"] == "unread":
                f["id"] = service.keep_unread_card(user_id, book, c["ref"], c["text"])
    results = [{"ref": c["ref"], **fate[id(c)]} for c in cards]
    n = lambda s: sum(1 for r in results if r["state"] == s)
    return {"results": results, "new": n("new"), "updated": n("updated"), "dups": n("dup"),
            "unread": n("unread"), "failed": n("failed"), "ask_hcap": sorted(ask)}
