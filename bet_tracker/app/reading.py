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
new, updated (it settled), dup (already here), trash (deleted here: it stays so), unread (the AI couldn't: left in
«Por guardar» with its text) or failed (the AI didn't answer: read it again)."""

import asyncio
import json
import logging
import re
from contextlib import contextmanager
from datetime import datetime, timedelta

from . import books_fresh, db, service, undo
from .betlogic import bet_book, canonical_book, clean_extracted
from .config import now_local
from .extract import CARD_MARK, ExtractError

log = logging.getLogger("bettracker")

RUNS = "read_runs"            # {casa: its last reading that saved something}, to undo it whole
STATE = "read_state"          # {casa: {"at": "YYYY-MM-DD HH:MM", "open": bool}}: its last whole reading
FIRST_DAYS = 30               # the first time: this far back, compared with what the tracker has
FOLDED_DAYS = 180           # a combined bet without its selections is looked for this far back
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
    tickets, pending, overdue, folded, noref = [], [], [], [], 0
    for b in db.bets_where(user_id, order="id DESC"):
        if (books_fresh.book_name(bet_book(b)) or "").lower() != want:
            continue
        waits = b.get("status") == "pending" and b["state"] in ("draft", "saved")
        if waits:
            pending.append(b)
        if not b.get("ticket_id"):
            noref += waits
        elif days and not waits and b["state"] in ("draft", "saved") and service.is_folded(b):
            folded.append(_dt(b.get("placed_at")))
            continue                                    # asked to read again: its selections, that it lacks
        elif not service.is_unread(b):                  # left unread: it is taken again
            tickets.append({"id": b["ticket_id"], "pending": waits, "placed": b.get("placed_at") or ""})
    have = {t["id"] for t in tickets}
    tickets += [{"id": r["ref"], "pending": not r["settled"], "placed": ""}
                for r in db.read_refs(user_id, want) if r["ref"] not in have]
    st = _states(user_id).get(want)
    last = _dt(st["at"]) if st else None
    if days or not last:
        floor = now - timedelta(days=days or FIRST_DAYS)
        # and further down, for the combined bets that lack their selections (the rest is skipped)
        floor = min([floor] + [p - timedelta(days=1) for p in folded if p and now - p <= timedelta(days=FOLDED_DAYS)])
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
    the order of `cards`, new, updated, dups, trashed, unread, failed, ask_hcap}."""
    every, fate = cards, {}
    for c in every:                                     # in the Papelera: nothing to read
        gone = db.in_trash(user_id, c["ref"]) if c["ref"] else None
        if gone:
            fate[id(c)] = {"state": "trash", "id": gone["id"]}
    cards = [c for c in every if id(c) not in fate]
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
        r["_book"], r["_told"] = canonical_book(book), True      # ("Paf", as pasted by hand; "PAF" is only how it is shown)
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
                f["id"] = service.keep_unread_card(user_id, canonical_book(book), c["ref"], c["text"])
    results = [{"ref": c["ref"], **fate[id(c)]} for c in every]
    n = lambda s: sum(1 for r in results if r["state"] == s)
    return {"results": results, "new": n("new"), "updated": n("updated"), "dups": n("dup"), "trashed": n("trash"),
            "unread": n("unread"), "failed": n("failed"), "ask_hcap": sorted(ask)}


# ── «Comprobar»: is any bet of the casa missing here? Nothing is read by the
#    AI nor saved ──────────────────────────────────────────────────────────

def _numbers(text):
    """Every amount printed, as a number: '1.234,56 €' and '1,80' and '1.80'."""
    out = set()
    for m in re.findall(r"(?<![\d.,])\d+(?:[.,]\d+)*(?![\d])", text or ""):
        whole, dec = re.match(r"(.*?)(?:[.,](\d{1,3}))?$", m).groups()
        out.add(round(float(re.sub(r"[.,]", "", whole) + "." + (dec or "0")), 3))
        if dec and len(dec) == 3:                       # 1.234 may be a thousand
            out.add(float(re.sub(r"[.,]", "", m)))
    return out


def _words(text):
    return {w for w in db.norm_text(text or "").split() if len(w) >= 3 and w not in db.TEAM_FILLER}


def _looks(card, b):
    """How far apart in hours (None: it isn't) are a card and a bet kept here
    without its reference: its odds, its stake (OddsHub counts in units), its
    teams and its date."""
    void = card["void"] and b.get("status") in ("void", "pending") and b.get("stake")      # (it prints 1.00, what it paid)
    if b.get("odds") and not void and not any(abs(b["odds"] - x) <= 0.011 for x in card["nums"]):
        return None
    if b["state"] != db.OUTSIDE and b.get("stake") and not any(abs(b["stake"] - x) <= 0.011 for x in card["nums"]):
        return None
    if not b.get("odds") and (b["state"] == db.OUTSIDE or not b.get("stake")):
        return None
    teams = _words(b.get("event") or "") or _words(b.get("selection") or "")
    if not teams & card["words"]:
        return None
    a, z = card["placed"], _dt(b.get("placed_at"))
    if not a or not z:
        return 48.0
    apart = abs((a - z).total_seconds()) / 3600
    return apart if apart <= 48 else None


VOID = re.compile(r"^\W*(?:cancelad|anulad|nul)[ao]s?\W*$", re.I | re.M)
SAME_MINUTE = 5 / 60         # hours: with its odds, its stake and its teams, placed then: it is that bet


def check(user_id, book, cards):
    """Which of these bets of a casa are here. cards: [{ref, text, placed, open}]
    -> for each, {state, id}: "have", "stale" (here still pending, settled there),
    "maybe" (one without its reference looks like it; placed at the same time, it
    is "have"), "trash" or "absent"."""
    want = (books_fresh.book_name(book) or "").lower()
    bets = db.bets_where(user_id, order="(state='discarded'), id")          # a live one before a deleted one
    by_part = {}
    for b in bets:
        for p in db.ticket_parts(b.get("ticket_id")):
            by_part.setdefault(p, []).append(b)
    refs = db.read_refs(user_id, want)
    out, left = [None] * len(cards), []
    for i, c in enumerate(cards):
        hit = None
        if c["ref"]:
            near = {b["id"]: b for p in db.ticket_parts(c["ref"]) for b in by_part.get(p, [])}
            hits = [b for b in near.values() if db.same_ticket(c["ref"], b["ticket_id"])]
            hit = min(hits, key=lambda b: (b["state"] == "discarded", b["id"])) if hits else None
            if not hit and any(db.same_ticket(c["ref"], r["ref"]) for r in refs):
                out[i] = {"state": "have", "id": None}   # OddsHub's
                continue
        if not hit:
            left.append(i)
        elif hit["state"] == "discarded":
            out[i] = {"state": "trash", "id": hit["id"]}
        else:
            waits = hit.get("status") == "pending" and hit["state"] != db.OUTSIDE and not c["open"]
            out[i] = {"state": "stale" if waits else "have", "id": hit["id"]}
    # The rest, against the ones kept without a reference: one bet each, the
    # nearest in time first.
    free = [b for b in bets if not b.get("ticket_id")
            and (books_fresh.book_name(bet_book(b)) or want).lower() == want]
    pairs = []
    for i in left:
        c = {"nums": _numbers(cards[i]["text"]), "words": _words(cards[i]["text"]), "void": bool(VOID.search(cards[i]["text"])), "placed": _dt(cards[i].get("placed"))}
        for b in free:
            far = _looks(c, b)
            if far is not None:
                pairs.append((b["state"] == "discarded", far, i, b["id"], b["state"]))
    used = set()
    for gone, far, i, bid, _state in sorted(pairs):
        if out[i] is None and bid not in used:
            used.add(bid)
            out[i] = {"state": "trash" if gone else "have" if far <= SAME_MINUTE else "maybe", "id": bid}
    names = {b["id"]: b for b in bets}
    for i, r in enumerate(out):
        r = out[i] = r or {"state": "absent", "id": None}
        if r["state"] == "maybe":
            b = names[r["id"]]
            r["like"] = " · ".join(x for x in (b.get("selection"), b.get("event")) if x)[:120]
    return out
