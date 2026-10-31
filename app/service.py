"""Use-cases shared by the Telegram bot and (later) the web panel."""

from collections import OrderedDict
from datetime import datetime, timedelta
from itertools import combinations

from . import db
from .betlogic import clean_extracted, dedup_key, norm_text, realized_profit
from .config import now_local
from .equivalence import axis_of, fit, fit_label
from .export_betanalytix import bet_month, bet_row, build_csv, group_row, safe_filename
from .extract import extract

GROUP_WINDOW_MIN = 30


async def ingest(user_id, images=(), text="", source="telegram", note=""):
    """Read bets, drop duplicates, update bets that were pending and now come
    back settled, and store the rest as drafts of a new batch (they become
    'saved' once a tipster is chosen)."""
    raw, failed = await extract(images=images, text=text, note=note)
    batch_id = db.new_batch(user_id, source)
    new_ids, updated, dups = [], [], 0
    cleaned = fill_missing_events([(r.get("_src"), clean_extracted(r, now=now_local())) for r in raw])
    matched = set()
    for b in cleaned:
        old = db.find_existing(user_id, b, exclude=matched)
        if old:
            matched.add(old["id"])
            if b["status"] != "pending" and b["status"] != old["status"]:
                db.settle(user_id, old["id"], b["status"], b["payout"])
                updated.append((old["id"], old["status"], b["status"]))
            else:
                dups += 1
            continue
        new_ids.append(db.insert_bet(user_id, batch_id, b))
    return {"batch_id": batch_id, "new": new_ids, "updated": updated,
            "dups": dups, "failed": failed}


def fill_missing_events(items):
    """[(source, bet)] -> [bet]. A bet whose match was hidden on the slip
    (Betfair collapses it) takes the match of the other bets from the same
    screenshot when they all share one match, or else from the whole upload
    when that has a single match. It stays flagged so the user checks it."""
    def only_event(bets):
        events = {norm_text(b["event"]): b for b in bets if b["event"]}
        return next(iter(events.values())) if len(events) == 1 else None

    everything = [b for _, b in items]
    out = []
    for src, b in items:
        if not b["event"]:
            donor = only_event([o for s, o in items if s == src]) or only_event(everything)
            if donor:
                for k in ("event", "home", "away", "competition", "kickoff", "sport"):
                    if not b.get(k) or k == "sport":
                        b[k] = donor.get(k) or b.get(k)
                reasons = [r for r in b["review_reasons"].split("; ") if r and r != "partido no visible"]
                reasons.append("partido deducido de otra apuesta de la captura")
                b["review_reasons"] = "; ".join(reasons)
                b["needs_review"] = 1
                b["dedup_key"] = dedup_key(b)
        out.append(b)
    return out


def _dt(b):
    for v in (b.get("placed_at"), b.get("created_at")):
        try:
            return datetime.strptime((v or "")[:16], "%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return None


def _groupable(b):
    return (b["state"] == "saved" and not b.get("group_id") and not b.get("is_freebet")
            and not b.get("is_parlay") and b.get("odds") and b.get("stake")
            and axis_of(b) is not None)


def suggest_groups(user_id, bet_ids):
    """Exact synthetic lines formed by the just-saved bets together with the
    user's other ungrouped bets on the same match, same tipster, placed within
    GROUP_WINDOW_MIN minutes. Returns [(fit, [legs])], largest sets first."""
    fresh = [b for b in (db.get_bet(user_id, i) for i in bet_ids) if b and _groupable(b)]
    out, used = [], set()
    for anchor in fresh:
        if anchor["id"] in used:
            continue
        ev = norm_text(anchor["event"])
        t0 = _dt(anchor)
        pool = [b for b in db.bets_where(
                    user_id, "state='saved' AND group_id IS NULL AND tipster_id IS ?",
                    (anchor["tipster_id"],))
                if _groupable(b) and norm_text(b["event"]) == ev
                and axis_of(b) == axis_of(anchor) and b["id"] not in used
                and (t0 is None or _dt(b) is None
                     or abs(_dt(b) - t0) <= timedelta(minutes=GROUP_WINDOW_MIN))]
        if len(pool) < 2:
            continue
        found = None
        for size in range(len(pool), 1, -1):
            for combo in combinations(pool, size):
                if anchor["id"] not in [b["id"] for b in combo]:
                    continue
                f = fit(list(combo))
                if f:
                    found = (f, list(combo))
                    break
            if found:
                break
        if found:
            used.update(b["id"] for b in found[1])
            out.append(found)
    return out


def make_group(user_id, bet_ids, allow_approx=True):
    """Join bets into one synthetic bet. Returns (group_id, fit, label) or
    raises ValueError with a message for the user."""
    legs = [db.get_bet(user_id, i) for i in bet_ids]
    if any(l is None for l in legs):
        raise ValueError("Alguna apuesta no existe.")
    if len(legs) < 2:
        raise ValueError("Hacen falta al menos 2 apuestas.")
    if any(l["state"] != "saved" for l in legs):
        raise ValueError("Primero asigna un tipster a todas las apuestas.")
    if any(l.get("group_id") for l in legs):
        raise ValueError("Alguna ya está en un grupo (usa /separar).")
    if len({l["tipster_id"] for l in legs}) != 1:
        raise ValueError("Las apuestas son de tipsters distintos.")
    if len({norm_text(l["event"]) for l in legs}) != 1:
        raise ValueError("Las apuestas no son del mismo partido.")
    if any(l.get("is_freebet") or l.get("is_parlay") for l in legs):
        raise ValueError("No se pueden unir freebets ni combinadas.")
    if any(axis_of(l) is None for l in legs):
        raise ValueError("Solo se pueden unir 1X2, hándicaps (europeo/asiático), DNB, "
                         "doble oportunidad o más/menos de goles.")
    f = fit(legs, allow_approx=allow_approx)
    if not f:
        raise ValueError("Estas apuestas no equivalen a ninguna línea asiática.")
    first = legs[0]
    label = fit_label(f, first.get("home") or "Local", first.get("away") or "Visitante")
    gid = db.create_group(user_id, label, f, bet_ids)
    return gid, f, label


def group_status(legs):
    """'pending' until every leg is settled, else the realized profit."""
    if any(l["status"] == "pending" for l in legs):
        return None
    return sum(realized_profit(l) for l in legs)


def build_exports(user_id, mode="new", month=None):
    """CSV files for Bet-Analytix, one per tipster and month.
    mode: 'new' (settled, not yet exported) | 'all' | 'month' (needs month
    'YYYY-MM'). Returns [(filename, bytes, n_rows, bet_ids)] and the number of
    bets left out because they (or part of their group) are still pending."""
    bets = db.bets_where(user_id, "state='saved'")
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    for b in bets:
        if b["tipster_id"] not in tips:
            t = db.tipster(b["tipster_id"])
            tips[b["tipster_id"]] = t["name"] if t else "Sin tipster"

    items, pending = [], 0       # (tipster, month, sort_key, row, bet_ids)
    by_group = OrderedDict()
    for b in bets:
        if b.get("group_id"):
            by_group.setdefault(b["group_id"], []).append(b)
            continue
        if b["status"] == "pending":
            pending += 1
            continue
        items.append((b, None, [b]))
    for gid, legs in by_group.items():
        if group_status(legs) is None:
            pending += len(legs)
            continue
        items.append((None, db.get_group(user_id, gid), legs))

    files = OrderedDict()
    for single, group, legs in items:
        ref = single or min(legs, key=lambda l: l.get("placed_at") or l["created_at"])
        m = bet_month(ref.get("placed_at"), ref.get("kickoff"), ref["created_at"])
        if mode == "new" and all(l.get("exported_at") for l in legs):
            continue
        if mode == "month" and m != month:
            continue
        tname = tips.get(ref["tipster_id"], "Sin tipster")
        row = bet_row(single) if single else group_row(group, legs)
        key = (tname, m)
        files.setdefault(key, []).append(
            ((ref.get("placed_at") or ref["created_at"]), row, [l["id"] for l in legs]))

    out = []
    for (tname, m), entries in sorted(files.items()):
        entries.sort(key=lambda e: e[0])
        name = "betanalytix_%s_%s.csv" % (safe_filename(tname), m or "sin_fecha")
        ids = [i for e in entries for i in e[2]]
        out.append((name, build_csv([e[1] for e in entries]), len(entries), ids))
    return out, pending
