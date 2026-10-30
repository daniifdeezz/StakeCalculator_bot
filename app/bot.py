"""Telegram interface."""

import asyncio
import html
import io
import logging
import re

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler,
    ContextTypes, MessageHandler, TypeHandler, filters,
)

from . import db, service
from .betlogic import STATUS_ES, dedup_key, parse_date
from .config import ALLOWED_USERS, now_local
from .db import DB_PATH
from .equivalence import fit_label
from .extract import ExtractError

log = logging.getLogger(__name__)

ALBUM_WAIT = 2.5            # seconds to collect every photo of an album
LIST_MAX = 25               # bets listed in one message
MIN_TEXT_FOR_BETS = 15

RESULT_CODES = {"w": "won", "l": "lost", "v": "void", "hw": "half_won",
                "hl": "half_lost", "co": "cashout"}
MONTHS_ES = {m: i + 1 for i, m in enumerate(
    ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"])}

HELP = (
    "<b>BetTracker</b>\n\n"
    "📸 Mándame <b>capturas</b> de tus apuestas (una o un álbum) o <b>pega el historial</b> "
    "copiado de la casa (también vale un .txt). Las leo, eliges el tipster con un botón y listo.\n"
    "Si quieres, escribe algo en el pie de foto (p. ej. <i>en directo</i>, <i>ayer 21:00</i>) y lo tendré en cuenta.\n"
    "Cuando se resuelvan, mándame la captura o el historial otra vez y las actualizo.\n\n"
    "<b>Comandos</b>\n"
    "/pendientes — marcar resultados a mano\n"
    "/apuestas — últimas apuestas guardadas\n"
    "/exportar — CSV para Bet-Analytix (uno por tipster y mes). "
    "<code>/exportar todo</code>, <code>/exportar oct</code>, <code>/exportar 2026-10</code>\n"
    "/unir 12 13 — juntar apuestas en una (p. ej. EH -1 + EH empate = AH -1; "
    "Más 2.5 + Más 3 = Más 2.75)\n"
    "/separar 4 — deshacer un grupo\n"
    "/editar 12 cuota 2.10 — corregir (fecha, cuota, stake, estado, pago, seleccion, partido, tipster)\n"
    "/borrar 12 — eliminar una apuesta\n"
    "/tipsters, /nuevotipster Nombre, /borrartipster Nombre\n"
    "/resumen — beneficio por tipster\n"
    "/backup — copia de la base de datos"
)


def esc(s):
    return html.escape(str(s or ""))


def money(v):
    return ("%.2f" % v).replace(".", ",") + " €"


def fmt_bet(b, with_id=True):
    head = ("<b>#%d</b> " % b["id"] if with_id else "") + esc(
        b.get("event") or "¿partido?")
    sel = esc(b.get("selection") or b.get("market_raw") or "¿selección?")
    odds = "%.2f" % b["odds"] if b.get("odds") else "¿cuota?"
    stake = money(b["stake"]) if b.get("stake") else "¿stake?"
    line = "%s\n    %s @ %s · %s · %s" % (head, sel, odds, stake, STATUS_ES.get(b["status"], b["status"]))
    if b.get("placed_at"):
        line += "\n    📅 " + fmt_when(b["placed_at"])
    elif b.get("kickoff"):
        line += "\n    📅 " + fmt_when(b["kickoff"]) + " (fecha del partido)"
    else:
        line += "\n    📅 " + (fmt_when(b.get("created_at")) or "hoy") + " (cuando la mandaste)"
    tags = []
    if b.get("is_live"):
        tags.append("directo")
    if b.get("is_freebet"):
        tags.append("freebet")
    if b.get("group_id"):
        tags.append("grupo %d" % b["group_id"])
    if tags:
        line += " · " + ", ".join(tags)
    if b.get("needs_review") and b.get("review_reasons"):
        line += "\n    ⚠️ " + esc(b["review_reasons"])
    return line


def fmt_when(v):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?: (\d{2}:\d{2}))?", v or "")
    if not m:
        return ""
    return "%s/%s/%s" % (m.group(3), m.group(2), m.group(1)) + (" " + m.group(4) if m.group(4) else "")


def tipster_keyboard(user_id, prefix, extra_rows=()):
    tips = db.tipsters(user_id)[:8]
    rows, row = [], []
    for t in tips:
        row.append(InlineKeyboardButton(t["name"], callback_data="%s:%d" % (prefix, t["id"])))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.extend(extra_rows)
    return InlineKeyboardMarkup(rows)


async def reply(message, text, **kw):
    return await message.reply_text(text, parse_mode=ParseMode.HTML,
                                    disable_web_page_preview=True, **kw)


# ── access ──────────────────────────────────────────────────────────────

async def access_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user is None or user.id in ALLOWED_USERS:
        return
    if update.message:
        await update.message.reply_text(
            "Bot privado. Tu ID de Telegram es %d: añádelo a ALLOWED_USERS en Railway." % user.id)
    elif update.callback_query:
        await update.callback_query.answer("No autorizado")
    raise ApplicationHandlerStop


# ── ingest ──────────────────────────────────────────────────────────────

async def _process(context, chat_id, user_id, images=(), text="", source="telegram", note=""):
    status = await context.bot.send_message(chat_id, "⏳ Leyendo…")
    try:
        res = await service.ingest(user_id, images=images, text=text, source=source, note=note)
    except ExtractError as e:
        await status.edit_text("❌ No he podido leerlo: %s" % e)
        return
    except Exception:
        log.exception("ingest failed")
        await status.edit_text("❌ Error inesperado al leer. Inténtalo otra vez.")
        return
    await status.edit_text(**batch_message(user_id, res), parse_mode=ParseMode.HTML)


def batch_message(user_id, res):
    bets = [db.get_bet(user_id, i) for i in res["new"]]
    parts = []
    if bets:
        parts.append("🧾 <b>%d apuesta%s nueva%s</b>\n" % (
            len(bets), "" if len(bets) == 1 else "s", "" if len(bets) == 1 else "s"))
        parts.extend(fmt_bet(b) for b in bets[:LIST_MAX])
        if len(bets) > LIST_MAX:
            parts.append("… y %d más" % (len(bets) - LIST_MAX))
    if res["updated"]:
        parts.append("\n🔄 <b>Actualizadas</b>: " + ", ".join(
            "#%d %s → %s" % (i, STATUS_ES[o], STATUS_ES[n]) for i, o, n in res["updated"]))
    if res["dups"]:
        parts.append("♻️ %d ya estaba%s registrada%s." % (
            res["dups"], "" if res["dups"] == 1 else "n", "" if res["dups"] == 1 else "s"))
    if res["failed"]:
        parts.append("⚠️ %d parte%s no se pudo leer: vuelve a mandarla." % (
            res["failed"], "" if res["failed"] == 1 else "s"))
    if not parts:
        return {"text": "No he encontrado ninguna apuesta."}
    if not bets:
        return {"text": "\n".join(parts)}
    bid = res["batch_id"]
    parts.append("\n¿De qué tipster %s?" % ("es" if len(bets) == 1 else "son"))
    extra = [[InlineKeyboardButton("➕ Nuevo tipster", callback_data="bn:%d" % bid)]]
    last = [InlineKeyboardButton("🗑 Descartar", callback_data="bx:%d" % bid)]
    if len(bets) > 1:
        last.insert(0, InlineKeyboardButton("📝 Uno a uno", callback_data="b1:%d" % bid))
    extra.append(last)
    return {"text": "\n".join(parts),
            "reply_markup": tipster_keyboard(user_id, "bt:%d" % bid, extra)}


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if msg.photo:
        file_id, mime = msg.photo[-1].file_id, "image/jpeg"
    else:
        file_id, mime = msg.document.file_id, msg.document.mime_type or "image/jpeg"
    data = bytes(await (await context.bot.get_file(file_id)).download_as_bytearray())
    user_id, chat_id = msg.from_user.id, msg.chat_id
    caption = msg.caption or ""

    if not msg.media_group_id:
        await _process(context, chat_id, user_id, images=[(data, mime)], note=caption)
        return
    albums = context.application.bot_data.setdefault("albums", {})
    album = albums.get(msg.media_group_id)
    if album:
        album["images"].append((data, mime))
        album["note"] = album["note"] or caption      # the caption rides on one photo only
        return
    albums[msg.media_group_id] = {"images": [(data, mime)], "note": caption}

    async def flush(mgid=msg.media_group_id):
        await asyncio.sleep(ALBUM_WAIT)
        album = albums.pop(mgid)
        await _process(context, chat_id, user_id, images=album["images"], note=album["note"])
    context.application.create_task(flush())


async def on_text_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    doc = update.message.document
    raw = bytes(await (await context.bot.get_file(doc.file_id)).download_as_bytearray())
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    await _process(context, update.message.chat_id, update.message.from_user.id,
                   text=text, source="file", note=update.message.caption or "")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user_id = msg.from_user.id
    pending = context.user_data.pop("await", None)
    if pending:
        await _answer_prompt(update, context, pending)
        return
    text = msg.text or ""
    if len(text) < MIN_TEXT_FOR_BETS or not re.search(r"\d", text):
        await reply(msg, HELP)
        return
    await _process(context, msg.chat_id, user_id, text=text, source="text")


async def _answer_prompt(update, context, pending):
    msg = update.message
    user_id = msg.from_user.id
    kind = pending[0]
    value = (msg.text or "").strip()
    if kind in ("tipster_batch", "tipster_bet"):
        if not value:
            await reply(msg, "Nombre vacío; cancelado.")
            return
        tid = db.add_tipster(user_id, value)
        if kind == "tipster_batch":
            ids = db.save_batch(user_id, pending[1], tid)
        else:
            ids = db.save_batch(user_id, pending[2], tid, only_bet=pending[1])
        await reply(msg, "✅ %d guardada%s para <b>%s</b>." % (
            len(ids), "" if len(ids) == 1 else "s", esc(value)))
        await _send_suggestions(context, msg.chat_id, user_id, ids)
    elif kind == "cashout":
        amount = _num(value)
        if amount is None:
            await reply(msg, "No es un importe válido; cancelado.")
            return
        db.settle(user_id, pending[1], "cashout", amount)
        await reply(msg, "✅ #%d cerrada con cashout de %s." % (pending[1], money(amount)))


def parse_user_date(s):
    """'30/10 22:35', '30/10/2026 22:35', '30/10' or '2026-10-30 22:35' ->
    'YYYY-MM-DD[ HH:MM]'. A day/month without year is the most recent one."""
    s = s.strip()
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?(?:\s+(\d{1,2})[:.h](\d{2}))?", s)
    if not m:
        return parse_date(s)[0]
    day, month = int(m.group(1)), int(m.group(2))
    now = now_local()
    year = int(m.group(3)) if m.group(3) else now.year
    year += 2000 if year < 100 else 0
    try:
        dt = now.replace(year=year, month=month, day=day, hour=int(m.group(4) or 0),
                         minute=int(m.group(5) or 0), second=0, microsecond=0)
    except ValueError:
        return ""
    if not m.group(3) and dt > now:
        dt = dt.replace(year=year - 1)
    return dt.strftime("%Y-%m-%d %H:%M" if m.group(4) else "%Y-%m-%d")


def _num(s):
    try:
        return float(str(s).replace(",", ".").replace("€", "").strip())
    except ValueError:
        return None


# ── tipster assignment & grouping ───────────────────────────────────────

async def _send_suggestions(context, chat_id, user_id, saved_ids):
    for f, legs in service.suggest_groups(user_id, saved_ids):
        label = fit_label(f, legs[0].get("home") or "Local", legs[0].get("away") or "Visitante")
        text = ("🔗 <b>Estas %d apuestas equivalen a:</b>\n%s @ %.3f · %s\n\n%s"
                % (len(legs), esc(label), f.odds, money(f.stake),
                   "\n".join(fmt_bet(l) for l in legs)))
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Agrupar", callback_data="ga:" + "-".join(str(l["id"]) for l in legs)),
            InlineKeyboardButton("No", callback_data="gx"),
        ]])
        await context.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user_id = q.from_user.id
    data = q.data or ""
    parts = data.split(":")
    op = parts[0]
    await q.answer()

    if op == "bt":                       # whole batch -> tipster
        batch_id, tid = int(parts[1]), int(parts[2])
        ids = db.save_batch(user_id, batch_id, tid)
        t = db.tipster(tid)
        if not ids:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await q.edit_message_text(
            "✅ <b>%d guardada%s para %s</b>\n\n%s" % (
                len(ids), "" if len(ids) == 1 else "s", esc(t["name"]),
                "\n".join(fmt_bet(db.get_bet(user_id, i)) for i in ids[:LIST_MAX])),
            parse_mode=ParseMode.HTML)
        await _send_suggestions(context, q.message.chat_id, user_id, ids)
    elif op == "bn":
        context.user_data["await"] = ("tipster_batch", int(parts[1]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "bx":
        drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (int(parts[1]),))
        db.discard(user_id, [b["id"] for b in drafts])
        await q.edit_message_text("🗑 Descartadas %d apuesta(s)." % len(drafts))
    elif op == "b1":
        batch_id = int(parts[1])
        await q.edit_message_reply_markup(None)
        for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,)):
            extra = [[InlineKeyboardButton("➕ Nuevo", callback_data="tn:%d:%d" % (b["id"], batch_id)),
                      InlineKeyboardButton("🗑", callback_data="td:%d" % b["id"])]]
            await context.bot.send_message(
                q.message.chat_id, fmt_bet(b), parse_mode=ParseMode.HTML,
                reply_markup=tipster_keyboard(user_id, "tt:%d:%d" % (b["id"], batch_id), extra))
    elif op == "tt":                     # one bet -> tipster
        bet_id, batch_id, tid = int(parts[1]), int(parts[2]), int(parts[3])
        ids = db.save_batch(user_id, batch_id, tid, only_bet=bet_id)
        b = db.get_bet(user_id, bet_id)
        await q.edit_message_text(fmt_bet(b) + "\n✅ " + esc(db.tipster(tid)["name"]),
                                  parse_mode=ParseMode.HTML)
        await _send_suggestions(context, q.message.chat_id, user_id, ids)
    elif op == "tn":
        context.user_data["await"] = ("tipster_bet", int(parts[1]), int(parts[2]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "td":
        db.discard(user_id, [int(parts[1])])
        await q.edit_message_text("🗑 Descartada.")
    elif op == "ga":
        ids = [int(x) for x in parts[1].split("-")]
        try:
            gid, f, label = service.make_group(user_id, ids, allow_approx=False)
        except ValueError as e:
            await q.edit_message_text("❌ " + str(e))
            return
        await q.edit_message_text("✅ Grupo %d: <b>%s @ %.3f</b> · %s" % (
            gid, esc(label), f.odds, money(f.stake)), parse_mode=ParseMode.HTML)
    elif op == "gx":
        await q.edit_message_reply_markup(None)
    elif op == "p":                      # pending bet picked -> result buttons
        b = db.get_bet(user_id, int(parts[1]))
        if not b:
            return
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Ganada", callback_data="rs:%d:w" % b["id"]),
             InlineKeyboardButton("❌ Perdida", callback_data="rs:%d:l" % b["id"]),
             InlineKeyboardButton("↩️ Nula", callback_data="rs:%d:v" % b["id"])],
            [InlineKeyboardButton("½ Ganada", callback_data="rs:%d:hw" % b["id"]),
             InlineKeyboardButton("½ Perdida", callback_data="rs:%d:hl" % b["id"]),
             InlineKeyboardButton("💸 Cashout", callback_data="rs:%d:co" % b["id"])],
        ])
        await context.bot.send_message(q.message.chat_id, fmt_bet(b),
                                       parse_mode=ParseMode.HTML, reply_markup=kb)
    elif op == "rs":
        bet_id, status = int(parts[1]), RESULT_CODES[parts[2]]
        if status == "cashout":
            context.user_data["await"] = ("cashout", bet_id)
            await q.message.reply_text("¿Cuánto te devolvieron con el cashout? (importe total)")
            return
        db.settle(user_id, bet_id, status)
        await q.edit_message_text(fmt_bet(db.get_bet(user_id, bet_id)), parse_mode=ParseMode.HTML)


# ── commands ────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reply(update.message, HELP)


async def cmd_pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    bets = db.bets_where(user_id, "state='saved' AND status='pending'",
                         order="COALESCE(kickoff, placed_at, created_at)")
    if not bets:
        await reply(update.message, "No tienes apuestas pendientes. ✅")
        return
    rows = [[InlineKeyboardButton(
        ("#%d %s · %s" % (b["id"], b.get("selection") or "?", b.get("event") or ""))[:60],
        callback_data="p:%d" % b["id"])] for b in bets[:30]]
    await reply(update.message, "⏳ <b>%d pendiente%s</b> — toca una para marcar el resultado:"
                % (len(bets), "" if len(bets) == 1 else "s"),
                reply_markup=InlineKeyboardMarkup(rows))


async def cmd_bets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    n = int(context.args[0]) if context.args and context.args[0].isdigit() else 15
    bets = db.bets_where(user_id, "state='saved'", order="id DESC")[:min(n, LIST_MAX)]
    if not bets:
        await reply(update.message, "Aún no hay apuestas guardadas.")
        return
    await reply(update.message, "\n".join(fmt_bet(b) for b in bets))


def _parse_month(arg):
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", arg)
    if m:
        return "%s-%02d" % (m.group(1), int(m.group(2)))
    key = arg[:3].lower()
    if key in MONTHS_ES:
        now = now_local()
        month = MONTHS_ES[key]
        year = now.year if month <= now.month else now.year - 1
        return "%d-%02d" % (year, month)
    return None


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    arg = (context.args[0] if context.args else "").lower()
    mode, month = "new", None
    if arg in ("todo", "all"):
        mode = "all"
    elif arg:
        month = _parse_month(arg)
        if not month:
            await reply(update.message, "No entiendo el mes. Usa <code>/exportar oct</code> "
                                        "o <code>/exportar 2026-10</code>.")
            return
        mode = "month"
    files, pending = service.build_exports(user_id, mode, month)
    if not files:
        await reply(update.message, "No hay apuestas resueltas %s para exportar.%s" % (
            "nuevas" if mode == "new" else "en ese periodo",
            " (%d pendiente%s)" % (pending, "" if pending == 1 else "s") if pending else ""))
        return
    sent = []
    for name, data, n, ids in files:
        doc = io.BytesIO(data)
        doc.name = name
        try:
            await update.message.reply_document(document=doc, caption="%d apuesta%s" % (n, "" if n == 1 else "s"))
        except Exception:
            log.exception("export send failed")
            await reply(update.message, "⚠️ Falló el envío de %s; vuelve a ejecutar /exportar." % esc(name))
            break
        sent.extend(ids)
    if mode == "new":
        db.mark_exported(user_id, sent)
    tail = "Importa cada archivo en Bet-Analytix (uno por tipster y mes)."
    if pending:
        tail += " %d pendiente%s quedan para la próxima." % (pending, "" if pending == 1 else "s")
    await reply(update.message, tail)


EDIT_FIELDS = {"cuota": "odds", "stake": "stake", "estado": "status", "pago": "payout",
               "seleccion": "selection", "selección": "selection", "partido": "event",
               "fecha": "placed_at", "tipster": "tipster_id"}
STATUS_WORDS = {"ganada": "won", "perdida": "lost", "nula": "void", "pendiente": "pending",
                "mediaganada": "half_won", "mediaperdida": "half_lost", "cashout": "cashout"}


async def cmd_edit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    args = context.args or []
    if len(args) < 3 or not args[0].lstrip("#").isdigit() or args[1].lower() not in EDIT_FIELDS:
        await reply(update.message, "Uso: <code>/editar 12 cuota 2.10</code>\nCampos: "
                    + ", ".join(sorted(set(EDIT_FIELDS) - {"selección"})))
        return
    bet_id = int(args[0].lstrip("#"))
    b = db.get_bet(user_id, bet_id)
    if not b:
        await reply(update.message, "No existe la apuesta #%d." % bet_id)
        return
    field = EDIT_FIELDS[args[1].lower()]
    raw = " ".join(args[2:])
    if field in ("odds", "stake", "payout"):
        value = _num(raw)
        if value is None:
            await reply(update.message, "Valor numérico no válido.")
            return
    elif field == "status":
        value = STATUS_WORDS.get(raw.lower().replace(" ", "").replace("½", "media"))
        if not value:
            await reply(update.message, "Estados: " + ", ".join(STATUS_WORDS))
            return
    elif field == "placed_at":
        value = parse_user_date(raw)
        if not value:
            await reply(update.message, "Fecha no válida. Ejemplos: <code>30/10 22:35</code>, "
                                        "<code>30/10/2026 22:35</code>, <code>30/10</code>")
            return
    elif field == "tipster_id":
        value = db.add_tipster(user_id, raw)
    else:
        value = raw
    b[field] = value
    if field == "status":
        db.settle(user_id, bet_id, value, b.get("payout"))
    else:
        db.update_bet(user_id, bet_id, **{field: value, "dedup_key": dedup_key(b), "needs_review": 0})
    await reply(update.message, "✏️ " + fmt_bet(db.get_bet(user_id, bet_id)))


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    if not ids:
        await reply(update.message, "Uso: <code>/borrar 12</code>")
        return
    db.discard(update.message.from_user.id, ids)
    await reply(update.message, "🗑 Eliminada%s: %s" % ("" if len(ids) == 1 else "s",
                                                       ", ".join("#%d" % i for i in ids)))


async def cmd_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    try:
        gid, f, label = service.make_group(user_id, ids, allow_approx=True)
    except ValueError as e:
        await reply(update.message, "❌ %s\nUso: <code>/unir 12 13</code>" % esc(e))
        return
    text = "✅ Grupo %d: <b>%s @ %.3f</b> · %s" % (gid, esc(label), f.odds, money(f.stake))
    if not f.exact:
        text += ("\n<i>Aproximado: las cuotas de las patas no son iguales, así que no es un "
                 "%s puro. Al exportar se usa el beneficio real.</i>" % esc(label))
    await reply(update.message, text)


async def cmd_split(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args or []
    if not args or not args[0].isdigit():
        await reply(update.message, "Uso: <code>/separar 4</code> (número de grupo)")
        return
    n = db.ungroup(update.message.from_user.id, int(args[0]))
    await reply(update.message, "Grupo %s deshecho (%d apuestas sueltas)." % (args[0], n)
                if n else "No existe ese grupo.")


async def cmd_tipsters(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tips = db.tipsters(update.message.from_user.id)
    if not tips:
        await reply(update.message, "Sin tipsters. Crea uno con <code>/nuevotipster Nombre</code> "
                                    "o desde los botones al mandar una apuesta.")
        return
    await reply(update.message, "<b>Tipsters</b>\n" + "\n".join("• " + esc(t["name"]) for t in tips))


async def cmd_add_tipster(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = " ".join(context.args or []).strip()
    if not name:
        await reply(update.message, "Uso: <code>/nuevotipster Nombre</code>")
        return
    db.add_tipster(update.message.from_user.id, name)
    await reply(update.message, "✅ Tipster <b>%s</b> creado." % esc(name))


async def cmd_del_tipster(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = " ".join(context.args or []).strip()
    n = db.archive_tipster(update.message.from_user.id, name)
    await reply(update.message, ("Archivado <b>%s</b> (sus apuestas se conservan)." % esc(name))
                if n else "No existe ese tipster.")


async def cmd_summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    rows = service.tipster_summary(update.message.from_user.id)
    if not rows:
        await reply(update.message, "Aún no hay apuestas guardadas.")
        return
    lines = ["<b>Resumen por tipster</b>"]
    for name, n, staked, profit, pend in rows:
        yld = (profit / staked * 100) if staked else 0.0
        lines.append("• <b>%s</b>: %d resueltas · %s · yield %+.1f%%%s" % (
            esc(name), n, ("+" if profit >= 0 else "") + money(profit), yld,
            " · %d pend." % pend if pend else ""))
    await reply(update.message, "\n".join(lines))


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with open(DB_PATH, "rb") as f:
        doc = io.BytesIO(f.read())
    doc.name = "bettracker.db"
    await update.message.reply_document(document=doc, caption="Copia de seguridad")


COMMANDS = [
    ("pendientes", "Marcar resultados"), ("apuestas", "Últimas apuestas"),
    ("exportar", "CSV para Bet-Analytix"), ("unir", "Juntar apuestas (EH+EH = AH)"),
    ("separar", "Deshacer un grupo"), ("editar", "Corregir una apuesta"),
    ("borrar", "Eliminar una apuesta"), ("tipsters", "Ver tipsters"),
    ("nuevotipster", "Crear tipster"), ("borrartipster", "Archivar tipster"),
    ("resumen", "Beneficio por tipster"), ("backup", "Copia de la base de datos"),
    ("ayuda", "Cómo funciona"),
]


def build_application(token, updater=True):
    builder = Application.builder().token(token)
    if not updater:
        builder = builder.updater(None)
    app = builder.build()
    app.add_handler(TypeHandler(Update, access_gate), group=-1)
    for name, fn in [("start", cmd_start), ("ayuda", cmd_start), ("pendientes", cmd_pending),
                     ("apuestas", cmd_bets), ("exportar", cmd_export), ("editar", cmd_edit),
                     ("borrar", cmd_delete), ("unir", cmd_join), ("separar", cmd_split),
                     ("tipsters", cmd_tipsters), ("nuevotipster", cmd_add_tipster),
                     ("borrartipster", cmd_del_tipster), ("resumen", cmd_summary),
                     ("backup", cmd_backup)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo))
    app.add_handler(MessageHandler(
        filters.Document.MimeType("text/plain") | filters.Document.MimeType("text/csv")
        | filters.Document.FileExtension("txt") | filters.Document.FileExtension("csv"),
        on_text_file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app


async def publish_commands(app):
    await app.bot.set_my_commands([BotCommand(n, d) for n, d in COMMANDS])
