"""Formatting and keyboards shared by the Telegram handlers."""

import html
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from . import db
from .betlogic import STATUS_ES, deduced_note, realized_profit, split_reasons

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
    tags = ["🏦 " + esc(b["bookmaker"])] if b.get("bookmaker") else []
    if b.get("clv") is not None:
        tags.append("CLV %+.1f%%" % b["clv"] + (" (cierre %.2f)" % b["closing_odds"] if b.get("closing_odds") else ""))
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


def fmt_cluster(legs, label, title="🔗 <b>Una apuesta</b>"):
    """Several bets shown as the one bet they are (or will be) in Bet-Analytix:
    a header with the merged label, total stake and result, then each line."""
    first = legs[0]
    stake = sum(l["stake"] or 0 for l in legs)
    profits = [realized_profit(l) for l in legs]
    result = ""
    if all(p is not None for p in profits):
        result = " · %s%s" % ("+" if sum(profits) >= 0 else "", money(sum(profits)))
    out = ["%s: <b>%s</b> · %s%s · %d líneas" % (title, esc(label), money(stake), result, len(legs)),
           "    " + esc(first.get("event") or "¿partido?")]
    dates = [l.get("placed_at") or l.get("kickoff") for l in legs if l.get("placed_at") or l.get("kickoff")]
    if dates:
        out.append("    📅 " + fmt_when(min(dates)))
    for l in sorted(legs, key=lambda l: (l.get("line") is None, l.get("line") or 0, l["id"])):
        out.append("    • #%d %s @ %s · %s · %s" % (
            l["id"], esc(l.get("selection") or l.get("market_raw") or "?"),
            "%.2f" % l["odds"] if l.get("odds") else "¿cuota?",
            money(l["stake"]) if l.get("stake") else "¿stake?", STATUS_ES.get(l["status"], l["status"])))
    deduced_any = [l for l in legs if split_reasons(l)[1]]
    if deduced_any:
        out.append("    ℹ️ Partido/fecha de %s tomados de otra línea del mismo partido" % ", ".join(
            "#%d" % l["id"] for l in deduced_any))
    for l in legs:
        warnings = split_reasons(l)[0]
        if warnings:
            out.append("    ⚠️ #%d: %s" % (l["id"], esc("; ".join(warnings))))
    return "\n".join(out)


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
