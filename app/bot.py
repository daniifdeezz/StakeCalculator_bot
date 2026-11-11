"""Telegram interface."""

import asyncio
import io
import logging
import re

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler,
    ContextTypes, MessageHandler, TypeHandler, filters,
)

from . import browse, db, service, stats_view, web
from .betlogic import STATUS_ES, dedup_key, parse_date
from .config import ALLOWED_USERS, PUBLIC_URL, now_local
from .db import DB_PATH
from .equivalence import fit_label
from .extract import ExtractError, chunk_text
from .ui import esc, fmt_bet, fmt_cluster, money, reply, tipster_keyboard

log = logging.getLogger(__name__)

ALBUM_WAIT = 2.5            # seconds to collect every photo of an album
LIST_MAX = 25               # bets listed in one message
MIN_TEXT_FOR_BETS = 15
# Telegram splits a long paste into several messages of up to 4096 chars that
# arrive one after another; they are joined back before reading.
PASTE_WAIT = 4.0            # seconds of silence that end a paste
PASTE_SPLIT_LEN = 3000      # a message this long may be the first piece of a paste

MONTHS_ES = {m: i + 1 for i, m in enumerate(
    ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"])}

HELP = (
    "<b>BetTracker</b>\n\n"
    "📸 Mándame <b>capturas</b> de tus apuestas (una o un álbum) o <b>pega el historial</b> "
    "copiado de la casa (también vale un .txt). Las leo, eliges el tipster con un botón y listo.\n"
    "Si quieres, escribe algo en el pie de foto (p. ej. <i>mismo partido</i>, <i>en directo</i>) y lo tendré en cuenta.\n"
    "Varias apuestas al mismo partido: si alguna no muestra el partido (Betfair lo pliega), uso el de las demás "
    "de la captura y te lo marco con ⚠️. Mejor aún: despliega «Mostrar información de selección» antes de la captura.\n"
    "Cuando se resuelvan, mándame la captura o el historial otra vez y las actualizo.\n"
    "📋 <b>Historial completo</b>: copia toda la página de Mis apuestas (p. ej. Betfair en la web) y pégala aquí "
    "aunque sea muy larga. Las que ya tengas se reconocen y no se duplican; las pendientes que ya estén "
    "resueltas se actualizan.\n\n"
    "<b>Comandos</b>\n"
    "/apuestas — buscador por páginas: toca una apuesta para verla, cambiar el resultado, "
    "el tipster o borrarla. Filtros por mes, tipster y texto\n"
    "/pendientes — solo las pendientes\n"
    "/buscar madrid — buscar por equipo, selección o competición\n"
    "/exportar — CSV para Bet-Analytix (uno por tipster y mes). "
    "<code>/exportar todo</code>, <code>/exportar oct</code>, <code>/exportar 2026-10</code>\n"
    "/unir 12 13 — juntar apuestas en una (EH -1 + EH empate = AH -1; Más 2.5 + Más 3 = Más 2.75; "
    "o varias líneas del mismo partido). Las líneas del mismo partido, tipster y mercado se unen solas\n"
    "/separar 4 — deshacer un grupo\n"
    "/editar 12 cuota 2.10 — corregir (fecha, cuota, stake, estado, pago, seleccion, partido, tipster, casa)\n"
    "/borrar 12 — eliminar una apuesta\n"
    "/tipsters, /nuevotipster Nombre, /borrartipster Nombre\n"
    "/estadisticas — beneficio, yield, racha y gráfica por tipster "
    "(<code>/estadisticas pepe</code> para uno)\n"
    "/web — enlace al panel web (importar en bloque, editar en tabla, exportar)\n"
    "/backup — copia de la base de datos\n"
    "/borrartodo — borrar todas las apuestas y empezar de cero (pide confirmación y te manda antes una copia)"
)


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

def oddshub_message(user_id, res):
    """Summary of an OddsHub import."""
    new = [db.get_bet(user_id, i) for i in res["new"]]
    lines = ["📈 <b>OddsHub</b>: %s leídas" % plural(res["rows"], "apuesta")]
    parts = []
    if res["new"]:
        parts.append("➕ %d guardada%s como <b>%s</b>" % (len(res["new"]), "" if len(res["new"]) == 1 else "s", esc(res["tipster"])))
    if res["dups"]:
        parts.append("✅ %d ya las tenías" % res["dups"])
    if res["updated"]:
        parts.append("🔄 %d con resultado actualizado" % len(res["updated"]))
    lines.append(" · ".join(parts) or "Nada nuevo.")
    clvs = [b["clv"] for b in new if b and b.get("clv") is not None]
    if clvs:
        lines.append("CLV medio de las nuevas: %+.2f%%" % (sum(clvs) / len(clvs)))
    if res.get("merged"):
        lines.append("🔗 %d unidas con otras líneas del mismo partido" % len(res["merged"]))
    lines.append("Con su casa, cuota de cierre y CLV. Van al CSV de Bet-Analytix (columna Closing) con /exportar.")
    return "\n".join(lines)


async def _process(context, chat_id, user_id, images=(), text="", source="telegram", note=""):
    from . import oddshub
    if text and not images and oddshub.looks_like(text):
        try:
            res = service.import_oddshub(user_id, text)
        except Exception:
            log.exception("oddshub import failed")
            await context.bot.send_message(chat_id, "❌ No he podido leer el CSV de OddsHub.")
            return
        await context.bot.send_message(chat_id, oddshub_message(user_id, res), parse_mode=ParseMode.HTML)
        return
    pieces = len(chunk_text(text)) if text else 0
    status = await context.bot.send_message(
        chat_id, "⏳ Leyendo el historial (%d partes, puede tardar un poco)…" % pieces
        if pieces > 1 else "⏳ Leyendo…")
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


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def render_clusters(clusters, title, limit=LIST_MAX):
    """Blocks for a list of clusters: a lone bet as its card, several bets
    as the one bet they are/will be. Stops after `limit` bets."""
    out, shown = [], 0
    for cl in clusters:
        if shown >= limit:
            out.append("… y %d más" % (sum(len(c) for c in clusters) - shown))
            break
        if len(cl) == 1:
            out.append(fmt_bet(cl[0]))
        else:
            out.append(fmt_cluster(cl, service.group_shape(cl)[1], title))
        shown += len(cl)
    return out


def batch_message(user_id, res):
    bets = [db.get_bet(user_id, i) for i in res["new"]]
    parts = []
    if res.get("history"):
        # a pasted history checks what's missing from what came in by screenshot
        known = res["dups"] + len(res["updated"])
        parts.append("📋 <b>Historial comprobado</b>: %s\n✅ %d ya la%s tenías%s · ➕ <b>%d faltaba%s</b>" % (
            plural(known + len(bets), "apuesta"), known, "" if known == 1 else "s",
            " (%d con resultado actualizado)" % len(res["updated"]) if res["updated"] else "",
            len(bets), "" if len(bets) == 1 else "n"))
        if res.get("unreadable"):
            parts.append("<i>%d plegada%s sin fecha ni partido: no se pueden comprobar. Si te falta alguna, "
                         "vuelve a sacar el historial con la extensión.</i>" % (
                             res["unreadable"], "" if res["unreadable"] == 1 else "s"))
        if res.get("older"):
            one = res["older"] == 1
            parts.append("<i>%d apuesta%s anterior%s al %s ignorada%s (fuera del rango «Desde»).</i>" % (
                res["older"], "" if one else "s", "" if one else "es",
                "/".join(reversed(res["since"].split("-"))), "" if one else "s"))
        if not bets:
            if res["failed"]:
                parts.append("⚠️ %d parte%s no se pudo leer: vuelve a pegarla." % (
                    res["failed"], "" if res["failed"] == 1 else "s"))
            else:
                parts.append("\nNo falta ninguna. 👍")
            return {"text": "\n".join(parts)}
        res = dict(res, updated=[], dups=0)            # already summarised above
        blind = sum(1 for b in bets if not b.get("event"))
        if blind:
            parts.append("⚠️ <b>%d sin partido</b>: estaban plegadas en la página. Si ya las tenías por captura, "
                         "despliégalas (o usa la extensión) y vuelve a pegar; si no, descártalas o "
                         "complétalas después." % blind)
        unpriced = sum(1 for b in bets if not b.get("odds"))
        if unpriced:
            parts.append("<i>%s la cuota (el historial no la muestra): tras elegir el tipster te la pido.</i>"
                         % ("%d no traen" % unpriced if unpriced > 1 else "1 no trae"))
    if bets:
        clusters = service.preview_clusters(user_id, res["new"])
        head = ("🧾 <b>%s</b>" % ("1 apuesta nueva" if len(bets) == 1 else "%d apuestas nuevas" % len(bets))
                if not res.get("history") else "\n<b>Las que faltaban</b>")
        if len(clusters) < len(bets):
            head += " → <b>%s en Bet-Analytix</b>\n<i>Las del mismo partido, mercado y lado se unen en una.</i>" % (
                plural(len(clusters), "apuesta"))
        parts.append(head + "\n")
        parts.extend(render_clusters(clusters, "🔗 <b>Se unirán en una</b>"))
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
    if len(clusters) > 8:
        parts.append("<i>Si son de tipsters distintos, es más cómodo asignarlos en la tabla de /web.</i>")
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
    paste = context.chat_data.setdefault("paste", {"parts": [], "ver": 0})
    if not paste["parts"] and len(text) < PASTE_SPLIT_LEN:
        if len(text) < MIN_TEXT_FOR_BETS or not re.search(r"\d", text):
            await reply(msg, HELP)
            return
        await _process(context, msg.chat_id, user_id, text=text, source="text")
        return
    # a long paste (or the rest of one): wait for the remaining pieces
    paste["parts"].append(text)
    paste["ver"] += 1
    ver, chat_id = paste["ver"], msg.chat_id

    async def flush():
        await asyncio.sleep(PASTE_WAIT)
        if paste["ver"] != ver:
            return                                     # another piece arrived meanwhile
        full = "\n".join(paste["parts"])
        paste["parts"] = []
        await _process(context, chat_id, user_id, text=full, source="text")
    context.application.create_task(flush())


async def _answer_prompt(update, context, pending):
    msg = update.message
    user_id = msg.from_user.id
    kind = pending[0]
    value = (msg.text or "").strip()
    if kind in ("tipster_batch", "tipster_bet", "tipster_cluster"):
        if not value:
            await reply(msg, "Nombre vacío; cancelado.")
            return
        tid = db.add_tipster(user_id, value)
        if kind == "tipster_batch":
            ids = db.save_batch(user_id, pending[1], tid)
        elif kind == "tipster_cluster":
            ids = _save_cluster(user_id, pending[2], pending[1], tid)
        else:
            ids = db.save_batch(user_id, pending[2], tid, only_bet=pending[1])
        if not ids:
            await reply(msg, "Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, msg.chat_id, user_id, ids, value)
    elif kind == "search":
        await browse.search_answer(msg, context, value)
    elif kind == "odds":
        odds = _num(value)
        if odds is None or odds <= 1:
            await reply(msg, "Cuota no válida (debe ser mayor que 1); cancelado.")
            return
        b = service.set_odds(user_id, pending[1], odds)
        left = db.bets_where(user_id, "state='saved' AND odds IS NULL", order="id")
        if left:
            await reply(msg, "✏️ " + fmt_bet(b) + "\n\n⚠️ Quedan %d sin cuota." % len(left),
                        reply_markup=InlineKeyboardMarkup([[odds_button(left[0])]]))
        else:
            await reply(msg, "✏️ " + fmt_bet(b) + "\n\n✅ Ya no queda ninguna sin cuota.")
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

def odds_button(b):
    return InlineKeyboardButton(("✏️ Cuota #%d %s" % (b["id"], b.get("selection") or "?"))[:64],
                                callback_data="lbo:%d" % b["id"])


def saved_view(user_id, saved_ids, tipster_name):
    """Merge the saved bets with their other lines on the same match, then
    describe the result grouped exactly as it goes to Bet-Analytix, with a
    'Separar' button per merged bet."""
    merged = service.auto_merge(user_id, saved_ids)
    clusters, seen = [], set()
    for b in (db.get_bet(user_id, i) for i in saved_ids):
        if b["group_id"]:
            if b["group_id"] in seen:
                continue
            seen.add(b["group_id"])
            clusters.append(db.bets_where(user_id, "group_id=?", (b["group_id"],)))
        else:
            clusters.append([b])
    head = "✅ <b>%s para %s</b>" % (plural(len(saved_ids), "guardada"), esc(tipster_name))
    if len(clusters) < len(saved_ids):
        head += " → <b>%s en Bet-Analytix</b>" % plural(len(clusters), "apuesta")
    body = []
    for cl in clusters:
        if len(cl) == 1:
            body.append(fmt_bet(cl[0]))
        else:
            g = db.get_group(user_id, cl[0]["group_id"])
            body.append(fmt_cluster(cl, g["label"], "🔗 <b>Unidas</b> (grupo %d)" % g["id"]))
    rows = [[InlineKeyboardButton("✂️ Separar «%s»" % label[:40], callback_data="gs:%d" % gid)]
            for gid, label, legs, kind in merged]
    unpriced = [b for b in (db.get_bet(user_id, i) for i in saved_ids) if not b.get("odds")]
    if unpriced:
        head += "\n⚠️ %s sin cuota: tócala%s para ponerla." % (
            plural(len(unpriced), "apuesta"), "" if len(unpriced) == 1 else "s")
        rows += [[odds_button(b)] for b in unpriced[:10]]
    return "\n\n".join([head] + body), (InlineKeyboardMarkup(rows) if rows else None)


async def _after_save(context, chat_id, user_id, saved_ids, tipster_name, query=None):
    """Show what was saved, grouped (editing the tipster message when there
    is one), then offer any exact Asian-line combination left."""
    text, kb = saved_view(user_id, saved_ids, tipster_name)
    if query:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)
    else:
        await context.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)
    await _send_suggestions(context, chat_id, user_id, saved_ids)


def _cluster_of(user_id, batch_id, anchor):
    """The drafts of `batch_id` that will be merged with bet `anchor`."""
    drafts = [b["id"] for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))]
    for cl in service.preview_clusters(user_id, drafts):
        if any(b["id"] == anchor for b in cl):
            return cl
    return []


def _save_cluster(user_id, batch_id, anchor, tid):
    ids = []
    for b in _cluster_of(user_id, batch_id, anchor):
        ids += db.save_batch(user_id, batch_id, tid, only_bet=b["id"])
    return ids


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

    if op == "wipe":
        if parts[1] != "yes":
            await q.edit_message_text("Cancelado: no he borrado nada.")
            return
        await context.bot.send_document(q.message.chat_id, document=_backup_doc(),
                                        caption="Copia de seguridad antes de borrar todo")
        n = db.wipe(user_id)
        await q.edit_message_text("🗑 Borradas %s. Empiezas de cero (tipsters y filtros siguen ahí)."
                                  % plural(n, "apuesta"))
        return
    if op == "bt":                       # whole batch -> tipster
        batch_id, tid = int(parts[1]), int(parts[2])
        ids = db.save_batch(user_id, batch_id, tid)
        if not ids:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid)["name"], query=q)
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
        drafts = [b["id"] for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))]
        for cl in service.preview_clusters(user_id, drafts):
            anchor = cl[0]["id"]
            extra = [[InlineKeyboardButton("➕ Nuevo", callback_data="tcn:%d:%d" % (anchor, batch_id)),
                      InlineKeyboardButton("🗑", callback_data="tcd:%d:%d" % (anchor, batch_id))]]
            text = render_clusters([cl], "🔗 <b>Se unirán en una</b>")[0]
            if len(cl) > 1:
                text += "\n\n¿De qué tipster es esta apuesta? (vale para sus %d líneas)" % len(cl)
            await context.bot.send_message(
                q.message.chat_id, text, parse_mode=ParseMode.HTML,
                reply_markup=tipster_keyboard(user_id, "tc:%d:%d" % (anchor, batch_id), extra))
    elif op == "tc":                     # one card (a bet, or the lines merged with it) -> tipster
        anchor, batch_id, tid = int(parts[1]), int(parts[2]), int(parts[3])
        ids = _save_cluster(user_id, batch_id, anchor, tid)
        if not ids:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid)["name"], query=q)
    elif op == "tcn":
        context.user_data["await"] = ("tipster_cluster", int(parts[1]), int(parts[2]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "tcd":
        legs = _cluster_of(user_id, int(parts[2]), int(parts[1]))
        db.discard(user_id, [b["id"] for b in legs])
        await q.edit_message_text("🗑 Descartada%s." % (" (%d líneas)" % len(legs) if len(legs) > 1 else ""))
    elif op == "tt":                     # one bet -> tipster
        bet_id, batch_id, tid = int(parts[1]), int(parts[2]), int(parts[3])
        ids = db.save_batch(user_id, batch_id, tid, only_bet=bet_id)
        if not ids:
            await q.edit_message_text("Ya estaba guardada o descartada.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid)["name"], query=q)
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
    elif op == "gs":                     # undo an automatic merge
        gid = int(parts[1])
        g = db.get_group(user_id, gid)
        n = db.ungroup(user_id, gid)
        if q.message.reply_markup:
            rows = [r for r in q.message.reply_markup.inline_keyboard
                    if not any(b.callback_data == q.data for b in r)]
            await q.edit_message_reply_markup(InlineKeyboardMarkup(rows) if rows else None)
        await q.message.reply_text(
            "✂️ «%s» separada en %d apuestas sueltas. No se volverán a unir solas." % (g["label"], n)
            if n and g else "Ese grupo ya no existe.")
    elif op == "gx":
        await q.edit_message_reply_markup(None)


# ── commands ────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reply(update.message, HELP)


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
    unpriced = service.missing_odds(user_id)
    note = ""
    if unpriced:
        note = ("\n\n⚠️ <b>%s sin cuota</b> no se exporta%s (el historial no la trae): %s.\n"
                "Añádela con <code>/editar %d cuota 1.85</code>, desde /apuestas o en /web; "
                "o manda su captura y se completa sola." % (
                    plural(len(unpriced), "apuesta"), "" if len(unpriced) == 1 else "n",
                    ", ".join("#%d" % b["id"] for b in unpriced[:20]) + ("…" if len(unpriced) > 20 else ""),
                    unpriced[0]["id"]))
    if not files:
        await reply(update.message, "No hay apuestas resueltas %s para exportar.%s%s" % (
            "nuevas" if mode == "new" else "en ese periodo",
            " (%d pendiente%s)" % (pending, "" if pending == 1 else "s") if pending else "", note))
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
    await reply(update.message, tail + note)


EDIT_FIELDS = {"cuota": "odds", "stake": "stake", "estado": "status", "pago": "payout",
               "seleccion": "selection", "selección": "selection", "partido": "event",
               "fecha": "placed_at", "tipster": "tipster_id", "casa": "bookmaker"}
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
    elif field == "tipster_id":
        service.set_tipster(user_id, bet_id, value)          # whole merged bet if it is one
    else:
        db.update_bet(user_id, bet_id, **{field: value, "dedup_key": dedup_key(b), "needs_review": 0})
        if b.get("group_id") and field in ("odds", "stake"):
            service.rebuild_group(user_id, b["group_id"])
    await reply(update.message, "✏️ " + fmt_bet(db.get_bet(user_id, bet_id)))


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    if not ids:
        await reply(update.message, "Uso: <code>/borrar 12</code>")
        return
    service.discard_bets(update.message.from_user.id, ids)
    await reply(update.message, "🗑 Eliminada%s: %s" % ("" if len(ids) == 1 else "s",
                                                       ", ".join("#%d" % i for i in ids)))


async def cmd_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    force = any(a.lower() in ("forzar", "force", "!") for a in (context.args or []))
    try:
        gid, f, label = service.make_group(user_id, ids, allow_approx=True, force=force)
    except service.DifferentMatch as e:
        await reply(update.message, "❓ %s\nSi son el mismo partido, únelas con: <code>/unir %s forzar</code>" % (
            esc(e), " ".join(str(i) for i in ids)))
        return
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


async def cmd_web(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not PUBLIC_URL:
        await reply(update.message, "El panel web necesita el dominio público de Railway "
                                    "(Settings → Networking → Generate Domain).")
        return
    link = web.login_link(update.message.from_user.id)
    await reply(update.message, "🌐 <a href=\"%s\">Abrir el panel web</a>\n"
                "<i>El enlace caduca en 15 minutos. La sesión dura 30 días.</i>" % esc(link))


def _backup_doc():
    with open(DB_PATH, "rb") as f:
        doc = io.BytesIO(f.read())
    doc.name = "bettracker_%s.db" % now_local().strftime("%Y-%m-%d_%H%M")
    return doc


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_document(document=_backup_doc(), caption="Copia de seguridad")


async def cmd_wipe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    n = db.count_live(update.message.from_user.id)
    if not n:
        await reply(update.message, "No tienes apuestas guardadas: ya estás de cero.")
        return
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🗑 Sí, borrar las %d" % n, callback_data="wipe:yes"),
                                InlineKeyboardButton("Cancelar", callback_data="wipe:no")]])
    await reply(update.message,
                "⚠️ <b>Borrar todas tus apuestas</b> (%s, pendientes de guardar incluidas) para empezar de cero.\n"
                "Los tipsters y los filtros se quedan. Antes de borrar te mando una copia de la base de datos "
                "por si acaso.\n<b>No se puede deshacer.</b>" % plural(n, "apuesta"), reply_markup=kb)


COMMANDS = [
    ("apuestas", "Buscador de apuestas"), ("pendientes", "Apuestas pendientes"),
    ("buscar", "Buscar por equipo o selección"),
    ("exportar", "CSV para Bet-Analytix"), ("unir", "Juntar apuestas (EH+EH = AH)"),
    ("separar", "Deshacer un grupo"), ("editar", "Corregir una apuesta"),
    ("borrar", "Eliminar una apuesta"), ("tipsters", "Ver tipsters"),
    ("nuevotipster", "Crear tipster"), ("borrartipster", "Archivar tipster"),
    ("estadisticas", "Estadísticas por tipster"), ("web", "Abrir el panel web"),
    ("backup", "Copia de la base de datos"),
    ("borrartodo", "Borrar todas las apuestas"),
    ("ayuda", "Cómo funciona"),
]


def build_application(token, updater=True):
    builder = Application.builder().token(token)
    if not updater:
        builder = builder.updater(None)
    app = builder.build()
    app.add_handler(TypeHandler(Update, access_gate), group=-1)
    for name, fn in [("start", cmd_start), ("ayuda", cmd_start), ("pendientes", browse.cmd_pending),
                     ("apuestas", browse.cmd_bets), ("buscar", browse.cmd_search), ("exportar", cmd_export), ("editar", cmd_edit),
                     ("borrar", cmd_delete), ("unir", cmd_join), ("separar", cmd_split),
                     ("tipsters", cmd_tipsters), ("nuevotipster", cmd_add_tipster),
                     ("borrartipster", cmd_del_tipster), ("estadisticas", stats_view.cmd_stats),
                     ("stats", stats_view.cmd_stats), ("resumen", stats_view.cmd_stats),
                     ("web", cmd_web),
                     ("backup", cmd_backup), ("borrartodo", cmd_wipe)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(browse.on_browse, pattern=r"^l"))
    app.add_handler(CallbackQueryHandler(stats_view.on_stats, pattern=r"^es:"))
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
