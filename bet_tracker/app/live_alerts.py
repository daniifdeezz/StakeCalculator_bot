"""Alerts followed live: the extension (in your Chrome, with OddsHub open)
reads a match's lines at your bookmakers and Pinnacle and sends them here;
the bot posts the alert with where to bet it (EV and stake per casa) and
edits that message as the odds move, until you tap «Parar» or the extension
stops following it.

    POST /api/ext/alert    (web.py)   {key, alert, event, rows, live, until}

Each alert is a BetAlert pick, so answering its message with your bet
("40€ -12.5 @1.83 betfair") counts in its cap (staking.note_bet) as on any
other alert card.

Rows (from the extension's evmath.js): {book, market, kind, side: a|b, hdp,
odds, win, lose, push, how: exacta|modelo}. a = home / over.
"""

import hashlib
import html
import json
import logging
import re
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest, Forbidden

from . import db, edge, picks, staking
from .config import now_local

log = logging.getLogger("bettracker.live")
KEY = "ext_alert:%s"
BY_PICK = "ext_alert_pick:%d"
BY_MSG = "ext_alert_msg:%d"       # the alerts bot's message -> its pick (answers to it)
SHOW = 8                  # rows in the message
SHOW_EV = 7               # only casas with more EV than this (%), one line each
EDIT_EVERY = 60           # seconds: the time line is refreshed at least this often
WAIT_VALUE = 120          # seconds: an alert without value in your casas waits this long for it
esc = html.escape


def _load(user_id, key):
    try:
        return json.loads(db.setting(user_id, KEY % key) or "{}")
    except ValueError:
        return {}


def _save(user_id, key, st):
    db.set_setting(user_id, KEY % key, json.dumps(st))


def stop(user_id, pick_id):
    """«Parar»: the extension is told to stop on its next update."""
    key = db.setting(user_id, BY_PICK % pick_id)
    if not key:
        return False
    st = _load(user_id, key)
    st["stopped"] = True
    _save(user_id, key, st)
    return True


def _side_of_alert(alert_text):
    """(market words, side a|b) the alert is about, from edge.alert; (None, None)."""
    a = edge.alert(alert_text or "") if alert_text else None
    if not a:
        # cut by Telegram's chat list before the Pinnacle line: the market is still there
        t = alert_text or ""
        m = re.search(r"total\s+(over|under)\b", t, re.I)
        if m:
            return "totals", "a" if m.group(1).lower() == "over" else "b"
        m = re.search(r"handicap\s*([12])\b|\b(home|away)\s+(?:spread|h[aá]ndicap)", t, re.I)
        if m:
            return "spread", "a" if (m.group(1) == "1" or (m.group(2) or "").lower() == "home") else "b"
        return None, None
    if a.get("team"):
        return "team total " + a["team"], "a" if a["side"] == "over" else "b"
    if a["kind"] == "total":
        return "totals", "a" if a["side"] == "over" else "b"
    return "spread", "a" if a["side"] == "home" else "b"


def _fits(row, market, side):
    name = (row.get("market") or "").lower()
    if market is None:
        # the alert cut before its market (Telegram's chat list): the full game's
        # handicap or total, never quarters, halves or team totals
        return name in ("spread", "totals")
    # full game only ("Spread", "Totals", "Team Total Home"), not the halves or quarters
    return name == market and row.get("side") == side


def _label(row, ev):
    h = row.get("hdp")
    if row.get("kind") == "spread":
        team = ev.get("home") if row["side"] == "a" else ev.get("away")
        h = h if row["side"] == "a" else -h
        return "%s %s%s" % (team or ("Local" if row["side"] == "a" else "Visitante"), "+" if h > 0 else "", _n(h))
    what = "Más" if row["side"] == "a" else "Menos"
    extra = "" if (row.get("market") or "") == "Totals" else " (%s)" % row.get("market")
    return "%s %s%s" % (what, _n(h), extra)


def _local(iso):
    """"2026-12-19T17:00:00Z" -> "18:00" (or "sáb 18:00" another day), local time."""
    from datetime import datetime
    from .config import LOCAL_TZ
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        t = t.astimezone(LOCAL_TZ).replace(tzinfo=None) if LOCAL_TZ else t.replace(tzinfo=None)
    except (TypeError, ValueError):
        return "?"
    days = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
    return t.strftime("%H:%M") if t.date() == now_local().date() else "%s %s" % (days[t.weekday()], t.strftime("%d/%m %H:%M"))


def _n(x, d=2):
    return ("%.*f" % (d, x)).rstrip("0").rstrip(".").replace(".", ",")


SPORT_ICON = {"basketball": "🏀", "football": "⚽", "soccer": "⚽", "tennis": "🎾", "ice-hockey": "🏒",
              "american-football": "🏈", "handball": "🤾", "volleyball": "🏐"}


def _odds(x):
    return ("%.2f" % x).replace(".", ",")


def _pct(x):
    return "%s%d %%" % ("+" if x > 0 else "−" if x < 0 else "", abs(round(x * 100)))



def _bet(market, side, line, ev):
    """What to bet at that line, said plainly: «Más de 184,5» · «AEK +14,5»."""
    if market == "totals":
        return "%s de %s" % ("Más" if side == "a" else "Menos", _n(line, 2))
    if market.startswith("team total"):
        who = market[11:].strip()
        who = {"home": ev.get("home"), "away": ev.get("away")}.get(who.lower()) or who.title()
        return "%s: %s de %s" % (esc(who), "más" if side == "a" else "menos", _n(line, 2))
    team = (ev.get("home") if side == "a" else ev.get("away")) or ("Local" if side == "a" else "Visitante")
    return "%s %s%s" % (esc(team), "+" if line > 0 else "", _n(line, 2))


def _row_line(row, market, ev):
    """A casa's line from the side's view: «Más de 184,5» / «AEK +14,5»."""
    h = row.get("hdp")
    if row.get("kind") == "spread":
        h = h if row["side"] == "a" else -h
    return _bet(market, row["side"], h, ev)


def _soft_book(alert_text):
    """The casa the alert's line is at: «Total Over (179.5) Bet365» -> Bet365."""
    for m in re.finditer(r"\(\s*[-+]?\d+(?:[.,]\d+)?\s*\)\s*([A-Za-z][\w ]{0,20}?)\s*$", alert_text or "", re.M):
        if not re.match(r"pinnacle", m.group(1), re.I):
            return m.group(1).strip()
    return None


def _pin_now(body, market, side):
    """Pinnacle's main line now (the extension's reading), in the side's terms, or None."""
    p = (body.get("pin") or {}).get({"totals": "Totals", "spread": "Spread"}.get(market or "", ""))
    if not isinstance(p, dict) or p.get("hdp") is None:
        return None
    h = float(p["hdp"])
    return h if market == "totals" or side == "a" else -h


def _target(alert_text, ev, market, side, body=None):
    """«📣 Alerta: Más de 179,5 (Bet365) · Pinnacle 183» and «📌 Pinnacle ahora: Más de 189,5»:
    the line the alert came with, Pinnacle's then, and Pinnacle's now."""
    a = edge.alert(alert_text or "") if alert_text else None
    if market is None:
        return ""
    pin = a.get("pin") if a else None
    if pin is None:
        m = re.search(r"pinnacle\s*\(([-+]?\d+(?:[.,]\d+)?)\)", alert_text or "", re.I)
        pin = float(m.group(1).replace(",", ".")) if m else None
    soft = a.get("soft") if a else None
    moved = re.search(r"\bfrom\s+[-+]?\d", alert_text or "", re.I)
    pl = lambda x: ("+" if market == "spread" and x > 0 else "") + _n(x, 2)
    if moved and soft is not None and pin is not None:            # Pinnacle's own move: «from +11 to +6»
        head = "📣 Alerta: Pinnacle mueve %s → <b>%s</b>" % (_bet(market, side, soft, ev), pl(pin))
    elif soft is not None:
        book = _soft_book(alert_text)
        head = "📣 Alerta: <b>%s</b>%s%s" % (_bet(market, side, soft, ev), " (%s)" % esc(book) if book else "",
                                           " · Pinnacle <b>%s</b>" % pl(pin) if pin is not None else "")
    elif pin is not None:
        head = "📣 Alerta: %s · Pinnacle <b>%s</b>" % ("Más" if side == "a" else "Menos" if market == "totals" else
                                                      _bet(market, side, pin, ev).rsplit(" ", 1)[0], pl(pin))
    else:
        head = ""
    now = _pin_now(body or {}, market, side)
    if now is not None and (pin is None or abs(now - pin) > 1e-9):
        head += ("\n" if head else "") + "📌 Pinnacle ahora: <b>%s</b>" % pl(now)
    elif now is not None:
        head += " (sigue igual)"
    return head


def _league(alert_text, ev):
    """The league as the channel writes it (the line with the sport emoji), else OddsHub's."""
    for row in (alert_text or "").splitlines():
        if re.search("[🏀⚽🎾🏒🏈🤾🏐]", row):
            name = re.split(r"\s+(?:⏱|⏰)", re.sub("[🔴🟢🟡🏀⚽🎾🏒🏈🤾🏐\ufe0f]", "", row))[0].strip()
            if name and not re.search(r"\bvs\b|\d+:\d+", name):
                return name[:60]
    return ev.get("league") or ""


def _clock(ev):
    """The period as the channel's alert shows it: "1st Quarter" -> "1", "End of 2nd
    Quarter" -> "Fin 2", "Halftime" -> "Descanso"; a football minute ("67'") as it is."""
    c = ev.get("clock") or {}
    d = str(c.get("statusDetail") or "").strip()
    m = re.search(r"\b(\d+)(?:st|nd|rd|th)\b", d, re.I)
    if m:
        return ("Fin " if re.match(r"end\b", d, re.I) else "") + m.group(1)
    if re.search(r"half\s*-?\s*time|break|intermission", d, re.I):
        return "Descanso"
    if re.search(r"overtime|\bOT\b", d, re.I):
        return "Prórroga"
    if d:
        return d
    return str(c["period"]) if c.get("period") else ""


def _select(body):
    """-> (market, side, rows, has_line, best): the casas' lines of the alert's market
    and side (has_line: any at all), and each casa's best one over SHOW_EV."""
    alert_text = (body.get("alert") or "").strip()
    market, side = _side_of_alert(alert_text)
    rows = [r for r in body.get("rows") or [] if r.get("odds") and r.get("win") is not None]
    for r in rows:
        r["ev"] = r["win"] * r["odds"] + (r.get("push") or 0) - 1
    # each casa once: its line with most EV; the same EV (as shown): its main line there,
    # the one with over and under (home and away) closest
    pair = {}
    for r in rows:
        pair.setdefault((r["book"], r.get("market"), r.get("hdp")), {})[r.get("side")] = r["odds"]
    gap = lambda r: abs(pair[(r["book"], r.get("market"), r.get("hdp"))].get("a", 99) -
                        pair[(r["book"], r.get("market"), r.get("hdp"))].get("b", -99))
    best = {}
    for r in rows:
        if not _fits(r, market, side) or r["ev"] * 100 <= SHOW_EV:
            continue
        k = (round(r["ev"] * 100), -gap(r), r["ev"])
        if r["book"] not in best or k > best[r["book"]][0]:
            best[r["book"]] = (k, r)
    return market, side, rows, any(_fits(r, market, side) for r in rows), best


KAMBI = ("paf", "speedybet", "leovegas")     # the same platform: the same prices


def _casas(rows):
    """[(row, its casas' names)]: the same line at several Kambi casas is one."""
    out = []
    for r in rows:
        name = r["book"].replace(" ES", "")
        same = next((x for x in out if name.lower() in KAMBI and x[1][0].lower() in KAMBI and all(
            x[0].get(k) == r.get(k) for k in ("market", "side", "hdp", "odds"))), None)
        if same:
            same[1].append(name)
        else:
            out.append((r, [name]))
    return out


def compose(user_id, pick_id, body):
    """The message (HTML), shaped like the channel's: league, match, Pinnacle's
    line; then the casas with value, most EV first: casa, line @odds, EV, stake."""
    ev = body.get("event") or {}
    live = bool(body.get("live"))
    alert_text = (body.get("alert") or "").strip()
    market, side, rows, _, best = _select(body)
    mine = sorted((r for _, r in best.values()), key=lambda r: -r["ev"])
    already = sum(b["stake"] for b in staking.placed(user_id, pick_id))
    icon = next((c for c in "🏀⚽🎾🏒🏈🤾🏐" if c in alert_text), None) or SPORT_ICON.get(ev.get("sport") or "", "📡")
    home, away = esc(ev.get("home") or "?"), esc(ev.get("away") or "?")
    sc = ev.get("scores") or {}
    # 🔴: the channel closed it (Bet365 lost the difference; your casas may not have)
    head = ["%s%s %s" % ("🔴" if body.get("gone") else "🟢", icon, esc(_league(alert_text, ev)))]
    if live:
        clock = _clock(ev)
        score = "%s:%s" % (sc.get("home"), sc.get("away")) if sc.get("home") is not None else "vs"
        head.append("⏱ %s<b>%s %s %s</b>" % (esc(clock) + " · " if clock else "", home, score, away))
    else:
        head.append("⏰ %s<b>%s vs %s</b>" % (_local(ev.get("date")) + " · " if ev.get("date") else "", home, away))
    target = _target(alert_text, ev, market, side, body)
    if target:
        head.append(target)
    out = ["\n".join(head)]
    if body.get("notfound"):
        out.append("❓ No encuentro este partido en OddsHub (puede que lo llame distinto): búscalo a mano.")
    elif not mine:
        out.append("Ninguna de tus casas tiene valor en esta línea ahora mismo.")
    lines = []
    for r, books in _casas(mine)[:SHOW]:
        e = {"ev": r["ev"], "win": r["win"], "lose": r["lose"], "odds": r["odds"]}
        s = staking.stake(user_id, e, live, already)
        money = ("<b>%d €</b>" % s["eur"] if s["eur"] and not s["reason"] else
                 "<b>0 €</b> (tu mínimo es %s %%)" % _n(staking.plan(user_id)["min_ev"]) if s["reason"] == "low" else "<b>tope ✔️</b>")
        lines.append("🟢 %s · %s @%s · %s%s · %s" % (
            esc(" · ".join(books)), _row_line(r, market, ev) if market else esc(_label(r, ev)), _odds(r["odds"]),
            "≈" if r.get("how") == "modelo" else "", _pct(r["ev"]), money))
    if lines:
        out.append("\n".join(lines))
    if already:
        out.append("💰 Llevas <b>%s €</b> en esta alerta (ya descontado)" % _n(already))
    return "\n\n".join(out)


def _footer(body, stopped=False):
    until = body.get("until")
    t = now_local().strftime("%H:%M:%S")
    if stopped:
        return "<i>⏹ Parado a las %s</i>" % t
    return "<i>🔄 %s%s</i>" % (t, " · sigo hasta las %s" % esc(until) if until else "")


def keyboard(pick_id, stopped=False, separate=False):
    row = [] if stopped else [InlineKeyboardButton("⏹ Parar", callback_data="xs:%d" % pick_id)]
    if not separate:
        # in the tracker's chat, the pick's own buttons: answering this message is answering the alert
        row += [InlineKeyboardButton("✏️ Corregir", callback_data="pe:%d" % pick_id),
                InlineKeyboardButton("Borrar", callback_data="pdm:%d" % pick_id)]
    return InlineKeyboardMarkup([row]) if row else None


INBOX = "ext_inbox"           # alerts sent to the alerts bot, waiting for the extension
INBOX_MAX, INBOX_TTL = 20, 30 * 60


def looks_like_alert(text):
    """A match in it: 'A vs B', 'A v B', a score 'A 12:10 B' or a sport emoji with a market."""
    t = text or ""
    return bool(re.search(r"\S\s+(?:vs?\.?|-)\s+\S|\d{1,3}\s*:\s*\d{1,3}", t, re.I)) and \
        bool(re.search(r"over|under|m[aá]s|menos|spread|h[aá]ndicap|total|\bml\b|win|drop|[+-]\d|"
                       r"gana|empate|draw|1x2|@\s*\d", t, re.I))


def followed(user_id, title, text):
    """Is it from the channels the extension follows live (BetAlert's)? By the
    forwarded channel's name (or what that channel is saved as), else, pasted,
    by BetAlert's shape: «Pinnacle (164.0)», «Δ 4.5», «from +11.00 to +6.00»."""
    if title:
        tid = db.channel_tipster(user_id, title)
        name = (db.tipster(tid) or {}).get("name", "") if tid else ""
        return name.lower() == "betalert" or picks.guess_tipster(title) == "BetAlert"
    t = text or ""
    return picks.guess_tipster(t.split("\n", 1)[0]) == "BetAlert" or \
        bool(re.search(r"pinnacle\s*\(|\u0394\s*[\d.]|\bfrom\s+[+-]?\d[\d.]*\s+to\s+[+-]?\d", t, re.I))


def enqueue(user_id, text, follow=True):
    """An alert for the extension to look up (it asks with /api/ext/inbox):
    `follow`, followed live like the ones it reads; else only «where is it?»."""
    import json
    import time
    try:
        q = json.loads(db.setting(user_id, INBOX) or "[]")
    except ValueError:
        q = []
    now = time.time()
    q = [x for x in q if now - x.get("at", 0) < INBOX_TTL][-(INBOX_MAX - 1):]
    q.append({"text": (text or "")[:1500], "at": now, "follow": bool(follow)})
    db.set_setting(user_id, INBOX, json.dumps(q))


def take_inbox(user_id):
    """The alerts waiting (and now taken): [{text, at (ms), follow}]."""
    import json
    import time
    try:
        q = json.loads(db.setting(user_id, INBOX) or "[]")
    except ValueError:
        q = []
    if q:
        db.set_setting(user_id, INBOX, None)
    now = time.time()
    return [{"text": x["text"], "at": int(x["at"] * 1000), "follow": x.get("follow", True)}
            for x in q if now - x.get("at", 0) < INBOX_TTL]


async def where(bot, user_id, text, alert=""):
    """«Where is it?»: the extension's answer for an alert sent to the alerts bot
    from a channel it doesn't follow (casas with it, odds, EV), sent once."""
    text = (text or "").strip()[:3500]
    if not text:
        return {"ok": False, "error": "Sin texto."}
    head = (alert or "").strip().splitlines()
    full = (("<i>" + html.escape(head[0][:120]) + "</i>\n") if head else "") + html.escape(text)
    try:
        await bot.send_message(user_id, full, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
    except Forbidden:
        return {"ok": False, "error": "El bot de alertas no puede escribirte: mándale /start."}
    except BadRequest as e:
        return {"ok": False, "error": str(e)[:200]}
    return {"ok": True}


def pick_of_message(user_id, message_id):
    """The alert (pick id) of an alerts bot's message, or None."""
    v = db.setting(user_id, BY_MSG % message_id)
    return int(v) if v and v.isdigit() else None


def _pick_for(user_id, body):
    ev = body.get("event") or {}
    alert_text = (body.get("alert") or "").strip()
    tid = picks.tipster_named(user_id, "BetAlert")
    channel = (alert_text.splitlines()[0].strip()[:80] if alert_text else "") or "OddsHub"
    read = [{"home": ev.get("home"), "away": ev.get("away"), "sport": ev.get("sport")}]
    return picks.store(user_id, read, tid, channel, now_local().strftime("%Y-%m-%d %H:%M"),
                       alert_text or "%s vs %s" % (ev.get("home"), ev.get("away")))[0]


async def update(bot, user_id, body, separate=False):
    """Post or edit the alert's message, from the alerts bot (`separate`) or the
    tracker's. -> {ok, stop, pick_id[, error]}"""
    key = hashlib.sha1(str(body.get("key") or "").encode()).hexdigest()[:20]
    st = _load(user_id, key)
    if st.get("stopped"):
        return {"ok": True, "stop": True, "pick_id": st.get("pick_id")}
    if not st.get("message_id") and not body.get("notfound") and not body.get("manual"):
        # nothing sent yet: none of your casas has the alert's line -> nothing, ever;
        # it has but without value -> wait (WAIT_VALUE) for value to show up, else nothing
        # (an alert you sent to the alerts bot yourself is always answered)
        _, _, _, has_line, best = _select(body)
        if not has_line or not best:
            now = time.time()
            st.setdefault("first", now)
            give_up = not has_line or now - st["first"] >= WAIT_VALUE or body.get("final")
            st["stopped"] = bool(give_up)
            _save(user_id, key, st)
            return {"ok": True, "stop": bool(give_up), "pick_id": None,
                    "skipped": "no line" if not has_line else "no value" if give_up else None,
                    "waiting": not give_up}
    if not st.get("pick_id"):
        st["pick_id"] = _pick_for(user_id, body)
        db.set_setting(user_id, BY_PICK % st["pick_id"], key)
    pid = st["pick_id"]
    via = "alerts" if separate else "main"
    if st.get("message_id") and st.get("via", "main") != via:
        st.pop("message_id")                    # sent by the other bot: this one can't edit it
    text = compose(user_id, pid, body)
    digest = hashlib.sha1(text.encode()).hexdigest()
    done = bool(body.get("final"))
    now = time.time()
    if st.get("message_id") and digest == st.get("digest") and now - st.get("edited", 0) < EDIT_EVERY and not done:
        return {"ok": True, "stop": False, "pick_id": pid}
    full = text + "\n\n" + _footer(body, stopped=done)
    kb = keyboard(pid, done, separate)
    try:
        if st.get("message_id"):
            await bot.edit_message_text(full, chat_id=user_id, message_id=st["message_id"], parse_mode=ParseMode.HTML,
                                        reply_markup=kb, disable_web_page_preview=True)
        else:
            m = await bot.send_message(user_id, full, parse_mode=ParseMode.HTML, reply_markup=kb,
                                       disable_web_page_preview=True)
            st["message_id"], st["via"] = m.message_id, via
            if separate:
                db.set_setting(user_id, BY_MSG % m.message_id, str(pid))
    except Forbidden:                           # the alerts bot was never started
        _save(user_id, key, st)
        return {"ok": False, "stop": False, "pick_id": pid,
                "error": "abre el bot de alertas en Telegram y pulsa Iniciar"}
    except BadRequest as ex:
        if "not modified" not in str(ex).lower():
            log.warning("live alert message: %s", ex)
            if "not found" in str(ex).lower():          # the message was deleted: stop following
                st["stopped"] = True
    st.update(digest=digest, edited=now, stopped=st.get("stopped") or done)
    _save(user_id, key, st)
    return {"ok": True, "stop": bool(st.get("stopped")), "pick_id": pid}
