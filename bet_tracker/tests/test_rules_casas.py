"""Winamax, PokerStars, Luckia and Sportium read by rule. The tickets are real ones,
with other references, dates and amounts."""
import pytest

from app import extract, rules
from app.betlogic import clean_extracted
from tests.test_rules import ai, brief, read                       # noqa: F401  (ai: a fixture)

# ── Winamax ──────────────────────────────────────────────────────────────


def wx(n, state, day, home, score, away, bet, stake, back, clock="18:12", when="14 noviembre 2026", pay="Importe"):
    return "\n".join(["Simple", "", state, day, home, *score.split("-"), away, *bet.split("|"), pay, stake + " €", *(["Ganancias", back + " €"] if back else []),
                      "Ref: 6KAAAA%02d / 30000000%02d" % (n, n), "%s - %s" % (clock, when), ""])


HCP = wx(1, "Ganada", "14/11", "Neftchi IK", "117-87", "Lokomotiv Plovdiv", "Hándicap de puntos (handicap)||Lokomotiv Plovdiv +33.5||1,82", "20,00", "36,40")
CUT = wx(2, "Perdida", "14/11", "Shanghai Sharks", "120-91", "Sichuan Blue Whales", "Hándicap de puntos (handicap)||Sichuan +19.5||2,10", "15,00", "0,00")
FOULS = wx(3, "Perdida", "13/11", "Inter Milán", "1-2", "Lazio",
           "2,45|Comete 1 o más faltas Diogo Leite|El jugador recibe una o más tarjetas Alessandro Bastoni|Número total de tarjetas Más de 3,5", "3,00", "0,00")
FREE = wx(4, "Perdida", "13/11", "Athletic Bilbao", "2-1", "Real Betis", "4,70|Realiza 1 o más remates Nico Williams|Realiza 3 o más remates Yuri Berchiche",
          "1,00", "0,00", pay="Apuesta Freebets")
X12 = wx(5, "Perdida", "13/11", "Athletic Bilbao", "2-1", "Real Betis", "Resultado||Real Betis||9,00|Ice Bank - Día 21", "12,00", "0,00")
BACK = wx(6, "Reembolsado - Has cancelado esta apuesta", "12/11", "AL Fateh", "66-69", "Uhud Medina",
          "Hándicap de puntos (handicap)||Uhud Medina +2.5||3,10|1,00|Ice Bank - Día 21", "15,00", "", pay="Apuesta reembolsada")
MAP = wx(7, "Ganada", "12/11", "ShindeN", "23:40", "9z", "Mapa 2 - Ganador (incl. prórroga)||ShindeN||1,48", "5,00", "7,40", "23:29", "12 noviembre 2026")
TOTAL = wx(8, "Perdida", "12/11", "Avellino", "72-84", "Livorno", "Número total de puntos||Más de 157,5||2,00|156|157.5", "9,00", "0,00")
DOUBLE = wx(9, "Perdida", "12/11", "FC Svay Rieng", "2-1", "Kirivong Soksen Chey", "Doble oportunidad||Kirivong Soksen Chey o empate||2,30", "5,00", "0,00")
SUPER = "\n".join(["Simple", "", "Ganada", "La Gran Supercuota: FC Barcelona - Real Sociedad", "", "Raphinha realiza 2 o más remates a puerta en el partido", "",
                   "2,00", "Importe", "10,00 €", "Ganancias", "20,00 €", "Ref: 6KAAAA10 / 3000000010", "20:45 - 11 noviembre 2026", ""])
LOTTO = "\n".join(["Simple", "", "Perdida", "Lotería de Navidad (22/12/2026)", "¿Cuáles serán las dos últimas cifras de El Gordo 2026?", "", "49", "", "90",
                   "Ice Bank - Día 22", "Importe", "5,00 €", "Ganancias", "0,00 €", "Ref: 6KAAAA11 / 3000000011", "1:16 - 22 diciembre 2026", ""])


def test_winamax(ai):                                               # noqa: F811
    bets, failed = read("En curso\nFinalizadas\n\n" + "\n".join([HCP, CUT, FOULS, FREE, X12, BACK, MAP, TOTAL, DOUBLE, SUPER]))
    assert (failed, ai.sent) == (0, [])
    assert [brief(b) for b in bets] == [
        ("Basketball", "Neftchi IK vs Lokomotiv Plovdiv", "ASIAN_HANDICAP", "away", 33.5, "Lokomotiv Plovdiv +33.5", 1.82, 20, "won", 36.4),
        ("Basketball", "Shanghai Sharks vs Sichuan Blue Whales", "ASIAN_HANDICAP", "away", 19.5, "Sichuan +19.5", 2.1, 15, "lost", 0),
        ("Football", "Inter Milán vs Lazio", "OTHER", "other", None, "Comete 1 o más faltas Diogo Leite + El jugador recibe una o más tarjetas "
         "Alessandro Bastoni + Número total de tarjetas Más de 3,5", 2.45, 3, "lost", 0),
        ("Football", "Athletic Bilbao vs Real Betis", "OTHER", "other", None, "Realiza 1 o más remates Nico Williams + Realiza 3 o más remates Yuri Berchiche",
         4.7, 1, "lost", 0),
        ("Football", "Athletic Bilbao vs Real Betis", "MATCH_1X2", "away", None, "Real Betis", 9, 12, "lost", 0),
        ("Basketball", "AL Fateh vs Uhud Medina", "ASIAN_HANDICAP", "away", 2.5, "Uhud Medina +2.5", 3.1, 15, "void", 15),
        ("Esports", "ShindeN vs 9z", "OTHER", "home", None, "ShindeN (mapa 2)", 1.48, 5, "won", 7.4),
        ("Basketball", "Avellino vs Livorno", "TOTAL", "over", 157.5, "Más de 157.5", 2, 9, "lost", 0),
        ("Football", "FC Svay Rieng vs Kirivong Soksen Chey", "DOUBLE_CHANCE", "draw_away", None, "Kirivong Soksen Chey o empate", 2.3, 5, "lost", 0),
        ("Football", "FC Barcelona vs Real Sociedad", "OTHER", "other", None, "Raphinha realiza 2 o más remates a puerta en el partido", 2, 10, "won", 20)]
    assert [(b["is_parlay"], len(b["legs"]), b["is_freebet"]) for b in bets[2:5]] == [(True, 3, False), (True, 2, True), (False, 0, False)]
    assert (bets[0]["ticket_id"], bets[0]["placed_at"], bets[6]["kickoff"]) == ("6KAAAA01 / 3000000001", "2026-11-14 18:12", "2026-11-12 23:40")
    for b in bets:
        assert clean_extracted(b)["review_reasons"] == "", b


@pytest.mark.parametrize("card, kind, detail", [
    (LOTTO, "formato nuevo", "fecha: «Lotería de Navidad (22/12/2026)»"),
    (X12.replace("\n2\n1\n", "\n4\n3\n"), "no dice el deporte", "Resultado"),                              # hockey? handball?
    (X12.replace("Athletic Bilbao", "Gela").replace("Real Betis", "Reggina 1914"), "no dice el deporte", "Resultado"),
    (HCP.replace("117\n87", "3\n1"), "no dice el deporte", "Hándicap de puntos (handicap)"),         # volleyball, in sets
    (CUT.replace("120\n91", "100\n91"), "no cuadra", "el resultado"),
    (HCP.replace("36,40", "30,00"), "no cuadra", "el cobro"),
    (X12.replace("Resultado", "Marcador exacto"), "mercado nuevo", "Marcador exacto"),
    (X12.replace("Perdida", "Cashout"), "cash out", ""),
    (X12.replace("Simple", "Combinada\n(2)"), "combinada", ""),
])
def test_winamax_not_guessed(card, kind, detail):
    got = rules.review(card)
    assert (got["kind"], got["detail"]) == (kind, detail)


def test_winamax_only_the_odd_one_goes_to_the_ai(ai):               # noqa: F811
    ai.answer = []
    bets, _ = read("\n".join([HCP, LOTTO, X12]))
    assert [b["ticket_id"][:8] for b in bets] == ["6KAAAA01", "6KAAAA05"]
    assert len(ai.sent) == 1 and "El Gordo" in ai.sent[0] and "Neftchi" not in ai.sent[0]


# ── PokerStars ───────────────────────────────────────────────────────────


def ps(n, league, home, away, market, sel, odds, stake, back, won, begins="15/11 21:00", score="", informe="", clock="20:12"):
    says = "Has ganado %s€" % back if won else "No has ganado"
    return "\n".join(["14/11/2026 | " + clock, "Individual (1)", "1", "Apuesta total:", stake + "€", "Ganancia:", back + "€" if won else "No has ganado", "Ver detalle",
                      "Detalle de la hoja de apuesta", "", "Individual", "", "1", "", "/1", "", "14/11/2026 %s:13" % clock, "", says, league, "50000%02d" % n, home, away, begins,
                      *score.split("-"), market, "", "%s (%s)" % (sel, odds), "", *(["Informe: " + informe, ""] if informe else []), "Apuesta Total:", "", stake + "€", "",
                      "Cuota:", "", odds, "", "Ganancia:" if won else "Ganancia potencial:", "", back + "€", "", "Información de la hoja de apuesta", "",
                      "Código de la hoja de apuesta ES01FAAAAAAAAAAAAA%02d" % n, "", "", "Fecha de venta 14/11/2026 - %s:13" % clock, "", "Fecha de caducidad 15/11/2026", "",
                      "Hoja de apuesta anterior", "Entrada siguiente", ""])


CARDS = "PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)"
PS = [
    ps(1, "Bahréin - División 1", "Isa Town", "Manama Club", "ENFRENTAMIENTO DIRECTO CON HÁNDICAP (-27.5)", "1", "1.78", "15,00", "26,70", False, "14/11 20:00", "53-92", "2"),
    ps(2, "Brasil - NBB", "CA Paulistano SP", "Minas Tenis Clube MG", "GANADOR - RESULTADO", "1", "3.60", "5,00", "18,00", False, informe="2"),
    ps(3, "Copa de Francia", "RC Lens", "US Reipertswille", "MÁS/MENOS DE 6.5", "MÁS DE", "4.80", "10,00", "48,00", False, informe="MENOS DE"),
    ps(4, "INGHILTERRA - SLB F.", "Manchester Basketball", "Essex Rebels", "ENFRENTAMIENTO DIRECTO CON HÁNDICAP (23.5)", "1", "1.88", "20,00", "37,60", True),
    ps(5, "Inglaterra - Championship", "Millwall", "Charlton Athletic", "EQUIPO 1: MÁS/MENOS DE 1.5 " + CARDS, "MENOS DE", "2.50", "10,00", "25,00", True),
    ps(6, "Serie A", "AC Milán", "Como 1907", "MÁS/MENOS DE 3.5 " + CARDS, "MENOS DE", "1.85", "10,00", "18,50", True),
]


def test_pokerstars(ai):                                            # noqa: F811
    bets, failed = read(("\n%s\n\n" % extract.CARD_MARK).join(PS))
    assert (failed, ai.sent) == (0, [])
    assert [brief(b) for b in bets] == [
        ("Basketball", "Isa Town vs Manama Club", "ASIAN_HANDICAP", "home", -27.5, "Isa Town -27.5", 1.78, 15, "lost", 0),
        ("Basketball", "CA Paulistano SP vs Minas Tenis Clube MG", "MATCH_1X2", "home", None, "CA Paulistano SP", 3.6, 5, "lost", 0),
        ("Football", "RC Lens vs US Reipertswille", "TOTAL", "over", 6.5, "Más de 6.5", 4.8, 10, "lost", 0),
        ("Basketball", "Manchester Basketball vs Essex Rebels", "ASIAN_HANDICAP", "home", 23.5, "Manchester Basketball +23.5", 1.88, 20, "won", 37.6),
        ("Football", "Millwall vs Charlton Athletic", "OTHER", "under", 1.5, "Millwall Menos de 1.5 tarjetas", 2.5, 10, "won", 25),
        ("Football", "AC Milán vs Como 1907", "OTHER", "under", 3.5, "Menos de 3.5 tarjetas", 1.85, 10, "won", 18.5)]
    assert [(b["ticket_id"][-2:], b["placed_at"], b["kickoff"], b["is_live"]) for b in bets[:2]] == [
        ("01", "2026-11-14 20:12", "2026-11-14 20:00", True), ("02", "2026-11-14 20:12", "2026-11-15 21:00", False)]
    assert rules._near("3", "1", "18:00", "2026-12-29 10:00") == "2027-01-03 18:00"
    # without the copier's marks, the same
    assert len(read("\n".join(PS))[0]) == 6 and not ai.sent


@pytest.mark.parametrize("card, kind, detail", [
    (PS[1].replace("Brasil - NBB", "Líbano - División 1"), "no dice el deporte", "Líbano - División 1"),
    (PS[3].replace("\n1 (1.88)", "\n2 (1.88)"), "mercado nuevo", "ENFRENTAMIENTO DIRECTO CON HÁNDICAP (23.5)"),       # whose line it is, not seen yet
    (PS[1].replace("Informe: 2", "Informe: 1"), "no cuadra", "el resultado"),
    (PS[2].replace("6.5", "2.5").replace("Copa de Francia", "Copa"), "no dice el deporte", "Copa"),       # goals? sets?
    (PS[2].replace("6.5", "176.5"), "no dice el deporte", "Copa de Francia"),
    (PS[1].replace("Individual", "Múltiple"), "combinada", ""),
])
def test_pokerstars_not_guessed(card, kind, detail):
    got = rules.review(card)
    assert (got["kind"], got["detail"]) == (kind, detail)


# ── Luckia ───────────────────────────────────────────────────────────────


def lk(n, state, match, sel, odds, market, league, stake, back, kickoff="14:00 - 15/11/2026", top="Volver"):
    return "\n".join([top, "SIMPLE", "14/11/2026 13:11", state, match, sel, odds, market, "%s - %s" % (league, kickoff), "Ver resultado", "PIN:", "15000000000%02d" % n,
                      "Cuota total:", odds, "Importe apostado:", stake + " €", "Ganancias totales:", back + " €"])


LK = [
    lk(1, "PERDIDA", "Al Duhail - Al Markhiya", "Más", "1,78", "Menos/Más 3.5 goles", "Qsl Cup", "10,00", "0,00"),
    lk(2, "GANADA", "St. Otmar St. Gallen - Bern Muri", "Menos 60.5", "1,90", "Menos/Más 60.5 goles", "Suiza Mnla", "10,00", "19,00"),
    lk(3, "GANADA", "Atletico Arteixo - Atletico Coruna Montaneros CF", "Atletico Coruna...", "2,87", "1X2", "España Tercera Rfef Grupo 1", "10,00", "28,70"),
    lk(4, "GANADA", "Independiente de Oliva - Racing de Chivilcoy", "Racing de Chivi...", "2,18", "Ganador del partido (incl. prórroga)", "Argentina Lnb", "10,00", "21,80"),
    lk(5, "GANADA", "Lethbridge Hurricanes - Swift Current Broncos", "1", "2,10", "Hándicap -0.5", "Canadá Whl", "10,00", "21,00", "02:00 - 15/11/2026"),
    lk(6, "CANCELADA", "Bm Granollers - Hc Dresden", "2", "1,00", "Ganador sin empate", "Ehf European League", "10,00", "10,00",
       top="Volver\n\n Uno o varios eventos han sido cancelados. Por favor, revisa tu ticket."),
    lk(7, "PERDIDA", "Kiel - Magdeburg", "1", "2,26", "1ª mitad - Hándicap -0.5", "Ehf Liga De Campeones", "10,00", "0,00", "13:00 - 14/11/2026"),
]


def test_luckia(ai):                                                # noqa: F811
    bets, failed = read(("\n\n%s\n\n" % extract.CARD_MARK).join(LK))
    assert (failed, ai.sent) == (0, [])
    assert [brief(b) for b in bets] == [
        ("Football", "Al Duhail vs Al Markhiya", "TOTAL", "over", 3.5, "Más de 3.5", 1.78, 10, "lost", 0),
        ("Handball", "St. Otmar St. Gallen vs Bern Muri", "TOTAL", "under", 60.5, "Menos de 60.5", 1.9, 10, "won", 19),
        ("Football", "Atletico Arteixo vs Atletico Coruna Montaneros CF", "MATCH_1X2", "away", None, "Atletico Coruna Montaneros CF", 2.87, 10, "won", 28.7),
        ("Basketball", "Independiente de Oliva vs Racing de Chivilcoy", "MATCH_1X2", "away", None, "Racing de Chivilcoy", 2.18, 10, "won", 21.8),
        ("Ice hockey", "Lethbridge Hurricanes vs Swift Current Broncos", "ASIAN_HANDICAP", "home", -0.5, "Lethbridge Hurricanes -0.5", 2.1, 10, "won", 21),
        ("Handball", "Bm Granollers vs Hc Dresden", "DNB", "away", None, "Hc Dresden sin empate (DNB)", 1, 10, "void", 10),
        ("Handball", "Kiel vs Magdeburg", "OTHER", "home", -0.5, "Kiel -0.5 (1ª mitad)", 2.26, 10, "lost", 0)]
    assert (bets[4]["ticket_id"], bets[4]["placed_at"], bets[4]["kickoff"], bets[4]["competition"], bets[4]["is_live"], bets[6]["is_live"]) == (
        "1500000000005", "2026-11-14 13:11", "2026-11-15 02:00", "Canadá Whl", False, True)



def test_luckia_prints_the_home_sides_handicap(ai):                 # noqa: F811
    """«2 · Hándicap 1.5» is the away team -1.5, as OddsHub's export of the same bet says."""
    away = lk(8, "GANADA", "Kiel - Magdeburg", "2", "2,00", "Hándicap 1.5", "Ehf Liga De Campeones", "10,00", "20,00")
    plus = lk(9, "GANADA", "Kiel - Magdeburg", "Magdeburg", "2,00", "Hándicap -35.5", "Ehf Liga De Campeones", "10,00", "20,00")
    bets, _ = read(("\n\n%s\n\n" % extract.CARD_MARK).join([away, plus]))
    assert [(b["team_side"], b["line"], b["selection"]) for b in bets] == [("away", -1.5, "Magdeburg -1.5"), ("away", 35.5, "Magdeburg +35.5")]
    assert rules.luckia_handicaps("\n".join([away, LK[4], LK[0], plus])) == {
        "1500000000008": ("away", -1.5), "1500000000005": ("home", -0.5), "1500000000009": ("away", 35.5)}


@pytest.mark.parametrize("card, kind, detail", [
    (LK[4].replace("Canadá Whl", "Turquia 1. Lig"), "no dice el deporte", "Turquia 1. Lig"),
    (LK[0].replace("3.5", "5.5"), "no dice el deporte", "Qsl Cup"),                                       # hockey?
    (LK[1].replace("60.5 goles", "60.5 puntos"), "no dice el deporte", "Suiza Mnla"),
    (LK[1].replace("Menos 60.5", "Menos 58.5"), "formato nuevo", "dos líneas"),
    (LK[3].replace("Racing de Chivi...", "Otro equ..."), "formato nuevo", "equipo «Otro equ...»"),
    (LK[0].replace("0,00 €", "4,00 €").replace("10,4,00", "10,00"), "no cuadra", "el cobro"),
    (LK[0].replace("SIMPLE", "COMBINADA"), "combinada", ""),
])
def test_luckia_not_guessed(card, kind, detail):
    got = rules.review(card)
    assert (got["kind"], got["detail"]) == (kind, detail)


# ── Sportium ─────────────────────────────────────────────────────────────


def sp(n, state, sel, market, match, odds, stake, back, when="14/11/2026, 21:48"):
    return "\n".join(["SIMPLE", state, when, sel, market, match, odds, "Apuesta Total", stake + " €", "Ganancias", back + " €", "ID de la apuesta: 1000000%02d" % n])


SP = [
    sp(1, "Ganada", "+De 166.5", "Puntos Totales (Prórroga Incl.)", "Sporting CP v Esenler Erokspor Kulubu", "1.95", "10,00", "19,50"),
    sp(2, "Ganada", "-\u200bDe 181.5", "Puntos Totales (Prórroga Incl.)", "Isa Town v Manama Club", "1.87", "10,00", "18,70"),
    sp(3, "Perdida", "Central Basketball +12.5", "Ganador con Handicap (Prórroga Incl.)", "AL Riyadhi Beirut v Central Basketball", "1.90", "10,00", "0,00"),
    sp(4, "Ganada", "BC Batumi +29.5", "Ganador con Handicap(Prórroga Incl.)", "KK Split v BC Batumi", "2.05", "10,00", "20,50"),
    sp(5, "Perdida", "TV Huttenberg", "Empate No Cuenta", "Dessau-Rosslauer HV 06 v TV Huttenberg", "2.30", "10,00", "0,00"),
    sp(6, "Cash Out Cobrado", "Rilski Basket", "Ganador del Partido", "Rilski Basket v Spartak Pleven", "2.50", "10,00", "9,20", "14/11/2026, 8:53"),
]
SP_PAGE = """SIMPLE
14/11/2026, 21:48
Ganada
Número de apuesta:
100000001
Saldada:
14/11/2026, 22:32
Apuesta: 10,00 € x 1
Apuesta Total
10,00 €
Ganancias
19,50 €
DETALLES
+De 166.5
1.95
Puntos Totales (Prórroga Incl.)
Sporting CP v Esenler Erokspor Kulubu
Fecha inicio:14 nov, 20:30
Fecha fin:14 nov, 22:32
Fecha saldado:14 nov, 22:32"""


@pytest.mark.parametrize("sep", ["\n\n", "\n\n%s\n\n" % extract.CARD_MARK])
def test_sportium(ai, sep):                                         # noqa: F811
    bets, failed = read(sep.join(SP))
    assert (failed, ai.sent) == (0, [])
    assert [brief(b) for b in bets] == [
        ("Basketball", "Sporting CP vs Esenler Erokspor Kulubu", "TOTAL", "over", 166.5, "Más de 166.5", 1.95, 10, "won", 19.5),
        ("Basketball", "Isa Town vs Manama Club", "TOTAL", "under", 181.5, "Menos de 181.5", 1.87, 10, "won", 18.7),
        ("Basketball", "AL Riyadhi Beirut vs Central Basketball", "ASIAN_HANDICAP", "away", 12.5, "Central Basketball +12.5", 1.9, 10, "lost", 0),
        ("Basketball", "KK Split vs BC Batumi", "ASIAN_HANDICAP", "away", 29.5, "BC Batumi +29.5", 2.05, 10, "won", 20.5),
        ("Handball", "Dessau-Rosslauer HV 06 vs TV Huttenberg", "DNB", "away", None, "TV Huttenberg sin empate (DNB)", 2.3, 10, "lost", 0),
        ("Basketball", "Rilski Basket vs Spartak Pleven", "MATCH_1X2", "home", None, "Rilski Basket", 2.5, 10, "cashout", 9.2)]
    assert (bets[5]["ticket_id"], bets[5]["placed_at"]) == ("100000006", "2026-11-14 08:53")


def test_sportium_from_the_whole_history(ai):                       # noqa: F811
    page, = read(SP_PAGE)[0]
    card, = read(SP[0])[0]
    assert brief(page) == brief(card) and page["ticket_id"] == card["ticket_id"] and page["placed_at"] == card["placed_at"]
    assert (page["kickoff"], page["is_live"], ai.sent) == ("2026-11-14 20:30", True, [])
    assert rules.review(SP[5].replace("Rilski Basket", "Eastern Eagles"))["kind"] == "no dice el deporte"
    assert rules.review(SP_PAGE.replace("x 1", "x 3"))["kind"] == "formato nuevo"
