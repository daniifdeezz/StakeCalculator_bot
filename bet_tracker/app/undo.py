"""Undo for everything: each change made from the bot or the web is recorded
as one action (the rows it touched, before and after) and can be undone.

An action is the difference between two snapshots of the user's rows, taken
around the code that changes them. Undoing it puts back what it changed:
the rows it added go, the ones it deleted come back, and the columns it
edited return to their old value (unless something later changed that
column again: the later change is kept). The undo is an action itself, so
it can be undone too ("rehacer")."""

import asyncio
import contextvars
import json
import sqlite3
from contextlib import asynccontextmanager, contextmanager

from . import db
from .config import now_str

# the user's data: every row of these tables has a user_id
TABLES = ("tipsters", "filters", "channels", "book_rules", "batches", "picks", "groups", "bets", "cash_moves")
KEEP = 60                                   # actions remembered per user

_LOCKS = {}                                 # user -> asyncio.Lock: one change at a time
_ACTIVE = contextvars.ContextVar("undo_active", default=frozenset())


def snapshot(user_id):
    """{table: {rowid: (values...)}} plus the columns of each table."""
    snap, cols = {}, {}
    with db.conn() as c:
        for t in TABLES:
            cur = c.execute("SELECT rowid AS _rid, * FROM %s WHERE user_id=?" % t, (user_id,))
            names = [d[0] for d in cur.description][1:]
            cols[t] = names
            snap[t] = {r[0]: tuple(r[1:]) for r in cur.fetchall()}
    return snap, cols


def diff(before, after):
    """Only what changed: {table: {"cols", "before": {rid: row}, "after": {rid: row}}}."""
    (b, cols), (a, _) = before, after
    out = {}
    for t in TABLES:
        old, new = b[t], a[t]
        gone = {r: old[r] for r in old if r not in new}
        added = {r: new[r] for r in new if r not in old}
        changed = [r for r in old if r in new and old[r] != new[r]]
        if gone or added or changed:
            out[t] = {"cols": cols[t],
                      "before": {**gone, **{r: old[r] for r in changed}},
                      "after": {**added, **{r: new[r] for r in changed}}}
    return out


class Action:
    id = None
    summary = ""
    label = None                            # a name given by the code, instead of the summary
    before = None


_CURRENT = contextvars.ContextVar("undo_current", default=None)


def label(text):
    """Name the action being recorded ("Borrar todo") instead of describing its rows."""
    act = _CURRENT.get()
    if act is not None:
        act.label = text


@contextmanager
def recording(user_id, source="bot", undoes=None, summary=None):
    """Record what the block changes as one action (no lock: for code that
    doesn't await in between, or already holds the user's lock)."""
    act = Action()
    act.before = snapshot(user_id)
    token = _CURRENT.set(act)
    try:
        yield act
    finally:
        _CURRENT.reset(token)
        d = diff(act.before, snapshot(user_id))
        if d:
            act.summary = summary or act.label or describe(d)
            act.id = _store(user_id, source, act.summary, d, undoes)


@asynccontextmanager
async def action(user_id, source="bot"):
    """One change of the user, recorded so it can be undone. Changes of the
    same user wait for each other (so one action never takes in another's
    rows); a nested action is part of the outer one."""
    if not user_id or user_id in _ACTIVE.get():
        yield Action()
        return
    lock = _LOCKS.setdefault(user_id, asyncio.Lock())
    async with lock:
        token = _ACTIVE.set(_ACTIVE.get() | {user_id})
        try:
            with recording(user_id, source) as act:
                yield act
        finally:
            _ACTIVE.reset(token)


def _store(user_id, source, summary, d, undoes=None):
    data = {t: {"cols": v["cols"],
                "before": {str(r): list(x) for r, x in v["before"].items()},
                "after": {str(r): list(x) for r, x in v["after"].items()}} for t, v in d.items()}
    with db.conn() as c:
        cur = c.execute("INSERT INTO undo_log (user_id, created, source, summary, data, undoes) "
                        "VALUES (?,?,?,?,?,?)", (user_id, now_str(), source, summary,
                                                 json.dumps(data, default=str), undoes))
        c.execute("DELETE FROM undo_log WHERE user_id=? AND id NOT IN (SELECT id FROM undo_log "
                  "WHERE user_id=? ORDER BY id DESC LIMIT ?)", (user_id, user_id, KEEP))
        return cur.lastrowid


# ── what an action did, in words ────────────────────────────────────────

def _rows(part, side, cols):
    return {int(r): dict(zip(cols, v)) for r, v in part.get(side, {}).items()}


def _n(n, one, many):
    return "%d %s" % (n, one if n == 1 else many)


def describe(d):
    """'3 apuestas leídas', '2 guardadas como Betinum', 'pick de BetAlert'..."""
    d = {t: {"cols": v["cols"], "before": {str(k): x for k, x in v["before"].items()},
             "after": {str(k): x for k, x in v["after"].items()}} for t, v in d.items()}
    names = {}
    for side in ("before", "after"):
        names.update({r["id"]: r["name"] for r in _rows(d.get("tipsters", {}), side,
                                                         d.get("tipsters", {}).get("cols", [])).values()})
    with db.conn() as c:
        names.update({r["id"]: r["name"] for r in c.execute("SELECT id, name FROM tipsters")})

    def who(tid):
        return names.get(tid) or "¿?"

    parts = []
    t = d.get("tipsters")
    if t:
        b, a = _rows(t, "before", t["cols"]), _rows(t, "after", t["cols"])
        new = [a[r]["name"] for r in a if r not in b]
        gone = [b[r]["name"] for r in b if r not in a]
        if new:
            parts.append("tipster nuevo: " + ", ".join(new))
        if gone:
            parts.append("tipster borrado: " + ", ".join(gone))
        for r in a:
            if r not in b:
                continue
            if b[r]["archived"] != a[r]["archived"]:
                parts.append(("tipster archivado: " if a[r]["archived"] else "tipster recuperado: ")
                             + a[r]["name"])
            elif b[r]["name"] != a[r]["name"]:
                parts.append("tipster renombrado: %s → %s" % (b[r]["name"], a[r]["name"]))
    bets = d.get("bets")
    if bets:
        b, a = _rows(bets, "before", bets["cols"]), _rows(bets, "after", bets["cols"])
        new = [a[r] for r in a if r not in b]
        if new:
            drafts = sum(1 for x in new if x["state"] == "draft")
            if drafts:
                parts.append(_n(drafts, "apuesta leída", "apuestas leídas"))
            by = {}
            for x in new:
                if x["state"] != "draft":
                    by[x["tipster_id"]] = by.get(x["tipster_id"], 0) + 1
            for tid, k in by.items():
                parts.append("%s de %s" % (_n(k, "apuesta", "apuestas"), who(tid)))
        gone = [r for r in b if r not in a]
        if gone:
            parts.append(_n(len(gone), "apuesta borrada", "apuestas borradas"))
        moves, edits = {}, 0
        for r in a:
            if r not in b:
                continue
            o, x = b[r], a[r]
            if o["state"] != x["state"]:
                if x["state"] == "discarded":
                    key = "eliminada"
                elif o["state"] == "discarded":
                    key = "recuperada"
                elif x["state"] == "draft":
                    key = "devuelta a «por guardar»"
                elif x["state"] == db.OUTSIDE:
                    key = "de OddsHub"
                else:
                    key = "guardada como " + who(x["tipster_id"])
            elif o["tipster_id"] != x["tipster_id"]:
                key = "pasada a " + who(x["tipster_id"])
            elif o["status"] != x["status"]:
                key = "con resultado nuevo"
            else:
                edits += 1
                continue
            moves[key] = moves.get(key, 0) + 1
        for key, k in moves.items():
            plural_key = key.replace("eliminada", "eliminadas").replace("recuperada", "recuperadas") \
                .replace("devuelta", "devueltas").replace("guardada", "guardadas").replace("pasada", "pasadas")
            parts.append("%d %s" % (k, key if k == 1 else plural_key))
        if edits:
            parts.append(_n(edits, "apuesta editada", "apuestas editadas"))
    p = d.get("picks")
    if p:
        b, a = _rows(p, "before", p["cols"]), _rows(p, "after", p["cols"])
        new = [a[r] for r in a if r not in b]
        if new:
            tids = {x["tipster_id"] for x in new}
            parts.append("%s%s" % (_n(len(new), "pick", "picks"),
                                   " de " + who(tids.pop()) if len(tids) == 1 and None not in tids else ""))
        gone = [r for r in b if r not in a]
        if gone:
            parts.append(_n(len(gone), "pick borrado", "picks borrados"))
        ch = [r for r in a if r in b]
        if ch:
            parts.append(_n(len(ch), "pick editado", "picks editados"))
    g = d.get("groups")
    if g and not bets:
        parts.append("uniones cambiadas")
    elif g:
        b, a = g.get("before", {}), g.get("after", {})
        made = sum(1 for r in a if r not in b)
        undone = sum(1 for r in b if r not in a)
        if made:
            parts.append(_n(made, "unión", "uniones"))
        if undone:
            parts.append(_n(undone, "unión deshecha", "uniones deshechas"))
    m = d.get("cash_moves")
    if m:
        b, a = m.get("before", {}), m.get("after", {})
        new = sum(1 for r in a if r not in b)
        gone = sum(1 for r in b if r not in a)
        if new:
            parts.append(_n(new, "movimiento de dinero", "movimientos de dinero"))
        if gone:
            parts.append(_n(gone, "movimiento borrado", "movimientos borrados"))
        if not new and not gone:
            parts.append("movimientos editados")
    if any(k in d for k in ("filters", "channels", "book_rules")):
        parts.append("ajustes")
    if not parts:
        parts.append("cambios")
    s = ", ".join(parts)
    return s[0].upper() + s[1:]


# ── listing and undoing ─────────────────────────────────────────────────

def recent(user_id, limit=15):
    with db.conn() as c:
        rows = c.execute("SELECT id, created, source, summary, undone_at, undoes FROM undo_log "
                         "WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    return [dict(r) for r in rows]


def get(user_id, action_id):
    with db.conn() as c:
        r = c.execute("SELECT * FROM undo_log WHERE user_id=? AND id=?", (user_id, action_id)).fetchone()
    return dict(r) if r else None


def last_open(user_id):
    """The latest action not undone yet, or None."""
    with db.conn() as c:
        r = c.execute("SELECT id, summary FROM undo_log WHERE user_id=? AND undone_at IS NULL "
                      "ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
    return dict(r) if r else None


UNDONE, REDONE = "Deshecho: ", "Rehecho: "


class UndoError(Exception):
    pass


def _apply(c, user_id, data):
    """Put back what `data` changed, in the open connection `c`."""
    for t, part in data.items():
        if t not in TABLES:
            continue
        cols = part["cols"]
        before = {int(r): v for r, v in part["before"].items()}
        after = {int(r): v for r, v in part["after"].items()}
        for rid in [r for r in after if r not in before]:            # added: goes
            c.execute("DELETE FROM %s WHERE rowid=? AND user_id=?" % t, (rid, user_id))
        for rid, old in before.items():
            cur = c.execute("SELECT * FROM %s WHERE rowid=?" % t, (rid,)).fetchone()
            if rid not in after:                                     # deleted: comes back
                if cur is not None:
                    if list(cur) == list(old):
                        continue
                    raise UndoError("ya hay otra cosa en su sitio")
                c.execute("INSERT INTO %s (rowid, %s) VALUES (?, %s)" % (
                    t, ", ".join(cols), ", ".join("?" * len(cols))), [rid] + list(old))
                continue
            if cur is None or cur["user_id"] != user_id:             # edited, then deleted later: stays deleted
                continue
            new = after[rid]
            sets = {col: o for col, o, n in zip(cols, old, new)
                    if o != n and _same(cur[col], n)}               # changed later again: the later one stays
            if sets:
                c.execute("UPDATE %s SET %s WHERE rowid=?" % (t, ", ".join("%s=?" % k for k in sets)),
                          list(sets.values()) + [rid])


def _same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 1e-9
        except (TypeError, ValueError):
            return False
    return a == b


def undo(user_id, action_id):
    """Undo one action. Returns the new action (the undo, which can itself be
    undone). Raises UndoError when it can't."""
    a = get(user_id, action_id)
    if not a:
        raise UndoError("no encuentro ese cambio")
    if a["undone_at"]:
        raise UndoError("ya estaba deshecho")
    data = json.loads(a["data"])
    if a["summary"].startswith(UNDONE):                  # undoing an undo is redoing
        summary = REDONE + a["summary"][len(UNDONE):]
    elif a["summary"].startswith(REDONE):
        summary = UNDONE + a["summary"][len(REDONE):]
    else:
        summary = UNDONE + a["summary"]
    outer = _CURRENT.get()                              # e.g. the bot's button handler
    with recording(user_id, "undo", undoes=action_id, summary=summary) as act:
        c = sqlite3.connect(db.DB_PATH)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys = OFF")
            _apply(c, user_id, data)
            c.commit()
        except (UndoError, sqlite3.IntegrityError) as e:
            c.rollback()
            raise UndoError(str(e) if isinstance(e, UndoError) else
                            "choca con algo que hiciste después") from e
        finally:
            c.close()
    with db.conn() as c:
        c.execute("UPDATE undo_log SET undone_at=? WHERE id=?", (now_str(), action_id))
        # undoing an undo puts its change back on, which again undoes what that one undid...
        target, on = a["undoes"], True
        while target:
            c.execute("UPDATE undo_log SET undone_at=? WHERE id=? AND user_id=?",
                      (None if on else now_str(), target, user_id))
            r = c.execute("SELECT undoes FROM undo_log WHERE id=?", (target,)).fetchone()
            target, on = (r["undoes"] if r else None), not on
    if outer is not None:                               # the undo is its own action, not the handler's
        outer.before = snapshot(user_id)
    return act


async def undo_locked(user_id, action_id):
    """undo() taking the user's lock, so no other change runs in the middle."""
    if user_id in _ACTIVE.get():
        return undo(user_id, action_id)
    lock = _LOCKS.setdefault(user_id, asyncio.Lock())
    async with lock:
        return undo(user_id, action_id)
