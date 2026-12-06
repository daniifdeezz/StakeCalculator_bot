"""Which pick is a bet's: the same market, the same side, the same part of
the match, the same player. Cases found looking for wrong links."""

import pytest

from app import picks

RM = dict(event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe")
BAR = dict(event="FC Barcelona vs Atlético de Madrid", home="FC Barcelona", away="Atlético de Madrid")


def bet(market_raw, selection, market_type="OTHER", team_side="other", line=None, match=RM, **kw):
    return dict(match, market_raw=market_raw, selection=selection, market_type=market_type,
                team_side=team_side, line=line, **kw)


def pk(market, line=None, match=RM):
    return {"home": match["home"], "away": match["away"], "market": market, "line": line}


DIFFERENT = [
    # another market
    (bet("Lamine Yamal - Faltas recibidas", "Lamine Yamal 2+ faltas recibidas", "PLAYER_PROP", match=BAR),
     pk("Número de tiros Menos de 29,5", 29.5, BAR)),
    (bet("Total goles", "Más de 9.5", "TOTAL", "over", 9.5), pk("Córners más de 9.5", 9.5)),
    (bet("Total goles", "Más de 4.5", "TOTAL", "over", 4.5), pk("Tarjetas más de 4.5", 4.5)),
    (bet("Total", "Menos de 29.5", "TOTAL", "under", 29.5), pk("Número de tiros Menos de 29,5", 29.5)),
    (bet("Ambos marcan", "Sí", "BTTS", "yes"), pk("Ambos marcan y más de 2.5")),
    (bet("Tiros de esquina", "Más de 9.5", "OTHER", "over", 9.5), pk("Total tiros más de 9.5", 9.5)),
    (bet("Resultado exacto", "2-1", "CORRECT_SCORE"), pk("1X2 Real Madrid")),
    (bet("Amarillas", "Más de 4.5", "OTHER", "over", 4.5), pk("Más de 4.5 goles", 4.5)),
    (bet("Tiros a puerta", "Más de 8.5", "OTHER", "over", 8.5), pk("Número de tiros Más de 8.5", 8.5)),
    (bet("Ambos marcan", "Sí", "BTTS", "yes"), pk("U2.5")),
    (bet("Real Madrid - Más de 1.5 goles", "Real Madrid Más de 1.5", "TEAM_TOTAL", "over", 1.5),
     pk("Real Madrid -1.5", -1.5)),
    (bet("Realiza 2 o más remates", "Davide Frattesi", "OTHER", match=BAR), pk("Número de tiros Menos de 29,5", 29.5, BAR)),
    (bet("Total de puntos", "Más de 225.5", "TOTAL", "over", 225.5), pk("Jokic más de 25.5 puntos", 25.5)),
    # another side
    (bet("Total goles", "Menos de 2.5", "TOTAL", "under", 2.5), pk("Más de 2.5 goles", 2.5)),
    (bet("Total goles", "Under 2.5", "TOTAL", "under", 2.5), pk("Over 2.5", 2.5)),
    (bet("Hándicap asiático", "Getafe +1.5", "ASIAN_HANDICAP", "away", 1.5), pk("Hándicap Real Madrid -1.5", -1.5)),
    (bet("Hándicap asiático", "Real Madrid +1.5", "ASIAN_HANDICAP", "home", 1.5), pk("Hándicap Real Madrid -1.5", -1.5)),
    (bet("Hándicap asiático", "Getafe -1.5", "ASIAN_HANDICAP", "away", -1.5), pk("Real Madrid -1.5", -1.5)),
    (bet("1X2", "Getafe", "MATCH_1X2", "away"), pk("1X2 Real Madrid")),
    (bet("1X2", "Real Madrid", "MATCH_1X2", "home"), pk("Empate")),
    (bet("1X2", "Empate", "MATCH_1X2", "draw"), pk("Ganador: Real Madrid")),
    (bet("1X2", "Empate", "MATCH_1X2", "draw"), pk("Real Madrid DNB")),
    (bet("Ambos marcan", "No", "BTTS", "no"), pk("Ambos marcan: Sí")),
    (bet("Ambos marcan", "Sí", "BTTS", "yes"), pk("BTTS No")),
    (bet("Goles de Getafe", "Getafe Más de 1.5", "TEAM_TOTAL", "over", 1.5), pk("Real Madrid más de 1.5", 1.5)),
    (bet("1X2", "Getafe", "MATCH_1X2", "away"), pk("AH Real Madrid -0.5", -0.5)),
    (bet("Hándicap asiático", "Getafe -0.5", "ASIAN_HANDICAP", "away", -0.5), pk("Ganador: Real Madrid")),
    (bet("Doble oportunidad", "Real Madrid o empate", "DOUBLE_CHANCE", "home_draw"), pk("1X2 Real Madrid")),
    (bet("Hándicap europeo", "Empate (Real Madrid -1)", "EURO_HANDICAP", "draw", home_handicap=-1),
     pk("Hándicap Real Madrid -1", -1)),
    # another part of the match
    (bet("1ª parte - Total goles", "Más de 0.5", "TOTAL", "over", 0.5), pk("Más de 0.5 goles", 0.5)),
    (bet("Total goles", "Más de 0.5", "TOTAL", "over", 0.5), pk("Over 0.5 1st half", 0.5)),
    (bet("Total goles", "Más de 0.5", "TOTAL", "over", 0.5), pk("HT Over 0.5", 0.5)),
    (bet("1er cuarto - Total puntos", "Más de 55.5", "TOTAL", "over", 55.5), pk("Over 55.5", 55.5)),
    (bet("Resultado 1ª parte", "Real Madrid", "MATCH_1X2", "home"), pk("1X2 Real Madrid")),
    (bet("Ganador del 1er set", "Alcaraz", "OTHER", match=dict(event="Alcaraz vs Sinner", home="Alcaraz", away="Sinner")),
     pk("Gana Alcaraz", None, dict(home="Alcaraz", away="Sinner"))),
    (bet("Total juegos", "Más de 3.5", "TOTAL", "over", 3.5), pk("Total sets over 3.5", 3.5)),
]

SAME = [
    (bet("Total de tiros", "Menos de 29.5", "TOTAL", "under", 29.5, match=BAR), pk("Número de tiros Menos de 29,5", 29.5, BAR)),
    (bet("Tiros de esquina", "Más de 9.5", "OTHER", "over", 9.5), pk("Córners más de 9.5", 9.5)),
    (bet("Both Teams to Score", "Yes", "BTTS", "yes"), pk("Ambos marcan")),
    (bet("Más/Menos", "Más 2.5", "TOTAL", "over", 2.5), pk("Over 2.5", 2.5)),
    (bet("Total goles", "Más de 2.5", "TOTAL", "over", 2.5), pk("Total 2.5 Over", 2.5)),
    (bet("Hándicap asiático", "Real Madrid +0.5", "ASIAN_HANDICAP", "home", 0.5), pk("Doble oportunidad 1X")),
    (bet("Hándicap asiático", "Real Madrid 0", "ASIAN_HANDICAP", "home", 0.0), pk("Real Madrid DNB")),
    (bet("Doble oportunidad", "Real Madrid o empate", "DOUBLE_CHANCE", "home_draw"), pk("AH Real Madrid +0.5", 0.5)),
    (bet("1X2", "Real Madrid", "MATCH_1X2", "home"), pk("Hándicap Real Madrid -0.25", -0.25)),
    (bet("Apuesta sin empate", "Real Madrid", "DNB", "home"), pk("1X2 Real Madrid")),
    (bet("Jokic - Asistencias", "Jokic Más de 9.5", "PLAYER_PROP", "over", 9.5), pk("Jokic más de 9.5 asistencias", 9.5)),
    (bet("Vinicius Jr - Tiros", "Vinicius Más de 1.5", "PLAYER_PROP", "over", 1.5), pk("Vinicius over 1.5 shots", 1.5)),
    (bet("Marcará en cualquier momento", "Mbappé", "PLAYER_PROP"), pk("Mbappé anytime scorer")),
    (bet("1ª parte - Total goles", "Más de 0.5", "TOTAL", "over", 0.5), pk("Primera parte más de 0.5", 0.5)),
    (bet("Cuotas de partido", "Real Madrid", "MATCH_1X2", "home"), pk("Real Madrid")),
    (bet("Goles de Real Madrid", "Real Madrid Más de 1.5", "TEAM_TOTAL", "over", 1.5), pk("Real Madrid más de 1.5", 1.5)),
    # a ladder of the alert's handicap is its bet
    (bet("Apuestas con hándicap", "Real Madrid -2", "ASIAN_HANDICAP", "home", -2.5), pk("Real Madrid Handicap -1", -1)),
]


@pytest.mark.parametrize("b,p", DIFFERENT, ids=[p["market"] + " / " + b["selection"] for b, p in DIFFERENT])
def test_not_the_same_bet(b, p):
    assert picks.market_fit(b, p) is None


@pytest.mark.parametrize("b,p", SAME, ids=[p["market"] + " / " + b["selection"] for b, p in SAME])
def test_the_same_bet(b, p):
    assert picks.market_fit(b, p) is not None


@pytest.mark.parametrize("market,line", [
    ("Over 2.5 goles 1ª parte", 2.5), ("Más de 9.5 córners (2u)", 9.5), ("Barcelona -1.5 @1.90", -1.5),
    ("Total 225.5 pts 1er cuarto", 225.5), ("Hándicap -0,5/-1", -0.75), ("Gana Alcaraz 2-0", None),
    ("Stake 3/10", None), ("Over 2.5 Top 14", 2.5), ("Corners Over 9.5 x1.80", 9.5),
    ("Total Over 227.5 -> 235", 227.5), ("Over 2.5 (1.90)", 2.5), ("Más de 2.5 cuota 1,85", 2.5),
    ("Hándicap Barcelona -1.5 (2 unidades)", -1.5), ("Over 2.5 goles 1ª parte 45'", 2.5),
    ("Hándicap asiático Barcelona 0, -0.5", -0.25), ("Total Over (2.5)", 2.5), ("Erciyes 38 Over 2,5", 2.5),
])
def test_the_line_in_a_market(market, line):
    assert picks.pick_line({"market": market, "line": None}) == line


def test_pokerstars_team_card_points_are_oddshub_bookings_totals():
    """«EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)»
    is no player's bet: it is OddsHub's «Over 2.5 Bookings Totals Away»."""
    def bet(raw, sel, line):
        return dict(market_raw=raw, selection=sel, market_type="OTHER", team_side="over", line=line,
                    event="Chelsea FC vs Liverpool FC", home="Chelsea FC", away="Liverpool FC", sport="Football")
    team = bet("EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)", "Liverpool FC Más de 2.5 tarjetas", 2.5)
    match = bet("MÁS/MENOS DE 4.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)", "Más de 4.5 tarjetas", 4.5)
    pick = lambda m: dict(market=m, home="Chelsea FC", away="Liverpool FC")
    assert picks.market_fit(team, pick("Over 2.5 Bookings Totals Away")) == 2
    assert picks.market_fit(team, pick("Over 2.5 Bookings Totals Home")) is None     # the other team
    assert picks.market_fit(team, pick("Under 2.5 Bookings Totals Away")) is None
    assert picks.market_fit(match, pick("Over 4.5 Bookings Totals")) == 2
    assert picks.market_fit(match, pick("Over 2.5 Bookings Totals Away")) is None    # the team's, not the match's
