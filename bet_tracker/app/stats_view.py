"""/estadisticas: per-tipster stats as text + a PNG chart."""

import logging
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from . import charts, db, graphs, stats
from .ui import esc, money

log = logging.getLogger(__name__)


def signed(v):
    return ("+" if v >= 0 else "−") + money(abs(v))


def month_name(m):
    try:
        return datetime.strptime(m, "%Y-%m").strftime("%m/%Y")
    except ValueError:
        return m


def summary_lines(s):
    if not s["n"]:
        return ["Sin apuestas resueltas."]
    lines = [
        "%d apuesta%s · %d✅ %d❌ %d↩️ · acierto %.1f%%" % (
            s["n"], "" if s["n"] == 1 else "s", s["wins"], s["losses"], s["pushes"], s["hit_rate"]),
        "Apostado %s · Beneficio <b>%s</b> · Yield <b>%+.1f%%</b>" % (
            money(s["staked"]), signed(s["profit"]), s["yield"]),
    ]
    extra = ["Cuota media %.2f" % s["avg_odds"]]
    if s["streak"]:
        extra.append("Racha %d%s" % (s["streak"][1], "✅" if s["streak"][0] == "W" else "❌"))
    if s["max_drawdown"]:
        extra.append("Máx. caída −%s" % money(s["max_drawdown"]))
    lines.append(" · ".join(extra))
    return lines


def format_report(rep):
    out = ["<b>%s</b>" % esc(rep["name"])]
    out += summary_lines(rep["total"])
    l30 = rep["last30"]
    if l30["n"] and l30["n"] != rep["total"]["n"]:
        out.append("Últimos 30 días: %s (%d apuestas, yield %+.1f%%)" % (
            signed(l30["profit"]), l30["n"], l30["yield"]))
    if rep["pending"]:
        out.append("%d pendiente%s · %s en juego" % (
            rep["pending"], "" if rep["pending"] == 1 else "s", money(rep["at_risk"])))
    if rep["tipster_id"] is None and len(rep["tipsters"]) > 1:
        out.append("\n<b>Ranking</b>")
        for i, t in enumerate(rep["tipsters"], 1):
            out.append("%d. %s · %d · %s · %+.1f%%%s" % (
                i, esc(t["name"]), t["n"], signed(t["profit"]), t["yield"],
                " · %d⏳" % t["pending"] if t["pending"] else ""))
    if len(rep.get("books") or []) > 1:
        out.append("\n<b>Por casa</b>")
        for b in rep["books"]:
            out.append("🏦 %s · %d · %s · %+.1f%%%s" % (
                esc(b["name"]), b["n"], signed(b["profit"]), b["yield"],
                " · %d⏳" % b["pending"] if b["pending"] else ""))
    if len(rep.get("channels") or []) > 1:
        out.append("\n<b>Por canal</b>")
        for b in rep["channels"]:
            out.append("📣 %s · %d · %s · %+.1f%%%s" % (
                esc(b["name"]), b["n"], signed(b["profit"]), b["yield"],
                " · %d⏳" % b["pending"] if b["pending"] else ""))
    months = [(m, s) for m, s in rep["months"].items()][-6:]
    if months:
        out.append("\n<b>Por mes</b>")
        for m, s in reversed(months):
            out.append("%s · %d · %s · %+.1f%%" % (month_name(m), s["n"], signed(s["profit"]), s["yield"]))
    return "\n".join(out)


def keyboard(user_id, current):
    rows, row = [], []
    for t in db.tipsters(user_id):
        mark = "• " if t["id"] == current else ""
        row.append(InlineKeyboardButton(mark + t["name"], callback_data="es:%d" % t["id"]))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(("• " if current is None else "") + "Todos", callback_data="es:0")])
    rows.append([InlineKeyboardButton("📈 Gráficas de OddsHub", callback_data="gx:m:all")])
    return InlineKeyboardMarkup(rows)


async def send_stats(bot, chat_id, user_id, tipster_id):
    rep = stats.report(user_id, tipster_id)
    await bot.send_message(chat_id, format_report(rep), parse_mode=ParseMode.HTML,
                           reply_markup=keyboard(user_id, tipster_id))
    if not rep["total"]["n"]:
        return
    try:
        if tipster_id:
            png = charts.tipster_chart(rep, rep["color_order"])
        else:
            png = charts.compare_chart(rep, rep["color_order"])
        await bot.send_photo(chat_id, photo=png)
    except Exception:
        log.exception("chart failed")


# ── 📈 Gráficas de OddsHub: the stake calculator bot's /summary graphs ─
# Only OddsHub's bets, in euros with the unit's history pasted from the
# extension (unit_table): nothing guessed. Without it, in units.
KIND_OF = {"o": "overview", "b": "breakdown", "t": "trends", "q": "quality", "c": "clv", "f": "profiles", "a": "all"}
CODE_OF = {v: k for k, v in KIND_OF.items()}
WORDS = {"general": "overview", "resumen": "overview", "desglose": "breakdown", "tendencias": "trends",
         "calidad": "quality", "perfiles": "profiles", "todas": "all", "todo": "all"}
NO_TABLE = ("Van en <b>unidades</b>: para verlas en euros, copia el valor de la unidad desde la extensión "
            "(Casas y saldos → Valor de la unidad por fechas → 📋 Copiar para BetTracker) y pégamelo aquí.")


def plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _euros(v):
    return ("%.2f" % v).rstrip("0").rstrip(".").replace(".", ",") + " €"


def _when(f):
    return "%s/%s/%s %s" % (f[8:10], f[5:7], f[:4], f[11:16]) if len(f) >= 16 else f


def _scope(user_id, period):
    steps = stats.oddshub_steps(user_id)
    name = "OddsHub · 1u = " + " → ".join(_euros(x) for _, x in steps) if steps else "OddsHub · en unidades"
    p = graphs.period_of(period)
    return name + (" · " + p[2] if p else "")


def graphs_menu(period="all"):
    def b(text, kind):
        return [InlineKeyboardButton(text, callback_data="gx:%s:%s" % (CODE_OF[kind], period))]
    return InlineKeyboardMarkup([
        b("📈 General — beneficio + yield por mes", "overview"),
        b("🧮 Desglose — cuotas y EV", "breakdown"),
        b("📉 Tendencias — yield móvil + semanas", "trends"),
        b("🎯 Calidad — calibración y esperado vs real", "quality"),
        b("📊 CLV — por apuesta, EV vs CLV y distribución", "clv"),
        b("🏷 Perfiles — perfil y deporte", "profiles"),
        b("🗂 Las seis", "all"),
        [InlineKeyboardButton("📅 Por mes / periodo…", callback_data="gx:p:%s" % period)],
    ])


def period_menu(user_id):
    settled = stats.oddshub_units(user_id)
    months = sorted({(u.get("date") or "")[:7] for u in settled if len(u.get("date") or "") >= 7}, reverse=True)[:6]
    rows, row = [], []
    for m in months:
        row.append(InlineKeyboardButton(month_name(m), callback_data="gx:m:%s" % m))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Últimos %dd" % n, callback_data="gx:m:last%d" % n) for n in (7, 30, 90)])
    rows.append([InlineKeyboardButton("🗂 Todo", callback_data="gx:m:all")])
    return InlineKeyboardMarkup(rows)


def menu_text(user_id, period):
    head = "<b>📈 Gráficas de OddsHub</b> (%s)" % esc(_scope(user_id, period))
    return head if stats.oddshub_steps(user_id) else head + "\n" + NO_TABLE


async def send_graphs(bot, chat_id, user_id, which="all", period="all"):
    steps = stats.oddshub_steps(user_id)
    settled = graphs.in_period(stats.oddshub_units(user_id, steps), period)
    scope = _scope(user_id, period)
    if len(settled) < 2:
        await bot.send_message(chat_id, "No hay apuestas de OddsHub resueltas suficientes para graficar (%s).\n"
                               "Sube el CSV de OddsHub (My Bets → Export CSV) entero: las importaciones de antes "
                               "no guardaban el EV, la cuota justa ni el perfil." % esc(scope),
                               parse_mode=ParseMode.HTML)
        return
    marks = [(f, _euros(x)) for f, x in steps[1:]]
    bufs, err = graphs.build(settled, which, unit="€" if steps else "u", marks=marks)
    if not bufs:
        msg = ("Ninguna apuesta de OddsHub tiene CLV todavía." if err == "no_clv"
               else "Las apuestas no tienen fechas que se puedan dibujar." if err == "no_dates"
               else "No he podido hacer las gráficas: " + esc(err or "?"))
        await bot.send_message(chat_id, msg, parse_mode=ParseMode.HTML)
        return
    for i, buf in enumerate(bufs):
        kind = buf.name.rsplit(".", 1)[0]
        head = "%d/%d · " % (i + 1, len(bufs)) if len(bufs) > 1 else ""
        await bot.send_photo(chat_id, photo=buf, caption=head + graphs.CAPTIONS_EV.get(kind, "") + " · " + scope)
    if not steps:
        await bot.send_message(chat_id, NO_TABLE, parse_mode=ParseMode.HTML)


async def on_graphs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    parts = q.data.split(":")
    op, period = parts[1], parts[-1]
    uid = q.from_user.id
    if op == "m":
        await q.answer()
        await q.message.reply_text(menu_text(uid, period), parse_mode=ParseMode.HTML, reply_markup=graphs_menu(period))
    elif op == "p":
        await q.answer()
        await q.message.reply_text("<b>📅 ¿Qué periodo?</b>", parse_mode=ParseMode.HTML, reply_markup=period_menu(uid))
    else:
        await q.answer("Haciendo las gráficas…")
        await send_graphs(context.bot, q.message.chat_id, uid, KIND_OF.get(op, "all"), period)


async def cmd_graphs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/graficas [tipo] [periodo]: tipo general|desglose|tendencias|calidad|clv|perfiles|todas;
    periodo 2026-11 | last30. Without a type, the menu."""
    msg = update.message
    which, period = None, "all"
    for a in context.args or []:
        w = a.lower()
        if w in graphs.KINDS or w in WORDS or w == "all":
            which = WORDS.get(w, w)
        elif graphs.period_of(w):
            period = w
        elif w != "oddshub":
            await msg.reply_text("No entiendo «%s». Usa /graficas y elige con los botones." % a)
            return
    if which:
        await send_graphs(context.bot, msg.chat_id, msg.from_user.id, which, period)
        return
    await msg.reply_text(menu_text(msg.from_user.id, period), parse_mode=ParseMode.HTML,
                         reply_markup=graphs_menu(period))


def unit_table_text(user_id, saved=False):
    """The unit's history, and how many of OddsHub's bets fall under each value."""
    steps = stats.oddshub_steps(user_id)
    if not steps:
        return "<b>Valor de la unidad de OddsHub</b>: no me lo has pasado.\n" + NO_TABLE
    dates = [stats.oh_date(b, oh) for b, oh in stats._oh_rows(user_id)]
    lines = ["✅ <b>Valor de la unidad guardado</b>, tal cual viene de la extensión:" if saved
             else "<b>Valor de la unidad de OddsHub</b> (de la extensión):"]
    for i, (f, x) in enumerate(steps):
        until = steps[i + 1][0] if i + 1 < len(steps) else None
        n = sum(1 for d in dates if d >= f and (until is None or d < until))
        lines.append("• desde el %s: 1u = <b>%s</b> · %s de OddsHub" % (_when(f), _euros(x), plural(n, "apuesta")))
    before = sum(1 for d in dates if d < steps[0][0])
    if before:
        lines.append("⚠️ %s de OddsHub son anteriores al %s: van con %s, como en la extensión."
                     % (plural(before, "apuesta"), _when(steps[0][0]), _euros(steps[0][1])))
    lines.append("\nCada apuesta de OddsHub va en euros con la unidad de su fecha (unidades × valor), como el CSV "
                 "para Bet-Analytix. Si cambias la unidad, cópialo otra vez de la extensión y pégamelo: "
                 "lo nuevo sustituye a lo anterior.")
    return "\n".join(lines)


async def cmd_unit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/unidad: the unit's history pasted from the extension."""
    await update.message.reply_text(unit_table_text(update.message.from_user.id), parse_mode=ParseMode.HTML)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    arg = " ".join(context.args or []).strip().lower()
    tid = None
    if arg:
        match = [t for t in db.tipsters(msg.from_user.id) if t["name"].lower().startswith(arg)]
        if not match:
            await msg.reply_text("No encuentro ese tipster. Usa /estadisticas y elige con los botones.")
            return
        tid = match[0]["id"]
    await send_stats(context.bot, msg.chat_id, msg.from_user.id, tid)


async def on_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    tid = int(q.data.split(":")[1]) or None
    await send_stats(context.bot, q.message.chat_id, q.from_user.id, tid)
