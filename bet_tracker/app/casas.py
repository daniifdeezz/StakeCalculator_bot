"""One page per casa: what was won or lost there (today, this week, this
month, in total), the money put in and taken out, and the real profit.

Bets: the saved ones (each line of a merged bet at its own casa) plus
OddsHub's, in euros (its export × the value of the unit), as in Estadísticas.

Money: deposits and withdrawals pasted from the casa's transaction history
(read by the AI) or typed one by one, and the balance the casa shows now.
Real profit = withdrawn + balance + stake still in play − deposited."""

import json
import re
from datetime import timedelta

import httpx

from . import db, stats
from .books_fresh import CLOSED, book_name
from .config import now_local, now_str

KINDS = ("deposit", "withdrawal")


def key(name):
    return (book_name(name) or "").lower()


# ── money in and out ────────────────────────────────────────────────────

def moves(user_id, book=None):
    with db.conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM cash_moves WHERE user_id=? ORDER BY at DESC, id DESC", (user_id,))]
    return [m for m in rows if book is None or key(m["book"]) == key(book)]


def _when(text):
    """'2026-12-14 21:30' / '2026-12-14' / '14/12/2026 21:30' -> canonical, else None."""
    t = " ".join(str(text or "").split())
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2}))?", t)
    if m:
        y, mo, d, h, mi = m.groups()
    else:
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:,?\s+(\d{1,2}):(\d{2}))?", t)
        if not m:
            return None
        d, mo, y, h, mi = m.groups()
        y = ("20" + y) if len(y) == 2 else y
    try:
        y, mo, d = int(y), int(mo), int(d)
        if not (1 <= mo <= 12 and 1 <= d <= 31 and 2000 <= y <= 2100):
            return None
        out = "%04d-%02d-%02d" % (y, mo, d)
        if h is not None and int(h) < 24:
            out += " %02d:%s" % (int(h), mi)
        return out
    except ValueError:
        return None


def _clean_method(m):
    # never a card or account number: only the word ("Visa", "Bizum")
    return re.sub(r"[\d*•xX]{4,}", "", str(m or "")).strip(" -·:")[:30] or None


def add_moves(user_id, book, items):
    """Save deposits / withdrawals [{kind, amount, date, ref?, method?,
    pending?, note?}] of one casa, skipping the ones already there (same
    reference, or same kind, amount and moment). -> (added, repeated, bad)."""
    name = book_name(book)
    if not name:
        raise ValueError("casa")
    have = moves(user_id, name)
    refs = {m["ref"]: m for m in have if m.get("ref")}
    seen = {(m["kind"], round(m["amount"], 2), m["at"]) for m in have}
    added, dup, bad = [], 0, 0
    with db.conn() as c:
        for it in items:
            kind = it.get("kind")
            try:
                amount = round(abs(float(str(it.get("amount")).replace(",", "."))), 2)
            except (TypeError, ValueError):
                amount = 0
            at = _when(it.get("date"))
            if kind not in KINDS or not amount or not at:
                bad += 1
                continue
            ref = str(it.get("ref") or "").strip()[:60] or None
            pending = 1 if it.get("pending") and kind == "withdrawal" else 0
            old = refs.get(ref) if ref else None
            if old or (kind, amount, at) in seen:
                if old and old["pending"] and not pending:       # paid out since
                    c.execute("UPDATE cash_moves SET pending=0 WHERE id=? AND user_id=?", (old["id"], user_id))
                dup += 1
                continue
            cur = c.execute(
                "INSERT INTO cash_moves (user_id, book, kind, amount, at, ref, method, note, pending, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (user_id, name, kind, amount, at, ref, _clean_method(it.get("method")),
                 (str(it.get("note") or "").strip()[:120] or None), pending, now_str()))
            seen.add((kind, amount, at))
            if ref:
                refs[ref] = {"id": cur.lastrowid, "pending": pending}
            added.append(cur.lastrowid)
    return added, dup, bad


def delete_move(user_id, move_id):
    with db.conn() as c:
        return c.execute("DELETE FROM cash_moves WHERE id=? AND user_id=?", (move_id, user_id)).rowcount


def balance(user_id, book):
    try:
        return json.loads(db.setting(user_id, "casa_balance:" + key(book)) or "null")
    except ValueError:
        return None


def set_balance(user_id, book, amount):
    k = key(book)
    if not k:
        raise ValueError("casa")
    db.set_setting(user_id, "casa_balance:" + k, None if amount is None else json.dumps(
        {"amount": round(float(amount), 2), "at": now_str()}))


MOVES_PROMPT = """You read the transaction history of a betting account (text pasted \
from the bookmaker's «Historial de transacciones», «Movimientos», «Depósitos y retiradas»...) \
and list the money put in and taken out.

- kind: "deposit" (Depósito, Ingreso, Recarga, Deposit) or "withdrawal" (Retirada de fondos, \
Retiro, Cobro a cuenta / tarjeta / banco, Withdrawal, Transferencia saliente).
- NOT money moves, leave them out: bets, bet winnings and returns, cash-outs ("Apuesta \
retirada", "Cash Out", "Cobro anticipado" of a bet are bets, not withdrawals), bonuses, \
freebets, casino, promotions, adjustments, balance lines.
- Leave out rejected, cancelled, failed or reversed ones (Rechazada, Cancelada, Fallida, \
Anulada, Revertida, Devuelta). A withdrawal still being processed (Pendiente, En proceso, \
Solicitada) counts, with pending true.
- amount: the euros moved, a positive number ("1.250,00 €" -> 1250).
- date: "YYYY-MM-DD HH:MM" (or "YYYY-MM-DD" with no time). Spanish dates are day first: \
"03/12/2026" is 3 December. Today is {today}; a date without year is the latest one not \
in the future.
- ref: the operation's id or reference if shown, else "".
- method: the payment method word only (Visa, Mastercard, Bizum, PayPal, Transferencia, \
Trustly...), else "". Never card, account or IBAN numbers."""

MOVES_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["moves"],
    "properties": {"moves": {"type": "array", "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "amount", "date", "ref", "method", "pending"],
        "properties": {
            "kind": {"type": "string", "enum": list(KINDS)},
            "amount": {"type": "number"},
            "date": {"type": "string"},
            "ref": {"type": "string"},
            "method": {"type": "string"},
            "pending": {"type": "boolean"},
        }}}},
}


async def read_moves(text):
    """The deposits and withdrawals in a pasted history (the AI reads it)."""
    from .extract import _call
    prompt = MOVES_PROMPT.replace("{today}", now_local().strftime("%Y-%m-%d"))
    async with httpx.AsyncClient() as client:
        return await _call(client, [{"type": "text", "text": text[:60000]}], max_tokens=8000,
                           system=prompt, schema=MOVES_SCHEMA, key="moves")


# ── the numbers ─────────────────────────────────────────────────────────

def _bets(user_id):
    """(settled, pending, oddshub info): one entry per casa share, in euros,
    each with "casa" (its shown name)."""
    settled, pending = stats.units(user_id)
    oh_s, oh_p, info = stats.oddshub_as_tipster(user_id)
    for u in oh_s + oh_p:
        u["oddshub"] = True
    flat = lambda us: [dict(p, oddshub=u.get("oddshub", False), status=p.get("status") or u.get("status"))
                       for u in us for p in (u.get("parts") or [u])]
    s, p = flat(settled + oh_s), flat(pending + oh_p)
    for u in s + p:
        u["casa"] = book_name(u.get("book")) or ""
    s.sort(key=lambda u: u["date"])
    return s, p, info


def _short(us):
    x = stats.summarize(us)
    return {k: x[k] for k in ("n", "wins", "losses", "staked", "profit", "yield")}


def _windows(us, now):
    today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    monday = (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")
    since = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    return {"today": _short([u for u in us if u["date"].startswith(today)]),
            "week": _short([u for u in us if u["date"] >= monday]),
            "month": _short([u for u in us if u["date"].startswith(month)]),
            "last30": _short([u for u in us if u["date"] >= since])}


def _money(user_id, name, ms, profit, at_risk):
    dep = round(sum(m["amount"] for m in ms if m["kind"] == "deposit"), 2)
    wd = round(sum(m["amount"] for m in ms if m["kind"] == "withdrawal"), 2)
    bal = balance(user_id, name)
    real = round(wd + bal["amount"] + at_risk - dep, 2) if bal and ms else None
    return {"deposits": dep, "withdrawals": wd, "net": round(wd - dep, 2),
            "n_deposits": sum(1 for m in ms if m["kind"] == "deposit"),
            "n_withdrawals": sum(1 for m in ms if m["kind"] == "withdrawal"),
            "pending_out": round(sum(m["amount"] for m in ms if m["kind"] == "withdrawal" and m["pending"]), 2),
            "balance": bal["amount"] if bal else None, "balance_at": bal["at"] if bal else None,
            "in_play": round(at_risk, 2), "real": real,
            "gap": round(real - profit, 2) if real is not None else None,
            "since": min((m["at"] for m in ms), default=None)}


def overview(user_id):
    """Every casa with bets or money moves: its card in the Casas tab."""
    s, p, info = _bets(user_id)
    ms = moves(user_id)
    now = now_local()
    names = {}
    for x in [u["casa"] for u in s + p] + [book_name(m["book"]) for m in ms]:
        if x:
            names.setdefault(x.lower(), x)
    out = []
    for k, name in names.items():
        us = [u for u in s if u["casa"].lower() == k]
        pend = [u for u in p if u["casa"].lower() == k]
        tot = stats.summarize(us)
        at_risk = sum(u["stake"] for u in pend)
        out.append(dict(name=name, closed=k in CLOSED, total=_short(us), **_windows(us, now),
                        pending=len(pend), at_risk=round(at_risk, 2),
                        curve=stats.curve(us), last_bet=us[-1]["date"] if us else None,
                        money=_money(user_id, name, [m for m in ms if key(m["book"]) == k], tot["profit"], at_risk)))
    out.sort(key=lambda c: (c["closed"], -(c["total"]["n"] + c["pending"]), c["name"].lower()))
    return {"casas": out, "oddshub": info}


def detail(user_id, book):
    name = book_name(book)
    if not name:
        return None
    k = name.lower()
    s, p, info = _bets(user_id)
    us = [u for u in s if u["casa"].lower() == k]
    pend = [u for u in p if u["casa"].lower() == k]
    ms = moves(user_id, name)
    shown = next((u["casa"] for u in us + pend), None) or next((book_name(m["book"]) for m in ms), name)
    now = now_local()
    tot = stats.summarize(us)
    at_risk = sum(u["stake"] for u in pend)
    months = []
    by_month = stats.monthly_units(us)
    for m in sorted(set(by_month) | {x["at"][:7] for x in ms}):
        row = dict(stats.summarize(by_month.get(m, [])), month=m)
        row["deposits"] = round(sum(x["amount"] for x in ms if x["kind"] == "deposit" and x["at"].startswith(m)), 2)
        row["withdrawals"] = round(sum(x["amount"] for x in ms if x["kind"] == "withdrawal" and x["at"].startswith(m)), 2)
        months.append(row)
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    who = lambda u: "OddsHub" if u.get("oddshub") else tips.get(u.get("tipster_id"), "Sin tipster")
    by_tip = {}
    for u in us:
        by_tip.setdefault(who(u), []).append(u)

    def row(u, pending=False):
        return {"date": u["date"], "event": u.get("event") or "", "selection": u.get("label") or "",
                "odds": u.get("odds") or None, "stake": round(u["stake"], 2),
                "status": "pending" if pending else (u.get("status") or (
                    "won" if u["profit"] > stats.EPS else "lost" if u["profit"] < -stats.EPS else "void")),
                "profit": None if pending else round(u["profit"], 2),
                "tipster": who(u)}
    recent = sorted([row(u) for u in us] + [row(u, True) for u in pend], key=lambda r: r["date"], reverse=True)
    return {"name": shown, "closed": k in CLOSED, "oddshub": info,
            "total": tot, **_windows(us, now),
            "pending": len(pend), "at_risk": round(at_risk, 2),
            "curve": stats.curve(us), "months": months, "recent": recent[:40],
            "tipsters": sorted((dict(_short(v), name=t) for t, v in by_tip.items()), key=lambda x: -x["n"]),
            "moves": ms, "money": _money(user_id, name, ms, tot["profit"], at_risk)}
