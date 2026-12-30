"""Web panel: one HTML page (app/static/index.html) plus a JSON API.

Login: /web in the bot sends a one-time link valid 15 minutes; opening it sets
a signed session cookie for 30 days. No passwords, nothing to configure: the
signing key is derived from BOT_TOKEN unless WEB_SECRET is set."""

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import time
import zipfile

from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.routing import APIRoute

from . import browse, db, devices, doubts, picks, service, stats, undo
from .betlogic import OU_MARKETS, STATUSES, MONEY_EPS, deduced_note, dedup_key, ou_side, parse_date, realized_profit, split_reasons
from .config import ALLOWED_USERS, BOT_TOKEN, PUBLIC_URL, now_local
from .equivalence import fit_label
from .extract import ExtractError, extract_picks
from .export_betanalytix import SPORTS

STATIC = os.path.join(os.path.dirname(__file__), "static")
COOKIE = "bt_session"
LOGIN_TTL = 15 * 60
SESSION_TTL = 30 * 24 * 3600
MAX_FILES = 40
MAX_FILE_BYTES = 12 * 1024 * 1024
MAX_TOTAL_BYTES = 80 * 1024 * 1024


async def _read_upload(f, used):
    """A file's bytes, refused past MAX_FILE_BYTES without holding more than
    that in memory (and past MAX_TOTAL_BYTES for the whole upload). `used` is
    a one-item list with the bytes read so far in this request."""
    data = await f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(400, "%s pesa demasiado (máx. 12 MB)." % f.filename)
    used[0] += len(data)
    if used[0] > MAX_TOTAL_BYTES:
        raise HTTPException(400, "Demasiado en una sola subida (máx. 80 MB): súbelo en varias veces.")
    return data

_KEY = hashlib.sha256(("bettracker-web:" + (os.environ.get("WEB_SECRET") or BOT_TOKEN)).encode()).digest()

# Routes that read with the AI first: they record their own change once the
# reading is done (so a slow read doesn't hold back the rest).
SELF_TRACKED = {"/api/import", "/api/picks", "/api/picks/list", "/api/doubts/check", "/api/oddshub",
                "/api/casa/moves"}
# (Exporting is tracked: marking the bets as exported can be undone if the
# file never got to Bet-Analytix.)
UNTRACKED = {"/api/logout", "/api/undo", "/api/readtest", "/api/readtest/report", "/api/books/order",
             "/api/access/device", "/api/access/revoke", "/api/access/widget", "/api/access/claude"}


class TrackedRoute(APIRoute):
    """Every change made from the web is one undoable action: the response
    says which (X-Undo-Id / X-Undo-Label), so the page can offer «Deshacer»."""

    def get_route_handler(self):
        inner = super().get_route_handler()
        if not (self.methods & {"POST", "PATCH", "PUT", "DELETE"}) or self.path in UNTRACKED:
            return inner

        async def handler(request):
            uid = _verify(request.cookies.get(COOKIE, ""), "session")
            if uid is None or uid not in ALLOWED_USERS:
                return await inner(request)
            last = (undo.last_open(uid) or {}).get("id")
            if self.path in SELF_TRACKED:
                resp = await inner(request)
            else:
                async with undo.action(uid, "web"):
                    resp = await inner(request)
            new = undo.last_open(uid)
            if new and new["id"] != last:
                resp.headers["X-Undo-Id"] = str(new["id"])
                resp.headers["X-Undo-Label"] = quote(new["summary"])
            return resp
        return handler


router = APIRouter(route_class=TrackedRoute)


# ── signing / auth ──────────────────────────────────────────────────────

def _sign(payload):
    mac = hmac.new(_KEY, payload.encode(), hashlib.sha256).digest()
    return payload + "." + base64.urlsafe_b64encode(mac).decode().rstrip("=")


def _verify(token, kind):
    """user_id if `token` is a valid, unexpired token of `kind`, else None."""
    try:
        payload, _ = token.rsplit(".", 1)
        k, uid, exp = payload.split(":")[:3]
    except (ValueError, AttributeError):
        return None
    if k != kind or not hmac.compare_digest(_sign(payload), token) or int(exp) < time.time():
        return None
    return int(uid)


EXT_TTL = 365 * 24 * 3600


def ext_code(user_id, name=""):
    """What /extension gives you to paste in the extension: the tracker's
    address and a token (a year) that only lets it send alerts and bets here.
    Each one is a device of its own (devices.py), to revoke it alone."""
    token = _sign("ext:%d:%d:%s" % (user_id, time.time() + EXT_TTL, devices.add(user_id, name)))
    return PUBLIC_URL.rstrip("/") + "#" + token


def _ext_user(request: Request):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    uid = _verify(token, "ext")
    ok = uid is not None and uid in ALLOWED_USERS
    if ok:
        _, _, exp, device = token.rsplit(".", 1)[0].split(":")[:4]
        ok = devices.allowed(uid, device, int(exp) - EXT_TTL)
    if not ok:
        raise HTTPException(status_code=401, detail="Código de la extensión no válido o revocado: pide otro con /extension en el bot.")
    return uid


def claude_key(user_id, name=""):
    """What Claude's connector is given (connector.py): it reads the bets for a
    year, and opens nothing else. In base64, as a key goes in a header."""
    token = _sign("claude:%d:%d:%s" % (user_id, time.time() + EXT_TTL, devices.add(user_id, name, devices.CLAUDE)))
    return "bt_" + base64.urlsafe_b64encode(token.encode()).decode().rstrip("=")


def claude_user(request: Request):
    """Whose key it is, or None."""
    kind, _, key = request.headers.get("authorization", "").partition(" ")
    key = key.strip()
    if kind.lower() != "bearer" or not key.startswith("bt_") or len(key) > 400:
        return None
    try:
        token = base64.urlsafe_b64decode(key[3:] + "=" * (-len(key[3:]) % 4)).decode()
    except ValueError:
        return None
    uid = _verify(token, "claude")
    if uid is None or uid not in ALLOWED_USERS:
        return None
    _, _, exp, one = token.rsplit(".", 1)[0].split(":")[:4]
    return uid if devices.allowed(uid, one, int(exp) - EXT_TTL, devices.CLAUDE) else None


@router.post("/api/ext/ping")
async def ext_ping(request: Request):
    _ext_user(request)
    return {"ok": True}


@router.post("/api/ext/inbox")
async def ext_inbox(request: Request):
    """Alerts sent to the alerts bot for the extension to look up (taken once),
    and «Leer apuestas» pressed in the web (`read`: the extension starts it).
    Two extensions ask: {for: "alerts"} (Apostar) and {for: "read"} (Tracker),
    each taking only its own; without it (up to 1.99, when it was one), both."""
    uid = _ext_user(request)
    from . import live_alerts
    try:
        body = await request.json()
    except ValueError:
        body = None
    who = body.get("for") if isinstance(body, dict) else None
    out = {"alerts": [] if who == "read" else live_alerts.take_inbox(uid),
           "read": False if who == "alerts" else _take_read_request(uid)}
    if who == "alerts":
        from . import staking
        out["stake"] = staking.for_extension(uid)      # one stake rule: the bot's /stake
    return out


@router.post("/api/ext/bet")
async def ext_bet(request: Request):
    """A bet placed from an alert (the casa's receipt, or «La he metido»): saved
    with its odds and stake, and the alert's pick with it. The same id again corrects
    it; {id, remove}, out; {id, pick: true…}, only the pick (marked by hand)."""
    uid = _ext_user(request)
    from . import alert_bets
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "Falta la apuesta.")
    try:
        if body.get("remove"):
            async with undo.action(uid, "web"):
                return alert_bets.remove(uid, body.get("id"))
        read = await alert_bets.read_alert(uid, body)  # (it may take a while: outside the user's turn)
        async with undo.action(uid, "web"):
            return (alert_bets.keep_pick if body.get("pick") else alert_bets.save)(uid, body, read)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ── «📥 Leer apuestas»: the extension reads every casa's new bets ─────────
# Pressed in the web, it waits here until the extension asks (every 30 s at most,
# a few seconds with «📡 Alertas» open); the extension then tells how it went.
READ_REQ = "ext_read_req"          # when it was pressed (epoch seconds)
READ_REPORT = "ext_read_report"    # {state, at, casas: [{book, state, text}]}
READ_WAIT = 10 * 60                # pressed and not taken in this long: forgotten
READ_STATES = {"wait", "run", "ok", "warn", "bad"}


def _read_report(uid):
    try:
        return json.loads(db.setting(uid, READ_REPORT) or "null")
    except ValueError:
        return None


def _set_read_report(uid, rep):
    db.set_setting(uid, READ_REPORT, json.dumps(rep, ensure_ascii=False))


def _take_read_request(uid):
    at = db.setting(uid, READ_REQ)
    if not at:
        return False
    db.set_setting(uid, READ_REQ, None)
    try:
        fresh = time.time() - float(at) < READ_WAIT
    except ValueError:
        fresh = False
    if fresh:
        _set_read_report(uid, {"state": "taken", "at": time.time(), "casas": []})
    return fresh


@router.post("/api/ext/known")
async def ext_known(request: Request):
    """What the tracker has of a casa and down to which date its history has to
    be read (reading.known). {book, days?: read again that many days}."""
    uid = _ext_user(request)
    from . import reading
    body = await request.json()
    body = body if isinstance(body, dict) else {}
    try:
        days = min(400, max(0, int(body.get("days") or 0)))
    except (TypeError, ValueError):
        days = 0
    out = reading.known(uid, str(body.get("book") or "")[:40], days=days or None)
    if not out:
        raise HTTPException(400, "Falta la casa.")
    return out


MAX_CARDS = 60               # bets in one upload (the extension sends them in batches)


async def _ext_cards(uid, body):
    """The bets of a casa one by one, each with its reference: every one gets
    its own answer. `done` (after the last batch): the casa was read whole."""
    from . import books_fresh, reading
    book = books_fresh.book_name(str(body.get("book") or "")[:40])
    if not book:
        raise HTTPException(400, "Falta la casa.")
    cards = []
    for c in body.get("cards") or []:
        text = str(c.get("text") or "").strip() if isinstance(c, dict) else ""
        if not text:
            raise HTTPException(400, "Falta el texto de una apuesta.")
        cards.append({"ref": " ".join(str(c.get("ref") or "").split())[:60] or None,
                      "text": text[:20_000], "open": bool(c.get("open"))})
    if len(cards) > MAX_CARDS:
        raise HTTPException(413, "Demasiadas apuestas de una vez.")
    out = {"results": [], "new": 0, "updated": 0, "dups": 0, "trashed": 0, "unread": 0, "failed": 0, "ask_hcap": []}
    if cards:
        with reading.run(uid, book, str(body.get("run") or "")[:60]) as saved:
            out = await reading.ingest(uid, book, cards)
        out.update(saved)
    if body.get("done"):
        reading.finish(uid, book, body.get("open_seen"))
    return out


@router.post("/api/ext/history")
async def ext_history(request: Request):
    """A casa's new bets, read by «Leer apuestas»: saved as a history pasted in
    the web. Nothing new and read down to the old ones: the casa is up to date."""
    uid = _ext_user(request)
    from . import books_fresh, reading
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "Falta el historial.")
    if isinstance(body.get("cards"), list):
        return await _ext_cards(uid, body)
    book = str(body.get("book") or "")[:40]
    text = str(body.get("text") or "")
    if len(text) > 3_000_000:
        raise HTTPException(413, "Demasiado texto de una vez.")
    out = {"new": 0, "updated": 0, "dups": 0, "trashed": 0, "failed": 0, "ask_hcap": []}
    if not text.strip():
        if body.get("whole", True):
            books_fresh.copied(uid, [book])
        return out
    if not service.BOOK_HEADER.search(text) and book:
        text = "BETTRACKER_CASA: %s\n\n%s" % (book, text)
    try:
        with reading.run(uid, book, str(body.get("run") or "")[:60]) as saved:
            res = await service.ingest(uid, text=text, source="web")
    except ExtractError as e:
        raise HTTPException(502, "No he podido leerlo: %s" % e)
    out.update({**saved, "new": len(res["new"]), "updated": len(res["updated"]), "dups": res["dups"],
                "trashed": res.get("trashed", 0), "failed": res["failed"], "ask_hcap": sorted(res.get("ask_hcap") or {})})
    return out


MAX_CHECK = 5000             # bets compared at once: «Comprobar» sends a casa's whole list


@router.post("/api/ext/check")
async def ext_check(request: Request):
    """«Comprobar»: which of a casa's bets are missing here. Saves nothing."""
    uid = _ext_user(request)
    from . import books_fresh, reading
    body = await request.json()
    body = body if isinstance(body, dict) else {}
    book = books_fresh.book_name(str(body.get("book") or "")[:40])
    cards = body.get("cards")
    if not book or not isinstance(cards, list) or not all(isinstance(c, dict) for c in cards):
        raise HTTPException(400, "Falta la casa o sus apuestas.")
    if len(cards) > MAX_CHECK:
        raise HTTPException(413, "Demasiadas apuestas de una vez.")
    cards = [{"ref": " ".join(str(c.get("ref") or "").split())[:60] or None, "text": str(c.get("text") or "")[:20_000],
              "placed": str(c.get("placed") or "")[:16], "open": bool(c.get("open"))} for c in cards]
    return {"results": await asyncio.to_thread(reading.check, uid, book, cards)}


@router.post("/api/ext/odd")
async def ext_odd(request: Request):
    """«Buscar las que no sé leer»: which of a casa's bets no rule reads, and what is
    odd about each. Neither the AI nor the database: nothing is spent or saved."""
    _ext_user(request)
    from . import books_fresh, rules
    body = await request.json()
    body = body if isinstance(body, dict) else {}
    book = books_fresh.book_name(str(body.get("book") or "")[:40])
    cards = body.get("cards")
    if not book or not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
        raise HTTPException(400, "Falta la casa o sus apuestas.")
    if len(cards) > MAX_CHECK:
        raise HTTPException(413, "Demasiadas apuestas de una vez.")
    ruled = book.lower() in {b.lower() for b in rules.RULED}
    return {"ruled": ruled, "results": await asyncio.to_thread(lambda: [rules.review(c[:20_000], ruled) for c in cards])}


@router.post("/api/ext/undo")
async def ext_undo(request: Request):
    """Take back all that the last reading of a casa saved."""
    uid = _ext_user(request)
    from . import reading
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400)
    try:
        return {"what": await reading.undo_run(uid, str(body.get("book") or "")[:40], str(body.get("run") or "")[:60])}
    except undo.UndoError as e:
        raise HTTPException(409, str(e))


@router.post("/api/ext/read-report")
async def ext_read_report(request: Request):
    """How «Leer apuestas» goes, casa by casa (shown in the web)."""
    uid = _ext_user(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400)
    casas = []
    for c in (body.get("casas") or [])[:40]:
        if isinstance(c, dict):
            casas.append({"book": str(c.get("book") or "")[:40],
                          "state": c.get("state") if c.get("state") in READ_STATES else "wait",
                          "text": str(c.get("text") or "")[:500]})
    _set_read_report(uid, {"state": "running" if body.get("running") else "done", "at": time.time(), "casas": casas})
    return {"ok": True}


def login_link(user_id):
    token = _sign("login:%d:%d:%s" % (user_id, time.time() + LOGIN_TTL, secrets.token_hex(4)))
    return PUBLIC_URL.rstrip("/") + "/web/login?t=" + token


def current_user(request: Request):
    uid = _verify(request.cookies.get(COOKIE, ""), "session")
    if uid is None or uid not in ALLOWED_USERS:
        raise HTTPException(status_code=401, detail="Sesión caducada: pide un enlace nuevo con /web en el bot.")
    # Mutations must come from the page's own fetch() (custom header), never
    # from a cross-site form.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-bt") != "1":
        raise HTTPException(status_code=403)
    return uid


@router.post("/api/read/request")
async def read_request(uid: int = Depends(current_user)):
    db.set_setting(uid, READ_REQ, str(time.time()))
    _set_read_report(uid, {"state": "requested", "at": time.time(), "casas": []})
    return _read_report(uid)


@router.get("/api/read/status")
async def read_status(uid: int = Depends(current_user)):
    return _read_report(uid) or {"state": "none"}


@router.post("/api/ext/where")
async def ext_where(request: Request):
    """«Where is it?» for an alert from a channel the extension doesn't follow:
    its answer (casas, odds, EV) goes to you once, from the alerts bot."""
    uid = _ext_user(request)
    from . import live_alerts
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(400, "Falta el texto.")
    alerts = getattr(request.app.state, "alerts", None)
    return await live_alerts.where((alerts or request.app.state.tg).bot, uid, body.get("text"), body.get("alert") or "")


@router.post("/api/ext/alert")
async def ext_alert(request: Request):
    """The extension's reading of an alert's match in OddsHub: the bot posts or
    edits its message (live_alerts)."""
    uid = _ext_user(request)
    from . import live_alerts
    body = await request.json()
    if not isinstance(body, dict) or not body.get("key"):
        raise HTTPException(400, "Falta la alerta.")
    alerts = getattr(request.app.state, "alerts", None)          # the alerts bot, when there is one
    return await live_alerts.update((alerts or request.app.state.tg).bot, uid, body, separate=bool(alerts))


@router.get("/")
async def root():
    # the bare Railway domain: send people to the panel, which explains how to log in
    return RedirectResponse("/web", status_code=307)


FONTS = {"Inter-var.woff2"}


@router.get("/web/fonts/{name}")
async def font(name: str):
    # the panel's own type (Inter, OFL): served from here, nothing loaded from outside
    if name not in FONTS:
        raise HTTPException(404)
    return FileResponse(os.path.join(STATIC, "fonts", name), media_type="font/woff2",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


ICONS = {"icon.svg": "image/svg+xml", "icon-32.png": "image/png", "icon-180.png": "image/png"}


@router.get("/web/icons/{name}")
async def icon(name: str):
    if name not in ICONS:
        raise HTTPException(404)
    return FileResponse(os.path.join(STATIC, "icons", name), media_type=ICONS[name], headers={"Cache-Control": "public, max-age=86400"})


@router.get("/web")
async def page():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-store"})


@router.get("/web/login")
async def login(t: str = ""):
    uid = _verify(t, "login")
    # Reusable until it expires (15 min): Telegram and in-app browsers may open
    # the link once on their own (previews, prefetch), which used it up.
    if uid is None or uid not in ALLOWED_USERS:
        return RedirectResponse("/web?login=expired", status_code=303)
    resp = RedirectResponse("/web", status_code=303)
    resp.set_cookie(COOKIE, _sign("session:%d:%d" % (uid, time.time() + SESSION_TTL)),
                    max_age=SESSION_TTL, httponly=True, secure=PUBLIC_URL.startswith("https"),
                    samesite="lax")
    return resp


@router.post("/api/logout")
async def logout(uid: int = Depends(current_user)):
    resp = Response(status_code=204)
    resp.delete_cookie(COOKIE)
    return resp


@router.get("/api/undo")
async def undo_list(uid: int = Depends(current_user)):
    """The latest changes, newest first, each with whether it can still be undone."""
    out = []
    for a in undo.recent(uid, undo.KEEP, with_data=True):
        try:
            lines = undo.details(json.loads(a["data"]))
        except (ValueError, KeyError, TypeError):
            lines = []
        out.append({"id": a["id"], "when": a["created"], "source": a["source"], "summary": a["summary"],
                    "undone": bool(a["undone_at"]), "lines": lines})
    return {"actions": out}


@router.post("/api/undo")
async def undo_one(body: dict, uid: int = Depends(current_user)):
    aid = int(body.get("id") or 0) or (undo.last_open(uid) or {}).get("id")
    if not aid:
        raise HTTPException(400, "No hay nada que deshacer.")
    try:
        act = await undo.undo_locked(uid, aid)
    except undo.UndoError as e:
        raise HTTPException(409, "No se puede deshacer: %s." % e)
    return {"ok": True, "id": act.id, "summary": act.summary}


# ── serialisation ───────────────────────────────────────────────────────

def bet_json(b, tips, groups):
    g = groups.get(b.get("group_id")) if b.get("group_id") else None
    return {
        "id": b["id"], "state": b["state"], "date": browse.bet_date(b),
        "date_source": "slip" if b.get("placed_at") else ("kickoff" if b.get("kickoff") else "received"),
        "event": b.get("event") or "", "selection": b.get("selection") or "",
        "market_raw": b.get("market_raw") or "", "competition": b.get("competition") or "",
        "sport": b.get("sport") or "Football", "bookmaker": b.get("bookmaker") or "",
        # the casa for the filter: "Versus ES", "versus" -> "Versus"
        "casa": browse.book_name(b.get("bookmaker")) or "",
        "closing_odds": b.get("closing_odds"), "clv": b.get("clv"),
        "odds": b.get("odds"), "stake": b.get("stake"), "status": b["status"],
        "payout": b.get("payout"), "profit": realized_profit(b),
        "is_freebet": bool(b.get("is_freebet")), "is_live": bool(b.get("is_live")),
        "tipster_id": b.get("tipster_id"), "tipster": tips.get(b.get("tipster_id"), ""),
        "group": {"id": g["id"], "label": g["label"], "odds": g["odds"], "exact": bool(g["exact"])} if g else None,
        "review": "; ".join(split_reasons(b)[0]),
        "deduced": deduced_note(split_reasons(b)[1]),
        "exported": bool(b.get("exported_at")), "batch_id": b.get("batch_id"),
    }


def _lookup(uid):
    tips = {t["id"]: t["name"] for t in db.tipsters(uid)}
    with db.conn() as c:
        groups = {r["id"]: dict(r) for r in c.execute("SELECT * FROM groups WHERE user_id=?", (uid,))}
    return tips, groups


# ── API ─────────────────────────────────────────────────────────────────

@router.get("/api/me")
async def me(uid: int = Depends(current_user)):
    return {"user_id": uid, "tipsters": db.tipsters(uid), "filters": db.filters(uid),
            "today": now_local().strftime("%Y-%m-%d")}


@router.get("/api/bets")
async def list_bets(sec: str = "a", month: str = "", tipster: int = 0, q: str = "", sport: str = "",
                    uid: int = Depends(current_user)):
    st = {"sec": sec if sec in ("a", "p", "f") else "a", "month": month or None,
          "tip": tipster or None, "q": q or None, "page": 0, "sport": sport or None}
    tips, groups = _lookup(uid)
    bets = browse.filtered(uid, st)
    every = db.bets_where(uid, "state='saved'")
    months = sorted({browse.bet_date(b)[:7] for b in every if len(browse.bet_date(b)) >= 7}, reverse=True)
    sports = sorted({b.get("sport") for b in every if b.get("sport")})
    # how many in each state with the other filters: "Pendientes (7)"
    counts = {k: len(_entries(browse.filtered(uid, dict(st, sec=k)), every, k)) for k in ("a", "p", "f")}
    cache = {}
    out = []
    for kind, b in _entries(bets, every, st["sec"]):
        if kind == "bet":
            j = bet_json(b, tips, groups)
            j["why"] = why_json(uid, b, cache, tips)
        else:
            j = group_json(b, groups[b[0]["group_id"]], tips, uid, cache)
        out.append(j)
    # OddsHub's own bets are not listed (they are kept in OddsHub), but a search finds them
    return {"bets": out, "months": months, "sports": sports, "counts": counts,
            "oddshub": browse.outside(uid, st) if not st["tip"] or _is_oddshub(uid, st["tip"]) else [],
            "oh_unit": bool(stats.oddshub_steps(uid))}


def _is_oddshub(uid, tid):
    return ((db.tipster(tid, uid) or {}).get("name") or "").lower() == db.OUTSIDE


def _entries(bets, every, sec):
    """The list as you see it: a merged group is ONE entry holding all its
    lines (also those the filters left out), where its first line would be.
    [('bet', b) | ('group', legs)]"""
    legs = {}
    for b in every:
        if b.get("group_id"):
            legs.setdefault(b["group_id"], []).append(b)
    out, seen = [], set()
    for b in bets:
        gid = b.get("group_id")
        if not gid or gid not in legs:
            out.append(("bet", b))
            continue
        if gid in seen:
            continue
        seen.add(gid)
        pending = any(l["status"] == "pending" for l in legs[gid])
        if (sec == "p" and not pending) or (sec == "f" and pending):
            continue
        out.append(("group", sorted(legs[gid], key=lambda l: l["id"])))
    return out


def group_json(legs, g, tips, uid, cache):
    """A merged group as one row: its stake, its combined odds and the profit
    of its lines together, with each line underneath."""
    rows = []
    for l in legs:
        j = bet_json(l, tips, {g["id"]: g})
        j["why"] = why_json(uid, l, cache, tips)
        rows.append(j)
    pending = any(l["status"] == "pending" for l in legs)
    profit = None if pending else round(sum(r["profit"] or 0 for r in rows), 2)
    status = ("pending" if pending else "won" if profit > MONEY_EPS
              else "lost" if profit < -MONEY_EPS else "void")
    books = list(dict.fromkeys(r["bookmaker"] for r in rows if r["bookmaker"]))
    first = rows[0]
    return {
        "kind": "group", "id": first["id"], "group": first["group"], "legs": rows,
        "date": min(r["date"] for r in rows), "event": first["event"], "selection": g["label"],
        "sport": first["sport"], "bookmaker": books[0] if len(books) == 1 else " + ".join(books),
        "casa": " + ".join(dict.fromkeys(r["casa"] for r in rows if r["casa"])),
        "odds": g["odds"], "stake": round(sum(r["stake"] or 0 for r in rows), 2),
        "status": status, "profit": profit,
        "is_freebet": all(r["is_freebet"] for r in rows),
        "tipster_id": first["tipster_id"], "tipster": first["tipster"],
        "why": next((r["why"] for r in rows if r["why"] and r["why"]["kind"] != "manual"), first["why"]),
        "review": "; ".join(r["review"] for r in rows if r["review"]),
    }


def why_json(uid, b, cache, names):
    """Why a saved bet is its tipster's: the pick it came from (and whether
    the odds taken were worse), or chosen by hand. None for drafts."""
    if b["state"] != "saved":
        return None
    pk = None
    if b.get("pick_id"):
        if b["pick_id"] not in cache:
            cache[b["pick_id"]] = db.get_pick(uid, b["pick_id"])
        pk = cache[b["pick_id"]]
    if not pk:
        return {"kind": "manual"}
    out = {"kind": "pick", "what": picks.describe(pk), "posted": pk.get("posted_at") or "",
           "channel": pk.get("channel") or b.get("channel") or ""}
    if pk.get("tipster_id") and pk["tipster_id"] != b.get("tipster_id"):
        out["kind"] = "other"                          # the pick was another tipster's
        out["pick_tipster"] = names.get(pk["tipster_id"], "?")
    if pk.get("odds") and b.get("odds") and b["odds"] < pk["odds"] - 0.005:
        out["worse_odds"] = pk["odds"]
    return out


@router.get("/api/drafts")
async def drafts(uid: int = Depends(current_user)):
    tips, groups = _lookup(uid)
    rows = db.bets_where(uid, "state='draft'", order="id DESC")
    sugg = picks.suggestions(uid, rows)
    out = []
    for b in rows:
        j = bet_json(b, tips, groups)
        s = sugg.get(b["id"])
        # the tipster of the pick this bet comes from (several if it's unclear)
        pk = db.get_pick(uid, s["pick_id"]) if s and s.get("pick_id") else None
        j["pick"] = {"tipsters": s["others"], "sure": s["sure"], "channel": s.get("channel") or "", "id": s.get("pick_id"),
                     "other_market": bool(s.get("other_market")), "doubt": bool(s.get("doubt")),
                     # what the pick said and when: why the bet is taken for that tipster's
                     "what": picks.describe(pk) if pk else "", "posted": (pk or {}).get("posted_at") or "",
                     # the parts, to set the pick against the bet field by field, and the message as it came
                     "event": (pk or {}).get("event") or "", "market": (pk or {}).get("market") or "",
                     "odds": (pk or {}).get("odds"), "text": ((pk or {}).get("text") or "")[:1200]} if s else None
        out.append(j)
    return {"bets": out, "doubts": len(doubts.find(uid, sugg)), "oddshub": service.oddshub_status(uid)}


@router.get("/api/picks")
async def list_picks(uid: int = Depends(current_user)):
    """The latest picks, with the bets recognised from each."""
    tips = {t["id"]: t["name"] for t in db.tipsters(uid)}
    rows = db.recent_picks(uid, 150)
    used = {}
    for b in db.bets_where(uid, "state='saved' AND pick_id IS NOT NULL"):
        used.setdefault(b["pick_id"], []).append(b["id"])
    return {"picks": [{"id": p["id"], "date": p["posted_at"], "tipster_id": p["tipster_id"],
                       "tipster": tips.get(p["tipster_id"], ""), "channel": p.get("channel") or "",
                       "what": picks.describe(p) or (p.get("text") or "")[:120], "bets": used.get(p["id"], [])}
                      for p in rows]}


@router.post("/api/picks")
async def add_picks(files: list[UploadFile] = File(default=[]), text: str = Form(default=""),
                    tipster_id: int = Form(default=0), uid: int = Depends(current_user)):
    """Picks from screenshots (a tweet, a story: one pick card each) and/or a
    pasted text or list. They count for today, or the day each one shows."""
    if tipster_id not in {t["id"] for t in db.tipsters(uid)}:
        raise HTTPException(400, "Elige de qué tipster son.")
    if len(files) > MAX_FILES:
        raise HTTPException(400, "Máximo %d capturas por envío." % MAX_FILES)
    jobs, used = [], [0]
    for f in files:
        if not (f.content_type or "").startswith("image/"):
            raise HTTPException(400, "%s no es una imagen." % f.filename)
        data = await _read_upload(f, used)
        jobs.append(extract_picks(images=[(data, f.content_type)]))
    if text.strip():
        jobs.append(extract_picks(text=text))
    if not jobs:
        raise HTTPException(400, "Sube capturas o pega el texto de los picks.")
    results = await asyncio.gather(*jobs, return_exceptions=True)
    read = [p for r in results if not isinstance(r, Exception) for p in r if p.get("home")]
    failed = sum(1 for r in results if isinstance(r, Exception))
    if not read and failed:
        raise HTTPException(502, "No he podido leerlo: %s" % next(r for r in results if isinstance(r, Exception)))
    found = []
    if read:
        async with undo.action(uid, "web"):
            ids = picks.store(uid, read, tipster_id, None, now_local().strftime("%Y-%m-%d"), None, dated=True)
            found, _ = picks.late_link(uid, ids)          # bets you sent before this pick
    return {"saved": len(read), "failed": failed, "found": sum(b["state"] == "draft" for b in found)}


@router.post("/api/picks/review")
async def review_picks(uid: int = Depends(current_user)):
    """«Revisar todos»: every pick against the bets again, as if it were sent again.
    Nothing is saved with a tipster here: that is /api/picks/review/save."""
    again = picks.unread(uid)
    read = await asyncio.gather(*[extract_picks(text=p["text"]) for p in again], return_exceptions=True)
    async with undo.action(uid, "web"):
        undo.label("Picks revisados")
        got = [picks.fill(uid, p["id"], [x for x in r if x.get("home")]) for p, r in zip(again, read) if not isinstance(r, Exception)]
        r = await run_in_threadpool(picks.review, uid)
    names = {t["id"]: t["name"] for t in db.tipsters(uid)}
    return {"linked": r["linked"], "read": sum(1 for x in got if x), "unsure": r["unsure"], "found": [
        {"id": f["bet"]["id"], "date": f["bet"].get("placed_at") or "", "event": f["bet"].get("event") or "", "bookmaker": f["bet"].get("bookmaker") or "",
         "selection": f["bet"].get("selection") or f["bet"].get("market_raw") or "", "odds": f["bet"].get("odds"), "stake": f["bet"].get("stake"),
         "waiting": f["bet"]["state"] == "draft",
         "saved_as": "" if f["bet"]["state"] == "draft" else "OddsHub" if f["bet"]["state"] == db.OUTSIDE else names.get(f["bet"]["tipster_id"], "?"),
         "tipster": names.get(f["tipster_id"], "?"), "pick_id": f["pick"]["id"], "pick": picks.describe(f["pick"]) or (f["pick"].get("text") or "")[:120],
         "posted": f["pick"].get("posted_at") or "", "channel": f["pick"].get("channel") or ""} for f in r["found"]]}


@router.post("/api/picks/review/save")
async def save_reviewed(body: dict, uid: int = Depends(current_user)):
    """The bets of the review you said yes to, each with its pick."""
    saved = []
    async with undo.action(uid, "web"):
        for x in (body.get("items") or [])[:300]:
            saved += service.link_to_pick(uid, int(x.get("pick_id") or 0), int(x.get("id") or 0))
        service.auto_merge(uid, saved)
    return {"saved": len(set(saved))}


@router.patch("/api/picks/{pick_id}")
async def edit_pick(pick_id: int, body: dict, uid: int = Depends(current_user)):
    """What you actually took: 'Over 229.5 @ 1.85'."""
    if not db.get_pick(uid, pick_id):
        raise HTTPException(404, "Ese pick ya no existe.")
    text = (body.get("text") or "").strip()
    # the whole pick written again (match, market, odds): read like ✏️ Corregir
    # in the bot; only a line and odds ("Over 229.5 @ 1.85") change just that
    read = []
    if len(text.split()) >= 3:
        try:
            read = [x for x in await extract_picks(text=text) if x.get("home")]
        except Exception:
            read = []
    async with undo.action(uid, "web"):
        p = picks.rewrite(uid, pick_id, read[0], text) if read else picks.edit(uid, pick_id, text)
        if not p:
            raise HTTPException(400, "Escribe la línea y la cuota, p. ej. «Over 229.5 @ 1.85».")
        # its bet, looked for again with the pick as it is now
        found, tid = picks.late_link(uid, [pick_id])
    out = {"what": picks.describe(p), "tipster_id": tid,
           "tipster": (db.tipster(tid, uid) or {}).get("name", "") if tid else "",
           "found": [{"id": b["id"], "state": b["state"], "selection": b.get("selection") or "",
                      "saved_as": (db.tipster(b["tipster_id"], uid) or {}).get("name", "") if b["state"] == "saved" else ""}
                     for b in found]}
    if not found:
        out["why"], offer = picks.why_not_offer(uid, p)
        if offer:
            out["offer"] = {"id": offer["id"], "selection": offer.get("selection") or "",
                            "tipster": (db.tipster(p["tipster_id"], uid) or {}).get("name", "")}
    return out


@router.post("/api/picks/{pick_id}/link")
async def link_pick_bet(pick_id: int, body: dict, uid: int = Depends(current_user)):
    """'Es suya': this bet is this pick's, whatever the times say."""
    async with undo.action(uid, "web"):
        saved = service.link_to_pick(uid, pick_id, int(body.get("bet_id") or 0))
    return {"saved": len(saved)}


@router.post("/api/picks/{pick_id}/save")
async def save_pick_bets(pick_id: int, body: dict, uid: int = Depends(current_user)):
    """The bets an edited pick found, saved with its tipster."""
    tid = int(body.get("tipster_id") or 0)
    if tid not in {t["id"] for t in db.tipsters(uid)}:
        raise HTTPException(400, "Ese tipster no existe.")
    async with undo.action(uid, "web"):
        saved = service.save_found(uid, tid, [int(i) for i in body.get("ids") or []])
        picks.stamp(uid, saved)
    return {"saved": len(saved)}


@router.delete("/api/picks/{pick_id}")
async def delete_pick(pick_id: int, uid: int = Depends(current_user)):
    return {"deleted": db.delete_pick(uid, pick_id)}


@router.post("/api/picks/list")
async def picks_list(body: dict, uid: int = Depends(current_user)):
    """A tipster's list of picks, pasted (channels that can't be forwarded)."""
    tid = int(body.get("tipster_id") or 0)
    text = (body.get("text") or "").strip()
    if tid not in {t["id"] for t in db.tipsters(uid)} or not text:
        raise HTTPException(400, "Elige el tipster y pega la lista.")
    try:
        read = [p for p in await extract_picks(text=text) if p.get("home")]
    except ExtractError as e:
        raise HTTPException(502, "No he podido leer la lista: %s" % e)
    async with undo.action(uid, "web"):
        ids = picks.store(uid, read, tid, None, now_local().strftime("%Y-%m-%d"), None, dated=True)
        found, _ = picks.late_link(uid, ids)
    return {"saved": len(read), "found": sum(b["state"] == "draft" for b in found), "picks": [picks.describe(dict(p, event=" vs ".join(
        x for x in (p.get("home"), p.get("away")) if x))) for p in read]}


@router.post("/api/readtest")
async def read_test(body: dict, uid: int = Depends(current_user)):
    """«Probar lectura»: a history read as an upload would, nothing saved."""
    from . import readtest
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "Pega el historial que quieres probar.")
    if len(text) > 60000:
        raise HTTPException(400, "Demasiado largo para una prueba: pega como mucho unas 100 apuestas.")
    try:
        return await readtest.run(text, body.get("note") or "")
    except ExtractError as e:
        raise HTTPException(502, "No he podido leerlo: %s" % e)


@router.post("/api/readtest/report")
async def read_test_report(body: dict, uid: int = Depends(current_user)):
    from . import readtest
    return {"report": readtest.report(body.get("result") or {}, body.get("text") or "", body.get("note") or "",
                                      [int(i) for i in body.get("wrong") or []], body.get("comment") or "")}


@router.post("/api/import")
async def import_bets(files: list[UploadFile] = File(default=[]), text: str = Form(default=""),
                      note: str = Form(default=""), uid: int = Depends(current_user)):
    if len(files) > MAX_FILES:
        raise HTTPException(400, "Máximo %d archivos por envío." % MAX_FILES)
    images, texts = [], [text] if text.strip() else []
    used = [0]
    for f in files:
        data = await _read_upload(f, used)
        mime = f.content_type or ""
        name = (f.filename or "").lower()
        if mime.startswith("image/"):
            images.append((data, mime))
        elif name.endswith((".txt", ".csv")) or mime.startswith("text/"):
            for enc in ("utf-8-sig", "latin-1"):
                try:
                    texts.append(data.decode(enc))
                    break
                except UnicodeDecodeError:
                    continue
        else:
            raise HTTPException(400, "Formato no soportado: %s" % f.filename)
    if not images and not texts:
        raise HTTPException(400, "Sube capturas o pega el historial.")
    # the unit's history, from the extension: kept as it comes, nothing else to read
    from . import unit_table
    tables = [t for t in texts if unit_table.looks_like(t)]
    texts = [t for t in texts if not unit_table.looks_like(t)]
    unit_saved = None
    for t in tables:
        try:
            unit_table.save(uid, unit_table.parse(t))
        except ValueError as e:
            raise HTTPException(400, "Valor de la unidad: no he guardado nada, %s." % e)
        unit_saved = len(unit_table.load(uid))
    if unit_saved and not images and not texts:
        return {"new": 0, "updated": 0, "dups": 0, "failed": 0, "batch_id": None, "oddshub": None,
                "unit_table": unit_saved}
    # OddsHub exports are read directly and only remembered (they live in OddsHub)
    from . import oddshub
    oh = {"rows": 0, "saved": 0, "dups": 0, "updated": 0}
    for t in [t for t in texts if oddshub.looks_like(t)]:
        async with undo.action(uid, "web"):
            r = service.import_oddshub(uid, t)
        oh = {"rows": oh["rows"] + r["rows"], "saved": oh["saved"] + len(r["new"]),
              "dups": oh["dups"] + r["dups"], "updated": oh["updated"] + len(r["updated"])}
    texts = [t for t in texts if not oddshub.looks_like(t)]
    out = {"new": 0, "updated": 0, "dups": 0, "failed": 0, "batch_id": None, "oddshub": oh if oh["rows"] else None}
    if not images and not texts:
        return out
    try:
        res = await service.ingest(uid, images=images, text="\n\n".join(texts), source="web", note=note)
    except ExtractError as e:
        raise HTTPException(502, "No he podido leerlo: %s" % e)
    out["ask_hcap"] = sorted(res.get("ask_hcap") or {})
    out.update({"new": len(res["new"]), "updated": len(res["updated"]),
                "dups": res["dups"], "oh_dups": res.get("oh_dups", 0), "trashed": res.get("trashed", 0), "failed": res["failed"],
                "batch_id": res["batch_id"]})
    return out


@router.get("/api/oddshub")
async def oddshub_status(uid: int = Depends(current_user)):
    return service.oddshub_status(uid)


@router.post("/api/oddshub")
async def oddshub_upload(files: list[UploadFile] = File(default=[]), uid: int = Depends(current_user)):
    """The OddsHub box: its CSV export, read directly. Bets waiting for a
    tipster that are in it are saved as OddsHub's."""
    from . import oddshub
    texts = []
    used = [0]
    for f in files[:MAX_FILES]:
        data = await _read_upload(f, used)
        for enc in ("utf-8-sig", "latin-1"):
            try:
                texts.append(data.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    texts = [t for t in texts if oddshub.looks_like(t)]
    if not texts:
        raise HTTPException(400, "Eso no parece el CSV de OddsHub (My Bets → Export CSV).")
    out = {"rows": 0, "new": 0, "updated": 0, "claimed": 0}
    async with undo.action(uid, "web"):
        for t in texts:
            r = service.import_oddshub(uid, t)
            out["rows"] += r["rows"]; out["new"] += len(r["new"])
            out["updated"] += len(r["updated"]); out["claimed"] += len(r["claimed"])
        out["claimed"] += len(service.recheck_oddshub(uid))
    out["status"] = service.oddshub_status(uid)
    return out


@router.post("/api/drafts/oddshub")
async def drafts_oddshub(uid: int = Depends(current_user)):
    """'Revisar con OddsHub': waiting bets that are OddsHub's go to OddsHub."""
    saved = service.recheck_oddshub(uid)
    picks.stamp(uid, saved)
    return {"saved": len(saved)}


@router.get("/api/doubts")
async def doubts_list(uid: int = Depends(current_user)):
    """The Dudas tab: bets that would be OddsHub's or a pick's if two team
    names were the same club; `unasked`: pairs the AI hasn't looked at yet."""
    found = doubts.find(uid)
    return {"doubts": doubts.view(uid), "unasked": len(doubts.to_ask(found))}


@router.post("/api/doubts/check")
async def doubts_check(uid: int = Depends(current_user)):
    """Ask the AI (it searches the web) about the names in doubt."""
    r = await doubts.check(uid, saving=lambda: undo.action(uid, "web"))
    if r["error"] and not r["saved"]:
        raise HTTPException(502, r["error"])
    return {"asked": r["asked"], "saved": len(r["saved"]), "joined": len(r.get("joined") or []), "doubts": doubts.view(uid)}


@router.post("/api/doubts/answer")
async def doubts_answer(body: dict, uid: int = Depends(current_user)):
    """'Es la misma' / 'No es esa' in the Dudas tab."""
    kind = body.get("kind")
    if kind not in ("oddshub", "pick"):
        raise HTTPException(400, "Tipo de duda desconocido.")
    saved = doubts.answer(uid, int(body.get("bet_id") or 0), kind, int(body.get("other_id") or 0),
                          bool(body.get("same")))
    if saved is None:
        raise HTTPException(404, "Esa duda ya no está: recarga la pestaña.")
    picks.stamp(uid, saved)
    return {"saved": len(saved), "doubts": doubts.view(uid)}


@router.post("/api/drafts/save")
async def save_drafts(body: dict, uid: int = Depends(current_user)):
    tips = {t["id"] for t in db.tipsters(uid)}
    items = [(int(x["id"]), int(x.get("tipster_id") or 0)) for x in body.get("items", [])]
    saved, joined = service.save_drafts(uid, [x for x in items if x[1] in tips])
    merged = [{"id": gid, "label": label, "stake": round(sum(l["stake"] for l in legs), 2),
               "event": legs[0].get("event") or "", "n": len(legs)}
              for gid, label, legs, kind in joined]
    sugg = [{"ids": [l["id"] for l in legs], "label": fit_label(
                f, legs[0].get("home") or "Local", legs[0].get("away") or "Visitante"),
             "odds": f.odds, "stake": f.stake, "event": legs[0].get("event") or ""}
            for f, legs in service.suggest_groups(uid, saved)]
    return {"saved": len(saved), "merged": merged, "suggestions": sugg}


@router.post("/api/bets/discard")
async def discard(body: dict, uid: int = Depends(current_user)):
    ids = [int(i) for i in body.get("ids", [])]
    service.discard_bets(uid, ids)
    return {"discarded": len(ids), "ids": ids}


@router.post("/api/bets/restore")
async def restore(body: dict, uid: int = Depends(current_user)):
    done, skipped = service.restore_bets(uid, [int(i) for i in body.get("ids", [])])
    return {"restored": len(done), "skipped": skipped}


@router.get("/api/discarded")
async def discarded(uid: int = Depends(current_user)):
    tips, groups = _lookup(uid)
    return {"bets": [dict(bet_json(b, tips, groups), discarded_at=b.get("discarded_at") or "")
                     for b in service.restorable(uid)]}


@router.patch("/api/bets/{bet_id}")
async def edit_bet(bet_id: int, body: dict, uid: int = Depends(current_user)):
    b = db.get_bet(uid, bet_id)
    if not b or b["state"] == "discarded":
        raise HTTPException(404, "No existe.")
    changes = {}
    for k in ("odds", "stake", "payout"):
        if k in body:
            v = body[k]
            try:
                v = None if v in (None, "") else float(str(v).replace(",", "."))
            except ValueError:
                raise HTTPException(400, "Número no válido en %s." % k)
            if k in ("odds", "stake") and (v is None or v <= (1.0 if k == "odds" else 0)):
                raise HTTPException(400, "%s no válida." % ("Cuota" if k == "odds" else "Stake"))
            changes[k] = v
    for k in ("selection", "event"):
        if k in body:
            changes[k] = str(body[k]).strip()[:200]
    if "bookmaker" in body:
        changes["bookmaker"] = " ".join(str(body["bookmaker"] or "").split())[:40] or None
    if "date" in body:
        value, _ = parse_date(body["date"])
        if not value:
            raise HTTPException(400, "Fecha no válida.")
        changes["placed_at"] = value
    if "tipster_id" in body:
        tid = int(body["tipster_id"] or 0)
        if tid not in {t["id"] for t in db.tipsters(uid)}:
            raise HTTPException(400, "Tipster no válido.")
        service.set_tipster(uid, bet_id, tid)       # whole merged bet if it is one
    if "status" in body:
        if body["status"] not in STATUSES:
            raise HTTPException(400, "Estado no válido.")
        db.settle(uid, bet_id, body["status"], changes.pop("payout", b.get("payout")))
    if "selection" in changes and b.get("market_type") in OU_MARKETS and b.get("team_side") in ("over", "under"):
        side = ou_side(changes["selection"])           # "Menos de 2.5" -> "Más de 2.5": the side too
        if side and (side[0] != b["team_side"] or side[1] != b.get("line")):
            changes["team_side"], changes["line"] = side
    if changes:
        b.update(changes)
        changes["dedup_key"] = dedup_key(b)
        changes["needs_review"] = 0
        db.update_bet(uid, bet_id, **changes)
        service.bet_edited(uid, bet_id, changes)
        if b.get("group_id") and ("odds" in changes or "stake" in changes):
            service.rebuild_group(uid, b["group_id"])    # its line and odds came from the legs
    tips, groups = _lookup(uid)
    return bet_json(db.get_bet(uid, bet_id), tips, groups)


@router.post("/api/tipsters")
async def add_tipster(body: dict, uid: int = Depends(current_user)):
    name = str(body.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "Nombre vacío.")
    tid = db.add_tipster(uid, name)
    return {"id": tid, "tipsters": db.tipsters(uid)}


def _filter_fields(uid, body):
    """Validate {"tipster_id", "sport", "stake", "text"}; empty values mean "any"."""
    tid = int(body.get("tipster_id") or 0) or None
    if tid and tid not in {t["id"] for t in db.tipsters(uid)}:
        raise HTTPException(400, "Tipster desconocido.")
    sport = str(body.get("sport") or "").strip() or None
    if sport and sport not in SPORTS:
        raise HTTPException(400, "Deporte desconocido.")
    raw = str(body.get("stake") or "").strip().replace("€", "").strip().replace(",", ".")
    try:
        stake = round(float(raw), 2) if raw else None
    except ValueError:
        raise HTTPException(400, "Importe no válido.")
    if stake is not None and stake <= 0:
        raise HTTPException(400, "Importe no válido.")
    text = " ".join(str(body.get("text") or "").split())[:60] or None
    return tid, sport, stake, text


@router.post("/api/reset")
async def reset(body: dict, uid: int = Depends(current_user)):
    """Delete every bet of the user (tipsters and filters stay)."""
    if str(body.get("confirm", "")).strip().upper() != "BORRAR":
        raise HTTPException(400, "Falta la confirmación.")
    if body.get("all"):                     # absolutely everything, tipsters too (but the built-in ones)
        n, gone = db.wipe_all(uid)
        undo.label("💣 Borrado todo (%d apuestas, %d tipsters)" % (n, gone))
        return {"deleted": n, "tipsters_deleted": gone, "tipsters": db.tipsters(uid)}
    n = db.wipe(uid)
    undo.label("🗑 Borradas todas las apuestas (%d)" % n)
    return {"deleted": n}


@router.get("/api/filters")
async def list_filters(uid: int = Depends(current_user)):
    return {"filters": db.filters(uid)}


@router.post("/api/filters")
async def add_filter(body: dict, uid: int = Depends(current_user)):
    db.add_filter(uid, *_filter_fields(uid, body))
    return {"filters": db.filters(uid)}


@router.patch("/api/filters/{filter_id}")
async def edit_filter(filter_id: int, body: dict, uid: int = Depends(current_user)):
    if not db.update_filter(uid, filter_id, *_filter_fields(uid, body)):
        raise HTTPException(404, "Filtro no encontrado.")
    return {"filters": db.filters(uid)}


@router.delete("/api/filters/{filter_id}")
async def delete_filter(filter_id: int, uid: int = Depends(current_user)):
    if not db.delete_filter(uid, filter_id):
        raise HTTPException(404, "Filtro no encontrado.")
    return {"filters": db.filters(uid)}


@router.post("/api/groups")
async def make_group(body: dict, uid: int = Depends(current_user)):
    try:
        gid, f, label = service.make_group(uid, [int(i) for i in body.get("ids", [])],
                                           allow_approx=bool(body.get("approx", True)),
                                           force=bool(body.get("force")))
    except service.DifferentMatch as e:
        raise HTTPException(409, str(e))                 # the page asks, then sends force
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": gid, "label": label, "odds": f.odds, "stake": f.stake, "exact": f.exact}


@router.delete("/api/groups/{group_id}")
async def delete_group(group_id: int, uid: int = Depends(current_user)):
    return {"ungrouped": db.ungroup(uid, group_id)}


@router.get("/api/books/fresh")
async def books_fresh(uid: int = Depends(current_user)):
    """The date of each casa's last bet read: which casas are behind."""
    from . import books_fresh
    return {"books": books_fresh.freshness(uid)}


@router.post("/api/books/order")
async def books_order(body: dict, uid: int = Depends(current_user)):
    """How a casa's history is ordered: by placed (realización) or settled (finalización)."""
    from . import books_fresh
    if not books_fresh.set_order(uid, str(body.get("book") or ""), body.get("mode")):
        raise HTTPException(400, "Casa o modo no válidos.")
    return {"books": books_fresh.freshness(uid)}


@router.post("/api/books/copied")
async def books_copied(body: dict, uid: int = Depends(current_user)):
    """How far a casa has been read, set by hand: «Al día» (now: read, nothing new) or
    a date and time ("YYYY-MM-DD HH:MM" or "YYYY-MM-DDTHH:MM")."""
    from . import books_fresh
    from datetime import datetime
    at = str(body.get("at") or "").strip().replace("T", " ")[:16] or None
    if at:
        try:
            datetime.strptime(at, "%Y-%m-%d %H:%M")
        except ValueError:
            raise HTTPException(400, "Fecha no válida.")
    if not books_fresh.copied(uid, [str(body.get("book") or "")], at):
        raise HTTPException(400, "Casa no válida.")
    return {"books": books_fresh.freshness(uid)}


# ── casas: one page each ────────────────────────────────────────────────

@router.get("/api/casas")
async def casas_list(uid: int = Depends(current_user)):
    from . import casas
    return casas.overview(uid)


@router.get("/api/casa")
async def casa_page(name: str = "", uid: int = Depends(current_user)):
    from . import casas
    r = casas.detail(uid, name)
    if r is None:
        raise HTTPException(404, "Esa casa no existe.")
    return r


@router.post("/api/casa/moves")
async def casa_moves(body: dict, uid: int = Depends(current_user)):
    """Deposits and withdrawals of a casa: pasted from its history (`text`,
    read by the AI) or one typed by hand (kind, amount, date)."""
    from . import casas
    name = str(body.get("name") or "")
    if not casas.key(name):
        raise HTTPException(400, "Falta la casa.")
    text = str(body.get("text") or "").strip()
    if text:
        try:
            items = await casas.read_moves(text)
        except ExtractError as e:
            raise HTTPException(502, "No he podido leerlo: %s" % e)
    else:
        items = [{k: body.get(k) for k in ("kind", "amount", "date", "method", "note")}]
    async with undo.action(uid, "web"):
        added, dup, bad = casas.add_moves(uid, name, items)
        if added:
            undo.label("%s: %d movimiento%s de dinero" % (casas.book_name(name), len(added), "" if len(added) == 1 else "s"))
    if not text and bad:
        raise HTTPException(400, "Pon el tipo, un importe y una fecha válida.")
    return {"added": len(added), "repeated": dup, "skipped": bad, "read": len(items),
            "casa": casas.detail(uid, name)}


@router.delete("/api/casa/moves/{move_id}")
async def casa_move_delete(move_id: int, name: str = "", uid: int = Depends(current_user)):
    from . import casas
    if not casas.delete_move(uid, move_id):
        raise HTTPException(404, "Ese movimiento ya no está.")
    return {"casa": casas.detail(uid, name) if name else None}


@router.post("/api/casa/balance")
async def casa_balance(body: dict, uid: int = Depends(current_user)):
    """The balance the casa shows now (null: forget it)."""
    from . import casas
    name = str(body.get("name") or "")
    amount = body.get("amount")
    try:
        amount = None if amount in (None, "") else float(str(amount).replace(",", "."))
    except ValueError:
        raise HTTPException(400, "Saldo no válido.")
    if amount is not None and amount < 0:
        raise HTTPException(400, "Saldo no válido.")
    try:
        casas.set_balance(uid, name, amount)
    except ValueError:
        raise HTTPException(400, "Falta la casa.")
    return {"casa": casas.detail(uid, name)}


# ── suscripciones: lo que cuesta cada tipster ───────────────────────────

@router.get("/api/subs")
async def subs_list(uid: int = Depends(current_user)):
    from . import subs
    return subs.overview(uid)


@router.post("/api/subs")
async def subs_save(body: dict, uid: int = Depends(current_user)):
    """A new subscription, or with `id` that one changed."""
    from . import subs
    try:
        subs.save(uid, body, int(body.get("id") or 0) or None)
    except ValueError as e:
        raise HTTPException(400, str(e) if isinstance(e, subs.Bad) else "Datos no válidos.")
    return subs.overview(uid)


@router.post("/api/subs/{sub_id}/cancel")
async def subs_cancel(sub_id: int, uid: int = Depends(current_user)):
    from . import subs
    try:
        day = subs.cancel(uid, sub_id)
    except subs.Bad as e:
        raise HTTPException(400, str(e))
    return dict(subs.overview(uid), ended=day)


@router.delete("/api/subs/{sub_id}")
async def subs_delete(sub_id: int, uid: int = Depends(current_user)):
    from . import subs
    if not subs.delete(uid, sub_id):
        raise HTTPException(404, "Esa suscripción ya no está.")
    return subs.overview(uid)


@router.get("/api/stats")
async def get_stats(tipster: int = 0, month: str = "", sport: str = "", uid: int = Depends(current_user)):
    rep = stats.report(uid, tipster or None, month or None, sport or None, with_oddshub=True)
    rep["months"] = [dict(month=m, **s) for m, s in rep["months"].items()]
    return rep


# ── dispositivos con la extensión ───────────────────────────────────────

@router.get("/api/access")
async def access(uid: int = Depends(current_user)):
    return {"devices": devices.active(uid), "claude": devices.active(uid, devices.CLAUDE), "widget": _widget_url(uid) if _widget_user() == uid else None}


@router.post("/api/access/device")
async def access_device(body: dict, uid: int = Depends(current_user)):
    if not PUBLIC_URL:
        raise HTTPException(400, "Falta el dominio público de Railway (Settings → Networking → Generate Domain).")
    return {"code": ext_code(uid, body.get("name"))}


@router.post("/api/access/claude")
async def access_claude(body: dict, uid: int = Depends(current_user)):
    if not PUBLIC_URL:
        raise HTTPException(400, "Falta el dominio público de Railway (Settings → Networking → Generate Domain).")
    return {"url": PUBLIC_URL.rstrip("/") + "/mcp", "key": claude_key(uid, body.get("name") or "Claude")}


@router.post("/api/access/revoke")
async def access_revoke(body: dict, uid: int = Depends(current_user)):
    return {"revoked": devices.revoke(uid, str(body.get("id") or ""), devices.CLAUDE if body.get("claude") else devices.DEVICES)}


@router.post("/api/access/widget")
async def access_widget(uid: int = Depends(current_user)):
    """A key for the widget, or another one: the address used until now stops."""
    if _widget_user() != uid:
        raise HTTPException(400, "Define WIDGET_USER en Railway.")
    devices.new_widget(uid)
    return {"widget": _widget_url(uid)}


# ── widget del iPhone: solo totales, sin login ──────────────────────────
# El widget no puede iniciar sesión: su dirección lleva una clave (hasta que se
# crea, abierta como antes). No devuelve apuestas, tipsters ni casas: solo
# beneficio, yield y la curva resumida.

def _widget_key(uid):
    n = devices.widget_id(uid)
    return n and _sign("widget:%d:%s" % (uid, n)).rsplit(".", 1)[1][:32]


def _widget_url(uid):
    k = _widget_key(uid)
    return PUBLIC_URL.rstrip("/") + "/api/widget?k=" + k if k else ""


def _widget_user():
    env = os.environ.get("WIDGET_USER", "").strip()
    if env.isdigit():
        return int(env)
    return next(iter(ALLOWED_USERS)) if len(ALLOWED_USERS) == 1 else None


@router.get("/api/widget")
async def widget_summary(k: str = ""):
    uid = _widget_user()
    if uid is None:
        raise HTTPException(404, "Define WIDGET_USER en Railway.")
    key = _widget_key(uid)
    if key and not hmac.compare_digest(key.encode(), k.encode()):
        raise HTTPException(401, "Falta la clave: copia su dirección en la web, en Dispositivos.")
    settled, pending = stats.units(uid)
    oh_s, oh_p, _ = stats.oddshub_as_tipster(uid)       # OddsHub's bets too, as in the web's stats
    settled = sorted(settled + oh_s, key=lambda u: u["date"])
    pending = pending + oh_p
    now = now_local()
    today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    since = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    monday = (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")   # this week, from Monday

    def short(us):
        s = stats.summarize(us)
        return {"profit": s["profit"], "yield": s["yield"], "n": s["n"], "staked": s["staked"]}

    pts = [p for _, p in stats.curve(settled)]
    step = max(1, -(-len(pts) // 60))           # 60 puntos como mucho
    curve = pts[::step] + ([pts[-1]] if pts and (len(pts) - 1) % step else [])
    months = [{"month": m, "profit": s["profit"], "n": s["n"]}
              for m, s in list(stats.monthly(settled).items())[-6:]]
    return Response(content=json.dumps({
        "at": now.isoformat(timespec="seconds"),
        "total": short(settled),
        "last30": short([u for u in settled if u["date"] >= since]),
        "month": short([u for u in settled if u["date"].startswith(month)]),
        "week": short([u for u in settled if u["date"] >= monday]),
        "today": short([u for u in settled if u["date"].startswith(today)]),
        "pending": len(pending),
        "at_risk": round(sum(u["stake"] for u in pending), 2),
        "curve": curve,
        "months": months,
    }), media_type="application/json", headers={"Cache-Control": "no-store"})


@router.get("/api/export/status")
async def export_status(uid: int = Depends(current_user)):
    return service.export_status(uid)


@router.post("/api/export")
async def export(body: dict, uid: int = Depends(current_user)):
    mode = body.get("mode", "new")
    month = body.get("month") or None
    if mode not in ("new", "last", "all", "month", "newmonth") or (mode in ("month", "newmonth") and not month):
        raise HTTPException(400, "Modo no válido.")
    tipster_id = int(body.get("tipster_id") or 0) or None
    files, pending = service.build_exports(uid, mode, month, tipster_id)
    unpriced = service.missing_odds(uid)
    if not files:
        raise HTTPException(404, "No hay apuestas resueltas para exportar%s.%s" % (
            " (%d pendientes)" % pending if pending else "",
            " %d sin cuota: añádela en la pestaña Apuestas." % len(unpriced) if unpriced else ""))
    if mode in ("new", "newmonth"):
        # marked before the file is downloaded: «Deshacer» puts them back as new
        # if the download fails
        ids = [i for f in files for i in f[3]]
        db.mark_exported(uid, ids)
        undo.label("Exportadas a Bet-Analytix (%d apuesta%s)" % (len(ids), "" if len(ids) == 1 else "s"))
    head = {"X-Files": str(len(files)), "X-Pending": str(pending), "X-Unpriced": str(len(unpriced)),
            "X-Rows": str(sum(f[2] for f in files))}
    if len(files) == 1 and tipster_id:             # one tipster: its CSV, as is
        name, data, n, ids = files[0]
        return Response(data, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="%s"' % name, **head})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data, n, ids in files:
            z.writestr(name, data)
    stamp = now_local().strftime("%Y%m%d_%H%M")
    return Response(buf.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": 'attachment; filename="betanalytix_%s.zip"' % stamp, **head})
