"""SQLite storage. One file in DATA_DIR (a Railway volume in production)."""

import json
import os
import re
from functools import lru_cache
import sqlite3
from contextlib import contextmanager
from datetime import timedelta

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
    state TEXT NOT NULL DEFAULT 'draft',      -- draft | saved | discarded | oddshub (kept only to recognise it)
    created_at TEXT NOT NULL,
    placed_at TEXT, bookmaker TEXT, ticket_id TEXT, sport TEXT,   -- bookmaker: from the extension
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
    no_group INTEGER NOT NULL DEFAULT 0,     -- user split it: never auto-merge again
    discarded_at TEXT
);
CREATE INDEX IF NOT EXISTS bets_user_state ON bets (user_id, state);
-- A tipster's pick: a message forwarded from their Telegram channel, or a
-- line of a list pasted in. Used to say whose each new bet is.
CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    tipster_id INTEGER REFERENCES tipsters(id) ON DELETE SET NULL,
    channel TEXT,                             -- the channel it came from ("Divergence LIVE Hard")
    posted_at TEXT NOT NULL,                  -- "YYYY-MM-DD HH:MM", or a bare day for list picks
    created_at TEXT NOT NULL,
    sport TEXT, home TEXT, away TEXT, event TEXT,
    market TEXT, line REAL, odds REAL,
    text TEXT                                 -- what the message said, to match on when not read
);
CREATE INDEX IF NOT EXISTS picks_user_time ON picks (user_id, posted_at);
-- Which tipster each Telegram channel belongs to (asked once).
CREATE TABLE IF NOT EXISTS readings (            -- "⏳ Leyendo…" messages of reads in progress
    chat_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    started TEXT NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
CREATE TABLE IF NOT EXISTS book_rules (          -- how a bookmaker's whole-line handicap works
    user_id INTEGER NOT NULL,
    book TEXT NOT NULL,
    hcap TEXT NOT NULL,                             -- euro (3 outcomes: -1 = -1.5) | asian (push)
    PRIMARY KEY (user_id, book)
);

CREATE TABLE IF NOT EXISTS channels (
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    tipster_id INTEGER REFERENCES tipsters(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, title)
);
CREATE INDEX IF NOT EXISTS bets_dedup ON bets (user_id, dedup_key);
CREATE TABLE IF NOT EXISTS undo_log (            -- every change, to undo it (app/undo.py)
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created TEXT NOT NULL,
    source TEXT,
    summary TEXT NOT NULL,
    data TEXT NOT NULL,
    undone_at TEXT,
    undoes INTEGER
);
CREATE INDEX IF NOT EXISTS undo_user ON undo_log (user_id, id);
CREATE TABLE IF NOT EXISTS team_names (          -- two names said to be, or not, the same team
    a TEXT NOT NULL,                             -- plain spellings, a < b
    b TEXT NOT NULL,
    name_a TEXT, name_b TEXT,                    -- as they were written
    same INTEGER,                                -- 1 / 0; NULL: the AI wasn't sure
    source TEXT NOT NULL,                        -- 'user' | 'ai'
    why TEXT,
    created TEXT NOT NULL,
    PRIMARY KEY (a, b)
);
CREATE TABLE IF NOT EXISTS doubt_no (            -- "no es esa" answered in the Dudas tab
    user_id INTEGER NOT NULL,
    bet_id INTEGER NOT NULL,
    kind TEXT NOT NULL,                          -- 'oddshub' | 'pick'
    other_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, bet_id, kind, other_id)
);
CREATE TABLE IF NOT EXISTS cash_moves (          -- money in and out of a casa (app/casas.py)
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    book TEXT NOT NULL,                          -- as shown ("PAF", "Retabet")
    kind TEXT NOT NULL,                          -- deposit | withdrawal
    amount REAL NOT NULL,                        -- euros, > 0
    at TEXT NOT NULL,                            -- "YYYY-MM-DD HH:MM" or "YYYY-MM-DD"
    ref TEXT, method TEXT, note TEXT,
    pending INTEGER NOT NULL DEFAULT 0,          -- a withdrawal not paid out yet
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS cash_moves_user ON cash_moves (user_id, book);
CREATE TABLE IF NOT EXISTS subscriptions (       -- what a tipster's subscription costs (app/subs.py)
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL,
    tipster_id INTEGER NOT NULL,
    amount REAL NOT NULL,                        -- euros each time
    every TEXT NOT NULL,                         -- week | month | quarter | half | year | once
    started TEXT NOT NULL,                       -- "YYYY-MM-DD", the first charge
    ended TEXT,                                  -- the day access ends: no charge from then on
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (            -- one value per user and key ("oddshub_unit": euros per unit)
    user_id INTEGER NOT NULL,
    key TEXT NOT NULL,
    value TEXT,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS read_refs (           -- references read in a casa's history that no bet row keeps
    user_id INTEGER NOT NULL,                    -- (OddsHub's bets): not read again
    book TEXT NOT NULL,
    ref TEXT NOT NULL,
    settled INTEGER NOT NULL DEFAULT 0,
    at TEXT NOT NULL,
    PRIMARY KEY (user_id, book, ref)
);
"""

BET_FIELDS = (
    "placed_at", "ticket_id", "sport", "competition", "event",
    "home", "away", "kickoff", "is_live", "market_raw", "market_type",
    "selection", "team_side", "line", "home_handicap", "odds", "stake",
    "currency", "is_freebet", "status", "payout", "is_parlay", "legs",
    "confidence", "doubts", "needs_review", "review_reasons", "dedup_key", "bookmaker",
    "closing_odds", "clv",
)


MIGRATIONS = [
    ("groups", "kind", "ALTER TABLE groups ADD COLUMN kind TEXT NOT NULL DEFAULT 'asian'"),
    ("bets", "no_group", "ALTER TABLE bets ADD COLUMN no_group INTEGER NOT NULL DEFAULT 0"),
    # view filters for the web: "this tipster is all basketball" / "always 15 €"
    ("tipsters", "f_sport", "ALTER TABLE tipsters ADD COLUMN f_sport TEXT"),
    ("tipsters", "f_stake", "ALTER TABLE tipsters ADD COLUMN f_stake REAL"),
    # when a bet was deleted, so the latest ones can be listed and restored
    ("bets", "discarded_at", "ALTER TABLE bets ADD COLUMN discarded_at TEXT"),
    # closing odds and CLV % (OddsHub exports them)
    ("bets", "closing_odds", "ALTER TABLE bets ADD COLUMN closing_odds REAL"),
    ("bets", "clv", "ALTER TABLE bets ADD COLUMN clv REAL"),
    # the pick a bet was recognised from, and its channel (BetAlert has many)
    ("bets", "pick_id", "ALTER TABLE bets ADD COLUMN pick_id INTEGER"),
    ("bets", "channel", "ALTER TABLE bets ADD COLUMN channel TEXT"),
    # an OddsHub export proved it OddsHub's (not a mark you made in a history)
    ("bets", "oddshub_claimed", "ALTER TABLE bets ADD COLUMN oddshub_claimed INTEGER NOT NULL DEFAULT 0"),
    # the OddsHub export's own row (JSON: stake and profit in units, odds, EV,
    # fair odds, profile...), for the OddsHub graphs
    ("bets", "oh", "ALTER TABLE bets ADD COLUMN oh TEXT"),
    # a bet placed from an alert, saved by the extension (alert_bets.py): its id there
    ("bets", "alert_id", "ALTER TABLE bets ADD COLUMN alert_id TEXT"),
    # a pick kept by the extension: the bets and marks it was kept for (JSON list of their ids there)
    ("picks", "made_for", "ALTER TABLE picks ADD COLUMN made_for TEXT"),
]


# OddsHub's bets are tracked in OddsHub itself. Here they are only remembered
# (state 'oddshub') so a pasted history recognises them and doesn't ask: never
# listed, counted in the stats or exported.
OUTSIDE = "oddshub"
_IS_OUTSIDE = "tipster_id IN (SELECT id FROM tipsters WHERE LOWER(name)='%s')" % OUTSIDE


def setting(user_id, key, default=None):
    with conn() as c:
        r = c.execute("SELECT value FROM settings WHERE user_id=? AND key=?", (user_id, key)).fetchone()
    return r["value"] if r and r["value"] is not None else default


def set_setting(user_id, key, value):
    with conn() as c:
        if value is None:
            c.execute("DELETE FROM settings WHERE user_id=? AND key=?", (user_id, key))
        else:
            c.execute("INSERT INTO settings (user_id, key, value) VALUES (?,?,?) "
                      "ON CONFLICT (user_id, key) DO UPDATE SET value=excluded.value", (user_id, key, str(value)))


def add_read_ref(user_id, book, ref, settled):
    with conn() as c:
        c.execute("INSERT INTO read_refs (user_id, book, ref, settled, at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT (user_id, book, ref) DO UPDATE SET settled=excluded.settled, at=excluded.at",
                  (user_id, book, ref, 1 if settled else 0, now_str()))


def drop_read_refs(user_id, book, refs):
    with conn() as c:
        c.executemany("DELETE FROM read_refs WHERE user_id=? AND book=? AND ref=?", [(user_id, book, r) for r in refs])


def read_refs(user_id, book):
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT ref, settled FROM read_refs WHERE user_id=? AND book=?",
                                           (user_id, book)).fetchall()]


def init():
    os.makedirs(DATA_DIR, exist_ok=True)
    with conn() as c:
        c.executescript(SCHEMA)
        for table, column, sql in MIGRATIONS:          # databases created before the column
            if column not in {r["name"] for r in c.execute("PRAGMA table_info(%s)" % table)}:
                c.execute(sql)
        # looking a bet up by its reference and by its stake (find_existing)
        cols = {r["name"] for r in c.execute("PRAGMA table_info(bets)")}
        for col in ("ticket_id", "stake"):
            if col in cols:
                c.execute("CREATE INDEX IF NOT EXISTS bets_%s ON bets (user_id, %s)" % (col, col))
        # bets saved under OddsHub before they stopped being kept here
        if "tipster_id" in {r["name"] for r in c.execute("PRAGMA table_info(bets)")}:
            gone = c.execute("UPDATE bets SET state='oddshub', group_id=NULL WHERE state='saved' AND "
                             + _IS_OUTSIDE).rowcount
            if gone:                                   # their merged bets go with them
                c.execute("DELETE FROM groups WHERE id NOT IN "
                          "(SELECT group_id FROM bets WHERE group_id IS NOT NULL)")
        # filters used to live on the tipster row (one per tipster): move them out
        for r in c.execute("SELECT id, user_id, f_sport, f_stake FROM tipsters "
                           "WHERE f_sport IS NOT NULL OR f_stake IS NOT NULL").fetchall():
            c.execute("INSERT INTO filters (user_id, tipster_id, sport, stake) VALUES (?,?,?,?)",
                      (r["user_id"], r["id"], r["f_sport"], r["f_stake"]))
            c.execute("UPDATE tipsters SET f_sport=NULL, f_stake=NULL WHERE id=?", (r["id"],))
    load_team_names()


def _plain_name(x):
    from .matching import TRANSLIT, _plain
    return _plain((x or "").translate(TRANSLIT))


def load_team_names():
    """What was settled about pairs of names, into the matching."""
    from .matching import set_known_names
    with conn() as c:
        set_known_names([(r["a"], r["b"], r["same"]) for r in c.execute("SELECT a, b, same FROM team_names")])


def team_name(x, y):
    """The row about two names, or None."""
    a, b = sorted((_plain_name(x), _plain_name(y)))
    with conn() as c:
        r = c.execute("SELECT * FROM team_names WHERE a=? AND b=?", (a, b)).fetchone()
    return dict(r) if r else None


def set_team_name(x, y, same, source, why=None):
    """Remember that x and y are (1), are not (0) or may be (None) the same
    team. What you said is never overwritten by the AI."""
    a, b = sorted((_plain_name(x), _plain_name(y)))
    if not a or not b or a == b:
        return
    old = team_name(x, y)
    if old and old["source"] == "user" and source != "user":
        return
    na, nb = (x, y) if _plain_name(x) == a else (y, x)
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO team_names (a, b, name_a, name_b, same, source, why, created) "
                  "VALUES (?,?,?,?,?,?,?,?)", (a, b, na, nb, same, source, why, now_str()))
    load_team_names()


def doubt_noes(user_id):
    with conn() as c:
        return {(r["bet_id"], r["kind"], r["other_id"]) for r in c.execute(
            "SELECT bet_id, kind, other_id FROM doubt_no WHERE user_id=?", (user_id,))}


def add_doubt_no(user_id, bet_id, kind, other_id):
    with conn() as c:
        c.execute("INSERT OR IGNORE INTO doubt_no (user_id, bet_id, kind, other_id) VALUES (?,?,?,?)",
                  (user_id, bet_id, kind, other_id))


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


def tipster(tipster_id, user_id=None):
    """A tipster by id; with `user_id`, only if it is that user's."""
    with conn() as c:
        if user_id is None:
            r = c.execute("SELECT * FROM tipsters WHERE id=?", (tipster_id,)).fetchone()
        else:
            r = c.execute("SELECT * FROM tipsters WHERE id=? AND user_id=?", (tipster_id, user_id)).fetchone()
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


def find_existing(user_id, b, exclude=(), trashed=False):
    """A live (draft or saved) bet that is the same bet as `b`, skipping ids in
    `exclude` (already matched in this upload, so two identical bets settle
    two stored bets, not the same one twice).

    1. Same ticket reference (also "6KUBLCMI" vs "6KUBLCMI / 2969427285").
    2. Same dedup key (exact structured fields).
    3. A looser look (see _similar): the same fixture written differently,
       odds read 1.80 vs 1.81, a history row without odds, a market the model
       classified differently...
    A stored bet with a DIFFERENT ticket reference is always a different bet:
    placing the same line twice at the same odds and stake is common.
    `trashed`: the same question about the deleted ones (the Papelera)."""
    live = "state='discarded'" if trashed else "state!='discarded'"
    skip = " AND id NOT IN (%s)" % ",".join("%d" % i for i in exclude) if exclude else ""
    with conn() as c:
        if b.get("ticket_id"):
            hit = _by_ticket(c, user_id, b["ticket_id"], exclude, live)
            if hit:
                return hit
        q = ("SELECT * FROM bets WHERE user_id=? AND " + live + " AND dedup_key=?" + skip
             + (" AND COALESCE(ticket_id,'')=''" if b.get("ticket_id") else "")
             # a stored pending bet is the likeliest match for a settled screenshot
             + " ORDER BY (status='pending') DESC, id")
        for r in c.execute(q, (user_id, b["dedup_key"])).fetchall():
            if not _conflict(b, _bet(r)):
                return _bet(r)
        if not b.get("stake"):
            return None
        # Only rows _similar() could take: with fixed stakes, "the same stake"
        # alone is almost the whole history. Two referenced bets were settled by
        # the ticket step, and two dated more than 48 h apart are different bets
        # (_conflict); rows whose date isn't a plain date are kept, as before.
        near, args = "", []
        if b.get("ticket_id"):
            near += " AND COALESCE(ticket_id,'')=''"
        when = _when(b)
        if when:
            near += (" AND (placed_at IS NULL OR placed_at NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*'"
                     " OR placed_at BETWEEN ? AND ?)")
            args += [(when - timedelta(days=3)).strftime("%Y-%m-%d"),
                     (when + timedelta(days=3)).strftime("%Y-%m-%d") + "~"]
        rows = [_bet(x) for x in c.execute(
            "SELECT * FROM bets WHERE user_id=? AND " + live + " AND stake > ? AND stake < ?" + near + skip
            + " ORDER BY (status='pending') DESC, id",
            [user_id, b["stake"] - 0.011, b["stake"] + 0.011] + args).fetchall()]
    best, best_score = None, 0.0
    for row in rows:
        sc = _similar(b, row)
        if sc > best_score:
            best, best_score = row, sc
    return best


def ticket_parts(t):
    """'6KUBLCMI / 2969427285' -> {'6KUBLCMI', '2969427285'}; 'O/14203801/0000123'
    -> {'14203801', '0000123'}."""
    return set(re.findall(r"[A-Z0-9]{5,}", (t or "").upper()))


def same_ticket(x, y):
    """One reference's parts all appear in the other: '6KUBLCMI' and
    '6KUBLCMI / 2969427285', 'O/14203801/0000123' and '14203801/0000123'.
    ('O/14203801/0000120' vs 'O/14203801/0000121' share only the account.)"""
    a, b = ticket_parts(x), ticket_parts(y)
    return bool(a and b) and (a <= b or b <= a)


def _by_ticket(c, user_id, ticket, exclude, live):
    skip = " AND id NOT IN (%s)" % ",".join("%d" % i for i in exclude) if exclude else ""
    r = c.execute("SELECT * FROM bets WHERE user_id=? AND " + live + " AND ticket_id=?" + skip + " LIMIT 1",
                  (user_id, ticket)).fetchone()
    return _bet(r) if r else _ticket_match(c, user_id, ticket, set(exclude), live)


def in_trash(user_id, ticket):
    """The deleted bet with this reference, if no bet that is still here has it."""
    with conn() as c:
        if _by_ticket(c, user_id, ticket, (), "state!='discarded'"):
            return None
        return _by_ticket(c, user_id, ticket, (), "state='discarded'")


def _ticket_match(c, user_id, ticket, excluded, live):
    """A stored bet whose reference is the same one written another way."""
    parts = sorted(ticket_parts(ticket))
    if not parts:
        return None
    # same_ticket() needs one reference's parts all in the other's, so a match
    # contains at least one of these parts: only those rows are compared
    like = " OR ".join("UPPER(ticket_id) LIKE ?" for _ in parts)
    for r in c.execute("SELECT id, ticket_id FROM bets WHERE user_id=? AND " + live + " "
                       "AND COALESCE(ticket_id,'')!='' AND (" + like + ")",
                       [user_id] + ["%" + p + "%" for p in parts]).fetchall():
        if r["id"] not in excluded and same_ticket(ticket, r["ticket_id"]):
            return _bet(c.execute("SELECT * FROM bets WHERE id=?", (r["id"],)).fetchone())
    return None


# words that say nothing about which team it is
TEAM_FILLER = {"fc", "cf", "cd", "ud", "sd", "sc", "ac", "afc", "club", "de", "del", "la", "el", "the",
               "and", "y", "res", "reserves", "women", "fem", "femenino", "u19", "u21", "u23", "ii", "b"}


def team_tokens(name):
    return {t for t in norm_text(name).split() if len(t) > 2 and t not in TEAM_FILLER}


def _same_team(x, y):
    a, b = team_tokens(x), team_tokens(y)
    if not a or not b:
        return False
    if a & b:
        return True
    # "Atl." / "Atlético", "Man Utd" / "Manchester United": a shared prefix
    return any(len(p) >= 3 and len(q) >= 3 and (p.startswith(q[:4]) or q.startswith(p[:4])) and p[:3] == q[:3]
               for p in a for q in b)


def _teams(bet):
    from .betlogic import split_event
    home, away = bet.get("home") or "", bet.get("away") or ""
    if not (home and away):
        home, away = split_event(bet.get("event") or "")
    return home, away


def _when(bet):
    v = bet.get("placed_at") or ""
    return _when_str(v if isinstance(v, str) else str(v))


@lru_cache(maxsize=200000)
def _when_str(v):
    from datetime import datetime
    for fmt, n in (("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(v[:n], fmt)
        except ValueError:
            continue
    return None


# opposite picks that otherwise read almost the same
OPPOSITES = [({"mas", "over"}, {"menos", "under"}), ({"si", "yes"}, {"no"}), ({"par", "even"}, {"impar", "odd"})]


def _jaccard(x, y):
    return len(x & y) / len(x | y) if x and y else 0.0


def _book_key(name):
    """'Betfair Sportsbook' / 'Betfair', 'Winamax ES' / 'Winamax': the brand."""
    words = norm_text(name).split()
    return words[0] if words else ""


# Markets that are the same bet written another way by OddsHub and a bookmaker.
_FAMILY = {"TOTAL": "total", "ASIAN_TOTAL": "total", "ASIAN_HANDICAP": "hcap", "EURO_HANDICAP": "hcap"}


def find_unit_twin(user_id, b, state, exclude=(), names=True, pool=None, siblings=True):
    """The bet in `state` that is `b` read from the other side: a bookmaker's
    bet and the same bet in OddsHub's export, whose stakes are in units
    (1.25u = 12.50 €), so the stake can't tell. Same match, market, side,
    line and bookmaker, odds within 5 % (the price moves between tracking and
    placing) and placed within 48 hours (a slip's date can be read wrong, as
    a settled date: only days apart is another bet): the closest one, in
    time and odds, wins. One already taken by
    another bet is no longer in `state`.
    names=False: the one where everything but the team names fits, placed
    within 3 hours, whose names don't tell (a doubt, for the Dudas tab: matching.name_gaps).
    pool: the bets in `state` (by id) already loaded, from twin_pool, so that
    many drafts don't each ask the database again."""
    from datetime import timedelta
    from .matching import loose_orientation, name_gaps, side_of, teams_of
    wb = _when(b)
    void = b.get("status") == "void"                   # (Luckia's price of a void bet is 1.00: none is kept)
    if not wb or not (b.get("odds") or void) or not (b.get("event") or b.get("home")):
        return None
    gap = timedelta(hours=48 if names else 3)
    span = (wb - gap).strftime("%Y-%m-%d %H:%M"), (wb + gap).strftime("%Y-%m-%d %H:%M")
    best, best_score = None, None
    rows = (bets_where(user_id, "state=? AND placed_at BETWEEN ? AND ?", (state,) + span) if pool is None else
            [r for r in pool if r.get("state") == state and isinstance(r.get("placed_at"), str)
             and span[0] <= r["placed_at"] <= span[1]])
    for row in rows:
        if row["id"] in exclude or not row.get("odds") or _conflict(b, row, siblings=siblings):
            continue
        if b.get("ticket_id") and row.get("ticket_id"):
            continue                                   # both referenced: find_existing decided
        if (loose_orientation(b, row) != 1) if names else \
                (loose_orientation(b, row) != 0 or not name_gaps(teams_of(b), teams_of(row))):
            continue
        mb, mr = b.get("market_type"), row.get("market_type")
        if _FAMILY.get(mb, mb) != _FAMILY.get(mr, mr) and "OTHER" not in (mb, mr) \
                and not _mislabelled_total(b, row, wb):
            continue
        side = side_of(b)
        if side != side_of(row):
            continue                                   # the side the reader missed, from the selection
        if side in ("over", "under") and _ou_team(b) != _ou_team(row) and not _mislabelled_total(b, row, wb):
            continue                                   # one team's count is not the other's, nor the match's
        if b.get("line") is not None and row.get("line") is not None and abs(b["line"] - row["line"]) > 0.01:
            continue
        if not _void_price(b, row):
            if not b.get("odds"):
                continue
            apart = abs(b["odds"] - row["odds"])
            if apart > 0.05 * max(b["odds"], row["odds"]):
                continue
        else:
            apart = 0
        if not _same_scope(b, row):
            continue                                   # another team's total, half, stat...
        if side == "other" and _jaccard(
                selection_tokens(b.get("selection") or b.get("market_raw")),
                selection_tokens(row.get("selection") or row.get("market_raw"))) < 0.3:
            continue                                   # props: the same player and stat
        wr = _when(row)
        score = abs((wb - wr).total_seconds()) / 3600 + apart * 10 + 100 * _other_book(b, row)
        if best_score is None or score < best_score:
            best, best_score = row, score
    return best


def twin_pool(user_id, bets, state):
    """The bets in `state` that find_unit_twin can pick for any of `bets`
    (placed within 48 hours of one of them), by id."""
    from datetime import timedelta
    times = [t for t in (_when(b) for b in bets) if t]
    if not times:
        return []
    gap = timedelta(hours=48)
    return bets_where(user_id, "state=? AND placed_at BETWEEN ? AND ?",
                      (state, (min(times) - gap).strftime("%Y-%m-%d %H:%M"), (max(times) + gap).strftime("%Y-%m-%d %H:%M")))


def find_split_sibling(user_id, b):
    """A bet of OddsHub's that `b` tops up: the same match, market, side and
    line, placed within 3 hours, at nearly the same odds: a pick placed in two
    bets for the bookmaker's limit (6,70 € and then 2,30 €), or at two casas
    (OddsHub takes one casa per bet: the other one's is the same pick, so
    OddsHub's too, at odds within 10 %). OddsHub tracks it once."""
    from datetime import timedelta
    from .matching import loose_orientation, side_of
    wb = _when(b)
    if not wb or not b.get("odds") or b.get("is_parlay") or not (b.get("event") or b.get("home")):
        return None
    gap = timedelta(hours=3)
    span = (wb - gap).strftime("%Y-%m-%d %H:%M"), (wb + gap).strftime("%Y-%m-%d %H:%M")
    for row in bets_where(user_id, "state IN ('saved', ?) AND (oddshub_claimed=1 OR state=?) AND id<>? "
                          "AND placed_at BETWEEN ? AND ?", (OUTSIDE, OUTSIDE, b["id"]) + span):
        if not row.get("odds"):
            continue
        other = _other_book(b, row)
        mb, mr = b.get("market_type"), row.get("market_type")
        same_kind = mb == mr or (other and (_FAMILY.get(mb, mb) == _FAMILY.get(mr, mr) or "OTHER" in (mb, mr)))
        if not same_kind or loose_orientation(b, row) != 1:
            continue
        side = side_of(b)
        if side != side_of(row) or (side in ("over", "under") and _ou_team(b) != _ou_team(row)):
            continue
        if (b.get("line") is None) != (row.get("line") is None) or \
                (b.get("line") is not None and abs(b["line"] - row["line"]) > 0.01):
            continue
        if abs(b["odds"] - row["odds"]) > (0.10 if other else 0.05) * max(b["odds"], row["odds"]) or not _same_scope(b, row):
            continue
        if side == "other" and _jaccard(selection_tokens(b.get("selection") or b.get("market_raw")),
                                        selection_tokens(row.get("selection") or row.get("market_raw"))) < 0.6:
            continue
        return row
    return None


def _ou_team(o):
    """Whose count an over/under is: 'home' / 'away', or None (the match's).
    A bookmaker names the team ("Liverpool FC Más de 2.5 tarjetas", "EQUIPO 2:
    …"), OddsHub says Home / Away ("Bookings Totals Away")."""
    import re
    from . import picks
    text = " ".join(x for x in (o.get("market_raw"), o.get("selection")) if x)
    text = re.sub(r"\bequipo\s*1\b", " home ", text, flags=re.I)
    text = re.sub(r"\bequipo\s*2\b", " away ", text, flags=re.I)
    return picks._side_in(text, o, {})


def _mislabelled_total(b, row, wb):
    """OddsHub may track a bookmaker's team total as the match's ("Totals over
    4.5" for Betfair's "Equipo local - Más/menos de 4,5"): the same bet when
    everything else fits and the odds are the same (1 %, not the 5 % a price
    may move)."""
    kinds = {b.get("market_type"), row.get("market_type")}
    if "TEAM_TOTAL" not in kinds or not kinds & {"TOTAL", "ASIAN_TOTAL"}:
        return False
    return abs(b["odds"] - row["odds"]) <= 0.01 * max(b["odds"], row["odds"])


def _same_scope(b, row):
    """A team total on the same team; any other market on the same part of
    the match and the same stat (an export's "1st Half Totals" is not a
    bookmaker's full-match total)."""
    from . import picks
    from .matching import teams_of
    tb, tr = (" ".join(x for x in (o.get("market_raw"), o.get("selection")) if x) for o in (b, row))
    if picks._period(tb) != picks._period(tr):
        return False
    fb, fr = picks._family(tb), picks._family(tr)
    stats = picks.OVER_UNDER - {"total"}
    if (fb in stats or fr in stats) and fb != fr:
        return False
    if "TEAM_TOTAL" in (b.get("market_type"), row.get("market_type")):
        sb, sr = picks._side_in(b.get("selection") or "", b, {}), picks._side_in(row.get("selection") or "", row, {})
        if sb and sr and sb != sr:
            return False
    return True


# Kambi brands whose histories read alike: a Speedybet bet pasted without saying so
# is read as Paf's, and OddsHub (which knows) has it as Speedybet's
TWIN_BOOKS = {"paf", "speedybet"}


def _other_book(b, row):
    return bool(b.get("bookmaker") and row.get("bookmaker")) and _book_key(b["bookmaker"]) != _book_key(row["bookmaker"])


def _conflict(b, row, siblings=False):
    """Something that proves two reads are different bets, whatever else
    matches: different references, days apart, opposite picks. siblings:
    Paf and Speedybet may be the same bet (OddsHub's twin of a history)."""
    if b.get("ticket_id") and row.get("ticket_id") and not same_ticket(b["ticket_id"], row["ticket_id"]):
        return True
    if _other_book(b, row) and not (siblings and {_book_key(b["bookmaker"]), _book_key(row["bookmaker"])} <= TWIN_BOOKS):
        return True                                    # placed at different bookmakers
    wb, wr = _when(b), _when(row)
    if wb and wr and abs((wb - wr).total_seconds()) > 48 * 3600:
        return True                                    # same fixture another season / week
    if not b.get("event") and not row.get("event") and b.get("home") and row.get("home") \
            and not _same_team(b["home"], row["home"]):
        return True                                    # typed by hand with one team each: other teams
    tb_, tr_ = set(norm_text(b.get("selection")).split()), set(norm_text(row.get("selection")).split())
    return any((tb_ & p and tr_ & q) or (tb_ & q and tr_ & p) for p, q in OPPOSITES)


def _void_price(b, row):
    """One of them is a void bet as Luckia prints it, at odds 1.00 (what it paid; kept without odds), and the
    other isn't settled otherwise: its odds say nothing about being the same bet."""
    one = lambda x: x.get("status") == "void" and (not x.get("odds") or abs(x["odds"] - 1) < 0.001)
    return bool((one(b) or one(row)) and {b.get("status"), row.get("status")} <= {"void", "pending"})


def _similar(b, row):
    """How sure (0 = not the same bet) that stored `row` is new read `b`.
    Same stake is already given by the caller."""
    if _conflict(b, row) or (b.get("ticket_id") and row.get("ticket_id")):
        return 0.0                                     # both referenced: the ticket step decided
    # odds: equal within reading noise; a history row may have none
    ob, orow = b.get("odds"), row.get("odds")
    if _void_price(b, row):
        ob = orow = None
    if ob and orow and abs(ob - orow) > max(0.02, 0.015 * max(ob, orow)):
        return 0.0
    # the same line and side when both are known
    for f in ("line", "home_handicap"):
        if b.get(f) is not None and row.get(f) is not None and abs(b[f] - row[f]) > 0.01:
            return 0.0
    if b.get("team_side") and row.get("team_side") and b["team_side"] != row["team_side"]:
        return 0.0
    mb, mr = b.get("market_type"), row.get("market_type")
    market_clash = bool(mb and mr and mb != mr and "OTHER" not in (mb, mr))
    wb, wr = _when(b), _when(row)
    sel = _jaccard(selection_tokens(b.get("selection") or b.get("market_raw")),
                   selection_tokens(row.get("selection") or row.get("market_raw")))
    numbers = lambda x: set(re.findall(r"\d+(?:[.,]\d+)?", (x or "").replace(",", ".")))
    nb, nr = numbers(b.get("selection")), numbers(row.get("selection"))
    if nb and nr and nb != nr and not (nb & nr):
        return 0.0                                     # "Más 2.5" vs "Más 3"
    hb, ab = _teams(b)
    hr, ar = _teams(row)
    if hb and ab and hr and ar:
        if not (_same_team(hb, hr) and _same_team(ab, ar)):
            return 0.0
        if market_clash and sel < 0.5:
            return 0.0                                 # another market on the same match
        score = 2.0
    else:
        if sel < 0.6 or not (ob and orow):             # no fixture to compare: wording + odds
            return 0.0
        score = 1.0
    score += sel
    if ob and orow:
        score += 0.5 - abs(ob - orow) * 10
    if wb and wr:
        score += 0.5 - abs((wb - wr).total_seconds()) / (48 * 3600) * 0.5
    if row.get("status") == "pending":
        score += 0.1
    return score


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
        t = c.execute("SELECT name FROM tipsters WHERE id=?", (tipster_id,)).fetchone()
        state = "oddshub" if t and t["name"].lower() == OUTSIDE else "saved"
        c.executemany("UPDATE bets SET state=?, tipster_id=? WHERE id=?",
                      [(state, tipster_id, i) for i in ids])
    touch_tipster(tipster_id)
    return ids


def channel_titles(user_id):
    with conn() as c:
        return [r["title"] for r in c.execute("SELECT title FROM channels WHERE user_id=?", (user_id,)).fetchall()]


def discard(user_id, bet_ids):
    """Deleted bets stay in the table (state 'discarded'): they can be restored."""
    with conn() as c:
        c.executemany("UPDATE bets SET state='discarded', group_id=NULL, discarded_at=? "
                      "WHERE id=? AND user_id=? AND state!='discarded'",
                      [(now_str(), i, user_id) for i in bet_ids])


def discarded(user_id, limit=100):
    """Deleted bets, the latest first (those deleted before the date was kept
    come after, newest id first)."""
    with conn() as c:
        return [_bet(r) for r in c.execute(
            "SELECT * FROM bets WHERE user_id=? AND state='discarded' "
            "ORDER BY (discarded_at IS NULL), discarded_at DESC, id DESC LIMIT ?", (user_id, limit))]


def restore(user_id, bet_id):
    """Back to where it was: saved if it had a tipster, else waiting for one."""
    with conn() as c:
        c.execute("UPDATE bets SET state=CASE WHEN tipster_id IS NULL THEN 'draft' WHEN " + _IS_OUTSIDE +
                  " THEN 'oddshub' ELSE 'saved' END, "
                  "discarded_at=NULL WHERE id=? AND user_id=? AND state='discarded'", (bet_id, user_id))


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


def count_live(user_id):
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM bets WHERE user_id=? AND state NOT IN ('discarded','oddshub')",
                         (user_id,)).fetchone()[0]


def book_rules(user_id):
    with conn() as c:
        return {r["book"]: r["hcap"] for r in c.execute("SELECT book, hcap FROM book_rules WHERE user_id=?", (user_id,))}


def set_book_rule(user_id, book, hcap):
    with conn() as c:
        c.execute("INSERT INTO book_rules (user_id, book, hcap) VALUES (?,?,?) "
                  "ON CONFLICT(user_id, book) DO UPDATE SET hcap=excluded.hcap", (user_id, book, hcap))


def live_before(user_id, cutoff):
    """Ids of the bets (saved or waiting for a tipster) uploaded before
    `cutoff` ("YYYY-MM-DD HH:MM")."""
    with conn() as c:
        return [r["id"] for r in c.execute(
            "SELECT id FROM bets WHERE user_id=? AND state NOT IN ('discarded','oddshub') AND created_at<? ORDER BY id",
            (user_id, cutoff))]


def wipe(user_id):
    """Start from scratch: every bet, merged bet and upload of the user goes.
    Tipsters and view filters stay. Returns how many live bets were deleted."""
    n = count_live(user_id)
    with conn() as c:
        c.execute("DELETE FROM bets WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM groups WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM batches WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM read_refs WHERE user_id=?", (user_id,))
    return n


BUILT_IN_TIPSTERS = ("Betinum", "BetAlert", "Gamester")


def wipe_all(user_id, keep=BUILT_IN_TIPSTERS):
    """Absolutely everything: bets (OddsHub's remembered ones and the bin
    too), merged bets, uploads and picks; every tipster but `keep` (created
    if missing), with their channels and filters. The bookmakers' handicap
    rules stay. Returns (bets deleted, tipsters deleted)."""
    with conn() as c:
        n = c.execute("SELECT COUNT(*) FROM bets WHERE user_id=?", (user_id,)).fetchone()[0]
        c.execute("DELETE FROM bets WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM groups WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM batches WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM read_refs WHERE user_id=?", (user_id,))
        c.execute("DELETE FROM picks WHERE user_id=?", (user_id,))
        low = [k.lower() for k in keep]
        marks = ",".join("?" * len(low)) or "''"
        gone = [r[0] for r in c.execute(
            "SELECT id FROM tipsters WHERE user_id=? AND LOWER(name) NOT IN (%s)" % marks, [user_id] + low)]
        for tid in gone:
            c.execute("DELETE FROM channels WHERE tipster_id=?", (tid,))
            c.execute("DELETE FROM filters WHERE tipster_id=?", (tid,))
            c.execute("DELETE FROM subscriptions WHERE tipster_id=?", (tid,))
            c.execute("DELETE FROM tipsters WHERE id=?", (tid,))
        c.execute("UPDATE tipsters SET archived=0 WHERE user_id=?", (user_id,))
        have = {r[0].lower() for r in c.execute("SELECT name FROM tipsters WHERE user_id=?", (user_id,))}
    for k in keep:
        if k.lower() not in have:
            add_tipster(user_id, k)
    return n, len(gone)


def mark_exported(user_id, bet_ids):
    t = now_str()                  # one stamp: "the last export" is the bets with it
    with conn() as c:
        c.executemany("UPDATE bets SET exported_at=? WHERE id=? AND user_id=?",
                      [(t, i, user_id) for i in bet_ids])


# ── tipsters' picks ─────────────────────────────────────────────────────

PICK_FIELDS = ("tipster_id", "channel", "posted_at", "sport", "home", "away", "event",
               "market", "line", "odds", "text")


def add_pick(user_id, **p):
    cols = [k for k in PICK_FIELDS if p.get(k) is not None]
    with conn() as c:
        return c.execute("INSERT INTO picks (user_id, created_at, %s) VALUES (?, ?, %s)" % (
            ", ".join(cols), ", ".join("?" * len(cols))),
            [user_id, now_str()] + [p[k] for k in cols]).lastrowid


def get_pick(user_id, pick_id):
    with conn() as c:
        r = c.execute("SELECT * FROM picks WHERE id=? AND user_id=?", (pick_id, user_id)).fetchone()
    return dict(r) if r else None


def picks_between(user_id, start, end):
    """Picks posted from `start` to `end` ("YYYY-MM-DD[ HH:MM]"), newest first."""
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM picks WHERE user_id=? AND posted_at>=? AND posted_at<=? "
            "ORDER BY posted_at DESC, id DESC", (user_id, start, end))]


def recent_picks(user_id, limit=50):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM picks WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit))]


def _unlink_picks(c, user_id, where, params):
    """Bets saved with picks about to go lose the link (and the channel it gave)."""
    c.execute("UPDATE bets SET channel=CASE WHEN channel=(SELECT channel FROM picks WHERE picks.id=bets.pick_id) "
              "THEN NULL ELSE channel END, pick_id=NULL WHERE user_id=? AND pick_id IN "
              "(SELECT id FROM picks WHERE user_id=? AND " + where + ")", (user_id, user_id) + tuple(params))


def delete_message_picks(user_id, channel, posted_at):
    """Every pick of one forwarded message (same channel, same time)."""
    with conn() as c:
        _unlink_picks(c, user_id, "channel=? AND posted_at=?", (channel, posted_at))
        return c.execute("DELETE FROM picks WHERE user_id=? AND channel=? AND posted_at=?",
                         (user_id, channel, posted_at)).rowcount


def update_pick(user_id, pick_id, **fields):
    fields = {k: v for k, v in fields.items() if k in PICK_FIELDS}
    if not fields:
        return 0
    with conn() as c:
        return c.execute("UPDATE picks SET %s WHERE id=? AND user_id=?" % ", ".join(k + "=?" for k in fields),
                         list(fields.values()) + [pick_id, user_id]).rowcount


def set_pick_tipster(user_id, pick_id, tipster_id):
    with conn() as c:
        c.execute("UPDATE picks SET tipster_id=? WHERE id=? AND user_id=?", (tipster_id, pick_id, user_id))


def sibling_picks(user_id, pick):
    """The picks saved with this one from the same written message (no
    channel: same text, same moment, same tipster), itself included."""
    with conn() as c:
        return [r[0] for r in c.execute(
            "SELECT id FROM picks WHERE user_id=? AND channel IS NULL AND created_at=? AND text IS ? "
            "AND tipster_id IS ?", (user_id, pick["created_at"], pick["text"], pick["tipster_id"]))]


def delete_pick(user_id, pick_id):
    with conn() as c:
        _unlink_picks(c, user_id, "id=?", (pick_id,))
        return c.execute("DELETE FROM picks WHERE id=? AND user_id=?", (pick_id, user_id)).rowcount


def channel_tipster(user_id, title):
    with conn() as c:
        r = c.execute("SELECT tipster_id FROM channels WHERE user_id=? AND title=?", (user_id, title)).fetchone()
    return r["tipster_id"] if r else None


def set_channel_tipster(user_id, title, tipster_id):
    """The channel is that tipster's from now on, and so are its picks so far."""
    with conn() as c:
        c.execute("INSERT INTO channels (user_id, title, tipster_id) VALUES (?,?,?) "
                  "ON CONFLICT (user_id, title) DO UPDATE SET tipster_id=excluded.tipster_id",
                  (user_id, title, tipster_id))
        c.execute("UPDATE picks SET tipster_id=? WHERE user_id=? AND channel=?", (tipster_id, user_id, title))


def reading_start(chat_id, message_id):
    with conn() as c:
        c.execute("INSERT OR REPLACE INTO readings VALUES (?,?,datetime('now'))", (chat_id, message_id))


def reading_end(chat_id, message_id):
    with conn() as c:
        c.execute("DELETE FROM readings WHERE chat_id=? AND message_id=?", (chat_id, message_id))


def readings_cut():
    """Reads a restart interrupted (every push redeploys): [(chat_id, message_id)],
    forgotten once returned."""
    with conn() as c:
        rows = [(r["chat_id"], r["message_id"]) for r in c.execute("SELECT chat_id, message_id FROM readings")]
        c.execute("DELETE FROM readings")
    return rows


def recent_saves(user_id, limit=6):
    """The latest saves still undoable (not exported): [{batch_id, tipster_id,
    n, first, last}], newest first. A save is the bets of one batch given one
    tipster."""
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT batch_id, tipster_id, COUNT(*) AS n, MIN(placed_at) AS first, MAX(placed_at) AS last "
            "FROM bets WHERE user_id=? AND state IN ('saved', ?) AND exported_at IS NULL AND batch_id IS NOT NULL "
            "GROUP BY batch_id, tipster_id ORDER BY batch_id DESC, MAX(id) DESC LIMIT ?",
            (user_id, OUTSIDE, limit)).fetchall()]


def unsave_rows(user_id, batch_id, tipster_id):
    """Bets of that save that can go back to drafts (not exported yet)."""
    return bets_where(user_id, "batch_id=? AND tipster_id IS ? AND state IN ('saved', ?) AND exported_at IS NULL",
                      (batch_id, tipster_id, OUTSIDE))
