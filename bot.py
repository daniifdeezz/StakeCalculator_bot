import logging
import re
import csv
import io
from datetime import datetime
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# CONFIG
TOKEN = "8611884933:AAETTOuM34wsE8WuwOGr09rWHGRYbnwtD7U"

settings = {
    "bank": 500,
    "unit_size": 10,
    "max_units": 2,
    "kelly": 0.50,
    "min_ev": 0.03,
}

last_parsed = {}
last_result = {}
bet_tracker = {}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def calculate_ev(fair_odds, my_odds):
    prob = 1 / fair_odds
    ev = (my_odds * prob) - 1
    value_pct = my_odds / fair_odds * 100
    if ev > 0:
        raw_stake = (ev / (my_odds - 1)) * settings["kelly"] * settings["bank"]
    else:
        raw_stake = 0
    max_stake = settings["max_units"] * settings["unit_size"]
    capped_stake = min(raw_stake, max_stake)
    units = capped_stake / settings["unit_size"]
    return {
        "prob": prob,
        "ev": ev,
        "value_pct": value_pct,
        "raw_stake": raw_stake,
        "stake": capped_stake,
        "units": units,
        "capped": raw_stake > max_stake,
    }


def parse_alert(text):
    value_match = re.search(r'(\d+\.?\d*)%\s+value bet', text)
    header_value = float(value_match.group(1)) if value_match else None

    bet_match = re.search(r'Bet:\s+(.+?)\s+@\s+([\d.]+)', text)
    if not bet_match:
        return None

    bet_description = bet_match.group(1).strip()
    my_odds = float(bet_match.group(2))

    match_match = re.search(r'([\w\s]+ vs [\w\s]+)', text)
    match_name = match_match.group(1).strip() if match_match else ""

    fair_match = re.search(r'Fair Odds\)\s*\n([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        fair_match = re.search(r'Fair Odds\)\s*([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        return None

    fair_parts = [float(x.strip()) for x in fair_match.group(1).split('-')]

    best_fair = None
    if header_value and len(fair_parts) > 1:
        expected_fair = my_odds / (header_value / 100)
        best_fair = min(fair_parts, key=lambda x: abs(x - expected_fair))
    elif len(fair_parts) == 1:
        best_fair = fair_parts[0]
    else:
        best_fair = min(fair_parts, key=lambda x: abs(x - my_odds))

    return {
        "bet": bet_description,
        "my_odds": my_odds,
        "alerted_odds": my_odds,
        "fair_odds": best_fair,
        "fair_parts": fair_parts,
        "header_value": header_value,
        "match": match_name,
    }


def format_response(parsed, calc, note=""):
    ev_pct = calc["ev"] * 100
    stake = round(calc["stake"])
    units = calc["units"]
    value = calc["value_pct"]
    fair_prob = 1 / parsed["fair_odds"] * 100
    soft_prob = 1 / parsed["my_odds"] * 100
    edge = fair_prob - soft_prob
    capped_note = " (capped at max)" if calc["capped"] else ""

    # Minimum odds to still have MIN_EV edge
    min_odds = parsed["fair_odds"] * (1 + settings["min_ev"])

    if calc["ev"] < 0:
        verdict = "\u274c SKIP - Negative EV"
    elif calc["ev"] < settings["min_ev"]:
        verdict = "\u274c SKIP - Below threshold"
    else:
        verdict = "\u2705 BET"

    lines = [
        verdict,
        "",
        "*" + parsed["bet"] + " @ " + str(parsed["my_odds"]) + "*",
        "Fair odds: " + str(parsed["fair_odds"]),
        "Min odds to bet: " + str(round(min_odds, 3)),
        "",
        "Value: " + str(round(value, 1)) + "%",
        "EV: " + str(round(ev_pct, 2)) + "%",
        "",
        "Pinnacle prob: " + str(round(fair_prob, 1)) + "%",
        "Softbook prob: " + str(round(soft_prob, 1)) + "%",
        "Edge: +" + str(round(edge, 1)) + "%",
        "",
        "Stake: EUR" + str(stake) + " (" + str(round(units, 2)) + "u)" + capped_note,
    ]

    if note:
        lines.append("")
        lines.append(note)

    return "\n".join(lines)


def save_result(user_id, parsed, calc):
    fair_prob = 1 / parsed["fair_odds"] * 100
    soft_prob = 1 / parsed["my_odds"] * 100
    last_result[user_id] = {
        "datetime": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "match": parsed.get("match", ""),
        "bet": parsed["bet"],
        "alerted_odds": parsed.get("alerted_odds", parsed["my_odds"]),
        "my_odds": parsed["my_odds"],
        "fair_odds": parsed["fair_odds"],
        "ev_pct": calc["ev"] * 100,
        "value_pct": calc["value_pct"],
        "pinnacle_prob": fair_prob,
        "soft_prob": soft_prob,
        "edge": fair_prob - soft_prob,
        "stake": round(calc["stake"]),
        "result": "Pending",
        "pnl": "",
    }


def settings_text():
    return (
        "*Current Settings*\n\n"
        "Bank: EUR" + str(settings["bank"]) + "\n"
        "Unit size: EUR" + str(settings["unit_size"]) + "\n"
        "Kelly: " + str(int(settings["kelly"] * 100)) + "%\n"
        "Max units: " + str(settings["max_units"]) + "\n"
        "Min EV: " + str(int(settings["min_ev"] * 100)) + "%\n\n"
        "*Commands to update:*\n"
        "`/bank 500` - set bank\n"
        "`/unit 10` - set unit size\n"
        "`/kelly 50` - set kelly % (25/50/75/100)\n"
        "`/maxunits 2` - set max units\n"
        "`/minev 3` - set min EV %"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Stake Calculator Bot\n\n"
        "Forward any OddsNotifier alert for instant stake calculation.\n\n"
        "Send a number after to override odds e.g. 4.20\n"
        "Say 'track' to save the last bet\n"
        "Say 'export' to download all tracked bets\n"
        "/bets to see all tracked bets\n"
        "/result 3 W to mark bet #3 as won\n\n"
        + settings_text(),
        parse_mode="Markdown"
    )


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(settings_text(), parse_mode="Markdown")


async def cmd_bank(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        settings["bank"] = float(context.args[0])
        await update.message.reply_text("Bank updated to EUR" + str(settings["bank"]))
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/bank 500`", parse_mode="Markdown")


async def cmd_unit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        settings["unit_size"] = float(context.args[0])
        await update.message.reply_text("Unit size updated to EUR" + str(settings["unit_size"]))
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/unit 10`", parse_mode="Markdown")


async def cmd_kelly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        if value not in [25, 50, 75, 100]:
            await update.message.reply_text("Kelly must be 25, 50, 75 or 100")
            return
        settings["kelly"] = value / 100
        await update.message.reply_text("Kelly updated to " + str(int(value)) + "%")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/kelly 50`", parse_mode="Markdown")


async def cmd_maxunits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        settings["max_units"] = float(context.args[0])
        await update.message.reply_text("Max units updated to " + str(settings["max_units"]) + "u")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/maxunits 2`", parse_mode="Markdown")


async def cmd_minev(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        settings["min_ev"] = float(context.args[0]) / 100
        await update.message.reply_text("Min EV updated to " + str(context.args[0]) + "%")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/minev 3`", parse_mode="Markdown")


async def cmd_track(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in last_result:
        await update.message.reply_text("No recent bet to track. Forward an alert first.")
        return
    bet = last_result[user_id]
    if user_id not in bet_tracker:
        bet_tracker[user_id] = []
    bet_tracker[user_id].append(dict(bet))
    count = len(bet_tracker[user_id])
    await update.message.reply_text(
        "Bet #" + str(count) + " tracked!\n\n"
        + bet["bet"] + " @ " + str(bet["my_odds"]) + "\n"
        "Fair: " + str(bet["fair_odds"]) + " | EV: " + str(round(bet["ev_pct"], 2)) + "%\n"
        "Stake: EUR" + str(bet["stake"]) + "\n"
        + bet["datetime"]
    )


async def cmd_bets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("No tracked bets yet.")
        return

    bets = bet_tracker[user_id]
    total_pnl = 0
    lines = ["*Tracked Bets*\n"]

    for i, b in enumerate(bets, 1):
        pnl = b.get("pnl", "")
        pnl_str = ""
        if pnl != "":
            total_pnl += float(pnl)
            pnl_str = " | P&L: EUR" + str(pnl)

        result = b.get("result", "Pending")
        lines.append(
            "#" + str(i) + " " + b["bet"] + " @ " + str(b["my_odds"]) +
            " | EUR" + str(b["stake"]) +
            " | " + result +
            pnl_str
        )

    lines.append("")
    lines.append("Total P&L: EUR" + str(round(total_pnl, 2)))
    lines.append("Use /result [number] W/L/V to update a bet")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("No tracked bets yet.")
        return

    bets = bet_tracker[user_id]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "No.", "Date", "Match", "Bet", "Alerted Odds", "My Odds",
        "Fair Odds", "EV%", "Value%", "Pinnacle Prob%",
        "Softbook Prob%", "Edge%", "Stake (EUR)", "Result", "P&L (EUR)", "Accumulated P&L (EUR)"
    ])

    accumulated = 0
    for i, b in enumerate(bets, 1):
        pnl = b.get("pnl", "")
        if pnl != "":
            accumulated += float(pnl)
        writer.writerow([
            i,
            b.get("datetime", ""),
            b.get("match", ""),
            b.get("bet", ""),
            b.get("alerted_odds", ""),
            b.get("my_odds", ""),
            b.get("fair_odds", ""),
            str(round(b.get("ev_pct", 0), 2)) + "%",
            str(round(b.get("value_pct", 0), 1)) + "%",
            str(round(b.get("pinnacle_prob", 0), 1)) + "%",
            str(round(b.get("soft_prob", 0), 1)) + "%",
            str(round(b.get("edge", 0), 1)) + "%",
            b.get("stake", ""),
            b.get("result", "Pending"),
            pnl,
            round(accumulated, 2) if pnl != "" else "",
        ])

    output.seek(0)
    csv_bytes = output.getvalue().encode("utf-8")
    csv_file = io.BytesIO(csv_bytes)
    csv_file.name = "bets_" + datetime.now().strftime("%Y%m%d_%H%M") + ".csv"
    await update.message.reply_document(
        document=csv_file,
        caption=str(len(bets)) + " tracked bets exported"
    )


async def cmd_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id

    if not context.args:
        await update.message.reply_text("Usage: `/result [number] W/L/V`\nExample: `/result 3 W`", parse_mode="Markdown")
        return

    # Handle /result 3 W or /result W (last bet)
    if len(context.args) == 2:
        try:
            bet_num = int(context.args[0])
            result_raw = context.args[1].upper()
        except ValueError:
            await update.message.reply_text("Usage: `/result 3 W`", parse_mode="Markdown")
            return
    elif len(context.args) == 1:
        bet_num = None
        result_raw = context.args[0].upper()
    else:
        await update.message.reply_text("Usage: `/result 3 W`", parse_mode="Markdown")
        return

    result_map = {"W": "Win", "WIN": "Win", "L": "Loss", "LOSS": "Loss", "V": "Void", "VOID": "Void"}
    if result_raw not in result_map:
        await update.message.reply_text("Use W (win), L (loss) or V (void)")
        return

    result_label = result_map[result_raw]

    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("No tracked bets found.")
        return

    bets = bet_tracker[user_id]

    if bet_num is not None:
        if bet_num < 1 or bet_num > len(bets):
            await update.message.reply_text("Bet #" + str(bet_num) + " not found. You have " + str(len(bets)) + " bets.")
            return
        bet = bets[bet_num - 1]
    else:
        # Find last pending
        bet = None
        for b in reversed(bets):
            if b.get("result") == "Pending":
                bet = b
                break
        if not bet:
            await update.message.reply_text("No pending bets found.")
            return

    bet["result"] = result_label
    if result_label == "Win":
        bet["pnl"] = round((bet["my_odds"] - 1) * bet["stake"], 2)
    elif result_label == "Loss":
        bet["pnl"] = -bet["stake"]
    else:
        bet["pnl"] = 0

    await update.message.reply_text(
        "Result saved: " + result_label + "\n"
        "P&L: EUR" + str(bet["pnl"])
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or update.message.caption or ""
    user_id = update.message.from_user.id

    forwarded_text = ""
    caption_odds = None

    if update.message.reply_to_message:
        forwarded_text = update.message.reply_to_message.text or ""
        try:
            caption_odds = float(text.strip().replace(",", "."))
        except ValueError:
            pass
    else:
        forwarded_text = text

    # Plain text commands
    text_lower = forwarded_text.strip().lower()
    if text_lower == "track":
        await cmd_track(update, context)
        return
    if text_lower == "export":
        await cmd_export(update, context)
        return

    # Single number — odds override for last alert
    parts_check = forwarded_text.strip().split()
    if len(parts_check) == 1:
        try:
            odds_override = float(forwarded_text.strip().replace(",", "."))
            if odds_override > 1 and user_id in last_parsed:
                cached = dict(last_parsed[user_id])
                original_odds = cached["my_odds"]
                cached["my_odds"] = odds_override
                calc = calculate_ev(cached["fair_odds"], cached["my_odds"])
                note = "(odds adjusted: " + str(original_odds) + " to " + str(odds_override) + ")"
                response = format_response(cached, calc, note)
                save_result(user_id, cached, calc)
                await update.message.reply_text(response, parse_mode="Markdown")
                return
        except ValueError:
            pass

    # Try to parse as OddsNotifier alert
    parsed = parse_alert(forwarded_text)
    if parsed:
        last_parsed[user_id] = dict(parsed)
        note = ""
        if caption_odds and caption_odds > 1:
            original_odds = parsed["my_odds"]
            parsed["my_odds"] = caption_odds
            note = "(odds adjusted: " + str(original_odds) + " to " + str(caption_odds) + ")"
        calc = calculate_ev(parsed["fair_odds"], parsed["my_odds"])
        response = format_response(parsed, calc, note)
        save_result(user_id, parsed, calc)
        await update.message.reply_text(response, parse_mode="Markdown")
        return

    # Manual: fair_odds my_odds
    parts = forwarded_text.strip().split()
    if len(parts) == 2:
        try:
            fair_odds = float(parts[0].replace(",", "."))
            my_odds = float(parts[1].replace(",", "."))
            if fair_odds > 1 and my_odds > 1:
                calc = calculate_ev(fair_odds, my_odds)
                parsed_manual = {
                    "bet": "Manual entry",
                    "my_odds": my_odds,
                    "alerted_odds": my_odds,
                    "fair_odds": fair_odds,
                    "match": "",
                }
                response = format_response(parsed_manual, calc)
                save_result(user_id, parsed_manual, calc)
                await update.message.reply_text(response, parse_mode="Markdown")
                return
        except ValueError:
            pass

    await update.message.reply_text(
        "How to use:\n\n"
        "1. Forward any OddsNotifier alert\n"
        "2. Send a number to override odds e.g. 4.20\n"
        "3. Say 'track' to save the last bet\n"
        "4. /bets to see all tracked bets\n"
        "5. /result 3 W to mark bet number 3 as won\n"
        "6. Say 'export' to download CSV\n"
        "7. /settings to view or update settings"
    )


def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("bank", cmd_bank))
    app.add_handler(CommandHandler("unit", cmd_unit))
    app.add_handler(CommandHandler("kelly", cmd_kelly))
    app.add_handler(CommandHandler("maxunits", cmd_maxunits))
    app.add_handler(CommandHandler("minev", cmd_minev))
    app.add_handler(CommandHandler("track", cmd_track))
    app.add_handler(CommandHandler("export", cmd_export))
    app.add_handler(CommandHandler("result", cmd_result))
    app.add_handler(CommandHandler("bets", cmd_bets))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("Bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
