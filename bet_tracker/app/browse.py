"""Paged bet browser (/apuestas, /pendientes, /buscar), in the style of
StakeCalculator's /bets: one message that is edited in place, every bet is a
button that opens its card, and the card has the actions.

The current filter lives in context.user_data["bl"], so callback data only
carries a page number or a bet id and never hits Telegram's 64-byte limit."""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from . import db, service
from .betlogic import MONEY_EPS, norm_text, realized_profit
from .books_fresh import book_name
from .ui import RESULT_CODES, esc, fmt_bet, fmt_cluster, money

PAGE_SIZE = 8
ICON = {"pending": "⏳", "won": "✅", "lost": "❌", "void": "↩️",
        "half_won": "½✅", "half_lost": "½❌", "cashout": "💸"}
SECTIONS = {"p": "Pendientes", "f": "Resueltas", "a": "Todas"}
MONTHS_SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def bet_date(b):
    return b.get("placed_at") or b.get("kickoff") or b.get("created_at") or ""


def month_label(ym):
    y, m = ym.split("-")
    return "%s %s" % (MONTHS_SHORT[int(m) - 1], y)


def state(context, **changes):
    st = context.user_data.setdefault(
        "bl", {"sec": "a", "month": None, "tip": None, "q": None, "page": 0, "noodds": False})
    st.setdefault("noodds", False)
    st.update(changes)
    return st


def filtered(user_id, st):
    bets = db.bets_where(user_id, "state='saved'")
    if st["sec"] == "p":
        bets = [b for b in bets if b["status"] == "pending"]
    elif st["sec"] == "f":
        bets = [b for b in bets if b["status"] != "pending"]
    if st["month"]:
        bets = [b for b in bets if bet_date(b).startswith(st["month"])]
    if st["tip"]:
        bets = [b for b in bets if b["tipster_id"] == st["tip"]]
    if st.get("sport"):
        bets = [b for b in bets if b.get("sport") == st["sport"]]
    if st["q"]:
        words = norm_text(st["q"]).split()
        def hay(b):
            return norm_text(" ".join(str(b.get(k) or "") for k in (
                "event", "selection", "market_raw", "competition", "sport")))
        bets = [b for b in bets if all(w in hay(b) for w in words)]
    bets.sort(key=lambda b: (bet_date(b), b["id"]), reverse=True)
    return bets


def outside(user_id, st):
    """OddsHub's bets (kept in OddsHub, only remembered here: db.OUTSIDE), with
    the list's filters (state, month, sport, search), newest first. Not in the
    list itself (they are not edited, exported or grouped here): shown apart.
    Stake and profit in units (the export's) and, with the unit's history
    pasted from the extension, in euros."""
    import json
    from .stats import oddshub_steps
    from .unit_table import unit_at
    words = norm_text(st["q"]).split() if st.get("q") else []
    steps = oddshub_steps(user_id)
    out = []
    for b in db.bets_where(user_id, "state=?", (db.OUTSIDE,)):
        if words and not _matches(b, words):
            continue
        try:
            oh = json.loads(b.get("oh") or "{}")
        except ValueError:
            oh = {}
        status = oh.get("status") or b.get("status") or "pending"
        if (st["sec"] == "p") != (status == "pending") and st["sec"] != "a":
            continue
        when = oh.get("date") or bet_date(b)
        if st["month"] and not when.startswith(st["month"]):
            continue
        if st.get("sport") and b.get("sport") != st["sport"]:
            continue
        k = unit_at(steps, when) if steps else None
        units, profit = oh.get("stake"), oh.get("profit")
        out.append({"id": b["id"], "date": when, "event": b.get("event") or "", "selection": b.get("selection") or "",
                    "sport": b.get("sport") or "", "odds": oh.get("odds") or b.get("odds"), "units": units,
                    "status": status, "profit_u": profit, "book": b.get("bookmaker") or "",
                    "casa": book_name(b.get("bookmaker")) or "",
                    "ev": oh.get("ev"), "clv": b.get("clv"),
                    "stake": round(units * k, 2) if k and units is not None else None,
                    "profit": round(profit * k, 2) if k and profit is not None else None})
    out.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
    return out


def _matches(b, words):
    hay = norm_text(" ".join(str(b.get(k) or "") for k in (
        "event", "selection", "market_raw", "competition", "sport")))
    return all(w in hay for w in words)


def units(user_id, st):
    """What /apuestas lists: one entry per bet as it goes to Bet-Analytix — a
    merged group is ONE entry holding its lines. Filtered and newest first."""
    groups, out = {}, []
    for b in db.bets_where(user_id, "state='saved'"):
        if b.get("group_id"):
            groups.setdefault(b["group_id"], []).append(b)
        else:
            out.append({"legs": [b], "group": None})
    for gid, legs in groups.items():
        out.append({"legs": legs, "group": db.get_group(user_id, gid)})
    for u in out:
        u["date"] = min(bet_date(l) for l in u["legs"])
        u["pending"] = any(l["status"] == "pending" for l in u["legs"])
        u["profit"] = None if u["pending"] else sum(realized_profit(l) for l in u["legs"])
        u["noodds"] = any(not l.get("odds") for l in u["legs"])
    if st.get("noodds"):
        out = [u for u in out if u["noodds"]]
    if st["sec"] == "p":
        out = [u for u in out if u["pending"]]
    elif st["sec"] == "f":
        out = [u for u in out if not u["pending"]]
    if st["month"]:
        out = [u for u in out if u["date"].startswith(st["month"])]
    if st["tip"]:
        out = [u for u in out if u["legs"][0]["tipster_id"] == st["tip"]]
    if st["q"]:
        words = norm_text(st["q"]).split()
        out = [u for u in out if any(_matches(l, words) for l in u["legs"])]
    out.sort(key=lambda u: (u["date"], max(l["id"] for l in u["legs"])), reverse=True)
    return out


def unit_label(u):
    if not u["group"]:
        return button_label(u["legs"][0])
    g, d = u["group"], u["date"]
    p = u["profit"]
    icon = "⏳" if p is None else ("✅" if p > MONEY_EPS else "❌" if p < -MONEY_EPS else "↩️")
    label = "🔗%s %s%s @%.2f" % (icon, "%s/%s " % (d[8:10], d[5:7]) if len(d) >= 10 else "",
                                g["label"], g["odds"])
    if p is not None:
        label += " %+.2f" % p
    label += " (%d)" % len(u["legs"])
    if u["legs"][0].get("event"):
        label += " · " + u["legs"][0]["event"]
    return label[:64]


def group_view(user_id, gid):
    legs = db.bets_where(user_id, "group_id=? AND state='saved'", (gid,))
    g = db.get_group(user_id, gid)
    if not g or not legs:
        return None
    t = db.tipster(legs[0]["tipster_id"], user_id) if legs[0].get("tipster_id") else None
    text = fmt_cluster(legs, g["label"], "<b>Apuesta unida</b> (grupo %d)" % gid)
    text += "\n    👤 %s" % esc(t["name"] if t else "sin tipster")
    text += "\n\nEn Bet-Analytix va como <b>una sola apuesta</b>. Toca una línea para cambiar su resultado."
    rows = [[InlineKeyboardButton(button_label(l), callback_data="lb:%d" % l["id"])]
            for l in sorted(legs, key=lambda l: (l.get("line") is None, l.get("line") or 0, l["id"]))]
    if service.join_candidates(user_id, legs[0]["id"]):
        rows.append([InlineKeyboardButton("Añadir otra del mismo partido", callback_data="lj:%d" % legs[0]["id"])])
    rows.append([InlineKeyboardButton("Separar en apuestas sueltas", callback_data="lgs:%d" % gid)])
    rows.append([InlineKeyboardButton("« Volver a la lista", callback_data="lv")])
    return text, InlineKeyboardMarkup(rows)


def button_label(b):
    d = bet_date(b)
    day = "%s/%s " % (d[8:10], d[5:7]) if len(d) >= 10 else ""
    sel = b.get("selection") or b.get("market_raw") or "?"
    odds = " @%.2f" % b["odds"] if b.get("odds") else ""
    label = "%s #%d %s%s%s" % (ICON.get(b["status"], "⏳"), b["id"], day, sel, odds)
    p = realized_profit(b)
    if p is not None:
        label += " %+.2f" % p
    if b.get("event"):
        label += " · " + b["event"]
    return label[:64]


def list_view(user_id, st):
    us = units(user_id, st)
    pages = max(1, -(-len(us) // PAGE_SIZE))
    st["page"] = page = max(0, min(st["page"], pages - 1))
    shown = us[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

    title = [SECTIONS[st["sec"]]]
    if st["month"]:
        title.append(month_label(st["month"]))
    if st["tip"]:
        t = db.tipster(st["tip"], user_id)
        title.append("👤 " + (t["name"] if t else "?"))
    if st["q"]:
        title.append("🔍 «%s»" % st["q"])
    if st.get("noodds"):
        title.append("⚠️ sin cuota")
    lines = ["<b>%s</b>" % esc(" · ".join(title))]

    settled = [l for u in us if not u["pending"] for l in u["legs"]]
    pend = [l for u in us for l in u["legs"] if l["status"] == "pending"]
    stats = ["%d apuesta%s" % (len(us), "" if len(us) == 1 else "s")]
    n_grouped = sum(1 for u in us if u["group"])
    if n_grouped:
        stats[0] += " (🔗 %d unida%s)" % (n_grouped, "" if n_grouped == 1 else "s")
    if settled:
        staked = sum(b["stake"] or 0 for b in settled if not b.get("is_freebet"))
        profit = sum(realized_profit(b) for b in settled)
        stats.append("%s%s" % ("+" if profit >= 0 else "", money(profit)))
        if staked:
            stats.append("yield %+.1f%%" % (profit / staked * 100))
    if pend:
        stats.append("%s en juego" % money(sum(b["stake"] or 0 for b in pend)))
    lines.append(" · ".join(stats))
    if not us:
        lines.append("\n<i>No hay apuestas con estos filtros.</i>")
    else:
        lines.append("\nPágina %d/%d — toca una apuesta para verla o cambiarla.%s" % (
            page + 1, pages, " 🔗 = varias líneas unidas en una." if n_grouped else ""))

    rows = [[InlineKeyboardButton(unit_label(u), callback_data=(
                "lg:%d" % u["group"]["id"] if u["group"] else "lb:%d" % u["legs"][0]["id"]))]
            for u in shown]
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("‹ Anterior", callback_data="lp:%d" % (page - 1)))
        nav.append(InlineKeyboardButton("%d/%d" % (page + 1, pages), callback_data="lx"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("Siguiente ›", callback_data="lp:%d" % (page + 1)))
        rows.append(nav)
    rows.append([InlineKeyboardButton(("• " if st["sec"] == k else "") + v, callback_data="ls:" + k)
                 for k, v in SECTIONS.items()])
    rows.append([InlineKeyboardButton("Mes", callback_data="lM"),
                 InlineKeyboardButton("👤 Tipster", callback_data="lT"),
                 InlineKeyboardButton("🔍 Buscar", callback_data="lS")])
    unpriced = sum(1 for b in db.bets_where(user_id, "state='saved' AND odds IS NULL"))
    if unpriced and not st.get("noodds"):
        rows.append([InlineKeyboardButton("⚠️ Sin cuota (%d) — completar" % unpriced, callback_data="lnq")])
    if st["month"] or st["tip"] or st["q"] or st.get("noodds"):
        rows.append([InlineKeyboardButton("✖️ Quitar filtros", callback_data="lc")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def detail_view(user_id, b):
    lines = [fmt_bet(b)]
    t = db.tipster(b["tipster_id"], user_id) if b.get("tipster_id") else None
    lines.append("    👤 " + esc(t["name"] if t else "sin tipster"))
    if b.get("market_raw") and b.get("market_raw") != b.get("selection"):
        lines.append("    🏷 " + esc(b["market_raw"]))
    if b.get("competition"):
        lines.append("    🏆 " + esc(b["competition"]))
    p = realized_profit(b)
    if p is not None:
        lines.append("    💰 %s%s" % ("+" if p >= 0 else "", money(p)))
    if b.get("group_id"):
        g = db.get_group(user_id, b["group_id"])
        if g:
            lines.append("    🔗 Grupo %d: %s @ %.3f" % (g["id"], esc(g["label"]), g["odds"]))
    if b.get("exported_at"):
        lines.append("    📤 Exportada a Bet-Analytix")
    i = b["id"]
    rows = [
        [InlineKeyboardButton("Ganada", callback_data="lr:%d:w" % i),
         InlineKeyboardButton("Perdida", callback_data="lr:%d:l" % i),
         InlineKeyboardButton("Nula", callback_data="lr:%d:v" % i)],
        [InlineKeyboardButton("½ Ganada", callback_data="lr:%d:hw" % i),
         InlineKeyboardButton("½ Perdida", callback_data="lr:%d:hl" % i),
         InlineKeyboardButton("💸 Cashout", callback_data="lr:%d:co" % i)],
    ]
    if b["status"] != "pending":
        rows.append([InlineKeyboardButton("Volver a pendiente", callback_data="lr:%d:p" % i)])
    rows.append([InlineKeyboardButton("%s cuota" % ("Poner" if not b.get("odds") else "Cambiar"),
                                      callback_data="lbo:%d" % i)])
    rows.append([InlineKeyboardButton("👤 Cambiar tipster", callback_data="lbt:%d" % i),
                 InlineKeyboardButton("Borrar", callback_data="lbd:%d" % i)])
    if b.get("group_id"):
        rows.append([InlineKeyboardButton("« Volver a la apuesta unida", callback_data="lg:%d" % b["group_id"])])
    elif service.join_candidates(user_id, i):
        rows.append([InlineKeyboardButton("Unir con otra del mismo partido", callback_data="lj:%d" % i)])
    rows.append([InlineKeyboardButton("« Volver a la lista", callback_data="lv")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


def join_view(user_id, bet_id):
    b = db.get_bet(user_id, bet_id)
    rows = [[InlineKeyboardButton(label[:64], callback_data="lJ:%d:%s%d" % (bet_id, kind, target))]
            for kind, target, label in service.join_candidates(user_id, bet_id)]
    back = "lg:%d" % b["group_id"] if b.get("group_id") else "lb:%d" % bet_id
    rows.append([InlineKeyboardButton("« Volver", callback_data=back)])
    what = ("la apuesta unida «%s»" % esc(db.get_group(user_id, b["group_id"])["label"])
            if b.get("group_id") else "la #%d" % bet_id)
    return ("<b>¿Con cuál unes %s?</b>\nApuestas del mismo partido (%s). Al unirlas pasan a ser una sola "
            "apuesta en Bet-Analytix, con el tipster de la que elijas." % (what, esc(b["event"])),
            InlineKeyboardMarkup(rows))


def month_picker(user_id):
    months = sorted({bet_date(b)[:7] for b in db.bets_where(user_id, "state='saved'")
                     if len(bet_date(b)) >= 7}, reverse=True)[:18]
    rows, row = [], []
    for m in months:
        row.append(InlineKeyboardButton(month_label(m), callback_data="lmo:" + m))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Todos los meses", callback_data="lmo:0"),
                 InlineKeyboardButton("« Volver", callback_data="lv")])
    return InlineKeyboardMarkup(rows)


def tipster_picker(user_id, prefix, back):
    rows, row = [], []
    for t in db.tipsters(user_id):
        row.append(InlineKeyboardButton(t["name"], callback_data="%s:%d" % (prefix, t["id"])))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows, [InlineKeyboardButton("« Volver", callback_data=back)]


async def _edit(q, text, kb):
    try:
        await q.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb,
                                  disable_web_page_preview=True)
    except BadRequest as e:                 # same content re-rendered
        if "not modified" not in str(e).lower():
            raise


async def send_list(message, context, **changes):
    """Open the browser in a new message with the given filter changes."""
    st = state(context, **changes)
    text, kb = list_view(message.from_user.id, st)
    await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb,
                             disable_web_page_preview=True)


async def cmd_bets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_list(update.message, context, sec="a", month=None, tip=None, q=None, page=0)


async def cmd_pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_list(update.message, context, sec="p", month=None, tip=None, q=None, page=0)


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = " ".join(context.args or []).strip()
    if not q:
        context.user_data["await"] = ("search",)
        await update.message.reply_text("¿Qué buscas? (equipo, selección, competición…)")
        return
    await send_list(update.message, context, sec="a", q=q, page=0)


async def search_answer(message, context, text):
    await send_list(message, context, q=text.strip() or None, page=0)


async def on_browse(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user_id = q.from_user.id
    parts = (q.data or "").split(":")
    op = parts[0]
    await q.answer()
    st = state(context)

    if op == "lx":
        return
    if op == "lp":
        st["page"] = int(parts[1])
    elif op == "ls":
        state(context, sec=parts[1], page=0)
    elif op == "lc":
        state(context, month=None, tip=None, q=None, page=0, noodds=False)
    elif op == "lnq":
        state(context, noodds=True, sec="a", page=0)
    elif op == "lbo":
        context.user_data["await"] = ("odds", int(parts[1]))
        b = db.get_bet(user_id, int(parts[1]))
        await q.message.reply_text("Escribe la cuota de la #%d (%s), p. ej. 1.85:" % (
            b["id"], b.get("selection") or "?"))
        return
    elif op == "lmo":
        state(context, month=None if parts[1] == "0" else parts[1], page=0)
    elif op == "lti":
        state(context, tip=int(parts[1]) or None, page=0)
    elif op == "lM":
        await _edit(q, "<b>Elige un mes</b>", month_picker(user_id))
        return
    elif op == "lT":
        rows, back = tipster_picker(user_id, "lti", "lv")
        rows.append([InlineKeyboardButton("Todos los tipsters", callback_data="lti:0")] + back)
        await _edit(q, "👤 <b>Elige un tipster</b>", InlineKeyboardMarkup(rows))
        return
    elif op == "lS":
        context.user_data["await"] = ("search",)
        await q.message.reply_text("¿Qué buscas? (equipo, selección, competición…)")
        return
    elif op == "lg":
        view = group_view(user_id, int(parts[1]))
        if view:
            await _edit(q, *view)
            return
    elif op == "lj":
        await _edit(q, *join_view(user_id, int(parts[1])))
        return
    elif op == "lJ":
        bet_id, target = int(parts[1]), parts[2]
        if target[0] == "g":
            others = [l["id"] for l in db.bets_where(user_id, "group_id=?", (int(target[1:]),))]
        else:
            others = [int(target[1:])]
        try:
            # the picked target comes first: its tipster wins
            # picked from the list of bets on that match: no second question
            gid, f, label = service.make_group(user_id, others + [bet_id], allow_approx=True,
                                               align_tipster=True, force=True)
        except ValueError as e:
            await _edit(q, esc(str(e)), InlineKeyboardMarkup(
                [[InlineKeyboardButton("« Volver", callback_data="lb:%d" % bet_id)]]))
            return
        await _edit(q, *group_view(user_id, gid))
        return
    elif op == "lgs":
        g = db.get_group(user_id, int(parts[1]))
        n = db.ungroup(user_id, int(parts[1]))
        text, kb = list_view(user_id, st)
        note = ("«%s» separada en %d apuestas sueltas (no se volverán a unir solas).\n\n"
                % (esc(g["label"]), n)) if g and n else ""
        await _edit(q, note + text, kb)
        return
    elif op in ("lb", "lr", "lbt", "lbs", "lbd", "lbD"):
        bet_id = int(parts[1])
        b = db.get_bet(user_id, bet_id)
        if not b or b["state"] != "saved":
            await _edit(q, "Esa apuesta ya no existe.", InlineKeyboardMarkup(
                [[InlineKeyboardButton("« Volver a la lista", callback_data="lv")]]))
            return
        if op == "lr":
            code = parts[2]
            if code == "co":
                context.user_data["await"] = ("cashout", bet_id)
                await q.message.reply_text("¿Cuánto te devolvieron con el cashout? (importe total)")
                return
            db.settle(user_id, bet_id, "pending" if code == "p" else RESULT_CODES[code])
            b = db.get_bet(user_id, bet_id)
        elif op == "lbt":
            rows, back = tipster_picker(user_id, "lbs:%d" % bet_id, "lb:%d" % bet_id)
            rows.append(back)
            await _edit(q, fmt_bet(b) + "\n\n👤 <b>¿De qué tipster es?</b>", InlineKeyboardMarkup(rows))
            return
        elif op == "lbs":
            service.set_tipster(user_id, bet_id, int(parts[2]))
            b = db.get_bet(user_id, bet_id)
        elif op == "lbd":
            await _edit(q, fmt_bet(b) + "\n\n<b>¿Seguro que la borras?</b>", InlineKeyboardMarkup([[
                InlineKeyboardButton("Sí, borrar", callback_data="lbD:%d" % bet_id),
                InlineKeyboardButton("No", callback_data="lb:%d" % bet_id)]]))
            return
        elif op == "lbD":
            service.discard_bets(user_id, [bet_id])
            text, kb = list_view(user_id, st)
            await _edit(q, "Borrada la #%d.\n\n%s" % (bet_id, text), kb)
            return
        text, kb = detail_view(user_id, b)
        await _edit(q, text, kb)
        return
    # "lv" and every filter change fall through to the list
    text, kb = list_view(user_id, st)
    await _edit(q, text, kb)
