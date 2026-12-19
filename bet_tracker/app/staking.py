"""How much to put on a line alert: Kelly on the estimated edge, with its own
fraction and cap for late pre-match alerts (line moved by a line-up change,
the best ones) and live ones, in whole euros.

    /stake                      shows the plan
    /stake banca 800            bankroll (euros)
    /stake prematch 25% 25      Kelly fraction and cap (euros) for pre-match
    /stake live 15% 16          the same for live
    /stake min 2                minimum EV (%) to bet at all
"""

import json
import re

from . import db
from .config import now_local

KEY = "stake_plan"
DEFAULT = {"bank": None, "pre": {"kelly": 0.25, "max": 25.0}, "live": {"kelly": 0.15, "max": 16.0}, "min_ev": 2.0}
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
    p = {"bank": saved.get("bank"), "min_ev": saved.get("min_ev", DEFAULT["min_ev"]),
         "pre": dict(DEFAULT["pre"], **(saved.get("pre") or {})),
         "live": dict(DEFAULT["live"], **(saved.get("live") or {}))}
    unit = _unit(user_id)
    p["unit"] = unit
    if not p["bank"]:                        # OddsHub's plan: a bankroll of 100 units
        p["bank_from_unit"] = bool(unit)
        p["bank"] = 100 * unit if unit else None
    return p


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
    m = re.fullmatch(r"(pre(?:match|partido)?|prev(?:ia)?|live|directo|vivo)\s*" + num + r"\s*%?(?:\s*(?:max|máx|tope)?\s*" + num + r"\s*€?)?", t)
    if m:
        k = "live" if m.group(1) in ("live", "directo", "vivo") else "pre"
        frac = float(m.group(2)) / 100
        if not 0 < frac <= 1:
            return "La fracción de Kelly va de 1 % a 100 %."
        saved[k] = dict(saved.get(k) or {}, kelly=frac, **({"max": float(m.group(3))} if m.group(3) else {}))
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


def stake(user_id, e, live):
    """{eur, units, kind, kelly, capped, reason} for estimate `e` (edge.estimate)."""
    p = plan(user_id)
    kind = "live" if live else "pre"
    rule = p[kind]
    out = {"kind": kind, "kelly": rule["kelly"], "max": rule["max"], "eur": 0, "units": None,
           "capped": False, "reason": None, "too_good": e["ev"] * 100 > TOO_GOOD}
    if not p["bank"]:
        out["reason"] = "nobank"
        return out
    if e["ev"] * 100 < p["min_ev"]:
        out["reason"] = "low"
        return out
    eur = p["bank"] * rule["kelly"] * kelly(e["win"], e["lose"], e["odds"])
    if eur > rule["max"]:
        eur, out["capped"] = rule["max"], True
    out["eur"] = int(round(eur))
    if p["unit"]:
        out["units"] = out["eur"] / p["unit"]
    return out


def describe(user_id, e, live):
    """The stake line under the edge (HTML)."""
    s = stake(user_id, e, live)
    what = "late prematch" if s["kind"] == "pre" else "directo"
    warn = ("\n⚠️ <b>EV muy alto</b>: ¿la alerta va atrasada, el lado está cambiado o falta el marcador "
            "(p. ej. <code>14:9</code>)? Compruébalo antes de meterle el máximo." if s["too_good"] else "")
    if s["reason"] == "nobank":
        return "💶 Stake: dime tu banca con <code>/stake banca 800</code>." + warn
    if s["reason"] == "low":
        return "💶 Stake: <b>no apostar</b> (EV por debajo de tu mínimo, %s %%)." % _n(plan(user_id)["min_ev"]) + warn
    if not s["eur"]:
        return "💶 Stake: <b>0 €</b> (no llega a 1 €)." + warn
    units = " (%s u)" % _n(round(s["units"], 1)) if s["units"] else ""
    return "💶 Stake: <b>%d €</b>%s · %s, Kelly %s %%%s%s" % (
        s["eur"], units, what, _n(round(s["kelly"] * 100, 1)), " · tope" if s["capped"] else "", warn)


def _n(x):
    return ("%g" % x).replace(".", ",")


def plan_text(user_id):
    p = plan(user_id)
    bank = ("%s € (100 u de %s €, la unidad de OddsHub)" % (_n(p["bank"]), _n(p["unit"])) if p.get("bank_from_unit")
            else "%s €" % _n(p["bank"]) if p["bank"] else "sin poner")
    return ("<b>💶 Stake de las alertas de línea</b>\n"
            "Banca: %s\n"
            "Late prematch: Kelly %s %%, máx. %s €\n"
            "Directo: Kelly %s %%, máx. %s €\n"
            "EV mínimo: %s %%\n\n"
            "Cambiarlo:\n<code>/stake banca 800</code>\n<code>/stake prematch 25%% 25</code>\n"
            "<code>/stake live 15%% 16</code>\n<code>/stake min 2</code>" % (
                bank, _n(round(p["pre"]["kelly"] * 100, 1)), _n(p["pre"]["max"]),
                _n(round(p["live"]["kelly"] * 100, 1)), _n(p["live"]["max"]), _n(p["min_ev"])))
