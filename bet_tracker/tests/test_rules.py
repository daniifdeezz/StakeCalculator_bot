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
    assert rules.read(PAF)[0] == rules.read(RETABET_ONE_LINE)[0] == rules.read("")[0] == []


def test_read_test_says_which_were_read_by_rule(ai):
    ai.answer = [raw_bet(ticket_id="O/10000001/0000004")]
    text = "\n".join([HK, DES.replace("Cuotas de partido", "Otro"), SIV])
    r = asyncio.run(readtest.run(text))
    assert [b["rule"] for b in r["bets"]] == [True, False, True] and r["missing"] == [] and r["parts"][0]["rules"] == 2
    rep = readtest.report(r, text)
    assert "2 leída(s) con reglas" in rep and "[regla]" in rep and "[trozo 1]" in rep
