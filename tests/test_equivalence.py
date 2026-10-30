import pytest

from app.equivalence import fit, fit_label, unit_return


def eh(side, home_handicap, odds, stake):
    return {"market_type": "EURO_HANDICAP", "team_side": side,
            "home_handicap": home_handicap, "odds": odds, "stake": stake, "line": None}


def total(side, line, odds, stake):
    return {"market_type": "TOTAL", "team_side": side, "line": line,
            "odds": odds, "stake": stake}


def test_eh_plus_draw_sized_to_refund_is_ah_minus_1():
    # draw stake s so that 4.00*s == 10 + s  ->  s = 10/3
    legs = [eh("home", -1, 2.10, 10), eh("draw", -1, 4.00, 10 / 3)]
    f = fit(legs)
    assert f and f.exact
    assert (f.axis, f.side, f.line) == ("diff", "home", -1.0)
    assert f.odds == pytest.approx(21 / (40 / 3), abs=1e-3)   # 1.575
    assert fit_label(f, "Real Madrid", "Getafe") == "Real Madrid AH -1"


def test_eh_plus_draw_half_refund_is_ah_minus_1_25():
    # at d=1 the pair must return half the total stake: 4s = (10+s)/2
    s = 10 / 7
    f = fit([eh("home", -1, 2.10, 10), eh("draw", -1, 4.00, s)])
    assert f and f.exact
    assert (f.side, f.line) == ("home", -1.25)
    assert f.odds == pytest.approx(21 / (10 + s), abs=1e-3)


def test_eh_plus_draw_half_win_is_ah_minus_0_75():
    # at d=1 the pair returns T*(1+o)/2 with o = 21/T: 8s = 31 + s
    s = 31 / 7
    f = fit([eh("home", -1, 2.10, 10), eh("draw", -1, 4.00, s)])
    assert f and f.exact
    assert (f.side, f.line) == ("home", -0.75)


def test_away_side_with_cents_rounding():
    # away team AH +1 built from EH Away(+1 for away => home -1 view is +... )
    # EH home_handicap +1 means home gets +1: away wins EH if d <= -2,
    # draw if d == -1. Away EH win + draw sized to refund == AH away -1.
    legs = [eh("away", +1, 3.00, 10.00), eh("draw", +1, 4.50, 2.86)]  # 10/3.5 rounded
    f = fit(legs)
    assert f and f.exact
    assert (f.side, f.line) == ("away", -1.0)


def test_single_eh_is_ah_minus_1_5():
    f = fit([eh("home", -1, 2.10, 10)])
    assert f and f.exact and (f.side, f.line) == ("home", -1.5)


def test_1x2_plus_draw_refund_is_dnb():
    legs = [{"market_type": "MATCH_1X2", "team_side": "home", "odds": 2.0, "stake": 10},
            {"market_type": "MATCH_1X2", "team_side": "draw", "odds": 3.5, "stake": 4}]
    f = fit(legs)
    assert f and f.exact and (f.side, f.line) == ("home", 0.0)
    assert f.odds == pytest.approx(20 / 14, abs=1e-3)


def test_over_2_5_plus_over_3_equal_odds_is_exact_over_2_75():
    f = fit([total("over", 2.5, 1.90, 10), total("over", 3.0, 1.90, 10)])
    assert f and f.exact
    assert (f.axis, f.side, f.line) == ("total", "over", 2.75)
    assert fit_label(f) == "Más de 2.75"


def test_over_2_5_plus_over_3_different_odds_needs_manual_join():
    legs = [total("over", 2.5, 1.80, 10), total("over", 3.0, 2.20, 10)]
    assert fit(legs) is None                      # not suggested automatically
    f = fit(legs, allow_approx=True)              # /unir accepts it
    assert f and not f.exact
    assert (f.side, f.line) == ("over", 2.75)
    assert f.odds == pytest.approx(2.0)


def test_under_combo():
    f = fit([total("under", 2.5, 1.90, 10), total("under", 2.0, 1.90, 10)])
    assert f and f.exact and (f.side, f.line) == ("under", 2.25)


def test_mixed_axes_rejected():
    assert fit([eh("home", -1, 2.1, 10), total("over", 2.5, 1.9, 10)], allow_approx=True) is None


def test_unrelated_bets_not_grouped():
    # home win + away win: both sides cover, never a single Asian line
    legs = [{"market_type": "MATCH_1X2", "team_side": "home", "odds": 2.0, "stake": 10},
            {"market_type": "MATCH_1X2", "team_side": "away", "odds": 4.0, "stake": 5}]
    assert fit(legs, allow_approx=True) is None


def test_unit_return_quarter_line():
    leg = {"market_type": "ASIAN_HANDICAP", "team_side": "home", "line": -0.75, "odds": 2.0}
    assert unit_return(leg, 2) == 2.0
    assert unit_return(leg, 1) == 1.5      # half win
    assert unit_return(leg, 0) == 0.0
