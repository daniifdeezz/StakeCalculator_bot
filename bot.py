import logging
import re
from telegram import Update
from telegram.ext import Application, MessageHandler, filters, ContextTypes, CommandHandler

# ─── CONFIG ───────────────────────────────────────────────────────────────────
TOKEN = "8611884933:AAETTOuM34wsE8WuwOGr09rWHGRYbnwtD7U"
BANK = 300          # Your bank in €
UNIT_SIZE = 10      # 1 unit in €
MAX_UNITS = 2       # Max units per bet
KELLY_FRACTION = 0.50  # 50% moderate
MIN_EV = 0.03       # 3% minimum EV threshold
# ──────────────────────────────────────────────────────────────────────────────

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def calculate_ev(fair_odds: float, my_odds: float) -> dict:
    prob = 1 / fair_odds
    ev = (my_odds * prob) - 1
    value_pct = my_odds / fair_odds * 100

    if ev > 0:
        raw_stake = (ev / (my_odds - 1)) * KELLY_FRACTION * BANK
    else:
        raw_stake = 0

    max_stake = MAX_UNITS * UNIT_SIZE
    capped_stake = min(raw_stake, max_stake)
    units = capped_stake / UNIT_SIZE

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
    """
    Parse an OddsNotifier EV+ alert and extract:
    - bet_description: e.g. 'Guadalajara' or 'Under 3.5'
    - my_odds: the odds on the bet line
    - fair_odds: the matching fair odds for that side
    - value_pct: the % value from the header
    """

    # Extract value % from header e.g. "132.5% value bet on Betfair ES"
    value_match = re.search(r'(\d+\.?\d*)%\s+value bet', text)
    header_value = float(value_match.group(1)) if value_match else None

    # Extract bet line: "Bet: Guadalajara @ 4.330" or "Bet: Under 3.5 @ 1.550"
    bet_match = re.search(r'Bet:\s+(.+?)\s+@\s+([\d.]+)', text)
    if not bet_match:
        return None

    bet_description = bet_match.group(1).strip()
    my_odds = float(bet_match.group(2))

    # Extract fair odds line — handles both 2-outcome and 3-outcome markets
    # Pattern: "Fair Odds)\nX.XXX - X.XXX" or "X.XXX - X.XXX - X.XXX"
    fair_match = re.search(r'Fair Odds\)\s*\n([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        # Try simpler pattern
        fair_match = re.search(r'Fair Odds\)\s*([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)

    if not fair_match:
        return None

    fair_odds_str = fair_match.group(1)
    fair_parts = [float(x.strip()) for x in fair_odds_str.split('-')]

    # Also get Pinnacle odds line for matching
    pinnacle_match = re.search(r'Pinnacle Odds\)[^\n]*\n[^\n]*\n([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    pinnacle_parts = []
    if pinnacle_match:
        pinnacle_parts = [float(x.strip()) for x in pinnacle_match.group(1).split('-')]

    # Find which fair odds side matches our bet
    # Strategy: use header_value to find the right side
    # EV% = (my_odds / fair_odds) - 1
    # So fair_odds = my_odds / (header_value/100)
    best_fair = None
    if header_value and len(fair_parts) > 1:
        expected_fair = my_odds / (header_value / 100)
        best_fair = min(fair_parts, key=lambda x: abs(x - expected_fair))
    elif len(fair_parts) == 1:
        best_fair = fair_parts[0]
    else:
        # Fall back: find fair odds closest to my_odds (same side)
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
    elif calc["ev"] < MIN_EV:
        verdict = "⚠️ SKIP — Below 3% threshold"
    elif calc["ev"] < 0.06:
        verdict = "🟡 BORDERLINE — Consider reduced stake"
    else:
        verdict = "✅ BET"

    capped_note = f" (capped at {MAX_UNITS}u max)" if calc["capped"] else ""

    lines = [
        f"{verdict}",
        f"",
        f"🎯 *{parsed['bet']} @ {parsed['my_odds']}*",
        f"📊 Fair odds: `{parsed['fair_odds']}`",
        f"",
        f"📈 Value: `{value:.1f}%`",
        f"📈 EV: `{ev_pct:+.2f}%`",
        f"🎲 True prob: `{calc['prob']*100:.1f}%`",
        f"",
        f"💰 *Stake: €{stake:.2f} ({units:.2f}u){capped_note}*",
    ]

    return "\n".join(lines)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or update.message.caption or ""

    # Try to parse as OddsNotifier alert
    parsed = parse_alert(text)

    if parsed:
        calc = calculate_ev(parsed["fair_odds"], parsed["my_odds"])
        response = format_response(parsed, calc)
        await update.message.reply_text(response, parse_mode="Markdown")
        return

    # Try manual input: "fair_odds my_odds" e.g. "1.478 1.55"
    parts = text.strip().split()
    if len(parts) == 2:
        try:
            fair_odds = float(parts[0])
            my_odds = float(parts[1])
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

    # Help message
    await update.message.reply_text(
        "📋 *How to use:*\n\n"
        "1️⃣ *Forward any OddsNotifier alert* — I'll extract odds automatically\n\n"
        "2️⃣ *Manual:* send `fair_odds my_odds`\n"
        "   Example: `1.478 1.55`\n\n"
        f"⚙️ Settings: Bank €{BANK} | Unit €{UNIT_SIZE} | Kelly {int(KELLY_FRACTION*100)}% | Max {MAX_UNITS}u",
        parse_mode="Markdown"
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 *Stake Calculator Bot*\n\n"
        "Forward any OddsNotifier EV+ alert and I'll instantly calculate your stake.\n\n"
        "Or send manually: `fair_odds my_odds`\n"
        "Example: `1.478 1.55`\n\n"
        f"⚙️ Bank: €{BANK} | Unit: €{UNIT_SIZE} | Kelly: {int(KELLY_FRACTION*100)}% | Max: {MAX_UNITS}u",
        parse_mode="Markdown"
    )


def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("Bot running...")
    app.run_polling()


if __name__ == "__main__":
    main()
