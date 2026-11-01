"""SQLite storage. One file in DATA_DIR (a Railway volume in production)."""

import json
import os
import sqlite3
from contextlib import contextmanager

from .betlogic import norm_text
from .config import DATA_DIR, now_str

DB_PATH = os.path.join(DATA_DIR, "bettracker.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tipsters (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0,
    last_used TEXT,
    UNIQUE (user_id, name)
);
CREATE TABLE IF NOT EXISTS filters (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    tipster_id INTEGER REFERENCES tipsters(id) ON DELETE SET NULL,
    sport TEXT,
    stake REAL,
    text TEXT
);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    source TEXT
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    label TEXT NOT NULL,
    axis TEXT, side TEXT, line REAL,
    odds REAL NOT NULL,
    stake REAL NOT NULL,
    exact INTEGER NOT NULL DEFAULT 1,
    kind TEXT NOT NULL DEFAULT 'asian'        -- asian (exact/approx line) | position (several lines)
);
CREATE TABLE IF NOT EXISTS bets (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    batch_id INTEGER,
    state TEXT NOT NULL DEFAULT 'draft',      -- draft | saved | discarded
    created_at TEXT NOT NULL,
    placed_at TEXT, bookmaker TEXT, ticket_id TEXT, sport TEXT,   -- bookmaker: unused
    competition TEXT, event TEXT, home TEXT, away TEXT, kickoff TEXT,
    is_live INTEGER DEFAULT 0,
    market_raw TEXT, market_type TEXT, selection TEXT, team_side TEXT,
    line REAL, home_handicap REAL,
    odds REAL, stake REAL, currency TEXT,
    is_freebet INTEGER DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    payout REAL,
    is_parlay INTEGER DEFAULT 0,
    legs TEXT,
    confidence REAL, doubts TEXT,
    needs_review INTEGER DEFAULT 0, review_reasons TEXT,
    tipster_id INTEGER REFERENCES tipsters(id),
    group_id INTEGER REFERENCES groups(id),
    dedup_key TEXT,
    settled_at TEXT,
    exported_at TEXT,
    no_group INTEGER NOT NULL DEFAULT 0      -- user split it: never auto-merge again
);
CREATE INDEX IF NOT EXISTS bets_user_state ON bets (user_id, state);
CREATE INDEX IF NOT EXISTS bets_dedup ON bets (user_id, dedup_key);
"""

BET_FIELDS = (
    "placed_at", "ticket_id", "sport", "competition", "event",
    "home", "away", "kickoff", "is_live", "market_raw", "market_type",
    "selection", "team_side", "line", "home_handicap", "odds", "stake",
    "currency", "is_freebet", "status", "payout", "is_parlay", "legs",
    "confidence", "doubts", "needs_review", "review_reasons", "dedup_key",
)


MIGRATIONS = [
    ("groups", "kind", "ALTER TABLE groups ADD COLUMN kind TEXT NOT NULL DEFAULT 'asian'"),
    ("bets", "no_group", "ALTER TABLE bets ADD COLUMN no_group INTEGER NOT NULL DEFAULT 0"),
    # view filters for the web: "this tipster is all basketball" / "always 15 €"
    ("tipsters", "f_sport", "ALTER TABLE tipsters ADD COLUMN f_sport TEXT"),
    ("tipsters", "f_stake", "ALTER TABLE tipsters ADD COLUMN f_stake REAL"),
]


def init():
    os.makedirs(DATA_DIR, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
        for table, column, sql in MIGRATIONS:          # databases created before the column
            if column not in {r["name"] for r in c.execute("PRAGMA table_info(%s)" % table)}:
                c.execute(sql)
        # filters used to live on the tipster row (one per tipster): move them out
        for r in c.execute("SELECT id, user_id, f_sport, f_stake FROM tipsters "
                           "WHERE f_sport IS NOT NULL OR f_stake IS NOT NULL").fetchall():
            c.execute("INSERT INTO filters (user_id, tipster_id, sport, stake) VALUES (?,?,?,?)",
                      (r["user_id"], r["id"], r["f_sport"], r["f_stake"]))
            c.execute("UPDATE tipsters SET f_sport=NULL, f_stake=NULL WHERE id=?", (r["id"],))


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def _bet(row):
    if row is None:
        return None
    b = dict(row)
    b["legs"] = json.loads(b["legs"]) if b.get("legs") else []
    return b


# ── tipsters ────────────────────────────────────────────────────────────

def tipsters(user_id):
    """Active tipsters, most recently used first."""
    with conn() as c:
        rows = c.execute(
            "SELECT * FROM tipsters WHERE user_id=? AND archived=0 "
            "ORDER BY COALESCE(last_used,'') DESC, name", (user_id,)).fetchall()
    return [dict(r) for r in rows]


def tipster(tipster_id):
    with conn() as c:
        r = c.execute("SELECT * FROM tipsters WHERE id=?", (tipster_id,)).fetchone()
    return dict(r) if r else None


def add_tipster(user_id, name):
    """Create (or un-archive) a tipster; returns its id."""
    name = " ".join(name.split())[:40]
    with conn() as c:
        r = c.execute("SELECT id FROM tipsters WHERE user_id=? AND name=?",
                      (user_id, name)).fetchone()
        if r:
            c.execute("UPDATE tipsters SET archived=0 WHERE id=?", (r["id"],))
            return r["id"]
        return c.execute("INSERT INTO tipsters (user_id, name) VALUES (?, ?)",
                         (user_id, name)).lastrowid


def archive_tipster(user_id, name):
    with conn() as c:
        return c.execute("UPDATE tipsters SET archived=1 WHERE user_id=? AND name=?",
                         (user_id, name)).rowcount


# ── view filters (web): "basketball", "15 €", "NBA"… optionally tied to a tipster

def filters(user_id):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM filters WHERE user_id=? ORDER BY id", (user_id,))]


def add_filter(user_id, tipster_id=None, sport=None, stake=None, text=None):
    with conn() as c:
        return c.execute("INSERT INTO filters (user_id, tipster_id, sport, stake, text) "
                         "VALUES (?,?,?,?,?)", (user_id, tipster_id, sport, stake, text)).lastrowid


def update_filter(user_id, filter_id, tipster_id, sport, stake, text):
    with conn() as c:
        return c.execute("UPDATE filters SET tipster_id=?, sport=?, stake=?, text=? "
                         "WHERE id=? AND user_id=?",
                         (tipster_id, sport, stake, text, filter_id, user_id)).rowcount


def delete_filter(user_id, filter_id):
    with conn() as c:
        return c.execute("DELETE FROM filters WHERE id=? AND user_id=?",
                         (filter_id, user_id)).rowcount


def touch_tipster(tipster_id):
    with conn() as c:
        c.execute("UPDATE tipsters SET last_used=? WHERE id=?", (now_str(), tipster_id))


# ── bets ────────────────────────────────────────────────────────────────

def new_batch(user_id, source):
    with conn() as c:
        return c.execute("INSERT INTO batches (user_id, created_at, source) VALUES (?, ?, ?)",
                         (user_id, now_str(), source)).lastrowid


def insert_bet(user_id, batch_id, b):
    vals = [json.dumps(b[f], ensure_ascii=False) if f == "legs" else b.get(f) for f in BET_FIELDS]
    with conn() as c:
        return c.execute(
            "INSERT INTO bets (user_id, batch_id, state, created_at, settled_at, "
            + ", ".join(BET_FIELDS) + ") VALUES (?, ?, 'draft', ?, ?, "
            + ", ".join("?" * len(BET_FIELDS)) + ")",
            [user_id, batch_id, now_str(),
             now_str() if b.get("status") != "pending" else None] + vals).lastrowid


def find_existing(user_id, b, exclude=()):
    """A live (draft or saved) bet that is the same bet as `b`, skipping ids in
    `exclude` (already matched in this upload, so two identical bets settle
    two stored bets, not the same one twice).

    Same ticket reference if `b` has one. Otherwise, or if no bet has that
    reference, the same dedup key — but a stored bet with a DIFFERENT ticket
    reference is a different bet: placing the same line twice at the same
    odds and stake is common when laddering a match."""
    skip = " AND id NOT IN (%s)" % ",".join("%d" % i for i in exclude) if exclude else ""
    with conn() as c:
        if b.get("ticket_id"):
            r = c.execute(
                "SELECT * FROM bets WHERE user_id=? AND state!='discarded' AND ticket_id=?" + skip
                + " LIMIT 1", (user_id, b["ticket_id"])).fetchone()
            if r:
                return _bet(r)
        q = ("SELECT * FROM bets WHERE user_id=? AND state!='discarded' AND dedup_key=?" + skip
             + (" AND COALESCE(ticket_id,'')=''" if b.get("ticket_id") else "")
             # a stored pending bet is the likeliest match for a settled screenshot
             + " ORDER BY (status='pending') DESC, id LIMIT 1")
        r = c.execute(q, (user_id, b["dedup_key"])).fetchone()
        if r or b.get("event") or not b.get("odds") or not b.get("stake"):
            return _bet(r)
        # No match visible (a collapsed bet in a pasted history): same
        # selection wording, odds and stake.
        rows = c.execute(
            "SELECT * FROM bets WHERE user_id=? AND state!='discarded' AND ROUND(odds, 2)=ROUND(?, 2) "
            "AND ROUND(stake, 2)=ROUND(?, 2)" + skip
            + (" AND COALESCE(ticket_id,'')=''" if b.get("ticket_id") else "")
            + " ORDER BY (status='pending') DESC, id", (user_id, b["odds"], b["stake"])).fetchall()
    want = selection_tokens(b.get("selection") or b.get("market_raw"))
    for row in rows:
        if want and selection_tokens(row["selection"] or row["market_raw"]) == want:
            return _bet(row)
    return None


# Filler words that differ between how a slip and a history word the same pick.
SELECTION_FILLER = {"de", "del", "la", "el", "los", "las", "ah", "eh", "handicap", "hcp", "goles", "gol",
                    "puntos", "total", "resultado", "apuesta", "apuestas", "con", "incl", "incluida",
                    "prorroga", "numero"}


def selection_tokens(sel):
    """'Más 1,5 Goles' and 'Más de 1.5' -> {'mas', '1', '5'}."""
    return frozenset(t for t in norm_text(sel).split() if t not in SELECTION_FILLER)


def get_bet(user_id, bet_id):
    with conn() as c:
        return _bet(c.execute("SELECT * FROM bets WHERE id=? AND user_id=?",
                              (bet_id, user_id)).fetchone())


def bets_where(user_id, where="1=1", params=(), order="id"):
    with conn() as c:
        rows = c.execute("SELECT * FROM bets WHERE user_id=? AND (" + where + ") ORDER BY " + order,
                         (user_id,) + tuple(params)).fetchall()
    return [_bet(r) for r in rows]


def update_bet(user_id, bet_id, **fields):
    if not fields:
        return
    if "legs" in fields:
        fields["legs"] = json.dumps(fields["legs"], ensure_ascii=False)
    cols = ", ".join(k + "=?" for k in fields)
    with conn() as c:
        c.execute("UPDATE bets SET " + cols + " WHERE id=? AND user_id=?",
                  list(fields.values()) + [bet_id, user_id])


def settle(user_id, bet_id, status, payout=None):
    update_bet(user_id, bet_id, status=status, payout=payout,
               settled_at=None if status == "pending" else now_str())


def save_batch(user_id, batch_id, tipster_id, only_bet=None):
    """Assign a tipster to the batch's drafts (or one draft) and save them.
    Returns the ids saved."""
    q = "SELECT id FROM bets WHERE user_id=? AND batch_id=? AND state='draft'"
    args = [user_id, batch_id]
    if only_bet:
        q += " AND id=?"
        args.append(only_bet)
    with conn() as c:
        ids = [r["id"] for r in c.execute(q, args).fetchall()]
        c.executemany("UPDATE bets SET state='saved', tipster_id=? WHERE id=?",
                      [(tipster_id, i) for i in ids])
    touch_tipster(tipster_id)
    return ids


def discard(user_id, bet_ids):
    with conn() as c:
        c.executemany("UPDATE bets SET state='discarded', group_id=NULL WHERE id=? AND user_id=?",
                      [(i, user_id) for i in bet_ids])


# ── groups ──────────────────────────────────────────────────────────────

def create_group(user_id, label, fit, bet_ids, kind="asian"):
    with conn() as c:
        gid = c.execute(
            "INSERT INTO groups (user_id, created_at, label, axis, side, line, odds, stake, exact, kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, now_str(), label, fit.axis, fit.side, fit.line,
             fit.odds, fit.stake, 1 if fit.exact else 0, kind)).lastrowid
        c.executemany("UPDATE bets SET group_id=? WHERE id=? AND user_id=?",
                      [(gid, i, user_id) for i in bet_ids])
    return gid


def update_group(user_id, group_id, label, fit, bet_ids, kind):
    """Re-point an existing group at a new set of legs, keeping its id (so a
    'Separar' button sent earlier still refers to the same bet)."""
    with conn() as c:
        c.execute("UPDATE groups SET label=?, axis=?, side=?, line=?, odds=?, stake=?, exact=?, kind=? "
                  "WHERE id=? AND user_id=?",
                  (label, fit.axis, fit.side, fit.line, fit.odds, fit.stake,
                   1 if fit.exact else 0, kind, group_id, user_id))
        c.execute("UPDATE bets SET group_id=NULL WHERE group_id=? AND user_id=?", (group_id, user_id))
        c.executemany("UPDATE bets SET group_id=? WHERE id=? AND user_id=?",
                      [(group_id, i, user_id) for i in bet_ids])


def get_group(user_id, group_id):
    with conn() as c:
        r = c.execute("SELECT * FROM groups WHERE id=? AND user_id=?",
                      (group_id, user_id)).fetchone()
    return dict(r) if r else None


def ungroup(user_id, group_id, by_user=True):
    """Dissolve a group. by_user marks the legs so they are never merged
    automatically again (the user chose to keep them apart)."""
    with conn() as c:
        n = c.execute("UPDATE bets SET group_id=NULL, no_group=MAX(no_group, ?) "
                      "WHERE group_id=? AND user_id=?",
                      (1 if by_user else 0, group_id, user_id)).rowcount
        c.execute("DELETE FROM groups WHERE id=? AND user_id=?", (group_id, user_id))
    return n


def mark_exported(user_id, bet_ids):
    with conn() as c:
        c.executemany("UPDATE bets SET exported_at=? WHERE id=? AND user_id=?",
                      [(now_str(), i, user_id) for i in bet_ids])
