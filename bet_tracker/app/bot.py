"""Telegram interface."""

import asyncio
import functools
import io
import logging
import os
import re
import sqlite3
import tempfile
import time
import unicodedata
import zipfile
import difflib
from datetime import datetime, timedelta

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler,
    ContextTypes, MessageHandler, TypeHandler, filters,
)

from . import browse, db, edge, picks, service, staking, stats_view, undo, web
from .betlogic import BOOK_IN_TEXT, BOOK_ALIASES, STATUS_ES, dedup_key, parse_date, split_reasons
from .config import ALERTS_BOT_TOKEN, ALLOWED_USERS, BACKUP_HOUR, LOCAL_TZ, PUBLIC_URL, now_local
from .db import DB_PATH
from .equivalence import fit_label
from .extract import BET_START, ExtractError, chunk_text, extract_picks
from .ui import esc, fmt_bet, fmt_cluster, fmt_when, money, reply, tipster_keyboard

log = logging.getLogger(__name__)

ALBUM_WAIT = 2.5            # seconds to collect every photo of an album
LIST_MAX = 25               # bets listed in one message
MIN_TEXT_FOR_BETS = 15
# Telegram splits a long paste into several messages of up to 4096 chars that
# arrive one after another; they are joined back before reading.
PASTE_WAIT = 4.0            # seconds of silence that end a paste
NOTE_WAIT = 2.5             # a short text may be the comment of a forward that follows it
FWD_WAIT = 45              # a line written while a forward is read waits for its pick this long
NOTE_MAX = 160             # a pick written on one line, with its tipster
PASTE_SPLIT_LEN = 3000      # a message this long may be the first piece of a paste

# What only a bet you placed has, never a tipster's pick: money ("10€", "10 e",
# "10eur", "20 euros", "10 pavos"), a result, or the bookmaker you placed it at.
MONEY = re.compile(r"€|\d\s*(?:e|eur|euros?|pavos|lereles)\b|\beur(?:os?)?\b", re.I)
RESULT = re.compile(r"\b(?:ganad[ao]|perdid[ao]|nul[ao]|void|anulad[ao]|reembolsad[ao]|cash\s*-?\s*out)\b|[✅❌]", re.I)


def placed_bet_hint(text):
    """The words that make a short line your own bet rather than a pick."""
    return bool(MONEY.search(text or "") or RESULT.search(text or "") or BOOK_IN_TEXT.search(text or ""))


def typed_by_hand(text):
    """A few lines written in the chat, not a history copied from a website."""
    lines = [l for l in (text or "").splitlines() if l.strip()]
    return (0 < len(lines) <= 20 and "\t" not in text and all(len(l) <= 160 for l in lines)
            and not any(BET_START.search(l) for l in lines))

MONTHS_ES = {m: i + 1 for i, m in enumerate(
    ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"])}

def _user_of(args):
    for a in args:
        u = getattr(a, "effective_user", None) or getattr(a, "from_user", None)
        if getattr(u, "id", None):
            return u.id
    return None


def tracked(fn):
    """Whatever the handler changes is recorded as one action (undoable)."""
    @functools.wraps(fn)
    async def run(*args, **kw):
        async with undo.action(_user_of(args), "bot"):
            return await fn(*args, **kw)
    return run


HELP = (
    "<b>Picks</b>: lo que publican tus tipsters. Reenvíame el mensaje del canal o, si no se puede, "
    "la captura con el pie <code>pick Betinum</code>. O escríbelo sin más, con el tipster al final: "
    "<code>asia lions -2.5 sus tg</code>.\n\n"
    "<b>Apuestas</b>: lo que tú apuestas. Pega el historial o manda capturas; las que coinciden "
    "con un pick se guardan con un toque. O escríbela con el importe y la casa: "
    "<code>Betis over 2.5 a 1.90 10€ b365</code>.\n\n"
    "¿Cogiste otro mercado que el del pick? Al reenviarlo, añade un comentario con lo que cogiste: "
    "<code>over local</code>, <code>Real Madrid gana 1.70</code>…\n\n"
    "Alertas de línea de BetAlert: tras reenviarla, manda lo que cogiste (<code>over 3.5 @1.6</code>) "
    "y te calculo la ventaja estimada frente a la línea de Pinnacle; con su cuota sin margen, más fina: "
    "<code>over 3.5 @1.6 pin 1.92</code>, o la de otra línea: <code>over 3.5 @1.6 pin o5.5 1.85</code>. "
    "Si la alerta se ha quedado atrás, añade el marcador de cuando apostaste (local primero) y, si quieres, el reloj: "
    "<code>away +30.5 @1.80 14:9 q2 5:00</code>, <code>over 2.5 @1.9 1-0 70'</code>: muevo la línea de Pinnacle "
    "con lo que se ha marcado desde la alerta. Debajo te digo cuánto meter (Kelly, más en late prematch "
    "que en directo, con tope según el EV): ajústalo con /stake. Respondiendo a la tarjeta solo con otra cuota "
    "(<code>1.83</code>) lo recalculo. El tope es por alerta: lo que ya le has metido (respóndele con tu apuesta, "
    "<code>40€ -12.5 @1.83 betfair</code>) cuenta, y otra línea u otra casa (<code>-13.5 @1.95</code>) "
    "solo recibe lo que falta hasta el tope.\n\n"
    "¿Lo he leído mal? Toca <b>✏️ Corregir</b> en la tarjeta (o respóndele) y escríbelo bien: "
    "lo que escribas sustituye a lo leído.\n\n"
    "Revisa y corrige en /web. Cualquier cambio se deshace con /deshacer.\n\n"
    "/estadisticas · /picks · /exportar"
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
    """Summary of an OddsHub import: its bets are only remembered, not kept."""
    lines = ["<b>OddsHub</b>: %s leídas" % plural(res["rows"], "apuesta")]
    parts = []
    if res["new"]:
        parts.append("%d nueva%s" % (len(res["new"]), "" if len(res["new"]) == 1 else "s"))
    known = res["dups"] + len(res["updated"])
    if known:
        parts.append("%d ya las conocía" % known)
    lines.append(" · ".join(parts) or "Nada nuevo.")
    if res.get("claimed"):
        n = len(res["claimed"])
        lines.append("%s que esperaba%s tipster era%s de OddsHub." % (
            plural(n, "apuesta"), "" if n == 1 else "n", "" if n == 1 else "n"))
    return "\n".join(lines)


_READ_LOCKS = {}                 # user id -> asyncio.Lock: that user's reads, one after another


async def _process(context, chat_id, user_id, images=(), text="", source="telegram", note=""):
    from . import oddshub, unit_table
    if text and not images and unit_table.looks_like(text):      # the unit's history, from the extension
        try:
            unit_table.save(user_id, unit_table.parse(text))
        except ValueError as e:
            await context.bot.send_message(chat_id, "No he guardado nada: %s. Cópialo otra vez de la extensión "
                                           "y pégalo tal cual." % esc(str(e)))
            return
        await context.bot.send_message(chat_id, stats_view.unit_table_text(user_id, saved=True),
                                       parse_mode=ParseMode.HTML)
        return
    if text and not images and oddshub.looks_like(text):
        try:
            async with undo.action(user_id, "bot"):
                res = service.import_oddshub(user_id, text)
        except Exception:
            log.exception("oddshub import failed")
            await context.bot.send_message(chat_id, "No he podido leer el CSV de OddsHub.")
            return
        await context.bot.send_message(chat_id, oddshub_message(user_id, res), parse_mode=ParseMode.HTML)
        _later_doubts(context, chat_id, user_id)
        return
    pieces = len(chunk_text(text)) if text else 0
    reading = ("Leyendo el historial (%d partes)…" % pieces if pieces > 1 else "Leyendo…")
    lock = _READ_LOCKS.setdefault(user_id, asyncio.Lock())
    busy = lock.locked()
    status = await context.bot.send_message(
        chat_id, "En cola: primero termino lo anterior." if busy else reading)
    mid = getattr(status, "message_id", None)
    if mid:
        db.reading_start(chat_id, mid)
    try:
        # one read at a time per user (two histories sent together are read in
        # turn, so the second sees what the first stored); the bot keeps
        # answering everything else meanwhile (concurrent updates)
        async with lock:
            if busy:
                await status.edit_text(reading)
            await _read_and_answer(context, status, chat_id, user_id, images, text, source, note)
    finally:
        if mid:
            db.reading_end(chat_id, mid)
    _later_doubts(context, chat_id, user_id)


def _later_doubts(context, chat_id, user_id):
    """After bets or picks come in: names in doubt looked up on the web, in
    the background."""
    app = getattr(context, "application", None)
    if app is not None and getattr(context, "bot", None) is not None:
        app.create_task(_check_doubts(context, chat_id, user_id))


_DOUBT_LOCKS = {}
_DOUBT_SAID = {}            # user -> (message, when): the same one twice in a row is not sent again


async def _check_doubts(context, chat_id, user_id):
    # one check at a time per user (a pick and a bet together started two, and both said «Te dejo 1 duda»)
    lock = _DOUBT_LOCKS.setdefault(user_id, asyncio.Lock())
    async with lock:
        await _check_doubts_now(context, chat_id, user_id)


async def _check_doubts_now(context, chat_id, user_id):
    from . import doubts
    try:
        r = await doubts.check(user_id, saving=lambda: undo.action(user_id, "bot"))
    except Exception:
        log.exception("doubts check failed")
        return
    if not r["asked"] and not r.get("joined"):
        return
    lines = []
    if r.get("joined"):
        # apuestas que ya tenías guardadas esperando tipster (no lo que acabas de mandar): cuáles y con qué
        said = r.get("joined_lines") or ["#%d" % i for i in r["joined"]]
        lines.append("🤖 Repasando las apuestas que tenías sin tipster, la IA ha visto que %s la misma que otra "
                     "(un signo, una línea o un nombre distinto) y %s:\n%s\n"
                     "Si alguna está mal: /web → Deshacer." % (
                         "esta era" if len(said) == 1 else "estas eran",
                         "la ha unido" if len(said) == 1 else "las ha unido",
                         "\n".join("• " + s for s in said)))
    if r["saved"] and r["asked"]:
        lines.append("🔎 He buscado en internet nombres de equipos que no coincidían: %s %s." % (
            "guardada" if len(r["saved"]) == 1 else "guardadas", ", ".join("#%d" % i for i in r["saved"])))
    if r["left"]:
        lines.append("❓ %s en la pestaña «Dudas» de /web: no tengo claro si son los mismos equipos." % (
            "Te dejo 1 duda" if r["left"] == 1 else "Te dejo %d dudas" % r["left"]))
    if lines:
        text = "\n".join(lines)
        said = _DOUBT_SAID.get(user_id)
        if said and said[0] == text and time.monotonic() - said[1] < 120 and not r.get("joined"):
            return
        _DOUBT_SAID[user_id] = (text, time.monotonic())
        await context.bot.send_message(chat_id, text)


async def _read_and_answer(context, status, chat_id, user_id, images, text, source, note):
    try:
        res = await service.ingest(user_id, images=images, text=text, source=source, note=note)
    except ExtractError as e:
        if source == service.TYPED and text.strip():
            async with undo.action(user_id, "bot"):
                n = len(service.keep_unread(user_id, text))
            await status.edit_text("No he podido leerlo (%s). Lo he dejado en /web, en «Por guardar» "
                                   "(%s sin leer): complétal%s allí o vuelve a mandarlo." % (
                                       e, plural(n, "apuesta"), "a" if n == 1 else "as"))
            return
        await status.edit_text("No he podido leerlo: %s" % e)
        return
    except Exception:
        log.exception("ingest failed")
        await status.edit_text("Error inesperado al leer. Inténtalo otra vez.")
        return
    if images and not text.strip() and not (res["new"] or res["updated"] or res["dups"] or res["failed"]
                                            or res.get("waiting")):
        if await _photo_pick(context, status, chat_id, user_id, images):
            return
    await status.edit_text(**batch_message(user_id, res), parse_mode=ParseMode.HTML)
    for book, example in (res.get("ask_hcap") or {}).items():
        await context.bot.send_message(chat_id, parse_mode=ParseMode.HTML, **hcap_question(book, example))


async def _photo_pick(context, status, chat_id, user_id, images):
    """A screenshot with no placed bet in it may be a tipster's pick (a capture
    of the channel's message, an unplaced slip): kept as a pick, its tipster
    taken from the channel name at the top ("PREMIUM - BETINUM") or asked.
    False if there is no pick either."""
    try:
        read = [p for p in await extract_picks(images=images) if p.get("home")]
    except Exception as e:
        log.warning("pick not read: %s", e)
        return False
    if not read:
        return False
    source = next((" ".join(p["source"].split()) for p in read if (p.get("source") or "").strip()), None)
    async with undo.action(user_id, "bot"):
        tid = picks.tipster_of_channel(user_id, source) if source else None
        ids = picks.store(user_id, read, tid, source, now_local().strftime("%Y-%m-%d"), "", dated=True)
    m = pick_message(user_id, db.get_pick(user_id, ids[0]), extra=[db.get_pick(user_id, i) for i in ids[1:]])
    m["text"] = "No es una apuesta hecha: lo guardo como pick.\n\n" + m["text"]
    await status.edit_text(parse_mode=ParseMode.HTML, **m)
    await _offer_waiting(context, chat_id, user_id, ids)
    return True


# ── how each bookmaker's handicap works ─────────────────────────────────

def hcap_question(book, example=""):
    """Asked once per bookmaker, the first time a whole-line handicap
    ("Real Madrid -1") comes from it."""
    return {"text": ("<b>%s</b>%s\n¿Cómo es su hándicap de línea entera?\n"
                     "• <b>3 opciones</b> (hay empate): «-1» gana solo por 2 o más, como -1.5\n"
                     "• <b>Asiático</b>: si gana por 1, se devuelve\n"
                     "<i>Te lo pregunto solo esta vez para esta casa (cámbialo con /handicap).</i>") % (
                         esc(book), ": «%s»" % esc(example) if example else ""),
            "reply_markup": InlineKeyboardMarkup([[
                InlineKeyboardButton("3 opciones (-1 = -1.5)", callback_data=("hc:e:" + book)[:64]),
                InlineKeyboardButton("Asiático", callback_data=("hc:a:" + book)[:64])]])}


def handicap_view(user_id):
    rules = dict(service.HCAP_PRESETS, **db.book_rules(user_id))
    pending = service.unknown_hcap_books(user_id)
    lines = ["<b>Hándicap de línea entera por casa</b>"]
    kb = []
    for book in sorted(set(rules) | set(pending)):
        rule = rules.get(book)
        lines.append("• <b>%s</b>: %s" % (esc(book), "3 opciones (-1 = -1.5)" if rule == "euro"
                                           else "asiático" if rule == "asian" else "sin decir"))
        kb.append([InlineKeyboardButton("%s: 3 opciones" % book[:20], callback_data=("hc:e:" + book)[:64]),
                   InlineKeyboardButton("%s: asiático" % book[:20], callback_data=("hc:a:" + book)[:64])])
    lines.append("\n<i>Con «3 opciones», «Real Madrid -1» se guarda como -1.5 y «Empate (-1)» como el "
                 "europeo: juntos son el asiático -1. Cambiar a asiático no deshace lo ya corregido.</i>")
    return {"text": "\n".join(lines), "reply_markup": InlineKeyboardMarkup(kb)}


async def cmd_handicap(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reply(update.message, **handicap_view(update.message.from_user.id))


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def pick_tag(user_id, s):
    """'pick de Gamester' / 'pick de BetAlert · Divergence LIVE Hard' / '¿pick de Gamester o BetAlert?'"""
    if not s:
        return ""
    names = [(db.tipster(t, user_id) or {}).get("name", "?") for t in s["others"]]
    if s.get("other_market"):
        return "¿pick de %s? (otro mercado)" % esc(names[0])
    if not s["sure"]:
        return "¿pick de %s?" % esc(" o ".join(names))
    ch = s.get("channel")
    return "pick de <b>%s</b>%s" % (esc(names[0]), " · " + esc(ch) if ch and names[0].lower() not in ch.lower() else "")


def render_clusters(clusters, title, limit=LIST_MAX, tags=None):
    """Blocks for a list of clusters: a lone bet as its card, several bets
    as the one bet they are/will be. Stops after `limit` bets. `tags`: a
    line to add under a bet (bet id -> text), e.g. the tipster of its pick."""
    tags = tags or {}
    out, shown = [], 0
    for cl in clusters:
        if shown >= limit:
            out.append("… y %d más" % (sum(len(c) for c in clusters) - shown))
            break
        if len(cl) == 1:
            block = fmt_bet(cl[0])
        else:
            block = fmt_cluster(cl, service.group_shape(cl)[1], title)
        tag = next((tags[b["id"]] for b in cl if tags.get(b["id"])), "")
        out.append(block + ("\n    " + tag if tag else ""))
        shown += len(cl)
    return out


def recognised(user_id, clusters):
    """[(cluster, suggestion)] for the clusters a pick explains: the
    suggestion of any of its lines, a sure one first."""
    flat = [b for cl in clusters for b in cl]
    sugg = picks.suggestions(user_id, flat)
    out = []
    for cl in clusters:
        found = [sugg[b["id"]] for b in cl if b["id"] in sugg]
        if found:
            out.append((cl, next((x for x in found if x["sure"]), found[0])))
    return out


# From this many bets (as they go to Bet-Analytix) a read is answered with a
# short summary and a viewer, one bet at a time, instead of the whole list.
COMPACT_FROM = 4


def _issues(cl):
    """What the user must check in this bet before saving it."""
    out = []
    for b in cl:
        if not b.get("event"):
            out.append("sin partido")
        if not b.get("odds"):
            out.append("sin cuota")
        out += split_reasons(b)[0]
    return list(dict.fromkeys(out))


def _oddshub_tid(user_id):
    from . import oddshub
    return db.add_tipster(user_id, oddshub.TIPSTER)


def _pick_tipsters(user_id):
    """The tipsters to offer for a bet: yours, without OddsHub (it has its own button)."""
    return [t for t in db.tipsters(user_id) if t["name"].lower() != db.OUTSIDE][:9]


def web_row(user_id):
    """«Revisar en la web» (a login link, valid 15 min) and «Deshacer»."""
    row = [InlineKeyboardButton("Deshacer", callback_data="udl")]
    if PUBLIC_URL:
        row.insert(0, InlineKeyboardButton("Abrir en la web", url=web.login_link(user_id)))
    return row


def compact_message(user_id, res, ids, bets, clusters):
    """What happened with a long read, in a few lines; the bets themselves
    are looked at one by one with «Ver una a una»."""
    waiting = res.get("waiting") or []
    new_n = len(res["new"])
    rec = dict((cl[0]["id"], s) for cl, s in recognised(user_id, clusters))
    sure, unsure, other_mk = {}, 0, 0
    for cl in clusters:
        s = rec.get(cl[0]["id"])
        if s and s["sure"]:
            name = (db.tipster(s["tipster_id"], user_id) or {}).get("name", "?")
            sure[name] = sure.get(name, 0) + 1
        elif s and s.get("other_market"):
            other_mk += 1
        elif s:
            unsure += 1
    n_sure = sum(sure.values())
    unknown = len(clusters) - n_sure - unsure - other_mk
    issues = sum(1 for cl in clusters if _issues(cl))
    known = res["dups"] + len(res["updated"])
    n = lambda k, one, many: "%d %s" % (k, one if k == 1 else many)
    lines = []
    if not res.get("left"):                            # what is left of a list: no counts again
        if res.get("history"):
            lines.append("<b>Historial: %s</b>" % n(known + new_n, "apuesta", "apuestas"))
        if known:
            who = ", ".join("%s %d" % (esc(k), v) for k, v in (res.get("known") or {}).items())
            lines.append("%s%s%s." % (n(known, "ya la tenías", "ya las tenías"), " (%s)" % who if who else "",
                                      ", %s" % n(len(res["updated"]), "con resultado nuevo", "con resultado nuevo")
                                      if res["updated"] else ""))
        lines.append("")
    lines.append("<b>%d por guardar</b>%s" % (
        len(clusters), " <i>(%d líneas unidas por partido)</i>" % len(bets) if len(bets) > len(clusters) else ""))
    old = len([i for i in waiting if i not in res["new"]]) if not res.get("left") else 0
    if old:
        lines.append("%d de antes, aún sin tipster" % old)
    for name, k in sure.items():
        lines.append("%d de %s, por su pick" % (k, esc(name)))
    if unsure:
        lines.append("%s: revisa de quién son" % n(unsure, "dudosa", "dudosas"))
    if other_mk:
        lines.append("%d con pick del partido en otro mercado" % other_mk)
    if unknown:
        lines.append("%d sin pick" % unknown)
    if issues:
        lines.append("⚠️ %d a revisar" % issues)
    if res["failed"]:
        lines.append("\n%s: vuelve a mandarla." % n(res["failed"], "parte no se pudo leer", "partes no se pudieron leer"))
    if res.get("unreadable"):
        lines.append("<i>%s sin fecha ni partido: no se pueden comprobar.</i>" % n(
            res["unreadable"], "plegada", "plegadas"))
    bid = res["batch_id"]
    kb = []
    if n_sure:
        kb.append([InlineKeyboardButton("Guardar las %d reconocidas" % n_sure if n_sure > 1
                                        else "Guardar la reconocida", callback_data="bs:%d" % bid)])
    kb.append([InlineKeyboardButton("Ver una a una", callback_data="v:%d:0:a" % bid)])
    if issues:
        kb.append([InlineKeyboardButton("Ver la que hay que revisar" if issues == 1 else "Ver las %d a revisar" % issues,
                                        callback_data="v:%d:0:w" % bid)])
    if unknown:
        kb.append([InlineKeyboardButton("La que no tiene pick es de OddsHub" if unknown == 1
                                        else "Las %d sin pick son de OddsHub" % unknown, callback_data="bk:%d" % bid)])
    kb.append([InlineKeyboardButton("Todas a un tipster o descartar…", callback_data="ball:%d" % bid)])
    kb.append(web_row(user_id))
    return {"text": "\n".join(lines), "reply_markup": InlineKeyboardMarkup(kb)}


def all_to_one_keyboard(user_id, bid):
    """Behind a button, so a stray tap can't give a whole list to a tipster."""
    rows = list(tipster_keyboard(user_id, "bt:%d" % bid).inline_keyboard)
    rows.append([InlineKeyboardButton("Nuevo tipster", callback_data="bn:%d" % bid),
                 InlineKeyboardButton("Descartar todas", callback_data="bx:%d" % bid)])
    rows.append([InlineKeyboardButton("⬅️ Volver", callback_data="bsum:%d" % bid)])
    return InlineKeyboardMarkup(rows)


def _why(user_id, s):
    """Why the bot thinks a bet is a tipster's: the pick it matched."""
    if not s:
        return "Sin pick. ¿OddsHub, o de quién?"
    names = [(db.tipster(t, user_id) or {}).get("name", "?") for t in s["others"]]
    p = db.get_pick(user_id, s["pick_id"]) or {}
    if s.get("other_market"):
        return "Pick de <b>%s</b> del partido, pero en otro mercado: %s. ¿Es suya?" % (
            esc(names[0]), esc(picks.describe(p) or (p.get("text") or "")[:80]))
    if s.get("doubt"):
        return "Puede ser del pick de <b>%s</b> (%s), pero otra apuesta del partido encaja mejor con él. ¿Es suya?" % (
            esc(names[0]), esc(picks.describe(p) or (p.get("text") or "")[:80]))
    if not s["sure"]:
        return "Encaja con picks de <b>%s</b>: elige." % esc(" y ".join(names))
    when = fmt_when(p.get("posted_at") or "")
    return "Pick de <b>%s</b>: %s%s%s" % (
        esc(names[0]), esc(picks.describe(p) or (p.get("text") or "")[:80]),
        " · " + esc(p["channel"]) if p.get("channel") else "", " · " + when if when else "")


def bet_view(user_id, bid, pos, mode="a", note=""):
    """One bet of a read at a time: what it is, why it is whose, a button per
    tipster (saves it and shows the next), discard, and arrows."""
    drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (bid,))
    clusters = service.preview_clusters(user_id, [b["id"] for b in drafts])
    rec = dict((cl[0]["id"], s) for cl, s in recognised(user_id, clusters))
    if mode == "w":
        clusters = [cl for cl in clusters if _issues(cl)]
    head = (note + "\n\n") if note else ""
    if not clusters:
        text = head + ("No queda ninguna por revisar." if mode == "w" else "No queda ninguna por guardar.")
        return {"text": text, "reply_markup": None}
    pos = max(0, min(pos, len(clusters) - 1))
    cl = clusters[pos]
    anchor = cl[0]["id"]
    s = rec.get(anchor)
    body = fmt_bet(cl[0]) if len(cl) == 1 else render_clusters([cl], "<b>Van juntas</b>")[0]
    text = "%s<b>%d de %d</b>%s\n%s\n\n%s" % (
        head, pos + 1, len(clusters), " (a revisar)" if mode == "w" else "", body, _why(user_id, s))
    cb = lambda op, *a: ":".join([op, str(bid), str(pos)] + [str(x) for x in a] + [mode])
    rows = []
    if s and s["sure"]:
        name = (db.tipster(s["tipster_id"], user_id) or {}).get("name", "?")
        rows.append([InlineKeyboardButton("Es de %s" % name[:30], callback_data=cb("vs", anchor, s["tipster_id"]))])
    row = []
    for t in _pick_tipsters(user_id):
        if s and s["sure"] and t["id"] == s["tipster_id"]:
            continue
        row.append(InlineKeyboardButton(t["name"][:20], callback_data=cb("vs", anchor, t["id"])))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("OddsHub", callback_data=cb("vs", anchor, _oddshub_tid(user_id))),
                 InlineKeyboardButton("✏️ Corregir", callback_data=cb("vf", anchor)),
                 InlineKeyboardButton("Descartar", callback_data=cb("vx", anchor))])
    nav = []
    if pos > 0:
        nav.append(InlineKeyboardButton("‹ Anterior", callback_data="v:%d:%d:%s" % (bid, pos - 1, mode)))
    if pos < len(clusters) - 1:
        nav.append(InlineKeyboardButton("Siguiente ›", callback_data="v:%d:%d:%s" % (bid, pos + 1, mode)))
    if nav:
        rows.append(nav)
    return {"text": text, "reply_markup": InlineKeyboardMarkup(rows)}


async def on_view(context, q, user_id, parts):
    """v / vs / vx / vu callbacks of the one-by-one viewer."""
    op, bid, pos, mode = parts[0], int(parts[1]), int(parts[2]), parts[-1]
    note, undo = "", None
    if op == "vs":
        anchor, tid = int(parts[3]), int(parts[4])
        ids = _save_cluster(user_id, bid, anchor, tid)
        name = (db.tipster(tid, user_id) or {}).get("name", "?")
        if ids:
            picks.stamp(user_id, ids)
            if name.lower() != db.OUTSIDE:
                service.auto_merge(user_id, ids)
            note = "#%s guardada como <b>%s</b>" % (", #".join(map(str, ids)), esc(name)) if name.lower() != db.OUTSIDE \
                else "#%s: de OddsHub" % ", #".join(map(str, ids))
            undo = InlineKeyboardButton("Deshacer", callback_data="vu:%d:%d:%d:%s" % (bid, pos, ids[0], mode))
    elif op == "vx":
        anchor = int(parts[3])
        cl = next((c for c in service.preview_clusters(user_id, [b["id"] for b in db.bets_where(
            user_id, "batch_id=? AND state='draft'", (bid,))]) if c[0]["id"] == anchor), [])
        db.discard(user_id, [b["id"] for b in cl])
        note = "#%s descartada%s" % (", #".join(str(b["id"]) for b in cl), "s" if len(cl) > 1 else "")
    elif op == "vu":
        first = db.get_bet(user_id, int(parts[3]))
        ids = [first["id"]] if first else []
        if first and first.get("group_id"):
            ids = [b["id"] for b in db.bets_where(user_id, "group_id=?", (first["group_id"],))
                   if b["batch_id"] == bid and b["tipster_id"] == first["tipster_id"]]
        back = service.unsave_ids(user_id, ids)
        note = "#%s otra vez por guardar" % ", #".join(map(str, back)) if back else "Ya no se puede deshacer."
    m = bet_view(user_id, bid, pos, mode, note)
    if undo and m["reply_markup"]:
        m["reply_markup"] = InlineKeyboardMarkup([[undo]] + list(m["reply_markup"].inline_keyboard))
    elif undo:
        m["reply_markup"] = InlineKeyboardMarkup([[undo]])
    await q.edit_message_text(parse_mode=ParseMode.HTML, disable_web_page_preview=True, **m)


def batch_message(user_id, res):
    waiting = res.get("waiting") or []                 # read before, still without a tipster
    ids = list(res["new"]) + [i for i in waiting if i not in res["new"]]
    bets = [db.get_bet(user_id, i) for i in ids]
    if bets:
        clusters = service.preview_clusters(user_id, ids)
        if len(clusters) >= COMPACT_FROM:
            return compact_message(user_id, res, ids, bets, clusters)
    new_n = len(res["new"])
    parts = []
    if res.get("history"):
        # a pasted history checks what's missing from what came in by screenshot
        known = res["dups"] + len(res["updated"])
        who = res.get("known") or {}
        parts.append("<b>Historial comprobado</b>: %s\n%d ya la%s tenías%s%s · <b>%d faltaba%s</b>" % (
            plural(known + new_n, "apuesta"), known, "" if known == 1 else "s",
            " (" + " · ".join("%s %d" % (esc(k), v) for k, v in who.items()) + ")" if who else "",
            " · %d con resultado actualizado" % len(res["updated"]) if res["updated"] else "",
            new_n, "" if new_n == 1 else "n"))
        if waiting:
            parts.append("%s que ya había leído antes sigue%s sin tipster: van abajo con las demás." % (
                plural(len(waiting), "apuesta"), "" if len(waiting) == 1 else "n"))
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
                parts.append("\nNo falta ninguna.")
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
    rec = []
    if bets:
        clusters = service.preview_clusters(user_id, ids)
        rec = recognised(user_id, clusters)
        if res.get("history"):
            head = "\n<b>%s</b>" % ("Las que faltaban" if not waiting else "Las que seguían sin tipster"
                                     if not new_n else "Las que faltaban y las que seguían sin tipster")
        elif not new_n:
            head = "<b>Ya la%s tenía, sin tipster todavía</b>" % ("" if len(bets) == 1 else "s")
        else:
            head = "<b>%s</b>" % ("1 apuesta nueva" if len(bets) == 1 else "%d apuestas nuevas" % len(bets))
        if len(clusters) < len(bets):
            head += " → <b>%s en Bet-Analytix</b>\n<i>Las del mismo partido, mercado y lado se unen en una.</i>" % (
                plural(len(clusters), "apuesta"))
        sure = [(cl, s) for cl, s in rec if s["sure"]]
        if rec:
            count = {}
            for cl, s in sure:
                name = (db.tipster(s["tipster_id"], user_id) or {}).get("name", "?")
                count[name] = count.get(name, 0) + 1
            head += "\n<b>Reconocidas por tus picks: %d de %d</b>%s" % (
                len(sure), len(clusters), " (" + " · ".join("%s %d" % (esc(k), v) for k, v in count.items()) + ")"
                if count else "")
        parts.append(head + "\n")
        tags = {cl[0]["id"]: pick_tag(user_id, s) for cl, s in rec}
        parts.extend(render_clusters(clusters, "<b>Se unirán en una</b>", tags=tags))
    if res["updated"]:
        parts.append("\n<b>Actualizadas</b>: " + ", ".join(
            "#%d %s → %s" % (i, STATUS_ES[o], STATUS_ES[n]) for i, o, n in res["updated"]))
    dups = res["dups"] - len([i for i in waiting if i not in {u[0] for u in res["updated"]}])
    if dups > 0:
        parts.append(dups_note(dups, res.get("oh_dups") or 0))
    if res["failed"]:
        parts.append("⚠️ %d parte%s no se pudo leer: vuelve a mandarla." % (
            res["failed"], "" if res["failed"] == 1 else "s"))
    if not parts:
        return {"text": "No he encontrado ninguna apuesta."}
    if not bets:
        return {"text": "\n".join(parts)}
    bid = res["batch_id"]
    sure = [cl for cl, s in rec if s["sure"]]
    if not sure:
        parts.append("\n¿De qué tipster %s?" % ("es" if len(bets) == 1 else "son"))
    unknown = len(clusters) - len(rec)                 # no pick points to them
    extra = [[InlineKeyboardButton("Nuevo tipster", callback_data="bn:%d" % bid)]]
    last = [InlineKeyboardButton("Descartar", callback_data="bx:%d" % bid)]
    if len(bets) == 1:
        last.insert(0, InlineKeyboardButton("✏️ Corregir", callback_data="bfx:%d" % bid))
    if len(bets) > 1:
        last.insert(0, InlineKeyboardButton("Ver una a una", callback_data="v:%d:0:a" % bid))
    extra.append(last)
    if unknown:
        extra.append([InlineKeyboardButton("%s de OddsHub" % ("Las demás son" if rec else "Son"),
                                           callback_data="bk:%d" % bid)])
    kb = tipster_keyboard(user_id, "bt:%d" % bid, extra)
    if sure:
        n = sum(len(cl) for cl in sure)
        top = [[InlineKeyboardButton("Guardar %s" % ("la reconocida" if n == 1 else "las %d reconocidas" % len(sure))
                                     if len(sure) < len(clusters) else "Guardar con su tipster",
                                     callback_data="bs:%d" % bid)]]
        kb = InlineKeyboardMarkup(top + list(kb.inline_keyboard))
    kb = InlineKeyboardMarkup(list(kb.inline_keyboard) + [web_row(user_id)])
    return {"text": "\n".join(parts), "reply_markup": kb}


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if msg.photo:
        file_id, mime = msg.photo[-1].file_id, "image/jpeg"
    else:
        file_id, mime = msg.document.file_id, msg.document.mime_type or "image/jpeg"
    data = bytes(await (await context.bot.get_file(file_id)).download_as_bytearray())
    user_id, chat_id = msg.from_user.id, msg.chat_id
    caption = msg.caption or ""

    if not msg.media_group_id and PICK_NOTE.match(caption):     # "pick Gamester": a tipster's pick, not a bet
        await _save_manual_pick(context, msg, PICK_NOTE.match(caption).group(1), [(data, mime)], "")
        return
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
        m = PICK_NOTE.match(album["note"])
        if m:
            await _save_manual_pick(context, msg, m.group(1), album["images"], "")
            return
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
    from . import unit_table
    if unit_table.looks_like(msg.text):                 # the unit's history, from the extension
        await _process(context, msg.chat_id, user_id, text=msg.text)
        return
    pending = context.user_data.pop("await", None)
    if pending and pending[0] in NAME_PROMPTS and _not_a_name(msg.text):
        pending = None                                  # a bet written instead: the question is dropped
    if pending and pending[0] in ("odds", "cashout") and _num(msg.text) is None and placed_bet_hint(msg.text):
        pending = None
    if pending and pending[0] == "picklist":
        _collect_list(context, msg, pending)
        return
    if pending:
        await _answer_prompt(update, context, pending)
        return
    rp = replied_pick(user_id, msg)
    if rp and _asks_tipster(msg):                       # the answer to "¿De qué tipster es?": its name
        await _name_pick_tipster(context, msg, rp, (msg.text or "").strip())
        return
    if rp and not MONEY.search(msg.text or ""):        # an answer to a pick: the pick written again
        await _fix_pick(context, msg, user_id, rp["id"], msg.text or "")
        return
    if rp:                                              # with money: the bet you placed on it
        note = edge_note(rp, msg.text or "")
        if note:
            await reply(msg, note)
        if picks._is_betalert(rp.get("tipster_id"), rp.get("channel")):
            staking.note_bet(user_id, rp["id"], msg.text or "")   # counted in the alert's cap from now on
        await _process(context, msg.chat_id, user_id, text=msg.text, source=service.TYPED,
                       note="Es una apuesta sobre %s." % (picks.describe(rp) or rp.get("text") or ""))
        return
    rb = replied_batch(msg)
    if rb:                                              # an answer to a read: the bet written again
        await _fix_bets(context, msg, user_id, rb, None, msg.text or "")
        return
    text = msg.text or ""
    paste = context.chat_data.setdefault("paste", {"parts": [], "ver": 0})
    m = PICK_NOTE.match(text.split("\n", 1)[0]) if not paste["parts"] else None
    if m:                                               # "pick Gamester" + the pick's text
        await _save_manual_pick(context, msg, m.group(1), [], text.split("\n", 1)[1] if "\n" in text else "")
        return
    if not paste["parts"] and len(text) < PASTE_SPLIT_LEN:
        async def as_usual():
            if not re.search(r"\d", text) or (len(text) < MIN_TEXT_FOR_BETS and not placed_bet_hint(text)):
                await reply(msg, HELP)
                return
            await _process(context, msg.chat_id, user_id, text=text,
                           source=service.TYPED if typed_by_hand(text) else "text")
        lines = [x.strip() for x in text.strip().splitlines() if x.strip()]
        # several picks written one per line, each with one of your tipsters
        written = 1 < len(lines) <= 10 and all(len(x) <= NOTE_MAX and tipster_in_line(user_id, x)
                                               and not (MONEY.search(x) or RESULT.search(x)) for x in lines)
        if not written and ("\n" in text.strip() or len(text) > NOTE_MAX):
            await as_usual()
            return
        # Telegram sends the comment of a forward just before it: wait for it
        note = {"text": text.strip(), "at": time.monotonic(), "used": False}
        context.chat_data["fwd_note"] = note

        async def later():
            await asyncio.sleep(NOTE_WAIT)
            if note["used"]:
                return
            note["used"] = True                            # too late now to be a forward's comment
            t0 = time.monotonic()                          # a forward still being read: its pick first
            while context.chat_data.get("fwd_busy") and time.monotonic() - t0 < FWD_WAIT:
                await asyncio.sleep(0.5)
            # "over 3.5 @1.6" just after a BetAlert line alert: what you took on it
            last = None if written else recent_betalert(user_id)
            if last and pin_pick(last, note["text"]) and not MONEY.search(note["text"]):
                await _pin_pick(context, msg, user_id, last, note["text"])
                return
            if last and edge_note(last, note["text"], strict=True):
                await _edit_pick(context, msg, user_id, last["id"], note["text"])
                return
            # one line on its own ("asia lions -2.5 sus tg"): a pick you write
            # yourself when the tipster's message can't be forwarded
            if written:
                for x in lines:
                    await _note_pick(context, msg, x)
            elif not await _note_pick(context, msg, note["text"]):
                await as_usual()
        context.application.create_task(later())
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


NAME_PROMPTS = ("tipster_batch", "tipster_bet", "tipster_cluster", "tipster_pick", "tipster_list")


def _not_a_name(text):
    t = (text or "").strip()
    return "\n" in t or len(t) > 40 or (bool(re.search(r"\d", t)) and placed_bet_hint(t))


@tracked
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
    elif kind == "tipster_pick":
        pick = db.get_pick(user_id, pending[1])
        if not value or not pick:
            await reply(msg, "Cancelado.")
            return
        await _name_pick_tipster(context, msg, pick, value)
    elif kind == "pick_edit":
        await _fix_pick(context, msg, user_id, pending[1], value)
    elif kind == "bet_fix":
        await _fix_bets(context, msg, user_id, pending[1], pending[2], value)
    elif kind == "tipster_list":
        if not value:
            await reply(msg, "Nombre vacío; cancelado.")
            return
        tid = db.add_tipster(user_id, value)
        context.user_data["await"] = ("picklist", tid)
        await reply(msg, "Pega ahora la lista de <b>%s</b>." % esc(value))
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
            await reply(msg, "" + fmt_bet(b) + "\n\n⚠️ Quedan %d sin cuota." % len(left),
                        reply_markup=InlineKeyboardMarkup([[odds_button(left[0])]]))
        else:
            await reply(msg, "" + fmt_bet(b) + "\n\nYa no queda ninguna sin cuota.")
    elif kind == "cashout":
        amount = _num(value)
        if amount is None:
            await reply(msg, "No es un importe válido; cancelado.")
            return
        db.settle(user_id, pending[1], "cashout", amount)
        await reply(msg, "#%d cerrada con cashout de %s." % (pending[1], money(amount)))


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
    """'1,90', '@1.90', 'a 1.9', 'x1.9', '15 €', '15 euros', '15e' -> the number."""
    m = re.fullmatch(r"\s*(?:@|a\b|x|cuota:?)?\s*(\d+(?:[.,]\d+)?)\s*(?:€|e|eur|euros?)?\s*", str(s or ""), re.I)
    return float(m.group(1).replace(",", ".")) if m else None


# ── tipsters' picks ─────────────────────────────────────────────────────
# A message forwarded from a tipster's channel is a pick, not a bet: it is
# kept, and the bets read later are matched against it (see picks.py).

def _origin(msg):
    """(channel/sender name, posted at as local "YYYY-MM-DD HH:MM")."""
    o = msg.forward_origin
    title = ""
    for attr in ("chat", "sender_chat"):
        chat = getattr(o, attr, None)
        if chat is not None:
            title = chat.title or chat.username or ""
            break
    if not title and getattr(o, "sender_user", None) is not None:
        title = o.sender_user.full_name
    if not title:
        title = getattr(o, "sender_user_name", "") or "Reenviado"
    when = o.date
    if when.tzinfo is not None and LOCAL_TZ is not None:
        when = when.astimezone(LOCAL_TZ).replace(tzinfo=None)
    return title[:80], when.strftime("%Y-%m-%d %H:%M")


def _pick_keyboard(user_id, pick_id):
    return tipster_keyboard(user_id, "pq:%d" % pick_id, [[
        InlineKeyboardButton("Nuevo tipster", callback_data="pqn:%d" % pick_id),
        InlineKeyboardButton("✏️ Corregir", callback_data="pe:%d" % pick_id),
        InlineKeyboardButton("No es un pick", callback_data="pd:%d" % pick_id)]])


def _assign_pick(user_id, pick, tipster_id):
    if pick.get("channel"):
        db.set_channel_tipster(user_id, pick["channel"], tipster_id)   # its other picks too, and the next ones
    else:
        for pid in db.sibling_picks(user_id, pick) or [pick["id"]]:     # every pick of that written line
            db.set_pick_tipster(user_id, pid, tipster_id)


async def _offer_waiting(context, chat_id, user_id, pick_ids, explain=False):
    """The pick came after its bet: offer to save the bets it now explains.
    `explain` (a pick you edited): when none, say why."""
    _later_doubts(context, chat_id, user_id)
    async with undo.action(user_id, "bot"):              # it may bring back bets marked as OddsHub
        found, tid = picks.late_link(user_id, pick_ids)
    if not found:
        if explain:
            p = db.get_pick(user_id, pick_ids[0])
            if p and getattr(context, "bot", None):
                why, offer = picks.why_not_offer(user_id, p)
                name = (db.tipster(p["tipster_id"], user_id) or {}).get("name", "?") if p.get("tipster_id") else ""
                kb = InlineKeyboardMarkup([[InlineKeyboardButton(
                    "Es suya: guardar #%d con %s" % (offer["id"], name[:24]),
                    callback_data="pf:%d:%d" % (p["id"], offer["id"]))]]) if offer else None
                await context.bot.send_message(chat_id, "🔎 " + esc(why), parse_mode=ParseMode.HTML, reply_markup=kb)
        return
    name = (db.tipster(tid, user_id) or {}).get("name", "?")
    ids, data = [], "pw:%d:" % tid
    for b in found:                                    # what fits in a button (64 bytes)
        if len(data + ",".join(str(i) for i in ids + [b["id"]])) > 64:
            break
        ids.append(b["id"])
    shown = [b for b in found if b["id"] in ids]
    head = ("<b>Encontrada su apuesta</b>" if len(shown) == 1 else "<b>Encontradas %d apuestas suyas</b>" % len(shown))
    text = head + "\n\n" + "\n\n".join(
        fmt_bet(b) + ("\n<i>La guardaste como %s</i>" % esc((db.tipster(b["tipster_id"], user_id) or {}).get("name", "?"))
                      if b["state"] == "saved" else "") for b in shown)
    await context.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([[
        InlineKeyboardButton("Guardar con %s" % name[:30], callback_data=data + ",".join(map(str, ids)))]]))


EDGE_RECENT = 30 * 60        # a line sent alone counts for the last BetAlert alert this long


def edge_note(pick, text, strict=False):
    """BetAlert line alerts: the rough edge of the line you took ("over 3.5
    @1.6") against Pinnacle's line. None for anything else."""
    if not pick or not picks._is_betalert(pick.get("tipster_id"), pick.get("channel")):
        return None
    try:
        e = edge.estimate(pick.get("text") or "", text, strict)
        if not e and not strict and _taken_of(pick):
            # only the odds ("1.83", answering the card): the line you took before, at them
            rest, score, clock = edge.now_state(text)
            if re.fullmatch(r"@?\s*\d+(?:[.,]\d+)?", rest.strip()):
                e = edge.estimate(pick.get("text") or "", "%s %s" % (_taken_of(pick), text.replace(rest, "")))
    except Exception as ex:                     # an estimate: never in the way of the pick
        log.warning("edge not estimated: %s", ex)
        return None
    if not e:
        return None
    out = edge.describe(e)
    try:
        out += "\n" + staking.describe(pick["user_id"], e, e["live"], pick.get("id"))
    except Exception as ex:
        log.warning("stake not worked out: %s", ex)
    return out


def _taken_of(pick):
    """What you took on a pick, written as a line ("-7.5 @1.85"), or None."""
    if not pick.get("odds"):
        return None
    what = pick.get("market") or ""
    if pick.get("line") is not None:             # the line with its sign ("7.5" is kept as market of -7.5)
        what = "%s %s" % (re.sub(r"[-+]?\s*\d+(?:[.,]\d+)?", " ", what).strip(), "%g" % pick["line"])
    return "%s @%s" % (what.strip(), pick["odds"])


def pin_pick(pick, text):
    """A message about Pinnacle's line on a BetAlert line alert ("pin -10.5
    1.95"): what to do with it, or None if it is not one."""
    if not pick or not edge.mentions_pin(text) or not picks._is_betalert(pick.get("tipster_id"), pick.get("channel")):
        return None
    return edge.alert(pick.get("text") or "")


@tracked
async def _pin_pick(context, msg, user_id, pick, text):
    """Pinnacle's line moved: saved on the pick (only that, the pick stays),
    and the edge of what you took worked out again. What you took may come
    with it ("-7.5 @1.85 pin -10.5 1.95")."""
    a = edge.alert(pick.get("text") or "")
    spec, rest = edge.pin_update(text)
    row = spec and edge.pin_row(a, spec)
    if not row:
        await reply(msg, "No leo la línea de Pinnacle. Escríbela así: <code>pin -10.5 1.95</code> "
                         "(línea y su cuota sin margen), <code>pin -10.5</code> o <code>pin o5.5 1.85</code>.")
        return
    if rest and edge.taken(rest, a):              # what you took, too
        picks.edit(user_id, pick["id"], rest)
    db.update_pick(user_id, pick["id"], text=edge.with_pin_row(pick.get("text"), row))
    pick = db.get_pick(user_id, pick["id"])
    out = "📌 Pinnacle ahora: <b>%s</b>. El pick no cambia." % esc(edge.pin_said(a, spec))
    taken = _taken_of(pick)
    note = edge_note(pick, taken) if taken else None
    out += "\n\n" + note if note else (
        "\nCuando me digas lo que cogiste (<code>-7.5 @1.85</code>) te calculo la ventaja con esta línea.")
    await reply(msg, out)


def recent_betalert(user_id):
    """Your last pick, if it is a BetAlert line alert saved a moment ago."""
    last = (db.recent_picks(user_id, 1) or [None])[0]
    if not last or not edge.alert(last.get("text") or ""):
        return None
    try:
        made = datetime.strptime(last["created_at"], "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None
    if (now_local() - made).total_seconds() > EDGE_RECENT:
        return None
    return last if picks._is_betalert(last.get("tipster_id"), last.get("channel")) else None


def dups_note(dups, oh=0):
    """"3 ya estaban registradas", and which of them are OddsHub's: those are
    not in the list (kept in OddsHub), so it says where they are."""
    one = dups == 1
    text = "%d ya estaba%s registrada%s." % (dups, "" if one else "n", "" if one else "s")
    oh = min(oh, dups)
    if oh:
        who = ("Está" if one else "Están") if oh == dups else ("%d está" % oh if oh == 1 else "%d están" % oh)
        n = "" if oh == 1 else "n"
        text += (" %s en OddsHub: no sale%s en la lista porque se lleva%s en OddsHub, y cuenta%s en Estadísticas "
                 "como OddsHub. En la web, búscala%s en Apuestas." % (who, n, n, n, "" if oh == 1 else "s"))
    return text


def pick_message(user_id, pick, extra=()):
    what = picks.describe(pick) or "<i>no veo el partido: lo buscaré por el texto</i>"
    what = esc(what) if picks.describe(pick) else what
    for p in extra:                             # more picks in the same message (a ladder)
        what += "\n   " + esc(p.get("market") or picks.describe(p)) + (
            " @ %s" % ("%.2f" % p["odds"]).rstrip("0").rstrip(".") if p.get("odds") and p.get("market") else "")
    if not pick.get("tipster_id") and not pick.get("channel"):
        return {"text": "<b>Pick</b>: %s\n\n¿De qué tipster es?" % what,
                "reply_markup": _pick_keyboard(user_id, pick["id"])}
    if not pick.get("tipster_id"):
        return {"text": "<b>Pick</b> de %s: %s\n\n¿De qué tipster es este canal? Solo te lo pregunto una vez."
                        % (esc(pick.get("channel") or "?"), what),
                "reply_markup": _pick_keyboard(user_id, pick["id"])}
    name = (db.tipster(pick["tipster_id"], user_id) or {}).get("name", "?")
    ch = pick.get("channel") or ""
    return {"text": "<b>Pick de %s</b>%s\n%s" % (esc(name), " (%s)" % esc(ch) if ch and name.lower() not in ch.lower() else "", what),
            "reply_markup": InlineKeyboardMarkup([[
                InlineKeyboardButton("✏️ Corregir", callback_data="pe:%d" % pick["id"]),
                InlineKeyboardButton("No es de %s" % name[:24], callback_data="pt:%d" % pick["id"]),
                InlineKeyboardButton("Borrar", callback_data="pdm:%d" % pick["id"])]])}


def replied_pick(user_id, msg):
    """The pick of the bot's message this one answers (Telegram «Responder»),
    found through that message's buttons."""
    r = getattr(msg, "reply_to_message", None)
    kb = getattr(getattr(r, "reply_markup", None), "inline_keyboard", None) if r else None
    for row in kb or ():
        for b in row:
            m = re.fullmatch(r"(?:pe|pt|pdm|pq|pqn|pd):(\d+)(?::\d+)?", b.callback_data or "")
            if m:
                return db.get_pick(user_id, int(m.group(1)))
    return None


def _asks_tipster(msg):
    """The replied message is the question "¿De qué tipster es?" (its «Nuevo tipster» button)."""
    kb = getattr(getattr(msg.reply_to_message, "reply_markup", None), "inline_keyboard", None) or ()
    return any((b.callback_data or "").startswith("pqn:") for row in kb for b in row)


@tracked
async def _name_pick_tipster(context, msg, pick, name):
    user_id = msg.from_user.id
    if not name:
        await reply(msg, "Cancelado.")
        return
    _assign_pick(user_id, pick, picks.tipster_named(user_id, name))
    await reply(msg, **pick_message(user_id, db.get_pick(user_id, pick["id"])))
    await _offer_waiting(context, msg.chat_id, user_id, [pick["id"]])


@tracked
async def _edit_pick(context, msg, user_id, pick_id, text):
    p = picks.edit(user_id, pick_id, edge.without_pin(text))
    if not p:
        await reply(msg, "No lo entiendo. Escribe la línea y la cuota que cogiste, p. ej. <code>Over 229.5 @ 1.85</code>.")
        return
    m = pick_message(user_id, p)
    note = edge_note(p, text)
    if note:
        m["text"] += "\n\n" + note
    await reply(msg, **m)
    await _offer_waiting(context, msg.chat_id, user_id, [pick_id], explain=True)


async def on_forward(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    me = getattr(msg.forward_origin, "sender_user", None)
    if me is not None and me.id == msg.from_user.id:      # your own message (e.g. from Saved Messages): a bet
        await (on_photo(update, context) if msg.photo or msg.document else on_text(update, context))
        return
    note = context.chat_data.get("fwd_note")
    comment = None
    if note and not note["used"] and time.monotonic() - note["at"] < NOTE_WAIT + 1:
        note["used"] = True                                # "over local": what you took for this pick
        comment = note["text"]
    title, posted = _origin(msg)
    image = None
    if msg.photo:
        image = (bytes(await (await context.bot.get_file(msg.photo[-1].file_id)).download_as_bytearray()), "image/jpeg")
    elif msg.document and (msg.document.mime_type or "").startswith("image/"):
        image = (bytes(await (await context.bot.get_file(msg.document.file_id)).download_as_bytearray()),
                 msg.document.mime_type)
    text = msg.text or msg.caption or ""
    if not msg.media_group_id:
        await _forward_busy(context, _save_forward(context, msg, title, posted, [image] if image else [], text, comment))
        return
    # an album: its photos come as separate messages, the caption on one
    albums = context.application.bot_data.setdefault("fwd_albums", {})
    album = albums.get(msg.media_group_id)
    if album:
        album["images"] += [image] if image else []
        album["text"] = album["text"] or text
        album["comment"] = album["comment"] or comment
        return
    albums[msg.media_group_id] = {"images": [image] if image else [], "text": text, "comment": comment}

    async def flush(mgid=msg.media_group_id):
        await asyncio.sleep(ALBUM_WAIT)
        a = albums.pop(mgid)
        await _forward_busy(context, _save_forward(context, msg, title, posted, a["images"], a["text"], a["comment"]))
    context.chat_data["fwd_busy"] = context.chat_data.get("fwd_busy", 0) + 1     # till the album is saved

    async def flush_album():
        try:
            await flush()
        finally:
            context.chat_data["fwd_busy"] -= 1
    context.application.create_task(flush_album())


async def _forward_busy(context, saving):
    """A forward being read and saved (its pick is not there yet): a line you
    write meanwhile ("-16.5 @1.85") waits for it."""
    context.chat_data["fwd_busy"] = context.chat_data.get("fwd_busy", 0) + 1
    try:
        await saving
    finally:
        context.chat_data["fwd_busy"] -= 1


@tracked
async def _save_forward(context, msg, title, posted, images, text, comment=None):
    user_id = msg.from_user.id
    tid = picks.tipster_of_channel(user_id, title)
    # the same message forwarded again replaces what it saved before; its bets get the new picks
    linked = [b["id"] for b in db.bets_where(user_id, "pick_id IN (SELECT id FROM picks WHERE user_id=? AND "
                                                      "channel=? AND posted_at=?)", (user_id, title, posted))]
    db.delete_message_picks(user_id, title, posted)
    try:
        read = await extract_picks(images=images, text=text)
    except Exception as e:                      # still kept: it is matched on its words
        log.warning("pick not read: %s", e)
        read = []
    ids = picks.store(user_id, read, tid, title, posted, text)
    picks.stamp(user_id, linked)
    m = pick_message(user_id, db.get_pick(user_id, ids[0]), extra=[db.get_pick(user_id, i) for i in ids[1:]])
    if comment:                                 # what you took, if not the pick's market
        picks.edit(user_id, ids[0], edge.without_pin(comment))
        m["text"] += "\nCogiste: <b>%s</b>" % esc(comment)
        note = edge_note(db.get_pick(user_id, ids[0]), comment)
        if note:
            m["text"] += "\n\n" + note
    await reply(msg, **m)
    await _offer_waiting(context, msg.chat_id, user_id, ids)
    if comment and MONEY.search(comment):       # "over 2.5 a 1.85 10€ b365": the bet itself, too
        p = db.get_pick(user_id, ids[0])
        await _process(context, msg.chat_id, user_id, text=comment, source=service.TYPED,
                       note="Es una apuesta sobre %s." % (picks.describe(p) or text[:200]))


# A pick you send yourself (a screenshot of a tweet, a story...): a photo with
# the caption "pick Gamester", or a message "pick Gamester" + the pick's text.
PICK_NOTE = re.compile(r"^\s*(?:pick\b|🎯|📌)[\s:]*(.*?)\s*$", re.I)


def _tipster_by_name(user_id, name):
    """An existing tipster by its name (whatever the case or accents), the
    start of it ("game" -> Gamester) or a typo of it ("betinun"); a new one if none."""
    name = " ".join(name.split())
    if not name:
        return None
    tips = db.tipsters(user_id)
    f = _fold(name)
    for t in tips:
        if _fold(t["name"]) == f:
            return t["id"]
    starts = [t for t in tips if _fold(t["name"]).startswith(f)]
    if len(starts) == 1:
        return starts[0]["id"]
    close = [t for t in tips if len(f) >= 5 and not re.search(r"\d", f + t["name"])
             and difflib.SequenceMatcher(None, _fold(t["name"]), f).ratio() >= 0.85]
    return close[0]["id"] if len(close) == 1 else db.add_tipster(user_id, name)


def split_pick_note(user_id, line):
    """'Betinum Betis - Sevilla over 2.5' -> ('Betinum', 'Betis - Sevilla over 2.5'):
    the longest start that is one of your tipsters (or the unique start of one's
    name); a new tipster only from a short name without numbers."""
    words = (line or "").split()
    names = {t["name"].lower(): t["name"] for t in db.tipsters(user_id)}
    for k in range(len(words), 0, -1):
        if " ".join(words[:k]).lower() in names:
            return names[" ".join(words[:k]).lower()], " ".join(words[k:])
    if words:
        starts = [n for n in names.values() if n.lower().startswith(words[0].lower())]
        if len(starts) == 1:
            return starts[0], " ".join(words[1:])
    if len(words) <= 3 and not re.search(r"\d", line or ""):
        return " ".join(words), ""
    return (words[0] if words else ""), " ".join(words[1:])


@tracked
async def _save_manual_pick(context, msg, name, images, text):
    user_id = msg.from_user.id
    line = name
    name, rest = split_pick_note(user_id, line)
    known = any(_fold(t["name"]) == _fold(name) for t in db.tipsters(user_id))
    hit = None if known else tipster_in_line(user_id, line)
    if hit:                                          # "📌 betis over 2.5 betinum": the name at the end
        name, rest, known = db.tipster(hit[0], user_id)["name"], hit[1], True
    guess = not known and bool(rest.strip())         # a new tipster: maybe more than one word
    text = "\n".join(x for x in ((line if guess else rest), text) if x and x.strip())
    if not images and not text.strip():
        await reply(msg, "Manda la captura con el pie de foto <code>pick Gamester</code>, o escribe "
                         "<code>pick Gamester</code> y debajo el pick.")
        return
    try:
        read = await extract_picks(images=images, text=text)
    except Exception as e:
        log.warning("pick not read: %s", e)
        read = []
    if guess:
        # only a name the reader saw written, never the line's first word ("📌 betis ...")
        name = next((n for n in (_written_name(p.get("source"), line) for p in read) if n), "")
    tid = _tipster_by_name(user_id, name)
    # you may send it after betting: it counts for its day (or the match's, if it shows one)
    ids = picks.store(user_id, read, tid, None, now_local().strftime("%Y-%m-%d"), text, dated=True)
    first = db.get_pick(user_id, ids[0])
    if not (first.get("home") or text.strip()):
        for i in ids:
            db.delete_pick(user_id, i)
        await reply(msg, "No veo ningún partido en la captura: no lo he guardado.")
        return
    await reply(msg, **pick_message(user_id, first, extra=[db.get_pick(user_id, i) for i in ids[1:]]))
    await _offer_waiting(context, msg.chat_id, user_id, ids)


# A pick written on one line, its tipster at the end or at the start:
# "asia lions -2.5 sus tg", "sus tg: asia lions -2.5", "asia lions -2.5 → (sus tg)".
_GLUE_WORDS = {"de", "para", "por", "by", "from", "via"}
# what joins the name to the pick; a "-" before a number is its sign, not glue
_NOTE_GLUE = re.compile(r"^(?:[\s–—→>:|,(\[]|-(?![\d.]))*(?:(?:de|para|por|by|from|via)\s+)?"
                        r"|(?:\s+(?:de|para|por|by|from|via))?[\s\-–—→>:|,)\]]*$", re.I)
_NOT_A_NAME = re.compile(r"[-+@x]?\d+(?:[.,]\d+)?(?:u|%)?")      # a line, odds or units


def _fold(s):
    """Lower case, no accents, single spaces: 'Análisis  Total' -> 'analisis total'."""
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join("".join(ch for ch in s if not unicodedata.combining(ch)).lower().split())


def _tokens(line):
    """[(word, start, end)]: the words of the line folded and without the
    punctuation around them ('(Sus' -> 'sus', 'tg.' -> 'tg'); emojis dropped."""
    out = []
    for m in re.finditer(r"\S+", line or ""):
        w = re.sub(r"^\W+|\W+$", "", _fold(m.group()))
        if w:
            out.append((w, m.start(), m.end()))
    return out


def tipster_in_line(user_id, line):
    """(tipster id, the pick without the name) when one of your tipsters is
    named at the end or at the start of the line (the longest name wins),
    whatever the case, accents or punctuation around it. None if none is."""
    names = {_fold(t["name"]): t["id"] for t in db.tipsters(user_id)}
    toks = _tokens(line)
    words = [w for w, _, _ in toks]
    for k in range(len(toks) - 1, 0, -1):          # the longest name first; something must be left
        tail = " ".join(words[-k:])
        if tail in names:
            return names[tail], _NOTE_GLUE.sub("", line[:toks[-k][1]])
        for skip in (0, 1):                         # "de sus tg: ..."
            if skip and words[0] not in _GLUE_WORDS or skip + k >= len(toks):
                continue
            if " ".join(words[skip:skip + k]) in names:
                return names[" ".join(words[skip:skip + k])], _NOTE_GLUE.sub("", line[toks[skip + k - 1][2]:])
    return None


def _written_name(source, line, anywhere=False):
    """The tipster name the reader saw, if it is really written at the start
    or the end of the line (anywhere, for one of your tipsters), not a guess."""
    s = [w for w, _, _ in _tokens(source)]
    words = [w for w, _, _ in _tokens(line)]
    if not s or len(" ".join(s)) < 2 or len(s) >= len(words) or any(_NOT_A_NAME.fullmatch(w) for w in s):
        return None
    if " ".join(s).replace(".", "") in BOOK_ALIASES:
        return None                                  # "... codere": where it was placed, not who
    starts = [0, 1] if words[0] in _GLUE_WORDS else [0]
    spots = range(len(words) - len(s) + 1) if anywhere else starts + [len(words) - len(s)]
    return source.strip(" ()[]:.,") if any(words[i:i + len(s)] == s for i in spots) else None


def _tipster_of_read(user_id, p, line):
    """The tipster the reader read in the line for this pick: one of yours
    named anywhere in it, or a new one written at its start or end."""
    src = p.get("source")
    if not src:
        return None
    for t in db.tipsters(user_id):
        if _fold(t["name"]) == _fold(src) and _written_name(src, line, anywhere=True):
            return t["id"]
    name = _written_name(src, line)
    return _tipster_by_name(user_id, name) if name else None


_TEAM_SEP = re.compile(r"\b(?:vs?|contra|a)\b|\s[-–—/]\s", re.I)


def _name_not_team(p, line, known=None):
    """The reader took the tipster for a team: 'lakers -4.5 juanma' -> away
    'Juanma'. A side that is the tipster named in the line, or an 'away'
    written last, after the numbers, with nothing joining it to the home
    team, is the tipster."""
    p = dict(p)
    for side in ("home", "away"):
        t = _fold(p.get(side))
        if not t:
            continue
        other = p.get("away" if side == "home" else "home")
        before = _fold(line)[:-len(t)] if _fold(line).endswith(t) else None
        # what is written between the home team and this name: numbers, and nothing like "vs" or " - "
        gap = before.split(_fold(p["home"]).split()[-1], 1)[-1] if before is not None and p.get("home") else ""
        if (t == known and other) or (side == "away" and re.search(r"\d", gap) and not _TEAM_SEP.search(gap)):
            p["source"] = p.get("source") or p[side]
            p[side] = None
    if not p.get("home") and p.get("away"):
        p["home"], p["away"] = p["away"], None
    return p


def _confirmed(name, read):
    """A tipster named in the line that the reader saw as part of the pick
    ('over 2.5 betis - real madrid' with a tipster 'Madrid') is not it."""
    n = _fold(name)
    if any(_fold(p.get("source")) == n for p in read):
        return True
    rx = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(n))
    return not any(rx.search(_fold(" ".join(str(p.get(k) or "") for k in ("home", "away", "market")))) for p in read)


async def _note_pick(context, msg, line):
    """A short line sent alone: kept as a pick when it names a match. Its
    tipster is the one written in it (one of yours, or a new one), else asked.
    False if it is not a pick (then it is read as bets, as before)."""
    user_id = msg.from_user.id
    if MONEY.search(line) or RESULT.search(line):
        return False                                 # money or a result: a bet you placed
    known = tipster_in_line(user_id, line)
    if not known and BOOK_IN_TEXT.search(line):
        return False                                 # "… 1.95 codere": where you placed it, no tipster
    kname = _fold((db.tipster(known[0], user_id) or {}).get("name")) if known else None
    try:                                             # the whole line: the reader says what is the name
        read = [_name_not_team(p, line, kname) for p in await extract_picks(text=line)]
    except Exception as e:
        log.warning("pick not read: %s", e)
        if not known:
            return False
        async with undo.action(user_id, "bot"):      # kept on its words, as a forward is
            ids = picks.store(user_id, [], known[0], None, now_local().strftime("%Y-%m-%d"), line, dated=True)
        await reply(msg, **pick_message(user_id, db.get_pick(user_id, ids[0])))
        return True
    read = [p for p in read if p.get("home")]
    if known and not _confirmed(kname, read):        # "Madrid", "Over": part of the pick, not its tipster
        known = None
    if not read:
        if known:
            await reply(msg, "No veo el partido en «%s»: escribe los equipos y lo que coges, "
                             "p. ej. <code>Asia Lions -2.5 sus tg</code>." % esc(known[1]))
            return True
        return False
    async with undo.action(user_id, "bot"):
        before = {t["id"] for t in db.tipsters(user_id)}
        groups = {}                                  # each pick with the tipster written next to it
        for p in read:
            groups.setdefault(_tipster_of_read(user_id, p, line) or (known[0] if known else None), []).append(p)
        ids = []
        for tid, ps in groups.items():
            # you may write it after betting: it counts for its day (or the match's)
            ids += picks.store(user_id, ps, tid, None, now_local().strftime("%Y-%m-%d"), line, dated=True)
        new = [db.tipster(t, user_id)["name"] for t in groups if t and t not in before]
    m = pick_message(user_id, db.get_pick(user_id, ids[0]), extra=[db.get_pick(user_id, i) for i in ids[1:]])
    if new:
        m["text"] += "\n<i>Tipster nuevo: %s. Si no es él, toca «No es de %s».</i>" % (esc(new[0]), esc(new[0][:24]))
    await reply(msg, **m)
    await _offer_waiting(context, msg.chat_id, user_id, ids)
    return True


# ── ✏️ Corregir: what the reader got wrong, written again ────────────────
# A button on every pick and bet card, or «Responder» to the card: what you
# write replaces what was read.

FIX_BET_PROMPT = (
    "<b>✏️ Escríbela bien</b>: partido, mercado, cuota, importe y casa, p. ej. "
    "<code>Betis - Sevilla over 2.5 @1.90 10€ b365</code>. Sustituye a lo leído.\n"
    "Si no era tu apuesta sino un pick, escríbelo con su tipster: <code>Betis over 2.5 betinum</code>.\n"
    "<i>Más rápido: desliza la tarjeta para responderle y escríbelo ahí.</i>")


def replied_batch(msg):
    """The read (batch) of the bot's message this one answers, found through
    its buttons."""
    r = getattr(msg, "reply_to_message", None)
    kb = getattr(getattr(r, "reply_markup", None), "inline_keyboard", None) if r else None
    for row in kb or ():
        for b in row:
            m = re.fullmatch(r"(?:bx|bfx|bn|bs|bk|ball|bt):(\d+)(?::\d+)?", b.callback_data or "")
            if m:
                return int(m.group(1))
    return None


async def _fix_pick(context, msg, user_id, pick_id, text):
    """The pick written again: the whole pick (another match, market, odds,
    tipster) replaces what was read; only a line and odds ("Over 229.5 @ 1.85")
    change just that. With money it is a bet of yours: kept as one, the
    pick goes."""
    old = db.get_pick(user_id, pick_id)
    if not old:
        await reply(msg, "Ese pick ya no existe.")
        return
    text = (text or "").strip()
    if pin_pick(old, text) and not MONEY.search(text):  # Pinnacle's line moved: only that
        await _pin_pick(context, msg, user_id, old, text)
        return
    if MONEY.search(text) or RESULT.search(text):
        async with undo.action(user_id, "bot"):
            for i in db.sibling_picks(user_id, old) if not old.get("channel") else [pick_id]:
                db.delete_pick(user_id, i)
        await _process(context, msg.chat_id, user_id, text=text, source=service.TYPED)
        return
    try:
        read = [p for p in await extract_picks(text=text) if p.get("home")]
    except Exception as e:
        log.warning("pick not read: %s", e)
        read = []
    if not read:                                     # only the line / odds you took
        await _edit_pick(context, msg, user_id, pick_id, text)
        return
    async with undo.action(user_id, "bot"):
        hit = tipster_in_line(user_id, text)
        tid = _tipster_of_read(user_id, read[0], text) or (hit[0] if hit else None)
        picks.rewrite(user_id, pick_id, read[0], text)
        if tid and tid != old.get("tipster_id"):
            _assign_pick(user_id, db.get_pick(user_id, pick_id), tid)
        ids = [pick_id] + picks.store(user_id, read[1:], tid or old.get("tipster_id"), old.get("channel"),
                                      old["posted_at"], old.get("text"))
    m = pick_message(user_id, db.get_pick(user_id, pick_id), extra=[db.get_pick(user_id, i) for i in ids[1:]])
    m["text"] = "✏️ Corregido.\n" + m["text"]
    await reply(msg, **m)
    await _offer_waiting(context, msg.chat_id, user_id, ids, explain=True)


async def _fix_bets(context, msg, user_id, batch_id, anchor, text):
    """The bet written again: the bet read (the one of the card, or the only
    one of its read) goes, and what you wrote is read as if you sent it now:
    a bet with money, or a pick if it has no money and names a match."""
    drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))
    if anchor is not None:
        drafts = next((cl for cl in service.preview_clusters(user_id, [b["id"] for b in drafts])
                       if cl[0]["id"] == anchor), [])
    if not drafts:
        await reply(msg, "Esa apuesta ya no está por guardar: corrígela en /web o deshazla con /deshacer.")
        return
    if anchor is None and len(drafts) > 1:
        await reply(msg, "Esa lectura tiene %d apuestas: toca «Ver una a una» y «✏️ Corregir» en la que "
                         "esté mal." % len(drafts))
        return
    text = (text or "").strip()
    if not text:
        await reply(msg, "Cancelado.")
        return
    async with undo.action(user_id, "bot"):
        db.discard(user_id, [b["id"] for b in drafts])
    one_line = "\n" not in text and len(text) <= NOTE_MAX
    if one_line and not (MONEY.search(text) or RESULT.search(text)) and await _note_pick(context, msg, text):
        return
    await _process(context, msg.chat_id, user_id, text=text, source=service.TYPED)


def picks_view(user_id):
    rows = db.recent_picks(user_id, 10)
    if not rows:
        return {"text": "Aún no tienes picks. Reenvíame el mensaje de un canal (Gamester, BetAlert…) "
                        "o manda una captura con el pie de foto <code>pick Gamester</code>."}
    used = {}
    for b in db.bets_where(user_id, "state='saved' AND pick_id IS NOT NULL"):
        used.setdefault(b["pick_id"], []).append(b["id"])
    lines, kb = ["<b>Últimos picks</b>"], []
    for n, p in enumerate(rows, 1):
        d = p["posted_at"]
        when = "%s/%s%s" % (d[8:10], d[5:7], d[10:16])
        name = (db.tipster(p["tipster_id"], user_id) or {}).get("name", "¿?") if p["tipster_id"] else "¿?"
        bets = used.get(p["id"])
        lines.append("%d. %s · <b>%s</b> · %s%s" % (n, when, esc(name), esc(picks.describe(p) or (p.get("text") or "")[:60]),
                                                   " → " + ", ".join("#%d" % i for i in bets) if bets else ""))
        kb.append(InlineKeyboardButton("Borrar %d" % n, callback_data="pdl:%d" % p["id"]))
    lines.append("\n<i>→ #12: la apuesta que ya tiene.</i>")
    return {"text": "\n".join(lines), "reply_markup": InlineKeyboardMarkup([kb[i:i + 5] for i in range(0, len(kb), 5)])}


async def cmd_picks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reply(update.message, **picks_view(update.message.from_user.id))


async def cmd_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/lista [tipster]: the next message(s) are a list of that tipster's picks."""
    user_id = update.message.from_user.id
    name = " ".join(context.args or []).strip()
    if name:
        tid = picks.tipster_named(user_id, name)
        context.user_data["await"] = ("picklist", tid)
        await reply(update.message, "Pega ahora la lista de <b>%s</b> (puede ser larga)." % esc(
            db.tipster(tid, user_id)["name"]))
        return
    await reply(update.message, "¿De qué tipster es la lista?", reply_markup=tipster_keyboard(
        user_id, "pl", [[InlineKeyboardButton("Nuevo tipster", callback_data="pln")]]))


def _collect_list(context, msg, pending):
    """A pasted list may come in several messages: wait for the last one."""
    context.user_data["await"] = pending                # the next piece goes here too
    box = context.chat_data.setdefault("plist", {"parts": [], "ver": 0})
    box["parts"].append(msg.text or "")
    box["ver"] += 1
    ver = box["ver"]

    async def flush():
        await asyncio.sleep(PASTE_WAIT)
        if box["ver"] != ver:
            return
        full = "\n".join(box["parts"])
        box["parts"] = []
        context.user_data.pop("await", None)
        await _save_list(context, msg, pending[1], full)
    context.application.create_task(flush())


async def _save_list(context, msg, tipster_id, text):
    user_id = msg.from_user.id
    name = (db.tipster(tipster_id, user_id) or {}).get("name", "?")
    status = await msg.reply_text("Leyendo la lista…")
    try:
        read = await extract_picks(text=text)
    except Exception as e:
        log.warning("list not read: %s", e)
        await status.edit_text("No he podido leer la lista. Vuelve a probar con /lista.")
        return
    read = [p for p in read if p.get("home")]
    if not read:
        await status.edit_text("No he encontrado picks en ese texto.")
        return
    today = now_local().strftime("%Y-%m-%d")
    async with undo.action(user_id, "bot"):
        ids = picks.store(user_id, read, tipster_id, None, today, None, dated=True)
    days = sorted({p.get("date") or today for p in read})
    dm = lambda d: "%s/%s" % (d[8:10], d[5:7])
    span = dm(days[0]) if len(days) == 1 else "del %s al %s" % (dm(days[0]), dm(days[-1]))
    lines = ["• " + esc(picks.describe(dict(p, event=" vs ".join(x for x in (p.get("home"), p.get("away")) if x))))
             for p in read[:15]]
    await status.edit_text("<b>%s</b> de %s guardados (%s)\n%s%s" % (
        plural(len(read), "pick"), esc(name), span,
        "\n".join(lines), "\n…" if len(read) > 15 else ""), parse_mode=ParseMode.HTML)
    await _offer_waiting(context, msg.chat_id, user_id, ids)


async def _save_recognised(context, q, user_id, batch_id):
    drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))
    clusters = service.preview_clusters(user_id, [b["id"] for b in drafts])
    saved, count = [], {}
    for cl, s in recognised(user_id, clusters):
        if not s["sure"]:
            continue
        ids = _save_cluster(user_id, batch_id, cl[0]["id"], s["tipster_id"])
        if ids:
            saved += ids
            name = (db.tipster(s["tipster_id"], user_id) or {}).get("name", "?")
            count[name] = count.get(name, 0) + 1
    if not saved:
        await q.edit_message_text("Ya estaban guardadas o descartadas.")
        return
    picks.stamp(user_id, saved)
    merged = service.auto_merge(user_id, saved)
    text = "<b>%s</b>: %s" % (plural(sum(count.values()), "guardada"),
                                " · ".join("%s %d" % (esc(k), v) for k, v in count.items()))
    if merged:
        text += "\n%d unida%s con otras líneas del mismo partido" % (len(merged), "" if len(merged) == 1 else "s")
    await q.edit_message_text(text, parse_mode=ParseMode.HTML)
    left = [b["id"] for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))]
    if left:
        m = batch_message(user_id, {"new": left, "batch_id": batch_id, "updated": [], "dups": 0, "failed": 0,
                                    "left": True})
        if not m["text"].startswith("<b>Por guardar"):
            m["text"] = "<b>Quedan estas</b> (sin pick reconocido):\n\n" + m["text"].split("\n", 1)[1]
        await context.bot.send_message(q.message.chat_id, parse_mode=ParseMode.HTML, **m)
    await _send_suggestions(context, q.message.chat_id, user_id, saved)


# ── tipster assignment & grouping ───────────────────────────────────────

def odds_button(b):
    return InlineKeyboardButton(("Cuota #%d %s" % (b["id"], b.get("selection") or "?"))[:64],
                                callback_data="lbo:%d" % b["id"])


def undo_button(user_id, saved_ids, tipster_name):
    """'No son de X': the save back to drafts, to choose again."""
    b = db.get_bet(user_id, saved_ids[0])
    return InlineKeyboardButton("Deshacer: no son de %s" % (tipster_name or "?")[:30],
                                callback_data="un:%d:%d" % (b["batch_id"] or 0, b["tipster_id"] or 0))


async def show_undo(context, q, user_id, batch_id, tid):
    ids = service.unsave(user_id, batch_id, tid)
    if not ids:
        await q.edit_message_text("Ya no se puede deshacer: esas apuestas ya no están guardadas así "
                                  "(o ya se exportaron; cámbialas con /editar).")
        return
    await q.edit_message_text("%s otra vez por guardar." % plural(len(ids), "apuesta"))
    m = batch_message(user_id, {"new": ids, "batch_id": batch_id, "updated": [], "dups": 0, "failed": 0,
                                "left": True})
    await context.bot.send_message(q.message.chat_id, parse_mode=ParseMode.HTML, **m)


def undo_view(user_id, note=""):
    """The latest changes (from the bot or the web), each one undoable."""
    acts = undo.recent(user_id, 8)
    if not acts:
        return {"text": (note + "\n\n" if note else "") + "No hay cambios recientes que deshacer."}
    lines = ([note, ""] if note else []) + ["<b>Últimos cambios</b>"]
    kb = []
    for n, a in enumerate(acts, 1):
        when = a["created"][8:10] + "/" + a["created"][5:7] + " " + a["created"][11:16]
        summary = esc(a["summary"])
        lines.append("%d. %s · %s" % (n, when, "<s>%s</s>" % summary if a["undone_at"] else summary))
        if not a["undone_at"]:
            kb.append(InlineKeyboardButton("Deshacer %d" % n, callback_data="ud:%d" % a["id"]))
    return {"text": "\n".join(lines),
            "reply_markup": InlineKeyboardMarkup([kb[k:k + 4] for k in range(0, len(kb), 4)]) if kb else None}


async def cmd_undo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(parse_mode=ParseMode.HTML, **undo_view(update.effective_user.id))


def saved_view(user_id, saved_ids, tipster_name):
    """Merge the saved bets with their other lines on the same match, then
    describe the result grouped exactly as it goes to Bet-Analytix, with a
    'Separar' button per merged bet."""
    picks.stamp(user_id, saved_ids)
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
    head = "<b>%s como %s</b>" % (plural(len(saved_ids), "guardada"), esc(tipster_name))
    if len(clusters) < len(saved_ids):
        head += " → <b>%s en Bet-Analytix</b>" % plural(len(clusters), "apuesta")
    body = []
    for cl in clusters:
        if len(cl) == 1:
            body.append(fmt_bet(cl[0]))
        else:
            g = db.get_group(user_id, cl[0]["group_id"])
            body.append(fmt_cluster(cl, g["label"], "<b>Unidas</b>"))
    rows = [[InlineKeyboardButton("Separar «%s»" % label[:40], callback_data="gs:%d" % gid)]
            for gid, label, legs, kind in merged]
    unpriced = [b for b in (db.get_bet(user_id, i) for i in saved_ids) if not b.get("odds")]
    if unpriced:
        head += "\nFalta la cuota de %s: tócala%s para ponerla." % (
            plural(len(unpriced), "apuesta"), "" if len(unpriced) == 1 else "s")
        rows += [[odds_button(b)] for b in unpriced[:10]]
    rows.append([undo_button(user_id, saved_ids, tipster_name)])
    return "\n\n".join([head] + body), (InlineKeyboardMarkup(rows) if rows else None)


async def _after_save(context, chat_id, user_id, saved_ids, tipster_name, query=None):
    """Show what was saved, grouped (editing the tipster message when there
    is one), then offer any exact Asian-line combination left."""
    if (tipster_name or "").lower() == db.OUTSIDE:  # not kept here, only remembered
        text = "%s de OddsHub (no se guardan aquí)." % plural(len(saved_ids), "apuesta")
        kb = InlineKeyboardMarkup([[undo_button(user_id, saved_ids, "OddsHub")]])
        if query:
            await query.edit_message_text(text, reply_markup=kb)
        else:
            await context.bot.send_message(chat_id, text, reply_markup=kb)
        return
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
        text = ("<b>Estas %d apuestas equivalen a:</b>\n%s @ %.3f · %s\n\n%s"
                % (len(legs), esc(label), f.odds, money(f.stake),
                   "\n".join(fmt_bet(l) for l in legs)))
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("Agrupar", callback_data="ga:" + "-".join(str(l["id"]) for l in legs)),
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

    if op == "xs":                                  # «Parar» on an alert followed live
        from . import live_alerts
        live_alerts.stop(user_id, int(parts[1]))
        try:
            await q.edit_message_reply_markup(live_alerts.keyboard(int(parts[1]), stopped=True))
        except Exception:
            pass
        await context.bot.send_message(q.message.chat_id, "⏹ Dejo de actualizar esa alerta.",
                                       reply_to_message_id=q.message.message_id)
        return
    if op == "wipe" and parts[1] == "before":       # everything uploaded before a time: to the bin
        c = parts[2]
        cut = "%s-%s-%s %s:%s" % (c[:4], c[4:6], c[6:8], c[8:10], c[10:12])
        old = db.live_before(user_id, cut)
        await context.bot.send_document(q.message.chat_id, document=_backup_doc(),
                                        caption="Copia de seguridad antes de borrar")
        service.discard_bets(user_id, old)
        await q.edit_message_text("Borradas %s subidas antes del %s/%s %s:%s. Quedan %d.\n"
                                  "<i>Están en la Papelera de la web (Importar → Papelera) por si necesitas alguna.</i>"
                                  % (plural(len(old), "apuesta"), c[6:8], c[4:6], c[8:10], c[10:12],
                                     db.count_live(user_id)), parse_mode=ParseMode.HTML)
        return
    if op == "wipe" and parts[1] == "all":          # a second tap, so it can't happen by accident
        await q.edit_message_text(
            "<b>¿Seguro?</b> Se borra todo: apuestas, picks, lo recordado de OddsHub, la Papelera y los tipsters "
            "menos %s. Se puede deshacer con /deshacer (y te mando antes una copia)." % ", ".join(db.BUILT_IN_TIPSTERS),
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("Sí, borrar todo", callback_data="wipe:allok"),
                InlineKeyboardButton("Cancelar", callback_data="wipe:no")]]))
        return
    if op == "wipe" and parts[1] == "allok":
        await context.bot.send_document(q.message.chat_id, document=_backup_doc(),
                                        caption="Copia de seguridad antes de borrar absolutamente todo")
        n, gone = db.wipe_all(user_id)
        undo.label("Borrado todo (%d apuestas, %d tipsters)" % (n, gone))
        await q.edit_message_text("Borrado todo: %s y %s. Quedan %s.\n<i>¿Te has equivocado? /deshacer</i>" % (
            plural(n, "apuesta"), plural(gone, "tipster"), ", ".join(db.BUILT_IN_TIPSTERS)), parse_mode=ParseMode.HTML)
        return
    if op == "wipe":
        if parts[1] != "yes":
            await q.edit_message_text("Cancelado: no he borrado nada.")
            return
        await context.bot.send_document(q.message.chat_id, document=_backup_doc(),
                                        caption="Copia de seguridad antes de borrar todo")
        n = db.wipe(user_id)
        undo.label("Borradas todas las apuestas (%d)" % n)
        await q.edit_message_text("Borradas %s. Empiezas de cero (tipsters y filtros siguen ahí).\n"
                                  "<i>¿Te has equivocado? /deshacer</i>" % plural(n, "apuesta"), parse_mode=ParseMode.HTML)
        return
    if op == "bt":                       # whole batch -> tipster
        batch_id, tid = int(parts[1]), int(parts[2])
        ids = db.save_batch(user_id, batch_id, tid)
        if not ids:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid, user_id)["name"], query=q)
    elif op == "bn":
        context.user_data["await"] = ("tipster_batch", int(parts[1]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "bx":
        drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (int(parts[1]),))
        db.discard(user_id, [b["id"] for b in drafts])
        await q.edit_message_text("%s descartadas." % plural(len(drafts), "apuesta"))
    elif op == "b1":
        batch_id = int(parts[1])
        await q.edit_message_reply_markup(None)
        drafts = [b["id"] for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (batch_id,))]
        clusters = service.preview_clusters(user_id, drafts)
        found = {id(cl): s for cl, s in recognised(user_id, clusters)}
        for cl in clusters:
            anchor = cl[0]["id"]
            extra = [[InlineKeyboardButton("Nuevo", callback_data="tcn:%d:%d" % (anchor, batch_id)),
                      InlineKeyboardButton("Descartar", callback_data="tcd:%d:%d" % (anchor, batch_id))]]
            s = found.get(id(cl))
            text = render_clusters([cl], "<b>Se unirán en una</b>",
                                   tags={anchor: pick_tag(user_id, s)} if s else None)[0]
            if len(cl) > 1:
                text += "\n\n¿De qué tipster es esta apuesta? (vale para sus %d líneas)" % len(cl)
            kb = tipster_keyboard(user_id, "tc:%d:%d" % (anchor, batch_id), extra)
            if s:                                       # the pick's tipster(s) first
                kb = InlineKeyboardMarkup([[InlineKeyboardButton(
                    "" + (db.tipster(t, user_id) or {}).get("name", "?"),
                    callback_data="tc:%d:%d:%d" % (anchor, batch_id, t)) for t in s["others"][:3]]]
                    + list(kb.inline_keyboard))
            await context.bot.send_message(q.message.chat_id, text, parse_mode=ParseMode.HTML, reply_markup=kb)
    elif op == "tc":                     # one card (a bet, or the lines merged with it) -> tipster
        anchor, batch_id, tid = int(parts[1]), int(parts[2]), int(parts[3])
        ids = _save_cluster(user_id, batch_id, anchor, tid)
        if not ids:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid, user_id)["name"], query=q)
    elif op == "tcn":
        context.user_data["await"] = ("tipster_cluster", int(parts[1]), int(parts[2]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "tcd":
        legs = _cluster_of(user_id, int(parts[2]), int(parts[1]))
        db.discard(user_id, [b["id"] for b in legs])
        await q.edit_message_text("Descartada%s." % (" (%d líneas)" % len(legs) if len(legs) > 1 else ""))
    elif op == "tt":                     # one bet -> tipster
        bet_id, batch_id, tid = int(parts[1]), int(parts[2]), int(parts[3])
        ids = db.save_batch(user_id, batch_id, tid, only_bet=bet_id)
        if not ids:
            await q.edit_message_text("Ya estaba guardada o descartada.")
            return
        await _after_save(context, q.message.chat_id, user_id, ids, db.tipster(tid, user_id)["name"], query=q)
    elif op == "tn":
        context.user_data["await"] = ("tipster_bet", int(parts[1]), int(parts[2]))
        await q.message.reply_text("Escribe el nombre del nuevo tipster:")
    elif op == "td":
        db.discard(user_id, [int(parts[1])])
        await q.edit_message_text("Descartada.")
    elif op == "bk":                     # the ones no pick explains are OddsHub's: remembered, not kept
        bid = int(parts[1])
        drafts = db.bets_where(user_id, "batch_id=? AND state='draft'", (bid,))
        sugg = picks.suggestions(user_id, drafts)
        rest = [b for b in drafts if b["id"] not in sugg]  # a pick points to the others: never OddsHub's
        tid = picks.tipster_named(user_id, "OddsHub")
        n = sum(len(db.save_batch(user_id, bid, tid, only_bet=b["id"])) for b in rest)
        left = len(rest) < len(drafts)
        rows = [r for r in q.message.reply_markup.inline_keyboard
                if not any((b.callback_data or "").startswith("bk:") for b in r)] if left else []
        await q.edit_message_reply_markup(InlineKeyboardMarkup(rows) if rows else None)
        await q.message.reply_text(
            "%s de OddsHub (no se guardan aquí).%s" % (
                plural(n, "apuesta"), " Quedan las que coinciden con tus picks." if left else ""))
    elif op == "pf":                     # "this bet is this pick's", whatever the times say
        async with undo.action(user_id, "bot"):
            saved = service.link_to_pick(user_id, int(parts[1]), int(parts[2]))
        if not saved:
            await q.edit_message_text("No se pudo: la apuesta o el pick ya no están.")
            return
        p = db.get_pick(user_id, int(parts[1]))
        await _after_save(context, q.message.chat_id, user_id, saved, db.tipster(p["tipster_id"], user_id)["name"], query=q)
    elif op == "pw":                     # bets sent before their pick -> the pick's tipster
        tid = int(parts[1])
        saved = service.save_found(user_id, tid, [int(x) for x in parts[2].split(",") if x])
        if not saved:
            await q.edit_message_text("Ya estaban guardadas o descartadas.")
            return
        await _after_save(context, q.message.chat_id, user_id, saved, db.tipster(tid, user_id)["name"], query=q)
    elif op == "hc":                     # how this bookmaker's whole-line handicap works
        book, rule = data.split(":", 2)[2], {"e": "euro", "a": "asian"}[parts[1]]
        n = service.set_hcap_rule(user_id, book, rule)
        await q.edit_message_text(
            ("<b>%s</b>: hándicap de 3 opciones. «-1» = -1.5%s." % (
                esc(book), " · %s corregida%s" % (plural(n, "apuesta"), "" if n == 1 else "s") if n else "")
             if rule == "euro" else "<b>%s</b>: hándicap asiático. No cambia nada." % esc(book)),
            parse_mode=ParseMode.HTML)
    elif op == "bs":                     # the bets a pick explains -> that pick's tipster
        await _save_recognised(context, q, user_id, int(parts[1]))
    elif op == "pq":                     # the channel of pick X is tipster T's
        pick = db.get_pick(user_id, int(parts[1]))
        if not pick:
            await q.edit_message_text("Ese pick ya no existe.")
            return
        _assign_pick(user_id, pick, int(parts[2]))
        await q.edit_message_text(**pick_message(user_id, db.get_pick(user_id, pick["id"])), parse_mode=ParseMode.HTML)
        await _offer_waiting(context, q.message.chat_id, user_id, [pick["id"]])
    elif op == "pqn":
        context.user_data["await"] = ("tipster_pick", int(parts[1]))
        await q.message.reply_text("Escribe el nombre del tipster:")
    elif op == "pe":                     # edit: what you actually took
        context.user_data["await"] = ("pick_edit", int(parts[1]))
        await q.message.reply_text(
            "<b>✏️ Escribe el pick bien</b>: partido, mercado y cuota (y el tipster si no es ese), p. ej. "
            "<code>Asia Lions - Tokyo -2.5 @1.90 sus tg</code>. Lo que escribas sustituye a lo leído.\n"
            "Si solo cambia lo que cogiste, basta la línea y la cuota: <code>Over 229.5 @ 1.85</code>.\n"
            "Si lo que se ha movido es Pinnacle (alertas de BetAlert): <code>pin -10.5 1.95</code>.\n"
            "Si no era un pick sino tu apuesta, escríbela con el importe: <code>… 10€ b365</code>.\n"
            "<i>Más rápido: desliza la tarjeta para responderle y escríbelo ahí.</i>", parse_mode=ParseMode.HTML)
    elif op == "bfx":                    # ✏️ the bet read (alone in its read) written again
        context.user_data["await"] = ("bet_fix", int(parts[1]), None)
        await q.message.reply_text(FIX_BET_PROMPT, parse_mode=ParseMode.HTML)
    elif op == "vf":                     # ✏️ this bet of the one-by-one viewer written again
        context.user_data["await"] = ("bet_fix", int(parts[1]), int(parts[3]))
        await q.message.reply_text(FIX_BET_PROMPT, parse_mode=ParseMode.HTML)
    elif op == "pt":                     # "not this tipster": choose another
        pick = db.get_pick(user_id, int(parts[1]))
        if pick:
            await q.edit_message_reply_markup(_pick_keyboard(user_id, pick["id"]))
    elif op == "pd":
        db.delete_pick(user_id, int(parts[1]))
        await q.edit_message_text("Pick borrado.")
    elif op == "pdl":                    # from /picks: delete and show the list again
        db.delete_pick(user_id, int(parts[1]))
        await q.edit_message_text(parse_mode=ParseMode.HTML, **picks_view(user_id))
    elif op == "pdm":                    # every pick of that forwarded message
        pick = db.get_pick(user_id, int(parts[1]))
        if pick and pick.get("channel"):
            n = db.delete_message_picks(user_id, pick["channel"], pick["posted_at"])
        else:
            n = sum(db.delete_pick(user_id, i) for i in (db.sibling_picks(user_id, pick) if pick else [int(parts[1])]))
        await q.edit_message_text("Borrado%s." % (" (%d picks)" % n if n > 1 else "") if n else "Ya estaba borrado.")
    elif op == "pl":                     # /lista: the list's tipster
        context.user_data["await"] = ("picklist", int(parts[1]))
        await q.edit_message_text("Pega ahora la lista de <b>%s</b> (puede ser larga)." % esc(
            (db.tipster(int(parts[1])) or {}).get("name", "?")), parse_mode=ParseMode.HTML)
    elif op == "pln":
        context.user_data["await"] = ("tipster_list",)
        await q.message.reply_text("Escribe el nombre del tipster:")
    elif op == "ga":
        ids = [int(x) for x in parts[1].split("-")]
        try:
            gid, f, label = service.make_group(user_id, ids, allow_approx=False)
        except ValueError as e:
            await q.edit_message_text("" + str(e))
            return
        await q.edit_message_text("Grupo %d: <b>%s @ %.3f</b> · %s" % (
            gid, esc(label), f.odds, money(f.stake)), parse_mode=ParseMode.HTML)
    elif op in ("v", "vs", "vx", "vu"):  # one bet at a time
        await on_view(context, q, user_id, parts)
    elif op == "ball":                   # «Todas a un tipster…»: the tipster buttons, behind one tap
        await q.edit_message_reply_markup(all_to_one_keyboard(user_id, int(parts[1])))
    elif op == "bsum":                   # back to the summary's buttons
        bid = int(parts[1])
        left = [b["id"] for b in db.bets_where(user_id, "batch_id=? AND state='draft'", (bid,))]
        m = batch_message(user_id, {"new": left, "batch_id": bid, "updated": [], "dups": 0, "failed": 0,
                                    "left": True})
        await q.edit_message_reply_markup(m.get("reply_markup"))
    elif op == "ud":                     # undo one change of the log
        try:
            act = undo.undo(user_id, int(parts[1]))
            note = esc(act.summary or "Deshecho") + "."
        except undo.UndoError as e:
            note = "No se puede deshacer: %s." % esc(str(e))
        await q.edit_message_text(parse_mode=ParseMode.HTML, **undo_view(user_id, note))
        return
    elif op == "udl":                    # "Deshacer" on a message: the list of changes
        await context.bot.send_message(q.message.chat_id, parse_mode=ParseMode.HTML, **undo_view(user_id))
        return
    elif op == "un":                     # undo a save: back to drafts
        tid = int(parts[2]) or None
        await show_undo(context, q, user_id, int(parts[1]), tid)
    elif op == "gs":                     # undo an automatic merge
        gid = int(parts[1])
        g = db.get_group(user_id, gid)
        n = db.ungroup(user_id, gid)
        if q.message.reply_markup:
            rows = [r for r in q.message.reply_markup.inline_keyboard
                    if not any(b.callback_data == q.data for b in r)]
            await q.edit_message_reply_markup(InlineKeyboardMarkup(rows) if rows else None)
        await q.message.reply_text(
            "«%s» separada en %d apuestas sueltas. No se volverán a unir solas." % (g["label"], n)
            if n and g else "Ese grupo ya no existe.")
    elif op == "gx":
        await q.edit_message_reply_markup(None)


# ── commands ────────────────────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await reply(update.message, HELP, reply_markup=InlineKeyboardMarkup([web_row(update.message.from_user.id)]))


MONTH_NAMES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
               "septiembre", "octubre", "noviembre", "diciembre"]


def _parse_month(arg):
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", arg)
    if m:
        return "%s-%02d" % (m.group(1), int(m.group(2)))
    key = arg[:3].lower()
    if key in MONTHS_ES and len(arg) >= 3 and any(n.startswith(arg.lower()) for n in MONTH_NAMES):
        now = now_local()
        month = MONTHS_ES[key]
        year = now.year if month <= now.month else now.year - 1
        return "%d-%02d" % (year, month)
    return None


def find_tipster(user_id, name):
    """An existing tipster by its name or the unique start of it; None if none."""
    name = " ".join((name or "").split()).lower()
    tips = db.tipsters(user_id)
    exact = [t for t in tips if t["name"].lower() == name]
    starts = [t for t in tips if t["name"].lower().startswith(name)]
    hit = exact or (starts if len(starts) == 1 else [])
    return hit[0] if name and hit else None


def export_args(user_id, args):
    """/exportar [tipster] [todo | mes] -> (mode, month, tipster or None, error)."""
    mode, month, rest = "new", None, []
    for a in args or []:
        if a.lower() in ("todo", "all"):
            mode = "all"
        elif _parse_month(a):
            mode, month = "month", _parse_month(a)
        else:
            rest.append(a)
    tip = None
    if rest:
        tip = find_tipster(user_id, " ".join(rest))
        if not tip:
            names = ", ".join(t["name"] for t in db.tipsters(user_id)) or "ninguno todavía"
            return mode, month, None, ("No entiendo «%s»: no es un mes ni uno de tus tipsters (%s).\n"
                                       "Ej.: <code>/exportar Gamester</code>, <code>/exportar oct</code>, "
                                       "<code>/exportar Gamester todo</code>." % (esc(" ".join(rest)), esc(names)))
    return mode, month, tip, None


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    mode, month, tip, err = export_args(user_id, context.args)
    if err:
        await reply(update.message, err)
        return
    files, pending = service.build_exports(user_id, mode, month, tip["id"] if tip else None)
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
        await reply(update.message, "No hay apuestas resueltas %s%s para exportar.%s%s" % (
            "nuevas" if mode == "new" else "en ese periodo",
            " de %s" % esc(tip["name"]) if tip else "",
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
    tail = "Importa cada archivo en Bet-Analytix (uno por tipster%s)." % ("" if mode == "new" else " y mes")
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
        service.bet_edited(user_id, bet_id, {field})
        if b.get("group_id") and field in ("odds", "stake"):
            service.rebuild_group(user_id, b["group_id"])
    await reply(update.message, "" + fmt_bet(db.get_bet(user_id, bet_id)))


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    if not ids:
        await reply(update.message, "Uso: <code>/borrar 12</code>")
        return
    service.discard_bets(update.message.from_user.id, ids)
    await reply(update.message, "Eliminada%s: %s" % ("" if len(ids) == 1 else "s",
                                                       ", ".join("#%d" % i for i in ids)))


async def cmd_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    ids = [int(a.lstrip("#")) for a in (context.args or []) if a.lstrip("#").isdigit()]
    force = any(a.lower() in ("forzar", "force", "!") for a in (context.args or []))
    try:
        gid, f, label = service.make_group(user_id, ids, allow_approx=True, force=force)
    except service.DifferentMatch as e:
        await reply(update.message, "%s\nSi son el mismo partido, únelas con: <code>/unir %s forzar</code>" % (
            esc(e), " ".join(str(i) for i in ids)))
        return
    except ValueError as e:
        await reply(update.message, "%s\nUso: <code>/unir 12 13</code>" % esc(e))
        return
    text = "Grupo %d: <b>%s @ %.3f</b> · %s" % (gid, esc(label), f.odds, money(f.stake))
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
    await reply(update.message, "Tipster <b>%s</b> creado." % esc(name))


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
    await reply(update.message, "Tu panel. El enlace vale 15 minutos.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Abrir la web", url=link)]]))


def _backup_doc():
    """A consistent copy of the database, even with a write going on: SQLite's
    own backup, not the file read byte by byte (which could catch half a write)."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "copy.db")
        src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with open(path, "rb") as f:
            doc = io.BytesIO(f.read())
    doc.name = "bettracker_%s.db" % now_local().strftime("%Y-%m-%d_%H%M")
    return doc


async def cmd_stake(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/stake: how much the line alerts say to put (Kelly, bankroll, caps)."""
    user_id = update.message.from_user.id
    arg = " ".join(context.args or []).strip()
    if arg:
        err = staking.update(user_id, arg)
        if err:
            await reply(update.message, esc(err) + "\n\n" + staking.plan_text(user_id))
            return
    await reply(update.message, ("✅ Guardado.\n\n" if arg else "") + staking.plan_text(user_id))


async def cmd_extension(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/extension: the code to paste in the extension (Configuración → Bot), so
    it can send you the alerts it follows in OddsHub."""
    if not PUBLIC_URL:
        await reply(update.message, "Necesita el dominio público de Railway (Settings → Networking → Generate Domain).")
        return
    await reply(update.message,
                "Pega esto en la extensión (⚙️ Configuración → <b>Bot</b>). Solo sirve para mandarte alertas, "
                "vale un año y no lo compartas:\n\n<code>%s</code>%s" % (
                    esc(web.ext_code(update.message.from_user.id)),
                    "\n\nLas alertas te llegan por el bot de alertas: ábrelo y pulsa Iniciar una vez." if ALERTS_BOT_TOKEN else
                    "\n\nLlegan por este bot. Para que vayan a otro, crea uno con @BotFather y pon su token en Railway "
                    "como <code>ALERTS_BOT_TOKEN</code>."))


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_document(document=_backup_doc(), caption="Copia de seguridad")


BACKUP_DAY = "backup_day"            # settings of user 0: the day of the last daily copy
BACKUP_MAX = 45 * 1024 * 1024        # Telegram takes files up to 50 MB: over this, zipped


async def daily_backup(tg, now=None):
    """A copy of the database to each user's chat, once a day from BACKUP_HOUR
    on (kept in the database, so a restart neither repeats nor skips it).
    Returns whether today's was sent now."""
    now = now or now_local()
    today = now.strftime("%Y-%m-%d")
    if BACKUP_HOUR < 0 or now.hour < BACKUP_HOUR or db.setting(0, BACKUP_DAY) == today:
        return False
    sent = 0
    for user_id in sorted(ALLOWED_USERS):
        if not db.count_live(user_id):
            continue
        doc = await asyncio.to_thread(_backup_doc)
        if doc.getbuffer().nbytes > BACKUP_MAX:
            doc = await asyncio.to_thread(_zipped, doc)
        try:
            await tg.bot.send_document(user_id, document=doc, disable_notification=True,
                                       caption="🗄 Copia de seguridad diaria")
            sent += 1
        except Exception:
            log.exception("daily backup not sent")
            return False                               # tried again in a while
    db.set_setting(0, BACKUP_DAY, today)
    return bool(sent)


def _zipped(doc):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(doc.name, doc.getvalue())
    out.seek(0)
    out.name = doc.name + ".zip"
    return out


async def backups(tg, every=1800):
    while True:
        try:
            await daily_backup(tg)
        except Exception:
            log.exception("daily backup failed")
        await asyncio.sleep(every)


def wipe_options(user_id, now=None):
    """Buttons for /borrartodo: everything, or everything uploaded before the
    last hour / before today (what you have just uploaded stays)."""
    now = now or now_local()
    n = db.count_live(user_id)
    rows = []
    for label, cut in (("la última hora", now - timedelta(hours=1)),
                       ("hoy", now.replace(hour=0, minute=0, second=0, microsecond=0))):
        old = len(db.live_before(user_id, cut.strftime("%Y-%m-%d %H:%M")))
        if 0 < old < n and not any(r[1] == old for r in rows):
            rows.append(("Las antiguas (%d) · se quedan las de %s (%d)" % (old, label, n - old), old,
                         "wipe:before:" + cut.strftime("%Y%m%d%H%M")))
    return n, rows


async def cmd_wipe(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    args = " ".join(context.args or [])
    if args:                                            # /borrartodo antes 30/11 22:30
        when = parse_user_date(re.sub(r"^\s*antes\s*(de\s*)?", "", args, flags=re.I))
        if not when:
            await reply(update.message, "Uso: <code>/borrartodo antes 02/12 22:30</code>")
            return
        when = when if len(when) > 10 else when + " 00:00"
        old = db.live_before(user_id, when)
        if not old:
            await reply(update.message, "No hay apuestas subidas antes de esa hora.")
            return
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("Sí, borrar las %d" % len(old),
                                                         callback_data="wipe:before:" + re.sub(r"\D", "", when)),
                                    InlineKeyboardButton("Cancelar", callback_data="wipe:no")]])
        await reply(update.message, "⚠️ Borrar las <b>%s</b> subidas antes del %s. Las demás se quedan."
                    % (plural(len(old), "apuesta"), esc(when)), reply_markup=kb)
        return
    n, rows = wipe_options(user_id)
    kb = [[InlineKeyboardButton(label, callback_data=data)] for label, _, data in rows]
    if n:
        kb.append([InlineKeyboardButton("Todas las apuestas (%d)" % n, callback_data="wipe:yes")])
    kb.append([InlineKeyboardButton("Absolutamente todo", callback_data="wipe:all")])
    kb.append([InlineKeyboardButton("Cancelar", callback_data="wipe:no")])
    await reply(update.message,
                "⚠️ <b>Borrar apuestas</b> (%s en total, pendientes de guardar incluidas).\n"
                "• <b>Las antiguas</b>: se quedan las que acabas de subir; las borradas van a la Papelera de la web "
                "y se pueden recuperar.\n"
                "• <b>Todas las apuestas</b>: empiezas de cero; tipsters, filtros y picks se quedan.\n"
                "• <b>Absolutamente todo</b>: apuestas, picks, lo recordado de OddsHub, la Papelera y todos los "
                "tipsters menos %s.\n"
                "Nada de esto se puede deshacer: antes de borrar te mando una copia de la base de datos.\n"
                "<i>Otra hora: <code>/borrartodo antes 02/12 22:30</code></i>" % (
                    plural(n, "apuesta"), ", ".join(db.BUILT_IN_TIPSTERS)),
                reply_markup=InlineKeyboardMarkup(kb))


COMMANDS = [                                    # the menu: the rest still work, but the web does them better
    ("web", "Abrir la web"),
    ("deshacer", "Deshacer un cambio"),
    ("picks", "Últimos picks"),
    ("estadisticas", "Beneficio y yield por tipster"),
    ("graficas", "Gráficas de OddsHub"),
    ("stake", "Stake de las alertas de línea"),
    ("extension", "Código para que la extensión te mande las alertas"),
    ("exportar", "CSV para Bet-Analytix"),
    ("ayuda", "Cómo funciona"),
]


def build_application(token, updater=True):
    # updates are handled concurrently: a history that takes minutes to read
    # doesn't hold back buttons, picks or the next message
    builder = Application.builder().token(token).concurrent_updates(True)
    if not updater:
        builder = builder.updater(None)
    app = builder.build()
    app.add_handler(TypeHandler(Update, access_gate), group=-1)
    for name, fn in [("start", cmd_start), ("ayuda", cmd_start), ("pendientes", browse.cmd_pending),
                     ("apuestas", browse.cmd_bets), ("buscar", browse.cmd_search), ("exportar", cmd_export), ("handicap", cmd_handicap), ("deshacer", cmd_undo), ("editar", cmd_edit),
                     ("borrar", cmd_delete), ("unir", cmd_join), ("separar", cmd_split),
                     ("tipsters", cmd_tipsters), ("nuevotipster", cmd_add_tipster),
                     ("borrartipster", cmd_del_tipster), ("estadisticas", stats_view.cmd_stats),
                     ("stats", stats_view.cmd_stats), ("resumen", stats_view.cmd_stats),
                     ("summary", stats_view.cmd_stats), ("graficas", stats_view.cmd_graphs),
                     ("graph", stats_view.cmd_graphs), ("unidad", stats_view.cmd_unit),
                     ("web", cmd_web), ("lista", cmd_list), ("picks", cmd_picks),
                     ("backup", cmd_backup), ("borrartodo", cmd_wipe), ("stake", cmd_stake),
                     ("extension", cmd_extension)]:
        app.add_handler(CommandHandler(name, tracked(fn)))
    app.add_handler(CallbackQueryHandler(tracked(browse.on_browse), pattern=r"^l"))
    app.add_handler(CallbackQueryHandler(stats_view.on_stats, pattern=r"^es:"))
    app.add_handler(CallbackQueryHandler(stats_view.on_graphs, pattern=r"^gx:"))
    app.add_handler(CallbackQueryHandler(tracked(on_callback)))
    # forwarded from a tipster's channel: a pick, not a bet (before the photo / text handlers)
    app.add_handler(MessageHandler(filters.FORWARDED & (filters.PHOTO | filters.Document.IMAGE | filters.TEXT
                                                        | filters.CAPTION), on_forward))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo))
    app.add_handler(MessageHandler(
        filters.Document.MimeType("text/plain") | filters.Document.MimeType("text/csv")
        | filters.Document.FileExtension("txt") | filters.Document.FileExtension("csv"),
        on_text_file))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    return app


async def publish_commands(app):
    await app.bot.set_my_commands([BotCommand(n, d) for n, d in COMMANDS])


async def tell_cut_readings(tg):
    """After a restart: the reads it cut short say so instead of 'Leyendo…' forever."""
    for chat_id, message_id in db.readings_cut():
        try:
            await tg.bot.edit_message_text(
                "⚠️ El bot se reinició mientras leía esto y no terminó. Vuelve a mandarlo "
                "(lo que ya estuviera guardado no se repite).", chat_id=chat_id, message_id=message_id)
        except Exception as e:
            log.info("could not mark cut read %s/%s: %s", chat_id, message_id, e)
