"""The alerts bot: a second Telegram bot (ALERTS_BOT_TOKEN) only for the
alerts the extension follows in OddsHub, so they don't get mixed with the
tracker's chat. Same server, same data:

- the alert's message (live_alerts) comes from here, with «⏹ Parar»;
- answering it with your bet ("40€ -12.5 @1.83 betfair") counts in the
  alert's cap (staking.note_bet); the bet itself is recorded by the tracker
  as always (the extension, or sending it to the tracker's bot);
- an alert forwarded (or pasted) here is queued for the extension, which looks
  its match up in OddsHub (live_alerts.enqueue): BetAlert's, followed live as
  if read in Telegram; any other, once: in which casas it is and at what odds;
- /start once, so the bot may write to you.
Without ALERTS_BOT_TOKEN the alerts come from the tracker's bot as before.
"""

import html
import logging

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, TypeHandler, filters)

from . import db, live_alerts, staking
from .config import ALLOWED_USERS

log = logging.getLogger("bettracker.alerts")


async def _gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user is None or user.id in ALLOWED_USERS:
        return
    if update.message:
        await update.message.reply_text("Bot privado.")
    elif update.callback_query:
        await update.callback_query.answer("No autorizado")
    raise ApplicationHandlerStop


START = ("📡 Aquí te mando las alertas que sigas desde la extensión («Buscar en OddsHub» → «Mandar al bot y seguir»): "
         "dónde meterla, su EV y el stake, y voy editando el mensaje según se mueven las cuotas.\n\n"
         "¿Una alerta que no ha leído la extensión? Reenvíamela (o pégala) y la busco en OddsHub igual.\n\n"
         "Responde a una alerta con lo que has metido (<code>40€ -12.5 @1.83 betfair</code>, una apuesta por línea) "
         "y cuenta en su tope. Las apuestas se siguen guardando en el tracker como siempre.")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(START, parse_mode=ParseMode.HTML)


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    parts = (q.data or "").split(":")
    if parts[0] != "xs" or len(parts) < 2 or not parts[1].isdigit():
        return
    pid = int(parts[1])
    live_alerts.stop(q.from_user.id, pid)
    try:
        await q.edit_message_reply_markup(live_alerts.keyboard(pid, stopped=True, separate=True))
    except Exception:
        pass
    await context.bot.send_message(q.message.chat_id, "⏹ Dejo de actualizar esa alerta.",
                                   reply_to_message_id=q.message.message_id)


def _origin_title(msg):
    o = getattr(msg, "forward_origin", None)
    chat = getattr(o, "chat", None) or getattr(o, "sender_chat", None)
    return (getattr(chat, "title", None) or getattr(o, "sender_user_name", None) or "").strip()


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    uid = msg.from_user.id
    r = msg.reply_to_message
    pid = live_alerts.pick_of_message(uid, r.message_id) if r else None
    text = msg.text or msg.caption or ""
    if not pid and (getattr(msg, "forward_origin", None) or live_alerts.looks_like_alert(text)):
        # an alert sent here (forwarded from its channel, or pasted): the extension looks it up in OddsHub
        title = _origin_title(msg)
        follow = live_alerts.followed(uid, title, text)
        live_alerts.enqueue(uid, (title + "\n" if title and title not in text else "") + text, follow)
        when = "en cuanto la recoja la extensión (Chrome abierto con OddsHub; con «📡 Alertas» abierta va al momento)"
        await msg.reply_text("🔎 Recibida. La busco en OddsHub " + when + (
            " y te mando aquí el mensaje de siempre, en directo." if follow else
            " y te digo en qué casas está y a qué cuota (una vez: en directo solo sigo los canales de BetAlert)."))
        return
    if not pid:
        await msg.reply_text("Reenvíame una alerta (o pégala) y la busco en OddsHub. Para apuntar lo que has metido, "
                             "responde a una alerta (mantén pulsado el mensaje → Responder): "
                             "<code>40€ -12.5 @1.83 betfair</code>.", parse_mode=ParseMode.HTML)
        return
    got = staking.note_bet(uid, pid, msg.text or "")
    if not got:
        await msg.reply_text("Ponle el importe con €: <code>40€ -12.5 @1.83 betfair</code> (una apuesta por línea).",
                             parse_mode=ParseMode.HTML)
        return
    total = sum(b["stake"] for b in staking.placed(uid, pid))
    await msg.reply_text("✅ Apuntado: %s. Llevas <b>%s €</b> en esta alerta; el stake del mensaje lo descuenta "
                         "en la próxima actualización." % (
                             ", ".join(html.escape(staking._bet(b)) for b in got), staking._n(round(total, 2))),
                         parse_mode=ParseMode.HTML)


def build(token, updater=True):
    builder = Application.builder().token(token).concurrent_updates(True)
    if not updater:
        builder = builder.updater(None)
    app = builder.build()
    app.add_handler(TypeHandler(Update, _gate), group=-1)
    app.add_handler(CommandHandler(["start", "ayuda"], cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler((filters.TEXT | filters.CAPTION) & ~filters.COMMAND, on_text))
    return app
