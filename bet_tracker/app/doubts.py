"""Bets waiting for a tipster that would be an OddsHub bet or a pick's if two
team names were the same club ('Spar Uni Girona (F)' / 'Uni Girona Cb').

The AI is asked first (it searches the web): what it is sure of is
remembered (db.team_names) and the bet is saved on its own; what it isn't
sure of waits for you in the web's Dudas tab, where your answer is
remembered too."""
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from . import db, extract, picks
from .config import now_local
from .matching import KNOWN_NAMES, loose_same_team, name_pair, teams_of

log = logging.getLogger(__name__)

@asynccontextmanager
async def _nothing():
    yield


ASK_AGAIN = timedelta(days=1)   # an "unsure" answer is asked again after a day
MAX_ASK = 12                    # pairs of names per AI call


def _names(x, kind):
    return teams_of(x) if kind == "oddshub" else (x.get("home"), x.get("away"))


def pairs(b, other, kind):
    """The pairs of names that keep a bet and its candidate apart, the bet's
    first: [(x, y)]; [] when nothing does; None when a pair is known to be
    two different teams. A pick may list the teams the other way round."""
    bh, ba = teams_of(b)
    oh, oa = _names(other, kind)
    best = None
    ways = ((bh, oh, ba, oa),) if kind == "oddshub" else ((bh, oh, ba, oa), (bh, oa, ba, oh))
    for x1, y1, x2, y2 in ways:
        left, bad = [], False
        for x, y in ((x1, y1), (x2, y2)):
            if not x or not y or loose_same_team(x, y):
                continue
            if KNOWN_NAMES.get(name_pair(x, y)) is False:
                bad = True
                break
            left.append((x, y))
        if bad:
            continue
        if best is None or len(left) < len(best):
            best = left
    return best


def find(user_id, sugg=None):
    """[{kind: 'oddshub' | 'pick', bet, other, pairs}]: each bet waiting for a
    tipster with a candidate only its team names keep apart. `sugg`: the
    picks' suggestions for the drafts, when the caller has them already
    (each bet's is its own: the same for any set of bets)."""
    no = db.doubt_noes(user_id)
    drafts = [d for d in db.bets_where(user_id, "state='draft'", order="id") if not d.get("is_parlay")]
    out, used, taken = [], set(), set()
    pool = db.twin_pool(user_id, drafts, db.OUTSIDE)    # one query for all of them
    for d in drafts:
        if db.find_unit_twin(user_id, d, db.OUTSIDE, pool=pool):
            continue                                   # the 'Revisar con OddsHub' button saves it
        t = db.find_unit_twin(user_id, d, db.OUTSIDE, exclude=used, names=False, pool=pool)
        if not t or (d["id"], "oddshub", t["id"]) in no:
            continue
        pr = pairs(d, t, "oddshub")
        if pr:
            out.append({"kind": "oddshub", "bet": d, "other": t, "pairs": pr})
            used.add(t["id"])
            taken.add(d["id"])
    rest = [d for d in drafts if d["id"] not in taken]
    if sugg is None:
        sugg = picks.suggestions(user_id, rest)
    rest = [d for d in rest if d["id"] not in sugg]
    times = [t for t in (picks.bet_time(d)[0] for d in rest) if t]
    if not times:
        return out
    pool = db.picks_between(user_id, (min(times) - picks.LATE - timedelta(days=1)).strftime("%Y-%m-%d"),
                            (max(times) + picks.LIST_BEFORE + timedelta(days=1)).strftime("%Y-%m-%d 23:59"))
    for d in rest:
        for p in picks.name_doubts(d, pool):
            if (d["id"], "pick", p["id"]) in no:
                continue
            pr = pairs(d, p, "pick")
            if pr:
                out.append({"kind": "pick", "bet": d, "other": p, "pairs": pr})
    return out


def _query(f, x, y):
    b, o = f["bet"], f["other"]
    om = o.get("event") or " vs ".join(t for t in (o.get("home"), o.get("away")) if t)
    return {"a": x, "b": y, "sport": b.get("sport") or o.get("sport"),
            "competition": b.get("competition") or o.get("competition"),
            "date": (b.get("placed_at") or b.get("kickoff") or "")[:10],
            "match_a": b.get("event") or " vs ".join(t for t in teams_of(b) if t), "match_b": om}


def to_ask(found):
    """The pairs of names not settled, nor asked in the last day."""
    asked, out = set(), []
    limit = (now_local() - ASK_AGAIN).strftime("%Y-%m-%d %H:%M")
    for f in found:
        for x, y in f["pairs"]:
            k = name_pair(x, y)
            if k in asked:
                continue
            asked.add(k)
            row = db.team_name(x, y)
            if row and (row["same"] is not None or row["created"] >= limit):
                continue
            out.append(_query(f, x, y))
    return out


def resolve(user_id, f):
    """Save the bet as what it was waiting for. Returns the ids saved."""
    from . import service
    b = db.get_bet(user_id, f["bet"]["id"])
    if not b or b["state"] != "draft":
        return []
    if f["kind"] == "oddshub":
        return service.claim_oddshub(user_id, b["id"], f["other"]["id"])
    return service.link_to_pick(user_id, f["other"]["id"], b["id"])


def apply(user_id, found):
    """The doubts nothing keeps apart any more (names now settled): saved."""
    done = []
    for f in found:
        if pairs(f["bet"], f["other"], f["kind"]) == [] and not any(f["bet"]["id"] in d for d in done):
            ids = resolve(user_id, f)
            if ids:
                done.append(ids)
    return [i for ids in done for i in ids]


async def ask(found):
    """Ask the AI about the pairs of names in doubt and remember what it
    says. Returns (pairs asked, error or None). No undo lock held: it waits
    on the web."""
    qs = to_ask(found)[:MAX_ASK]
    if not qs:
        return 0, None
    try:
        answers = await extract.same_teams(qs)
    except extract.ExtractError as e:
        log.warning("same_teams: %s", e)
        return 0, str(e)
    for i, q in enumerate(qs):
        same, why = answers.get(i, (None, ""))
        db.set_team_name(q["a"], q["b"], same, "ai", why or "La IA no supo decirlo.")
    return len(qs), None


async def check(user_id, saving=None):
    """ask, then save the bets the answers settle (inside `saving`, an async
    context such as an undo action); then the near misses the rules can't
    tell (judge). Returns {asked, saved, left, error, judged, joined}."""
    found = find(user_id)
    asked, error = await ask(found)
    async with _ctx(saving):
        saved = apply(user_id, found)
        picks.stamp(user_id, saved)
    judged, joined, err2, said = await judge(user_id, saving)
    return {"asked": asked, "saved": saved, "left": len(find(user_id)), "error": error or err2,
            "judged": judged, "joined": joined, "joined_lines": said}


# ── near misses: the same bet as the rules almost found it (a sign read the
#    other way round, a line a point away, a name a little different): the
#    AI looks at both slips. Yes: saved as that (flagged); no: not asked again.

def _ctx(saving):
    """`saving`: a function giving a fresh context (an undo action) each time, or one context."""
    return saving() if callable(saving) else (saving or _nothing())


JUDGED = "ai_judged"            # setting: {"oddshub:bet:other": 1 / 0 / null}
MAX_JUDGE = 15                  # pairs per AI call
NEAR_HOURS = 3
NEAR_ODDS = 0.06


def _judged(user_id):
    import json
    try:
        return json.loads(db.setting(user_id, JUDGED) or "{}")
    except ValueError:
        return {}


def _remember(user_id, verdicts):
    import json
    seen = _judged(user_id)
    seen.update(verdicts)
    if len(seen) > 3000:
        seen = dict(list(seen.items())[-3000:])
    db.set_setting(user_id, JUDGED, json.dumps(seen))


def _bet_text(b):
    parts = [b.get("bookmaker"), b.get("event") or " vs ".join(t for t in teams_of(b) if t),
             b.get("market_raw"), b.get("selection")]
    if b.get("line") is not None:
        parts.append("línea %g" % b["line"])
    if b.get("odds"):
        parts.append("@ %g" % b["odds"])
    parts.append(b.get("placed_at"))
    return " · ".join(str(x) for x in parts if x)


def _pick_text(p):
    parts = [p.get("channel"), p.get("event") or " vs ".join(t for t in (p.get("home"), p.get("away")) if t),
             p.get("market")]
    if p.get("line") is not None:
        parts.append("línea %g" % p["line"])
    if p.get("odds"):
        parts.append("@ %g" % p["odds"])
    parts.append(p.get("posted_at"))
    text = " ".join((p.get("text") or "").split())[:300]
    return " · ".join(str(x) for x in parts if x) + (" · mensaje: «%s»" % text if text else "")


def _close_names(b, o):
    from .matching import _shares_word_free
    bt, ot = [t for t in teams_of(b) if t], [t for t in teams_of(o) if t]
    return any(loose_same_team(x, y) or _shares_word_free(x, y) for x in bt for y in ot)


def near(user_id, sugg=None):
    """[{kind, bet, other}]: bets waiting for a tipster with a candidate the
    rules found close but turned down, not judged before."""
    from datetime import datetime
    seen, no = _judged(user_id), db.doubt_noes(user_id)
    drafts = [d for d in db.bets_where(user_id, "state='draft'", order="id") if not d.get("is_parlay") and d.get("odds")]
    out, used = [], set()
    pool = db.twin_pool(user_id, drafts, db.OUTSIDE)
    when = lambda x: datetime.strptime(x[:16], "%Y-%m-%d %H:%M") if x and len(x) >= 16 else None
    rest = []
    for d in drafts:
        if db.find_unit_twin(user_id, d, db.OUTSIDE, pool=pool) or \
                db.find_unit_twin(user_id, d, db.OUTSIDE, names=False, pool=pool) or db.find_split_sibling(user_id, d):
            continue                                   # the rules (or the names' doubt) have it
        wd, best = when(d.get("placed_at")), None
        for o in pool:
            if o["id"] in used or not o.get("odds") or not wd or not when(o.get("placed_at")):
                continue
            if abs((when(o["placed_at"]) - wd).total_seconds()) > NEAR_HOURS * 3600:
                continue
            if abs(o["odds"] - d["odds"]) > NEAR_ODDS * max(o["odds"], d["odds"]):
                continue
            if d.get("bookmaker") and o.get("bookmaker") and db._book_key(d["bookmaker"]) != db._book_key(o["bookmaker"]) \
                    and {db._book_key(d["bookmaker"]), db._book_key(o["bookmaker"])} - db.TWIN_BOOKS:
                continue
            if not _close_names(d, o):
                continue
            best = o
            break
        key = best and "oddshub:%d:%d" % (d["id"], best["id"])
        if best and key not in seen and (d["id"], "oddshub", best["id"]) not in no:
            out.append({"kind": "oddshub", "bet": d, "other": best, "key": key})
            used.add(best["id"])
        elif not best:
            rest.append(d)
    if sugg is None:
        sugg = picks.suggestions(user_id, rest)
    for d in rest:
        s = sugg.get(d["id"])
        if not s or not s.get("other_market") or not s.get("pick_id"):
            continue
        key = "pick:%d:%d" % (d["id"], s["pick_id"])
        p = db.get_pick(user_id, s["pick_id"])
        if p and key not in seen and (d["id"], "pick", p["id"]) not in no:
            out.append({"kind": "pick", "bet": d, "other": p, "key": key})
    return out


def _short(b):
    """«AEK vs Olympiacos · Local +14.5 @1.85 · Bet365 · 12:20» (what the AI joined, for you to check)."""
    ev = b.get("event") or " vs ".join(t for t in teams_of(b) if t)
    when = (b.get("placed_at") or "")[11:16]
    return " · ".join(str(x) for x in (ev, b.get("selection") or b.get("market_raw"),
                                        "@%g" % b["odds"] if b.get("odds") else None, b.get("bookmaker"), when) if x)


def _joined_line(f, why):
    if f["kind"] == "oddshub":
        o = f["other"]
        other = "tu apuesta de OddsHub (%s)" % " ".join(
            str(x) for x in (o.get("selection"), "@%g" % o["odds"] if o.get("odds") else None) if x)
    else:
        p = f["other"]
        other = "el pick de %s (%s)" % (p.get("channel") or "tipster", (p.get("posted_at") or "")[:16])
    return "#%d %s → con %s%s" % (f["bet"]["id"], _short(f["bet"]), other, (": " + why) if why else "")


async def judge(user_id, saving=None):
    """The AI on the near misses. Returns (asked, ids saved, error, a line per bet joined)."""
    found = near(user_id)[:MAX_JUDGE]
    if not found:
        return 0, [], None, []
    qs = [{"a": _bet_text(f["bet"]), "who": "OddsHub" if f["kind"] == "oddshub" else "pick",
           "b": _bet_text(f["other"]) if f["kind"] == "oddshub" else _pick_text(f["other"])} for f in found]
    try:
        answers = await extract.same_bets(qs)
    except extract.ExtractError as e:
        log.warning("same_bets: %s", e)
        return 0, [], str(e), []
    verdicts, joined, said = {}, [], []
    async with _ctx(saving):
        for i, f in enumerate(found):
            same, why = answers.get(i, (None, ""))
            verdicts[f["key"]] = same
            if same == 0:
                db.add_doubt_no(user_id, f["bet"]["id"], f["kind"], f["other"]["id"])
            elif same == 1:
                ids = resolve(user_id, f)
                for bid in ids:
                    b = db.get_bet(user_id, bid)
                    note = "unida por la IA: " + (why or "es la misma apuesta")
                    db.update_bet(user_id, bid, review_reasons="; ".join(x for x in ((b or {}).get("review_reasons"), note) if x))
                joined += ids
                if ids:
                    said.append(_joined_line(f, why))
        picks.stamp(user_id, joined)
        if joined:
            from . import undo
            undo.label("La IA ha unido %s que las reglas no veían (%s)" % (
                "1 apuesta" if len(joined) == 1 else "%d apuestas" % len(joined), ", ".join("#%d" % i for i in joined)))
    _remember(user_id, verdicts)
    return len(found), joined, None, said


def answer(user_id, bet_id, kind, other_id, same):
    """Your answer in the Dudas tab. Yes: its names are the same teams
    (remembered) and the bet is saved; no: this bet is not that one."""
    for f in find(user_id):
        if f["bet"]["id"] == bet_id and f["kind"] == kind and f["other"]["id"] == other_id:
            if not same:
                db.add_doubt_no(user_id, bet_id, kind, other_id)
                return []
            for x, y in f["pairs"]:
                db.set_team_name(x, y, 1, "user", "Lo dijiste tú")
            return resolve(user_id, f)
    return None


def view(user_id):
    """The Dudas tab: each doubt with what the AI found about its names."""
    out = []
    for f in find(user_id):
        b, o = f["bet"], f["other"]
        names = []
        for x, y in f["pairs"]:
            row = db.team_name(x, y) or {}
            names.append({"a": x, "b": y, "why": row.get("why"), "asked": bool(row)})
        if f["kind"] == "oddshub":
            other = {"id": o["id"], "event": o.get("event"), "selection": o.get("selection") or o.get("market_raw"),
                     "odds": o.get("odds"), "when": o.get("placed_at"), "who": "OddsHub", "stake": o.get("stake")}
        else:
            who = (db.tipster(o["tipster_id"], user_id) or {}).get("name") if o.get("tipster_id") else None
            other = {"id": o["id"], "event": o.get("event") or " vs ".join(t for t in (o.get("home"), o.get("away")) if t),
                     "selection": o.get("market"), "odds": o.get("odds"), "when": o.get("posted_at"),
                     "who": who, "channel": o.get("channel")}
        out.append({"kind": f["kind"], "names": names, "other": other,
                    "bet": {"id": b["id"], "event": b.get("event"), "selection": b.get("selection") or b.get("market_raw"),
                            "odds": b.get("odds"), "stake": b.get("stake"), "when": b.get("placed_at"),
                            "bookmaker": b.get("bookmaker"), "sport": b.get("sport")}})
    return out
