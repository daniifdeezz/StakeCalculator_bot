import logging
import re
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# ─── CONFIG ───────────────────────────────────────────────────────────────────
TOKEN = "8611884933:AAETTOuM34wsE8WuwOGr09rWHGRYbnwtD7U"

# Default settings (can be changed via commands)
settings = {
    "bank": 500,
    "unit_size": 10,
    "max_units": 2,
    "kelly": 0.50,
    "min_ev": 0.03,
}
# ──────────────────────────────────────────────────────────────────────────────

# Cache last parsed alert per user for odds override
last_parsed = {}

# Cache last calculated result per user for tracking
last_result = {}

# Bet tracker storage per user
bet_tracker = {}

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def calculate_ev(fair_odds: float, my_odds: float) -> dict:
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


def parse_alert(text: str):
    value_match = re.search(r'(\d+\.?\d*)%\s+value bet', text)
    header_value = float(value_match.group(1)) if value_match else None

    bet_match = re.search(r'Bet:\s+(.+?)\s+@\s+([\d.]+)', text)
    if not bet_match:
        return None

    bet_description = bet_match.group(1).strip()
    my_odds = float(bet_match.group(2))

    fair_match = re.search(r'Fair Odds\)\s*\n([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        fair_match = re.search(r'Fair Odds\)\s*([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)

    if not fair_match:
        return None

    fair_odds_str = fair_match.group(1)
    fair_parts = [float(x.strip()) for x in fair_odds_str.split('-')]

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
        "fair_odds": best_fair,
        "fair_parts": fair_parts,
        "header_value": header_value,
    }


def format_response(parsed: dict, calc: dict) -> str:
    ev_pct = calc["ev"] * 100
    stake = calc["stake"]
    units = calc["units"]
    value = calc["value_pct"]

    if calc["ev"] < 0:
        verdict = "❌ SKIP — Negative EV"
    elif calc["ev"] < settings["min_ev"]:
        verdict = "⚠️ SKIP — Below threshold"
    else:
        verdict = "✅ BET"

    capped_note = f" (capped at {settings['max_units']}u)" if calc["capped"] else ""

    fair_prob = 1 / parsed['fair_odds'] * 100
    soft_prob = 1 / parsed['my_odds'] * 100
    edge = fair_prob - soft_prob

    lines = [
        f"{verdict}",
        f"",
        f"🎯 *{parsed['bet']} @ {parsed['my_odds']}*",
        f"📊 Fair odds: `{parsed['fair_odds']}`",
        f"",
        f"📈 Value: `{value:.1f}%`",
        f"📈 EV: `{ev_pct:+.2f}%`",
        f"",
        f"🔬 Pinnacle prob: `{fair_prob:.1f}%`",
        f"📚 Softbook prob: `{soft_prob:.1f}%`",
        f"⚡ Edge: `{edge:+.1f}%`",
        f"",
        f"💰 *Stake: €{round(stake)} ({units:.2f}u){capped_note}*",
    ]

    return "\n".join(lines)


def settings_text():
    return (
        f"⚙️ *Current Settings*\n\n"
        f"🏦 Bank: €{settings['bank']}\n"
        f"📏 Unit size: €{settings['unit_size']}\n"
        f"📊 Kelly: {int(settings['kelly']*100)}%\n"
        f"🔒 Max units: {settings['max_units']}\n"
        f"📉 Min EV: {int(settings['min_ev']*100)}%\n\n"
        f"*Commands to update:*\n"
        f"`/bank 300` — set bank\n"
        f"`/unit 10` — set unit size\n"
        f"`/kelly 50` — set kelly % (25/50/75/100)\n"
        f"`/maxunits 2` — set max units\n"
        f"`/minev 3` — set min EV %"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 *Stake Calculator Bot*\n\n"
        "Forward any OddsNotifier EV+ alert and I'll instantly calculate your stake.\n\n"
        "Or send manually: `fair_odds my_odds`\n"
        "Example: `1.478 1.55`\n\n"
        + settings_text(),
        parse_mode="Markdown"
    )


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(settings_text(), parse_mode="Markdown")


async def cmd_bank(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        settings["bank"] = value
        await update.message.reply_text(f"✅ Bank updated to €{value}", parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/bank 300`", parse_mode="Markdown")


async def cmd_unit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        settings["unit_size"] = value
        await update.message.reply_text(f"✅ Unit size updated to €{value}", parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/unit 10`", parse_mode="Markdown")


async def cmd_kelly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        if value not in [25, 50, 75, 100]:
            await update.message.reply_text("⚠️ Kelly must be 25, 50, 75 or 100", parse_mode="Markdown")
            return
        settings["kelly"] = value / 100
        await update.message.reply_text(f"✅ Kelly updated to {int(value)}%", parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/kelly 50`", parse_mode="Markdown")


async def cmd_maxunits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        settings["max_units"] = value
        await update.message.reply_text(f"✅ Max units updated to {value}u", parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/maxunits 2`", parse_mode="Markdown")


async def cmd_minev(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        value = float(context.args[0])
        settings["min_ev"] = value / 100
        await update.message.reply_text(f"✅ Min EV updated to {int(value)}%", parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/minev 3`", parse_mode="Markdown")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or update.message.caption or ""

    forwarded_text = ""
    caption_odds = None

    if update.message.reply_to_message:
        # Reply to a previous alert with odds override
        forwarded_text = update.message.reply_to_message.text or ""
        try:
            caption_odds = float(text.strip().replace(",", "."))
        except ValueError:
            pass
    else:
        # Normal message or forward — always try to parse the text directly
        forwarded_text = text

    user_id = update.message.from_user.id

    # Check if this is a single number odds override for last alert
    parts_check = forwarded_text.strip().split()
    if len(parts_check) == 1:
        try:
            odds_override = float(forwarded_text.strip().replace(",", "."))
            if odds_override > 1 and user_id in last_parsed:
                cached = last_parsed[user_id]
                original_odds = cached["my_odds"]
                cached["my_odds"] = odds_override
                calc = calculate_ev(cached["fair_odds"], cached["my_odds"])
                response = format_response(cached, calc)
                response += f"\n\n_(odds adjusted: {original_odds} → {odds_override})_"

                # Update last_result with new odds
                from datetime import datetime
                fair_prob = 1 / cached["fair_odds"] * 100
                soft_prob = 1 / cached["my_odds"] * 100
                last_result[user_id] = {
                    "datetime": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "match": cached.get("match", ""),
                    "bet": cached["bet"],
                    "alerted_odds": original_odds,
                    "my_odds": odds_override,
                    "fair_odds": cached["fair_odds"],
                    "ev_pct": calc["ev"] * 100,
                    "value_pct": calc["value_pct"],
                    "pinnacle_prob": fair_prob,
                    "soft_prob": soft_prob,
                    "edge": fair_prob - soft_prob,
                    "stake": round(calc["stake"]),
                    "result": "Pending",
                    "pnl": "",
                }

                await update.message.reply_text(response, parse_mode="Markdown")
                return
        except ValueError:
            pass

    # Try to parse as OddsNotifier alert
    parsed = parse_alert(forwarded_text)
    if parsed:
        # Cache for potential odds override on next message
        last_parsed[user_id] = dict(parsed)

        # Override odds if reply
        if caption_odds and caption_odds > 1:
            original_odds = parsed["my_odds"]
            parsed["my_odds"] = caption_odds
            note = f"_(odds adjusted: {original_odds} → {caption_odds})_"
        else:
            note = ""

        calc = calculate_ev(parsed["fair_odds"], parsed["my_odds"])
        response = format_response(parsed, calc)
        if note:
            response += f"\n\n{note}"

        # Save to last_result for tracking
        from datetime import datetime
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

        await update.message.reply_text(response, parse_mode="Markdown")
        return

    # Try manual input: "fair_odds my_odds" e.g. "1.478 1.55"
    parts = text.strip().split()
    if len(parts) == 2:
        try:
            fair_odds = float(parts[0].replace(",", "."))
            my_odds = float(parts[1].replace(",", "."))
            if fair_odds > 1 and my_odds > 1:
                calc = calculate_ev(fair_odds, my_odds)
                parsed_manual = {
                    "bet": "Manual entry",
                    "my_odds": my_odds,
                    "fair_odds": fair_odds,
                    "fair_parts": [fair_odds],
                    "header_value": None,
                }
                response = format_response(parsed_manual, calc)
                await update.message.reply_text(response, parse_mode="Markdown")
                return
        except ValueError:
            pass

    # Single number — might be odds override but no context
    if len(parts) == 1:
        try:
            val = float(parts[0].replace(",", "."))
            if val > 1:
                await update.message.reply_text(
                    "💡 To use different odds, *reply to the alert message* with just the odds.\n"
                    "Example: reply to the alert with `4.20`",
                    parse_mode="Markdown"
                )
                return
        except ValueError:
            pass

    # Handle plain text commands
    text_lower = forwarded_text.strip().lower()
    if text_lower == "track":
        await cmd_track(update, context)
        return
    if text_lower == "export":
        await cmd_export(update, context)
        return

    await update.message.reply_text(
        "📋 *How to use:*\n\n"
        "1️⃣ *Forward* any OddsNotifier alert → instant calc\n"
        "2️⃣ Send a number after alert to override odds e.g. `4.20`\n"
        "3️⃣ Say *track* to save the last bet\n"
        "4️⃣ Say *export* to download all tracked bets\n"
        "5️⃣ `/result W` or `/result L` to log outcome\n"
        "6️⃣ `/settings` to view/update settings",
        parse_mode="Markdown"
    )


async def cmd_track(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in last_result:
        await update.message.reply_text("⚠️ No recent bet to track. Forward an alert first.", parse_mode="Markdown")
        return

    bet = last_result[user_id]
    if user_id not in bet_tracker:
        bet_tracker[user_id] = []

    bet_tracker[user_id].append(bet)
    count = len(bet_tracker[user_id])

    await update.message.reply_text(
        f"✅ *Bet tracked!* (#{count})

"
        f"🎯 {bet['bet']} @ {bet['my_odds']}
"
        f"📊 Fair: {bet['fair_odds']} | EV: {bet['ev_pct']:+.2f}%
"
        f"💰 Stake: €{bet['stake']}
"
        f"📅 {bet['datetime']}",
        parse_mode="Markdown"
    )


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("⚠️ No tracked bets yet. Forward alerts and say *track* to save them.", parse_mode="Markdown")
        return

    bets = bet_tracker[user_id]

    # Build CSV
    import csv
    import io
    from datetime import datetime

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Date", "Match", "Bet", "Alerted Odds", "My Odds",
        "Fair Odds", "EV%", "Value%", "Pinnacle Prob%",
        "Softbook Prob%", "Edge%", "Stake (€)", "Result", "P&L (€)"
    ])

    for b in bets:
        writer.writerow([
            b.get("datetime", ""),
            b.get("match", ""),
            b.get("bet", ""),
            b.get("alerted_odds", ""),
            b.get("my_odds", ""),
            b.get("fair_odds", ""),
            f"{b.get('ev_pct', 0):+.2f}%",
            f"{b.get('value_pct', 0):.1f}%",
            f"{b.get('pinnacle_prob', 0):.1f}%",
            f"{b.get('soft_prob', 0):.1f}%",
            f"{b.get('edge', 0):+.1f}%",
            b.get("stake", ""),
            b.get("result", "Pending"),
            b.get("pnl", ""),
        ])

    output.seek(0)
    csv_bytes = output.getvalue().encode("utf-8")
    csv_file = io.BytesIO(csv_bytes)
    csv_file.name = f"bets_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"

    await update.message.reply_document(
        document=csv_file,
        caption=f"📊 *{len(bets)} tracked bets exported*",
        parse_mode="Markdown"
    )


async def cmd_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if not context.args:
        await update.message.reply_text("Usage: `/result W` or `/result L` or `/result V` (void)", parse_mode="Markdown")
        return

    result = context.args[0].upper()
    if result not in ["W", "L", "V", "WIN", "LOSS", "VOID"]:
        await update.message.reply_text("⚠️ Use W (win), L (loss) or V (void)", parse_mode="Markdown")
        return

    result_map = {"W": "Win", "WIN": "Win", "L": "Loss", "LOSS": "Loss", "V": "Void", "VOID": "Void"}
    result_label = result_map[result]

    # Find last pending bet for this user
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("⚠️ No tracked bets found.", parse_mode="Markdown")
        return

    # Update last pending bet
    for bet in reversed(bet_tracker[user_id]):
        if bet.get("result") == "Pending":
            bet["result"] = result_label
            if result_label == "Win":
                bet["pnl"] = round((bet["my_odds"] - 1) * bet["stake"], 2)
            elif result_label == "Loss":
                bet["pnl"] = -bet["stake"]
            else:
                bet["pnl"] = 0

            await update.message.reply_text(
                f"✅ Result saved: *{result_label}*
"
                f"💰 P&L: €{bet['pnl']:+.2f}",
                parse_mode="Markdown"
            )
            return

    await update.message.reply_text("⚠️ No pending bets to update.", parse_mode="Markdown")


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
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("Bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
