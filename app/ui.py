"""Formatting and keyboards shared by the Telegram handlers."""

import html
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from . import db
from .betlogic import STATUS_ES, deduced_note, split_reasons

RESULT_CODES = {"w": "won", "l": "lost", "v": "void", "hw": "half_won",
                "hl": "half_lost", "co": "cashout"}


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
    warnings, deduced = split_reasons(b)
    if deduced:
        line += "\n    ℹ️ " + esc(deduced_note(deduced))
    if warnings:
        line += "\n    ⚠️ " + esc("; ".join(warnings))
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
