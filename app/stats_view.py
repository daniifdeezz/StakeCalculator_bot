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
    rows.append([InlineKeyboardButton("📈 Gráficas", callback_data="gx:m:%d:all" % (current or 0))])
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


# ── 📈 Gráficas: the stake calculator bot's /summary graphs ─────────────
KIND_OF = {"o": "overview", "b": "breakdown", "t": "trends", "q": "quality", "c": "clv", "f": "profiles", "a": "all"}
CODE_OF = {v: k for k, v in KIND_OF.items()}
WORDS = {"general": "overview", "resumen": "overview", "desglose": "breakdown", "tendencias": "trends",
         "calidad": "quality", "perfiles": "profiles", "todas": "all", "todo": "all"}


ODDSHUB = -1                                       # the "tipster" of the OddsHub graphs


def _units(user_id, tid):
    if tid == ODDSHUB:
        return stats.oddshub_units(user_id, stats.oddshub_steps(user_id)[0] or None)
    settled, _ = stats.units(user_id)
    return [u for u in settled if u["tipster_id"] == tid] if tid else settled


def _euros(v):
    return ("%.2f" % v).rstrip("0").rstrip(".").replace(".", ",") + " €"


def _day(f):
    return "%s/%s/%s" % (f[8:10], f[5:7], f[:4]) if len(f) >= 10 else f


def _oh_name(user_id):
    steps, how = stats.oddshub_steps(user_id)
    if not steps:
        return "OddsHub (unidades: dime cuánto es 1u con /unidad)"
    return "OddsHub · 1u = %s%s" % (" → ".join(_euros(x) for _, x in steps), "" if how == "set" else " (calculado)")


def _marks(user_id, tid):
    if tid != ODDSHUB:
        return ()
    steps = stats.oddshub_steps(user_id)[0]
    return [(f, "1u = " + _euros(x)) for f, x in steps[1:]]


def _scope(user_id, tid, period):
    name = _oh_name(user_id) if tid == ODDSHUB else (db.tipster(tid) or {}).get("name", "?") if tid else "Todos"
    p = graphs.period_of(period)
    return name + (" · " + p[2] if p else "")


def graphs_menu(tid, period):
    def b(text, kind):
        return [InlineKeyboardButton(text, callback_data="gx:%s:%d:%s" % (CODE_OF[kind], tid, period))]
    return InlineKeyboardMarkup([
        b("📈 General — beneficio + yield por mes", "overview"),
        b("🧮 Desglose — cuotas y casas", "breakdown"),
        b("📉 Tendencias — yield móvil + semanas", "trends"),
        b("🎯 Calidad — calibración y esperado vs real", "quality"),
        b("📊 CLV — por apuesta, cuotas, € y distribución", "clv"),
        b("🏷 Perfiles — tipsters y deportes", "profiles"),
        b("🗂 Las seis", "all"),
        [InlineKeyboardButton("📅 Por mes / periodo…", callback_data="gx:p:%d:%s" % (tid, period))],
        [InlineKeyboardButton("↩️ Ver las tuyas", callback_data="gx:m:0:%s" % period) if tid == ODDSHUB
         else InlineKeyboardButton("🟣 Ver las de OddsHub", callback_data="gx:m:%d:%s" % (ODDSHUB, period))],
    ])


def period_menu(user_id, tid):
    settled = _units(user_id, tid or None)
    months = sorted({(u.get("date") or "")[:7] for u in settled if len(u.get("date") or "") >= 7}, reverse=True)[:6]
    rows, row = [], []
    for m in months:
        row.append(InlineKeyboardButton(month_name(m), callback_data="gx:m:%d:%s" % (tid, m)))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("Últimos %dd" % n, callback_data="gx:m:%d:last%d" % (tid, n))
                 for n in (7, 30, 90)])
    rows.append([InlineKeyboardButton("🗂 Todo", callback_data="gx:m:%d:all" % tid)])
    return InlineKeyboardMarkup(rows)


async def send_graphs(bot, chat_id, user_id, tid, which="all", period="all"):
    settled = graphs.in_period(_units(user_id, tid), period)
    scope = _scope(user_id, tid, period)
    if len(settled) < 2:
        extra = ("\nSi ya subiste el CSV de OddsHub, vuelve a subirlo entero una vez: antes no se guardaban "
                 "el EV, la cuota justa ni el perfil." if tid == ODDSHUB and period == "all" else "")
        await bot.send_message(chat_id, "No hay apuestas resueltas suficientes para graficar (%s).%s"
                               % (esc(scope), extra), parse_mode=ParseMode.HTML)
        return
    tips = {t["id"]: t["name"] for t in db.tipsters(user_id)}
    bufs, err = graphs.build(settled, which, tips,
                             unit="u" if tid == ODDSHUB and not stats.oddshub_unit(user_id)[0] else "€",
                             marks=_marks(user_id, tid))
    if not bufs:
        msg = ("Ninguna apuesta tiene CLV todavía (llega con las exportaciones de OddsHub)." if err == "no_clv"
               else "Tus apuestas resueltas no tienen fechas que se puedan dibujar." if err == "no_dates"
               else "No he podido hacer las gráficas: " + esc(err or "?"))
        await bot.send_message(chat_id, msg, parse_mode=ParseMode.HTML)
        return
    for i, buf in enumerate(bufs):
        kind = buf.name.rsplit(".", 1)[0]
        head = "%d/%d · " % (i + 1, len(bufs)) if len(bufs) > 1 else ""
        caps = graphs.CAPTIONS_EV if any(u.get("ev") is not None for u in settled) else graphs.CAPTIONS
        await bot.send_photo(chat_id, photo=buf, caption=head + caps.get(kind, "") + " · " + scope)


async def on_graphs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    _, op, tid, period = q.data.split(":", 3)
    tid = int(tid) or None
    uid = q.from_user.id
    if op == "m":
        await q.answer()
        await q.message.reply_text("<b>📈 ¿Qué gráficas?</b> (%s)" % esc(_scope(uid, tid, period)),
                                   parse_mode=ParseMode.HTML, reply_markup=graphs_menu(tid or 0, period))
    elif op == "p":
        await q.answer()
        await q.message.reply_text("<b>📅 ¿Qué periodo?</b>", parse_mode=ParseMode.HTML,
                                   reply_markup=period_menu(uid, tid or 0))
    else:
        await q.answer("Haciendo las gráficas…")
        await send_graphs(context.bot, q.message.chat_id, uid, tid, KIND_OF.get(op, "all"), period)


async def cmd_graphs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/graficas [tipo] [periodo] [tipster]: tipo general|desglose|tendencias|calidad|clv|perfiles|todas;
    periodo 2026-11 | last30. Without a type, the menu."""
    msg = update.message
    which, period, tid = None, "all", None
    for a in context.args or []:
        w = a.lower()
        if w in graphs.KINDS or w in WORDS or w == "all":
            which = WORDS.get(w, w)
        elif w == "oddshub":
            tid = ODDSHUB
        elif graphs.period_of(w):
            period = w
        else:
            match = [t for t in db.tipsters(msg.from_user.id) if t["name"].lower().startswith(w)]
            if not match:
                await msg.reply_text("No entiendo «%s». Usa /graficas y elige con los botones." % a)
                return
            tid = match[0]["id"]
    if which:
        await send_graphs(context.bot, msg.chat_id, msg.from_user.id, tid, which, period)
        return
    await msg.reply_text("<b>📈 ¿Qué gráficas?</b> (%s)" % esc(_scope(msg.from_user.id, tid, period)),
                         parse_mode=ParseMode.HTML, reply_markup=graphs_menu(tid or 0, period))


UNIT_USE = ("Uso:\n<code>/unidad 10</code> · 1u = 10 € siempre\n"
            "<code>/unidad 15 desde 20/11</code> · subió a 15 € el 20/11 (las de antes, a lo de antes)\n"
            "<code>/unidad quitar 20/11</code> · quita esa subida\n"
            "<code>/unidad auto</code> · que lo calcule yo con las apuestas leídas también de la casa")


def _unit_args(text):
    """'15 desde 20/11' -> (15.0, '2026-11-20'); '10' -> (10.0, ''); else (None, None)."""
    import re
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(?:€|e|eur|euros?)?(?:\s+(?:desde|el|a\s+partir\s+del?)?\s*(.+))?",
                     text.strip(), re.I)
    if not m:
        return None, None
    v = float(m.group(1).replace(",", "."))
    if not 0 < v < 100000:
        return None, None
    if not m.group(2):
        return v, ""
    from .bot import parse_user_date
    when = parse_user_date(m.group(2))
    return (v, when) if when else (None, None)


async def cmd_unit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/unidad [euros [desde fecha]]: what one OddsHub unit was in euros, and
    when it went up, for its graphs."""
    import json
    msg, uid = update.message, update.message.from_user.id
    arg = " ".join(context.args or []).strip()
    low = arg.lower()
    if low in ("auto", "calcular", "borrar"):
        db.set_setting(uid, "oddshub_unit", None)
    elif low.startswith("quitar"):
        from .bot import parse_user_date
        when = parse_user_date(arg[6:].strip()) if arg[6:].strip() else ""
        steps = stats.manual_steps(uid)
        keep = [s for s in steps if not (s[0] and when and s[0][:10] == when[:10])]
        if not when or len(keep) == len(steps):
            await msg.reply_text("No tengo ninguna subida ese día.\n\n" + UNIT_USE, parse_mode=ParseMode.HTML)
            return
        db.set_setting(uid, "oddshub_unit", json.dumps(keep))
    elif arg:
        v, when = _unit_args(arg)
        if v is None:
            await msg.reply_text(UNIT_USE, parse_mode=ParseMode.HTML)
            return
        if not when:
            steps = [("", v)]
        else:
            steps = stats.manual_steps(uid) or stats.guessed_steps(uid)
            if not steps:
                await msg.reply_text("Primero dime cuánto era al principio: <code>/unidad 10</code>, y luego la "
                                     "subida.", parse_mode=ParseMode.HTML)
                return
            steps = [s for s in steps if s[0][:10] != when[:10]] + [(when, v)]
        db.set_setting(uid, "oddshub_unit", json.dumps(sorted(steps)))
    steps, how = stats.oddshub_steps(uid)
    if not steps:
        text = ("No sé cuánto es tu unidad de OddsHub: dímelo con <code>/unidad 10</code> (si 1u = 10 €). "
                "Mientras, sus gráficas van en unidades.\n\n" + UNIT_USE)
    else:
        lines = ["<b>Tu unidad de OddsHub</b> (%s)" % ("la que me dijiste" if how == "set"
                                                       else "calculada con las apuestas leídas también de la casa")]
        for f, x in steps:
            lines.append("• %s: 1u = <b>%s</b>" % ("desde el %s" % _day(f) if f else "al principio", _euros(x)))
        lines.append("\nCada apuesta va en euros con la unidad de su día; las leídas también de la casa, con lo "
                     "que apostaste y ganaste allí.\n\n" + UNIT_USE)
        text = "\n".join(lines)
    await msg.reply_text(text, parse_mode=ParseMode.HTML)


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
