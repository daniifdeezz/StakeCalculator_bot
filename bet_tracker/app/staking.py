"""How much to put on a line alert: Kelly on the estimated edge, with its own
fraction and cap for late pre-match alerts (line moved by a line-up change,
the best ones) and live ones, in whole euros.

    /stake                      shows the plan
    /stake banca 800            bankroll (euros)
    /stake prematch 25%         Kelly fraction for pre-match
    /stake live 15%             the same for live
    /stake tramos prematch 8:3 15:5 30:10
                                caps by EV: from 8 % EV up to 3 units, from 15 % 5u...
    /stake min 2                minimum EV (%) to bet at all

The cap is for the whole alert: what you already have on it (the bets linked
to it, at any bookmaker, line or odds) counts, so a second line elsewhere
("-13.5 @1.95" after 40 € on -12.5) only gets what is left up to the cap.
"""

import json
import re

from . import db
from .config import now_local

KEY = "stake_plan"
# caps by EV, in units: [EV from (%), cap]; below the first, the first one's
TIERS = {"pre": [[8, 3], [15, 5], [30, 10]], "live": [[8, 2], [15, 3], [30, 5]]}
DEFAULT = {"bank": None, "pre": {"kelly": 0.25, "tiers": TIERS["pre"]},
           "live": {"kelly": 0.15, "tiers": TIERS["live"]}, "min_ev": 8.0}
TOO_GOOD = 25.0          # EV (%) above which the alert is more likely behind than a gift


def _unit(user_id):
    from .unit_table import load, unit_at
    steps = load(user_id)
    return unit_at(steps, now_local().strftime("%Y-%m-%d %H:%M")) if steps else None


def plan(user_id):
    try:
        saved = json.loads(db.setting(user_id, KEY) or "{}")
    except ValueError:
        saved = {}
    p = {"bank": saved.get("bank"), "min_ev": saved.get("min_ev", DEFAULT["min_ev"])}
    for k in ("pre", "live"):                # a flat "max" of before is left behind
        p[k] = dict(DEFAULT[k], **{x: v for x, v in (saved.get(k) or {}).items() if x != "max"})
    unit = _unit(user_id)
    p["unit"] = unit
    if not p["bank"]:                        # OddsHub's plan: a bankroll of 100 units
        p["bank_from_unit"] = bool(unit)
        p["bank"] = 100 * unit if unit else None
    p["unit_eur"] = unit or (p["bank"] / 100 if p["bank"] else None)   # what a unit of the caps is
    return p


def for_extension(user_id):
    """The same plan for the extension, so that its stakes are the bot's: what
    is None (no bankroll nor unit told) it takes from OddsHub's plan."""
    p = plan(user_id)
    return {"bank": p["bank"], "unit": p["unit_eur"], "min_ev": p["min_ev"],
            **{k: {"kelly": p[k]["kelly"], "tiers": sorted(p[k]["tiers"])} for k in ("pre", "live")}}


def _save(user_id, p):
    db.set_setting(user_id, KEY, json.dumps({k: p[k] for k in ("bank", "pre", "live", "min_ev") if k in p}))


def update(user_id, text):
    """Apply "/stake ..." words. -> error text or None."""
    try:
        saved = json.loads(db.setting(user_id, KEY) or "{}")
    except ValueError:
        saved = {}
    t = " ".join((text or "").lower().replace(",", ".").split())
    num = r"(\d+(?:\.\d+)?)"
    m = re.fullmatch(r"(?:banca|bank)\s*" + num + r"\s*€?", t)
    if m:
        saved["bank"] = float(m.group(1))
        _save(user_id, saved)
        return None
    kind = r"(pre(?:match|partido)?|prev(?:ia)?|live|directo|vivo)"
    m = re.fullmatch(r"(?:tramos?|topes?)\s*" + kind + r"((?:\s*\d+(?:\.\d+)?\s*%?\s*[:=]\s*\d+(?:\.\d+)?\s*u?)+)", t)
    if m:
        k = "live" if m.group(1) in ("live", "directo", "vivo") else "pre"
        tiers = sorted([float(a), float(b)] for a, b in re.findall(r"(\d+(?:\.\d+)?)\s*%?\s*[:=]\s*(\d+(?:\.\d+)?)", m.group(2)))
        saved[k] = {x: v for x, v in (saved.get(k) or {}).items() if x != "max"}
        saved[k]["tiers"] = tiers
        _save(user_id, saved)
        return None
    m = re.fullmatch(kind + r"\s*" + num + r"\s*%?", t)
    if m:
        k = "live" if m.group(1) in ("live", "directo", "vivo") else "pre"
        frac = float(m.group(2)) / 100
        if not 0 < frac <= 1:
            return "La fracción de Kelly va de 1 % a 100 %."
        saved[k] = {x: v for x, v in (saved.get(k) or {}).items() if x != "max"}
        saved[k]["kelly"] = frac
        _save(user_id, saved)
        return None
    m = re.fullmatch(r"(?:min|mín|minimo|mínimo)\s*(?:ev)?\s*" + num + r"\s*%?", t)
    if m:
        saved["min_ev"] = float(m.group(1))
        _save(user_id, saved)
        return None
    return "No lo entiendo."


def kelly(win, lose, odds):
    """Kelly's share of the bankroll with pushes: the f maximising
    win·ln(1+f(o-1)) + lose·ln(1-f) (a push leaves the money as it was)."""
    b = odds - 1
    if b <= 0 or win + lose <= 0:
        return 0.0
    return max(0.0, (win * b - lose) / (b * (win + lose)))


def cap_units(tiers, ev_pct):
    """The cap (units) of the tier `ev_pct` falls in (the first one below it)."""
    tiers = sorted(tiers)
    cap = tiers[0][1]
    for at, units in tiers:
        if ev_pct >= at:
            cap = units
    return cap


AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:€|e\b|eur(?:os?)?\b|pavos\b|lereles\b)|€\s*(\d+(?:[.,]\d+)?)", re.I)
ODDS = re.compile(r"@\s*(\d+(?:[.,]\d+)?)")
BOOKS = ("betfair", "retabet", "pokerstars", "winamax", "paf", "luckia", "888", "betano", "speedybet",
         "bet365", "codere", "bwin", "sportium", "william hill", "marcaapuestas", "kirolbet", "leovegas")


def note_bet(user_id, pick_id, text):
    """Your answer to an alert with money ("40€ -12.5 @1.83 betfair"), one bet
    per line (two lines at the same casa: two lines): kept on the alert at
    once, so its cap counts them before the bets are saved. -> the bets kept."""
    if not pick_id:
        return []
    new, book = [], None
    for part in (text or "").splitlines():
        m = AMOUNT.search(part)
        low = part.lower()
        book = next((x.title() for x in BOOKS if x in low), None) or book      # the casa of the line before
        if not m:
            continue
        o = ODDS.search(part)
        new.append({"stake": float((m.group(1) or m.group(2)).replace(",", ".")),
                    "odds": float(o.group(1).replace(",", ".")) if o else None,
                    "bookmaker": book, "at": now_local().strftime("%Y-%m-%d %H:%M")})
    if not new:
        return []
    key = "alert_bets:%d" % pick_id
    try:
        had = json.loads(db.setting(user_id, key) or "[]")
    except ValueError:
        had = []
    db.set_setting(user_id, key, json.dumps(had + new))
    return new


def placed(user_id, pick_id):
    """The bets you have on an alert: those linked to its pick, and the ones you
    answered it with (once each): [{stake, odds, bookmaker}]."""
    if not pick_id:
        return []
    with db.conn() as c:
        saved = [dict(r) for r in c.execute(
            "SELECT id, stake, odds, bookmaker FROM bets WHERE user_id=? AND pick_id=? "
            "AND state NOT IN ('discarded', 'oddshub') AND COALESCE(stake, 0) > 0", (user_id, pick_id))]
    try:
        noted = json.loads(db.setting(user_id, "alert_bets:%d" % pick_id) or "[]")
    except ValueError:
        noted = []
    left = list(saved)
    out = list(saved)
    for b in noted:                          # the same bet, saved since: counted once
        twin = next((s for s in left if abs(s["stake"] - b["stake"]) < 0.01
                     and (not b["odds"] or not s["odds"] or abs(s["odds"] - b["odds"]) < 0.005)), None)
        if twin:
            left.remove(twin)
        else:
            out.append(b)
    return out


def stake(user_id, e, live, already=0.0):
    """{eur, units, kind, kelly, cap, capped, already, reason} for estimate `e`
    (edge.estimate); `already`: euros you have on the alert, counted in its cap."""
    p = plan(user_id)
    kind = "live" if live else "pre"
    rule = p[kind]
    out = {"kind": kind, "kelly": rule["kelly"], "cap": None, "cap_units": None, "eur": 0, "units": None,
           "capped": False, "already": already or 0.0, "reason": None, "too_good": e["ev"] * 100 > TOO_GOOD}
    if not p["bank"]:
        out["reason"] = "nobank"
        return out
    if e["ev"] * 100 < p["min_ev"]:
        out["reason"] = "low"
        return out
    out["cap_units"] = cap_units(rule["tiers"], e["ev"] * 100)
    out["cap"] = cap = out["cap_units"] * p["unit_eur"]
    eur = p["bank"] * rule["kelly"] * kelly(e["win"], e["lose"], e["odds"])
    if eur > cap:
        eur, out["capped"] = cap, True
    out["eur"] = max(0, int(round(eur - out["already"])))
    if p["unit"]:
        out["units"] = out["eur"] / p["unit"]
    return out


def describe(user_id, e, live, pick_id=None):
    """The stake line under the edge (HTML); what you have on the alert
    (`pick_id`) is taken from its cap."""
    bets = placed(user_id, pick_id)
    s = stake(user_id, e, live, sum(b["stake"] for b in bets))
    what = "late prematch" if s["kind"] == "pre" else "directo"
    warn = ("\n⚠️ <b>EV muy alto</b>: ¿la alerta va atrasada, el lado está cambiado o falta el marcador "
            "(p. ej. <code>14:9</code>)? Compruébalo antes de meterle el máximo." if s["too_good"] else "")
    if s["reason"] == "nobank":
        return "💶 Stake: dime tu banca con <code>/stake banca 800</code>." + warn
    if s["reason"] == "low":
        return "💶 Stake: <b>no apostar</b> (EV por debajo de tu mínimo, %s %%)." % _n(plan(user_id)["min_ev"]) + warn
    have = ""
    if bets:
        have = "\nLlevas <b>%s €</b> en esta alerta (%s) · tope %s € (%s u con EV %s %%)" % (
            _n(round(s["already"], 2)), ", ".join(_bet(b) for b in bets[:4]) + (" …" if len(bets) > 4 else ""),
            _n(round(s["cap"])), _n(s["cap_units"]), _n(round(e["ev"] * 100, 1)))
    if not s["eur"]:
        if bets:
            return "💶 Stake: <b>0 €</b>: ya tienes lo que toca en esta alerta." + have + warn
        return "💶 Stake: <b>0 €</b> (no llega a 1 €)." + warn
    units = " (%s u)" % _n(round(s["units"], 1)) if s["units"] else ""
    more = " más" if bets else ""
    return "💶 Stake: <b>%d €%s</b>%s · %s, Kelly %s %%%s%s%s" % (
        s["eur"], more, units, what, _n(round(s["kelly"] * 100, 1)),
        " · tope %s €" % _n(round(s["cap"])) if s["capped"] and not bets else "", have, warn)


def _bet(b):
    """40 € @1.83 Betfair"""
    return ("%s € @%s %s" % (_n(round(b["stake"], 2)), _n(b["odds"]) if b.get("odds") else "?",
                             b.get("bookmaker") or "")).strip()


def _n(x):
    return ("%g" % x).replace(".", ",")


def plan_text(user_id):
    p = plan(user_id)
    bank = ("%s € (100 u de %s €, la unidad de OddsHub)" % (_n(p["bank"]), _n(p["unit"])) if p.get("bank_from_unit")
            else "%s €" % _n(p["bank"]) if p["bank"] else "sin poner")
    ue = p["unit_eur"]

    def tiers(k):
        ts = sorted(p[k]["tiers"])
        out = []
        for i, (at, u) in enumerate(ts):
            rng = ("%s–%s %%" % (_n(at), _n(ts[i + 1][0])) if i + 1 < len(ts) else "≥ %s %%" % _n(at))
            out.append("  EV %s: hasta %s u%s" % (rng, _n(u), " (%s €)" % _n(round(u * ue)) if ue else ""))
        return "\n".join(out)
    return ("<b>💶 Stake de las alertas de línea</b>\n"
            "Banca: %s\n"
            "Late prematch: Kelly %s %%\n%s\n"
            "Directo: Kelly %s %%\n%s\n"
            "EV mínimo: %s %%\n"
            "El tope es por alerta: lo que ya llevas en ella (cualquier casa, línea o cuota) cuenta.\n\n"
            "Cambiarlo:\n<code>/stake banca 800</code>\n<code>/stake prematch 25%%</code>\n"
            "<code>/stake live 15%%</code>\n<code>/stake tramos prematch 8:3 15:5 30:10</code>\n"
            "<code>/stake tramos live 8:2 15:3 30:5</code>\n<code>/stake min 8</code>" % (
                bank, _n(round(p["pre"]["kelly"] * 100, 1)), tiers("pre"),
                _n(round(p["live"]["kelly"] * 100, 1)), tiers("live"), _n(p["min_ev"])))
