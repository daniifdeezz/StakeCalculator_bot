import logging
import os
import re
import csv
import io
import json
import itertools
import statistics
import math
from collections import OrderedDict
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except ImportError:                       # pragma: no cover - Python < 3.9
    ZoneInfo = None
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup,
    BotCommand, BotCommandScopeDefault, BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
)
from telegram.ext import (
    Application, MessageHandler, filters, ContextTypes, CommandHandler,
    CallbackQueryHandler, TypeHandler, ApplicationHandlerStop,
)

# CONFIG
# SECURITY: token now loaded from environment, never hardcoded.
# Set it before running, e.g.:  export BOT_TOKEN="your-token-here"
TOKEN = os.environ["BOT_TOKEN"]

# Every timestamp the bot writes or compares is wall-clock time in this zone,
# not the host's. Hosting runs UTC, which silently cut "today" at 02:00 local
# in summer: a bet placed at 00:30 Madrid landed in the previous day's /daily
# recap, and /autoreport's hour meant a different hour depending on DST.
# Override with BOT_TIMEZONE if you move.
LOCAL_TZ_NAME = os.environ.get("BOT_TIMEZONE", "Europe/Madrid")
try:
    LOCAL_TZ = ZoneInfo(LOCAL_TZ_NAME) if ZoneInfo else None
except Exception:                          # no tzdata on the host
    LOCAL_TZ = None


def now_local():
    """Current wall-clock time in LOCAL_TZ, as a NAIVE datetime.

    Naive on purpose: every stored "YYYY-MM-DD HH:MM" is naive local, so
    returning an aware value here would raise on every comparison against
    them. Falls back to the host clock if the zone database is unavailable."""
    if LOCAL_TZ is None:
        return datetime.now()
    return datetime.now(LOCAL_TZ).replace(tzinfo=None)

DEFAULT_SETTINGS = {
    "bank": 0,          # unconfigured — must be set via /bank before calculations run
    "unit_size": 0,     # unconfigured — must be set via /unit before calculations run
    "max_units": 2,
    # Keep the unit (max-stake ceiling) locked to the same ratio of the bank
    # it had when set, so that when the bank ratchets up the stake cap grows
    # with it instead of silently clamping Kelly at the old limit. Scales in
    # lockstep with effective_bank: up only via the ratchet, down instantly in
    # a drawdown. Turn off to freeze the unit at its configured value.
    "unit_autoscale": True,
    # If set (e.g. 1.0), the unit is pinned to this percentage of the bank and
    # recomputed whenever /bank changes. None = fixed euro unit. Independent of
    # unit_autoscale, which handles the between-/bank ratchet/drawdown scaling.
    "unit_pct_of_bank": None,
    "kelly": 0.50,
    # Raised from 3% -> 6% for 2.0+ odds. Measured execution slippage in the
    # tracked sample: bets taken at exactly the alerted price ran -17.9% ROI,
    # below it -16.5%. A 3% paper edge does not survive that; 6% leaves a
    # buffer. Sub-2.0 markets showed no calibration error (implied 68.1% vs
    # actual 68.4% win rate) and move slowly, so they keep a lower bar.
    "min_ev": 0.06,
    "min_ev_low": 0.03,   # separate threshold for slow sub-2.0 markets
    # Hard odds ceiling. In the tracked sample odds 5.0+ ran -49.6% ROI and
    # the scanner's fair probabilities were off by more than 2x there
    # (implied 17.5% win rate, actual 7.5%). Odds 3-5 also underperformed
    # (-13.8%). Everything above 3.5 is skipped by default; /maxodds to change.
    "max_odds": 3.5,
    # High-odds lane (July CLV data). Above max_odds, a bet is allowed IF
    # claimed EV >= highodds_min_ev. Basis: on odds >3.5, alerts with EV
    # <10% had NEGATIVE avg CLV (-5.5%) while EV 10-18% averaged +21.9%
    # CLV and beat the close 13/15.
    # max_odds_hard defaults to OFF (999): the earlier 6.0 hard skip rested
    # on a 15-bet sample, so extreme-odds bets now pass through in
    # EVALUATION mode — tagged in exports so their CLV can be judged on a
    # proper sample. /highodds can reinstate a hard cap at any time.
    "max_odds_hard": 999.0,
    "highodds_min_ev": 0.10,
    # Extreme-odds skip. NOTE (Aug 2026): a reversal of this rule was briefly
    # shipped on a claimed 6+/EV<10 profit lane. That lane was an artifact —
    # the grouping code treated bets with MISSING EV as EV=0, inflating a
    # 12-bet lane into a fake 88-bet winner. Corrected figures:
    #   6+/EV>=10 : n=81, 7 wins vs 11.4 exp, ROI -27.6% (CLV +15.0%)
    #   6+/EV<10  : n=12, 0 wins vs  1.2 exp, ROI  -100% (CLV -13.0%)
    # A permutation test on the lane split gives p=0.556 — i.e. pure noise —
    # and CLV ranks the lanes opposite to ROI. No EV sub-split within 6+ is
    # supported. Rule restored to its original direction: at/above
    # highodds_skip_at, a bet BELOW highodds_min_ev is skipped.
    # highodds_mode: "below" (original/current) or "above" (the reversal).
    # Set highodds_skip_at to 999 to disable entirely.
    "highodds_skip_at": 6.0,
    "highodds_mode": "below",
    # EV ceiling — SIZING cap + warning, no longer a blocker. Bets claiming
    # more than this pass through in EVALUATION mode (tagged in exports),
    # but the Kelly stake is computed as if EV were exactly this value:
    # July CLV showed EV 18%+ alerts realized LESS CLV (+14.6%) than the
    # 10-18% band (+21.9%), so the excess claim is treated as inflation
    # until a bigger CLV sample proves otherwise.
    "max_ev": 0.20,
    # Edge shrink applied ONLY to the Kelly stake calculation (not to the
    # bet/skip verdict). Calibration on 218 settled bets: 68 wins vs 83.2
    # expected even at Pinnacle-fair probabilities (z = -2.26), i.e. the
    # claimed edge is systematically overstated. Staking on half the claimed
    # edge x 50% Kelly ~= quarter-Kelly on claimed numbers, which matches the
    # standard recommendation for edges you can't fully trust.
    "edge_shrink": 0.50,
    # Use the live bank estimate (configured bank + settled P&L since /bank
    # was set) for stake sizing when it has DROPPED below the configured
    # bank. Prevents the July failure mode: bank falls 25%, every Kelly
    # stake stays sized off the old number and digs the hole faster.
    "auto_bank": True,
    # ── Safe upward scaling (high-water ratchet) ─────────────────────────
    # Scaling UP is the dangerous direction — a lucky variance spike can
    # inflate the bank and make every future stake too big. So growth is
    # gated three ways: it only triggers on REALIZED profit crossing a
    # threshold above the current base, only HALF the gain is converted,
    # and the gain must hold for a sustained number of settled bets first.
    # Downward moves stay instant and full (capital protection). A manual
    # /bank always overrides and resets the high-water mark.
    "auto_scale_up": True,
    "ratchet_step": 0.09,        # profit must reach +9% of base to step up
    "ratchet_convert": 0.50,     # only 50% of the realized gain becomes bank
    # sustain 15 + cap 1.5x (Aug 2026, changed from sustain 25 + no cap).
    # Monte-Carlo'd against random outcomes (not replayed history) across a
    # range of true edges, since the measured +9% ROI has a wide bootstrap CI
    # (90% CI: +0.4% to +17.9%). This combo came out ahead or tied on every
    # metric (median, 10th pct, drawdown) at every edge level tested,
    # including zero edge -- reacting to a winning stretch sooner (15 vs 25
    # bets) and capping how far the unit can scale (1.5x) turned out to be
    # complementary, not opposing. The down-shrink below is untouched.
    "ratchet_sustain": 15,       # gain must hold this many settled bets first
    "ratchet_cap": 1.5,          # stake multiplier never exceeds this
    # Trailing-tolerance floor (Aug 2026), replacing a hard "never dip below
    # the original threshold" rule. At ~30% implied win rate (long-odds
    # books), a 5+ loss run inside any 15-bet window is close to a coin flip
    # (~59% of windows), so the hard floor was resetting genuine winning
    # stretches on ordinary variance. 0.40 = up to 40% of the peak-since-
    # crossing can be given back without resetting the sustain clock; a full
    # round-trip to zero still resets regardless. Simulated across a range
    # of true edges: doesn't fire more often during flat/losing stretches
    # than the old hard floor did. Set to 0 to restore the old behavior.
    "ratchet_tolerance": 0.40,
    # Automatic daily/weekly/monthly recaps. Off by default (opt-in via
    # /autoreport) so upgrading doesn't suddenly start messaging every
    # invited user. autoreport_hour is the local (LOCAL_TZ) hour the daily job runs;
    # weekly fires on Mondays, monthly on the 1st, both for the period just
    # finished.
    "autoreport_daily": False,
    "autoreport_weekly": False,
    "autoreport_monthly": False,
    "autoreport_hour": 8,
    # Fraction of pending-bet stakes subtracted from the sizing bank. Not 0
    # (pending money isn't free) and not 1 (pending bets aren't lost) — half
    # is the middle ground: open exposure throttles new stakes without being
    # treated as a guaranteed loss.
    "pending_haircut": 0.50,
    # Warn when total pending stake exceeds this fraction of bank.
    "max_exposure": 0.20,
}

def get_settings(user_id):
    """Each user gets their own independent settings — without this,
    one person's /bank change would silently affect everyone else's
    stake calculations, since this used to be a single shared dict."""
    return user_settings.setdefault(user_id, dict(DEFAULT_SETTINGS))

def is_configured(settings):
    return settings.get("bank", 0) > 0 and settings.get("unit_size", 0) > 0


user_settings = {}
last_parsed = {}
last_result = {}
last_calc_id = {}   # user_id -> calc_id of the most recent BET card (for the untracked reminder)
bet_tracker = {}
awaiting_cashout = {}
awaiting_clv = {}        # user_id -> (bet index, menu page)
clv_skipped = {}         # user_id -> set of bet indices skipped this run

DATA_DIR = "/data" if os.path.isdir("/data") else "."
TRACKER_FILE = os.path.join(DATA_DIR, "bet_tracker.json")
IMPORT_BACKUP_FILE = os.path.join(DATA_DIR, "import_backup.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
ALLOWED_FILE = os.path.join(DATA_DIR, "allowed_users.json")

# Set this in your hosting platform's environment variables to your own
# numeric Telegram user ID. Until it's set, the bot tells whoever messages
# it what their ID is (including you) — copy yours in as OWNER_TELEGRAM_ID.
OWNER_ID = int(os.environ.get("OWNER_TELEGRAM_ID", "0"))
allowed_users = set()

def _atomic_write_json(path, data):
    """Write JSON through a temp file + rename, so an interrupted write can
    never leave a truncated file behind. A half-written bet_tracker.json used
    to be loaded as {} on the next start and then saved back over the real
    file — silently wiping the whole bet history."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_tracker():
    global bet_tracker
    if os.path.exists(TRACKER_FILE):
        try:
            with open(TRACKER_FILE, "r") as f:
                raw = json.load(f)
            bet_tracker = {int(k): v for k, v in raw.items()}
        except (json.JSONDecodeError, ValueError):
            bet_tracker = {}

def persist_tracker():
    _atomic_write_json(TRACKER_FILE, bet_tracker)


def snapshot_before_import(user_id):
    """Save this user's exact bet list to a backup file BEFORE an import writes
    anything, so /undoimport can restore it. One backup per user (the most
    recent import); a new import overwrites the previous restore point."""
    try:
        existing = {}
        if os.path.exists(IMPORT_BACKUP_FILE):
            with open(IMPORT_BACKUP_FILE, "r") as f:
                existing = json.load(f)
        existing[str(user_id)] = {
            "saved_at": now_local().strftime("%Y-%m-%d %H:%M"),
            "bets": [dict(b) for b in bet_tracker.get(user_id, [])],
        }
        _atomic_write_json(IMPORT_BACKUP_FILE, existing)
        return True
    except Exception:
        return False


def restore_import_backup(user_id):
    """Restore the pre-import snapshot for this user. Returns (ok, count_before,
    count_after) or (False, None, None) if no backup exists."""
    try:
        if not os.path.exists(IMPORT_BACKUP_FILE):
            return (False, None, None)
        with open(IMPORT_BACKUP_FILE, "r") as f:
            data = json.load(f)
        snap = data.get(str(user_id))
        if snap is None:
            return (False, None, None)
        before = len(bet_tracker.get(user_id, []))
        bet_tracker[user_id] = [dict(b) for b in snap.get("bets", [])]
        persist_tracker()
        # consume the backup so a second undo can't wipe good data
        del data[str(user_id)]
        _atomic_write_json(IMPORT_BACKUP_FILE, data)
        return (True, before, len(bet_tracker[user_id]))
    except Exception:
        return (False, None, None)


def has_import_backup(user_id):
    try:
        if not os.path.exists(IMPORT_BACKUP_FILE):
            return None
        with open(IMPORT_BACKUP_FILE, "r") as f:
            return json.load(f).get(str(user_id))
    except Exception:
        return None

def load_settings():
    """Loads each user's persisted settings so a previous /bank or /unit
    change survives a restart/redeploy."""
    global user_settings
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                raw = json.load(f)
            user_settings = {int(k): v for k, v in raw.items()}
        except (json.JSONDecodeError, ValueError):
            user_settings = {}

def persist_settings():
    _atomic_write_json(SETTINGS_FILE, user_settings)

def load_allowed():
    global allowed_users
    if os.path.exists(ALLOWED_FILE):
        try:
            with open(ALLOWED_FILE, "r") as f:
                allowed_users = set(json.load(f))
        except (json.JSONDecodeError, ValueError):
            allowed_users = set()

def persist_allowed():
    _atomic_write_json(ALLOWED_FILE, list(allowed_users))

def is_allowed(user_id):
    return user_id == OWNER_ID or user_id in allowed_users


async def access_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Runs before every other handler. Blocks anyone who isn't the owner
    or on the approved list, and tells them their own ID so they can ask
    the owner for access."""
    user_id = None
    if update.effective_user:
        user_id = update.effective_user.id

    if user_id is None or is_allowed(user_id):
        return  # let it through to the normal handlers

    message = (
        "This bot is private.\n\n"
        "Ask the owner to run /invite " + str(user_id) + " to grant you access.\n"
        "Your Telegram ID: " + str(user_id)
    )
    if update.callback_query:
        await update.callback_query.answer()
        try:
            await update.callback_query.edit_message_text(message)
        except Exception:
            pass
    elif update.message:
        await update.message.reply_text(message)

    raise ApplicationHandlerStop


async def cmd_invite(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id != OWNER_ID:
        await update.message.reply_text("Only the bot owner can invite people.")
        return
    try:
        new_id = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/invite 123456789`", parse_mode="Markdown")
        return
    allowed_users.add(new_id)
    persist_allowed()
    await update.message.reply_text("Granted access to " + str(new_id) + ".")


async def cmd_revoke(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id != OWNER_ID:
        await update.message.reply_text("Only the bot owner can revoke access.")
        return
    try:
        old_id = int(context.args[0])
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/revoke 123456789`", parse_mode="Markdown")
        return
    allowed_users.discard(old_id)
    persist_allowed()
    await update.message.reply_text("Revoked access for " + str(old_id) + ".")


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# httpx logs the full request URL at INFO level by default — and Telegram's
# API embeds the bot token directly in the URL itself, so every single API
# call would otherwise print the live token into the logs continuously.
logging.getLogger("httpx").setLevel(logging.WARNING)


def power_devig(odds_list):
    """Power-method devig of a raw odds line: find k such that
    sum((1/o)^k) = 1, return the devigged probabilities.

    The scanner's own fair odds use the multiplicative method, which spreads
    the vig proportionally and is known to overstate longshot probability
    (favourite-longshot bias). The measured effect in the tracked sample was
    large: at odds 5+ the scanner implied a 17.5% win rate, actual was 7.5%;
    at odds <1.7 it was perfectly calibrated (68.1% vs 68.4%). Power devig
    shifts probability from longshots to favourites, which corrects exactly
    that pattern. Solved by bisection — sum((1/o)^k) is monotone in k.
    """
    if not odds_list or any(o <= 1.0 for o in odds_list):
        return None
    probs = [1.0 / o for o in odds_list]
    total = sum(probs)
    if total <= 1.0:      # no vig / bad data — nothing to remove
        return probs
    lo, hi = 1.0, 10.0
    for _ in range(80):
        k = (lo + hi) / 2
        s = sum(p ** k for p in probs)
        if s > 1.0:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    return [p ** k for p in probs]


def _settled_in_window(user_id):
    """Settled (non-void) bets since /bank was set, oldest first, each with its
    running P&L. Used by the ratchet's 'sustained' check."""
    settings = get_settings(user_id)
    since_raw = settings.get("bank_set_date")
    since = None
    if since_raw:
        try:
            since = datetime.strptime(since_raw, "%Y-%m-%d %H:%M")
        except ValueError:
            since = None
    rows = []
    for b in bet_tracker.get(user_id, []):
        if b.get("result") in ("Pending", "Deleted", "Void", None):
            continue
        try:
            dt = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if since and dt < since:
            continue
        p = b.get("pnl")
        if p in ("", None):
            continue
        try:
            rows.append((dt, float(p)))
        except (TypeError, ValueError):
            pass
    rows.sort(key=lambda r: r[0])
    return rows


def ratchet_bank(user_id, settings):
    """High-water-mark upward step. Returns the ratcheted base bank (>= the
    configured bank) when a realized, sustained, threshold-crossing gain
    justifies it — otherwise the configured bank unchanged.

    Three gates, all must pass:
      1. Threshold: realized profit >= ratchet_step of the base.
      2. Sustained: held for at least ratchet_sustain settled bets since
         first crossing — but "held" tolerates a normal pullback rather than
         demanding the running P&L never dip below the threshold at all
         (see below).
      3. Convert: only ratchet_convert (half) of the gain is added to the base.
    """
    base = settings.get("bank", 0)
    if not base or not settings.get("auto_scale_up", True):
        return base
    step = settings.get("ratchet_step", 0.09)
    sustain = int(settings.get("ratchet_sustain", 15))
    convert = settings.get("ratchet_convert", 0.50)
    tolerance = settings.get("ratchet_tolerance", 0.40)

    rows = _settled_in_window(user_id)
    if len(rows) < sustain:
        return base
    total_pnl = sum(p for _, p in rows)
    step_amount = base * step
    if total_pnl < step_amount:
        return base
    # Sustained: TRAILING floor, not a hard line at the original threshold.
    # A hard "never dip below step_amount at all" rule punishes exactly the
    # kind of ordinary variance a longer-odds book produces — at ~30% implied
    # win rate a 5+ loss run inside any 15-bet window is closer to a coin
    # flip than an anomaly (measured ~59% of windows vs ~18% for a ~50%-win
    # book), so a hard floor was resetting a genuine winning stretch on
    # normal noise, not a real reversal. Once the running P&L first reaches
    # step_amount, the clock only resets if it gives back more than
    # `tolerance` of its own peak-since-crossing (default 40%) or falls
    # back to zero or below — a full pullback still resets; an ordinary
    # dip within a real run doesn't. Simulated against a range of true
    # edges (measured, half, zero, adverse): this change does NOT fire more
    # often during flat/losing stretches than the old hard floor did — it
    # specifically forgives recoverable variance during genuine winning
    # stretches, without becoming looser when there's no real edge to
    # reward. Set ratchet_tolerance to 0 to restore the old hard-floor
    # behavior exactly.
    running = 0.0
    crossed_at = None
    peak_since = 0.0
    for i, (_, p) in enumerate(rows):
        running += p
        if crossed_at is None:
            if running >= step_amount:
                crossed_at = i
                peak_since = running
        else:
            peak_since = max(peak_since, running)
            trailing_floor = peak_since * (1 - tolerance)
            if running < trailing_floor or running <= 0:
                crossed_at = None
                peak_since = 0.0
    if crossed_at is None:
        return base
    bets_held = len(rows) - crossed_at
    if bets_held < sustain:
        return base
    ratcheted = base + total_pnl * convert
    # Cap how far the stake multiplier can rise, independent of how large the
    # sustained gain is -- stops one hot run from inflating stakes to a size
    # a normal losing streak can't survive.
    cap_mult = settings.get("ratchet_cap", 1.5)
    return min(ratcheted, base * cap_mult)


def effective_min_ev(my_odds, settings):
    """The EV floor a bet must clear, interpolated smoothly across the 2.0
    boundary instead of a hard step. Slow sub-2.0 markets earn a lower bar
    (min_ev_low) because their execution slippage is tiny; fast 2.0+ markets
    need the full min_ev. Rather than treat 1.99 and 2.00 very differently, the
    floor ramps linearly over a transition band [1.90, 2.10]:
      odds <= 1.90  -> min_ev_low (e.g. 3%)
      odds >= 2.10  -> min_ev      (e.g. 6%)
      in between     -> linear blend (2.00 sits at the midpoint, ~4.5%)."""
    hi = settings["min_ev"]
    lo = settings.get("min_ev_low", hi)
    if lo >= hi:                      # low floor disabled or misconfigured
        return hi
    lo_odds, hi_odds = 1.90, 2.10
    if my_odds <= lo_odds:
        return lo
    if my_odds >= hi_odds:
        return hi
    frac = (my_odds - lo_odds) / (hi_odds - lo_odds)
    return lo + frac * (hi - lo)


def skip_reason(ev, my_odds, settings):
    """The reason this bet fails the filters, or None if it passes.

    Pure and settings-driven so /sim can replay the real rule under
    hypothetical settings rather than reimplementing it. `ev` is the fraction
    (0.06 = 6%), matching calc["ev"]."""
    if ev < 0:
        return "negative"
    if ev < effective_min_ev(my_odds, settings):
        return "below_min_ev"
    skip_at = settings.get("highodds_skip_at", 6.0)
    hi_min_ev = settings.get("highodds_min_ev", 0.10)
    if my_odds >= skip_at:
        if settings.get("highodds_mode", "below") == "below":
            if ev < hi_min_ev:
                return "highodds"
        elif ev >= hi_min_ev:
            return "highodds"
    return None


def effective_bank(user_id, settings):
    """Bank figure used for Kelly sizing.

    Down: immediate and full — if realized P&L has dropped the live bank below
      the configured base, stakes shrink right away (capital protection).
    Up:   slow — only the ratchet (realized + sustained + half-converted) can
      raise the base above the configured bank.
    Then subtract a haircut of current pending exposure so open bets throttle
      new stakes without being treated as lost.
    """
    configured = settings.get("bank", 0)
    if not settings.get("auto_bank", True):
        return configured
    d = bank_drift(user_id)
    live = d[1] if d else configured
    ratcheted = ratchet_bank(user_id, settings)
    if live < configured:
        base = live                      # drawdown: full immediate shrink
    else:
        base = min(ratcheted, live)      # up: ratcheted, but never above reality
    # pending haircut — open exposure throttles new stakes (half-counted)
    _, pending = pending_stake_total(bet_tracker.get(user_id, []))
    haircut = settings.get("pending_haircut", 0.50)
    sizing = base - pending * haircut
    return max(sizing, 0)


def effective_unit(user_id, settings, sizing_bank=None):
    """The unit used for the max-stake ceiling. With unit_autoscale on, the
    configured unit is scaled by the same factor the sizing bank has moved from
    the configured bank — so the cap tracks the ratchet up and the drawdown
    down, holding the unit's original share of the bank. Uses the same
    conservative sizing bank, so it never grows the cap faster than the
    ratchet. Returns the configured unit unchanged when autoscale is off."""
    unit = settings.get("unit_size", 0)
    bank = settings.get("bank", 0)
    if not settings.get("unit_autoscale", True) or not unit or not bank:
        return unit
    if sizing_bank is None:
        sizing_bank = effective_bank(user_id, settings)
    scaled = unit * (sizing_bank / bank)
    return max(scaled, unit * 0.25)   # floor so a deep drawdown can't zero the cap


def build_duplicate_note(user_id, parsed, calc):
    """Return (note_text, dup_kind, dup_idx, combine_calc_id_or_None) for a new
    alert/recompute against still-pending bets. Recomputes the *existing* bet's
    current EV from the new alert's price so the warning reflects the latest
    odds, and offers a combine when it's the exact same selection.
    combine ref is the pending bet's 1-based index."""
    dup = find_exposure(user_id, parsed["bet"], parsed["my_odds"], match=parsed.get("match", ""))
    if not dup:
        return "", None, None, None
    kind, dup_idx, dup_bet = dup
    dup_ref = "#" + str(dup_idx + 1) + " " + dup_bet.get("bet", "") + " @ " + str(dup_bet.get("my_odds", ""))
    note = ""
    if kind == "exact":
        note = ("\n\n⚠️ *Possible duplicate* — " + dup_ref + " is already pending. "
                "Track again only if this is a separate bet (e.g. different bookmaker), "
                "or combine/update the stake below.")
    elif kind == "same_market":
        note = ("\n\n⚠️ *Same market, different outcome* — you already have " + dup_ref
                + " pending on this match. These can't both win — intentional?")
    elif kind == "same_match":
        market = _classify_market(dup_bet.get("bet", ""))
        note = ("\n\nℹ️ *Same match, different market* — already have a " + market + " bet "
                "(" + dup_ref + ") pending on this fixture. Check your total exposure.")
    # recompute existing bet's EV from the new alert price, append advisory
    if kind in ("exact", "same_market"):
        dbi = dict(dup_bet)
        dbi["_idx"] = dup_idx + 1
        advisory = _position_advisory(dbi, parsed, calc["ev"] * 100, kind)
        if advisory:
            note += advisory
    return note, kind, dup_idx, (dup_idx if kind == "exact" else None)


def calculate_ev(fair_odds, my_odds, settings, conservative_fair=None, bank=None, unit=None):
    """EV + Kelly stake.

    fair_odds          — the scanner's (multiplicative) fair odds; used for
                         the displayed EV and the bet/skip verdict.
    conservative_fair  — power-devig fair odds for the same selection, when
                         the raw Pinnacle line could be parsed. The STAKE is
                         always sized off the more pessimistic of the two,
                         then shrunk by edge_shrink. Verdict stays on the
                         scanner's number so alerts remain comparable with
                         the scanner's own display.
    """
    prob = 1 / fair_odds
    ev = (my_odds * prob) - 1
    value_pct = my_odds / fair_odds * 100

    # sizing EV: worst case of scanner fair vs power fair. Claims above
    # max_ev are treated as inflation for STAKING (the bet itself still
    # passes).
    #
    # The cap is applied to the Kelly FRACTION, not to the EV. Capping EV
    # directly is non-monotonic: Kelly is ev/(odds-1), so once ev is pinned
    # at max_ev the numerator stops growing while the denominator keeps
    # rising with the odds — a BETTER price then produced a SMALLER stake
    # (e.g. fair 3.423: 4.75 sized EUR13 while 4.20 sized EUR15). Instead we
    # freeze the fraction at its value on the cap boundary — the odds where
    # ev would exactly equal max_ev — so above that point the stake is flat
    # rather than shrinking, and taking a better price never costs you size.
    sizing_fair = max(fair_odds, conservative_fair or 0)
    sizing_ev = (my_odds / sizing_fair) - 1
    max_ev = settings.get("max_ev", 0.20)

    if my_odds > 1:
        kelly_frac = sizing_ev / (my_odds - 1) if sizing_ev > 0 else 0.0
        # boundary odds where EV == max_ev for this fair line
        boundary_odds = sizing_fair * (1 + max_ev)
        if boundary_odds > 1:
            frac_at_cap = max_ev / (boundary_odds - 1)
            kelly_frac = min(kelly_frac, frac_at_cap)
    else:
        kelly_frac = 0.0

    # reported sizing EV stays capped for display/tags
    sizing_ev = min(sizing_ev, max_ev)
    shrunk_ev = sizing_ev * settings.get("edge_shrink", 0.50)
    shrunk_frac = kelly_frac * settings.get("edge_shrink", 0.50)

    if bank is None:
        bank = settings["bank"]

    # If a scaled sizing bank was passed but no explicit unit, scale the unit
    # (max-stake ceiling) by the same ratio so the cap tracks the ratchet
    # instead of clamping Kelly at the old limit. Respects unit_autoscale.
    if unit is None:
        cfg_bank = settings.get("bank", 0)
        if (settings.get("unit_autoscale", True) and cfg_bank
                and abs(bank - cfg_bank) > 1e-9):
            unit = max(settings["unit_size"] * (bank / cfg_bank),
                       settings["unit_size"] * 0.25)
        else:
            unit = settings["unit_size"]

    if shrunk_frac > 0:
        raw_stake = shrunk_frac * settings["kelly"] * bank
    else:
        raw_stake = 0

    max_stake = settings["max_units"] * unit
    capped_stake = min(raw_stake, max_stake)
    units = capped_stake / unit if unit else 0
    return {
        "prob": prob,
        "ev": ev,
        "sizing_ev": sizing_ev,
        "shrunk_ev": shrunk_ev,
        "conservative_fair": conservative_fair,
        "value_pct": value_pct,
        "raw_stake": raw_stake,
        "stake": capped_stake,
        "units": units,
        "capped": raw_stake > max_stake,
        "bank_used": bank,
    }


SPORT_EMOJI = {
    '⚽': 'Football', '🎾': 'Tennis', '🏀': 'Basketball', '🏒': 'Ice hockey',
    '⚾': 'Baseball', '🏈': 'American football', '🏐': 'Volleyball',
    '🏉': 'Rugby', '🏓': 'Table tennis', '🤾': 'Handball', '🏏': 'Cricket',
    '🥅': 'Ice hockey', '🥊': 'Boxing', '🥋': 'MMA', '🎱': 'Snooker',
    '🏸': 'Badminton', '🏊': 'Water polo', '🤽': 'Water polo', '⛳': 'Golf',
    '🏊‍♂️': 'Water polo', '🥏': 'Floorball', '🏇': 'Horse racing',
    '🏁': 'Motorsport', '🚗': 'Motorsport', '🎿': 'Winter sports', '🛷': 'Winter sports',
    '⛷️': 'Winter sports', '🤺': 'Fencing', '🚴': 'Cycling', '🏑': 'Field hockey',
    '🤼': 'Wrestling', '🏋️': 'Weightlifting', '🎮': 'Esports', '🕹️': 'Esports',
}
SPORT_EMOJI_BY_NAME = {}
for _emoji, _name in SPORT_EMOJI.items():
    SPORT_EMOJI_BY_NAME.setdefault(_name, _emoji)
SPORT_EMOJI_BY_NAME["Other"] = "🎲"

# Keyword fallback when no sport emoji is present. Matched against the whole
# alert text (usually the league line names the sport, e.g. "Basketball -
# Spain - ACB"). Order matters: check more specific terms before generic ones.
SPORT_KEYWORDS = [
    # Explicit sport names first — these are unambiguous and must win over the
    # generic football league-words (cup/league/liga) which appear in many
    # other sports' competition names (e.g. "Cricket ... World Cup").
    ("American football", ["american football", "nfl", "ncaaf"]),
    ("Table tennis", ["table tennis", "tt cup", "setka cup"]),
    ("Ice hockey", ["ice hockey", "icehockey", "nhl", "khl", "shl"]),
    ("Field hockey", ["field hockey"]),
    ("Cricket", ["cricket", "twenty20", "t20", "odi", "test match", "ipl", "bbl"]),
    ("Basketball", ["basketball", "nba", "euroleague", "acb", "wnba"]),
    ("Tennis", ["tennis", "atp", "wta", "itf", "challenger", "wimbledon", "roland garros"]),
    ("Baseball", ["baseball", "mlb", "npb", "kbo"]),
    ("Volleyball", ["volleyball"]),
    ("Handball", ["handball"]),
    ("Rugby", ["rugby", "nrl", "super rugby"]),
    ("MMA", ["mma", "ufc", "bellator"]),
    ("Boxing", ["boxing"]),
    ("Snooker", ["snooker"]),
    ("Darts", ["darts", "pdc"]),
    ("Badminton", ["badminton"]),
    ("Futsal", ["futsal"]),
    ("Water polo", ["water polo", "waterpolo"]),
    ("Golf", ["golf", "pga", "lpga"]),
    ("Esports", ["esports", "counter-strike", "cs2", "csgo", "dota", "league of legends",
                 "valorant", "call of duty", "starcraft", "rocket league"]),
    ("Motorsport", ["formula 1", "formula1", "motogp", "nascar", "motorsport"]),
    ("Cycling", ["cycling", "tour de france", "giro", "vuelta"]),
    ("Aussie rules", ["afl", "aussie rules"]),
    # Football: explicit names first, then the ambiguous generic league-words
    # LAST so they only match when no more specific sport did.
    ("Football", ["football", "soccer", "bundesliga", "eredivisie", "ligue",
                  "premier league", "efl", "uefa", "fifa", "deild", "ykkonen",
                  "kolmonen", "veikkaus", "allsvenskan", "la liga", "serie a",
                  "cup", "league", "liga", "serie"]),
]


def detect_sport(text):
    """Return the sport name, or 'Other' if genuinely unrecognizable.
    Emoji first (unambiguous), then keyword scan of the alert text."""
    for emoji, name in SPORT_EMOJI.items():
        if emoji in text:
            return name
    low = text.lower()
    for name, kws in SPORT_KEYWORDS:
        if any(k in low for k in kws):
            return name
    return "Other"


# Exact sport strings Bet-Analytix accepts on import. Anything the bot detects
# is translated to one of these before export; unmapped -> "" (blank imports
# cleanly, "Other" does not). Keys are the bot's internal names.
BET_ANALYTIX_SPORTS = {
    "Football": "Football",
    "Tennis": "Tennis",
    "Basketball": "Basketball",
    "Rugby": "Rugby",
    "Handball": "Handball",
    "Volleyball": "Volleyball",
    "Ice hockey": "Ice hockey",
    "American football": "US Football",
    "Canadian football": "Canadian Football",
    "Aussie rules": "Australian Football",
    "Baseball": "Baseball",
    "Boxing": "Boxe",
    "Badminton": "Badminton",
    "Golf": "Golf",
    "Darts": "Dart",
    "Snooker": "Snooker",
    "Cycling": "Cycling",
    "Table tennis": "Table tennis",
    "Horse racing": "Horse racing",
    "Esports": "eSport",
    "Cricket": "Cricket",
    "MMA": "MMA",
    "Futsal": "Futsal",
    "Water polo": "Water Polo",
    "Floorball": "Floorball",
    "Motorsport": "Car-Motorbike",   # closest Bet-Analytix category
    "Winter sports": "Alpine Skiing",
    # Detected but not in Bet-Analytix's list -> blank (import-safe):
    "Field hockey": "",
    "Wrestling": "",
    "Weightlifting": "",
    "Fencing": "",
    "Other": "",
}


def to_betanalytix_sport(sport):
    """Map an internal sport name to the exact Bet-Analytix string. Unknown or
    undetected sports fall back to 'Football' (the safe default the user
    prefers) rather than blank, so the CSV always has a valid, useful value."""
    if not sport:
        return "Football"
    return BET_ANALYTIX_SPORTS.get(sport) or "Football"


def sanitize_name(s):
    """Strip legacy-Markdown special characters from names that flow into
    Markdown messages (team, selection, league). One normalization at parse
    time protects every downstream render, export, and comparison — a name
    like "FC_Wacker" was crashing Telegram's entity parser and silently
    swallowing the whole alert card."""
    if not s:
        return s
    return (s.replace("_", " ").replace("*", "")
             .replace("`", "'").replace("[", "(").replace("]", ")").strip())


async def safe_reply(message, text, reply_markup=None, parse_mode="Markdown"):
    """reply_text that survives Markdown-breaking content: falls back to plain
    text instead of dropping the message. Returns the sent message or None."""
    try:
        return await message.reply_text(text, parse_mode=parse_mode,
                                        reply_markup=reply_markup)
    except Exception:
        try:
            return await message.reply_text(text, reply_markup=reply_markup)
        except Exception:
            return None


def parse_alert(text, entities=None):
    value_match = re.search(r'(\d+\.?\d*)%\s+value bet', text)
    header_value = float(value_match.group(1)) if value_match else None

    bet_match = re.search(r'Bet:\s+(.+?)\s+@\s+([\d.]+)', text)
    if not bet_match:
        return None

    bet_description = bet_match.group(1).strip()
    my_odds = float(bet_match.group(2))

    league = ""
    match_name = ""
    for line in text.split('\n'):
        m = re.search(r"([\w.\-'*&() ]+ vs [\w.\-'*&() ]+)", line)
        if m:
            match_name = m.group(1).strip()
            break
    league_match = re.search(r'\n[^\w\n]*([A-Za-z][\w .\-]+ - [\w0-9 .\-]+)\n', text)
    if league_match:
        league = league_match.group(1).strip()

    # Women's-game detection. OddsNotifier flags women's competitions in the
    # league/header text ("Women", "Ladies", women-specific leagues like WTA /
    # WNBA, or a standalone "W" tag). When detected, tag EACH TEAM in the match
    # name as "Team (W)" so the fixture reads "Team1 (W) vs Team2 (W)". The
    # selection/bet text is left untouched — only the match carries the tag.
    is_women = bool(re.search(
        r'\b(women|womens|woman|ladies|feminine|femenin[ao]?|f[ée]minin[es]?|'
        r'damen|dames|frauen|kvinner|kobiet|wta|wnba|nwsl|frauen[- ]?bundesliga)\b',
        text, re.IGNORECASE)) or bool(re.search(
        r'(\(w\)|\bw\b\s*[-–—]|\s[-–—]\s*w\b|\bU\d+\s*W\b|\bwomen\b)',
        text, re.IGNORECASE))
    if is_women and match_name and "(W)" not in match_name and " vs " in match_name:
        left, right = match_name.split(" vs ", 1)
        left, right = left.strip(), right.strip()
        # avoid doubling if a team already ends in W/(W)
        if not left.endswith("(W)"):
            left = re.sub(r'\s+W$', '', left).strip() + " (W)"
        if not right.endswith("(W)"):
            right = re.sub(r'\s+W$', '', right).strip() + " (W)"
        match_name = left + " vs " + right

    sport = detect_sport(text)

    # Pinnacle stake limit and payout — both are market-quality signals.
    # A EUR125 limit means Pinnacle itself doesn't trust this line with real
    # money yet; payout is 100% minus the vig that the devig has to guess away.
    limit_match = re.search(r'Pinnacle Odds\)\s*\([€EUR\s]*([\d][\d,.]*)\)', text)
    pinnacle_limit = None
    if limit_match:
        try:
            pinnacle_limit = float(limit_match.group(1).replace(",", ""))
        except ValueError:
            pass
    payout_match = re.search(r'Payout:\s*([\d.]+)\s*%', text)
    payout = float(payout_match.group(1)) if payout_match else None

    # Raw Pinnacle line (pre-devig) — e.g. "ML (Pinnacle Odds) (EUR 50)\nPayout: 92.7%\n1.662 - 2.120".
    # Needed to run our own power devig alongside the scanner's multiplicative
    # fair odds. Payout % and stake limit are noise between the header and the
    # odds, so allow up to two intervening lines.
    pinn_match = re.search(
        r'Pinnacle Odds\)[^\n]*\n(?:[^\n]*\n){0,2}?\s*([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)\s*\n',
        text)
    pinnacle_parts = []
    if pinn_match:
        try:
            pinnacle_parts = [float(x.strip()) for x in pinn_match.group(1).split('-')]
        except ValueError:
            pinnacle_parts = []

    fair_match = re.search(r'Fair Odds\)\s*\n([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        fair_match = re.search(r'Fair Odds\)\s*([\d.]+ - [\d.]+(?:\s*-\s*[\d.]+)?)', text)
    if not fair_match:
        return None

    fair_parts = [float(x.strip()) for x in fair_match.group(1).split('-')]

    # ── Bold-entity detection: direct and reliable ────────────────────────────
    # OddsNotifier bolds the specific fair odds value for the alerted bet in
    # the "ML (Fair Odds)" line.  Telegram passes this as MessageEntity objects
    # which tell us exactly which characters are bold — no guessing needed.
    bold_fair = None
    bold_position = None
    if entities:
        for entity in entities:
            if getattr(entity, 'type', None) != 'bold':
                continue
            try:
                bold_text = text[entity.offset: entity.offset + entity.length].strip()
                val = float(bold_text)
                # Must be a plausible odds value AND present in fair_parts
                if 1.01 < val < 50:
                    for i, fp in enumerate(fair_parts):
                        if abs(fp - val) < 0.001:
                            bold_fair = val
                            bold_position = i
                            break
                if bold_fair is not None:
                    break
            except (ValueError, TypeError):
                continue

    # ── Fallback heuristic (bold not available) ────────────────────────────────
    if bold_fair is not None:
        best_fair = bold_fair
    elif header_value and len(fair_parts) > 1:
        expected_fair = my_odds / (header_value / 100)
        best_fair = min(fair_parts, key=lambda x: abs(x - expected_fair))
    elif len(fair_parts) == 1:
        best_fair = fair_parts[0]
    else:
        best_fair = min(fair_parts, key=lambda x: abs(x - my_odds))

    # Determine position from heuristic if bold didn't give it
    if bold_position is None and len(fair_parts) > 1:
        bold_position = fair_parts.index(best_fair)

    # Kickoff datetime — alerts carry it under the fixture line, usually as
    # "01.07.2026 12:30" but the day/hour can be single-digit ("1.07.2026 9:00")
    # and some feeds use slashes or ISO. Capture broadly; parse_kickoff() later
    # normalizes whatever shape we grab. Requiring two-digit hours here was the
    # bug that left single-digit-hour kickoffs (e.g. 9:00) with no stored time,
    # so they could never be flagged overdue.
    ko_match = (
        re.search(r'(\d{1,2}[./]\d{1,2}[./]\d{2,4}\s+\d{1,2}:\d{2})', text)
        or re.search(r'(\d{4}-\d{2}-\d{2}[ T]\d{1,2}:\d{2})', text)
    )
    kickoff = ko_match.group(1).strip() if ko_match else ""

    # ── Power-devig fair odds for this selection ──────────────────────────────
    # Runs when the raw Pinnacle line was parsed, has the same shape as the
    # fair line, and we know which slot in it is ours (bold entity or the
    # closest-match heuristic above). Multiplicative devig (the scanner's
    # method) overstated longshot win probability by 2x+ in the tracked data;
    # the power method removes proportionally more vig from longshots.
    conservative_fair = None
    if (pinnacle_parts and len(pinnacle_parts) == len(fair_parts)
            and bold_position is not None and bold_position < len(pinnacle_parts)):
        devigged = power_devig(pinnacle_parts)
        if devigged and devigged[bold_position] > 0:
            conservative_fair = round(1.0 / devigged[bold_position], 3)

    return {
        "bet": sanitize_name(bet_description),
        "my_odds": my_odds,
        "alerted_odds": my_odds,
        "fair_odds": best_fair,
        "fair_parts": fair_parts,
        "pinnacle_parts": pinnacle_parts,        # raw pre-devig Pinnacle line
        "pinnacle_limit": pinnacle_limit,        # EUR stake limit shown on the line
        "payout": payout,                        # 100% - vig
        "conservative_fair": conservative_fair,  # power-devig fair for this pick
        "market_position_hint": bold_position,  # direct from bold, or heuristic
        "bold_detected": bold_fair is not None,  # flag so save_result can trust it fully
        "header_value": header_value,
        "match": sanitize_name(match_name),
        "league": sanitize_name(league),
        "sport": sport,
        "kickoff": kickoff,
    }


def _mins_to_kickoff(ko_raw):
    """Minutes until the listed kickoff, or None. Uses the same tolerant
    parser as the overdue system, so single-digit hours and alternate date
    formats work here too (the rigid strptime here was a second copy of the
    capture bug). Timezone may differ from the server by a constant offset,
    which preserves the relative comparisons the analysis needs."""
    dt = parse_kickoff(ko_raw)
    if dt is None:
        return None
    return round((dt - now_local()).total_seconds() / 60)


def kickoff_note(parsed):
    """Just the time to kickoff — no advice attached."""
    mins = _mins_to_kickoff(parsed.get("kickoff", ""))
    if mins is None or mins < -120:
        return ""
    if mins < 0:
        return "\n\u23f0 kicked off " + str(abs(mins)) + " min ago"
    if mins < 90:
        return "\n\u23f0 KO in " + str(mins) + " min"
    hours = mins // 60
    rem = mins % 60
    return "\n\u23f0 KO in " + str(hours) + "h" + (str(rem).zfill(2) if rem else "")


def bank_drift(user_id):
    """Settled P&L since /bank was last set. Returns
    (settled_pnl, live_bank_estimate, drift_fraction) or None if untrackable."""
    settings = get_settings(user_id)
    baseline = settings.get("bank", 0)
    since_raw = settings.get("bank_set_date")
    if not baseline or not since_raw:
        return None
    try:
        since = datetime.strptime(since_raw, "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    pnl = 0.0
    for b in bet_tracker.get(user_id, []):
        if b.get("result") in ("Pending", "Deleted", None):
            continue
        try:
            dt = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if dt < since:
            continue
        p = b.get("pnl")
        if p in ("", None):
            continue
        try:
            pnl += float(p)
        except (TypeError, ValueError):
            pass
    live = baseline + pnl
    return pnl, live, (pnl / baseline if baseline else 0.0)


def bank_drift_note(user_id):
    """Transparency line for the sizing bank: tells the user WHEN and WHY the
    bot is sizing off something other than the configured bank — drawdown
    shrink, ratchet step-up, or pending-exposure throttle. Silent when the
    sizing bank equals the configured bank (nothing to report)."""
    settings = get_settings(user_id)
    configured = settings.get("bank", 0)
    if not configured or not settings.get("auto_bank", True):
        return ""
    sizing = effective_bank(user_id, settings)
    if abs(sizing - configured) < max(1, configured * 0.01):
        return ""

    d = bank_drift(user_id)
    live = d[1] if d else configured
    _, pending = pending_stake_total(bet_tracker.get(user_id, []))
    haircut = settings.get("pending_haircut", 0.50)
    parts = []

    if live < configured:
        parts.append("📉 drawdown: sizing off live bank EUR" + str(round(live))
                     + " (was EUR" + str(configured) + ")")
    else:
        ratcheted = ratchet_bank(user_id, settings)
        if ratcheted > configured + 1:
            parts.append("📈 bank ratcheted up to EUR" + str(round(ratcheted))
                         + " (half of a sustained +" + str(round((live - configured)))
                         + " gain; /bank to set manually)")
    if pending > 0 and haircut > 0:
        parts.append("🔒 EUR" + str(round(pending * haircut)) + " reserved for "
                     + str(round(pending)) + " pending")
    # note the scaled max-stake ceiling when unit autoscale is moving it
    if settings.get("unit_autoscale", True) and settings.get("unit_size", 0):
        eu = effective_unit(user_id, settings, sizing_bank=sizing)
        if abs(eu - settings["unit_size"]) >= max(0.5, settings["unit_size"] * 0.05):
            arrow = "↑" if eu > settings["unit_size"] else "↓"
            parts.append("🎚 max-stake unit " + arrow + " EUR" + str(round(eu, 1))
                         + " (from EUR" + str(round(settings["unit_size"], 1)) + ")")
    if not parts:
        return ""
    return "\n💼 sizing bank EUR" + str(round(sizing)) + " — " + "; ".join(parts)


def risk_notes(user_id, settings):
    """Circuit breakers, one line each.
    Exposure: Kelly assumes sequential bets; a big pending pile means
    simultaneous losses hit harder than per-bet sizing accounts for.
    Daily stop: tilt-brake after a -10%-of-bank day."""
    notes = ""
    bank = effective_bank(user_id, settings) or settings.get("bank", 0)
    if not bank:
        return notes
    bets = bet_tracker.get(user_id, [])

    od = [b for b in bets if is_overdue(b)]
    if len(od) >= 3:
        od_stake = sum(b.get("stake", 0) for b in od)
        notes += ("\n\u23f0 " + str(len(od)) + " bets should already be settled (EUR"
                  + str(round(od_stake)) + ") — /pending overdue")

    n_pending, pending_stake = pending_stake_total(bets)
    cap = settings.get("max_exposure", 0.20)
    if pending_stake > bank * cap:
        notes += ("\n\U0001f4b0 EUR" + str(round(pending_stake)) + " pending ("
                  + str(round(pending_stake / bank * 100)) + "% of bank)")

    today = now_local().strftime("%Y-%m-%d")
    day_pnl = 0.0
    for b in bets:
        if b.get("result") in ("Pending", "Deleted", None):
            continue
        if not str(b.get("datetime", "")).startswith(today):
            continue
        try:
            day_pnl += float(b.get("pnl") or 0)
        except (TypeError, ValueError):
            pass
    if day_pnl <= -0.10 * bank:
        notes += ("\n\U0001f4c9 " + str(round(day_pnl)) + " today ("
                  + str(round(day_pnl / bank * 100)) + "% of bank)")
    return notes


MOVE_SNAPSHOT_RE = re.compile(
    r'(Opening\s*-\s*)?(\d{1,2}\s+\w{3},\s+\d{2}:\d{2}:\d{2})\s*\([€EUR\s]*([\d][\d,.]*)\)\s*\n\s*([\d.]+(?:\s*\([+-][\d.]+\))?(?:\s*-\s*[\d.]+(?:\s*\([+-][\d.]+\))?)+)'
)


def parse_movements(text):
    """Parses an OddsNotifier 'Movements' message into a list of snapshots:
    [{'time': str, 'limit': float, 'odds': [floats]}, ...] plus fixture/market."""
    snaps = []
    for m in MOVE_SNAPSHOT_RE.finditer(text):
        odds_line = m.group(4)
        odds = [float(x) for x in re.findall(r'(\d+\.\d+)(?!\))', odds_line)]
        # the (+0.080) deltas also match \d+\.\d+ — strip them by re-parsing
        odds = []
        for part in odds_line.split(' - '):
            om = re.match(r'\s*([\d.]+)', part)
            if om:
                odds.append(float(om.group(1)))
        if not odds:
            continue
        try:
            limit = float(m.group(3).replace(",", ""))
        except ValueError:
            limit = None
        snaps.append({"time": m.group(2), "limit": limit, "odds": odds,
                      "opening": bool(m.group(1))})
    if len(snaps) < 2:
        return None
    fixture = ""
    fm = re.search(r"([\w.\-'*&() ]+ vs [\w.\-'*&() ]+)", text)
    if fm:
        fixture = fm.group(1).strip()
    mk = re.search(r'movements\s+for\s+(\S+)', text, re.IGNORECASE)
    market = mk.group(1) if mk else ""
    return {"snaps": snaps, "fixture": fixture, "market": market}


def _dnb_match(ctx, row):
    """True when a 2-column movement row matches the Draw-No-Bet prices
    implied by the alert's 3-way fair line (within 4%). OddsNotifier's
    movement view sometimes shows home/away with the draw stripped out —
    those prices are NOT comparable to a 3-way ML market directly."""
    fair = ctx.get("fair_parts") or []
    if len(fair) != 3 or len(row) != 2:
        return False
    try:
        ph, pd, pa = 1 / fair[0], 1 / fair[1], 1 / fair[2]
        dnb_h = (ph + pa) / ph
        dnb_a = (ph + pa) / pa
        return (abs(row[0] - dnb_h) / dnb_h < 0.04
                and abs(row[1] - dnb_a) / dnb_a < 0.04)
    except ZeroDivisionError:
        return False


def _col_label(i, n_cols):
    """Movement columns read left->right as Home / (Draw) / Away."""
    if n_cols == 2:
        return "Home" if i == 0 else "Away"
    if n_cols == 3:
        return ["Home", "Draw", "Away"][i]
    return "Col " + str(i + 1)


def analyze_movements(user_id, mv):
    """Line-history read for the LAST alert. Returns (text, calc_id):
    calc_id is set when an updated stake could be computed reliably (the
    movement row has the same shape as the alert's market) — the caller
    attaches a Track button to it. Otherwise the text ends with a prompt
    to send the latest Pinnacle odds manually via /pinn.

    Direction, from the bettor's side: Pinnacle SHORTENING your selection
    = market moving WITH your fixed price (what positive CLV looks like);
    DRIFTING OUT = stale alert; reversals at tiny limits = noise."""
    snaps = mv["snaps"]
    n_cols = min(len(s["odds"]) for s in snaps)
    ctx = last_parsed.get(user_id)

    ctx_ok = bool(ctx)
    if ctx_ok and mv["fixture"] and ctx.get("match"):
        a = mv["fixture"].lower().replace(" ", "")
        b = ctx["match"].lower().replace(" ", "")
        ctx_ok = (a in b or b in a or a == b)

    pinn = (ctx.get("pinnacle_parts") or []) if ctx_ok else []
    pos = ctx.get("market_position_hint") if ctx_ok else None
    cols_match = ctx_ok and pinn and len(pinn) == n_cols
    dnb = (not cols_match) and ctx_ok and _dnb_match(ctx, snaps[-1]["odds"][:n_cols])

    # column for the alerted selection
    col = None
    if cols_match and pos is not None and pos < n_cols:
        col = pos
    elif ctx_ok and pos is not None and pos < len(pinn) and not dnb:
        target = pinn[pos]
        col = min(range(n_cols), key=lambda i: abs(snaps[-1]["odds"][i] - target))

    series_all = [[s["odds"][i] for s in snaps] for i in range(n_cols)]
    lines = ["*\U0001f4c8 Line history — " + (mv["fixture"] or "last alert")
             + (" (" + mv["market"] + ")" if mv["market"] else "") + "*", ""]

    limits = [s["limit"] for s in snaps if s.get("limit")]
    max_limit = max(limits) if limits else None

    def trend_word(chg):
        if chg > 0.02:
            return "drifting OUT"
        if chg < -0.02:
            return "shortening"
        return "flat"

    for i, series in enumerate(series_all):
        net = (series[-1] - series[0]) / series[0]
        tail = series[-3:] if len(series) >= 3 else series
        recent = (tail[-1] - tail[0]) / tail[0]
        deltas = [series[k + 1] - series[k] for k in range(len(series) - 1)]
        reversals = sum(1 for k in range(1, len(deltas)) if deltas[k] * deltas[k - 1] < 0)
        tag = "  \u2190 *your bet*" if i == col else ""
        lines.append(
            ("%s: %.3f \u2192 %.3f (%+.1f%% since open, last moves %s, %d reversal%s)%s"
             % (_col_label(i, n_cols), series[0], series[-1], net * 100,
                trend_word(recent), reversals, "" if reversals == 1 else "s", tag)))

    verdicts = []
    calc_id = None

    if dnb:
        lines += ["", "\u26a0\ufe0f These two columns match the *Draw-No-Bet* prices implied by "
                  "your alert's 3-way line — the draw is stripped out, so they are NOT directly "
                  "comparable to your ML odds. Trend direction still reads normally "
                  "(Home shortening = money on Home)."]

    if col is not None and ctx_ok:
        series = series_all[col]
        last = series[-1]
        deltas = [series[k + 1] - series[k] for k in range(len(series) - 1)]
        reversals = sum(1 for k in range(1, len(deltas)) if deltas[k] * deltas[k - 1] < 0)
        vol = (max(series) - min(series)) / (sum(series) / len(series))
        tail = series[-3:] if len(series) >= 3 else series
        recent = (tail[-1] - tail[0]) / tail[0]

        fair_entry = ctx.get("fair_odds")
        pinn_entry = pinn[pos] if (pos is not None and pos < len(pinn)) else None

        if cols_match and fair_entry and pinn_entry and ctx.get("my_odds"):
            # reliable update: full power devig of the fresh row
            devigged = power_devig(snaps[-1]["odds"][:n_cols])
            if devigged and devigged[col] > 0:
                fair_now = round(1.0 / devigged[col], 3)
                ev_now = (ctx["my_odds"] / fair_now - 1) * 100
                ev_alert = (ctx["my_odds"] / fair_entry - 1) * 100
                lines += ["",
                          "Updated Pinnacle: " + str(last) + " (was " + str(pinn_entry) + ")",
                          "Updated fair: " + str(fair_now) + " (was " + str(fair_entry) + ")",
                          "*Updated EV @ " + str(ctx["my_odds"]) + ": "
                          + ("+" if ev_now >= 0 else "") + str(round(ev_now, 2))
                          + "%* (was " + ("+" if ev_alert >= 0 else "") + str(round(ev_alert, 2)) + "%)"]
                settings = get_settings(user_id)
                if is_configured(settings):
                    updated = dict(ctx)
                    updated["fair_odds"] = fair_now
                    updated["pinnacle_parts"] = snaps[-1]["odds"][:n_cols]
                    fresh = calculate_ev(fair_now, ctx["my_odds"], settings,
                                         bank=effective_bank(user_id, settings))
                    fresh["blocked"] = ev_now / 100 < effective_min_ev(
                        ctx["my_odds"], settings)
                    lines.append("Updated stake: EUR" + str(round(0 if fresh["blocked"] else fresh["stake"]))
                                 + (" (below your EV threshold)" if fresh["blocked"] else
                                    " (" + str(round(fresh["units"], 2)) + "u)"))
                    last_parsed[user_id] = updated
                    calc_id = save_result(user_id, updated, fresh)
                if ev_now < 0:
                    verdicts.append("\U0001f534 The move has eaten the edge — updated EV is negative.")
                elif ev_now < ev_alert - 2:
                    verdicts.append("\U0001f7e0 Edge is evaporating — only bet if you act immediately.")
        if recent < -0.02:
            verdicts.append("\U0001f7e2 Pinnacle is shortening your selection — the market is moving "
                            "WITH your bet. Betting ahead of a move like this is what positive CLV looks like.")
        elif recent > 0.02:
            verdicts.append("\U0001f534 Pinnacle is drifting your selection OUT — stale-alert pattern; "
                            "the fair odds the alert was priced against no longer exist.")
        if reversals >= 2 and vol > 0.10:
            verdicts.append("\U0001f7e1 Whipsaw: " + str(reversals) + " reversals, "
                            + str(round(vol * 100)) + "% range — the line hasn't decided what it "
                            "thinks; every snapshot (including the alert's) is unreliable.")
    elif not ctx_ok:
        lines += ["", "_Couldn't link this to your last alert — forward the alert first, then the Movements message._"]

    if max_limit is not None and max_limit < 500:
        verdicts.append("\u26a0\ufe0f Limits of EUR" + str(round(max_limit)) + " throughout — Pinnacle "
                        "itself won't take real money here; every signal above is low-confidence.")

    if verdicts:
        lines += [""] + verdicts

    if calc_id is None and ctx_ok:
        lines += ["", "\U0001f4cc Send me the *latest Pinnacle odds* to update fair/EV/stake: "
                  "`/pinn 5.2` (your selection only, entry devig reused) or the full line "
                  "`/pinn 1.33 5.28 5.12` (fresh power devig)."]

    return "\n".join(lines), calc_id


def alert_age_minutes(message):
    """Age of a forwarded alert, from Telegram's forward metadata.
    Supports both the modern forward_origin API and the legacy
    forward_date attribute. Returns None when not a forward."""
    fwd_date = None
    fo = getattr(message, "forward_origin", None)
    if fo is not None:
        fwd_date = getattr(fo, "date", None)
    if fwd_date is None:
        fwd_date = getattr(message, "forward_date", None)
    if fwd_date is None:
        return None
    try:
        now = datetime.now(fwd_date.tzinfo) if getattr(fwd_date, "tzinfo", None) else datetime.now()
        return (now - fwd_date).total_seconds() / 60
    except Exception:
        return None


def alert_age_note(message):
    age = alert_age_minutes(message)
    if age is None or age <= 10:
        return ""
    return "\n\u23f1\ufe0f alert " + str(int(age)) + " min old — verify live price"


def format_response(parsed, calc, settings, note=""):
    """Screenshot-style layout (the original). Verdict, selection, fair/min
    odds, value/EV, probabilities, stake. The power-devig line only appears
    when it is MORE conservative than the scanner's own number (lower EV) —
    when they agree there is nothing to add. All situational notes (bank
    drift, kickoff, limits...) are sent as a separate message by the caller
    so this card stays clean."""
    ev_pct = calc["ev"] * 100
    stake = round(calc["stake"])
    units = calc["units"]
    fair_prob = 1 / parsed["fair_odds"] * 100
    soft_prob = 1 / parsed["my_odds"] * 100
    edge = fair_prob - soft_prob

    # Bracket-aware threshold: min_ev absorbs execution slippage, which the
    # data showed concentrates in fast 2.0+ markets; slow sub-2.0 markets keep
    # a lower bar (they were perfectly calibrated). Interpolated across [1.9,
    # 2.1] so odds either side of 2.00 aren't treated as a cliff.
    eff_min_ev = effective_min_ev(parsed["my_odds"], settings)
    min_odds = parsed["fair_odds"] * (1 + eff_min_ev)

    max_odds = settings.get("max_odds", 3.5)
    price_drift = parsed["my_odds"] - parsed.get("alerted_odds", parsed["my_odds"])

    # ── Verdict: the EV threshold skips a bet, plus ONE exception at
    # extreme odds (>= highodds_skip_at, default 6.0) with EV under the
    # high-odds floor.
    #
    # History worth keeping: a REVERSAL of this rule was shipped in Aug 2026
    # on an apparent "6+/EV<10 earns +23% ROI" lane. That lane was a bug —
    # bets with MISSING EV were being counted as EV=0, turning a real 12-bet
    # lane into a fake 88-bet winner. Corrected: 6+/EV>=10 is n=81 at -27.6%
    # ROI, 6+/EV<10 is n=12 at -100%. Both lose; a permutation test on the
    # split gives p=0.556 (pure noise), and CLV ranks the lanes opposite to
    # ROI. The reversal was reverted. Neither sub-split is evidence-backed —
    # do not re-cut this lane without a sample that survives a permutation
    # test AND agrees with CLV.
    highodds_min_ev = settings.get("highodds_min_ev", 0.10)
    # the rule itself lives in skip_reason(); these only phrase it
    if settings.get("highodds_mode", "below") == "below":
        highodds_reason = "EV under "
        highodds_tail = "% (negative-CLV profile)"
    else:
        highodds_reason = "EV at/above "
        highodds_tail = "% (lane underperforms its CLV)"
    reason = skip_reason(calc["ev"], parsed["my_odds"], settings)
    if reason == "negative":
        verdict = "\u274c SKIP - Negative EV"
    elif reason == "below_min_ev":
        verdict = "\u274c SKIP - Below threshold"
    elif reason == "highodds":
        verdict = ("\u274c SKIP - Odds " + str(parsed["my_odds"]) + " with "
                   + highodds_reason + str(round(highodds_min_ev * 100))
                   + highodds_tail)
    else:
        verdict = "\u2705 BET"

    blocked = verdict.startswith("\u274c") or verdict.startswith("\u26a0")
    # save_result runs after format_response in every flow — flag the calc so
    # a skipped bet that gets tracked anyway starts at stake 0.
    calc["blocked"] = blocked

    lines = [
        verdict,
        "",
        "*" + parsed["bet"] + " @ " + str(parsed["my_odds"]) + "*",
        "Fair odds: " + str(parsed["fair_odds"]),
        "Min odds to bet: " + str(round(min_odds, 3)),
        "",
        "Value: " + str(round(calc["value_pct"], 1)) + "%",
        "EV: " + str(round(ev_pct, 2)) + "%",
    ]

    # Power devig shown only when it disagrees downward with the scanner
    # (cons fair > scanner fair => lower EV). Stakes are already sized off
    # the worse of the two either way.
    cons = calc.get("conservative_fair") or parsed.get("conservative_fair")
    if cons and cons > parsed["fair_odds"] + 0.001:
        cons_ev = (parsed["my_odds"] / cons - 1) * 100
        lines.append("EV (power devig): " + str(round(cons_ev, 2))
                     + "% — stake sized off this")

    lines += [
        "",
        "Pinnacle prob: " + str(round(fair_prob, 1)) + "%",
        "Softbook prob: " + str(round(soft_prob, 1)) + "%",
        "Edge: " + ("+" if edge >= 0 else "") + str(round(edge, 1)) + "%",
        "",
    ]
    if blocked:
        lines.append("Stake: EUR0 (skipped — would have been EUR" + str(stake) + ")")
    else:
        lines.append("Stake: EUR" + str(stake) + " (" + str(round(units, 2)) + "u)"
                     + (" (capped at max)" if calc["capped"] else ""))

    if note:
        lines.append("")
        lines.append(note)

    return "\n".join(lines)


def collect_notes(user_id, settings, parsed, calc, message=None, extra=""):
    """Situational notes, split by importance:
      critical — money/safety warnings that must always be shown
                 (exposure breach, daily-stop; duplicate warnings are
                 appended by the alert flow).
      info     — context worth having but not worth interrupting for
                 (limits/vig, profile tags, kickoff, alert age, sizing-bank
                 transparency). Shown on demand via the \u2139\ufe0f button.
    Returns (critical_text, info_text); either can be ''."""
    info = []
    q = market_quality_note(parsed)
    if q:
        info.append(q)

    # Profile warnings (pass-through + tagged)
    my_odds = parsed.get("my_odds") or 0
    ev = calc.get("ev", 0)
    max_odds = settings.get("max_odds", 3.5)
    max_odds_hard = settings.get("max_odds_hard", 999.0)
    highodds_min_ev = settings.get("highodds_min_ev", 0.10)
    max_ev = settings.get("max_ev", 0.20)
    if my_odds > max_odds and ev < highodds_min_ev:
        info.append("\u26a0\ufe0f high odds + EV < " + str(round(highodds_min_ev * 100))
                    + "%: weak profile — tagged [HO] for evaluation")
    elif my_odds > max_odds:
        info.append("\U0001f9ea odds > " + str(max_odds) + " — evaluation lane, tagged [HO]")
    if max_odds_hard < 900 and my_odds > max_odds_hard:
        info.append("\u26a0\ufe0f above your /highodds hard cap " + str(max_odds_hard)
                    + " (0 wins in 15 in July at extreme odds)")
    if ev > max_ev:
        info.append("\U0001f9ea EV " + str(round(ev * 100, 1)) + "% > " + str(int(max_ev * 100))
                    + "% — stake sized as if EV were " + str(int(max_ev * 100))
                    + "% (claims above it realized less CLV, not more); tagged [EV"
                    + str(int(max_ev * 100)) + "+]")

    k = kickoff_note(parsed)
    if k:
        info.append(k.strip())
    if message is not None:
        a = alert_age_note(message)
        if a:
            info.append(a.strip())
    b = bank_drift_note(user_id)
    if b:
        info.append(b.strip())
    if extra:
        info.append(extra.strip())

    critical = []
    r = risk_notes(user_id, settings)
    if r:
        critical.append(r.strip())

    crit_text = ("\u26a0\ufe0f " + "\n".join(critical)) if critical else ""
    info_text = ("\u2139\ufe0f " + "\n".join(info)) if info else ""
    return crit_text, info_text


def build_notes(user_id, settings, parsed, calc, message=None, extra=""):
    """Full notes in one string (critical + info) for the flows that show
    everything at once (/pinn, fair-odds, movements)."""
    crit, inf = collect_notes(user_id, settings, parsed, calc, message, extra)
    return (crit + "\n\n" + inf).strip() if (crit and inf) else (crit or inf)

def market_quality_note(parsed, verbose=False):
    """Market-quality flags from the alert's own numbers.

    - Stake limit: Pinnacle caps exposure while a market is forming. A tiny
      limit means one small bet moves the line — 'fair' is an opinion there,
      not a market.
    - Payout: 100% minus vig. Heavy vig means the devig has a lot of
      probability mass to guess away; at longer odds that guess can exceed
      the entire claimed EV.
    Compact by default; /verbose restores the explanations.
    """
    notes = []
    # NOTE: the low-limit warning was removed after 58 tracked LOWLIM bets showed
    # low-limit alerts OUTPERFORMING the core book (+10.5% CLV, 25 wins vs 19.5
    # expected, +63% ROI). Limit size didn't predict CLV in the data (corr +0.014),
    # so the warning was misleading for this flow. The [LOWLIM] export tag is kept
    # (see build_export_tags) so the profile stays monitorable passively.
    payout = parsed.get("payout")
    if payout is not None and payout < 90 and parsed.get("my_odds", 0) >= 2.5:
        if verbose:
            notes.append(
                "\u26a0\ufe0f *Payout " + str(payout) + "%* — " + str(round(100 - payout, 1))
                + "% vig. At these odds the devig guesswork alone can exceed the claimed edge."
            )
        else:
            notes.append("\u26a0\ufe0f " + str(round(100 - payout, 1)) + "% vig")
    if not notes:
        return ""
    return ("\n\n" + "\n\n".join(notes)) if verbose else " \u00b7 ".join(notes)


calc_cache = {}          # user_id -> OrderedDict[calc_id -> bet dict]
_calc_id_counter = itertools.count(1)
CALC_CACHE_MAX_PER_USER = 300


def _eval_tags(parsed, calc, settings):
    """Short tags identifying which pass-through profile a bet belongs to,
    so external CLV analysis can judge each on its own sample:
    HO = odds above the soft cap; EV20+ = claimed EV above the sizing cap;
    BELOW = executed under the alerted price; LOWLIM = Pinnacle limit <200;
    HI12 = odds >= 12 (the band where combined CLV goes soft — +1.8%, negative
    in 12-20 — so it's isolated to accumulate toward its own 50-bet verdict)."""
    tags = []
    my_odds = parsed.get("my_odds") or 0
    if my_odds > settings.get("max_odds", 3.5):
        tags.append("HO")
    if calc.get("ev", 0) > settings.get("max_ev", 0.20):
        tags.append("EV" + str(int(settings.get("max_ev", 0.20) * 100)) + "+")
    if parsed.get("alerted_odds") is not None and my_odds - parsed["alerted_odds"] < -0.01:
        tags.append("BELOW")
    lim = parsed.get("pinnacle_limit")
    if lim is not None and lim < 200:
        tags.append("LOWLIM")
    if my_odds >= 12:
        tags.append("HI12")
    return tags


FAIR_LINE_RE = re.compile(
    # market label = any words, optionally with a (handicap/line) parameter,
    # e.g. "ML", "Spread (1.5)", "Totals (4.25)", "Corners (9.5)",
    # "Both Teams To Score". Followed by the "(€ 125)" stake block, then the
    # odds line. Any market type works; only devigged lines are kept below.
    r'^\s*([A-Za-z][A-Za-z .]*?(?:\s*\([\d.]+\))?)\s*'
    r'\([€EUR$][^)]*\)\s*\n\s*'
    r'([\d.]+(?:\s*-\s*[\d.]+)+)\s*$',
    re.MULTILINE)


def parse_fair_odds_message(text):
    """Parse a 'Showing Fair Odds' message into markets. Returns
    {'fixture': str, 'ml': [floats]|None, 'markets': {label: [floats]}}.
    Verifies each market's implied probabilities sum to ~1.0 (these are
    already devigged); markets that don't are ignored as malformed."""
    fixture = ""
    fm = re.search(r"([\w.\-'*&() ]+ vs [\w.\-'*&() ]+)", text)
    if fm:
        fixture = fm.group(1).strip()
    ml = None
    markets = {}
    for m in FAIR_LINE_RE.finditer(text):
        label = re.sub(r'\s+', ' ', m.group(1)).strip()
        try:
            odds = [float(x.strip()) for x in m.group(2).split('-')]
        except ValueError:
            continue
        if any(o <= 1.0 for o in odds):
            continue
        s = sum(1.0 / o for o in odds)
        if abs(s - 1.0) > 0.02:          # not devigged -> skip
            continue
        if label == "ML":
            ml = odds
        else:
            markets[label] = odds
    if ml is None and not markets:
        return None
    return {"fixture": fixture, "ml": ml, "markets": markets}


def _extract_line_number(text):
    """Pull a handicap/total line like 4.25, 3.5, -0.75 from text. Returns
    float or None."""
    m = re.search(r'([+-]?\d+(?:\.\d+)?)', text or "")
    return float(m.group(1)) if m else None


def apply_fair_odds(user_id, settings, fo):
    """Update the last alert's fair odds from a Fair-Odds message and
    recalculate. Handles every market the message can contain:

      - ML  -> match the alerted selection to the ML column (Home/Draw/Away)
               by market position or closest price.
      - Totals / Spread / Corners / any Over-Under market -> find the line
        matching the alert's handicap (e.g. Totals (4.25)) and pick the
        Over (col 0) or Under (col 1) side from the selection text.

    Returns (reply_text, calc_id|None)."""
    ctx = last_parsed.get(user_id)
    if not ctx or not ctx.get("my_odds"):
        return ("Forward the alert first, then this Fair Odds message — I attach "
                "these odds to your last alert.", None, None, None)
    if not is_configured(settings):
        return ("Set /bank and /unit first.", None, None, None)

    bet_text = (ctx.get("bet") or "")
    market = _classify_market(bet_text)
    fair_now = None
    how = ""

    if market in ("goals", "corners", "cards", "handicap"):
        # Over/Under-style: find the market line matching the alert's handicap.
        want_line = _extract_line_number(bet_text)
        is_under = bool(re.search(r'\bunder\b', bet_text, re.IGNORECASE))
        # side: Over is the first column, Under the second, in these messages.
        side = 1 if is_under else 0
        best_label = None
        for label, odds in fo["markets"].items():
            lnum = _extract_line_number(label)
            if lnum is not None and want_line is not None and abs(lnum - want_line) < 0.001 \
                    and len(odds) == 2:
                fair_now = odds[side]
                best_label = label
                how = ("matched " + label + " " + ("Under" if is_under else "Over")
                       + " (already devigged)")
                break
        if fair_now is None:
            avail = ", ".join(fo["markets"].keys()) or "none"
            return ("This Fair-Odds message has: " + avail + ".\n"
                    "I couldn't find the exact line for *" + bet_text + "*. "
                    "Send its fair price directly with `/pinn <fair_odds>` "
                    "(already devigged, used as-is).", None, None, None)
    else:
        # ML (or generic) -> use the ML line.
        ml = fo.get("ml")
        if not ml:
            lines = ["*\U0001f4d0 Fair odds — " + (fo["fixture"] or "last alert") + "*", ""]
            for label, odds in fo["markets"].items():
                lines.append(label + ": " + " / ".join(str(o) for o in odds))
            lines += ["", "No ML line here to match your selection. Send the fair price "
                      "for your pick with `/pinn <fair_odds>` (already devigged)."]
            return ("\n".join(lines), None, None, None)
        pos = ctx.get("market_position_hint")
        pinn = ctx.get("pinnacle_parts") or []
        if pos is not None and len(ml) == len(pinn) and pos < len(ml):
            col = pos
            how = "matched by market position (already devigged)"
        else:
            target = ctx.get("fair_odds") or ctx["my_odds"]
            col = min(range(len(ml)), key=lambda i: abs(ml[i] - target))
            how = "matched to closest ML column (already devigged)"
        fair_now = ml[col]
        fo_ml = ml

    updated = dict(ctx)
    updated["fair_odds"] = fair_now
    updated["conservative_fair"] = None
    if market not in ("goals", "corners", "cards", "handicap"):
        updated["fair_parts"] = fo.get("ml")
        updated["pinnacle_parts"] = fo.get("ml")   # already fair
    else:
        # 2-way market: store the pair so a later /pinn or movements read is consistent
        for label, odds in fo["markets"].items():
            if _extract_line_number(label) == _extract_line_number(bet_text):
                updated["fair_parts"] = odds
                updated["pinnacle_parts"] = odds
                updated["market_position_hint"] = 1 if re.search(r'\bunder\b', bet_text, re.I) else 0
                break
    last_parsed[user_id] = updated

    calc = calculate_ev(fair_now, updated["my_odds"], settings,
                        bank=effective_bank(user_id, settings))
    ev_was = (ctx["my_odds"] / ctx["fair_odds"] - 1) * 100 if ctx.get("fair_odds") else None

    reply = format_response(updated, calc, settings,
                            note="\U0001f4d0 Fair odds from Fair-Odds message: " + str(fair_now)
                                 + " (" + how + ")"
                                 + ("  ·  EV was " + ("+" if ev_was >= 0 else "")
                                    + str(round(ev_was, 2)) + "%" if ev_was is not None else ""))
    others = [l for l in fo["markets"].keys()]
    if others:
        reply += "\n\n_Other lines in this message: " + ", ".join(others) \
                 + " (use /pinn to switch)._"
    # re-run the duplicate check against the freshly recomputed EV, so a repeat
    # alert flagged as a duplicate stays flagged after you send its lines
    dup_note, _k, _i, combine_idx = build_duplicate_note(user_id, updated, calc)
    if dup_note:
        reply += dup_note
    calc_id = save_result(user_id, updated, calc)
    return (reply, calc_id, combine_idx, calc.get("stake"))


def _import_dedup_key(b):
    """Identity of a bet for duplicate detection across imports and live bets:
    date (to the minute) + selection + odds. Enough to distinguish genuine
    bets while catching re-imports of the same export."""
    return (
        str(b.get("datetime", ""))[:16],
        str(b.get("bet", "")).strip().lower(),
        round(float(b.get("my_odds") or 0), 2),
    )


# "Selection (Home vs Away)" — the shape build_betanalytix_csv() writes when
# the selection doesn't already name a team. The fixture is matched greedily to
# the FINAL closing paren so nested parens inside team names survive: women's
# fixtures like "Draw (Sao Paulo (W) vs Mirassol (W))" used to fail the split,
# leaving the whole label as the selection. That broke duplicate detection —
# the stored bet is "Draw", the re-imported one was the full string — so every
# such bet was appended again on each import instead of being recognised.
LABEL_MATCH_RE = re.compile(r"^(.*?)\s*\((.+\s+vs\s+.+)\)\s*$")


def _split_label(label):
    """('selection', 'match') from an exported label; match is '' if absent."""
    m = LABEL_MATCH_RE.match(label)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return label, ""


def parse_betanalytix_export(text):
    """Parse a Bet-Analytix CSV export (the format the user sends) into internal
    bet records. Returns (records, skipped). Maps State->result, splits
    'Selection (Match)' labels, derives CLV from Closing Odds, reads EV% from
    the Comment. Tolerant of the semicolon delimiter and a BOM."""
    import io as _io
    records = []
    skipped = {"unsettled": 0, "bad_row": 0}
    reader = csv.DictReader(_io.StringIO(text.lstrip("\ufeff")), delimiter=";")

    def num(x):
        try:
            return float(str(x).replace(",", ".").strip())
        except (ValueError, AttributeError):
            return None

    state_map = {
        "Won": "Win", "Half Won": "Win", "Lost": "Loss", "Half Lost": "Loss",
        "Void": "Void", "Refunded": "Void", "Refund": "Void",
        "Canceled": "Void", "Cancelled": "Void",
        "Withdrawal": "Void", "Cashout": "Cashout", "Pending": "Pending",
    }
    for row in reader:
        try:
            result = state_map.get((row.get("State") or "").strip())
            if result in (None, "Pending"):
                skipped["unsettled"] += 1
                continue
            odds = num(row.get("Odds"))
            if not odds:
                skipped["bad_row"] += 1
                continue
            label = (row.get("Label of bet") or "").strip()
            selection, match = _split_label(label)
            closing = num(row.get("Closing Odds"))
            profit = num(row.get("Profit")) or 0.0
            stake = num(row.get("Stake")) or 0.0
            evm = re.match(r"EV ([\d.]+)%", row.get("Comment") or "")
            ev_pct = float(evm.group(1)) if evm else num(row.get("EV"))
            raw_date = (row.get("Date") or "").strip()
            dt_norm = raw_date
            for fmt in ("%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    dt_norm = datetime.strptime(raw_date[:19], fmt).strftime("%Y-%m-%d %H:%M")
                    break
                except ValueError:
                    continue
            records.append({
                "datetime": dt_norm,
                "match": sanitize_name(match),
                "league": (row.get("Competition") or "").strip(),
                "sport": (row.get("Sport") or "Other").strip() or "Other",
                "bet": sanitize_name(selection),
                "my_odds": odds,
                "alerted_odds": odds,
                "fair_odds": closing if closing else None,
                "closing_odds": closing,
                "clv_pct": ((odds / closing - 1) * 100) if closing else None,
                "ev_pct": ev_pct,
                "stake": round(stake),
                "result": result,
                "pnl": round(profit, 2),
                "tags": [],
                "imported": True,
                "kickoff": "",
                "pinnacle_limit": None,
            })
        except Exception:
            skipped["bad_row"] += 1
    return records, skipped


def _backfill_clv(existing_bet, rec):
    """Fill a closing price onto a bet the bot already has. Returns
    "filled", "conflict" or None.

    Strictly additive: an existing closing price is never overwritten, because
    a value already in the bot may have been entered by hand through /clv and
    the export is not automatically the better source. A row that disagrees is
    reported instead of applied."""
    closing = rec.get("closing_odds")
    if not closing:
        return None
    have = existing_bet.get("closing_odds")
    if have:
        return "conflict" if abs(float(have) - float(closing)) > 0.005 else None
    existing_bet["closing_odds"] = closing
    existing_bet["clv_pct"] = rec.get("clv_pct")
    return "filled"


def import_bets(user_id, records):
    """Merge imported records into the tracker.

    A record that duplicates an existing bet (date+selection+odds) is not
    added again, but it is no longer discarded outright: if it carries a
    closing price the bot is missing, that price is backfilled onto the bet it
    matches. A full Bet-Analytix export is therefore the way to bring months of
    CLV in at once, instead of retyping it bet by bet through /clv.

    Snapshots the tracker first so /undoimport can restore it, and auto-rolls
    back if anything fails mid-merge.
    Returns (added, duplicates, updated, conflicts, backed_up)."""
    backed_up = snapshot_before_import(user_id)
    before_list = [dict(b) for b in bet_tracker.get(user_id, [])]
    try:
        by_key = {}
        for b in bet_tracker.get(user_id, []):
            by_key.setdefault(_import_dedup_key(b), b)
        added = dups = updated = conflicts = 0
        seen = set()
        for rec in records:
            key = _import_dedup_key(rec)
            match = by_key.get(key)
            if match is not None or key in seen:
                dups += 1
                if match is not None:
                    outcome = _backfill_clv(match, rec)
                    if outcome == "filled":
                        updated += 1
                    elif outcome == "conflict":
                        conflicts += 1
                continue
            seen.add(key)
            bet_tracker.setdefault(user_id, []).append(rec)
            by_key[key] = rec
            added += 1
        if added or updated:
            bet_tracker[user_id].sort(key=lambda b: _bet_date(b) or datetime.min)
            persist_tracker()
        return added, dups, updated, conflicts, backed_up
    except Exception:
        # roll back to the exact pre-import list so bad data never persists
        bet_tracker[user_id] = before_list
        persist_tracker()
        raise


def save_result(user_id, parsed, calc):
    fair_prob = 1 / parsed["fair_odds"] * 100
    soft_prob = 1 / parsed["my_odds"] * 100
    fair_parts = parsed.get("fair_parts", [])

    # Use the bold-detected position if parse_alert found it; otherwise
    # fall back to the closest-match heuristic as before.
    if parsed.get("market_position_hint") is not None:
        market_position = parsed["market_position_hint"]
    elif len(fair_parts) > 1:
        market_position = min(range(len(fair_parts)),
                              key=lambda k: abs(fair_parts[k] - parsed["fair_odds"]))
    else:
        market_position = 0

    bet = {
        "datetime": now_local().strftime("%Y-%m-%d %H:%M"),
        "match": parsed.get("match", ""),
        "league": parsed.get("league", ""),
        "sport": parsed.get("sport", "Other"),
        "bet": parsed["bet"],
        "alerted_odds": parsed.get("alerted_odds", parsed["my_odds"]),
        "my_odds": parsed["my_odds"],
        "fair_odds": parsed["fair_odds"],
        "fair_parts_at_entry": fair_parts,   # full market line at bet time
        "kickoff": parsed.get("kickoff", ""),
        "mins_to_ko": _mins_to_kickoff(parsed.get("kickoff", "")),  # at calc time; approx (tz)
        "market_position": market_position,   # this bet's slot in that array
        "ev_pct": calc["ev"] * 100,
        "value_pct": calc["value_pct"],
        "pinnacle_prob": fair_prob,
        "soft_prob": soft_prob,
        "edge": fair_prob - soft_prob,
        "conservative_fair": parsed.get("conservative_fair"),
        # Raw (vigged) Pinnacle price for this selection at entry — kept so
        # /close can estimate the closing devig factor later.
        "tags": _eval_tags(parsed, calc, get_settings(user_id)),
        "pinnacle_limit": parsed.get("pinnacle_limit"),
        "payout": parsed.get("payout"),
        "pinnacle_at_entry": (
            parsed["pinnacle_parts"][market_position]
            if parsed.get("pinnacle_parts") and market_position < len(parsed.get("pinnacle_parts", []))
            else None
        ),
        "stake": 0 if calc.get("blocked") else round(calc["stake"]),
        "skipped_by_filter": bool(calc.get("blocked")),
        "result": "Pending",
        "pnl": "",
    }
    last_result[user_id] = bet

    calc_id = next(_calc_id_counter)
    user_cache = calc_cache.setdefault(user_id, OrderedDict())
    user_cache[calc_id] = dict(bet)
    while len(user_cache) > CALC_CACHE_MAX_PER_USER:
        user_cache.popitem(last=False)  # evict oldest

    # Point the untracked-reminder at the newest actual BET card from ANY
    # flow (main alert, fair-odds recompute, movements, bare-number override,
    # manual). Skipped bets don't set it — nothing to track there. This lives
    # here so every save_result path stays consistent; a mismatch between the
    # tracked calc_id and this one was causing the false "not tracked" note.
    if not calc.get("blocked"):
        last_calc_id[user_id] = calc_id

    return calc_id


def untracked_reminder(user_id):
    """Subtle ⚠️ note if the PREVIOUS calculated BET (met threshold, not
    skipped) was never tracked before this new alert. Returns '' otherwise.
    Skipped/blocked bets don't count — there's nothing to track there."""
    prev_id = last_calc_id.get(user_id)
    if prev_id is None:
        return ""
    cached = calc_cache.get(user_id, {}).get(prev_id)
    if not cached:
        return ""
    if cached.get("skipped_by_filter") or cached.get("_tracked_idx") is not None:
        return ""
    return "\n\n⚠️ _Previous bet (" + str(cached.get("bet", "last one")) + ") wasn't tracked._"


def settings_text(settings, user_id=None):
    if user_id is not None and settings.get("unit_autoscale", True) and settings.get("unit_size", 0):
        eu = effective_unit(user_id, settings)
        unit_line = ("Unit size: EUR" + str(settings["unit_size"])
                     + " (auto-scales with bank; now ~EUR" + str(round(eu, 1)) + ")\n")
    else:
        unit_line = ("Unit size: EUR" + str(settings["unit_size"])
                     + ("" if settings.get("unit_autoscale", True) else " (fixed)") + "\n")
    return (
        "*Current Settings*\n\n"
        "Bank: EUR" + str(settings["bank"]) + "\n"
        + unit_line
        + "Kelly: " + str(int(settings["kelly"] * 100)) + "%\n"
        "Max units: " + str(settings["max_units"]) + "\n"
        "Min EV: " + str(round(settings["min_ev"] * 100, 1)) + "% (2.0+ odds) / "
        + str(round(min(settings["min_ev"], settings.get("min_ev_low", 0.03)) * 100, 1)) + "% (sub-2.0)\n"
        "Odds warning threshold: " + str(settings.get("max_odds", 3.5))
        + " (EV<" + str(round(settings.get("highodds_min_ev", 0.10) * 100))
        + "% above it = flagged; at " + str(settings.get("highodds_skip_at", 6.0))
        + "+ odds = skipped)\n"
        "EV sanity cap: " + str(int(settings.get("max_ev", 0.20) * 100)) + "%\n"
        "Edge trust (staking): " + str(int(settings.get("edge_shrink", 0.5) * 100)) + "%\n"
        "Auto-bank on drawdown: " + ("ON" if settings.get("auto_bank", True) else "OFF") + "\n"
        "Auto scale-up (ratchet): " + ("ON" if settings.get("auto_scale_up", True) else "OFF")
        + " (+" + str(round(settings.get("ratchet_step", 0.09) * 100)) + "% step, "
        + str(round(settings.get("ratchet_convert", 0.50) * 100)) + "% of gain, "
        + str(int(settings.get("ratchet_sustain", 15))) + "-bet hold (tol "
        + str(round(settings.get("ratchet_tolerance", 0.40) * 100)) + "%), cap "
        + str(settings.get("ratchet_cap", 1.5)) + "x)\n"
        "Pending haircut: " + str(round(settings.get("pending_haircut", 0.50) * 100)) + "%\n"
        "Exposure warning: " + str(int(settings.get("max_exposure", 0.20) * 100)) + "% of bank\n\n"
        "*Commands to update:*\n"
        "`/bank 500` - set bank\n"
        "`/unit 10` - set unit size\n"
        "`/kelly 50` - set kelly % (25/50/75/100)\n"
        "`/maxunits 2` - set max units\n"
        "`/minev 6 3` - min EV % (2.0+ / sub-2.0)\n"
        "`/maxodds 3.5` - odds warning threshold ([HO] tag)\n"
        "`/highodds 10` - EV%% under which 6+ odds bets are skipped\n"
        "`/pinn 5.2` - plug latest Pinnacle odds into last alert\n"
        "`/maxev 20` - EV sanity cap (VERIFY above)\n"
        "`/shrink 50` - % of claimed edge used for staking\n"
        "`/autobank on` - size stakes off live bank in drawdowns\n"
        "`/scaleup on` - safe auto bank growth after sustained wins"
    )


def main_menu_keyboard():
    return ReplyKeyboardMarkup(
        [["📊 Pending", "📋 My Bets"], ["📁 Export", "⚙️ Settings"]],
        resize_keyboard=True
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    await update.message.reply_text(
        "*Stake Calculator*\n"
        "Forward any OddsNotifier alert → instant Kelly stake.\n\n"
        "*Daily flow*\n"
        "• Forward alert → tap *✅ Track*\n"
        "• Wrong price? Just send the new odds (e.g. `4.20`)\n"
        "• Line moved? Tap *📌 Update Pinnacle* / send `/pinn 5.2`\n"
        "• Settle open bets anytime from *📊 Pending*\n\n"
        "Bottom bar: 📊 Pending · 📋 My Bets · 📁 Export · ⚙️ Settings.\n"
        "/summary for stats · /more for commands · /advanced for power tools.\n\n"
        + settings_text(settings, user_id),
        parse_mode="Markdown",
        reply_markup=main_menu_keyboard()
    )


async def cmd_more(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Concise everyday command menu. Power-user config lives in /advanced."""
    await update.message.reply_text(
        "*Commands*\n\n"

        "\U0001f4e8 *Just send me things* (no command)\n"
        "\u2022 Forward an *alert* \u2192 stake + Track button\n"
        "\u2022 Send a bare number (`4.20`) \u2192 recompute at your odds\n"
        "\u2022 Forward *Movements* / *Fair Odds* \u2192 refreshed EV + stake\n"
        "\u2022 `/pinn 5.2` \u2192 plug the latest Pinnacle price into the last alert\n\n"

        "\U0001f4ca *Track & review*\n"
        "\u2022 /pending \u2014 open bets; tap to settle Win/Loss/Void\n"
        "\u2022 /bets \u2014 full history\n"
        "\u2022 /summary \u2014 P&L & ROI (today \u00b7 7d \u00b7 all-time)\n"
        "\u2022 /risk \u2014 drawdown, exposure and losing runs\n"
        "\u2022 /sim \u2014 replay your history under different settings\n"
        "\u2022 /graph \u2014 charts; add a period like `/graph june` or `/graph last30`\n"
        "\u2022 /daily /weekly /monthly \u2014 recap with CLV analysis\n"
        "\u2022 /search [text] \u2014 find bets\n"
        "\u2022 /clv \u2014 add closing odds to settled bets (feeds CLV + Bet-Analytix)\n"
        "\u2022 /evclv \u2014 stated EV vs realized CLV, per bet (paged)\n"
        "\u2022 /add \u2014 log a bet manually (guided steps)\n"
        "\u2022 /calc <fair> <odds> \u2014 quick stake, nothing saved\n\n"

        "\U0001f4b6 *Money*\n"
        "\u2022 /bank [amount] \u2014 set your bankroll\n"
        "\u2022 /unit [amount or %] \u2014 set stake unit (e.g. `/unit 1%`)\n"
        "\u2022 /settings \u2014 view your current setup\n\n"

        "\U0001f4c1 *Import / export*\n"
        "\u2022 Send a Bet-Analytix CSV \u2192 imports past bets (/undoimport to revert)\n"
        "\u2022 /export \u2014 new settled bets as CSV\n\n"

        "\U0001f527 /advanced \u2014 sizing rules, filters, tags, admin\n"
        "\u2753 /why \u2014 the data behind every rule",
        parse_mode="Markdown"
    )


async def cmd_advanced(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Power-user reference: staking parameters, filters, tags, import/export
    detail, and (owner only) admin commands. Kept out of /more so the everyday
    menu stays short."""
    user_id = update.message.from_user.id
    is_owner = user_id == OWNER_ID
    await update.message.reply_text(
        "*Advanced*\n\n"

        "\U0001f39a *Staking parameters*\n"
        "\u2022 /kelly [0\u20131] \u2014 Kelly fraction (default 0.5)\n"
        "\u2022 /shrink [%] \u2014 share of claimed edge used when sizing (default 50)\n"
        "\u2022 /maxunits [N] \u2014 hard cap of units per bet (default 2)\n"
        "\u2022 /maxev [%] \u2014 EV sizing cap; above it passes but sizes at the cap\n"
        "\u2022 /recommend [bankroll] \u2014 suggested unit for a bank\n"
        "\u2022 /blend [s1 o1 s2 o2] \u2014 effective odds of a split bet\n"
        "\u2022 /stake [amount] \u2014 override the last alert's stake\n"
        "\u2022 /add <fair> <odds> <Selection (Match)> [| Sport] \u2014 one-line manual entry\n"
        "\u2022 /calc <fair> <odds> \u2014 stake only, no bet saved, no side effects\n"
        "\u2022 /autoreport \u2014 auto-send daily/weekly/monthly recaps\n\n"

        "\U0001f6e1 *Bank protection (automatic)*\n"
        "\u2022 /autobank on|off \u2014 shrink stakes off live bank in drawdowns\n"
        "\u2022 /scaleup on|off \u2014 safe bank growth after sustained wins\n"
        "\u2022 /unit scale on|off \u2014 let the unit track the bank\n\n"

        "\U0001f50d *Filters & thresholds*\n"
        "\u2022 /minev [%] \u2014 min EV; `/minev 6 3` sets a lower floor for sub-2.0 odds\n"
        "\u2022 /maxodds [3.5] \u2014 soft odds cap; above it passes with an [HO] tag\n"
        "\u2022 /highodds [10] \u2014 EV%% below which 6+ odds bets are skipped\n\n"

        "\U0001f3f7 *Export tags* (for CLV analysis)\n"
        "HO = odds over the cap \u00b7 EV20+ = EV over the sizing cap \u00b7 "
        "BELOW = took under the alert price \u00b7 LOWLIM = limit <200 (monitored) \u00b7 "
        "HI12 = odds \u2265 12 (watched)\n\n"

        "\U0001f4c1 *Import / export detail*\n"
        "\u2022 /import \u2014 how to bring in past bets from a CSV\n"
        "\u2022 /undoimport \u2014 revert the last import\n"
        "\u2022 /clv [N] [odds] \u2014 set a closing price directly, e.g. `/clv 12 1.85`\n"
        "\u2022 /evclv [page] \u2014 paged claim-vs-reality list + survival ratio\n"
        "\u2022 /export [month|all] \u2014 e.g. `/export jul`, `/export all`\n"
        "\u2022 /reexport [N|all] \u2014 recover bets stuck flagged exported with no file delivered\n"
        "\u2022 /exportraw \u2014 full JSON dump (incl. data for CLV matching)\n"
        "\u2022 /reopen [N] \u2014 revert a settled bet to pending\n"
        "\u2022 /result [N] W/L/V \u2014 settle a bet by number, without the /pending buttons\n"
        "\u2022 /track \u2014 track the last alert by text instead of tapping the button\n\n"
        + ("\U0001f464 *Admin*\n"
           "\u2022 /invite [id] \u2014 grant access\n"
           "\u2022 /revoke [id] \u2014 remove access\n\n"
           if is_owner else "")
        + "\u2753 /why \u2014 the reasoning and data behind each rule",
        parse_mode="Markdown"
    )


async def cmd_settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    await update.message.reply_text(settings_text(settings, update.message.from_user.id), parse_mode="Markdown")


async def cmd_bank(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        settings["bank"] = float(context.args[0])
        # Baseline timestamp: settled P&L after this moment counts as "drift"
        # from the configured bank, so the bot can warn when Kelly sizing has
        # gone stale — the exact failure mode of July (fixed bank, shrinking
        # real balance, effectively 3x over-Kelly).
        settings["bank_set_date"] = now_local().strftime("%Y-%m-%d %H:%M")
        # If the unit is pinned to a % of bank, recompute it so the new bank
        # keeps the same unit share automatically.
        pct = settings.get("unit_pct_of_bank")
        if pct:
            settings["unit_size"] = round(settings["bank"] * pct / 100, 2)
        persist_settings()
        _, pending_stake = pending_stake_total(bet_tracker.get(update.message.from_user.id, []))
        msg = "Bank updated to EUR" + str(settings["bank"])
        if pct:
            msg += " · unit set to EUR" + str(settings["unit_size"]) + " (" + str(pct) + "% of bank)"
        if pending_stake:
            msg += "\n(EUR" + str(round(pending_stake, 2)) + " currently pending is not part of this number — set your liquid balance only)"
        await update.message.reply_text(msg)
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/bank 500`", parse_mode="Markdown")


async def cmd_unit(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    args = context.args or []
    # /unit scale on|off — toggle whether the max-stake unit tracks the bank
    if args and args[0].lower() in ("scale", "autoscale", "auto"):
        state = args[1].lower() if len(args) > 1 else ""
        if state in ("on", "off"):
            settings["unit_autoscale"] = (state == "on")
            persist_settings()
        cur = "ON" if settings.get("unit_autoscale", True) else "OFF"
        await update.message.reply_text(
            "Unit auto-scaling is " + cur + ".\n\n"
            "When ON, your max-stake unit (EUR" + str(settings.get("unit_size", 0))
            + ") rises and falls with the sizing bank, holding its share of the "
            "bankroll — so a ratcheted-up bank isn't capped at the old stake ceiling. "
            "It only grows via the same sustained-gain ratchet, and shrinks instantly "
            "in a drawdown. `/unit scale on|off`.",
            parse_mode="Markdown")
        return
    try:
        arg0 = context.args[0]
        # `/unit 1%` pins the unit to a percentage of the bank; it recomputes
        # now and again whenever /bank changes. `/unit 10` sets a fixed euro
        # amount and unpins.
        if arg0.strip().endswith("%"):
            raw = arg0.strip().rstrip("%").replace(",", ".")
            pct = float(raw)
            if pct <= 0:
                raise ValueError
            base = settings.get("bank", 0)
            settings["unit_pct_of_bank"] = pct
            settings["unit_size"] = round(base * pct / 100, 2)
            persist_settings()
            live = effective_bank(update.message.from_user.id, settings)
            extra = ""
            if abs(live - base) > max(1, base * 0.02):
                extra = ("\n\nNote: this is " + str(pct) + "% of your *configured* bank "
                         "(EUR" + str(round(base)) + "), not your live/ratcheted bank "
                         "(EUR" + str(round(live)) + ") — deliberate, so a hot streak "
                         "doesn't inflate your permanent unit. The unit still auto-scales "
                         "up toward the live bank via the ratchet on top of this. If you'd "
                         "rather pin to your real balance, set `/bank " + str(round(live))
                         + "` first, then `/unit " + str(pct) + "%`.")
            await update.message.reply_text(
                "Unit pinned to " + str(pct) + "% of bank → EUR" + str(settings["unit_size"])
                + " now.\nIt recomputes whenever you change /bank, and still auto-scales "
                "with the ratchet in between." + extra,
                parse_mode="Markdown")
            return
        settings["unit_size"] = float(arg0)
        settings["unit_pct_of_bank"] = None      # explicit euro amount unpins
        persist_settings()
        await update.message.reply_text("Unit size updated to EUR" + str(settings["unit_size"]))
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/unit 10`", parse_mode="Markdown")


async def cmd_kelly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        value = float(context.args[0])
        if value not in [25, 50, 75, 100]:
            await update.message.reply_text("Kelly must be 25, 50, 75 or 100")
            return
        settings["kelly"] = value / 100
        persist_settings()
        await update.message.reply_text("Kelly updated to " + str(int(value)) + "%")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/kelly 50`", parse_mode="Markdown")


async def cmd_maxunits(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        settings["max_units"] = float(context.args[0])
        persist_settings()
        await update.message.reply_text("Max units updated to " + str(settings["max_units"]) + "u")
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/maxunits 2`", parse_mode="Markdown")


async def cmd_minev(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        settings["min_ev"] = float(context.args[0]) / 100
        if len(context.args) > 1:
            settings["min_ev_low"] = float(context.args[1]) / 100
        persist_settings()
        low = settings.get("min_ev_low", 0.05)
        await update.message.reply_text(
            "Min EV updated: " + str(context.args[0]) + "% (odds 2.0+), " +
            str(round(min(settings['min_ev'], low) * 100, 1)) + "% (odds under 2.0)\n"
            "Set both with e.g. `/minev 8 5`",
            parse_mode="Markdown"
        )
    except (IndexError, ValueError):
        await update.message.reply_text(
            "Usage: `/minev 8` or `/minev 8 5` (second number = sub-2.0 odds threshold)",
            parse_mode="Markdown"
        )


async def cmd_maxodds(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        value = float(context.args[0].replace(",", "."))
        if value <= 1:
            raise ValueError
        settings["max_odds"] = value
        persist_settings()
        await update.message.reply_text(
            "Odds evaluation threshold set to " + str(value) + ". Bets above it still PASS "
            "— they get a warning and an [HO] tag in exports so their CLV can be judged "
            "separately. Only the EV threshold (/minev) skips bets now."
        )
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/maxodds 3.5`", parse_mode="Markdown")


async def cmd_highodds(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """`/highodds 10` -> high-odds EV threshold. Above /maxodds a bet is
    flagged + [HO] tagged; at/above the skip level (default 6.0) a bet whose
    EV is AT OR ABOVE the threshold is SKIPPED (direction reversed Aug 2026 on
    n=169 — see DEFAULT_SETTINGS). `/highodds 10 6` also sets the skip level.
    `/highodds off` disables the extreme-odds skip entirely."""
    settings = get_settings(update.message.from_user.id)
    args = context.args or []
    try:
        if args and args[0].lower() == "off":
            settings["highodds_skip_at"] = 999.0
            persist_settings()
            await update.message.reply_text(
                "Extreme-odds skip disabled — high odds with low EV pass with a warning only.")
            return
        ev = float(args[0].replace(",", "."))
        if ev <= 0:
            raise ValueError
        settings["highodds_min_ev"] = ev / 100
        if len(args) > 1:
            settings["highodds_skip_at"] = float(args[1].replace(",", "."))
        persist_settings()
        skip_at = settings.get("highodds_skip_at", 6.0)
        mode = settings.get("highodds_mode", "below")
        if mode == "above":
            body = ("\u2022 Odds " + str(skip_at) + "+ with EV *at or above* " + str(ev)
                    + "%: *SKIP* (non-default direction — not evidence-backed).")
        else:
            body = ("\u2022 Odds " + str(settings.get("max_odds", 3.5)) + "-" + str(skip_at)
                    + ": pass with warning + [HO] tag.\n"
                    "\u2022 Odds " + str(skip_at) + "+ with EV *under* " + str(ev)
                    + "%: *SKIP*.\n"
                    "\u2022 Note: 6+ odds overall is 19 wins vs 20.0 expected (n=169) \u2014 "
                    "no EV sub-split within it currently survives a significance test.")
        await update.message.reply_text(
            "High-odds EV threshold: " + str(ev) + "%.\n" + body,
            parse_mode="Markdown")
    except (IndexError, ValueError):
        await update.message.reply_text(
            "Usage: `/highodds 10` or `/highodds 10 6` (EV floor %, skip-at odds) or `/highodds off`",
            parse_mode="Markdown")


async def cmd_pinn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Plug the latest RAW Pinnacle odds into the last alert manually.

    `/pinn 5.2`             -> your selection's price only; fair odds are
                               rebuilt with the entry devig factor
                               (fair_entry / pinnacle_entry — the vig
                               structure barely moves between snapshots).
    `/pinn 1.33 5.28 5.12`  -> the full line; fresh power devig, most exact.

    Recalculates EV and stake, updates the cached bet (so Track and /stake
    use the new numbers) and replies with a fresh card + Track button."""
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    ctx = last_parsed.get(user_id)
    if not ctx or not ctx.get("my_odds") or not ctx.get("fair_odds"):
        await update.message.reply_text("No recent alert to update — forward the alert first.")
        return
    if ctx.get("manual"):
        # A manual /add carries a fair price directly; there are no raw
        # Pinnacle lines or payout to re-devig, so /pinn would produce a
        # meaningless verdict. Send a bare number instead to re-price it.
        await update.message.reply_text(
            "That was a manual entry (/add), so there are no Pinnacle lines to re-devig.\n"
            "Send a bare number (e.g. `4.20`) to recalculate at different odds, "
            "or run /add again with a new fair price.",
            parse_mode="Markdown")
        return
    if not is_configured(settings):
        await update.message.reply_text("Set /bank and /unit first.")
        return
    try:
        vals = [float(a.replace(",", ".")) for a in (context.args or [])]
        if not vals or any(v <= 1.0 for v in vals):
            raise ValueError
    except ValueError:
        await update.message.reply_text(
            "Usage: `/pinn 5.2` (your selection) or `/pinn 1.33 5.28 5.12` (full line)",
            parse_mode="Markdown")
        return

    pos = ctx.get("market_position_hint")
    pinn = ctx.get("pinnacle_parts") or []
    fair_entry = ctx["fair_odds"]

    if len(vals) > 1:
        # full line -> fresh power devig
        if pos is None or pos >= len(vals):
            await update.message.reply_text(
                "I don't know which of those " + str(len(vals)) + " prices is your selection — "
                "send just that one price instead: `/pinn 5.2`", parse_mode="Markdown")
            return
        devigged = power_devig(vals)
        if not devigged:
            await update.message.reply_text("Couldn't devig that line — check the numbers.")
            return
        fair_now = round(1.0 / devigged[pos], 3)
        new_pinn_sel = vals[pos]
        method = "power devig of the line you sent"
        new_parts = vals
    else:
        # single price -> reuse entry devig factor
        pinn_entry = pinn[pos] if (pos is not None and pos < len(pinn)) else None
        if pinn_entry and fair_entry > pinn_entry:
            factor = fair_entry / pinn_entry
            method = "entry devig factor " + str(round(factor, 3))
        else:
            factor = 1.0
            method = "no entry Pinnacle stored — raw price used (strict)"
        fair_now = round(vals[0] * factor, 3)
        new_pinn_sel = vals[0]
        new_parts = list(pinn)
        if pos is not None and pos < len(new_parts):
            new_parts[pos] = vals[0]

    updated = dict(ctx)
    updated["fair_odds"] = fair_now
    updated["pinnacle_parts"] = new_parts
    updated["conservative_fair"] = None  # fresh input supersedes the alert devig
    last_parsed[user_id] = updated

    calc = calculate_ev(fair_now, updated["my_odds"], settings,
                        bank=effective_bank(user_id, settings))
    response = format_response(updated, calc, settings,
                               note="\\U0001f4cc Pinnacle updated manually: " + str(new_pinn_sel)
                                    + " (" + method + ")")
    notes_msg = build_notes(user_id, settings, updated, calc)
    calc_id = save_result(user_id, updated, calc)
    await update.message.reply_text(response, parse_mode="Markdown",
                                    reply_markup=track_keyboard(calc_id))
    if notes_msg.strip():
        await update.message.reply_text(notes_msg, parse_mode="Markdown")


async def cmd_maxev(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        value = float(context.args[0].replace(",", "."))
        if value <= 0:
            raise ValueError
        settings["max_ev"] = value / 100
        persist_settings()
        await update.message.reply_text(
            "EV sizing cap set to " + str(value) + "%. Bets claiming more still PASS "
            "(tagged [EV" + str(int(value)) + "+] in exports for CLV evaluation), but the "
            "stake is computed as if EV were exactly " + str(value) + "% — in your July "
            "data, claims above the cap realized LESS CLV than the band below it."
        )
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/maxev 20`", parse_mode="Markdown")


async def cmd_shrink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    try:
        value = float(context.args[0].replace(",", "."))
        if not 0 < value <= 100:
            raise ValueError
        settings["edge_shrink"] = value / 100
        persist_settings()
        await update.message.reply_text(
            "Edge trust set to " + str(value) + "% — stakes are sized on that fraction of the "
            "claimed edge (verdicts unchanged).\n"
            "Why it exists: across 218 settled bets you won 68 vs 83 expected even at "
            "Pinnacle-fair probabilities, so the claimed EV overstates the real one. "
            "100% = trust alerts fully (old behaviour)."
        )
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/shrink 50` (percent of claimed edge used for staking)", parse_mode="Markdown")


async def cmd_autobank(update: Update, context: ContextTypes.DEFAULT_TYPE):
    settings = get_settings(update.message.from_user.id)
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "off"):
        settings["auto_bank"] = (arg == "on")
        persist_settings()
    state = "ON" if settings.get("auto_bank", True) else "OFF"
    await update.message.reply_text(
        "Auto-bank is " + state + ". (`/autobank on|off`)\n\n"
        "When ON, stakes size off your live bank whenever it's LOWER than the configured "
        "bank — a drawdown shrinks every stake automatically instead of Kelly digging the "
        "hole faster. Upward growth is handled separately and safely by /scaleup.",
        parse_mode="Markdown"
    )


async def cmd_scaleup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Toggle/tune the safe upward bank ratchet.
    /scaleup on|off  · /scaleup 9 15 50 1.5 40  (step% , sustain bets , convert% , cap x , tolerance%)"""
    settings = get_settings(update.message.from_user.id)
    args = context.args or []
    if args and args[0].lower() in ("on", "off"):
        settings["auto_scale_up"] = (args[0].lower() == "on")
        persist_settings()
    elif len(args) >= 1:
        try:
            settings["ratchet_step"] = float(args[0].replace(",", ".")) / 100
            if len(args) >= 2:
                settings["ratchet_sustain"] = max(1, int(args[1]))
            if len(args) >= 3:
                settings["ratchet_convert"] = float(args[2].replace(",", ".")) / 100
            if len(args) >= 4:
                settings["ratchet_cap"] = max(1.0, float(args[3].replace(",", ".")))
            if len(args) >= 5:
                settings["ratchet_tolerance"] = min(1.0, max(0.0, float(args[4].replace(",", ".")) / 100))
            settings["auto_scale_up"] = True
            persist_settings()
        except (ValueError, IndexError):
            await update.message.reply_text(
                "Usage: `/scaleup on|off` or `/scaleup 9 15 50 1.5 40` "
                "(step %, sustain bets, convert %, cap ×, tolerance %)", parse_mode="Markdown")
            return
    state = "ON" if settings.get("auto_scale_up", True) else "OFF"
    await update.message.reply_text(
        "Safe auto scale-up is " + state + ".\n\n"
        "When ON, your bank grows on its own only when a winning run is *real, not variance*:\n"
        "• profit must reach +" + str(round(settings.get("ratchet_step", 0.09) * 100))
        + "% of your bank, and\n"
        "• hold for " + str(int(settings.get("ratchet_sustain", 15)))
        + " settled bets since first crossing that line — tolerating up to "
        + str(round(settings.get("ratchet_tolerance", 0.40) * 100))
        + "% given back from its peak along the way (a full round-trip to zero "
          "still resets the clock), and then\n"
        "• only " + str(round(settings.get("ratchet_convert", 0.50) * 100))
        + "% of the gain is added to the bank, and\n"
        "• the stake multiplier never exceeds " + str(settings.get("ratchet_cap", 1.5))
        + "x, no matter how large the gain.\n\n"
        "Drawdowns still shrink the bank instantly and fully. A manual `/bank` always "
        "overrides — and resets this whole tracking window, so gains since then have to "
        "rebuild from scratch. Tune with `/scaleup 9 15 50 1.5 40` "
        "(step %, sustain bets, convert %, cap x, tolerance %).",
        parse_mode="Markdown"
    )


info_notes_cache = {}     # user_id -> {calc_id: info_text}


def track_keyboard(calc_id, has_info=False, combine_idx=None, new_stake=None):
    # Track (primary) + Pinnacle shortcut + optional Details button. When this
    # alert is an exact duplicate of a pending bet, also offer to combine the
    # stakes or overwrite the pending bet's stake with the new suggestion.
    rows = [[InlineKeyboardButton("✅ Track this bet", callback_data="track_" + str(calc_id))]]
    if combine_idx is not None:
        cs = ("_" + str(round(new_stake, 2))) if new_stake else "_0"
        rows.append([
            InlineKeyboardButton("➕ Add to pending #" + str(combine_idx + 1),
                                 callback_data="comb_" + str(combine_idx) + cs),
            InlineKeyboardButton("♻️ Replace stake",
                                 callback_data="repl_" + str(combine_idx) + cs),
        ])
    row2 = [InlineKeyboardButton("📌 Update Pinnacle", callback_data="hint_pinn")]
    if has_info:
        row2.append(InlineKeyboardButton("ℹ️ Details", callback_data="info_" + str(calc_id)))
    rows.append(row2)
    return InlineKeyboardMarkup(rows)


async def on_combine_stake(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """➕ combine (add the new bet's stake onto the pending bet) or ♻️ replace
    (overwrite the pending bet's stake). Reads the CURRENT stake/odds of the
    new alert from last_result, so any override you typed after the alert
    (a bare number or /stake) is respected — the value frozen in the button is
    only a fallback. When combining, the pending bet's recorded price becomes
    the stake-weighted average of the two."""
    query = update.callback_query
    user_id = query.from_user.id
    parts = query.data.split("_")
    action = parts[0]                       # 'comb' or 'repl'
    idx = int(parts[1])
    fallback_stake = float(parts[2]) if len(parts) > 2 else 0

    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets) or bets[idx].get("result", "Pending") != "Pending":
        await query.answer("That bet is no longer pending.")
        return
    b = bets[idx]
    old_stake = b.get("stake", 0) or 0

    # Prefer the live values — last_result reflects the newest calc AND any
    # stake override the user typed after the alert appeared.
    lr = last_result.get(user_id) or {}
    lp = last_parsed.get(user_id) or {}
    new_stake = lr.get("stake", fallback_stake)
    if new_stake in (None, ""):
        new_stake = fallback_stake
    new_odds = lr.get("my_odds") or lp.get("my_odds") or b.get("my_odds")

    if action == "repl":
        b["stake"] = round(float(new_stake), 2)
        if new_odds:
            b["my_odds"] = new_odds
        b["manual_stake"] = True
        persist_tracker()
        await query.answer("Stake replaced.")
        await query.edit_message_text(
            "♻️ Updated *#" + str(idx + 1) + " " + b.get("bet", "") + "* — stake now EUR"
            + str(b["stake"]) + " @ " + str(b.get("my_odds", "")) + ".", parse_mode="Markdown")
        return

    new_stake = float(new_stake)
    total = old_stake + new_stake
    if total > 0 and new_odds and b.get("my_odds"):
        b["my_odds"] = round((old_stake * b["my_odds"] + new_stake * new_odds) / total, 3)
    b["stake"] = round(total, 2)
    b["manual_stake"] = True
    persist_tracker()
    await query.answer("Stakes combined.")
    await query.edit_message_text(
        "➕ Combined into *#" + str(idx + 1) + " " + b.get("bet", "") + "* — EUR"
        + str(round(old_stake, 2)) + " + EUR" + str(round(new_stake, 2)) + " = *EUR"
        + str(b["stake"]) + "* at blended odds " + str(b.get("my_odds", "")) + ".\n"
        "_Weighted-average price of the two stakes._", parse_mode="Markdown")


async def on_info_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reveal the hidden situational notes for this alert."""
    query = update.callback_query
    user_id = query.from_user.id
    calc_id = query.data.split("_")[1]
    text = info_notes_cache.get(user_id, {}).get(calc_id, "")
    if not text:
        await query.answer("No extra details for this bet.")
        return
    await query.answer()
    await query.message.reply_text(text, parse_mode="Markdown")


async def on_track_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    calc_id_str = query.data.split("_", 1)[1]
    try:
        calc_id = int(calc_id_str)
    except ValueError:
        calc_id = None

    bet = None
    if calc_id is not None:
        cached = calc_cache.get(user_id, {}).get(calc_id)
        if cached is not None:
            bet = dict(cached)   # work on a copy so the cache stays clean

    if bet is None:
        try:
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                    "⚠️ Expired — recalculate to track", callback_data="noop"
                )]])
            )
        except Exception:
            pass
        return

    # ── Double-tap guard ──────────────────────────────────────────────────
    # Telegram sends a callback for EVERY tap, and a quick second tap arrives
    # before the button has been redrawn as "Tracked" — so the append below
    # used to run twice, creating a duplicate tracked bet. The cache entry is
    # now marked as consumed BEFORE appending; any later tap on the same
    # button just repaints it with the original bet number and exits.
    if cached.get("_tracked_idx") is not None:
        try:
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                    "✅ Tracked (#" + str(cached["_tracked_idx"]) + ")", callback_data="noop"
                )]])
            )
        except Exception:
            pass
        return

    # /stake and odds overrides update last_result but not calc_cache (they're
    # separate dicts). If last_result refers to this same bet, merge any changes
    # the user made after the original calculation — otherwise the button always
    # tracks the original stake even when /stake was used first.
    lr = last_result.get(user_id)
    if (lr and
        lr.get("bet") == bet.get("bet") and
        lr.get("match", "") == bet.get("match", "")):
        for field in ("stake", "my_odds", "alerted_odds", "ev_pct",
                      "value_pct", "soft_prob", "edge", "manual_stake"):
            if field in lr:
                bet[field] = lr[field]

    # Reserve the slot and mark consumed before the append + network calls,
    # so even overlapping handlers can't both get past the guard above.
    count = len(bet_tracker.setdefault(user_id, [])) + 1
    cached["_tracked_idx"] = count
    bet_tracker[user_id].append(dict(bet))
    persist_tracker()

    # Swap in a simple confirmation. Settling happens later via 📊 Pending,
    # so no settle buttons are forced here.
    try:
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tracked (#" + str(count) + ")", callback_data="noop")]]))
    except Exception:
        pass


async def on_noop_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()


async def on_hint_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """The Pinnacle shortcut can't prefill Telegram's input box, so it
    answers with a toast telling the user what to type."""
    await update.callback_query.answer(
        "Send /pinn then the raw Pinnacle price, e.g. /pinn 5.2 "
        "(or the full line /pinn 1.33 5.28 5.12)", show_alert=True)


def sync_last_tracked(user_id):
    """If a recently-tracked pending bet matches the current last_result,
    propagate odds/stake/EV edits into it — so adjusting after tapping
    Track doesn't leave the stored bet stale.

    Searches backward through recent pending bets rather than blindly
    checking [-1]: if anything was tracked between the original alert and
    the /stake command, [-1] points to the wrong bet and the sync silently
    fails. Searching by (bet + match + recency) is robust to that."""
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        return False
    if user_id not in last_result:
        return False

    current = last_result[user_id]
    bets = bet_tracker[user_id]
    now = now_local()
    cur_bet   = current.get("bet", "")
    cur_match = current.get("match", "")

    # Scan the last 30 entries (enough headroom without being expensive)
    for i in range(len(bets) - 1, max(-1, len(bets) - 31), -1):
        b = bets[i]
        if b.get("result", "Pending") != "Pending":
            continue
        if b.get("bet", "") != cur_bet:
            continue
        if b.get("match", "") != cur_match:
            continue
        try:
            ts = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
            if (now - ts).total_seconds() > 1800:   # 30-minute window
                continue
        except ValueError:
            continue
        b.update(current)
        persist_tracker()
        return True

    return False


async def cmd_stake(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    try:
        new_stake = float(context.args[0].replace(",", "."))
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: `/stake 35`\n(sets the stake on your last calculated bet — independent of odds)", parse_mode="Markdown")
        return
    if user_id not in last_result:
        await update.message.reply_text("No recent bet to adjust. Forward an alert first.")
        return

    bet = last_result[user_id]
    old_stake = bet["stake"]
    bet["stake"] = round(new_stake, 2)
    bet["manual_stake"] = True
    synced = sync_last_tracked(user_id)

    await update.message.reply_text(
        "Stake manually set: EUR" + str(old_stake) + " -> EUR" + str(bet["stake"]) + "\n"
        + bet["bet"] + " @ " + str(bet["my_odds"]) + " | EV: " + str(round(bet["ev_pct"], 2)) + "%\n\n"
        + ("Synced to your already-tracked bet." if synced else "Tap \"Track this bet\" above (or /track) to log it.")
    )


async def cmd_blend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) < 4 or len(args) % 2 != 0:
        await update.message.reply_text(
            "Usage: `/blend stake1 odds1 stake2 odds2 [stake3 odds3 ...]`\n"
            "Example: `/blend 20 2.30 15 2.15` — €20 on one bookmaker at 2.30, €15 on another at 2.15.",
            parse_mode="Markdown"
        )
        return

    try:
        nums = [float(a.replace(",", ".")) for a in args]
    except ValueError:
        await update.message.reply_text("All values need to be numbers, e.g. `/blend 20 2.30 15 2.15`", parse_mode="Markdown")
        return

    legs = list(zip(nums[0::2], nums[1::2]))
    if any(s <= 0 or o <= 1 for s, o in legs):
        await update.message.reply_text("Stakes must be positive and odds must be greater than 1.")
        return

    total_stake = sum(s for s, o in legs)
    total_return = sum(s * o for s, o in legs)
    effective_odds = total_return / total_stake

    lines = ["*Blended Odds*\n"]
    for i, (s, o) in enumerate(legs, 1):
        lines.append("Leg " + str(i) + ": EUR" + str(s) + " @ " + str(o) + " -> EUR" + str(round(s * o, 2)) + " if it wins")
    lines.append("")
    lines.append("Total stake: EUR" + str(round(total_stake, 2)))
    lines.append("Total return if won: EUR" + str(round(total_return, 2)))
    lines.append("*Effective odds: " + str(round(effective_odds, 3)) + "*")
    lines.append("")
    lines.append(
        "To log this as one combined bet: send `" + str(round(effective_odds, 3)) +
        "` to override the odds on your last calculation, then `/stake " + str(round(total_stake, 2)) + "`."
    )
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_recommend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    if not is_configured(settings):
        await update.message.reply_text(
            "Set an initial `/bank` and `/unit` first — this command fine-tunes your existing ratio, "
            "it can't invent one from scratch.",
            parse_mode="Markdown"
        )
        return
    try:
        current_bankroll = float(context.args[0].replace(",", "."))
    except (IndexError, ValueError):
        await update.message.reply_text(
            "Usage: `/recommend 2000` — your current real bankroll.\n"
            "Optionally: `/recommend 2000 50` to use a 50-bet trailing window instead of the default 100.",
            parse_mode="Markdown"
        )
        return
    if current_bankroll <= 0:
        await update.message.reply_text("Bankroll needs to be a positive number.")
        return

    trailing_n = 100
    if len(context.args) > 1:
        try:
            trailing_n = max(1, int(context.args[1]))
        except ValueError:
            pass

    ratio = (settings["unit_size"] / settings["bank"]) if settings["bank"] else 0

    bets = bet_tracker.get(user_id, [])
    settled = [b for b in bets if b.get("result") in ("Win", "Loss", "Void", "Cashout")]

    def parse_dt(b):
        try:
            return datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            return datetime.min

    settled.sort(key=parse_dt)
    recent = settled[-trailing_n:]
    n_used = len(recent)
    recent_pnl = sum((b.get("pnl", 0) or 0) for b in recent)

    full_unit = round(current_bankroll * ratio, 2)
    full_cap = round(full_unit * settings["max_units"], 2)

    lines = [
        "*📐 Unit Size Recommendation*\n",
        "Current ratio: EUR" + str(settings["unit_size"]) + " unit on EUR" + str(settings["bank"]) + " bank ("
        + str(round(ratio * 100, 2)) + "%)",
        "Stated current bankroll: EUR" + str(round(current_bankroll, 2)) + "\n",
        "*Full scale-up* (uses your whole current bankroll)",
        "Bank EUR" + str(round(current_bankroll, 2)) + " -> Unit EUR" + str(full_unit) +
        " | Cap (" + str(settings["max_units"]) + "u): EUR" + str(full_cap),
    ]

    if n_used >= 20:
        trailing_bankroll = max(current_bankroll - recent_pnl, current_bankroll * 0.1)
        cons_unit = round(trailing_bankroll * ratio, 2)
        cons_cap = round(cons_unit * settings["max_units"], 2)
        sign = "+" if recent_pnl >= 0 else ""
        lines += [
            "",
            "*Conservative* (backs out your last " + str(n_used) + " settled bets' net P&L first)",
            "Last " + str(n_used) + " bets: " + sign + "EUR" + str(round(recent_pnl, 2)) + " net",
            "Estimated bankroll before that run: EUR" + str(round(trailing_bankroll, 2)),
            "Bank EUR" + str(round(trailing_bankroll, 2)) + " -> Unit EUR" + str(cons_unit) +
            " | Cap (" + str(settings["max_units"]) + "u): EUR" + str(cons_cap),
            "",
            "The conservative figure backs out recent variance before sizing up — if most of your "
            "recent gain came from a small run of lucky results, scaling off the full bankroll risks "
            "betting bigger right as that variance reverts. Lean conservative unless you're confident "
            "the gain reflects a settled, durable edge.",
            "",
            "To apply: `/bank " + str(round(trailing_bankroll, 2)) + "` then `/unit " + str(cons_unit) + "`",
        ]
    else:
        lines += [
            "",
            "Not enough settled history yet (" + str(n_used) + " bets) for a reliable conservative estimate "
            "— that needs at least 20. Showing the full scale-up only; treat it as an upper bound, not a "
            "confirmed safe level.",
            "",
            "To apply: `/bank " + str(round(current_bankroll, 2)) + "` then `/unit " + str(full_unit) + "`",
        ]

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_track(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in last_result:
        await update.message.reply_text("No recent bet to track. Forward an alert first.")
        return
    bet = last_result[user_id]
    bet_tracker.setdefault(user_id, []).append(dict(bet))
    persist_tracker()
    count = len(bet_tracker[user_id])
    await update.message.reply_text(
        "Bet #" + str(count) + " tracked!\n\n"
        + bet["bet"] + " @ " + str(bet["my_odds"]) + "\n"
        "Fair: " + str(bet["fair_odds"]) + " | EV: " + str(round(bet["ev_pct"], 2)) + "%\n"
        "Stake: EUR" + str(bet["stake"]) + "\n"
        + bet["datetime"]
    )


PENDING_PAGE_SIZE = 20

def find_opponent(bet_text, match):
    """If the selection already names one of the two teams in the fixture
    (e.g. 'LeKi' when the match is 'LeKi vs Honka'), returns the other
    team so it can be shown as '(vs Honka)' instead of repeating 'LeKi'
    pointlessly or showing nothing at all. Returns None for generic
    selections like 'Draw', 'Over 4.5', or 'ACE' that don't name either
    team — those need the full fixture instead, not just an opponent."""
    if not match or " vs " not in match.lower():
        return None
    parts = re.split(r'\s+vs\s+', match, flags=re.IGNORECASE)
    if len(parts) != 2:
        return None
    bet_norm = bet_text.strip().lower()
    if not bet_norm:
        return None
    bet_tokens = set(bet_norm.split())
    for i, team in enumerate(parts):
        team_norm = team.strip().lower()
        if not team_norm:
            continue
        if bet_norm in team_norm or team_norm in bet_norm or (bet_tokens & set(team_norm.split())):
            return parts[1 - i].strip()  # the *other* team, original casing
    return None


def bet_label(b, idx=None, max_len=42, show_match=True):
    """Builds a readable label for a bet. Generic selections like 'Draw',
    'Over 4.5', or 'ACE' carry no context on their own, so the fixture
    gets appended whenever we have it. In compact mode (show_match=False,
    used by /bets), a selection that already names a team shows just the
    opponent — 'LeKi @ 12.0 (vs Honka)' — instead of the full fixture or
    nothing at all; a generic selection still gets the full fixture
    since there'd be nothing to show otherwise."""
    emoji = SPORT_EMOJI_BY_NAME.get(b.get("sport", "Other"), "🎲")
    prefix = emoji + " "
    if idx is not None:
        prefix += "#" + str(idx + 1) + " "

    bet_text = b.get("bet", "")
    raw_match = b.get("match", "")
    if show_match:
        match = raw_match
    else:
        opponent = find_opponent(bet_text, raw_match)
        match = ("vs " + opponent) if opponent else raw_match
    core = bet_text + " @ " + str(b.get("my_odds", ""))

    if match:
        full = core + " (" + match + ")"
        if len(prefix + full) <= max_len:
            return prefix + full
        # too long — trim the match first, keep bet name + odds intact
        room = max_len - len(prefix + core + " ()")
        if room > 6:
            return prefix + core + " (" + match[:room] + ")"
        return prefix + core
    return prefix + core


OVERDUE_AFTER_MIN = 120      # a match is assumed finished this long after kickoff


def parse_kickoff(ko):
    """Parse a kickoff string into a datetime, tolerating the many shapes an
    alert can carry. Returns None only when nothing usable is found.
    Handles: DD.MM.YYYY / YYYY-MM-DD / DD/MM/YYYY dates, optional seconds,
    an ISO 'T' separator, surrounding whitespace, and a bare time (HH:MM),
    which is assumed to be today (or yesterday if that time is still in the
    future, since a kickoff can't be ahead of now for an overdue check)."""
    if not ko:
        return None
    s = str(ko).strip().replace("T", " ")
    # collapse double spaces
    s = " ".join(s.split())
    date_fmts = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M",
                 "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                 "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
                 "%d.%m.%y %H:%M", "%d/%m/%y %H:%M",
                 "%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y")
    for fmt in date_fmts:
        try:
            dt = datetime.strptime(s, fmt)
            return dt
        except ValueError:
            continue
    # bare time "HH:MM" (optionally with seconds) -> assume today
    try:
        parts = s.split(":")
        if len(parts) in (2, 3) and all(p.isdigit() for p in parts):
            now = now_local()
            dt = now.replace(hour=int(parts[0]), minute=int(parts[1]),
                             second=int(parts[2]) if len(parts) == 3 else 0,
                             microsecond=0)
            # If that time is in the future today it hasn't happened yet, so
            # leave it in the future (the overdue check will correctly treat it
            # as not-yet-elapsed). Only roll back to yesterday when it's within
            # a few minutes ahead — i.e. a clock/rounding edge, not a genuine
            # upcoming kickoff.
            if dt > now + timedelta(minutes=5):
                pass  # genuine future kickoff today
            return dt
    except (ValueError, IndexError):
        pass
    return None


def mins_since_kickoff(b):
    """Minutes elapsed since the bet's listed kickoff. None only when the
    kickoff can't be parsed at all."""
    dt = parse_kickoff(b.get("kickoff"))
    if dt is None:
        return None
    return round((now_local() - dt).total_seconds() / 60)


def _tracked_dt(b):
    """When the bet was tracked (its own datetime), for use as a fallback
    staleness signal when the kickoff can't be read."""
    for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(b.get("datetime", ""), fmt)
        except ValueError:
            continue
    return None


def is_overdue(b, after_min=None):
    """A pending bet whose match should already have finished. Primary signal
    is time since kickoff. If the kickoff is unreadable, fall back to time
    since the bet was tracked, so a stale pending bet is never invisible just
    because its kickoff string had an odd format."""
    if b.get("result", "Pending") != "Pending":
        return False
    thresh = after_min if after_min is not None else OVERDUE_AFTER_MIN
    m = mins_since_kickoff(b)
    if m is not None:
        return m >= thresh
    # kickoff unreadable — use tracking time with a longer grace window, since
    # tracking usually happens well before kickoff
    td = _tracked_dt(b)
    if td is None:
        return False
    tracked_ago = (now_local() - td).total_seconds() / 60
    return tracked_ago >= thresh + 360      # +6h cushion vs kickoff-based


def overdue_pending(user_id, after_min=None):
    """[(idx, bet, mins_since_ko_or_tracked)] for pending bets past their
    expected end, most-elapsed first — the most likely forgotten come first.
    Falls back to minutes-since-tracked when the kickoff can't be parsed."""
    out = []
    for i, b in enumerate(bet_tracker.get(user_id, [])):
        if is_overdue(b, after_min):
            m = mins_since_kickoff(b)
            if m is None:
                td = _tracked_dt(b)
                m = round((now_local() - td).total_seconds() / 60) if td else 0
            out.append((i, b, m))
    out.sort(key=lambda r: -(r[2] or 0))
    return out


def _ago(mins):
    if mins is None:
        return ""
    if mins < 90:
        return str(int(mins)) + "m ago"
    if mins < 60 * 36:
        return str(round(mins / 60)) + "h ago"
    return str(round(mins / 1440)) + "d ago"


RESULT_EMOJI = {"Win": "\u2705", "Loss": "\u274c", "Void": "\u26aa", "Cashout": "\U0001f4b0"}


def needs_clv(b):
    """Settled bets with no closing odds recorded yet, that haven't gone to
    Bet-Analytix yet. Once a bet is exported the closing price is entered on
    the Bet-Analytix side instead, so it drops off this list. Void is also
    excluded — nothing was at risk, so CLV is meaningless there."""
    return (b.get("result") in ("Win", "Loss", "Cashout")
            and not b.get("closing_odds")
            and not b.get("exported"))


def build_clv_keyboard(user_id, page=0):
    """Same shape as the pending menu, but listing settled bets that are
    still missing a closing price. Each row shows the result emoji plus the
    full fixture, so a generic 'Draw' is still identifiable."""
    bets = bet_tracker.get(user_id, [])
    missing = [i for i, b in enumerate(bets) if needs_clv(b)]
    if not missing:
        return None, 0, 0, 0
    missing = list(reversed(missing))          # most recent first
    total = len(missing)
    total_pages = max(1, -(-total // PENDING_PAGE_SIZE))
    page = max(0, min(page, total_pages - 1))
    shown = missing[page * PENDING_PAGE_SIZE:page * PENDING_PAGE_SIZE + PENDING_PAGE_SIZE]

    rows = []
    for idx in shown:
        b = bets[idx]
        # generous max_len: identifying the exact fixture is the whole point
        # here, so the match name must not be trimmed mid-name
        label = RESULT_EMOJI.get(b.get("result"), "") + " " + bet_label(b, idx=idx, max_len=90)
        rows.append([InlineKeyboardButton(label, callback_data="clvbet_" + str(idx) + "_" + str(page))])

    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("« Prev", callback_data="clvpage_" + str(page - 1)))
        nav.append(InlineKeyboardButton("Page " + str(page + 1) + "/" + str(total_pages), callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next »", callback_data="clvpage_" + str(page + 1)))
        rows.append(nav)
    return InlineKeyboardMarkup(rows), total, page, total_pages


def build_pending_keyboard(user_id, page=0, only_overdue=False):
    bets = bet_tracker.get(user_id, [])
    pending = [i for i, b in enumerate(bets) if b.get("result", "Pending") == "Pending"]
    n_overdue = sum(1 for i in pending if is_overdue(bets[i]))
    if only_overdue:
        # oldest kickoff first: the most-likely-forgotten bets at the top
        pending = [i for i, _, _ in overdue_pending(user_id)]
        if not pending:
            return None, 0, 0, 0, n_overdue
        pending_recent_first = pending
    else:
        if not pending:
            return None, 0, 0, 0, 0
        pending_recent_first = list(reversed(pending))  # most recently tracked first
    total = len(pending_recent_first)
    total_pages = max(1, -(-total // PENDING_PAGE_SIZE))  # ceil division
    page = max(0, min(page, total_pages - 1))

    start = page * PENDING_PAGE_SIZE
    shown = pending_recent_first[start:start + PENDING_PAGE_SIZE]

    rows = []
    for idx in shown:
        label = bet_label(bets[idx], idx=idx)
        m = mins_since_kickoff(bets[idx])
        if is_overdue(bets[idx]):
            label = "\u23f0 " + label + "  · KO " + _ago(m)
        rows.append([InlineKeyboardButton(label, callback_data="selbet_" + str(idx) + "_" + str(page))])

    prefix = "overpage_" if only_overdue else "pendpage_"
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("« Prev", callback_data=prefix + str(page - 1)))
        nav.append(InlineKeyboardButton("Page " + str(page + 1) + "/" + str(total_pages), callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next »", callback_data=prefix + str(page + 1)))
        rows.append(nav)

    # toggle between all pending and the overdue subset
    if only_overdue:
        rows.append([InlineKeyboardButton("\u21a9\ufe0f All pending", callback_data="pendpage_0")])
    elif n_overdue:
        rows.append([InlineKeyboardButton("\u23f0 Overdue (" + str(n_overdue) + ") — should be settled",
                                          callback_data="overpage_0")])

    return InlineKeyboardMarkup(rows), total, page, total_pages, n_overdue


def summarize(bets, since=None):
    """Settled-only stats, matching the convention used throughout this
    whole analysis: Void is excluded entirely since the stake was returned
    and nothing was actually at risk. Cashout has real money moved (it
    counts toward stake/profit/ROI) but isn't a clean win or loss, so it's
    excluded from the win-rate calculation specifically."""
    n = staked = profit = wins = losses = 0
    for b in bets:
        result = b.get("result")
        if result not in ("Win", "Loss", "Cashout"):
            continue
        if since:
            try:
                ts = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
            except ValueError:
                continue
            if ts < since:
                continue
        n += 1
        staked += b.get("stake", 0)
        profit += b.get("pnl", 0) or 0
        if result == "Win":
            wins += 1
        elif result == "Loss":
            losses += 1
    roi = (profit / staked * 100) if staked else 0
    winrate = (wins / (wins + losses) * 100) if (wins + losses) else 0
    return n, staked, profit, roi, winrate


def pending_stake_total(bets):
    pending_bets = [b for b in bets if b.get("result", "Pending") == "Pending"]
    return len(pending_bets), sum(b.get("stake", 0) for b in pending_bets)


async def cmd_summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    bets = bet_tracker.get(user_id, [])
    if not bets:
        await update.message.reply_text("No tracked bets yet.")
        return

    now = now_local()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)

    def fmt(label, n, staked, profit, roi, winrate):
        if n == 0:
            return label + ": no settled bets"
        sign = "+" if profit >= 0 else ""
        return (
            label + ": " + str(n) + " bets | Staked EUR" + str(round(staked, 2)) +
            " | P&L " + sign + str(round(profit, 2)) +
            " | ROI " + sign + str(round(roi, 1)) + "%" +
            " | Win rate " + str(round(winrate, 1)) + "%"
        )

    today = summarize(bets, since=today_start)
    week = summarize(bets, since=week_start)
    all_time = summarize(bets)
    pending_n, pending_stake = pending_stake_total(bets)

    lines = [
        "*📊 Summary*\n",
        fmt("Today", *today),
        fmt("Last 7 days", *week),
        fmt("All-time", *all_time),
        "",
        "Pending: " + str(pending_n) + " bet" + ("s" if pending_n != 1 else "") +
        " | EUR" + str(round(pending_stake, 2)) + " at risk",
    ]

    await update.message.reply_text(
        "\n".join(lines), parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("📈 Show graphs", callback_data="graph_all")]]))


async def on_graph_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Summary's 📈 button — opens the graph menu."""
    query = update.callback_query
    await query.answer()
    await query.message.reply_text("*📈 Which graphs?*", parse_mode="Markdown",
                                   reply_markup=graph_menu_keyboard())


async def on_graph_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    which = query.data.split("_", 1)[1]
    await query.answer("Building…")
    await _send_graphs(query.from_user.id, query.message.chat_id, context, which=which)


async def on_graph_period_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """📅 button — show the period picker."""
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "*📅 Which period?* (shows all five charts for that window)",
        parse_mode="Markdown", reply_markup=graph_period_keyboard())


async def on_graph_period_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """gpp_<token> — render all charts for the chosen period."""
    query = update.callback_query
    token = query.data.split("_", 1)[1]
    period = parse_period([token])
    await query.answer("Building…")
    await _send_graphs(query.from_user.id, query.message.chat_id, context,
                       which="all", period=period)


def _bet_date(b):
    """Parse a bet's stored datetime, tolerant of every format that can end up
    in the field: the normalised "YYYY-MM-DD HH:MM", and the day-first forms an
    import leaves untouched when none of its own patterns matched (a CSV row
    dated "15/07/2025 20:00" fails the month-first parse and is stored raw)."""
    s = str(b.get("datetime", ""))[:16]
    for fmt in ("%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt)
        except ValueError:
            continue
    return None


MONTHS = {"january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
          "july":7,"august":8,"september":9,"october":10,"november":11,"december":12,
          "jan":1,"feb":2,"mar":3,"apr":4,"jun":6,"jul":7,"aug":8,"sep":9,"sept":9,
          "oct":10,"nov":11,"dec":12}


def parse_period(args):
    """Turn /graph arguments into (start_date, end_date, label) or None for
    'all time'. Accepts:
      • a month name: 'june'  (current or most recent that year)
      • 'YYYY-MM'    : '2026-06'
      • 'lastN'      : 'last30' (last N days)
      • two ISO dates: '2026-06-01 2026-06-30'
    Returns (start, end, label) with datetimes, or None if no period given."""
    if not args:
        return None
    a = [x.lower() for x in args]
    # two explicit ISO dates
    iso = [x for x in a if re.match(r"\d{4}-\d{2}-\d{2}$", x)]
    if len(iso) >= 2:
        try:
            s = datetime.strptime(iso[0], "%Y-%m-%d")
            e = datetime.strptime(iso[1], "%Y-%m-%d").replace(hour=23, minute=59)
            return (s, e, iso[0] + " to " + iso[1])
        except ValueError:
            return None
    # single YYYY-MM
    m = re.match(r"(\d{4})-(\d{2})$", a[0])
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        s = datetime(y, mo, 1)
        e = (datetime(y + (mo == 12), (mo % 12) + 1, 1)) - timedelta(minutes=1)
        return (s, e, a[0])
    # lastN days
    m = re.match(r"last(\d+)$", a[0])
    if m:
        n = int(m.group(1))
        e = now_local()
        return (e - timedelta(days=n), e, "last " + str(n) + " days")
    # month name
    if a[0] in MONTHS:
        mo = MONTHS[a[0]]
        now = now_local()
        # use this year, or last year if that month hasn't happened yet
        y = now.year if mo <= now.month else now.year - 1
        s = datetime(y, mo, 1)
        e = (datetime(y + (mo == 12), (mo % 12) + 1, 1)) - timedelta(minutes=1)
        return (s, e, a[0].capitalize() + " " + str(y))
    return None


def filter_by_period(bets, period):
    """Keep only bets whose date falls in (start, end). period is the tuple
    from parse_period, or None for all."""
    if not period:
        return bets
    start, end, _ = period
    out = []
    for b in bets:
        d = _bet_date(b)
        if d and start <= d <= end:
            out.append(b)
    return out


async def cmd_graph(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/graph — show the menu. Power-user forms skip the menu:
      /graph all|overview|breakdown|trends|quality|profiles   (optionally + a period)
      /graph june              /graph 2026-06        /graph last30
      /graph 2026-06-01 2026-06-30
    A chart type + a period can combine: /graph overview june."""
    args = [a for a in (context.args or [])]
    types_ = {"all", "overview", "breakdown", "trends", "quality", "clv", "profiles"}
    which = "all"
    period_args = []
    for a in args:
        if a.lower() in types_:
            which = a.lower()
        else:
            period_args.append(a)
    period = parse_period(period_args) if period_args else None
    # if a chart type OR a period was specified, go straight to rendering
    if (args and any(a.lower() in types_ for a in args)) or period:
        await _send_graphs(update.message.from_user.id, update.message.chat_id,
                           context, which=which, period=period)
        return
    await update.message.reply_text("*📈 Which graphs?*", parse_mode="Markdown",
                                    reply_markup=graph_menu_keyboard())


GRAPH_CAPTIONS = {
    "overview": "Cumulative P&L and monthly ROI.",
    "breakdown": "P&L by odds range, and profit by EV bucket (ROI + win rate + n).",
    "trends": "Rolling 20-bet ROI and weekly P&L.",
    "quality": "Calibration (implied vs actual win rate) and expected-vs-actual P&L.",
    "clv": "CLV over time, stated vs realized by bucket, claimed-vs-realized in EUR, and CLV distribution.",
    "profiles": "P&L by evaluation tag and by sport (ROI + n).",
}


def graph_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📈 Overview — P&L + monthly ROI", callback_data="g_overview")],
        [InlineKeyboardButton("🧮 Breakdown — odds & EV buckets", callback_data="g_breakdown")],
        [InlineKeyboardButton("📉 Trends — rolling ROI + weekly", callback_data="g_trends")],
        [InlineKeyboardButton("🎯 Quality — calibration & EV reality", callback_data="g_quality")],
        [InlineKeyboardButton("📊 CLV — per-bet + stated vs realized", callback_data="g_clv")],
        [InlineKeyboardButton("🏷 Profiles — tags & sports", callback_data="g_profiles")],
        [InlineKeyboardButton("🗂 All six", callback_data="g_all")],
        [InlineKeyboardButton("📅 By month / period…", callback_data="gp_menu")],
    ])


def graph_period_keyboard():
    """Period picker. Builds buttons for the last few months present in nothing
    — kept simple: recent months plus rolling windows. All-time returns to the
    normal menu."""
    now = now_local()
    rows = []
    # last 3 calendar months as quick buttons
    monrow = []
    for i in range(3):
        mo = now.month - i
        yr = now.year
        while mo < 1:
            mo += 12
            yr -= 1
        tag = str(yr) + "-" + str(mo).zfill(2)
        lbl = datetime(yr, mo, 1).strftime("%b %Y")
        monrow.append(InlineKeyboardButton(lbl, callback_data="gpp_" + tag))
    rows.append(monrow)
    rows.append([
        InlineKeyboardButton("Last 7d", callback_data="gpp_last7"),
        InlineKeyboardButton("Last 30d", callback_data="gpp_last30"),
        InlineKeyboardButton("Last 90d", callback_data="gpp_last90"),
    ])
    rows.append([InlineKeyboardButton("🗂 All time", callback_data="g_all")])
    return InlineKeyboardMarkup(rows)


async def _send_graphs(user_id, chat_id, context, which="all", period=None):
    bets = bet_tracker.get(user_id, [])
    bets = filter_by_period(bets, period)
    settled = [b for b in bets if b.get("result") in ("Win", "Loss", "Cashout")]
    plabel = (" · " + period[2]) if period else ""
    if len(settled) < 2:
        msg = "Not enough settled bets to graph yet."
        if period:
            msg = "No settled bets in that period (" + period[2] + ")."
        await context.bot.send_message(chat_id, msg)
        return
    bufs, err = build_summary_graphs(settled, which=which)
    if not bufs:
        msg = "Couldn't build the charts."
        if err == "no_matplotlib":
            msg = ("Charts need the matplotlib library, which isn't installed on the "
                   "server. Install it with:\n`pip install matplotlib`\nthen restart the bot.")
        elif err == "no_dates":
            msg = ("Your settled bets don't have usable timestamps yet, so I can't plot "
                   "them over time.")
        elif err == "no_clv":
            msg = ("No bets with closing odds yet, so there's no CLV to chart. "
                   "Use /clv to add closing prices to settled bets, or import a CSV that has them.")
        elif err:
            msg = "Couldn't build the charts: " + err
        await context.bot.send_message(chat_id, msg, parse_mode="Markdown")
        return
    if which == "all":
        for i, buf in enumerate(bufs):
            key = getattr(buf, "name", "").rsplit(".", 1)[0]
            await context.bot.send_photo(
                chat_id, photo=buf,
                caption=str(i + 1) + "/" + str(len(bufs)) + " · "
                       + GRAPH_CAPTIONS.get(key, "") + plabel)
    else:
        await context.bot.send_photo(chat_id, photo=bufs[0],
                                     caption=GRAPH_CAPTIONS.get(which, "") + plabel)


def build_summary_graphs(settled, which="all"):
    """Render the requested chart images in memory.
    which: "overview" (cumulative P&L + monthly ROI), "breakdown" (P&L by
    odds + profit by EV bucket), "trends" (rolling ROI + weekly P&L), or
    "all". Returns (list_of_BytesIO, None) or (None, reason)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.ticker import FuncFormatter
        import io
    except Exception as e:
        logger.warning("matplotlib unavailable for /graph: %s", e)
        return None, "no_matplotlib"

    try:
        def ts(b):
            try:
                return datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
            except ValueError:
                return None

        dated = sorted([b for b in settled if ts(b)], key=ts)
        if len(dated) < 2:
            return None, "no_dates"
        if which == "clv" and not any(b.get("clv_pct") is not None for b in dated):
            return None, "no_clv"

        from collections import OrderedDict
        NAVY = "#17212B"; BLUE = "#2B9FD8"; GREEN = "#27AE60"; RED = "#E74C3C"; GREY = "#8A99A8"
        plt.rcParams.update({"font.size": 10, "axes.edgecolor": GREY, "axes.grid": True,
                             "grid.color": "#E4EBF1", "grid.linewidth": 0.6})

        def save(fig, name):
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
            plt.close(fig)
            buf.seek(0)
            buf.name = name
            return buf

        out = []

        if which in ("all", "overview"):
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
            cum, running, xs = [], 0.0, []
            for b in dated:
                running += float(b.get("pnl") or 0)
                cum.append(running)
                xs.append(ts(b))
            ax1.plot(xs, cum, color=BLUE, linewidth=2)
            ax1.axhline(0, color=GREY, linewidth=0.8, linestyle="--")
            ax1.fill_between(xs, cum, 0, where=[c >= 0 for c in cum], color=GREEN, alpha=0.12)
            ax1.fill_between(xs, cum, 0, where=[c < 0 for c in cum], color=RED, alpha=0.12)
            ax1.set_title("Cumulative P&L  (" + str(len(dated)) + " settled bets)",
                          color=NAVY, fontweight="bold")
            ax1.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            for lbl in ax1.get_xticklabels():
                lbl.set_rotation(30)
                lbl.set_ha("right")

            months = OrderedDict()
            for b in dated:
                key = ts(b).strftime("%Y-%m")
                months.setdefault(key, [0.0, 0.0])
                months[key][0] += b.get("stake", 0)
                months[key][1] += float(b.get("pnl") or 0)
            mlabels = list(months.keys())
            rois = [(v[1] / v[0] * 100) if v[0] else 0 for v in months.values()]
            ax2.bar(range(len(mlabels)), rois,
                    color=[GREEN if r >= 0 else RED for r in rois], alpha=0.85)
            ax2.axhline(0, color=GREY, linewidth=0.8)
            ax2.set_xticks(range(len(mlabels)))
            ax2.set_xticklabels(mlabels)
            ax2.set_title("ROI by month", color=NAVY, fontweight="bold")
            ax2.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))
            ax2.margins(y=0.15)
            for i2, r in enumerate(rois):
                ax2.text(i2, r, ("%+.0f%%" % r), ha="center",
                         va="bottom" if r >= 0 else "top", fontsize=9)
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "overview.png"))

        if which in ("all", "breakdown"):
            fig, (ax3, ax4) = plt.subplots(1, 2, figsize=(13, 5))
            obuckets = OrderedDict([("<2.0", [0, 0]), ("2-3", [0, 0]), ("3-3.5", [0, 0]),
                                    ("3.5-6", [0, 0]), ("6+", [0, 0])])
            for b in dated:
                o = b.get("my_odds") or 0
                k = ("<2.0" if o < 2 else "2-3" if o < 3 else "3-3.5" if o < 3.5
                     else "3.5-6" if o < 6 else "6+")
                obuckets[k][0] += float(b.get("pnl") or 0)
                obuckets[k][1] += 1
            blabels = [k + "\n(n=" + str(v[1]) + ")" for k, v in obuckets.items()]
            bpnl = [v[0] for v in obuckets.values()]
            ax3.bar(range(len(blabels)), bpnl,
                    color=[GREEN if p >= 0 else RED for p in bpnl], alpha=0.85)
            ax3.axhline(0, color=GREY, linewidth=0.8)
            ax3.set_xticks(range(len(blabels)))
            ax3.set_xticklabels(blabels)
            ax3.set_title("P&L by odds range", color=NAVY, fontweight="bold")
            ax3.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))

            ev_defs = [("<3%", 0, 3), ("3-6%", 3, 6), ("6-10%", 6, 10),
                       ("10-15%", 10, 15), ("15-20%", 15, 20), ("20%+", 20, 1e9)]
            evb = OrderedDict((lbl, {"pnl": 0.0, "stake": 0.0, "n": 0, "wins": 0})
                              for lbl, _, _ in ev_defs)
            for b in dated:
                ev = b.get("ev_pct")
                if ev is None:
                    continue
                for lbl, lo, hi in ev_defs:
                    if lo <= ev < hi:
                        d = evb[lbl]
                        d["pnl"] += float(b.get("pnl") or 0)
                        d["stake"] += b.get("stake", 0)
                        d["n"] += 1
                        if b.get("result") in ("Win", "Cashout") and float(b.get("pnl") or 0) > 0:
                            d["wins"] += 1
                        break
            used = [(lbl, d) for lbl, d in evb.items() if d["n"] > 0]
            if used:
                labels = [lbl for lbl, _ in used]
                pnls = [d["pnl"] for _, d in used]
                ax4.bar(range(len(used)), pnls,
                        color=[GREEN if p >= 0 else RED for p in pnls], alpha=0.85)
                ax4.axhline(0, color=GREY, linewidth=0.8)
                ax4.set_xticks(range(len(used)))
                ax4.set_xticklabels(labels)
                ax4.set_title("Profit by EV bucket  (ROI · win% · n)", color=NAVY, fontweight="bold")
                ax4.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
                span = (max(pnls) - min(pnls)) or 1
                for i2, (_, d) in enumerate(used):
                    roi = (d["pnl"] / d["stake"] * 100) if d["stake"] else 0
                    wr = (d["wins"] / d["n"] * 100) if d["n"] else 0
                    txt = ("%+.0f%%\n%.0f%% win\nn=%d" % (roi, wr, d["n"]))
                    p = pnls[i2]
                    ax4.text(i2, p + (span * 0.03 if p >= 0 else -span * 0.03), txt,
                             ha="center", va="bottom" if p >= 0 else "top",
                             fontsize=8, color=NAVY)
                ax4.margins(y=0.22)
            else:
                ax4.text(0.5, 0.5, "No EV data on settled bets yet",
                         ha="center", va="center", transform=ax4.transAxes, color=GREY)
                ax4.set_title("Profit by EV bucket", color=NAVY, fontweight="bold")
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "breakdown.png"))

        if which in ("all", "trends"):
            fig, (ax5, ax6) = plt.subplots(1, 2, figsize=(13, 5))
            W = 20
            if len(dated) >= W:
                r_x, r_y = [], []
                for i2 in range(W, len(dated) + 1):
                    win = dated[i2 - W:i2]
                    st = sum(b.get("stake", 0) for b in win)
                    pn = sum(float(b.get("pnl") or 0) for b in win)
                    r_x.append(i2)
                    r_y.append(pn / st * 100 if st else 0)
                ax5.plot(r_x, r_y, color=BLUE, linewidth=2)
                ax5.axhline(0, color=GREY, linewidth=0.8, linestyle="--")
                ax5.fill_between(r_x, r_y, 0, where=[v >= 0 for v in r_y], color=GREEN, alpha=0.12)
                ax5.fill_between(r_x, r_y, 0, where=[v < 0 for v in r_y], color=RED, alpha=0.12)
                ax5.set_xlabel("bet #")
            else:
                ax5.text(0.5, 0.5, "Need " + str(W) + "+ settled bets", ha="center",
                         va="center", transform=ax5.transAxes, color=GREY)
            ax5.set_title("Rolling ROI (last " + str(W) + " bets)", color=NAVY, fontweight="bold")
            ax5.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))

            weeks = OrderedDict()
            for b in dated:
                iso = ts(b).isocalendar()
                key = "%dW%02d" % (iso[0] % 100, iso[1])
                weeks.setdefault(key, 0.0)
                weeks[key] += float(b.get("pnl") or 0)
            wl = list(weeks.keys())
            wp = [weeks[k] for k in wl]
            ax6.bar(range(len(wl)), wp, color=[GREEN if p >= 0 else RED for p in wp], alpha=0.85)
            ax6.axhline(0, color=GREY, linewidth=0.8)
            ax6.set_xticks(range(len(wl)))
            ax6.set_xticklabels(wl, rotation=30, ha="right")
            ax6.set_title("P&L by week", color=NAVY, fontweight="bold")
            ax6.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "trends.png"))

        if which in ("all", "quality"):
            fig, (ax7, ax8) = plt.subplots(1, 2, figsize=(13, 5))

            # calibration: actual win% vs implied prob (1/fair_odds), bucketed
            cal_defs = [("<20%", 0, 20), ("20-35%", 20, 35), ("35-50%", 35, 50),
                        ("50-65%", 50, 65), ("65%+", 65, 101)]
            cal = OrderedDict((lbl, {"n": 0, "wins": 0, "impsum": 0.0}) for lbl, _, _ in cal_defs)
            for b in dated:
                fo = b.get("fair_odds")
                if not fo or b.get("result") == "Cashout":
                    continue
                imp = 100.0 / fo
                for lbl, lo, hi in cal_defs:
                    if lo <= imp < hi:
                        c = cal[lbl]
                        c["n"] += 1
                        c["impsum"] += imp
                        if b.get("result") == "Win":
                            c["wins"] += 1
                        break
            usedc = [(lbl, c) for lbl, c in cal.items() if c["n"] > 0]
            if usedc:
                xs2 = range(len(usedc))
                exp = [c["impsum"] / c["n"] for _, c in usedc]
                act = [c["wins"] / c["n"] * 100 for _, c in usedc]
                w = 0.38
                ax7.bar([x - w / 2 for x in xs2], exp, width=w, color=GREY, alpha=0.7,
                        label="implied (fair odds)")
                ax7.bar([x + w / 2 for x in xs2], act, width=w,
                        color=[GREEN if a >= e else RED for a, e in zip(act, exp)],
                        alpha=0.9, label="actual win%")
                ax7.set_xticks(list(xs2))
                ax7.set_xticklabels([lbl + "\n(n=" + str(c["n"]) + ")" for lbl, c in usedc])
                for x, (a, e) in enumerate(zip(act, exp)):
                    ax7.text(x + w / 2, a + 1, "%.0f%%" % a, ha="center", fontsize=8)
                ax7.legend(fontsize=8)
            else:
                ax7.text(0.5, 0.5, "No fair-odds data yet", ha="center", va="center",
                         transform=ax7.transAxes, color=GREY)
            ax7.set_title("Calibration — implied vs actual win rate", color=NAVY, fontweight="bold")
            ax7.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))

            # Expected (claimed EV) vs actual cumulative P&L.
            # Only bets that actually carry an EV claim can contribute to the
            # expected line — imported bets have no EV, so accumulating 0 for
            # them made the dashed line sit flat on the axis for hundreds of
            # bets while actual climbed away, inventing a huge fake gap. The
            # expected series therefore STARTS at the first bet with EV data,
            # anchored to the actual cumulative P&L at that same point, so the
            # divergence shown afterwards is a like-for-like comparison.
            act_cum, xs3 = [], []
            a_r = 0.0
            first_ev_i = None
            for i2, b in enumerate(dated, 1):
                a_r += float(b.get("pnl") or 0)
                act_cum.append(a_r)
                xs3.append(i2)
                if first_ev_i is None and b.get("ev_pct") is not None:
                    first_ev_i = i2 - 1          # index into act_cum
            ax8.plot(xs3, act_cum, color=BLUE, linewidth=2, label="actual")
            if first_ev_i is not None:
                anchor = act_cum[first_ev_i]
                exp_cum, xs_exp = [], []
                e_r = anchor
                for i2, b in enumerate(dated[first_ev_i:], first_ev_i + 1):
                    ev = b.get("ev_pct")
                    if ev is not None:
                        e_r += b.get("stake", 0) * ev / 100.0
                    exp_cum.append(e_r)
                    xs_exp.append(i2)
                ax8.plot(xs_exp, exp_cum, color=GREY, linewidth=2, linestyle="--",
                         label="expected (claimed EV)")
                act_tail = act_cum[first_ev_i:]
                ax8.fill_between(xs_exp, act_tail, exp_cum,
                                 where=[a < e for a, e in zip(act_tail, exp_cum)],
                                 color=RED, alpha=0.10)
                ax8.fill_between(xs_exp, act_tail, exp_cum,
                                 where=[a >= e for a, e in zip(act_tail, exp_cum)],
                                 color=GREEN, alpha=0.10)
                if first_ev_i > 0:
                    ax8.axvline(first_ev_i + 1, color=GREY, linewidth=0.8,
                                linestyle=":", alpha=0.7)
                    ax8.text(first_ev_i + 1, anchor, " EV data starts",
                             fontsize=7, color=GREY, va="bottom")
            ax8.axhline(0, color=GREY, linewidth=0.8)
            ax8.set_xlabel("bet #")
            ax8.legend(fontsize=8)
            ax8.set_title("Expected vs actual P&L — the claim-inflation gap",
                          color=NAVY, fontweight="bold")
            ax8.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "quality.png"))

        if which in ("all", "clv"):
            withclv = [b for b in dated if b.get("clv_pct") is not None]
            if withclv:
                fig, ((ax9, ax10), (ax11, ax12)) = plt.subplots(2, 2, figsize=(13, 9))

                # CLV per bet over time + rolling average
                clv_vals = [b["clv_pct"] for b in withclv]
                colors9 = [GREEN if c > 0 else RED for c in clv_vals]
                ax9.bar(range(len(clv_vals)), clv_vals, color=colors9, alpha=0.85, width=0.85)
                window = max(3, len(clv_vals) // 10)
                roll = [statistics.mean(clv_vals[max(0, i - window + 1):i + 1])
                        for i in range(len(clv_vals))]
                ax9.plot(range(len(clv_vals)), roll, color=BLUE, linewidth=2,
                        label="rolling avg (" + str(window) + ")")
                ax9.axhline(0, color=NAVY, linewidth=0.8)
                beats9 = sum(1 for c in clv_vals if c > 0)
                ax9.set_title("CLV per bet  (beat close " + str(beats9) + "/" + str(len(clv_vals)) + ")",
                              color=NAVY, fontweight="bold")
                ax9.set_ylabel("CLV %")
                ax9.legend(fontsize=8, loc="upper left")

                # stated (claimed EV) vs realized CLV, by claimed-EV bucket —
                # the bucketed version of "how much of the claim survives"
                ev_defs = [("<6%", 0, 6), ("6-10%", 6, 10), ("10-15%", 10, 15),
                          ("15-20%", 15, 20), ("20%+", 20, 999)]
                buckets = OrderedDict((lbl, {"n": 0, "ev_sum": 0.0, "clv_sum": 0.0})
                                       for lbl, _, _ in ev_defs)
                for b in withclv:
                    ev = b.get("ev_pct")
                    if ev is None:
                        continue
                    for lbl, lo, hi in ev_defs:
                        if lo <= ev < hi:
                            d = buckets[lbl]
                            d["n"] += 1
                            d["ev_sum"] += ev
                            d["clv_sum"] += b["clv_pct"]
                            break
                used9 = [(lbl, d) for lbl, d in buckets.items() if d["n"] > 0]
                if used9:
                    xs9 = range(len(used9))
                    stated = [d["ev_sum"] / d["n"] for _, d in used9]
                    realized = [d["clv_sum"] / d["n"] for _, d in used9]
                    w = 0.38
                    ax10.bar([x - w / 2 for x in xs9], stated, width=w, color=GREY, alpha=0.7,
                            label="stated (claimed EV)")
                    ax10.bar([x + w / 2 for x in xs9], realized, width=w,
                            color=[GREEN if r > 0 else RED for r in realized],
                            alpha=0.9, label="realized (CLV)")
                    ax10.axhline(0, color=NAVY, linewidth=0.6)
                    ax10.set_xticks(list(xs9))
                    ax10.set_xticklabels([lbl + "\n(n=" + str(d["n"]) + ")" for lbl, d in used9])
                    for x, r in enumerate(realized):
                        ax10.text(x + w / 2, r + (0.5 if r >= 0 else -1.5), "%.1f%%" % r,
                                  ha="center", fontsize=8)
                    ax10.legend(fontsize=8)
                else:
                    ax10.text(0.5, 0.5, "No EV-claim data yet", ha="center", va="center",
                              transform=ax10.transAxes, color=GREY)
                ax10.set_title("Stated EV vs realized CLV, by claimed bucket",
                               color=NAVY, fontweight="bold")
                ax10.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))

                # ── Expected EV vs realized CLV, cumulative in EUR ──
                # The direct analogue of the P&L chart, but measured against
                # the closing line instead of results: how much value the
                # alerts CLAIMED vs how much the market actually gave. Only
                # bets carrying both figures can appear, so the series starts
                # at the first such bet rather than accumulating zeros.
                paired = [b for b in withclv if b.get("ev_pct") is not None]
                if len(paired) >= 3:
                    exp_e, real_e, xs11 = [], [], []
                    ce = cr = 0.0
                    for i3, b in enumerate(paired, 1):
                        stake = b.get("stake", 0) or 0
                        ce += stake * b["ev_pct"] / 100.0
                        cr += stake * b["clv_pct"] / 100.0
                        exp_e.append(ce)
                        real_e.append(cr)
                        xs11.append(i3)
                    ax11.plot(xs11, exp_e, color=GREY, linewidth=2, linestyle="--",
                              label="claimed EV")
                    ax11.plot(xs11, real_e, color=BLUE, linewidth=2, label="realized CLV")
                    ax11.fill_between(xs11, real_e, exp_e,
                                      where=[r < e for r, e in zip(real_e, exp_e)],
                                      color=RED, alpha=0.10)
                    ax11.fill_between(xs11, real_e, exp_e,
                                      where=[r >= e for r, e in zip(real_e, exp_e)],
                                      color=GREEN, alpha=0.10)
                    ax11.axhline(0, color=GREY, linewidth=0.8)
                    surv = (cr / ce * 100) if ce > 0 else 0
                    ax11.set_title("Claimed EV vs realized CLV  (\u20ac, cumulative) \u2014 "
                                   + str(round(surv)) + "% survived",
                                   color=NAVY, fontweight="bold")
                    ax11.set_xlabel("bet # (with both EV and CLV)")
                    ax11.legend(fontsize=8)
                    ax11.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))
                else:
                    ax11.text(0.5, 0.5, "Need more bets with both EV and CLV",
                              ha="center", va="center", transform=ax11.transAxes, color=GREY)
                    ax11.set_title("Claimed EV vs realized CLV", color=NAVY, fontweight="bold")

                # ── CLV distribution ──
                # The mean alone hides the shape: this shows how often the
                # close went against you and how fat the tails are.
                cl_all = [b["clv_pct"] for b in withclv]
                if len(cl_all) >= 5:
                    lo_c, hi_c = min(cl_all), max(cl_all)
                    span = max(1e-6, hi_c - lo_c)
                    nbins = min(30, max(6, len(cl_all) // 5))
                    edges = [lo_c + span * k / nbins for k in range(nbins + 1)]
                    counts = [0] * nbins
                    for c in cl_all:
                        k = min(nbins - 1, int((c - lo_c) / span * nbins))
                        counts[k] += 1
                    centers = [(edges[k] + edges[k + 1]) / 2 for k in range(nbins)]
                    colors12 = [GREEN if centers[k] > 0 else RED for k in range(nbins)]
                    ax12.bar(centers, counts, width=span / nbins * 0.95,
                             color=colors12, alpha=0.85)
                    m_clv = statistics.mean(cl_all)
                    med_clv = statistics.median(cl_all)
                    ax12.axvline(0, color=NAVY, linewidth=1)
                    ax12.axvline(m_clv, color=BLUE, linewidth=2,
                                 label="mean " + ("+" if m_clv >= 0 else "") + str(round(m_clv, 1)) + "%")
                    ax12.axvline(med_clv, color=BLUE, linewidth=1.5, linestyle="--",
                                 label="median " + ("+" if med_clv >= 0 else "") + str(round(med_clv, 1)) + "%")
                    neg = sum(1 for c in cl_all if c < 0)
                    ax12.set_title("CLV distribution \u2014 " + str(neg) + "/" + str(len(cl_all))
                                   + " closed against you",
                                   color=NAVY, fontweight="bold")
                    ax12.set_xlabel("CLV %")
                    ax12.legend(fontsize=8)
                    ax12.xaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f%%" % v))
                else:
                    ax12.text(0.5, 0.5, "Need more CLV data", ha="center", va="center",
                              transform=ax12.transAxes, color=GREY)
                    ax12.set_title("CLV distribution", color=NAVY, fontweight="bold")

                fig.tight_layout(pad=2.0)
                out.append(save(fig, "clv.png"))

        if which in ("all", "profiles"):
            fig, (ax9, ax10) = plt.subplots(1, 2, figsize=(13, 5))

            def _bar_groups(ax, groups, title):
                """groups: OrderedDict label -> {'pnl','stake','n'} — draws P&L bars
                annotated with ROI and n."""
                usedg = [(lbl, g) for lbl, g in groups.items() if g["n"] > 0]
                if not usedg:
                    ax.text(0.5, 0.5, "No data yet", ha="center", va="center",
                            transform=ax.transAxes, color=GREY)
                    ax.set_title(title, color=NAVY, fontweight="bold")
                    return
                pnls = [g["pnl"] for _, g in usedg]
                ax.bar(range(len(usedg)), pnls,
                       color=[GREEN if p >= 0 else RED for p in pnls], alpha=0.85)
                ax.axhline(0, color=GREY, linewidth=0.8)
                ax.set_xticks(range(len(usedg)))
                ax.set_xticklabels([lbl for lbl, _ in usedg])
                span = (max(pnls) - min(pnls)) or 1
                for i3, (_, g) in enumerate(usedg):
                    roi = g["pnl"] / g["stake"] * 100 if g["stake"] else 0
                    ax.text(i3, pnls[i3] + (span * 0.03 if pnls[i3] >= 0 else -span * 0.03),
                            "%+.0f%%\nn=%d" % (roi, g["n"]),
                            ha="center", va="bottom" if pnls[i3] >= 0 else "top",
                            fontsize=8, color=NAVY)
                ax.margins(y=0.22)
                ax.set_title(title, color=NAVY, fontweight="bold")
                ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: "%.0f" % v))

            # P&L by evaluation tag (a bet counts in every tag it carries)
            tag_groups = OrderedDict((t, {"pnl": 0.0, "stake": 0.0, "n": 0})
                                     for t in ["Core", "HO", "EV20+", "BELOW", "LOWLIM", "HI12"])
            for b in dated:
                tags = b.get("tags") or []
                pnl = float(b.get("pnl") or 0)
                st = b.get("stake", 0)
                keys = tags if tags else ["Core"]
                for t in keys:
                    if t in tag_groups:
                        tag_groups[t]["pnl"] += pnl
                        tag_groups[t]["stake"] += st
                        tag_groups[t]["n"] += 1
            _bar_groups(ax9, tag_groups, "P&L by evaluation tag  (ROI · n)")

            # P&L by sport (top sports by volume; rest grouped)
            by_sport = {}
            for b in dated:
                sp = b.get("sport") or "Other"
                g = by_sport.setdefault(sp, {"pnl": 0.0, "stake": 0.0, "n": 0})
                g["pnl"] += float(b.get("pnl") or 0)
                g["stake"] += b.get("stake", 0)
                g["n"] += 1
            top = sorted(by_sport.items(), key=lambda kv: -kv[1]["n"])
            sport_groups = OrderedDict()
            rest = {"pnl": 0.0, "stake": 0.0, "n": 0}
            for i3, (sp, g) in enumerate(top):
                if i3 < 6:
                    sport_groups[sp[:10]] = g
                else:
                    rest["pnl"] += g["pnl"]; rest["stake"] += g["stake"]; rest["n"] += g["n"]
            if rest["n"]:
                sport_groups["rest"] = rest
            _bar_groups(ax10, sport_groups, "P&L by sport  (ROI · n)")
            fig.tight_layout(pad=2.0)
            out.append(save(fig, "profiles.png"))

        return out, None
    except Exception as e:
        logger.exception("Failed to render /graph")
        return None, str(e)[:150]


# ═══════════════════ Periodic reports (daily/weekly/monthly) ═══════════════════

def sign_test_p(beats, n):
    """Two-sided exact binomial p-value for H0: beating the close is a coin
    flip (p=0.5). Answers 'how likely is a split this lopsided by pure luck,
    if there were truly no edge?' Exact for small n; normal approximation
    (continuity-corrected) for n>200 to stay fast and avoid huge binomials."""
    if n == 0:
        return 1.0
    if n > 200:
        z = (beats - n / 2.0 - (0.5 if beats < n / 2.0 else -0.5)) / math.sqrt(n / 4.0)
        return min(1.0, math.erfc(abs(z) / math.sqrt(2)))
    from math import comb
    total = 2 ** n
    p_le = sum(comb(n, i) for i in range(0, beats + 1)) / total
    p_ge = sum(comb(n, i) for i in range(beats, n + 1)) / total
    return min(1.0, 2 * min(p_le, p_ge))


def _plain_luck_read(p):
    """One-line, non-overclaiming translation of a p-value."""
    if p < 0.01:
        return "very unlikely to be luck"
    if p < 0.05:
        return "unlikely to be luck"
    if p < 0.20:
        return "could still be luck"
    return "consistent with no edge at all — small sample or a real cold patch"


def compute_period_stats(bets):
    """Core numbers for a period's worth of bets. Every field degrades
    gracefully (None/0) when the sample is too small to say anything —
    callers decide what to display, this just refuses to fabricate."""
    settled = [b for b in bets if b.get("result") in ("Win", "Loss", "Cashout")]
    withclv = [b for b in settled if b.get("clv_pct") is not None]
    stats = {
        "n_total": len(bets), "n_settled": len(settled), "n_clv": len(withclv),
        "staked": sum(float(b.get("stake") or 0) for b in settled),
        "pnl": sum(float(b.get("pnl") or 0) for b in settled),
        "clv_mean": None, "clv_median": None, "clv_t": None,
        "beats": 0, "belows": 0, "sign_p": None,
        "wins": sum(1 for b in settled if b.get("result") == "Win"),
        "exp_wins": None, "calib_z": None,
        "best_bet": None, "worst_bet": None,
        "streak_now": 0, "streak_kind": None, "longest_streak": 0,
        "odds_buckets": {}, "tag_stats": {},
    }
    stats["roi"] = (stats["pnl"] / stats["staked"] * 100) if stats["staked"] else 0.0

    if withclv:
        cl = [b["clv_pct"] for b in withclv]
        stats["clv_mean"] = statistics.mean(cl)
        stats["clv_median"] = statistics.median(cl)
        stats["beats"] = sum(1 for c in cl if c > 0)
        stats["belows"] = sum(1 for c in cl if c < 0)
        decided = stats["beats"] + stats["belows"]
        if decided >= 4:
            stats["sign_p"] = sign_test_p(stats["beats"], decided)
        if len(cl) >= 2 and statistics.stdev(cl) > 0:
            stats["clv_t"] = stats["clv_mean"] / (statistics.stdev(cl) / math.sqrt(len(cl)))
        best = max(withclv, key=lambda b: b["clv_pct"])
        worst = min(withclv, key=lambda b: b["clv_pct"])
        stats["best_bet"] = (best.get("bet", ""), best.get("match", ""), best["clv_pct"])
        stats["worst_bet"] = (worst.get("bet", ""), worst.get("match", ""), worst["clv_pct"])

    # calibration: implied win prob from closing odds (fallback fair_odds)
    calib_pool = [b for b in settled if b.get("result") in ("Win", "Loss")
                  and (b.get("closing_odds") or b.get("fair_odds"))]
    if calib_pool:
        exp = sum(1.0 / (b.get("closing_odds") or b.get("fair_odds")) for b in calib_pool)
        var = sum((1.0 / o) * (1 - 1.0 / o) for o in
                  [(b.get("closing_odds") or b.get("fair_odds")) for b in calib_pool])
        stats["exp_wins"] = exp
        w = sum(1 for b in calib_pool if b.get("result") == "Win")
        stats["calib_z"] = (w - exp) / math.sqrt(var) if var > 0 else None

    # streaks, in chronological order
    ordered = sorted(settled, key=lambda b: str(b.get("datetime", "")))
    results = [b.get("result") for b in ordered if b.get("result") in ("Win", "Loss")]
    if results:
        longest = cur = 1
        cur_kind = results[0]
        for r in results[1:]:
            if r == cur_kind:
                cur += 1
            else:
                longest = max(longest, cur)
                cur = 1
                cur_kind = r
        longest = max(longest, cur)
        stats["streak_now"] = cur
        stats["streak_kind"] = cur_kind
        stats["longest_streak"] = longest

    # odds buckets (only meaningful with some volume)
    if len(settled) >= 6:
        for lo, hi, lbl in [(0, 2, "<2.0"), (2, 3.5, "2.0-3.5"), (3.5, 6, "3.5-6.0"), (6, 999, "6.0+")]:
            pool = [b for b in settled if lo <= (b.get("my_odds") or 0) < hi]
            if pool:
                st = sum(float(b.get("stake") or 0) for b in pool)
                pn = sum(float(b.get("pnl") or 0) for b in pool)
                stats["odds_buckets"][lbl] = {
                    "n": len(pool), "roi": (pn / st * 100) if st else 0.0}

    # tags
    tag_pool = {}
    for b in settled:
        for t in (b.get("tags") or []):
            tag_pool.setdefault(t, []).append(b)
    for t, pool in tag_pool.items():
        if len(pool) >= 3:
            st = sum(float(b.get("stake") or 0) for b in pool)
            pn = sum(float(b.get("pnl") or 0) for b in pool)
            stats["tag_stats"][t] = {"n": len(pool), "roi": (pn / st * 100) if st else 0.0}

    return stats


def format_period_report(label, period_type, stats, prev_stats=None):
    """period_type: 'daily' | 'weekly' | 'monthly' — controls verbosity."""
    icon = {"daily": "\U0001f4c5", "weekly": "\U0001f4c6", "monthly": "\U0001f5d3\ufe0f"}[period_type]
    if stats["n_settled"] == 0:
        return icon + " *" + label + "*\n\nNo settled bets in this period."

    lines = [icon + " *" + label + "*", ""]
    lines.append(
        str(stats["n_settled"]) + " settled \u00b7 ROI "
        + ("+" if stats["roi"] >= 0 else "") + str(round(stats["roi"], 1)) + "% \u00b7 P&L "
        + ("+" if stats["pnl"] >= 0 else "") + "\u20ac" + str(round(stats["pnl"])))

    if prev_stats and prev_stats["n_settled"] > 0:
        d_roi = stats["roi"] - prev_stats["roi"]
        arrow = "\u2197\ufe0f" if d_roi > 0.5 else ("\u2198\ufe0f" if d_roi < -0.5 else "\u2192")
        lines.append("vs previous period: " + arrow + " ROI " + ("+" if d_roi >= 0 else "") + str(round(d_roi, 1)) + "pp")

    if stats["n_clv"] >= 2:
        lines.append("")
        lines.append("*CLV:* " + ("+" if stats["clv_mean"] >= 0 else "") + str(round(stats["clv_mean"], 2))
                     + "% avg (n=" + str(stats["n_clv"]) + ")"
                     + (", t=" + str(round(stats["clv_t"], 2)) if stats["clv_t"] is not None else ""))
        if stats["beats"] + stats["belows"] >= 4:
            lines.append(
                "Beat the close " + str(stats["beats"]) + "x, lost to it " + str(stats["belows"]) + "x")
            if stats["sign_p"] is not None:
                lines.append(
                    "Sign test: p=" + str(round(stats["sign_p"], 3)) + " \u2014 "
                    + _plain_luck_read(stats["sign_p"]))
        if prev_stats and prev_stats.get("clv_mean") is not None and stats["clv_mean"] is not None:
            d_clv = stats["clv_mean"] - prev_stats["clv_mean"]
            arrow = "\u2197\ufe0f" if d_clv > 0.5 else ("\u2198\ufe0f" if d_clv < -0.5 else "\u2192")
            lines.append("vs previous: " + arrow + " CLV " + ("+" if d_clv >= 0 else "") + str(round(d_clv, 1)) + "pp")

    if stats["exp_wins"] is not None:
        lines.append("")
        lines.append("*Calibration:* " + str(stats["wins"]) + " wins vs " + str(round(stats["exp_wins"], 1))
                     + " expected" + (" (z=" + str(round(stats["calib_z"], 2)) + ")" if stats["calib_z"] is not None else ""))

    if stats["longest_streak"] >= 3 and period_type != "daily":
        lines.append("")
        lines.append("Longest streak: " + str(stats["longest_streak"]) + " "
                     + ("wins" if stats.get("streak_kind") == "Win" else "in a row"))
    if stats["streak_now"] >= 3:
        kind = "win" if stats.get("streak_kind") == "Win" else "loss"
        lines.append("Currently on a " + str(stats["streak_now"]) + "-bet " + kind + " streak.")

    if stats["best_bet"] and period_type != "daily":
        b = stats["best_bet"]
        lines.append("")
        lines.append("\U0001f3af Best CLV: " + b[0] + (" (" + b[1] + ")" if b[1] else "")
                     + " " + ("+" if b[2] >= 0 else "") + str(round(b[2], 1)) + "%")
    if stats["worst_bet"] and period_type != "daily":
        w = stats["worst_bet"]
        lines.append("\U0001f4c9 Worst CLV: " + w[0] + (" (" + w[1] + ")" if w[1] else "")
                     + " " + ("+" if w[2] >= 0 else "") + str(round(w[2], 1)) + "%")

    if stats["odds_buckets"] and period_type == "monthly":
        lines.append("")
        lines.append("*By odds:*")
        for lbl, d in stats["odds_buckets"].items():
            lines.append("  " + lbl + ": n=" + str(d["n"]) + " ROI " + ("+" if d["roi"] >= 0 else "") + str(round(d["roi"], 1)) + "%")

    if stats["tag_stats"] and period_type == "monthly":
        lines.append("")
        lines.append("*By tag:*")
        for t, d in stats["tag_stats"].items():
            lines.append("  [" + t + "] n=" + str(d["n"]) + " ROI " + ("+" if d["roi"] >= 0 else "") + str(round(d["roi"], 1)) + "%")

    return "\n".join(lines)


def build_clv_analysis_graph(bets, title):
    """CLV-per-bet over time with a rolling average, plus a beat/below bar.
    Only bets with a recorded closing price are used."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import io as _io
    except Exception:
        return None
    withclv = [b for b in bets if b.get("clv_pct") is not None]

    def ts(b):
        try:
            return datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            return None
    dated = sorted([b for b in withclv if ts(b)], key=ts)
    if len(dated) < 3:
        return None
    try:
        NAVY = "#17212B"; GREEN = "#27AE60"; RED = "#E74C3C"; GREY = "#8A99A8"; BLUE = "#2B9FD8"
        plt.rcParams.update({"font.size": 10, "axes.edgecolor": GREY, "axes.grid": True,
                             "grid.color": "#E4EBF1", "grid.linewidth": 0.6})
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.5))

        xs = [ts(b) for b in dated]
        cl = [b["clv_pct"] for b in dated]
        colors = [GREEN if c > 0 else RED for c in cl]
        ax1.bar(range(len(cl)), cl, color=colors, alpha=0.85, width=0.8)
        window = max(3, len(cl) // 8)
        roll = [statistics.mean(cl[max(0, i - window + 1):i + 1]) for i in range(len(cl))]
        ax1.plot(range(len(cl)), roll, color=BLUE, linewidth=2, label="rolling avg")
        ax1.axhline(0, color=NAVY, linewidth=0.8)
        ax1.set_title("CLV per bet", color=NAVY, fontweight="bold")
        ax1.set_ylabel("CLV %")
        ax1.legend(fontsize=8, loc="upper left")

        beats = sum(1 for c in cl if c > 0); belows = sum(1 for c in cl if c < 0)
        ax2.bar(["Beat close", "Lost to close"], [beats, belows], color=[GREEN, RED], alpha=0.85)
        for i, v in enumerate([beats, belows]):
            ax2.text(i, v, str(v), ha="center", va="bottom", fontsize=10, color=NAVY)
        ax2.set_title("Beat vs lost to the close", color=NAVY, fontweight="bold")

        fig.suptitle(title, color=NAVY, fontweight="bold")
        fig.tight_layout()
        buf = _io.BytesIO()
        fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
        plt.close(fig)
        buf.seek(0)
        buf.name = "clv_analysis.png"
        return buf
    except Exception:
        logger.exception("Failed to render CLV analysis graph")
        return None


def _day_bounds(d):
    start = datetime(d.year, d.month, d.day)
    return start, start + timedelta(days=1) - timedelta(minutes=1)


def _week_bounds(d):
    start = d - timedelta(days=d.weekday())          # Monday
    start = datetime(start.year, start.month, start.day)
    return start, start + timedelta(days=7) - timedelta(minutes=1)


def _month_bounds(d):
    start = datetime(d.year, d.month, 1)
    end = (datetime(d.year + (d.month == 12), (d.month % 12) + 1, 1)) - timedelta(minutes=1)
    return start, end


async def send_period_report(bot_obj, chat_id, user_id, period_type, anchor_date, send_graph=True):
    """Build and send one report for the given period_type, anchored on
    anchor_date (the date to report ON — 'today' for daily, any day in the
    target week/month for weekly/monthly)."""
    bounds_fn = {"daily": _day_bounds, "weekly": _week_bounds, "monthly": _month_bounds}[period_type]
    start, end = bounds_fn(anchor_date)
    period = (start, end, "")
    bets = filter_by_period(bet_tracker.get(user_id, []), period)

    prev_anchor = {"daily": anchor_date - timedelta(days=1),
                   "weekly": anchor_date - timedelta(days=7),
                   "monthly": (start - timedelta(days=1))}[period_type]
    pstart, pend = bounds_fn(prev_anchor)
    prev_bets = filter_by_period(bet_tracker.get(user_id, []), (pstart, pend, ""))

    stats = compute_period_stats(bets)
    prev_stats = compute_period_stats(prev_bets) if prev_bets else None

    label_fmt = {"daily": "%a %d %b", "weekly": None, "monthly": "%B %Y"}
    if period_type == "weekly":
        label = start.strftime("%d %b") + " \u2013 " + end.strftime("%d %b")
    else:
        label = start.strftime(label_fmt[period_type])

    text = format_period_report(label, period_type, stats, prev_stats)
    await bot_obj.send_message(chat_id, text, parse_mode="Markdown")

    if send_graph and stats["n_clv"] >= 5:
        buf = build_clv_analysis_graph(bets, label)
        if buf:
            await bot_obj.send_photo(chat_id, photo=buf)


add_flow = {}            # user_id -> {"step": str, "data": dict}

# Order for the picker: the sports actually bet most often first, then the
# rest alphabetically. Values must match SPORT_EMOJI names so the emoji shown
# in /pending, /bets and the CLV menu is the same one picked here.
SPORT_PICKER = [
    "Football", "Tennis", "Basketball",
    "Ice hockey", "Baseball", "Volleyball",
    "American football", "Badminton", "Boxing",
    "Cricket", "Cycling", "Esports",
    "Fencing", "Field hockey", "Floorball",
    "Golf", "Handball", "Horse racing",
    "MMA", "Motorsport", "Rugby",
    "Snooker", "Table tennis", "Water polo",
    "Weightlifting", "Winter sports", "Wrestling",
    "Other",
]


def sport_picker_keyboard():
    """Grid of every supported sport with its emoji, 3 per row."""
    rows, row = [], []
    for i, name in enumerate(SPORT_PICKER):
        emoji = SPORT_EMOJI_BY_NAME.get(name, "\U0001f3b2")
        row.append(InlineKeyboardButton(emoji + " " + name, callback_data="addsport_" + str(i)))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("\u2716\ufe0f Cancel", callback_data="addcancel")])
    return InlineKeyboardMarkup(rows)


def add_step_keyboard(skip=False):
    rows = []
    if skip:
        rows.append([InlineKeyboardButton("\u23ed Skip", callback_data="addskip")])
    rows.append([InlineKeyboardButton("\u2716\ufe0f Cancel", callback_data="addcancel")])
    return InlineKeyboardMarkup(rows)


ADD_PROMPTS = {
    "selection": ("*Add a bet* \u2014 step 1 of 5\n\nWhat are you backing? "
                  "(e.g. `Kitara`, `Draw`, `Over 2.5`)", False),
    "match": ("*Step 2 of 5* \u2014 the fixture\n\ne.g. `Kitara vs Busoga`", True),
    "my_odds": ("*Step 3 of 5* \u2014 your odds\n\ne.g. `4.75`", False),
    "fair_odds": ("*Step 4 of 5* \u2014 fair odds\n\ne.g. `3.42`", False),
}


async def _add_prompt(message, step):
    text, skip = ADD_PROMPTS[step]
    await message.reply_text(text, parse_mode="Markdown",
                             reply_markup=add_step_keyboard(skip=skip))


async def _add_finish(message, user_id):
    """All five answers collected — size it, show the card, offer Track."""
    data = add_flow.pop(user_id, {}).get("data", {})
    settings = get_settings(user_id)
    calc = calculate_ev(data["fair_odds"], data["my_odds"], settings,
                        bank=effective_bank(user_id, settings))
    parsed_manual = {
        "bet": sanitize_name(data.get("selection", "Manual entry")),
        "my_odds": data["my_odds"],
        "alerted_odds": data["my_odds"],
        "fair_odds": data["fair_odds"],
        "match": sanitize_name(data.get("match", "")),
        "sport": data.get("sport", "Other"),
        "conservative_fair": None,
        "fair_parts": [],
        "manual": True,
    }
    response = format_response(parsed_manual, calc, settings)
    dup_note, _k, _i, combine_idx = build_duplicate_note(user_id, parsed_manual, calc)
    last_parsed[user_id] = dict(parsed_manual)
    calc_id = save_result(user_id, parsed_manual, calc)
    await safe_reply(message, response + (dup_note or ""),
                     reply_markup=track_keyboard(calc_id, combine_idx=combine_idx,
                                                 new_stake=calc.get("stake")))


async def on_add_sport(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    if user_id not in add_flow:
        await query.edit_message_text("That entry expired — send /add to start again.")
        return
    idx = int(query.data.split("_")[1])
    sport = SPORT_PICKER[idx] if 0 <= idx < len(SPORT_PICKER) else "Other"
    add_flow[user_id]["data"]["sport"] = sport
    await query.edit_message_text(
        "Sport: " + SPORT_EMOJI_BY_NAME.get(sport, "\U0001f3b2") + " " + sport)
    await _add_finish(query.message, user_id)


async def on_add_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Skip the optional fixture step."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    flow = add_flow.get(user_id)
    if not flow or flow["step"] != "match":
        await query.edit_message_text("That entry expired — send /add to start again.")
        return
    flow["data"]["match"] = ""
    flow["step"] = "my_odds"
    await query.edit_message_text("Fixture skipped.")
    await _add_prompt(query.message, "my_odds")


async def on_add_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    add_flow.pop(query.from_user.id, None)
    await query.edit_message_text("Cancelled \u2014 nothing was added.")


async def _cmd_period_report(update, context, period_type):
    """Shared body for /daily /weekly /monthly — reports on the CURRENT
    (in-progress) period when run manually, unlike the automatic version
    which reports on the just-completed one."""
    user_id = update.message.from_user.id
    if not bet_tracker.get(user_id):
        await update.message.reply_text("No tracked bets yet.")
        return
    await send_period_report(context.bot, update.message.chat_id, user_id,
                             period_type, now_local())


async def cmd_daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _cmd_period_report(update, context, "daily")


async def cmd_weekly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _cmd_period_report(update, context, "weekly")


async def cmd_monthly(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _cmd_period_report(update, context, "monthly")


async def cmd_autoreport(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/autoreport [daily|weekly|monthly|on|off] [on|off]
    /autoreport time HH  — set the local hour the daily job runs.
    Automatic reports are opt-in and sent once a day at a fixed local hour:
    a daily recap for yesterday every day, a weekly recap every Monday for
    the week just finished, and a monthly recap on the 1st for the month
    just finished."""
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    args = [a.lower() for a in (context.args or [])]

    if len(args) >= 2 and args[0] == "time":
        try:
            hour = int(args[1])
            if not (0 <= hour <= 23):
                raise ValueError
        except ValueError:
            await update.message.reply_text("Usage: `/autoreport time 8` (hour 0-23, " + LOCAL_TZ_NAME + " time)",
                                            parse_mode="Markdown")
            return
        settings["autoreport_hour"] = hour
        persist_settings()
        await update.message.reply_text("Reports will run around " + str(hour).zfill(2)
                                        + ":00 " + LOCAL_TZ_NAME + " time.")
        return

    if len(args) >= 1 and args[0] in ("on", "off"):
        val = args[0] == "on"
        settings["autoreport_daily"] = val
        settings["autoreport_weekly"] = val
        settings["autoreport_monthly"] = val
        persist_settings()
        await update.message.reply_text(
            "Automatic reports " + ("enabled" if val else "disabled") + " (daily, weekly, monthly)."
            + (" They'll arrive around " + str(settings.get("autoreport_hour", 8)).zfill(2)
               + ":00 " + LOCAL_TZ_NAME + " time." if val else ""))
        return

    if len(args) >= 2 and args[0] in ("daily", "weekly", "monthly") and args[1] in ("on", "off"):
        settings["autoreport_" + args[0]] = (args[1] == "on")
        persist_settings()
        await update.message.reply_text(
            args[0].capitalize() + " reports " + ("enabled" if args[1] == "on" else "disabled") + ".")
        return

    d = "ON" if settings.get("autoreport_daily") else "off"
    w = "ON" if settings.get("autoreport_weekly") else "off"
    m = "ON" if settings.get("autoreport_monthly") else "off"
    hr = settings.get("autoreport_hour", 8)
    await update.message.reply_text(
        "*Automatic reports*\n\n"
        "Daily: " + d + " \u00b7 Weekly: " + w + " \u00b7 Monthly: " + m + "\n"
        "Runs around " + str(hr).zfill(2) + ":00 " + LOCAL_TZ_NAME + " time.\n\n"
        "\u2022 `/autoreport on` / `off` \u2014 all three at once\n"
        "\u2022 `/autoreport daily on` \u2014 just one (also weekly/monthly)\n"
        "\u2022 `/autoreport time 8` \u2014 change the hour (" + LOCAL_TZ_NAME + " time)\n\n"
        "Or run `/daily`, `/weekly`, `/monthly` any time for an on-demand "
        "recap of the period so far \u2014 no need to enable anything.",
        parse_mode="Markdown")


async def cmd_calc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/calc <fair> <your odds> — stake only, nothing saved.

    A pure calculator: no Track button, no bet stored, and deliberately no
    touching of last_parsed / last_calc_id, so running it in the middle of an
    alert doesn't hijack the bare-number override, /pinn or the untracked
    reminder."""
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    args = context.args or []
    if len(args) < 2:
        await update.message.reply_text(
            "*Quick stake calculator*\n\n"
            "`/calc <fair odds> <your odds>`\n"
            "e.g. `/calc 3.42 4.75`\n\n"
            "Nothing is saved \u2014 use /add to log a bet.",
            parse_mode="Markdown")
        return
    try:
        fair_odds = float(args[0].replace(",", "."))
        my_odds = float(args[1].replace(",", "."))
    except ValueError:
        await update.message.reply_text("Two decimal odds, e.g. `/calc 3.42 4.75`",
                                        parse_mode="Markdown")
        return
    if fair_odds <= 1 or my_odds <= 1:
        await update.message.reply_text("Odds must be greater than 1.0.")
        return
    if not is_configured(settings):
        await update.message.reply_text("Set /bank and /unit first.")
        return

    calc = calculate_ev(fair_odds, my_odds, settings,
                        bank=effective_bank(user_id, settings))
    # Run the real verdict path and take its first line, so /calc can never
    # disagree with what an alert would say. format_response also sets
    # calc["blocked"], which decides whether a stake is shown at all.
    parsed_probe = {
        "bet": "", "my_odds": my_odds, "alerted_odds": my_odds,
        "fair_odds": fair_odds, "match": "", "conservative_fair": None,
        "fair_parts": [],
    }
    verdict_line = format_response(parsed_probe, calc, settings).split("\n")[0].strip()

    unit = effective_unit(user_id, settings)
    ev_pct = calc["ev"] * 100
    stake = 0 if calc.get("blocked") else round(calc["stake"])
    units = (stake / unit) if unit else 0
    min_odds = fair_odds * (1 + effective_min_ev(my_odds, settings))

    if calc.get("blocked"):
        head = verdict_line + "\n_would have been EUR" + str(round(calc["stake"])) + "_"
    else:
        head = "\u2705 *EUR" + str(stake) + "*  (" + str(round(units, 2)) + "u)"
    await update.message.reply_text(
        head + "\n"
        "EV " + ("+" if ev_pct >= 0 else "") + str(round(ev_pct, 2)) + "%  \u00b7  "
        + str(fair_odds) + " \u2192 " + str(my_odds) + "\n"
        "Min odds to bet: " + str(round(min_odds, 3)),
        parse_mode="Markdown")


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/add <fair> <my odds> <Selection (Match)> [| Sport]

    Manual bet entry for anything that didn't come from an alert. Runs the
    same sizing and verdict as a forwarded alert, then offers the usual Track
    button — but with a real selection and fixture, so the bet is usable in
    /pending, /clv, /bets and the Bet-Analytix export.

    Examples:
      /add 3.42 4.75 Kitara (Kitara vs Busoga)
      /add 2.10 2.25 Over 2.5 (Lahti vs Gnistan) | Football
      /add 1.80 1.95 Sabalenka | Tennis
    """
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    args = context.args or []
    # Starting any one of the three "waiting for your next message" flows
    # (cashout amount, CLV closing price, this wizard) should retire the
    # other two — otherwise a stale prompt from an abandoned flow can
    # silently swallow a later, unrelated message.
    awaiting_cashout.pop(user_id, None)
    awaiting_clv.pop(user_id, None)
    if len(args) < 2:
        # No arguments — run the guided step-by-step flow.
        add_flow[user_id] = {"step": "selection", "data": {}}
        await _add_prompt(update.message, "selection")
        return
    try:
        fair_odds = float(args[0].replace(",", "."))
        my_odds = float(args[1].replace(",", "."))
    except ValueError:
        await update.message.reply_text(
            "First two values must be odds, e.g. `/add 3.42 4.75 Kitara`",
            parse_mode="Markdown")
        return
    if fair_odds <= 1 or my_odds <= 1:
        await update.message.reply_text("Odds must be greater than 1.0 (decimal odds).")
        return

    rest = " ".join(args[2:]).strip()
    sport = "Other"
    if "|" in rest:
        rest, sport_part = rest.rsplit("|", 1)
        rest = rest.strip()
        sport = sport_part.strip().title() or "Other"
    # "Selection (Match)" — same shape as the Bet-Analytix label
    match = ""
    m = re.match(r"^(.*?)\s*\(([^()]*(?:\([^()]*\))?[^()]*)\)\s*$", rest)
    if m and m.group(2):
        selection, match = m.group(1).strip(), m.group(2).strip()
    else:
        selection = rest
    if not selection:
        selection = "Manual entry"

    calc = calculate_ev(fair_odds, my_odds, settings,
                        bank=effective_bank(user_id, settings))
    parsed_manual = {
        "bet": sanitize_name(selection),
        "my_odds": my_odds,
        "alerted_odds": my_odds,
        "fair_odds": fair_odds,
        "match": sanitize_name(match),
        "sport": sport,
        "conservative_fair": None,
        "fair_parts": [],
        "manual": True,
    }
    response = format_response(parsed_manual, calc, settings)
    dup_note, _k, _i, combine_idx = build_duplicate_note(user_id, parsed_manual, calc)
    last_parsed[user_id] = dict(parsed_manual)
    calc_id = save_result(user_id, parsed_manual, calc)
    await safe_reply(update.message, response + (dup_note or ""),
                     reply_markup=track_keyboard(calc_id, combine_idx=combine_idx,
                                                 new_stake=calc.get("stake")))


# ── /risk and /sim ──────────────────────────────────────────────────────────
# Both read only what is already on each bet record, so they work on imported
# history as well as bets tracked live.

def _settled_chronological(user_id):
    """Settled, non-deleted bets oldest first, each with a usable P&L.
    Ordered by _bet_date so an un-normalised import date can't shuffle the
    equity curve (a raw "15/07/2025" string sorts below every "2025-...")."""
    rows = []
    for b in bet_tracker.get(user_id, []):
        # same definition of "settled" compute_period_stats uses, so /risk and
        # /sim report the same turnover and ROI as /summary
        if b.get("result") not in ("Win", "Loss", "Cashout"):
            continue
        p = b.get("pnl")
        if p in ("", None):
            continue
        try:
            rows.append((_bet_date(b) or datetime.min, b, float(p)))
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda r: r[0])
    return rows


def _drawdown_curve(pnls):
    """(max_drawdown, peak_equity, trough_equity, final) over a P&L sequence.
    Drawdown is measured in currency from the running high-water mark — the
    number that actually decides whether a bankroll survives a bad run."""
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    dd_peak = dd_trough = 0.0
    for p in pnls:
        equity += p
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd:
            max_dd = dd
            dd_peak, dd_trough = peak, equity
    return round(max_dd, 2), round(dd_peak, 2), round(dd_trough, 2), round(equity, 2)


def _worst_run(pnls):
    """Largest cumulative loss over any consecutive stretch (Kadane, inverted).
    A losing STREAK counts bets; this counts money, which is what hurts."""
    worst = cur = 0.0
    length = cur_len = 0
    for p in pnls:
        if cur + p < 0:
            cur += p
            cur_len += 1
        else:
            cur, cur_len = 0.0, 0
        if cur < worst:
            worst, length = cur, cur_len
    return round(worst, 2), length


async def cmd_risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/risk — the downside view: drawdown, exposure and losing runs.
    /summary answers "am I winning". This answers "how bad does it get"."""
    user_id = update.message.from_user.id
    settings = get_settings(user_id)
    rows = _settled_chronological(user_id)
    if not rows:
        await update.message.reply_text(
            "No settled bets yet — nothing to measure risk against.")
        return

    pnls = [p for _, _, p in rows]
    staked = sum(b.get("stake", 0) or 0 for _, b, _ in rows)
    max_dd, dd_peak, dd_trough, final = _drawdown_curve(pnls)
    worst_run, worst_len = _worst_run(pnls)

    bank = settings.get("bank", 0)
    sizing = effective_bank(user_id, settings)
    n_pending, pending_stake = pending_stake_total(bet_tracker.get(user_id, []))

    def pct_of_bank(x):
        return ("  (" + str(round(x / bank * 100, 1)) + "% of bank)") if bank else ""

    lines = ["*⚠️ Risk profile* — " + str(len(rows)) + " settled bets", ""]

    lines.append("*Drawdown*")
    lines.append("Worst peak-to-trough: *EUR" + str(round(max_dd)) + "*" + pct_of_bank(max_dd))
    if max_dd > 0:
        lines.append("_from EUR" + str(round(dd_peak)) + " down to EUR" + str(round(dd_trough)) + " cumulative_")
    lines.append("Worst losing run: EUR" + str(round(abs(worst_run)))
                 + " over " + str(worst_len) + " bet" + ("s" if worst_len != 1 else ""))
    lines.append("Net now: " + ("+" if final >= 0 else "") + "EUR" + str(round(final, 2)))

    # longest losing streak, in bets
    seq = [b.get("result") for _, b, _ in rows if b.get("result") in ("Win", "Loss")]
    longest = cur = 0
    cur_now = 0
    for r in seq:
        if r == "Loss":
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0
    for r in reversed(seq):
        if r == "Loss":
            cur_now += 1
        else:
            break
    lines.append("Longest losing streak: " + str(longest) + " bets"
                 + ("  ·  on " + str(cur_now) + " now" if cur_now else ""))

    lines.append("")
    lines.append("*Exposure right now*")
    if n_pending:
        cap = settings.get("max_exposure", 0.20)
        over = bank and pending_stake > bank * cap
        lines.append(str(n_pending) + " open bet" + ("s" if n_pending != 1 else "")
                     + " · EUR" + str(round(pending_stake)) + " at risk" + pct_of_bank(pending_stake))
        if bank:
            lines.append(("🔴 above" if over else "🟢 within") + " your "
                         + str(round(cap * 100)) + "% exposure cap")
    else:
        lines.append("Nothing open. 🟢")

    if bank:
        lines.append("")
        lines.append("*Bankroll*")
        lines.append("Configured EUR" + str(round(bank))
                     + " · sizing off EUR" + str(round(sizing)))
        # a repeat of the worst drawdown, from here
        if max_dd > 0:
            survives = sizing - max_dd
            lines.append("A repeat of the worst drawdown leaves EUR" + str(round(survives))
                         + (" — that is inside your bank." if survives > 0
                            else " — that would wipe the sizing bank."))

    if staked:
        lines.append("")
        lines.append("_Turnover EUR" + str(round(staked)) + " · ROI "
                     + str(round(final / staked * 100, 2)) + "%_")

    await safe_reply(update.message, "\n".join(lines))


# ── /sim ────────────────────────────────────────────────────────────────────
# Only knobs that actually move a replay. max_odds is deliberately absent: it
# tags a bet (HO) but skip_reason() never reads it, so "/sim maxodds 3" would
# have printed an identical line and looked like a finding.
SIM_KNOBS = {
    "kelly": ("kelly", lambda v: v / 100 if v > 1 else v),
    "shrink": ("edge_shrink", lambda v: v / 100 if v > 1 else v),
    "minev": ("min_ev", lambda v: v / 100 if v > 1 else v),
    "minevlow": ("min_ev_low", lambda v: v / 100 if v > 1 else v),
    "maxev": ("max_ev", lambda v: v / 100 if v > 1 else v),
    "skipat": ("highodds_skip_at", float),
    "hiev": ("highodds_min_ev", lambda v: v / 100 if v > 1 else v),
    "maxunits": ("max_units", float),
    "unit": ("unit_size", float),
    "bank": ("bank", float),
}


def _sim_replay(user_id, overrides, flat=None):
    """Re-size every settled bet under `overrides` and replay the results.

    Uses the same calculate_ev() and skip_reason() the live bot uses, fed the
    odds stored on each bet, so the counterfactual is the real rule rather than
    a second implementation. `flat` (a stake amount) replaces Kelly sizing.
    Returns None when nothing in the history can be replayed."""
    settings = dict(get_settings(user_id))
    overrides = dict(overrides)
    # A bank override is passed to calculate_ev as the SIZING bank while
    # settings["bank"] stays at the configured value — that is what makes its
    # unit_autoscale branch fire, so the stake ceiling tracks the hypothetical
    # bank the same way it does live.
    sim_bank = overrides.pop("bank", None)
    settings.update(overrides)
    bank = sim_bank if sim_bank is not None else settings.get("bank", 0)
    rows = _settled_chronological(user_id)

    pnls, n_bet, n_skipped, staked = [], 0, 0, 0.0
    for _, b, actual_pnl in rows:
        my_odds = b.get("my_odds")
        fair = b.get("fair_odds")
        result = b.get("result")
        if not my_odds or not fair or my_odds <= 1:
            continue
        calc = calculate_ev(fair, my_odds, settings,
                            conservative_fair=b.get("conservative_fair"),
                            bank=bank)
        if skip_reason(calc["ev"], my_odds, settings) is not None:
            n_skipped += 1
            continue
        stake = float(flat) if flat is not None else calc["stake"]
        if stake <= 0:
            n_skipped += 1
            continue
        n_bet += 1
        staked += stake
        if result == "Win":
            pnls.append((my_odds - 1) * stake)
        elif result == "Loss":
            pnls.append(-stake)
        else:                                   # Cashout
            # can't re-derive a cashout price; scale the realised result by the
            # change in stake so the bet still contributes something honest
            actual_stake = b.get("stake") or 0
            pnls.append(actual_pnl * (stake / actual_stake) if actual_stake else 0.0)
    if not pnls:
        return None
    max_dd, _, _, final = _drawdown_curve(pnls)
    return {
        "n": n_bet, "skipped": n_skipped, "staked": round(staked, 2),
        "pnl": round(final, 2),
        "roi": round(final / staked * 100, 2) if staked else 0.0,
        "max_dd": max_dd,
        # return per unit of worst drawdown — the only figure that compares
        # fairly across plans that stake different amounts
        "rr": round(final / max_dd, 2) if max_dd > 0 else None,
    }


SIM_CAVEAT = ("\n_Replayed over bets you actually placed, at a fixed bank. "
              "Loosening a filter can't add back bets you never took, so only "
              "tightening shows a real change in which bets are played._")


def _sim_row(label, r, base=None):
    if r is None:
        return label + ": _nothing replayable_"
    rr = ("  ·  return/risk " + str(r["rr"])) if r.get("rr") is not None else ""
    delta = ""
    if base and base.get("rr") is not None and r.get("rr") is not None:
        d = r["rr"] - base["rr"]
        delta = "  (" + ("+" if d >= 0 else "") + str(round(d, 2)) + ")"
    return (label + ": " + ("+" if r["pnl"] >= 0 else "") + "EUR" + str(round(r["pnl"]))
            + " · ROI " + str(r["roi"]) + "% · " + str(r["n"]) + " bets · maxDD EUR"
            + str(round(r["max_dd"])) + rr + delta)


async def cmd_sim(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/sim — replay your settled history under different settings.

    /sim              — your current settings vs a few standard alternatives
    /sim kelly 0.25   — one knob changed
    /sim minev 8 skipat 4   — several at once
    /sim flat 10      — flat EUR10 stakes instead of Kelly
    Same sizing and skip rules the live bot uses, so the comparison is honest.
    Past results are a small sample — treat a difference smaller than the
    drawdown as noise."""
    user_id = update.message.from_user.id
    args = [a.lower() for a in (context.args or [])]
    settings = get_settings(user_id)
    if not settings.get("bank"):
        await update.message.reply_text(
            "Set a bankroll first with /bank — sizing can't be replayed without one.")
        return

    base = _sim_replay(user_id, {})
    if base is None:
        await update.message.reply_text(
            "Not enough settled history to replay yet — bets need stored odds and a result.")
        return

    # ── no args: current settings against a standard menu of alternatives ──
    if not args:
        cur_kelly = settings.get("kelly", 0.5)
        lines = ["*🧪 Settings replay* — " + str(base["n"]) + " replayable bets", "",
                 _sim_row("*Now* (kelly " + str(cur_kelly) + ")", base), ""]
        for k in (0.25, 0.35, 0.5, 0.75, 1.0):
            if abs(k - cur_kelly) < 1e-9:
                continue
            lines.append(_sim_row("kelly " + str(k), _sim_replay(user_id, {"kelly": k}), base))
        lines.append("")
        for mev in (0.03, 0.05, 0.08):
            lines.append(_sim_row("min EV " + str(round(mev * 100)) + "%",
                                  _sim_replay(user_id, {"min_ev": mev}), base))
        lines.append("")
        lines.append(_sim_row("flat EUR" + str(round(settings.get("unit_size", 10) or 10)),
                              _sim_replay(user_id, {}, flat=settings.get("unit_size", 10) or 10), base))
        lines.append("")
        lines.append("_Try `/sim kelly 0.25`, `/sim minev 8`, `/sim flat 10`. "
                     "Compare on return/risk, not P&L._")
        lines.append(SIM_CAVEAT)
        await safe_reply(update.message, "\n".join(lines))
        return

    # ── explicit knobs ────────────────────────────────────────────────────
    overrides, flat, labels, bad = {}, None, [], []
    i = 0
    while i < len(args) - 1:
        knob, raw = args[i], args[i + 1]
        try:
            val = float(raw.replace(",", "."))
        except ValueError:
            bad.append(knob)
            i += 2
            continue
        if knob == "flat":
            flat = val
            labels.append("flat EUR" + str(round(val)))
        elif knob in SIM_KNOBS:
            key, conv = SIM_KNOBS[knob]
            overrides[key] = conv(val)
            labels.append(knob + " " + str(raw))
        else:
            bad.append(knob)
        i += 2

    if not overrides and flat is None:
        await update.message.reply_text(
            "Usage: `/sim kelly 0.25`, `/sim minev 8 skipat 4`, `/sim flat 10`.\n"
            "Knobs: " + ", ".join(sorted(SIM_KNOBS)) + ", flat.",
            parse_mode="Markdown")
        return

    alt = _sim_replay(user_id, overrides, flat=flat)
    label = " · ".join(labels)
    lines = ["*🧪 Settings replay*", "",
             _sim_row("*Now*", base), _sim_row("*" + label + "*", alt, base), ""]
    if alt:
        moved = alt["n"] - base["n"]
        if moved:
            lines.append(("Bets " + ("added: +" if moved > 0 else "dropped: ")
                          + str(moved)) + "  ·  " + str(alt["skipped"]) + " filtered out")
        # judge on return-per-drawdown, not raw P&L: a plan that stakes less
        # earns less by construction and would always look worse
        if base.get("rr") is not None and alt.get("rr") is not None:
            d = alt["rr"] - base["rr"]
            if abs(d) < 0.15:
                lines.append("_Same return for the risk taken — this sample "
                             "can't tell the two apart._")
            elif d > 0:
                lines.append("_More return per unit of drawdown. One sample, "
                             "and the past can't promise the future._")
            else:
                lines.append("_Less return per unit of drawdown._")
        lines.append(SIM_CAVEAT)
    if bad:
        lines.append("\n_Ignored: " + ", ".join(bad) + "_")
    await safe_reply(update.message, "\n".join(lines))



EVCLV_PAGE_SIZE = 15


def _evclv_pairs(user_id):
    """Bets carrying BOTH a stated EV and a realized CLV, newest first.
    Soft-deleted bets are dropped the same way /bets and the period stats drop
    them, so this list and its aggregates agree with the rest of the bot."""
    pairs = [b for b in bet_tracker.get(user_id, [])
             if b.get("result") != "Deleted"
             and b.get("clv_pct") is not None and b.get("ev_pct") is not None]
    # sort on the parsed date, not the raw string: an un-normalised import date
    # ("15/07/2025 20:00") sorts below every "2025-..." under string compare and
    # would push genuinely recent bets off the first page.
    pairs.sort(key=lambda b: _bet_date(b) or datetime.min, reverse=True)
    return pairs


def _evclv_line(b):
    """One row: the claim, what the market actually gave, and how much survived."""
    stated = b["ev_pct"]
    real = b["clv_pct"]
    # survival only means something against a positive claim
    if stated > 0:
        surv = real / stated * 100
        mark = "✅" if surv >= 90 else ("➖" if surv >= 50 else "❌")
        surv_txt = str(round(surv)) + "%"
    else:
        mark = "➖"
        surv_txt = "n/a"
    name = str(b.get("bet", ""))[:22]
    return (mark + " `" + name.ljust(22) + "` "
            + ("+" if stated >= 0 else "") + str(round(stated, 1)) + "% → "
            + ("+" if real >= 0 else "") + str(round(real, 1)) + "%  (" + surv_txt + ")")


def _evclv_summary_lines(pairs):
    """Aggregates over the FULL paired set, never just the page on screen."""
    pos = [b for b in pairs if b["ev_pct"] > 0]
    if not pos:
        return ["_No bet with a positive stated EV yet, so there is nothing to "
                "hold the claim against._"]
    tot_stated = sum(b["ev_pct"] for b in pos)
    tot_real = sum(b["clv_pct"] for b in pos)
    ratio = (tot_real / tot_stated * 100) if tot_stated else 0
    held = sum(1 for b in pos if b["clv_pct"] >= b["ev_pct"] * 0.9)
    died = sum(1 for b in pos if b["clv_pct"] <= 0)
    lines = [
        "*Across all " + str(len(pos)) + " with a positive claim:*",
        "Avg stated " + str(round(statistics.mean(b["ev_pct"] for b in pos), 2))
        + "% → avg realized "
        + str(round(statistics.mean(b["clv_pct"] for b in pos), 2)) + "%",
        "Survival ratio: *" + str(round(ratio)) + "%* of claimed EV showed up as CLV",
        "Held up (≥90%): " + str(held) + " · Went negative: " + str(died),
    ]
    if len(pos) >= 8:
        xs = [b["ev_pct"] for b in pos]
        ys = [b["clv_pct"] for b in pos]
        mx, my = statistics.mean(xs), statistics.mean(ys)
        sx, sy = statistics.stdev(xs), statistics.stdev(ys)
        if sx > 0 and sy > 0:
            # stdev above is the sample one (n-1), so the covariance needs the
            # same denominator; dividing by n understated r by (n-1)/n and could
            # trip the "weak" label on a claim that ranks bets perfectly well.
            r = (sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                 / ((len(xs) - 1) * sx * sy))
            lines.append("Correlation claim↔realized: r=" + str(round(r, 2))
                         + (" (claim ranks bets weakly)" if abs(r) < 0.4 else ""))
    return lines


def _evclv_page_text(pairs, page, total_pages):
    """One page of rows, hard-capped under Telegram's message limit."""
    chunk = pairs[page * EVCLV_PAGE_SIZE:(page + 1) * EVCLV_PAGE_SIZE]
    header = ("*Stated EV vs realized CLV* — " + str(len(pairs))
              + " paired bet" + ("s" if len(pairs) != 1 else ""))
    if total_pages > 1:
        header += "  (page " + str(page + 1) + "/" + str(total_pages) + ")"
    body = [_evclv_line(b) for b in chunk] or ["_nothing on this page_"]
    text = header + "\n\n" + "\n".join(body)
    if len(text) > TELEGRAM_TEXT_LIMIT:
        text = text[:TELEGRAM_TEXT_LIMIT - 20] + "\n…(truncated)"
    return text


def _evclv_summary_text(pairs):
    return "*\U0001f4ca EV claim vs. reality*\n\n" + "\n".join(_evclv_summary_lines(pairs))


def _evclv_keyboard(page, total_pages, view="list"):
    if view == "summary":
        return InlineKeyboardMarkup(
            [[InlineKeyboardButton("« Back to list", callback_data="evclv_list_0")]])
    rows = []
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("« Prev", callback_data="evclv_list_" + str(page - 1)))
        nav.append(InlineKeyboardButton("Page " + str(page + 1) + "/" + str(total_pages),
                                        callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton("Next »", callback_data="evclv_list_" + str(page + 1)))
        rows.append(nav)
    rows.append([InlineKeyboardButton("\U0001f4ca Summary", callback_data="evclv_summary")])
    return InlineKeyboardMarkup(rows)


def _evclv_total_pages(pairs):
    return max(1, -(-len(pairs) // EVCLV_PAGE_SIZE))  # ceil division


EVCLV_EMPTY = ("No bets yet with both a stated EV and a closing price.\n"
               "Use /clv to add closing odds to settled bets — once a bet has both, "
               "it shows up here.")


async def cmd_evclv(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/evclv — bets that have BOTH a stated EV and a realized CLV, newest
    first, so the claim can be read against what the market gave. Paged like
    /bets, with the aggregates behind a Summary button; `/evclv 3` opens page 3."""
    user_id = update.message.from_user.id
    pairs = _evclv_pairs(user_id)
    if not pairs:
        await update.message.reply_text(EVCLV_EMPTY)
        return

    total_pages = _evclv_total_pages(pairs)
    try:
        page = int(context.args[0]) - 1 if context.args else 0
    except ValueError:
        page = 0
    page = max(0, min(page, total_pages - 1))
    await safe_reply(update.message, _evclv_page_text(pairs, page, total_pages),
                     reply_markup=_evclv_keyboard(page, total_pages))


async def on_evclv_nav(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Page navigation and the summary toggle for /evclv."""
    query = update.callback_query
    await query.answer()
    pairs = _evclv_pairs(query.from_user.id)
    if not pairs:
        await _safe_edit(query, EVCLV_EMPTY)
        return
    total_pages = _evclv_total_pages(pairs)

    if query.data == "evclv_summary":
        await _safe_edit(query, _evclv_summary_text(pairs),
                         reply_markup=_evclv_keyboard(0, total_pages, view="summary"))
        return

    page = max(0, min(int(query.data.rsplit("_", 1)[1]), total_pages - 1))
    await _safe_edit(query, _evclv_page_text(pairs, page, total_pages),
                     reply_markup=_evclv_keyboard(page, total_pages))


def _clv_queue(user_id):
    """Bets still needing a closing price, in the same order the menu lists
    them (most recent first), minus anything skipped during this run."""
    bets = bet_tracker.get(user_id, [])
    skipped = clv_skipped.get(user_id, set())
    return [i for i in reversed(range(len(bets)))
            if needs_clv(bets[i]) and i not in skipped]


def _clv_next_index(user_id):
    q = _clv_queue(user_id)
    return q[0] if q else None


def _clv_prompt_text(b, remaining):
    """The 'send me the closing price' prompt for one bet."""
    stated = b.get("ev_pct")
    ev_hint = ""
    if stated is not None and b.get("my_odds"):
        # the closing price at which realized CLV would exactly equal the claim
        target = b["my_odds"] / (1 + stated / 100.0)
        ev_hint = ("\nAlert claimed *" + ("+" if stated >= 0 else "") + str(round(stated, 2))
                   + "% EV* \u2014 that needs a close of ~" + str(round(target, 3)) + " to hold up.")
    left = ("  ·  " + str(remaining) + " left") if remaining > 1 else "  ·  last one"
    return (RESULT_EMOJI.get(b.get("result"), "") + " *" + b.get("bet", "") + "* @ "
            + str(b.get("my_odds", "")) + left + "\n"
            + (b.get("match", "") + "\n" if b.get("match") else "")
            + ev_hint
            + "\n\nSend the *closing odds* for this selection (e.g. `1.85`), or `cancel`.")


def _clv_prompt_keyboard(idx, page):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("\u23ed Skip", callback_data="clvskip_" + str(idx) + "_" + str(page)),
        InlineKeyboardButton("\U0001f4cb Menu", callback_data="clvpage_" + str(page)),
    ]])


async def _clv_arm_next(message, user_id, page):
    """Arm the next bet in the queue and send its prompt. This is what makes a
    run of closing prices a straight sequence of numbers: fill one in and the
    next is already waiting, no tap in between. Returns True if one was armed."""
    idx = _clv_next_index(user_id)
    if idx is None:
        awaiting_clv.pop(user_id, None)
        skipped = len(clv_skipped.get(user_id, set()))
        clv_skipped.pop(user_id, None)
        await message.reply_text(
            "That was the last one \u2705"
            + ("\n" + str(skipped) + " skipped \u2014 /clv to come back to them." if skipped else ""))
        return False
    b = bet_tracker[user_id][idx]
    awaiting_clv[user_id] = (idx, page)
    await safe_reply(message, _clv_prompt_text(b, len(_clv_queue(user_id))),
                     reply_markup=_clv_prompt_keyboard(idx, page))
    return True


async def cmd_clv(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/clv — menu of settled bets still missing a closing price.
    /clv 12 1.85 — set bet #12's closing odds directly."""
    user_id = update.message.from_user.id
    args = context.args or []
    # direct form: /clv <bet#> <closing odds>
    if len(args) >= 2:
        try:
            idx = int(args[0]) - 1
            closing = float(args[1].replace(",", "."))
        except ValueError:
            await update.message.reply_text("Usage: `/clv 12 1.85` (bet number, closing odds)",
                                            parse_mode="Markdown")
            return
        await _apply_clv(update.message, user_id, idx, closing)
        return

    clv_skipped.pop(user_id, None)      # a fresh run — nothing skipped yet
    kb, total, page, total_pages = build_clv_keyboard(user_id)
    if kb is None:
        await update.message.reply_text(
            "Nothing to fill in — every settled bet is either exported or already has a closing price. \u2705")
        return
    await update.message.reply_text(
        "*\U0001f4ca Add closing odds* — " + str(total) + " settled bet"
        + ("s" if total != 1 else "") + " not yet exported\n"
        "Tap one, then send its closing price — the next bet is armed automatically, "
        "so you can just keep sending prices.",
        parse_mode="Markdown", reply_markup=kb)


async def on_clv_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    awaiting_clv.pop(query.from_user.id, None)
    page = int(query.data.split("_")[1])
    _ = clv_skipped.setdefault(query.from_user.id, set())   # keep this run's skips
    kb, total, page, total_pages = build_clv_keyboard(query.from_user.id, page)
    if kb is None:
        await query.edit_message_text("Nothing to fill in — every settled bet is either exported or already has a closing price. \u2705")
        return
    await query.edit_message_text(
        "*\U0001f4ca Add closing odds* — " + str(total) + " not yet exported\n"
        "Tap one, then send its closing price.",
        parse_mode="Markdown", reply_markup=kb)


async def on_clv_select(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """A bet was tapped — arm the 'send me the closing price' prompt."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    _, idx_str, page_str = query.data.split("_")
    idx = int(idx_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return
    b = bets[idx]
    add_flow.pop(user_id, None)
    awaiting_cashout.pop(user_id, None)
    page = int(page_str)
    # tapping a specific bet un-skips it — the user just asked for it by name
    clv_skipped.get(user_id, set()).discard(idx)
    awaiting_clv[user_id] = (idx, page)
    await safe_reply(query.message, _clv_prompt_text(b, len(_clv_queue(user_id))),
                     reply_markup=_clv_prompt_keyboard(idx, page))


async def on_clv_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Skip button — park this bet for the rest of the run and arm the next.
    Skipped bets stay in /clv; they just stop interrupting the sequence."""
    query = update.callback_query
    await query.answer("Skipped")
    user_id = query.from_user.id
    _, idx_str, page_str = query.data.split("_")
    clv_skipped.setdefault(user_id, set()).add(int(idx_str))
    awaiting_clv.pop(user_id, None)
    await _clv_arm_next(query.message, user_id, int(page_str))


async def _apply_clv(message, user_id, idx, closing):
    """Store the closing price on a bet, compute CLV, and re-queue it for
    export so Bet-Analytix picks the value up on the next /export."""
    bets = bet_tracker.get(user_id, [])
    if idx < 0 or idx >= len(bets):
        await message.reply_text("Bet not found — check the number in /bets.")
        return
    b = bets[idx]
    if closing <= 1.0:
        await message.reply_text("That doesn't look like decimal odds — send e.g. `1.85`.",
                                 parse_mode="Markdown")
        return
    b["closing_odds"] = closing
    b["clv_pct"] = (b.get("my_odds", 0) / closing - 1) * 100
    already_exported = bool(b.get("exported"))
    if not already_exported:
        # not in Bet-Analytix yet — it'll carry the closing price when it goes
        b["exported"] = False
    persist_tracker()
    clv = b["clv_pct"]
    verdict = "\u2705 beat the close" if clv > 0 else ("\u2796 matched the close" if abs(clv) < 0.05
                                                      else "\u274c closed better")
    # Compare what the alert CLAIMED against what the market actually gave.
    # This is the per-bet view of the survival ratio (~0.68 historically):
    # the scanner's EV is systematically optimistic, which is exactly why
    # stakes are sized off a shrunk edge rather than the raw claim.
    ev_line = ""
    stated = b.get("ev_pct")
    if stated is not None:
        delta = clv - stated
        if stated > 0:
            survived = clv / stated
            if survived >= 0.9:
                read = "held up"
            elif survived >= 0.5:
                read = "partly survived"
            elif survived > 0:
                read = "mostly evaporated"
            else:
                read = "didn't survive"
            ev_line = ("\nStated EV *" + ("+" if stated >= 0 else "") + str(round(stated, 2))
                       + "%* \u2192 realized *" + ("+" if clv >= 0 else "") + str(round(clv, 2))
                       + "%*  (" + str(round(survived * 100)) + "% " + read + ", "
                       + ("+" if delta >= 0 else "") + str(round(delta, 2)) + "pp)")
        else:
            ev_line = ("\nStated EV *" + str(round(stated, 2)) + "%* \u2192 realized *"
                       + ("+" if clv >= 0 else "") + str(round(clv, 2)) + "%*  ("
                       + ("+" if delta >= 0 else "") + str(round(delta, 2)) + "pp)")

    # Running survival ratio across every bet that has BOTH figures, so the
    # single-bet number above is readable against your own baseline.
    paired = [x for x in bets
              if x.get("clv_pct") is not None and x.get("ev_pct") is not None
              and x.get("ev_pct") > 0]
    ratio_line = ""
    if len(paired) >= 5:
        tot_stated = sum(x["ev_pct"] for x in paired)
        tot_real = sum(x["clv_pct"] for x in paired)
        if tot_stated > 0:
            ratio = tot_real / tot_stated
            ratio_line = ("\n_Across " + str(len(paired)) + " bets with both: "
                          + str(round(ratio * 100)) + "% of claimed EV has shown up as CLV._")

    tail = ("\n\n_Already exported — saved here for the bot's stats. Set the closing "
            "odds in Bet-Analytix directly so it isn't sent again._"
            if already_exported else
            "\n\n_Queued for your next /export, so Bet-Analytix gets it too._")
    await message.reply_text(
        "#" + str(idx + 1) + " " + b.get("bet", "") + " @ " + str(b.get("my_odds", ""))
        + "\nClosing: " + str(closing) + "  \u2192  CLV *" + ("+" if clv >= 0 else "")
        + str(round(clv, 2)) + "%* " + verdict
        + ev_line + ratio_line + tail,
        parse_mode="Markdown")


async def cmd_pending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/pending — open bets. `/pending overdue` (or `/pending old`) jumps
    straight to the ones whose match should already have finished."""
    user_id = update.message.from_user.id
    arg = (context.args[0].lower() if context.args else "")
    only = arg in ("overdue", "old", "stale")
    kb, total, page, total_pages, n_overdue = build_pending_keyboard(
        user_id, page=0, only_overdue=only)
    if kb is None:
        await update.message.reply_text(
            "No overdue bets — everything pending is still in play. 🎉" if only
            else "No pending bets 🎉")
        return
    if only:
        stake = sum(b.get("stake", 0) for _, b, _ in overdue_pending(user_id))
        header = ("\u23f0 *" + str(total) + " overdue bet" + ("s" if total != 1 else "")
                  + "* — kicked off over " + str(OVERDUE_AFTER_MIN // 60)
                  + "h ago, EUR" + str(round(stake, 2)) + " still unsettled.\n"
                  "Oldest first. Tap to set a result:")
    else:
        _, pending_stake = pending_stake_total(bet_tracker.get(user_id, []))
        header = ("EUR" + str(round(pending_stake, 2)) + " pending across " + str(total)
                  + " bet" + ("s" if total != 1 else ""))
        if n_overdue:
            header += "  ·  \u23f0 " + str(n_overdue) + " overdue"
        header += "\nTap a bet to set its result:"
    await update.message.reply_text(header, parse_mode="Markdown", reply_markup=kb)


async def on_pending_page(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles both pendpage_N (all pending) and overpage_N (overdue only)."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    only = query.data.startswith("overpage_")
    page = int(query.data.split("_")[1])
    kb, total, page, total_pages, n_overdue = build_pending_keyboard(
        user_id, page=page, only_overdue=only)
    if not kb:
        await query.edit_message_text(
            "No overdue bets — everything pending is still in play. 🎉" if only
            else "No pending bets 🎉")
        return
    if only:
        stake = sum(b.get("stake", 0) for _, b, _ in overdue_pending(user_id))
        text = ("⏰ " + str(total) + " overdue bet" + ("s" if total != 1 else "")
                + " — kicked off over " + str(OVERDUE_AFTER_MIN // 60) + "h ago, EUR"
                + str(round(stake, 2)) + " unsettled.\nOldest first. Tap to set a result:")
    else:
        text = "Tap a bet to set its result:"
        if n_overdue:
            text = ("⏰ " + str(n_overdue) + " of these should already be settled.\n"
                    + text)
    await query.edit_message_text(text, reply_markup=kb)


async def on_select_bet(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    # Returning to the bet view also serves as the Cancel target for the
    # cashout-amount prompt — clear any armed cashout state so the next
    # message isn't swallowed as an amount.
    awaiting_cashout.pop(user_id, None)
    _, idx_str, page_str = query.data.split("_")
    idx, page = int(idx_str), int(page_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return
    b = bets[idx]
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Win", callback_data="res_" + str(idx) + "_W_" + str(page)),
            InlineKeyboardButton("❌ Loss", callback_data="res_" + str(idx) + "_L_" + str(page)),
            InlineKeyboardButton("➖ Void", callback_data="res_" + str(idx) + "_V_" + str(page)),
        ],
        [InlineKeyboardButton("💰 Cashout", callback_data="cashask_" + str(idx) + "_" + str(page))],
        [InlineKeyboardButton("🗑️ Delete (tracked by mistake)", callback_data="delask_" + str(idx) + "_" + str(page))],
        [InlineKeyboardButton("« Back", callback_data="pendpage_" + str(page))],
    ])
    await query.edit_message_text(
        bet_label(b, idx=idx, max_len=80) + "\n"
        "Stake: EUR" + str(b["stake"]) + " | EV: " + str(round(b.get("ev_pct", 0), 2)) + "%\n\n"
        "Result?",
        reply_markup=kb
    )


async def on_cashout_ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    _, idx_str, page_str = query.data.split("_")
    idx, page = int(idx_str), int(page_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return
    b = bets[idx]
    add_flow.pop(user_id, None)
    awaiting_clv.pop(user_id, None)
    awaiting_cashout[user_id] = idx
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("« Cancel", callback_data="selbet_" + str(idx) + "_" + str(page))]])
    await query.edit_message_text(
        bet_label(b, idx=idx, max_len=80) + "\n"
        "Stake: EUR" + str(b["stake"]) + "\n\n"
        "Reply with the amount you cashed out for (e.g. 33.50). "
        "Send the full payout you received, not your profit — €" + str(b["stake"]) +
        " back means breakeven.",
        reply_markup=kb
    )


async def on_delete_ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    _, idx_str, page_str = query.data.split("_")
    idx, page = int(idx_str), int(page_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return
    b = bets[idx]
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚠️ Yes, delete it", callback_data="delyes_" + str(idx) + "_" + str(page)),
            InlineKeyboardButton("« Cancel", callback_data="selbet_" + str(idx) + "_" + str(page)),
        ],
    ])
    await query.edit_message_text(
        "Delete " + bet_label(b, idx=idx, max_len=80) + "?\n\n"
        "This removes it from /bets and /pending. It won't be exported to Bet-Analytix.",
        reply_markup=kb
    )


async def on_delete_confirmed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    _, idx_str, page_str = query.data.split("_")
    idx, page = int(idx_str), int(page_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return
    b = bets[idx]
    b["result"] = "Deleted"
    b["exported"] = True  # belt-and-suspenders: never pick this up in an export
    persist_tracker()

    header = "🗑️ Deleted " + bet_label(b, idx=idx, max_len=80) + "\n\n"
    kb, total, page, total_pages, _ = build_pending_keyboard(user_id, page=page)
    if kb:
        await query.edit_message_text(header + "Tap the next one:", reply_markup=kb)
    else:
        await query.edit_message_text(header + "No more pending bets 🎉")


async def on_set_result_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    _, idx_str, code, page_str = query.data.split("_")
    idx, page = int(idx_str), int(page_str)
    bets = bet_tracker.get(user_id, [])
    if idx >= len(bets):
        await query.edit_message_text("Bet not found — it may have been removed.")
        return

    result_map = {"W": "Win", "L": "Loss", "V": "Void"}
    result_label = result_map[code]
    b = bets[idx]
    b["result"] = result_label
    b["exported"] = False
    if result_label == "Win":
        b["pnl"] = round((b["my_odds"] - 1) * b["stake"], 2)
    elif result_label == "Loss":
        b["pnl"] = -b["stake"]
    else:
        b["pnl"] = 0
    persist_tracker()

    header = "#" + str(idx + 1) + " marked " + result_label + " | P&L: EUR" + str(b["pnl"]) + "\n\n"
    # Offer to add the closing price right here — saves a separate trip
    # through /clv for the common case of settling then wanting CLV on it.
    # Void bets are skipped: nothing was at risk, so CLV isn't meaningful.
    clv_row = []
    if result_label in ("Win", "Loss") and not b.get("closing_odds"):
        clv_row = [[InlineKeyboardButton("\U0001f4ca Add closing odds for this bet",
                                         callback_data="clvbet_" + str(idx) + "_" + str(page))]]
    kb, total, page, total_pages, _ = build_pending_keyboard(user_id, page=page)
    if kb:
        merged = InlineKeyboardMarkup(clv_row + list(kb.inline_keyboard))
        await query.edit_message_text(header + "Tap the next one:", reply_markup=merged)
    elif clv_row:
        await query.edit_message_text(header + "No more pending bets \U0001f389",
                                      reply_markup=InlineKeyboardMarkup(clv_row))
    else:
        await query.edit_message_text(header + "No more pending bets \U0001f389")


async def cmd_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Sends search results as a regular persisted message (not an inline
    keyboard flow) so they stay in chat history and Telegram's own search
    can find them later. Searches bet selection, fixture, and result."""
    user_id = update.message.from_user.id
    bets = bet_tracker.get(user_id, [])

    if not context.args:
        await update.message.reply_text(
            "Usage: `/search claypole` — searches by team name, selection, or result (win/loss).\n"
            "Results are sent as a regular message so you can find them again with Telegram search.",
            parse_mode="Markdown"
        )
        return

    query = " ".join(context.args).strip().lower()

    # `/search overdue` — pending bets whose match should have finished
    if query in ("overdue", "old", "stale"):
        od = overdue_pending(user_id)
        if not od:
            await update.message.reply_text("No overdue bets — everything pending is still in play. 🎉")
            return
        lines = ["*⏰ " + str(len(od)) + " overdue bet" + ("s" if len(od) != 1 else "") + "*",
                 "_Kicked off over " + str(OVERDUE_AFTER_MIN // 60) + "h ago and still unsettled._", ""]
        for i, b, mins in od:
            lines.append("#" + str(i + 1) + " " + str(b.get("bet", "")) + " @ "
                         + str(b.get("my_odds", "")) + " · EUR" + str(round(b.get("stake", 0)))
                         + "\n     " + str(b.get("match", "")) + " — KO " + _ago(mins))
        lines.append("\nSettle them from 📊 Pending → ⏰ Overdue.")
        await update.message.reply_text("\n".join(lines), parse_mode="Markdown")
        return

    matches = []
    for i, b in enumerate(bets, 1):
        if b.get("result") == "Deleted":
            continue
        searchable = " ".join([
            b.get("bet", ""),
            b.get("match", ""),
            b.get("result", ""),
            b.get("sport", ""),
            b.get("league", ""),
        ]).lower()
        if query in searchable:
            matches.append((i, b))

    if not matches:
        await update.message.reply_text(f'No bets found for "{query}".')
        return

    _RESULT_EMOJI = {"Win": "✅", "Loss": "❌", "Void": "➖", "Cashout": "💰", "Pending": "⏳"}
    cards = []
    for i, b in matches[:50]:  # cap at 50 to stay under Telegram's limit
        result = b.get("result", "Pending")
        emoji = _RESULT_EMOJI.get(result, "•")
        stake = b.get("stake", "?")
        pnl = b.get("pnl", "")
        pnl_str = ""
        if pnl not in ("", None):
            try:
                pnl_val = float(pnl)
                sign = "+" if pnl_val >= 0 else ""
                pnl_str = f"  *{sign}{pnl_val}*"
            except (ValueError, TypeError):
                pass
        line1 = bet_label(b, idx=i - 1, max_len=90, show_match=False)
        line2 = f"   EUR{stake}  {emoji}{pnl_str}".rstrip()
        cards.append(line1 + "\n" + line2)

    header = f'🔍 *"{query}"* — {len(matches)} bet{"s" if len(matches) != 1 else ""} found'
    if len(matches) > 50:
        header += " (showing first 50)"

    # Send as a plain persisted message — this is what makes it searchable
    # in Telegram later, unlike the /bets inline keyboard flow which edits
    # one message and leaves no searchable history
    body = "\n\n".join(cards)
    full = header + "\n\n" + body

    # Split if the result set is large
    MAX_CHARS = 3800
    if len(full) <= MAX_CHARS:
        await update.message.reply_text(full, parse_mode="Markdown")
    else:
        chunks, current = [], header + "\n\n"
        for card in cards:
            candidate = current + card + "\n\n"
            if len(candidate) > MAX_CHARS:
                await update.message.reply_text(current.rstrip(), parse_mode="Markdown")
                current = card + "\n\n"
            else:
                current = candidate
        if current.strip():
            await update.message.reply_text(current.rstrip(), parse_mode="Markdown")


BETS_PAGE_SIZE_PENDING = 12
BETS_PAGE_SIZE_FINAL = 15
TELEGRAM_TEXT_LIMIT = 3900        # hard safety below Telegram's 4096


def _bets_line(idx, b):
    """One compact display line per bet."""
    emoji = SPORT_EMOJI_BY_NAME.get(b.get("sport", "Other"), "🎲")
    res = b.get("result", "Pending")
    icon = {"Win": "✅", "Loss": "❌", "Void": "➖", "Cashout": "💰", "Pending": "⏳"}.get(res, "⏳")
    sel = str(b.get("bet", ""))[:28]
    odds = b.get("my_odds", "")
    stake = b.get("stake", 0)
    pnl = b.get("pnl", "")
    tail = ""
    if res not in ("Pending", None) and pnl not in ("", None):
        try:
            p = float(pnl)
            tail = "  " + ("+" if p > 0 else "") + str(round(p, 2))
        except (TypeError, ValueError):
            pass
    match = str(b.get("match", ""))[:34]
    line = ("#" + str(idx) + " " + icon + emoji + " " + sel + " @" + str(odds)
            + " · " + str(round(stake)) + tail)
    if match:
        line += "\n     " + match
    return line


def _bets_data(user_id):
    """(pending, finalized, total_pnl, deleted_count) where pending/finalized
    are lists of (bet, display_line) in original numbering order."""
    pending, finalized = [], []
    total_pnl = 0.0
    deleted = 0
    for i, b in enumerate(bet_tracker.get(user_id, []), 1):
        res = b.get("result", "Pending")
        if res == "Deleted":
            deleted += 1
            continue
        line = _bets_line(i, b)
        if res in ("Pending", None):
            pending.append((b, line))
        else:
            finalized.append((b, line))
            try:
                total_pnl += float(b.get("pnl") or 0)
            except (TypeError, ValueError):
                pass
    return pending, finalized, round(total_pnl, 2), deleted


def _available_months(finalized):
    months = set()
    for b, _ in finalized:
        try:
            dt = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
            months.add((dt.year, dt.month))
        except ValueError:
            pass
    return sorted(months)


def _filter_by_month(finalized, year, month):
    out = []
    for b, line in finalized:
        try:
            dt = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        if dt.year == year and dt.month == month:
            out.append((b, line))
    return out


def _bets_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏳ Pending", callback_data="bets_sec_pending_all_0"),
         InlineKeyboardButton("✅ Finalized", callback_data="bets_sec_final_all_0")],
        [InlineKeyboardButton("📅 By month", callback_data="bets_months")],
    ])


def _month_picker_keyboard(finalized):
    rows, row = [], []
    for (y, m) in reversed(_available_months(finalized)):
        label = datetime(y, m, 1).strftime("%b %Y")
        row.append(InlineKeyboardButton(label, callback_data="bets_sec_final_%04d%02d_0" % (y, m)))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton("« Back", callback_data="bets_menu")])
    return InlineKeyboardMarkup(rows)


def _bets_page_keyboard(section, month_key, page, total_pages, has_months=False):
    nav = []
    base = "bets_sec_" + section + "_" + month_key + "_"
    if page > 0:
        nav.append(InlineKeyboardButton("‹ Prev", callback_data=base + str(page - 1)))
    if total_pages > 1:
        nav.append(InlineKeyboardButton(str(page + 1) + "/" + str(total_pages), callback_data="bets_menu"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ›", callback_data=base + str(page + 1)))
    rows = [nav] if nav else []
    bottom = [InlineKeyboardButton("« Menu", callback_data="bets_menu")]
    if section == "final" and has_months:
        bottom.append(InlineKeyboardButton("📅 Months", callback_data="bets_months"))
    rows.append(bottom)
    return InlineKeyboardMarkup(rows)


def _bets_page_text(lines, section, month_key, page, total_pages, total_pnl=None,
                    deleted_count=0, pending_n=0, pending_stake=0.0, month_label=""):
    """Page body, hard-capped under Telegram's message limit."""
    if section == "pending":
        header = "*⏳ Pending bets*"
        if pending_n:
            header += "  — EUR" + str(round(pending_stake, 2)) + " at risk"
    else:
        header = "*✅ Finalized bets*" + ((" — " + month_label) if month_label else "")
        if total_pnl is not None:
            header += "  · net " + ("+" if total_pnl > 0 else "") + "EUR" + str(total_pnl)
    if total_pages > 1:
        header += "  (page " + str(page + 1) + "/" + str(total_pages) + ")"

    page_size = BETS_PAGE_SIZE_PENDING if section == "pending" else BETS_PAGE_SIZE_FINAL
    chunk = lines[page * page_size:(page + 1) * page_size]
    if not chunk:
        chunk = ["_nothing here_"]
    body = "\n\n".join(chunk)
    text = header + "\n\n" + body
    # never exceed Telegram's limit even with long team names
    if len(text) > TELEGRAM_TEXT_LIMIT:
        text = text[:TELEGRAM_TEXT_LIMIT - 20] + "\n…(truncated)"
    return text


async def _safe_edit(query, text, reply_markup=None):
    """edit_message_text that survives Markdown-breaking characters in team
    names (underscores etc.): falls back to plain text instead of dying."""
    try:
        await query.edit_message_text(text, parse_mode="Markdown", reply_markup=reply_markup)
    except Exception:
        try:
            await query.edit_message_text(text.replace("*", "").replace("_", " "),
                                          reply_markup=reply_markup)
        except Exception:
            pass


async def cmd_bets(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("No tracked bets yet.")
        return

    pending, finalized, total_pnl, deleted_count = _bets_data(user_id)
    pending_n, pending_stake = pending_stake_total(bet_tracker[user_id])

    summary = (
        f"*📋 My Bets*\n\n"
        f"⏳ Pending: *{len(pending)}* bet{'s' if len(pending) != 1 else ''}"
        + (f" — EUR{round(pending_stake, 2)} at risk" if pending_n else "") + "\n"
        f"✅ Finalized: *{len(finalized)}* bet{'s' if len(finalized) != 1 else ''}"
        + (f" — EUR{total_pnl} net P&L" if finalized else "")
    )
    await update.message.reply_text(
        summary,
        parse_mode="Markdown",
        reply_markup=_bets_menu_keyboard()
    )


async def on_bets_nav(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles all /bets interactive navigation: menu, month picker, section + page."""
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    pending, finalized, total_pnl, deleted_count = _bets_data(user_id)
    pending_n, pending_stake = pending_stake_total(bet_tracker.get(user_id, []))

    # ── Main menu ──────────────────────────────────────────────────────────────
    if data == "bets_menu":
        summary = (
            f"*📋 My Bets*\n\n"
            f"⏳ Pending: *{len(pending)}* bet{'s' if len(pending) != 1 else ''}"
            + (f" — EUR{round(pending_stake, 2)} at risk" if pending_n else "") + "\n"
            f"✅ Finalized: *{len(finalized)}* bet{'s' if len(finalized) != 1 else ''}"
            + (f" — EUR{total_pnl} net P&L" if finalized else "")
        )
        await _safe_edit(query, summary, reply_markup=_bets_menu_keyboard())
        return

    # ── Month picker ───────────────────────────────────────────────────────────
    if data == "bets_months":
        await _safe_edit(query, "*📅 Filter finalized bets by month*\n\nTap a month to view its bets:",
                         reply_markup=_month_picker_keyboard(finalized))
        return

    # ── Section / page  →  bets_sec_{pending|final}_{all|YYYYMM}_{page} ──────
    parts = data.split("_")          # ['bets', 'sec', section, month_key, page]
    section = parts[2]
    month_key = parts[3]
    page = int(parts[4])

    if section == "pending":
        entries = pending
        month_label = ""
        month_pnl = None
    else:
        if month_key == "all":
            entries = finalized
            month_label = ""
            month_pnl = total_pnl
        else:
            year = int(month_key[:4])
            month = int(month_key[4:])
            entries = _filter_by_month(finalized, year, month)
            month_label = datetime(year, month, 1).strftime("%B %Y")
            month_pnl = round(sum(
                float(b.get("pnl", 0) or 0) for b, _ in entries
            ), 2)

    lines = [line for _, line in entries]
    page_size = BETS_PAGE_SIZE_PENDING if section == "pending" else BETS_PAGE_SIZE_FINAL
    total_pages = max(1, -(-len(lines) // page_size))
    page = max(0, min(page, total_pages - 1))

    text = _bets_page_text(
        lines, section, month_key, page, total_pages,
        total_pnl=month_pnl, deleted_count=deleted_count,
        pending_n=pending_n, pending_stake=pending_stake,
        month_label=month_label,
    )
    kb = _bets_page_keyboard(
        section, month_key, page, total_pages,
        has_months=len(_available_months(finalized)) > 1
    )
    await _safe_edit(query, text, reply_markup=kb)


# Void is "R" (Refunded: stake returned). "C" is Cancelled, which Bet-Analytix
# does not count as refunded, so voids showed up wrong in its stats.
BETANALYTIX_STATE = {"Win": "W", "Loss": "L", "Void": "R", "Pending": "P", "Cashout": "CASH"}

def build_betanalytix_csv(bets):
    output = io.StringIO()
    writer = csv.writer(output, delimiter=';', quoting=csv.QUOTE_ALL)
    # Matches the official Bet-Analytix import template exactly (column
    # names, order, and codes) — confirmed against their own
    # Import-Bet-Analytix-Template.csv / -Exemple.csv files.
    writer.writerow([
        "Date", "Type", "Sport", "Label", "Odds", "Stake", "State",
        "Bookmaker", "Tipster", "Category", "Competition", "BetType",
        "Closing", "EstimatedProbability", "Commission", "Live",
        "Freebet", "Cashout", "EachWay", "Comment",
    ])
    for b in bets:
        result = b.get("result", "Pending")
        state = BETANALYTIX_STATE.get(result, "P")
        stake = b.get("stake", 0)
        odds = b.get("my_odds", "")

        try:
            dt_fmt = datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M").strftime("%d/%m/%Y %H:%M")
        except ValueError:
            dt_fmt = b.get("datetime", "")

        # Bookmaker, Tipster, Category, Competition, and BetType all
        # require an exact match to an entry you've already created in
        # your Bet-Analytix account — confirmed the hard way: league names
        # in Competition caused 8/9 import errors. Left blank to avoid
        # rejected imports.
        match = b.get("match", "")
        selection = b.get("bet", "")
        # If the selection already names a team (e.g. "Cobreloa" in
        # "Deportes La Serena vs Cobreloa"), the fixture is dropped
        # entirely for a cleaner export — match lookups can happen in the
        # bot itself (/bets, /pending) if ever needed. Generic selections
        # like "Draw" still get the full fixture, since they'd otherwise
        # be unidentifiable.
        if match and find_opponent(selection, match):
            label = selection
        elif match:
            label = selection + " (" + match + ")"
        else:
            label = selection

        ev_pct = b.get("ev_pct")
        comment = ("EV " + str(round(ev_pct, 1)) + "%") if ev_pct is not None else ""
        # Full fixture name in the comment so bets are searchable by match
        # inside Bet-Analytix.
        if b.get("match"):
            comment = (comment + " | " if comment else "") + str(b["match"])
        # Match kickoff time in the comment too, so a bet can be located in the
        # closing-lines tool by fixture + time when logging CLV afterwards.
        ko = b.get("kickoff", "")
        ko_fmt = ""
        try:
            ko_fmt = datetime.strptime(ko, "%d.%m.%Y %H:%M").strftime("%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            ko_fmt = str(ko).strip()
        if ko_fmt:
            comment = (comment + " | " if comment else "") + "KO " + ko_fmt
        if b.get("tags"):
            comment += " [" + "][".join(b["tags"]) + "]"

        # Translate to the exact Bet-Analytix sport string; unmapped -> blank
        # (blank imports cleanly, "Other" and non-matching names cause errors).
        sport_val = to_betanalytix_sport(b.get("sport", ""))

        writer.writerow([
            dt_fmt,
            "Simple",
            sport_val,
            label,
            f"{odds:.3f}" if odds != "" else "",
            f"{stake:.2f}" if stake != "" else "",
            state,
            "",   # Bookmaker — needs a pre-existing exact match, not currently captured
            "",   # Tipster — same restriction
            "",   # Category — same restriction
            "",   # Competition — same restriction (confirmed: this caused the import errors)
            "",   # BetType — same restriction, likely; selection text moved to Comment instead
            (f"{b['closing_odds']:.3f}" if b.get("closing_odds") else ""),
            round(b.get("pinnacle_prob", 0), 2),
            "",   # Commission
            "",   # Live
            "",   # Freebet
            "",   # Cashout (this is the buyback price, not a yes/no — not tracked)
            "",   # EachWay
            comment,
        ])
    output.seek(0)
    return output.getvalue().encode("utf-8")


async def cmd_why(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Rule rationale. v3: only the EV threshold skips; every other signal
    warns + tags the bet so its profile can be judged on its own CLV sample
    (the old hard caps rested on 15-bet buckets)."""
    await update.message.reply_text(
        "*How the system decides* (v3 \u2014 evaluation mode)\n"
        "_Evidence: 1,000+ settled bets, 487 with closing odds. All-time CLV "
        "*+9.8%*, beat the close *344/487* (t=8.6) \u2014 a real, well-calibrated "
        "edge across a full summer of variance._\n\n"
        "*Skip 1: EV below /minev (6% / 3% sub-2.0, interpolated across the "
        "1.90-2.10 boundary).* Alerts under the floor ran negative CLV across "
        "multiple independent samples \u2014 no edge survives the market move. "
        "Sub-2.0 markets stay perfectly calibrated so they keep the lower bar.\n\n"
        "*Skip 2: odds 6.0+ with EV under /highodds (10%).* This one has a "
        "history worth being honest about: a reversal of this rule was briefly "
        "shipped on an apparent 6+/EV<10 profit lane that turned out to be a "
        "counting bug (bets with no EV recorded were read as EV=0). Corrected: "
        "6+/EV\u226510% is n=81 at -27.6% ROI, 6+/EV<10% is n=12 at -100% \u2014 both "
        "lose, and a permutation test on the split gives p=0.56 (pure noise). "
        "The rule is back to its original direction and *no EV sub-split within "
        "6+ is currently evidence-backed* \u2014 this is the simplest defensible "
        "line, not a proven optimum. /highodds tunes both numbers.\n\n"
        "*Everything else passes with a warning + export tag*, so each profile can be "
        "judged on a proper CLV sample:\n"
        "\u2022 *[HO]* odds above /maxodds (3.5) \u2014 evaluation lane, watch its CLV.\n"
        "\u2022 *[EV20+]* claimed EV above /maxev \u2014 treated as claim inflation for "
        "STAKING (survival ratio ~0.68: claimed edge typically overstates realized "
        "CLV), so the stake is sized as if EV were capped at 20%.\n"
        "\u2022 *[BELOW]* executed under the alerted price \u2014 monitored, currently "
        "positive.\n"
        "\u2022 *[LOWLIM]* Pinnacle limit under EUR200 \u2014 monitored only. Cleared "
        "review at 58 bets (+10.5% CLV, +63% ROI, beating core), so the alert "
        "warning was removed; the tag stays for passive tracking.\n"
        "\u2022 *[HI12]* Odds 12.0+ \u2014 isolated to watch. CLV has stayed soft here "
        "across every cut so far, unlike the healthy core book; still short of a "
        "50-bet verdict.\n\n"
        "*Stake protections (always on):* power-devig check, sizing-EV cap "
        "(fixed to never SHRINK for a better price \u2014 the cap freezes the Kelly "
        "fraction at the boundary, not the raw EV), edge trust /shrink 50%, "
        "/autobank drawdown sizing (instant, full shrink), a safe up-ratchet "
        "(sustained gains only, trailing-tolerance floor, capped at 1.5x), max units, exposure warnings.\n\n"
        "_Review the tags' CLV monthly: if a profile stays negative on 50+ bets AND "
        "its CLV agrees with the results (not just the win count), cut it; a split "
        "that only looks bad on wins but fine on CLV is usually still variance._",
        parse_mode="Markdown"
    )


async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if user_id not in bet_tracker or not bet_tracker[user_id]:
        await update.message.reply_text("No tracked bets yet.")
        return

    bets = bet_tracker[user_id]
    arg = context.args[0].lower() if context.args else ""
    full_mode = arg == "all"

    # Month filter: /export jul  /export july  /export 2026-07  /export 07
    month_filter = None
    month_label = ""
    if arg and not full_mode:
        # Try YYYY-MM
        try:
            dt = datetime.strptime(arg, "%Y-%m")
            month_filter = (dt.year, dt.month)
            month_label = dt.strftime("%B %Y")
        except ValueError:
            pass
        # Try month name (full or 3-letter) or bare 2-digit month number
        if not month_filter:
            for fmt in ("%B", "%b", "%m"):
                try:
                    dt = datetime.strptime(arg, fmt)
                    month_filter = (now_local().year, dt.month)
                    month_label = dt.strftime("%B") + " " + str(now_local().year)
                    break
                except ValueError:
                    continue

    def _bet_month(b):
        try:
            return datetime.strptime(b.get("datetime", ""), "%Y-%m-%d %H:%M")
        except ValueError:
            return None

    def _in_month(b):
        if not month_filter:
            return True
        dt = _bet_month(b)
        return dt and (dt.year, dt.month) == month_filter

    if full_mode:
        to_export = [b for b in bets
                     if b.get("result", "Pending") not in ("Pending", "Deleted")
                     and not b.get("imported", False)]
        caption_suffix = " — FULL re-export of bets tracked in the bot (imported bets are excluded; they already live in Bet-Analytix)"
    elif month_filter:
        # Month-scoped export: settled bets tracked in the bot for that month.
        # Imported bets are skipped — they came from Bet-Analytix, so sending
        # them back would duplicate.
        to_export = [b for b in bets
                     if b.get("result", "Pending") not in ("Pending", "Deleted")
                     and not b.get("imported", False)
                     and _in_month(b)]
        caption_suffix = " — " + month_label + " (bot-tracked bets for import)"
    else:
        to_export = [b for b in bets
                     if b.get("result", "Pending") not in ("Pending", "Deleted")
                     and not b.get("exported", False)
                     and not b.get("imported", False)]
        caption_suffix = " — new settled bets since your last export"

    pending_count = sum(1 for b in bets if b.get("result", "Pending") == "Pending")

    if not to_export:
        msg = "No bets to export"
        if month_filter:
            msg += " for " + month_label + "."
        else:
            msg += " — no new settled bets."
        if pending_count:
            msg += " (" + str(pending_count) + " still pending.)"
        await update.message.reply_text(msg)
        return

    # Group into one file per calendar month — Bet-Analytix imports per month,
    # and a single mixed-month file has to be split by hand otherwise.
    by_month = OrderedDict()
    undated = []
    for b in to_export:
        d = _bet_date(b)
        if d is None:
            undated.append(b)
            continue
        by_month.setdefault((d.year, d.month), []).append(b)
    # stable chronological order of the month files
    by_month = OrderedDict(sorted(by_month.items()))
    if undated:
        by_month[None] = undated

    sent_ok = []
    failed = False
    for key, group in by_month.items():
        if key is None:
            label = "undated"
            cap_month = "undated bets"
        else:
            label = datetime(key[0], key[1], 1).strftime("%B_%Y")
            cap_month = datetime(key[0], key[1], 1).strftime("%B %Y")
        csv_file = io.BytesIO(build_betanalytix_csv(group))
        csv_file.name = "betanalytix_" + label + ".csv"
        try:
            await update.message.reply_document(
                document=csv_file,
                caption=str(len(group)) + " bets · " + cap_month + caption_suffix
            )
            sent_ok.extend(group)
        except Exception:
            failed = True
            break

    if failed:
        # Mark only what actually got delivered, so a mid-run failure doesn't
        # hide the undelivered months from the next /export.
        if not full_mode and not month_filter:
            for b in sent_ok:
                b["exported"] = True
            persist_tracker()
        await update.message.reply_text(
            "⚠️ Some month files failed to send (network issue). "
            + (str(len(sent_ok)) + " bets were delivered and marked; the rest are "
               "still queued — run /export again to get them."
               if sent_ok else "Nothing was marked as exported — try /export again.")
        )
        return

    if len(by_month) > 1:
        await update.message.reply_text(
            "Sent " + str(len(by_month)) + " month files ("
            + str(len(to_export)) + " bets total). Import each into its month in Bet-Analytix."
        )

    if not full_mode and not month_filter:
        for b in to_export:
            b["exported"] = True
        persist_tracker()


async def cmd_exportraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Full dump of everything in this user's bet_tracker, in the bot's
    own internal format — every field captured (EV%, fair odds,
    Pinnacle/softbook probability, edge, sport, fixture, league, result,
    P&L, etc.), not reduced down to whatever Bet-Analytix's import schema
    happens to accept. Meant for sending elsewhere for analysis, not for
    importing anywhere."""
    user_id = update.message.from_user.id
    bets = bet_tracker.get(user_id, [])
    if not bets:
        await update.message.reply_text("No tracked bets yet.")
        return

    export_bets = [b for b in bets if b.get("result") != "Deleted"]
    if not export_bets:
        await update.message.reply_text("Nothing to export — every tracked bet has been deleted.")
        return

    # Enrich each record with a normalized, searchable match datetime
    # (from the alert's kickoff "dd.mm.yyyy HH:MM") so external CLV tools
    # can match bets to fixtures by date/time directly.
    enriched = []
    for b in export_bets:
        e = dict(b)
        ko = e.get("kickoff", "")
        try:
            e["match_datetime"] = datetime.strptime(ko, "%d.%m.%Y %H:%M").strftime("%Y-%m-%d %H:%M")
        except (ValueError, TypeError):
            e["match_datetime"] = ""
        enriched.append(e)
    json_bytes = json.dumps(enriched, indent=2, ensure_ascii=False).encode("utf-8")
    doc = io.BytesIO(json_bytes)
    doc.name = "bot_bets_raw_" + now_local().strftime("%Y%m%d_%H%M") + ".json"

    await update.message.reply_document(
        document=doc,
        caption=str(len(export_bets)) + " bets exported (full internal data — for analysis, not for Bet-Analytix import)"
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
    bet["exported"] = False
    if result_label == "Win":
        bet["pnl"] = round((bet["my_odds"] - 1) * bet["stake"], 2)
    elif result_label == "Loss":
        bet["pnl"] = -bet["stake"]
    else:
        bet["pnl"] = 0
    persist_tracker()

    kb = None
    if result_label in ("Win", "Loss") and not bet.get("closing_odds"):
        idx = bets.index(bet)
        kb = InlineKeyboardMarkup([[InlineKeyboardButton(
            "\U0001f4ca Add closing odds for this bet", callback_data="clvbet_" + str(idx) + "_0")]])
    await update.message.reply_text(
        "Result saved: " + result_label + "\n"
        "P&L: EUR" + str(bet["pnl"]),
        reply_markup=kb
    )


async def cmd_reopen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Revert a finalized or deleted bet back to Pending — for when the wrong
    result was tapped by mistake."""
    user_id = update.message.from_user.id

    if not context.args:
        await update.message.reply_text(
            "Usage: `/reopen 146` — reverts a finalized bet back to pending.\n"
            "Use `/bets` → Finalized to find the bet number.",
            parse_mode="Markdown"
        )
        return

    try:
        bet_num = int(context.args[0])
    except ValueError:
        await update.message.reply_text("Usage: `/reopen 146`", parse_mode="Markdown")
        return

    bets = bet_tracker.get(user_id, [])
    if bet_num < 1 or bet_num > len(bets):
        await update.message.reply_text("Bet #" + str(bet_num) + " not found.")
        return

    b = bets[bet_num - 1]
    old_result = b.get("result", "Pending")

    if old_result == "Pending":
        await update.message.reply_text("Bet #" + str(bet_num) + " is already pending — nothing to revert.")
        return

    b["result"] = "Pending"
    b["pnl"] = ""
    b["exported"] = False   # allow re-export with the corrected result
    persist_tracker()

    msg = (
        "↩️ *Bet #" + str(bet_num) + " reverted to pending*\n"
        + bet_label(b, idx=bet_num - 1) + "\n\n"
        + "Was: *" + old_result + "*\n"
        "Use /pending to set the correct result."
    )
    if old_result not in ("Deleted",):
        msg += (
            "\n\n_If you already exported this to Bet\\-Analytix, "
            "delete it there and re\\-export once you've set the correct result\\._"
        )
    await update.message.reply_text(msg, parse_mode="MarkdownV2")


def _position_advisory(existing_bet, new_parsed, new_ev_pct, kind):
    """
    Full market-movement analysis when a new alert fires on the same match.

    Compares the full Pinnacle line at entry vs now, recalculates the
    existing position's current EV, computes the fair cashout value, and
    produces a concrete recommendation — including the specific staggered-
    correction pattern the user described: bookmaker corrects outcome A
    (triggering first bet), market moves further, bookmaker then corrects
    outcome B using the *interim* Pinnacle price, leaving the cashout on
    the first bet potentially above fair value before the final update lands.
    """
    original_odds    = existing_bet.get("my_odds", 0)
    original_ev      = existing_bet.get("ev_pct", 0)
    original_stake   = existing_bet.get("stake", 0)
    original_fair    = existing_bet.get("fair_odds", 0)
    entry_parts      = existing_bet.get("fair_parts_at_entry", [])
    mkt_pos          = existing_bet.get("market_position")
    new_fair_parts   = new_parsed.get("fair_parts", [])
    new_sel          = new_parsed.get("bet", "")
    new_mkt_pos      = new_parsed.get("market_position_hint")

    # Bets tracked before market_position was added won't have it stored.
    # Infer it from fair_parts_at_entry + fair_odds — same logic save_result uses.
    if mkt_pos is None and entry_parts and original_fair:
        mkt_pos = min(range(len(entry_parts)),
                      key=lambda k: abs(entry_parts[k] - original_fair))

    if original_odds <= 1:
        return ""

    # ── Resolve current fair odds for the existing bet ───────────────────────
    if kind == "exact":
        current_fair_odds = new_parsed["fair_odds"]
    elif kind == "same_market" and mkt_pos is not None and len(new_fair_parts) > mkt_pos:
        current_fair_odds = new_fair_parts[mkt_pos]
    else:
        return ""

    # ── Core calculations ────────────────────────────────────────────────────
    current_ev   = (original_odds / current_fair_odds - 1) * 100
    ev_change    = current_ev - original_ev
    # Fair cashout = what the position is actually worth at current Pinnacle price
    # i.e. expected payout given today's probability: stake × original_odds × P(win)
    fair_cashout = round(original_stake * original_odds / current_fair_odds, 2)

    existing_ref = (
        "#" + str(existing_bet.get("_idx", "?")) + " " +
        existing_bet.get("bet", "") + " @ " + str(original_odds)
    )
    move_dir = "▼ moved against" if current_fair_odds > original_fair else "▲ moved in your favour"

    lines = ["", "─────────────────"]

    # ── Section 1: Market movement ───────────────────────────────────────────
    lines.append("*📊 Market movement since your entry*")

    if len(entry_parts) >= 2 and len(new_fair_parts) >= 2:
        # Build labels from what we actually know: the two alerted selections.
        # Only fall back to positional names for any remaining unknown slot.
        n = max(len(entry_parts), len(new_fair_parts))
        labels = {}
        if mkt_pos is not None:
            labels[mkt_pos] = existing_bet.get("bet", "Your bet")
        if new_mkt_pos is not None and new_mkt_pos != mkt_pos:
            labels[new_mkt_pos] = new_sel
        # Fill any unknown slot — "Draw" for the middle of a 3-way ML, generic otherwise
        for i in range(n):
            if i not in labels:
                if n == 3 and _classify_market(existing_bet.get("bet", "")) == "ml":
                    labels[i] = ["Home", "Draw", "Away"][i]
                else:
                    labels[i] = "Pos " + str(i)

        for i, (old_f, new_f) in enumerate(zip(entry_parts, new_fair_parts)):
            drift = new_f - old_f
            arrow = "▲" if drift > 0 else "▼"
            is_yours = (i == mkt_pos)
            is_new   = (i == new_mkt_pos)
            label    = labels.get(i, str(i))
            tag = " ← *your bet*" if is_yours else (" ← *new alert*" if is_new else "")
            lines.append(
                "  " + label + ": " + str(round(old_f, 3)) + " → " + str(round(new_f, 3)) +
                "  " + arrow + " " + ("+{:.2f}".format(abs(drift)) if drift > 0 else "-{:.2f}".format(abs(drift))) +
                tag
            )
    else:
        # Fallback single-line if we don't have the full entry array
        lines.append(
            "  " + existing_bet.get("bet", "") + " fair: " +
            str(round(original_fair, 3)) + " → " + str(round(current_fair_odds, 3)) +
            "  (" + move_dir + ")"
        )

    # ── Section 2: Your position now ────────────────────────────────────────
    lines.append("")
    lines.append("*📌 Position: " + existing_ref + "*")
    lines.append(
        "  EV at entry: " + ("+" if original_ev >= 0 else "") + str(round(original_ev, 1)) + "%" +
        "  →  now: " + ("+" if current_ev >= 0 else "") + str(round(current_ev, 1)) + "%"
    )
    lines.append(
        "  Fair cashout value: *EUR" + str(fair_cashout) + "*" +
        ("  (" + ("below" if fair_cashout < original_stake else "above") + " your EUR" + str(original_stake) + " stake)" )
    )

    # ── Section 3: New alert ─────────────────────────────────────────────────
    lines.append("")
    lines.append(
        "*🎯 New alert: " + new_sel + " @ " + str(new_parsed.get("my_odds", "?")) + "*" +
        "  EV: +" + str(round(new_ev_pct, 1)) + "%"
        "  (fair: " + str(round(new_parsed.get("fair_odds", 0), 3)) + ")"
    )

    # ── Section 4: Recommendation ────────────────────────────────────────────
    lines.append("")
    lines.append("*🧭 Recommendation*")

    if kind == "same_market":
        # The pattern the user described: bookmaker corrected outcome A first (your bet),
        # market moved further, then bookmaker corrected outcome B using an INTERIM price.
        # The cashout on your original bet may therefore be priced at the INTERMEDIATE
        # Pinnacle line, not the fully updated one — potentially above fair value right now.
        staggered_note = (
            "⏱️ Bookmaker still on old line — cashout on " +
            existing_bet.get("bet", "") + " is likely above fair value right now. Check before they update."
        )

        if current_ev < -5 and new_ev_pct > 5:
            # Classic rotate: original deeply negative, new one strongly positive
            lines += [
                "🔄 *Strong case for rotating*",
                "",
                "Your " + existing_bet.get("bet", "") + " position has reversed to " +
                str(round(current_ev, 1)) + "% EV — the market moved significantly against it.",
                "",
                staggered_note,
                "",
                "If a cashout is offered above EUR" + str(fair_cashout) + " (fair value), *take it*.",
                "Above EUR" + str(original_stake) + " = you've also locked in a guaranteed profit.",
                "Then enter " + new_sel + " at " + str(new_parsed.get("my_odds", "?")) +
                " — it stands alone as +" + str(round(new_ev_pct, 1)) + "% EV.",
            ]
        elif current_ev < 0 and new_ev_pct > 3:
            # Edge gone, rotation sensible
            lines += [
                "🔄 *Consider rotating*",
                "",
                "Your " + existing_bet.get("bet", "") + " position is now " +
                str(round(current_ev, 1)) + "% EV. " + new_sel + " is +" +
                str(round(new_ev_pct, 1)) + "% EV.",
                "",
                staggered_note,
                "",
                "Fair cashout on " + existing_bet.get("bet", "") + ": EUR" + str(fair_cashout) +
                ". If offered more, that's extra value — take it and enter " + new_sel + ".",
            ]
        elif current_ev > 3 and new_ev_pct > 3:
            # Both sides genuinely positive — rare but real
            lines += [
                "✅ *Both sides still show value*",
                "",
                "Your " + existing_bet.get("bet", "") + " position is still +" +
                str(round(current_ev, 1)) + "% EV despite the line move. " + new_sel +
                " is independently +" + str(round(new_ev_pct, 1)) + "% EV.",
                "",
                "You can enter " + new_sel + " at full Kelly alongside the existing position.",
                "If the market keeps moving against " + existing_bet.get("bet", "") +
                ", reassess — but right now both sides clear the threshold.",
                "",
                staggered_note,
            ]
        elif current_ev >= 0:
            # Degraded but still positive — hold, take new if it clears threshold
            lines += [
                "⚠️ *Edge degraded on existing position*",
                "",
                "Your " + existing_bet.get("bet", "") + " is still +" + str(round(current_ev, 1)) +
                "% EV but has weakened. " + new_sel + " is +" + str(round(new_ev_pct, 1)) + "% EV.",
                "",
                staggered_note,
                "",
                "No cashout needed yet unless offered well above EUR" + str(fair_cashout) +
                ". " + new_sel + " is worth entering independently on its own EV.",
            ]
        else:
            lines += [
                "⚠️ *Edge near zero — monitor*",
                "",
                staggered_note,
                "",
                "Fair cashout: EUR" + str(fair_cashout) + ". Check what's offered.",
            ]

    elif kind == "exact":
        # Same selection re-alerted — pure duplicate or minor re-quote
        if current_ev >= original_ev - 2:
            lines.append(
                "✅ *Edge intact* — minor re-quote or duplicate alert. " +
                "No action needed; position unchanged."
            )
        elif current_ev >= 3:
            lines += [
                "⚠️ *Edge degraded but positive* (−" + str(round(-ev_change, 1)) + " pp).",
                "Worth holding. Check if a cashout above EUR" + str(fair_cashout) + " is available.",
            ]
        elif current_ev >= -3:
            lines += [
                "⚠️ *Edge near zero.* Fair cashout value is EUR" + str(fair_cashout) + ".",
                "If offered at or above stake (EUR" + str(original_stake) +
                "), consider taking it — the edge is essentially gone.",
            ]
        else:
            lines += [
                "🔴 *Edge reversed* — now " + str(round(current_ev, 1)) + "% EV.",
                "Fair cashout: EUR" + str(fair_cashout) + ". " +
                "The position is -EV to hold. Take any cashout offered above EUR" +
                str(fair_cashout) + ".",
            ]

    return "\n".join(lines)


def _classify_market(bet_text):
    """Rough market classification from the selection text alone.
    Good enough to distinguish ML / Goals / Handicap / BTTS without
    any external data — just what the alert text actually says."""
    b = bet_text.strip().lower()
    if re.search(r'\b(over|under)\b', b):
        return 'goals'
    if re.search(r'\b(btts|both\s+teams)\b', b):
        return 'btts'
    if re.search(r'\b(corner|corners)\b', b):
        return 'corners'
    if re.search(r'\b(card|yellow|red)\b', b):
        return 'cards'
    if re.search(r'[+-]\d+\.?\d*', b):   # e.g. -0.5, +1.5 handicap lines
        return 'handicap'
    return 'ml'                           # team name, Draw, 1/X/2, etc.


def find_exposure(user_id, bet_desc, odds, match=""):
    """Scans still-pending bets for three tiers of overlap and returns
    the strongest one found:

        ('exact',       idx, bet) — same fixture + same selection
        ('same_market', idx, bet) — same fixture + same market type, different outcome
                                     e.g. ML Claypole vs ML Draw (can't win both)
        ('same_match',  idx, bet) — same fixture, different market
                                     e.g. ML + Goals on the same game (separate bets,
                                     but worth knowing total exposure)
        None                      — no overlap found

    Checked against pending bets only (no time limit): if the match hasn't
    settled, a repeat alert for the same fixture is relevant regardless of
    how many hours have passed."""
    bets = bet_tracker.get(user_id, [])
    if not bets:
        return None

    bet_desc_norm = bet_desc.strip().lower()
    match_norm = match.strip().lower()
    new_market = _classify_market(bet_desc)

    exact_result = same_market_result = same_match_result = None
    checked = 0

    for i in range(len(bets) - 1, -1, -1):
        b = bets[i]
        if b.get("result", "Pending") != "Pending":
            continue
        checked += 1
        if checked > 50:
            break

        existing_bet_norm = b.get("bet", "").strip().lower()
        existing_match_norm = b.get("match", "").strip().lower()

        # ── No fixture context: fall back to odds-closeness for exact only ──
        if not (match_norm and existing_match_norm):
            if existing_bet_norm == bet_desc_norm:
                existing_odds = b.get("my_odds", 0)
                if existing_odds and abs(existing_odds - odds) / existing_odds <= 0.12:
                    if exact_result is None:
                        exact_result = (i, b)
            continue

        # ── Different fixture: skip entirely ──
        if existing_match_norm != match_norm:
            continue

        # ── Same fixture from here ──
        existing_market = _classify_market(b.get("bet", ""))

        if existing_bet_norm == bet_desc_norm:
            exact_result = (i, b)   # strongest — stop scanning
            break
        elif existing_market == new_market:
            if same_market_result is None:
                same_market_result = (i, b)
        else:
            if same_match_result is None:
                same_match_result = (i, b)

    if exact_result:
        return ('exact', *exact_result)
    if same_market_result:
        return ('same_market', *same_market_result)
    if same_match_result:
        return ('same_match', *same_match_result)
    return None


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Import a Bet-Analytix CSV sent as a file attachment. Adds settled bets
    to history for the graphs, skipping duplicates so re-sending an export (or
    overlapping months) is safe."""
    user_id = update.message.from_user.id
    doc = update.message.document
    name = (doc.file_name or "").lower()
    if not (name.endswith(".csv") or "bet-analytix" in name or "export" in name):
        await update.message.reply_text(
            "Send me a Bet-Analytix *.csv* export and I'll import the settled bets "
            "into your history for the graphs. Duplicates are skipped automatically.",
            parse_mode="Markdown")
        return
    try:
        f = await doc.get_file()
        raw = await f.download_as_bytearray()
        text = bytes(raw).decode("utf-8-sig", errors="replace")
    except Exception:
        await update.message.reply_text("Couldn't read that file — try re-exporting and sending again.")
        return
    records, skipped = parse_betanalytix_export(text)
    if not records:
        await update.message.reply_text(
            "No settled bets found in that file. (Unsettled/pending rows are skipped: "
            + str(skipped.get("unsettled", 0)) + " skipped, "
            + str(skipped.get("bad_row", 0)) + " unreadable.)")
        return
    try:
        added, dups, updated, conflicts, backed_up = import_bets(user_id, records)
    except Exception:
        await update.message.reply_text(
            "⚠️ Something went wrong during import — your existing bet history was "
            "left untouched (automatically rolled back). Nothing was changed.")
        return
    with_clv = sum(1 for r in records if r.get("clv_pct") is not None)
    msg = ("✅ Imported *" + str(added) + "* bet" + ("s" if added != 1 else "")
           + " into your history.\n")
    if updated:
        msg += ("📊 Filled in closing odds on *" + str(updated) + "* bet"
                + ("s" if updated != 1 else "") + " you already had.\n")
    if dups:
        already = dups - updated
        msg += ("↩️ " + str(already) + " row" + ("s" if already != 1 else "")
                + " already complete — nothing to add.\n")
    if conflicts:
        msg += ("⚠️ " + str(conflicts) + " row" + ("s" if conflicts != 1 else "")
                + " had a different closing price to the one already saved — "
                "kept yours, nothing overwritten.\n")
    if skipped.get("unsettled"):
        msg += "⏳ Skipped " + str(skipped["unsettled"]) + " unsettled/pending.\n"
    msg += "\n" + str(with_clv) + " of " + str(len(records)) + " carried closing odds (CLV). "
    msg += "Run /evclv to see claim vs reality, or /graph for the fuller history."
    if backed_up and (added or updated):
        msg += "\n\n_Not what you expected? Send /undoimport to revert this — your data before the import was saved._"
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_reexport(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Recovery for the export-flag-without-delivery bug: clears the
    'exported' flag on settled bets so they're eligible for /export again.
    /reexport N — un-marks the N most recently settled bets (default 50).
    /reexport all — un-marks every bet ever flagged exported."""
    user_id = update.message.from_user.id
    bets = bet_tracker.get(user_id, [])
    arg = (context.args[0].lower() if context.args else "")
    flagged = [b for b in bets if b.get("exported")]
    if not flagged:
        await update.message.reply_text("No bets are currently marked as exported — nothing to recover.")
        return
    if arg == "all":
        target = flagged
    else:
        try:
            n = int(arg) if arg else 50
        except ValueError:
            n = 50
        flagged_sorted = sorted(flagged, key=lambda b: str(b.get("datetime", "")), reverse=True)
        target = flagged_sorted[:n]
    for b in target:
        b["exported"] = False
    persist_tracker()
    await update.message.reply_text(
        "↩️ Un-marked *" + str(len(target)) + "* bet" + ("s" if len(target) != 1 else "")
        + " as exported. Run /export now to get them.",
        parse_mode="Markdown")


async def cmd_undoimport(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Restore the bet history to its state just before the last import."""
    user_id = update.message.from_user.id
    snap = has_import_backup(user_id)
    if not snap:
        await update.message.reply_text(
            "Nothing to undo — no import backup found. (A backup is created each "
            "time you import a file, and consumed once you undo.)")
        return
    ok, before, after = restore_import_backup(user_id)
    if ok:
        await update.message.reply_text(
            "↩️ Reverted to your history from before the last import ("
            + str(snap.get("saved_at", "")) + ").\n"
            "Bets now: *" + str(after) + "* (was *" + str(before) + "* after the import).",
            parse_mode="Markdown")
    else:
        await update.message.reply_text(
            "Couldn't restore the backup — your current data is unchanged. "
            "Nothing was lost.")


async def cmd_import(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "*Import past bets*\n\n"
        "Send your Bet-Analytix CSV export here as a file attachment (the same "
        "export you'd send for analysis). I'll add the settled bets to your "
        "history so /graph shows the full picture.\n\n"
        "• Duplicates aren't added twice — safe to send overlapping months or "
        "re-send the same file.\n"
        "• Only settled bets import; pending/canceled rows are ignored.\n"
        "• Closing odds in the export become CLV in your stats — including on "
        "bets you already have, so re-sending a full export backfills months of "
        "CLV at once instead of typing them into /clv one by one.\n"
        "• A closing price already saved in the bot is never overwritten.",
        parse_mode="Markdown")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or update.message.caption or ""
    user_id = update.message.from_user.id

    if user_id in add_flow:
        stripped = text.strip()
        flow = add_flow[user_id]
        step = flow["step"]
        if stripped.lower() in ("cancel", "stop"):
            add_flow.pop(user_id, None)
            await update.message.reply_text("Cancelled \u2014 nothing was added.")
            return
        # a forwarded alert (or any long/multi-line text) means the user has
        # moved on — release the flow and handle the message normally
        if len(stripped) > 60 or "\n" in stripped:
            add_flow.pop(user_id, None)
            await update.message.reply_text(
                "\u21a9\ufe0f Manual entry cancelled \u2014 processing your message normally.")
        elif step in ("selection", "match"):
            flow["data"][step] = stripped
            flow["step"] = "my_odds" if step == "match" else "match"
            await _add_prompt(update.message, flow["step"])
            return
        elif step in ("my_odds", "fair_odds"):
            try:
                val = float(stripped.replace(",", "."))
            except ValueError:
                await update.message.reply_text(
                    "Send decimal odds, e.g. `4.75` \u2014 or `cancel`.", parse_mode="Markdown")
                return
            if val <= 1:
                await update.message.reply_text("Odds must be greater than 1.0.")
                return
            flow["data"][step] = val
            if step == "my_odds":
                flow["step"] = "fair_odds"
                await _add_prompt(update.message, "fair_odds")
            else:
                flow["step"] = "sport"
                await update.message.reply_text(
                    "*Step 5 of 5* \u2014 pick the sport", parse_mode="Markdown",
                    reply_markup=sport_picker_keyboard())
            return

    if user_id in awaiting_clv:
        stripped = text.strip()
        try:
            closing = float(stripped.replace(",", "."))
        except ValueError:
            if stripped.lower() in ("cancel", "no", "stop", "x", "back"):
                awaiting_clv.pop(user_id, None)
                await update.message.reply_text("Cancelled — no closing price saved.")
                return
            if len(stripped) > 15 or "\n" in stripped:
                awaiting_clv.pop(user_id, None)
                await update.message.reply_text(
                    "\u21a9\ufe0f Closing-odds prompt cancelled (that wasn't a price) — "
                    "processing your message normally.")
                # fall through to normal handling
            else:
                await update.message.reply_text(
                    "Just send the closing odds, e.g. `1.85` — or send `cancel`.",
                    parse_mode="Markdown")
                return
        else:
            idx, page = awaiting_clv.pop(user_id)
            await _apply_clv(update.message, user_id, idx, closing)
            # straight on to the next one — no tap needed, just send the price
            await _clv_arm_next(update.message, user_id, page)
            return

    if user_id in awaiting_cashout:
        stripped = text.strip()
        try:
            amount = float(stripped.replace(",", "."))
        except ValueError:
            # Not a number. Decide between "typo, keep prompting" and
            # "user moved on — release the trap so the message is processed
            # normally". Long/multi-line text is an alert or other real
            # message, and cancel-words are an explicit abort; both clear the
            # armed state (previously they were swallowed forever).
            if stripped.lower() in ("cancel", "no", "stop", "x", "back"):
                awaiting_cashout.pop(user_id, None)
                await update.message.reply_text("Cashout cancelled — bet left as it was.")
                return
            if len(stripped) > 15 or "\n" in stripped:
                awaiting_cashout.pop(user_id, None)
                await update.message.reply_text(
                    "\u21a9\ufe0f Cashout prompt cancelled (that wasn't an amount) — processing your message normally.")
                # fall through to normal handling below
            else:
                await update.message.reply_text(
                    "Just send the amount you got back, e.g. 33.50 — or send `cancel`.",
                    parse_mode="Markdown")
                return
        else:
            idx = awaiting_cashout.pop(user_id)
            bets = bet_tracker.get(user_id, [])
            if idx >= len(bets):
                await update.message.reply_text("Bet not found — it may have been removed.")
                return
            b = bets[idx]
            b["result"] = "Cashout"
            b["pnl"] = round(amount - b["stake"], 2)
            b["exported"] = False
            persist_tracker()
            sign = "+" if b["pnl"] >= 0 else ""
            kb = None
            if not b.get("closing_odds"):
                kb = InlineKeyboardMarkup([[InlineKeyboardButton(
                    "\U0001f4ca Add closing odds for this bet",
                    callback_data="clvbet_" + str(idx) + "_0")]])
            await update.message.reply_text(
                "💰 Cashed out #" + str(idx + 1) + " " + b["bet"] + " for EUR" + str(amount) + "\n"
                "P&L: " + sign + str(b["pnl"]),
                reply_markup=kb
            )
            return

    forwarded_text = ""
    caption_odds = None

    if update.message.reply_to_message:
        forwarded_text = update.message.reply_to_message.text or ""
        alert_entities = update.message.reply_to_message.entities or []
        try:
            caption_odds = float(text.strip().replace(",", "."))
        except ValueError:
            pass
    else:
        forwarded_text = text
        alert_entities = update.message.entities or []

    # Plain text commands
    text_lower = forwarded_text.strip().lower()
    if text_lower == "track":
        await cmd_track(update, context)
        return
    if text_lower == "export" or forwarded_text.strip() == "📁 Export":
        await cmd_export(update, context)
        return
    if forwarded_text.strip() == "📊 Pending":
        await cmd_pending(update, context)
        return
    if forwarded_text.strip() == "📋 My Bets":
        await cmd_bets(update, context)
        return
    if forwarded_text.strip() == "⚙️ Settings":
        await cmd_settings(update, context)
        return

    # Single number — odds override for last alert
    settings = get_settings(user_id)

    if not is_configured(settings):
        await update.message.reply_text(
            "Let's set up your bankroll first — two quick commands:\n\n"
            "`/bank 500` — your total bankroll\n"
            "`/unit 10` — your flat unit size\n\n"
            "Once both are set, forward an OddsNotifier alert and I'll calculate your stake automatically.",
            parse_mode="Markdown"
        )
        return

    parts_check = forwarded_text.strip().split()
    if len(parts_check) == 1:
        try:
            odds_override = float(forwarded_text.strip().replace(",", "."))
            if odds_override > 1 and user_id in last_parsed:
                cached = dict(last_parsed[user_id])
                original_odds = cached["my_odds"]
                cached["my_odds"] = odds_override
                calc = calculate_ev(cached["fair_odds"], cached["my_odds"], settings,
                                    conservative_fair=cached.get("conservative_fair"),
                                    bank=effective_bank(user_id, settings))
                note = "(odds adjusted: " + str(original_odds) + " to " + str(odds_override) + ")"
                response = format_response(cached, calc, settings, note)
                notes_msg = build_notes(user_id, settings, cached, calc)
                calc_id = save_result(user_id, cached, calc)
                sync_last_tracked(user_id)
                dup_note, _k, _i, combine_idx = build_duplicate_note(user_id, cached, calc)
                await update.message.reply_text(
                    response, parse_mode="Markdown",
                    reply_markup=track_keyboard(calc_id, combine_idx=combine_idx,
                                                new_stake=calc.get("stake")))
                if dup_note:
                    notes_msg = (notes_msg + dup_note) if notes_msg else dup_note.strip()
                if notes_msg.strip():
                    await update.message.reply_text(notes_msg, parse_mode="Markdown")
                return
        except ValueError:
            pass

    # OddsNotifier "Fair Odds" message (Showing Fair Odds for Spread / ML).
    # These are ALREADY devigged (implied probabilities sum to 1.000), so they
    # are the single best source — used directly, no power devig. Applied to
    # the last alert's selection by matching the ML fair line.
    if re.search(r'Fair Odds for', forwarded_text, re.IGNORECASE):
        fo = parse_fair_odds_message(forwarded_text)
        if fo:
            reply, calc_id, combine_idx, new_stake = apply_fair_odds(user_id, settings, fo)
            await update.message.reply_text(
                reply, parse_mode="Markdown",
                reply_markup=track_keyboard(calc_id, combine_idx=combine_idx,
                                            new_stake=new_stake) if calc_id is not None else None)
            if calc_id is not None:
                nmsg = build_notes(user_id, settings, last_parsed[user_id],
                                   calc_cache[user_id][calc_id])
                if nmsg.strip():
                    await update.message.reply_text(nmsg, parse_mode="Markdown")
            return

    # OddsNotifier "Movements" message. Two modes, auto-detected:
    #  - kickoff already passed for a matching TRACKED bet -> the line is
    #    closed; the last snapshot IS the closing price -> auto-log CLV.
    #  - otherwise -> pre-bet analysis with fresh fair odds / EV / stake.
    if re.search(r'movements\s+for', forwarded_text, re.IGNORECASE) or \
            len(MOVE_SNAPSHOT_RE.findall(forwarded_text)) >= 2:
        mv = parse_movements(forwarded_text)
        if mv:
            mv_text, mv_calc_id = analyze_movements(user_id, mv)
            await update.message.reply_text(
                mv_text, parse_mode="Markdown",
                reply_markup=track_keyboard(mv_calc_id) if mv_calc_id is not None else None)
            return

    # Try to parse as OddsNotifier alert
    parsed = parse_alert(forwarded_text, entities=alert_entities)
    if parsed:
        last_parsed[user_id] = dict(parsed)
        note = ""
        if caption_odds and caption_odds > 1:
            original_odds = parsed["my_odds"]
            parsed["my_odds"] = caption_odds
            note = "(odds adjusted: " + str(original_odds) + " to " + str(caption_odds) + ")"
        calc = calculate_ev(parsed["fair_odds"], parsed["my_odds"], settings,
                            conservative_fair=parsed.get("conservative_fair"),
                            bank=effective_bank(user_id, settings))
        response = format_response(parsed, calc, settings, note)
        reminder = untracked_reminder(user_id)
        if reminder:
            response += reminder
        crit_msg, info_msg = collect_notes(user_id, settings, parsed, calc, message=update.message)
        calc_id = save_result(user_id, parsed, calc)
        # info notes hidden behind the \u2139\ufe0f Details button
        if info_msg:
            info_notes_cache.setdefault(user_id, {})[str(calc_id)] = info_msg
            if len(info_notes_cache[user_id]) > 50:
                oldest = next(iter(info_notes_cache[user_id]))
                info_notes_cache[user_id].pop(oldest, None)

        dup_note, dup_kind, dup_idx, combine_idx = build_duplicate_note(user_id, parsed, calc)
        if dup_note:
            crit_msg += dup_note

        kb = track_keyboard(calc_id, has_info=bool(info_msg),
                            combine_idx=combine_idx, new_stake=calc.get("stake"))
        await safe_reply(update.message, response, reply_markup=kb)
        if crit_msg.strip():
            await safe_reply(update.message, crit_msg.strip())
        return

    # Manual: fair_odds my_odds
    parts = forwarded_text.strip().split()
    if len(parts) == 2:
        try:
            fair_odds = float(parts[0].replace(",", "."))
            my_odds = float(parts[1].replace(",", "."))
            if fair_odds > 1 and my_odds > 1:
                calc = calculate_ev(fair_odds, my_odds, settings,
                                    bank=effective_bank(user_id, settings))
                parsed_manual = {
                    "bet": "Manual entry",
                    "my_odds": my_odds,
                    "alerted_odds": my_odds,
                    "fair_odds": fair_odds,
                    "match": "",
                }
                response = format_response(parsed_manual, calc, settings)
                calc_id = save_result(user_id, parsed_manual, calc)
                await update.message.reply_text(response, parse_mode="Markdown", reply_markup=track_keyboard(calc_id))
                return
        except ValueError:
            pass

    await update.message.reply_text(
        "How to use:\n\n"
        "1. Forward any OddsNotifier alert\n"
        "2. Send a number to override odds e.g. 4.20\n"
        "3. /stake 35 to override the stake separately\n"
        "4. Tap \"✅ Track this bet\" on the response to log it\n"
        "5. /pending — tap through open bets to mark Win/Loss/Void\n"
        "6. /bets to see everything tracked\n"
        "7. Say 'export' for new settled bets only (/export all to resync everything)\n"
        "8. /settings to view or update settings\n9. /summary for today/week/all-time stats\n\n"
        "Or just use the buttons below.",
        reply_markup=main_menu_keyboard()
    )


async def autoreport_job(context: ContextTypes.DEFAULT_TYPE):
    """Runs roughly hourly. For each known user, at their chosen local hour:
    sends a daily recap for yesterday every day, a weekly recap on Mondays
    for the week just finished, and a monthly recap on the 1st for the
    month just finished. A persisted last-sent date per period stops a
    duplicate send if this fires more than once within the target hour."""
    now = now_local()
    today_str = now.strftime("%Y-%m-%d")
    user_ids = {OWNER_ID} | set(allowed_users)
    user_ids.discard(0)
    changed = False
    for uid in user_ids:
        if not bet_tracker.get(uid):
            continue
        settings = get_settings(uid)
        if now.hour != settings.get("autoreport_hour", 8):
            continue
        if settings.get("autoreport_daily") and settings.get("_ar_last_daily") != today_str:
            try:
                await send_period_report(context.bot, uid, uid, "daily", now - timedelta(days=1))
                settings["_ar_last_daily"] = today_str
                changed = True
            except Exception:
                logger.exception("daily autoreport failed for %s", uid)
        if (settings.get("autoreport_weekly") and now.weekday() == 0
                and settings.get("_ar_last_weekly") != today_str):
            try:
                await send_period_report(context.bot, uid, uid, "weekly", now - timedelta(days=7))
                settings["_ar_last_weekly"] = today_str
                changed = True
            except Exception:
                logger.exception("weekly autoreport failed for %s", uid)
        if (settings.get("autoreport_monthly") and now.day == 1
                and settings.get("_ar_last_monthly") != today_str):
            try:
                prev_month_anchor = datetime(now.year, now.month, 1) - timedelta(days=1)
                await send_period_report(context.bot, uid, uid, "monthly", prev_month_anchor)
                settings["_ar_last_monthly"] = today_str
                changed = True
            except Exception:
                logger.exception("monthly autoreport failed for %s", uid)
    if changed:
        persist_settings()



# ── The "/" menu in Telegram ────────────────────────────────────────────────
# This list is the ONLY thing that controls the command menu. Whatever was
# typed into BotFather once is stored server-side under the default scope and
# stays there forever until setMyCommands overwrites it — editing the code,
# adding handlers, or redeploying does nothing on its own. Publishing on every
# start means the menu can never drift from the handlers again.
MENU_COMMANDS = [
    ("start",     "What this bot does + the daily flow"),
    ("pending",   "Open bets — tap to settle Win/Loss/Void"),
    ("bets",      "Full bet history"),
    ("track",     "Track the last alert as a bet"),
    ("add",       "Log a bet manually (guided steps)"),
    ("calc",      "Quick stake from fair + your odds"),
    ("clv",       "Add closing odds to settled bets"),
    ("evclv",     "Stated EV vs realized CLV, per bet"),
    ("summary",   "P&L and ROI — today, 7d, all-time"),
    ("risk",      "Drawdown, exposure and losing runs"),
    ("sim",       "Replay your history under different settings"),
    ("graph",     "Charts — add a period like june or last30"),
    ("daily",     "Yesterday's recap with CLV analysis"),
    ("weekly",    "Last week's recap"),
    ("monthly",   "Last month's recap"),
    ("search",    "Find bets by text"),
    ("bank",      "Set or show your bankroll"),
    ("unit",      "Set stake unit (amount or % of bank)"),
    ("minev",     "Minimum EV to bet (high odds, low odds)"),
    ("maxev",     "EV sizing cap"),
    ("kelly",     "Kelly fraction used for sizing"),
    ("settings",  "View your current setup"),
    ("import",    "Import past bets from a Bet-Analytix CSV"),
    ("export",    "Export bets for Bet-Analytix"),
    ("more",      "Every command, grouped"),
    ("advanced",  "Advanced commands and tuning"),
]

# The owner also gets the tuning and admin commands.
OWNER_EXTRA_COMMANDS = [
    ("maxodds",    "Soft odds cap for staking"),
    ("highodds",   "Extreme-odds skip rule"),
    ("shrink",     "Share of claimed edge used when sizing"),
    ("autobank",   "Shrink stakes off the live bank in drawdowns"),
    ("scaleup",    "Bankroll ratchet settings"),
    ("maxunits",   "Max stake in units"),
    ("autoreport", "Automatic daily/weekly/monthly recaps"),
    ("exportraw",  "Full JSON dump of every bet"),
    ("undoimport", "Revert the last import"),
    ("reopen",     "Revert a settled bet to pending"),
    ("result",     "Settle a bet by number"),
    ("why",        "Explain the last stake calculation"),
    ("recommend",  "Suggested settings from your own history"),
    ("reexport",   "Recover bets stuck flagged as exported"),
    ("refreshmenu","Re-publish this command menu"),
    ("invite",     "Grant someone access"),
    ("revoke",     "Remove someone's access"),
]


def _bot_commands(pairs):
    return [BotCommand(c, d) for c, d in pairs]


async def publish_commands(app):
    """Push the command menu to Telegram on every startup.

    Also clears the all-private-chats scope: scopes are resolved most-specific
    first, so a list left there by an older version would keep shadowing the
    default one no matter how often the default is rewritten — a likely reason
    an old BotFather menu appears stuck."""
    try:
        await app.bot.delete_my_commands(scope=BotCommandScopeAllPrivateChats())
    except Exception:
        logger.debug("no all-private-chats command scope to clear")
    try:
        await app.bot.set_my_commands(_bot_commands(MENU_COMMANDS),
                                      scope=BotCommandScopeDefault())
        logger.info("Published %d commands to the Telegram menu.", len(MENU_COMMANDS))
        if OWNER_ID:
            await app.bot.set_my_commands(
                _bot_commands(MENU_COMMANDS + OWNER_EXTRA_COMMANDS),
                scope=BotCommandScopeChat(OWNER_ID))
            logger.info("Published owner menu (%d commands) to chat %s.",
                        len(MENU_COMMANDS) + len(OWNER_EXTRA_COMMANDS), OWNER_ID)
    except Exception:
        # never let a menu problem stop the bot from starting
        logger.exception("Could not publish the command menu")


async def cmd_refreshmenu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/refreshmenu — owner only. Re-push the menu and report what Telegram
    actually holds, so a stale menu can be told apart from a client-side cache."""
    user_id = update.message.from_user.id
    if OWNER_ID and user_id != OWNER_ID:
        await update.message.reply_text("Owner only.")
        return
    await publish_commands(context.application)
    try:
        default = await context.bot.get_my_commands(scope=BotCommandScopeDefault())
        mine = await context.bot.get_my_commands(scope=BotCommandScopeChat(user_id))
    except Exception as exc:
        await update.message.reply_text("Re-published, but couldn't read it back: " + str(exc))
        return
    await update.message.reply_text(
        "\u2705 Menu re-published.\n\n"
        "Telegram now holds *" + str(len(default)) + "* commands on the default scope"
        + (" and *" + str(len(mine)) + "* for this chat" if mine else "") + ".\n\n"
        "_If the \"/\" menu still looks old, that's your client's cache — fully close "
        "and reopen Telegram, or clear its cache. The server side is correct now._",
        parse_mode="Markdown")


def main():
    load_tracker()
    load_settings()
    load_allowed()
    # Generous network timeouts so a slow or briefly unreachable Telegram API
    # during boot or a long-poll doesn't instantly error out. The default
    # connect/read timeouts are short; on Railway's network the startup get_me()
    # call was timing out and killing the process.
    app = (
        Application.builder()
        .token(TOKEN)
        .connect_timeout(30.0)
        .read_timeout(30.0)
        .write_timeout(30.0)
        .pool_timeout(30.0)
        .get_updates_read_timeout(42.0)
        .post_init(publish_commands)
        .build()
    )
    app.add_handler(TypeHandler(Update, access_gate), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("more", cmd_more))
    app.add_handler(CommandHandler("settings", cmd_settings))
    app.add_handler(CommandHandler("bank", cmd_bank))
    app.add_handler(CommandHandler("unit", cmd_unit))
    app.add_handler(CommandHandler("kelly", cmd_kelly))
    app.add_handler(CommandHandler("maxunits", cmd_maxunits))
    app.add_handler(CommandHandler("minev", cmd_minev))
    app.add_handler(CommandHandler("maxodds", cmd_maxodds))
    app.add_handler(CommandHandler("maxev", cmd_maxev))
    app.add_handler(CommandHandler("highodds", cmd_highodds))
    app.add_handler(CommandHandler("pinn", cmd_pinn))
    app.add_handler(CommandHandler("shrink", cmd_shrink))
    app.add_handler(CommandHandler("autobank", cmd_autobank))
    app.add_handler(CommandHandler("scaleup", cmd_scaleup))
    app.add_handler(CommandHandler("why", cmd_why))
    app.add_handler(CommandHandler("track", cmd_track))
    app.add_handler(CommandHandler("export", cmd_export))
    app.add_handler(CommandHandler("exportraw", cmd_exportraw))
    app.add_handler(CommandHandler("result", cmd_result))
    app.add_handler(CommandHandler("reopen", cmd_reopen))
    app.add_handler(CommandHandler("bets", cmd_bets))
    app.add_handler(CommandHandler("search", cmd_search))
    app.add_handler(CallbackQueryHandler(on_bets_nav, pattern="^bets_(menu|months|sec_(pending|final)_(all|\\d{6})_\\d+)$"))
    app.add_handler(CommandHandler("stake", cmd_stake))
    app.add_handler(CommandHandler("blend", cmd_blend))
    app.add_handler(CommandHandler("recommend", cmd_recommend))
    app.add_handler(CommandHandler("pending", cmd_pending))
    app.add_handler(CommandHandler("summary", cmd_summary))
    app.add_handler(CommandHandler("risk", cmd_risk))
    app.add_handler(CommandHandler("sim", cmd_sim))
    app.add_handler(CommandHandler("graph", cmd_graph))
    app.add_handler(CommandHandler("invite", cmd_invite))
    app.add_handler(CommandHandler("revoke", cmd_revoke))
    app.add_handler(CallbackQueryHandler(on_track_button, pattern="^track_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_noop_button, pattern="^noop$"))
    app.add_handler(CallbackQueryHandler(on_select_bet, pattern="^selbet_\\d+_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_set_result_button, pattern="^res_\\d+_[WLV]_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_cashout_ask, pattern="^cashask_\\d+_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_delete_ask, pattern="^delask_\\d+_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_delete_confirmed, pattern="^delyes_\\d+_\\d+$"))
    app.add_handler(CommandHandler("calc", cmd_calc))
    app.add_handler(CommandHandler("daily", cmd_daily))
    app.add_handler(CommandHandler("weekly", cmd_weekly))
    app.add_handler(CommandHandler("monthly", cmd_monthly))
    app.add_handler(CommandHandler("autoreport", cmd_autoreport))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CallbackQueryHandler(on_add_sport, pattern="^addsport_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_add_skip, pattern="^addskip$"))
    app.add_handler(CallbackQueryHandler(on_add_cancel, pattern="^addcancel$"))
    app.add_handler(CommandHandler("clv", cmd_clv))
    app.add_handler(CommandHandler("evclv", cmd_evclv))
    app.add_handler(CallbackQueryHandler(on_evclv_nav, pattern="^evclv_(summary|list_\\d+)$"))
    app.add_handler(CallbackQueryHandler(on_clv_page, pattern="^clvpage_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_clv_select, pattern="^clvbet_\\d+_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_clv_skip, pattern="^clvskip_\\d+_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_pending_page, pattern="^(pendpage|overpage)_\\d+$"))
    app.add_handler(CallbackQueryHandler(on_hint_button, pattern="^hint_pinn$"))
    app.add_handler(CallbackQueryHandler(on_info_button, pattern="^info_"))
    app.add_handler(CallbackQueryHandler(on_combine_stake, pattern="^(comb|repl)_"))
    app.add_handler(CallbackQueryHandler(on_graph_button, pattern="^graph_all$"))
    app.add_handler(CallbackQueryHandler(on_graph_choice, pattern="^g_(overview|breakdown|trends|quality|clv|profiles|all)$"))
    app.add_handler(CallbackQueryHandler(on_graph_period_menu, pattern="^gp_menu$"))
    app.add_handler(CallbackQueryHandler(on_graph_period_choice, pattern="^gpp_"))
    app.add_handler(CommandHandler("import", cmd_import))
    app.add_handler(CommandHandler("advanced", cmd_advanced))
    app.add_handler(CommandHandler("refreshmenu", cmd_refreshmenu))
    app.add_handler(CommandHandler("undoimport", cmd_undoimport))
    app.add_handler(CommandHandler("reexport", cmd_reexport))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Daily/weekly/monthly recaps (opt-in via /autoreport). Requires the
    # optional job-queue extra (python-telegram-bot[job-queue], adds
    # APScheduler) — see requirements.txt. If it isn't installed,
    # app.job_queue is None and we skip scheduling rather than crash;
    # /daily /weekly /monthly still work as on-demand commands either way.
    if app.job_queue:
        app.job_queue.run_repeating(autoreport_job, interval=3600, first=30)
    else:
        logger.warning(
            "job_queue unavailable (install python-telegram-bot[job-queue]) — "
            "automatic /autoreport recaps are disabled; /daily, /weekly, /monthly still work on demand.")

    logger.info("Bot running...")
    # NOTE: run_polling() closes its own event loop on exit and is NOT safe to
    # call twice in the same process — an in-process retry loop here caused
    # "RuntimeError: Event loop is closed" on the second attempt, which
    # crashed the process anyway and produced a crash/restart loop that never
    # got past startup. The longer connect/read timeouts above (30s) already
    # absorb brief network blips; anything that still fails is a real problem,
    # so we let it crash cleanly and rely on Railway's own restart policy
    # rather than retrying inside the process.
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
