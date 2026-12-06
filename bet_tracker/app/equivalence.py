"""Synthetic-line detection: which Asian line does a set of bets add up to?

Every handicap-family football bet is a payoff function of one integer
variable: the goal difference d = home - away (1X2, European handicap, Asian
handicap, DNB, double chance) or the total goals g (over/under). Summing the
legs' returns for every value of that variable and comparing the result with
every Asian line tells us what the combination really is, e.g.

    EH Home (-1) + EH Draw (-1), draw stake sized to refund  ->  AH Home -1
    same, draw stake sized to refund only half                ->  AH Home -1.25
    Over 2.5 + Over 3, equal stakes                           ->  Over 2.75

No LLM is involved: the model only reads the bets, this module does the maths.
"""

from dataclasses import dataclass

DIFF_TYPES = {"MATCH_1X2", "EURO_HANDICAP", "ASIAN_HANDICAP", "DNB", "DOUBLE_CHANCE"}
TOTAL_TYPES = {"TOTAL", "ASIAN_TOTAL"}

DIFF_RANGE = range(-8, 9)
TOTAL_RANGE = range(0, 13)
AH_LINES = [x / 4 for x in range(-16, 17)]        # -4.00 .. +4.00
TOTAL_LINES = [x / 4 for x in range(1, 33)]        # 0.25 .. 8.00

# An exact match must reproduce every outcome within this share of the total
# stake (absorbs stakes rounded to the cent). Manual joins (/unir) accept
# anything up to APPROX_TOL as long as the losing outcomes really lose.
EXACT_TOL = 0.015
APPROX_TOL = 0.30


def axis_of(leg):
    mt = leg.get("market_type")
    if mt in DIFF_TYPES:
        return "diff"
    if mt in TOTAL_TYPES:
        return "total"
    return None


def _asian(margin, line, odds):
    """Unit-stake return of an Asian bet whose adjusted result is margin+line.
    Quarter lines are split into two half-stakes on the neighbouring lines."""
    halves = [line - 0.25, line + 0.25] if (line * 4) % 2 == 1 else [line]
    total = 0.0
    for h in halves:
        v = margin + h
        total += odds if v > 0 else (1.0 if v == 0 else 0.0)
    return total / len(halves)


def unit_return(leg, x):
    """Return per unit staked on `leg` when the axis variable equals x, or None
    if the leg can't be expressed on that axis."""
    mt = leg.get("market_type")
    side = leg.get("team_side")
    odds = float(leg["odds"])
    line = leg.get("line")
    if mt == "MATCH_1X2" or mt == "EURO_HANDICAP":
        adj = x
        if mt == "EURO_HANDICAP":
            if leg.get("home_handicap") is None:
                return None
            adj = x + float(leg["home_handicap"])
        hit = {"home": adj > 0, "draw": adj == 0, "away": adj < 0}.get(side)
        return None if hit is None else (odds if hit else 0.0)
    if mt == "DOUBLE_CHANCE":
        hit = {"home_draw": x >= 0, "home_away": x != 0, "draw_away": x <= 0}.get(side)
        return None if hit is None else (odds if hit else 0.0)
    if mt == "DNB":
        if side not in ("home", "away"):
            return None
        return _asian(x if side == "home" else -x, 0.0, odds)
    if mt == "ASIAN_HANDICAP":
        if side not in ("home", "away") or line is None:
            return None
        return _asian(x if side == "home" else -x, float(line), odds)
    if mt in TOTAL_TYPES:
        if line is None:
            return None
        if side == "over":
            return _asian(x, -float(line), odds)
        if side == "under":
            return _asian(-x, float(line), odds)
    return None


def _shape(margin, line):
    """(a, b) such that the unit return of an Asian bet is a + b*odds."""
    halves = [line - 0.25, line + 0.25] if (line * 4) % 2 == 1 else [line]
    a = b = 0.0
    for h in halves:
        v = margin + h
        if v > 0:
            b += 1
        elif v == 0:
            a += 1
    return a / len(halves), b / len(halves)


def _candidates(axis):
    if axis == "diff":
        for side in ("home", "away"):
            for line in AH_LINES:
                yield side, line, (lambda x, s=side, l=line: _shape(x if s == "home" else -x, l))
    else:
        for line in TOTAL_LINES:
            yield "over", line, (lambda x, l=line: _shape(x, -l))
            yield "under", line, (lambda x, l=line: _shape(-x, l))


@dataclass
class Fit:
    axis: str          # "diff" | "total"
    side: str          # home | away | over | under
    line: float
    odds: float        # effective odds when the whole stake wins
    stake: float
    exact: bool
    max_error: float   # worst outcome mismatch, as a share of the stake


def fit(legs, allow_approx=False):
    """Best Asian line equivalent to `legs` (dicts with market_type, team_side,
    line, home_handicap, odds, stake), or None."""
    if not legs:
        return None
    axes = {axis_of(l) for l in legs}
    if len(axes) != 1 or None in axes:
        return None
    axis = axes.pop()
    xs = DIFF_RANGE if axis == "diff" else TOTAL_RANGE
    stake = sum(float(l["stake"]) for l in legs)
    if stake <= 0:
        return None
    ret = {}
    for x in xs:
        total = 0.0
        for l in legs:
            u = unit_return(l, x)
            if u is None:
                return None
            total += float(l["stake"]) * u
        ret[x] = total / stake

    best = None
    for side, line, shape in _candidates(axis):
        shapes = {x: shape(x) for x in xs}
        full = [ret[x] for x in xs if shapes[x] == (0.0, 1.0)]
        if not full or not any(s == (0.0, 0.0) for s in shapes.values()):
            continue
        odds = sum(full) / len(full)
        if odds <= 1.0:
            continue
        err = 0.0
        losing_ok = True
        for x in xs:
            a, b = shapes[x]
            diff = abs(ret[x] - (a + b * odds))
            if a == 0 and b == 0 and ret[x] > EXACT_TOL:
                losing_ok = False
            err = max(err, diff)
        if not losing_ok:
            continue
        if best is None or err < best.max_error - 1e-9:
            best = Fit(axis, side, line, round(odds, 4), round(stake, 2), err <= EXACT_TOL, err)
    if best is None:
        return None
    if best.exact or (allow_approx and best.max_error <= APPROX_TOL):
        return best
    return None


def fmt_line(line):
    s = ("%.2f" % line).rstrip("0").rstrip(".")
    return ("+" + s) if line > 0 else s


def fit_label(f, home="Local", away="Visitante"):
    if f.axis == "total":
        return ("Más de " if f.side == "over" else "Menos de ") + fmt_line(f.line).lstrip("+")
    team = home if f.side == "home" else away
    if abs(f.line) < 1e-9:
        return team + " sin empate (DNB)"              # AH 0: the draw refunds
    return team + " AH " + fmt_line(f.line)
