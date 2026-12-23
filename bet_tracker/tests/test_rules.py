"""Histories read by rule, without the AI (rules.py). The tickets are real ones,
with other references, dates and amounts."""
import asyncio

import pytest

from app import db, extract, readtest, rules, service
from tests.test_retabet_paf import KARVAN, PAF, RETABET, RETABET_ONE_LINE
from tests.test_flow import raw_bet

UID = 31


def bf(n, state, odds, sel, stake, back, market, teams, score, placed="22 de diciembre de 2026 a las 14:05", inside=None, over=""):
    return "\n".join([state, "Simple @ " + odds, sel, "Cantidad apostada", stake + " €", "Devoluciones", back + " €",
                      "Ocultar información de selección", sel, market, "@ " + odds, inside or state] + ([over] if over else [])
                     + [teams, "", "FIN", score.replace("-", "\n"), "ID de Apuesta", "", "O/10000001/%07d" % n, "Realizada", placed,
                        "Asentadas", "22 de diciembre de 2026 a las 15:20"])


HK = bf(1, "Perdida", "1.80", "Más de +180.5", "12,00", "0,00", "Total de puntos (prórroga incluida)", "Hong Kong Eastern - Okinawa Ryukyu Golden Kings",
        "85-92", "23 de diciembre de 2026 a las 13:36")
SIV = bf(2, "Ganada", "1.66", "Menos 0,5 Goles", "16,00", "26,67", "Equipo local - Más/menos de 0,5 goles", "Sivasspor\n\nSamsunspor", "0-2")
ANG = bf(3, "Perdida", "1.90", "Más 4,5 Goles", "10,00", "0,00", "Más/Menos de 4,5 Goles", "Angkor Tiger FC\n\nSiem Reap United FC", "1-1", over="2\n5")
DES = bf(4, "Ganada", "1.60", "Dessie Ketema", "15,00", "24,00", "Cuotas de partido", "Dessie Ketema\n\nBurayu FC", "1-0")
HT = bf(5, "Perdida", "5.00", "Dessie Ketema", "5,00", "0,00", "Descanso", "Dessie Ketema\n\nBurayu FC", "1-0")
KAS = bf(6, "Perdida", "1.83", "Kasem Bundit Uni U21 -1", "6,00", "0,00", "Hándicap - Resultado del partido",
         "Kasembundit University FC U21\n\nKanchanaburi Power FC U21", "1-0", "22 de diciembre de 2026 a las 8:57")
ALL = "\n".join([HK, SIV, ANG, DES, HT, KAS])


@pytest.fixture
def ai(monkeypatch):
    """What is sent to the AI, and its answer."""
    sent = []

    async def call(client, content, **kw):
        sent.append(content[0]["text"].split("\n\n", 1)[1])
        if call.answer is None:
            raise extract.ExtractError("sin IA")
        return [dict(b) for b in call.answer]
    call.answer, call.sent = None, sent
    monkeypatch.setattr(extract, "_call", call)
    return call


def read(text, **kw):
    return asyncio.run(extract.extract(text=text, **kw))


def brief(b):
    return (b["sport"], b["event"], b["market_type"], b["team_side"], b["line"], b["selection"], b["odds"], b["stake"], b["status"], b["payout"])


def test_betfair_whole_without_the_ai(ai):
    bets, failed = read(ALL)
    assert (failed, ai.sent) == (0, [])
    assert [brief(b) for b in bets] == [
        ("Basketball", "Hong Kong Eastern vs Okinawa Ryukyu Golden Kings", "TOTAL", "over", 180.5, "Más de 180.5", 1.8, 12, "lost", 0),
        ("Football", "Sivasspor vs Samsunspor", "TEAM_TOTAL", "under", 0.5, "Sivasspor Menos de 0.5", 1.66, 16, "won", 26.67),
        ("Football", "Angkor Tiger FC vs Siem Reap United FC", "TOTAL", "over", 4.5, "Más de 4.5", 1.9, 10, "lost", 0),
        ("Football", "Dessie Ketema vs Burayu FC", "MATCH_1X2", "home", None, "Dessie Ketema", 1.6, 15, "won", 24),
        ("Football", "Dessie Ketema vs Burayu FC", "OTHER", "home", None, "Dessie Ketema (descanso)", 5, 5, "lost", 0),
        ("Football", "Kasembundit University FC U21 vs Kanchanaburi Power FC U21", "ASIAN_HANDICAP", "home", -1, "Kasem Bundit Uni U21 -1", 1.83, 6, "lost", 0)]
    assert [b["placed_at"] for b in bets][::5] == ["2026-12-23 13:36", "2026-12-22 08:57"]
    assert [b["ticket_id"][-1] for b in bets] == list("123456")
    # every field the AI gives
    assert all(set(extract.BET_SCHEMA["required"]) <= set(b) for b in bets)


def test_saved_as_the_casa_counts_them_and_once(ai, fresh_db):
    res = asyncio.run(service.ingest(UID, text=ALL))
    rows = [db.get_bet(UID, i) for i in res["new"]]
    assert len(rows) == 6 and all(r["bookmaker"] == "Betfair" and not r["needs_review"] for r in rows), [r["review_reasons"] for r in rows]
    assert rows[5]["line"] == -1.5 and "-1.5" in rows[5]["selection"]           # Betfair's -1 has three outcomes
    again = asyncio.run(service.ingest(UID, text=ALL))
    assert (again["new"], again["dups"], ai.sent) == ([], 6, [])


@pytest.mark.parametrize("a, z", [
    ("24,00 €", "20,00 €"),                                     # the money doesn't add up
    ("FIN\n1\n0", "FIN\n1\n1"),                                 # nor the score
    ("Cuotas de partido", "Mercado nuevo"),
    ("Simple @", "Doble @"),
    ("Ganada\nSimple", "Medio ganada\nSimple"),
    ("Ganada\nSimple", "Ganada parcialmente\nSimple"),
    ("Cantidad apostada", "Apuesta gratis\nCantidad apostada"),
    ("Ocultar", "Mostrar"),
    ("Dessie Ketema\nCuotas", "Otro Equipo\nCuotas"),
    ("a las 15:20", "a las 15:20\nCash Out 5,00 €"),
])
def test_only_the_ticket_not_accounted_for_goes_to_the_ai(ai, a, z):
    odd = DES.replace(a, z, 1)
    assert odd != DES
    ai.answer = [raw_bet(ticket_id="O/10000001/0000004", selection="de la IA")]
    bets, failed = read("\n".join([HK, SIV, odd, HT]))
    assert [b["ticket_id"][-1] for b in bets] == list("1245") and bets[2]["selection"] == "de la IA" and not failed
    assert len(ai.sent) == 1 and ai.sent[0].split() == odd.split()              # whole, and nothing of the others
    ai.answer = None                                                             # it doesn't answer: the others are in
    bets, failed = read("\n".join([HK, SIV, odd, HT]))
    assert [b["ticket_id"][-1] for b in bets] == list("125") and failed == 1


def test_draw_away_and_void():
    def one(text):
        (b,), left = rules.read(text)
        assert not left
        return brief(b)[2:]
    assert one(bf(1, "Ganada", "3.40", "Empate", "10,00", "34,00", "Cuotas de partido", "A FC Uno\nB FC Dos", "1-1")) == (
        "MATCH_1X2", "draw", None, "Empate", 3.4, 10, "won", 34)
    assert one(bf(1, "Ganada", "1.50", "Burayu +2", "10,00", "15,00", "Hándicap - Resultado del partido", "Dessie Ketema\nBurayu FC", "1-0"))[:3] == (
        "ASIAN_HANDICAP", "away", 2)
    assert one(bf(1, "Ganada", "1.50", "Más 1,5 Goles", "1.010,00", "1.515,00", "Equipo visitante - Más/menos de 1,5 goles", "Dessie Ketema\nBurayu FC", "0-2")) == (
        "TEAM_TOTAL", "over", 1.5, "Burayu FC Más de 1.5", 1.5, 1010, "won", 1515)
    assert one(bf(1, "Nula", "1.50", "Burayu FC", "10,00", "10,00", "Cuotas de partido", "Dessie Ketema\nBurayu FC", "1-0"))[-2:] == ("void", 10)
    assert one(bf(1, "Apuesta retirada", "1.50", "Burayu FC", "10,00", "7,20", "Cuotas de partido", "Dessie Ketema\nBurayu FC", "1-0", inside="Perdida"))[-2:] == (
        "cashout", 7.2)


def test_the_page_around_and_the_copiers_marks(ai):
    page = "Betfair\nSaldo: 12,50 €\nMis apuestas\nResueltas\n\n" + "\n\n".join([HK, "", DES]).replace(" €", "\u00a0€") + "\n\nbetfair\nJuego responsable\n"
    assert [b["ticket_id"][-1] for b in read(page.replace("\n", "\r\n"))[0]] == ["1", "4"]
    assert [b["ticket_id"][-1] for b in read(("\n\n%s\n\n" % extract.CARD_MARK).join([HK, SIV, DES]))[0]] == ["1", "2", "4"]
    assert [b["ticket_id"][-1] for b in read("\n".join([HK, SIV, DES]).replace("\nSimple", "\n\nSimple"))[0]] == ["1", "2", "4"]
    assert ai.sent == []
    ai.answer = []                                              # a paste that starts in the middle of a ticket: the AI sees that piece
    half = DES.split("Ocultar", 1)[1]
    read(half + "\n" + HK)
    assert len(ai.sent) == 1 and "O/10000001/0000004" in ai.sent[0] and "0000001/0000001" not in ai.sent[0]


def test_a_note_is_for_the_ai_unless_it_names_the_casa(ai):
    ai.answer = []
    assert len(read(DES, note="betfair")[0]) == 1 and not ai.sent
    assert read(DES, note="es freebet")[0] == [] and len(ai.sent) == 1


def test_retabet(ai):
    bets, _ = read(RETABET + KARVAN)
    assert ai.sent == [] and [brief(b)[2:] for b in bets] == [
        ("MATCH_1X2", "home", None, "Cáceres", 1.65, 14, "won", 23.1),
        ("ASIAN_HANDICAP", "away", -3.5, "Busan Bnk Sum -3.5", 2.1, 11, "lost", 0),
        ("TOTAL", "over", 2.5, "Más de 2.5", 1.5, 10, "lost", 0)]
    assert [(b["ticket_id"], b["placed_at"], b["kickoff"], b["is_live"]) for b in bets][1:] == [
        ("742473254", "2026-12-04 18:34", "2026-12-05 08:00", False), ("741900001", "2026-12-01 12:22", "2026-12-01 11:00", True)]
    # the result printed doesn't give the state, or a sport not known: not guessed
    for a, z in (("Resultado: - de 2,5", "Resultado: + de 2,5"), ("Fútbol", "Curling"), ("Más/menos goles", "Más/menos córners")):
        assert rules.read(KARVAN.replace(a, z)) == ([], KARVAN.replace(a, z))
    assert rules.read(RETABET_ONE_LINE)[0] == rules.read("")[0] == []


def test_read_test_says_which_were_read_by_rule(ai):
    ai.answer = [raw_bet(ticket_id="O/10000001/0000004")]
    text = "\n".join([HK, DES.replace("Cuotas de partido", "Otro"), SIV])
    r = asyncio.run(readtest.run(text))
    assert [b["rule"] for b in r["bets"]] == [True, False, True] and r["missing"] == [] and r["parts"][0]["rules"] == 2
    rep = readtest.report(r, text)
    assert "2 leída(s) con reglas" in rep and "[regla]" in rep and "[trozo 1]" in rep


# as it comes from the page: what is side by side, together; the open ones, with links
RT_OPEN = """Activo23/12/2026 - 16:31Nº de boleto: 700000001

* [FútbolTurquía Superliga](https://madrid.retabet.es/deportes/futbol/x/39339233)
* [15/01/2027 - 18:00](https://madrid.retabet.es/deportes/futbol/x/39339233)
* [Gaziantep FK - Galatasaray](https://madrid.retabet.es/deportes/futbol/x/39339233)
* [1-X-2: 1](https://madrid.retabet.es/deportes/futbol/x/39339233)
* [Resultado: -](https://madrid.retabet.es/deportes/futbol/x/39339233)
* [Cuota: 6,38](https://madrid.retabet.es/deportes/futbol/x/39339233)

Cash Out: Vende tu boleto o parte de él
CASH OUT2,97 €

* Importe apostado3,00 €
* Ganancia máxima19,14 €
"""


def rt(n, state, sport, teams, bet, came, odds, stake, back):
    return "%s23/12/2026 - 11:00Nº de boleto: 7000001%02d\n\n* %s\n* 23/12/2026 - 13:02\n* %s\n* %s\n* Resultado: %s\n* Cuota: %s\n* Importe apostado%s €\n* %s%s €\n" % (
        state, n, sport, teams, bet, came, odds, stake, "Ganancia" if state == "Premiado" else "Ganancia máxima", back)


RT_DONE = "\n".join([
    rt(1, "No premiado", "LiveBaloncestoFIBA Europe Cup", "Neftchi BC - Lokomotiv Plovdiv", "Más/menos puntos: - de 189,5", "+ de 189,5", "1,80", "10,00", "18,00"),
    rt(2, "Premiado", "VoleibolVietnam A League", "Canh Sat Co Dong - Tre Bien Phong", "Ganador partido: 1", "1", "1,42", "16,00", "22,72"),
    rt(3, "Premiado", "BaloncestoUruguay LUB", "Club Nacional - CS Larranaga", "Hándicap: Club Nacional (-15,5)", "Club Nacional (-15,5)", "1,99", "16,00", "31,84"),
    rt(4, "Premiado", "LiveFútbolArgelia Liga Sub-20", "ES Setif - JSM Skikda", "1º tiempo: más/menos goles: + de 4,5", "+ de 4,5", "1,90", "10,00", "19,00"),
    rt(5, "No premiado", "LiveFútbolArgelia Liga Sub-20", "ES Setif - JSM Skikda", "1º tiempo: más/menos goles: + de 4,5", "- de 4,5", "1,90", "10,00", "19,00"),
    rt(6, "No premiado", "LiveFútbolJamaica Premier League", "Chapelton - Montego Bay United", "1-X-2: 2", "1", "3,10", "5,00", "15,50")])


def test_retabet_as_the_page_copies_it(ai, fresh_db):
    bets, _ = read(RT_OPEN + "\n" + RT_DONE)
    assert ai.sent == [] and [brief(b) for b in bets] == [
        ("Football", "Gaziantep FK vs Galatasaray", "MATCH_1X2", "home", None, "Gaziantep FK", 6.38, 3, "pending", None),
        ("Basketball", "Neftchi BC vs Lokomotiv Plovdiv", "TOTAL", "under", 189.5, "Menos de 189.5", 1.8, 10, "lost", 0),
        ("Volleyball", "Canh Sat Co Dong vs Tre Bien Phong", "MATCH_1X2", "home", None, "Canh Sat Co Dong", 1.42, 16, "won", 22.72),
        ("Basketball", "Club Nacional vs CS Larranaga", "ASIAN_HANDICAP", "home", -15.5, "Club Nacional -15.5", 1.99, 16, "won", 31.84),
        ("Football", "ES Setif vs JSM Skikda", "OTHER", "over", 4.5, "Más de 4.5 (1º tiempo)", 1.9, 10, "won", 19),
        ("Football", "ES Setif vs JSM Skikda", "OTHER", "over", 4.5, "Más de 4.5 (1º tiempo)", 1.9, 10, "lost", 0),
        ("Football", "Chapelton vs Montego Bay United", "MATCH_1X2", "away", None, "Montego Bay United", 3.1, 5, "lost", 0)]
    assert [(b["competition"], b["is_live"], b["kickoff"]) for b in bets][:2] == [
        ("Turquía Superliga", False, "2027-01-15 18:00"), ("FIBA Europe Cup", True, "2026-12-23 13:02")]
    res = asyncio.run(service.ingest(UID, text=RT_OPEN + "\n" + RT_DONE))
    rows = [db.get_bet(UID, i) for i in res["new"]]
    assert len(rows) == 7 and {r["bookmaker"] for r in rows} == {"Retabet"} and not any(r["needs_review"] for r in rows)
    # «Resultado: - de 4,5» of the lost one is not the bet's side
    assert [r["team_side"] for r in rows if "tiempo" in r["selection"]] == ["over", "over"]
    # it settles: the open one, updated
    settled = RT_OPEN.replace("Activo", "Premiado").replace("Resultado: -", "Resultado: 1").replace("máxima", "").replace("Ganancia ", "Ganancia")
    settled = "\n".join(l for l in settled.split("\n") if "ash" not in l and "ASH" not in l)
    again = asyncio.run(service.ingest(UID, text=settled))
    assert (len(again["updated"]), again["new"], ai.sent) == (1, [], [])


def kb(n, kind, odds, state, legs, stake, back=None):
    return "\n".join([kind, " @ ", odds, state, "20 dic 2026 • 15:45", "ID del cupón: 1000000%04d" % n, legs, "Apuesta: ", stake]
                     + ([("Pago Pot.:\n " if state == "Pendiente" else "Pago: \n") + back] if back else []))


SHOTS = "Disparos del jugador (Resuelta usando datos Opta): Harry Wilson - Más de 2.5\nLeeds United - Fulham"
SOT = "Disparos a puerta del jugador (Resuelta usando Opta Data): Harry Wilson - Más de 0.5\nLeeds United - Fulham"
TOT = "Total de Tiros (Resuelta usando Opta Data): Más de 25.5\nLeeds United - Fulham"
SKI = "Mejor Posición Final: Michael Matt (Alex Vinatzer - Michael Matt)\nEslalom masculino Alta Badia (Copa del Mundo de la FIS 2026-27)"
KAMBI = [
    kb(1, "Triple", "1.82", "Perdida", "\n".join([SHOTS, SOT, TOT]), "18.00€"),
    kb(2, "Doble", "4.00", "Perdida", SOT + "\n" + SHOTS, "5.00€ Apuesta gratuita"),
    kb(3, "Sencilla", "2.00", "Ganadas", SKI, "16.00€", "32.00€"),
    kb(4, "Sencilla", "2.50", "Pendiente", "Total de Tiros de Esquina a favor de LASK: Más de 3.5\nReal Madrid - LASK", "5.00€", "12.50€"),
    kb(5, "Sencilla", "3.30", "Perdida", "Total de goles: Más de 5.5\nAcademia del Balompie Boliviano - CD Mineros Potosi", "9.00€"),
    kb(6, "Sencilla", "1.82", "Perdida", "Total de puntos - Prórroga incluida: Más de 151.5\nBasketball Löwen Braunschweig - Ulm Basketball", "15.00€"),
    kb(7, "Sencilla", "1.75", "Ganadas", "Hándicap de Puntos - Prórroga incluida: Bodrum Basketbol (F) +17.5\nKirklareli Fen Bilimleri (W) - Bodrum Basketbol (F)", "16.00€", "28.00€"),
]


SEPTUPLE = """SéptuplePerdida
18 Dic 2026 • 15:06
ID Del Cupón: 10000000008
Total de Tiros (Resuelta usando Opta Data): Menos de 34.5
Frosinone - Lazio
Disparos del jugador (Resuelta usando datos Opta): Fisayo Dele-Bashiru - Más de 1.5
Frosinone - Lazio
Total de goles: Menos de 3.5
Frosinone - Lazio
Resultado Final: FC Barcelona
FC Barcelona - Real Sociedad
Resultado Final: Real Madrid
Deportivo A Coruña - Real Madrid
Total de goles: Menos de 2.5
Getafe - Levante
Total de goles: Más de 2.5
Celta Vigo - Atlético Madrid
Cuotas:
27.79
Apuesta:
4.00€"""
KAMBI.append(SEPTUPLE)


def test_kambi_combined_and_cash_out_button(ai, fresh_db):
    offer = KAMBI[3] + "\nCobrar apuesta\n5.00€\nCobrar apuesta"
    (a, b), left = rules.read(offer + "\n" + SEPTUPLE)
    assert left == "" and (a["status"], a["payout"], a["stake"]) == ("pending", None, 5)
    assert (b["odds"], b["stake"], b["status"], b["is_parlay"], len(b["legs"]), b["sport"], b["home"]) == (27.79, 4, "lost", True, 7, "Football", None)
    assert b["legs"][3] == {"event": "FC Barcelona vs Real Sociedad", "selection": "FC Barcelona", "odds": None}
    assert b["event"].startswith("Combinada: Frosinone/Lazio, FC Barcelona/Real Sociedad, Deportivo")
    won = SEPTUPLE.replace("Perdida", "\nGanadas") + "\nPago:\n%s€"
    assert rules.read(won % "111.16")[0][0]["payout"] == 111.16 and rules.read(won % "99.00")[0] == []
    rows = [db.get_bet(UID, i) for i in asyncio.run(service.ingest(UID, text=offer + "\n" + SEPTUPLE + "\nspeedybet"))["new"]]
    assert len(rows) == 2 and ai.sent == [] and not any(r["needs_review"] for r in rows)


def test_paf_and_speedybet(ai, fresh_db):
    bets, _ = read("\n".join(KAMBI))
    assert ai.sent == [] and [brief(b)[2:] for b in bets][:7] == [
        ("OTHER", "other", None, "Harry Wilson Más de 2.5 tiros + Harry Wilson Más de 0.5 tiros a puerta + Más de 25.5 tiros", 1.82, 18, "lost", 0),
        ("OTHER", "other", None, "Harry Wilson Más de 0.5 tiros a puerta + Harry Wilson Más de 2.5 tiros", 4, 5, "lost", 0),
        ("MATCH_1X2", "away", None, "Michael Matt", 2, 16, "won", 32),
        ("OTHER", "over", 3.5, "LASK Más de 3.5 córners", 2.5, 5, "pending", None),
        ("TOTAL", "over", 5.5, "Más de 5.5", 3.3, 9, "lost", 0),
        ("TOTAL", "over", 151.5, "Más de 151.5", 1.82, 15, "lost", 0),
        ("ASIAN_HANDICAP", "away", 17.5, "Bodrum Basketbol (F) +17.5", 1.75, 16, "won", 28)]
    assert [b["sport"] for b in bets] == ["Football"] * 2 + ["Winter sports"] + ["Football"] * 2 + ["Basketball"] * 2 + ["Football"]
    assert [(b["is_parlay"], len(b["legs"]), b["is_freebet"]) for b in bets][:3] == [(True, 3, False), (True, 2, True), (False, 0, False)]
    assert (bets[2]["event"], bets[2]["placed_at"]) == ("Alex Vinatzer vs Michael Matt", "2026-12-20 15:45")
    (nula,), left = rules.read(PAF)                             # the other one of that paste doesn't say its sport
    assert brief(nula)[-4:] == (2.15, 8.69, "void", 8.69) and "13430798391" in left
    # the casa, as you write it after or before what you paste
    for text, book in (("\n".join(KAMBI[2:]) + " speedy.", "Speedybet"), ("speedybet\n" + KAMBI[0], "Speedybet"), (KAMBI[1], "Paf")):
        rows = [db.get_bet(UID, i) for i in asyncio.run(service.ingest(UID, text=text))["new"]]
        assert rows and {r["bookmaker"] for r in rows} == {book} and not any(r["needs_review"] for r in rows)
    assert ai.sent == []


@pytest.mark.parametrize("k, a, z", [
    (2, "32.00€", "30.00€"), (2, "Eslalom masculino Alta Badia (Copa del Mundo de la FIS 2026-27)", "Gran Premio de Mónaco"), (3, "favor de LASK", "favor de Otro"), (4, "Total de goles: Más de 5.5", "Apuesta sin empate: CD Mineros Potosi"),
    (4, "5.5", "8.5"), (6, "Kirklareli Fen Bilimleri (W) - ", "Dallas Cowboys - "), (0, "Triple", "Doble"), (3, "Pago Pot.:", "Otra cosa:"),
 (7, "FC Barcelona\n", "Otro\n"), (7, "Cuotas:\n27.79\n", ""),
    (7, "Total de goles: Menos de 3.5", "Total de puntos - Prórroga incluida: Más de 151.5"),
])
def test_kambi_not_guessed(k, a, z):
    odd = KAMBI[k].replace(a, z, 1)
    assert odd != KAMBI[k] and rules.read(odd) == ([], odd)


# ── Paf unfolded: it says the sport ──

def kbo(n, odds, state, leg, stake, back=None, sport="Fútbol / Inglaterra / National League", more="Resultado: 2", at="21 dic 2026, 23:00 - Campo Neutral"):
    """A single, unfolded as the page shows it: under it, the selection again with the match's own data."""
    return kb(n, "Sencilla", odds, state, leg, stake, back) + "\n" + "\n".join(
        ["1", leg.split("\n")[0] + " @ " + odds, leg.split("\n")[1], at, sport, more, "Mostrar historial de transacciones"])


BALONMANO, BASKET, HIELO = "Balonmano / Alemania / Bundesliga", "Baloncesto / NCAAB", "Hockey sobre Hielo / Suecia / Hockeyettan"
UNFOLDED = [  # (ticket, sport, market_type, team_side, line, home_handicap, selection)
    (kbo(20, "1.79", "Ganadas", "Hándicap de Puntos - Prórroga incluida: Washington Huskies +13.5\n(21) BYU Cougars - Washington Huskies", "10.00€", "17.90€", BASKET),
     "Basketball", "ASIAN_HANDICAP", "away", 13.5, None, "Washington Huskies +13.5"),
    (kbo(21, "4.20", "Ganadas", "Hándicap de Puntos - Prórroga incluida: Cincinnati Bengals -3.5\nCincinnati Bengals - Kansas City Chiefs", "12.00€", "50.40€", "Fútbol Americano / NFL"),
     "American football", "ASIAN_HANDICAP", "home", -3.5, None, "Cincinnati Bengals -3.5"),
    (kbo(22, "3.55", "Perdida", "Resultado Final: Solihull Moors\nHartlepool United - Solihull Moors", "4.60€"),
     "Football", "MATCH_1X2", "away", None, None, "Solihull Moors"),
    (kbo(23, "3.70", "Ganadas", "Resultado Final: Empate\nAl Salt - Al-Faisaly (JOR)", "7.00€", "25.90€"), "Football", "MATCH_1X2", "draw", None, None, "Empate"),
    (kbo(24, "1.47", "Ganadas", "Apuesta sin empate: SC DHFK Leipzig\nSC DHFK Leipzig - VFL Potsdam", "10.00€", "14.70€", BALONMANO),
     "Handball", "DNB", "home", None, None, "SC DHFK Leipzig sin empate (DNB)"),
    (kbo(25, "1.57", "Cobro de apuesta confirmado", "Resultado Final: Gazelle de Garoua\nGazelle de Garoua - Aigle Royal de la Menoua", "20.00€", "20.00€"),
     "Football", "MATCH_1X2", "home", None, None, "Gazelle de Garoua"),
    (kbo(26, "4.50", "Perdida", "Cuotas del partido: Isabella Barrera Aguirre\nLuciana Moyano - Isabella Barrera Aguirre", "2.85€", sport="Tenis / ITF femenino / Lima"),
     "Tennis", "MATCH_1X2", "away", None, None, "Isabella Barrera Aguirre"),
    (kbo(27, "3.70", "Perdida", "Ganador - Prórroga incluida: Leuven Bears\nHubo Limburg United - Leuven Bears", "10.00€", sport="Baloncesto / BNXT League"),
     "Basketball", "MATCH_1X2", "away", None, None, "Leuven Bears"),
    (kbo(28, "2.00", "Perdida", "Doble Oportunidad: Coquimbo Unido o Empate\nO'Higgins - Coquimbo Unido", "10.00€"),
     "Football", "DOUBLE_CHANCE", "draw_away", None, None, "Coquimbo Unido o Empate"),
    (kbo(29, "2.28", "Ganadas", "Doble Oportunidad: US Castanet o Empate\nUS Castanet - Pau", "15.00€", "34.20€"),
     "Football", "DOUBLE_CHANCE", "home_draw", None, None, "US Castanet o Empate"),
    (kbo(30, "2.12", "Perdida", "Descanso: Empate\nNorthampton Town - Exeter", "8.92€"), "Football", "OTHER", "draw", None, None, "Empate (descanso)"),
    (kbo(31, "1.82", "Ganadas", "Hándicap 3-Way, Comienza 0-2: Johor Darul Takzim\nJohor Darul Takzim - Shan United FC", "9.14€", "16.63€"),
     "Football", "EURO_HANDICAP", "home", None, -2, "Johor Darul Takzim (-2) EH"),
    (kbo(32, "1.94", "Perdida", "Hándicap - 1.ª parte: Montana Grizzlies +12.5\nArizona State Sun Devils - Montana Grizzlies", "5.31€", sport=BASKET),
     "Basketball", "OTHER", "away", 12.5, None, "Montana Grizzlies +12.5 (1ª parte)"),
]
FOLDED = [    # these say the sport by themselves: nothing to unfold
    (kb(40, "Sencilla", "1.87", "Ganadas", "Total de goles: Menos de 66.5\nTMS Ringsted - Skive FH", "11.49€", "21.49€"), "Handball", "TOTAL", "under", 66.5, None, "Menos de 66.5"),
    (kb(41, "Sencilla", "2.28", "Perdida", "Apuesta sin empate - Tiempo reglamentario: Surahammars IF\nSurahammars IF - Väsby IK HK", "15.50€"),
     "Ice hockey", "DNB", "home", None, None, "Surahammars IF sin empate (DNB)"),
    (kb(42, "Sencilla", "2.30", "Ganadas", "Más Tarjetas: 1. FC Union Berlin\n1. FC Union Berlin - TSG Hoffenheim", "1.92€", "4.42€"),
     "Football", "OTHER", "home", None, None, "1. FC Union Berlin más tarjetas"),
    (kb(43, "Sencilla", "2.02", "Perdida", "Marca o da una asistencia (resuelta usando datos Opta): Florian Wirtz - Sí\nLiverpool - Leeds United", "5.00€"),
     "Football", "PLAYER_PROP", "yes", None, None, "Florian Wirtz marca o da una asistencia"),
    (kb(44, "Sencilla", "(1.72)", "Nula", "Total asiático: Menos de 4\nAGF Aarhus - Brabrand", "8.68€", "8.68€"), "Football", "TOTAL", "under", 4, None, "Menos de 4"),
    (kb(45, "Sencilla", "3.50", "Ganadas", "Ambos Equipos Marcarán - 1.ª parte: Sí\nEverton - Liverpool", "5.00€", "17.50€"),
     "Football", "OTHER", "yes", None, None, "Ambos marcan: Sí (1ª parte)"),
    (kb(46, "Sencilla", "1.74", "Perdida", "Mejor Posición Final: Natalia Terenteva (Caterina Ganz - Natalia Terenteva)\n5 km salida en grupo libre femenina Davos (Copa del Mundo de la FIS 2026-2027)", "13.50€"),
     "Winter sports", "MATCH_1X2", "away", None, None, "Natalia Terenteva"),
    (kb(47, "Sencilla", "1.90", "Perdida", "Mejor Posición Final: Justus Strelow (Emilien Claude - Justus Strelow)\n15 km salida en grupo masculina Le Grand Bornand (Copa del Mundo de la IBU 2026-27)", "16.00€"),
     "Winter sports", "MATCH_1X2", "away", None, None, "Justus Strelow"),
]


@pytest.mark.parametrize("text, sport, kind, side, line, start, says", UNFOLDED + FOLDED)
def test_kambi_markets(text, sport, kind, side, line, start, says):
    assert rules.review(text) is None
    (b,), left = rules.read(text)
    assert left == "" and (b["sport"], b["market_type"], b["team_side"], b["line"], b["home_handicap"], b["selection"]) == (sport, kind, side, line, start, says)
    assert all(set(extract.BET_SCHEMA["required"]) <= set(b) for b in (b,))


def test_kambi_unfolded_whole(ai, fresh_db):
    text = "\n".join(t[0] for t in UNFOLDED + FOLDED)
    rows = [db.get_bet(UID, i) for i in asyncio.run(service.ingest(UID, text="BETTRACKER_CASA: Paf\n\n" + text))["new"]]
    assert len(rows) == len(UNFOLDED + FOLDED) and ai.sent == [] and not any(r["needs_review"] for r in rows), [r["review_reasons"] for r in rows if r["needs_review"]]
    assert {r["placed_at"] for r in rows} == {"2026-12-20 15:45"} and [r["sport"] for r in rows] == [t[1] for t in UNFOLDED + FOLDED]
    assert (rows[0]["kickoff"], rows[0]["competition"], rows[0]["is_live"]) == ("2026-12-21 23:00", "NCAAB", 0)
    assert (rows[5]["status"], rows[5]["payout"]) == ("cashout", 20)
    # placed after it began: in play
    assert rules.read(UNFOLDED[2][0].replace("21 dic 2026, 23:00", "20 dic 2026, 15:00"))[0][0]["is_live"] is True


@pytest.mark.parametrize("a, z, why", [
    ("Fútbol / Inglaterra", "Petanca / Inglaterra", ("deporte nuevo", "Petanca")), ("Fútbol / Inglaterra / National League\n", "", ("no dice el deporte", "Resultado Final")),
    ("Resultado: 2", "Resultado: 2\nReembolso 3.00€", None), ("Hartlepool United - Solihull Moors\n21", "Otro - Solihull Moors\n21", None)])
def test_kambi_unfolded_not_guessed(a, z, why):
    text = UNFOLDED[2][0].replace(a, z, 1)
    got = rules.review(text)
    assert text != UNFOLDED[2][0] and got and (why is None or (got["kind"], got["detail"]) == why), got


def test_kambi_combined_unfolded():
    legs = [("Ganador - Prórroga incluida: Philadelphia 76ers\nPhiladelphia 76ers - Miami Heat", "Baloncesto / NBA"),
            ("Ganador - Prórroga incluida: New York Knicks\nNew York Knicks - Cleveland Cavaliers", "Baloncesto / NBA")]
    folded = "DoblePerdida\n26 Nov 2026 • 00:55\nID Del Cupón: 10000000050\n" + "\n".join(l for l, _ in legs) + "\nCuotas:\n2.27\nApuesta:\n5.00€"
    under = lambda legs: "".join("\n%d\n%s\n@ 1.50\n%s\n26 nov 2026, 01:00\n%s\nResultado:\n1" % (k, *l.split("\n"), s) for k, (l, s) in enumerate(legs, 1))
    assert rules.review(folded)["detail"] == "no dice el deporte: Ganador - Prórroga incluida"
    (b,), left = rules.read(folded + under(legs))
    assert (left, b["sport"], len(b["legs"]), b["odds"]) == ("", "Basketball", 2, 2.27)
    assert rules.review(folded + under([legs[0], (legs[1][0], "Hockey sobre Hielo / NHL")]))["detail"] == "varios deportes"


def test_casa_written():
    assert service.casa_written("x 5 €\nbetfair") == ("Betfair", "x 5 €")
    assert service.casa_written("Pago: 14.70€ paf") == ("Paf", "Pago: 14.70€")
    for t in ("Pago: 14.70€", "Local - Visitante\nnada", "", "Real Madrid gana en bet365"):
        assert service.casa_written(t) == (None, t)


@pytest.mark.parametrize("text, ruled, want", [
    (KAMBI[4], True, None), (RT_OPEN, True, None),
    (KAMBI[4].replace("Total de goles", "Break points"), True, ("mercado nuevo", "Break points")),
    (KAMBI[4].replace("5.5", "8.5"), True, ("no dice el deporte", "Total de goles")),
    (KAMBI[1].replace("Leeds United - Fulham\nDisparos del", "Otro - Partido\nDisparos del"), True, None),
    (SEPTUPLE.replace("Total de goles: Menos de 3.5", "Total de puntos - Prórroga incluida: Más de 151.5"), True, ("combinada", "varios deportes")),
    (SEPTUPLE.replace("Resultado Final: Real Madrid", "Rebotes: Real Madrid"), True, ("combinada", "mercado nuevo: Rebotes")),
    (KAMBI[4].replace("Total de goles: Más de 5.5", "Resultado Final: Empate"), True, ("no dice el deporte", "Resultado Final")),
    (KAMBI[2].replace("32.00€", "30.00€"), True, ("no cuadra", "el cobro")),
    (RT_OPEN.replace("Fútbol", "Hockey"), True, ("deporte nuevo", "HockeyTurquía Superliga")),
    (RT_OPEN.replace("Activo", "Aplazado"), True, ("estado nuevo", "Aplazado")),
    ("algo sin pies ni cabeza", True, ("formato nuevo", "no veo dónde empieza la apuesta")),
    ("Simple\nLocal - Visitante\n1,80", False, ("sin reglas", "")), ("Múltiple\nA - B\nC - D", False, ("combinada", "")),
    ("Simple\nDoble oportunidad\nA - B", False, ("sin reglas", "")),
])
def test_review_says_what_is_odd(text, ruled, want):
    got = rules.review(text, ruled)
    assert (got and (got["kind"], got["detail"])) == want


def test_a_slip_in_a_rule_goes_to_the_ai(monkeypatch):
    monkeypatch.setattr(rules, "KB_LEGS", {})
    assert rules.read(KAMBI[4]) == ([], KAMBI[4])
