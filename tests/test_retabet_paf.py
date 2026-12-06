"""Retabet's and Paf's copied histories: their bookmaker from the page's
words, each ticket in one piece when a long paste is split, and the date it
was placed as printed next to its reference (not the match's)."""
from app import db, extract, service
from app.betlogic import book_from_text
from tests.test_flow import fake_extract, raw_bet, run
from tests.test_web import H, UID, client  # noqa: F401  (fixture)

RETABET = """Premiado
05/12/2026 - 15:56
Nº de boleto: 742669873
BALONCESTO
SEGUNDA FEB
05/12/2026 - 19:14
Cáceres - Spanish Basketball Academy
Ganador partido: 1
Resultado: 1
Cuota: 1,65
Importe apostado
14,00 €
Ganancia
23,10 €
No premiado
04/12/2026 - 18:34
Nº de boleto: 742473254
BALONCESTO
COREA DEL SUR WKBL
05/12/2026 - 08:00
Incheon Shinhan Bank S-Birds - Busan Bnk Sum
Hándicap: Busan Bnk Sum (-3,5)
Resultado: Incheon Shinhan Bank S-Birds (+3,5)
Cuota: 2,10
Importe apostado
11,00 €
Ganancia máxima
23,10 €
"""
# as it came pasted in one go: state, date and reference on one line
RETABET_ONE_LINE = "Premiado05/12/2026 - 12:22Nº de boleto: 742606595\n* BalonmanoSuecia Allsvenskan Femenina\n* 05/12/2026 - 17:30\n"

PAF = """Sencilla
 @
4.50
Perdida
5 dic 2026 • 15:13
ID del cupón: 13430798391
Cuotas del partido: Isabella Barrera Aguirre
Luciana Moyano - Isabella Barrera Aguirre
Apuesta:
2.85€
Sencilla
 @
(2.15)
Nula
5 dic 2026 • 12:25
ID del cupón: 13430045010
Mejor Posición Final: Miha Hrobat (Cameron Alexander - Miha Hrobat)
Super G Men Beaver Creek (FIS World Cup 2026/27)
Apuesta:
8.69€
Pago:
8.69€
"""


def test_the_page_says_which_bookmaker():
    assert book_from_text(RETABET) == "Retabet"
    assert book_from_text(PAF) == "Paf"
    assert book_from_text("Simple @ 1.90 Ganada") is None


def test_placed_is_the_ticket_date_not_the_match():
    got = service.printed_placed(RETABET + RETABET_ONE_LINE + PAF)
    assert got["742669873"] == "2026-12-05 15:56"           # not 19:14, the match
    assert got["742473254"] == "2026-12-04 18:34"
    assert got["742606595"] == "2026-12-05 12:22"
    assert got["13430798391"] == "2026-12-05 15:13"
    assert got["13430045010"] == "2026-12-05 12:25"


def test_a_long_paste_is_cut_between_tickets():
    for text, first in ((RETABET * 30, ("Premiado", "No premiado")), (PAF * 30, ("Sencilla",))):
        chunks = extract.chunk_text(text, size=700)
        assert len(chunks) > 5
        assert all(c.splitlines()[0].strip() in first for c in chunks), [c.splitlines()[0] for c in chunks]


def test_a_retabet_paste_is_saved_as_retabet(fresh_db, monkeypatch):
    read = raw_bet(ticket_id="742669873", placed_at="2026-12-05 19:14", kickoff="2026-12-05 19:14",
                   sport="Basketball", event="Cáceres vs Spanish Basketball Academy", home="Cáceres",
                   away="Spanish Basketball Academy", market_raw="Ganador partido: 1", market_type="MATCH_1X2",
                   selection="Cáceres", team_side="home", home_handicap=None, odds=1.65, stake=14,
                   status="won", payout=23.10)
    monkeypatch.setattr(service, "extract", fake_extract([read]))
    res = run(service.ingest(1, text=RETABET))
    b = db.get_bet(1, res["new"][0])
    assert b["bookmaker"] == "Retabet" and b["placed_at"] == "2026-12-05 15:56"


def test_read_test_saves_nothing_and_reports(client, monkeypatch):
    read = raw_bet(ticket_id="742669873", placed_at="2026-12-05 19:14", sport="Basketball",
                   event="Cáceres vs Spanish Basketball Academy", market_raw="Ganador partido: 1",
                   market_type="MATCH_1X2", selection="Cáceres", team_side="home", home_handicap=None,
                   odds=1.65, stake=14, status="won", payout=23.10)
    monkeypatch.setattr(extract, "extract", fake_extract([read]))
    r = client.post("/api/readtest", json={"text": RETABET}, headers=H).json()
    assert r["refs"] == 2 and r["missing"] == ["742473254"]           # the second ticket wasn't read
    b = r["bets"][0]["app"]
    assert b["bookmaker"] == "Retabet" and b["placed_at"] == "2026-12-05 15:56"
    assert db.bets_where(UID, "1=1") == []                                # nothing saved
    rep = client.post("/api/readtest/report", json={"result": r, "text": RETABET, "wrong": [0],
                                                    "comment": "la 2 falta"}, headers=H).json()["report"]
    assert "SIN LEER: 742473254" in rep and "✗ #1" in rep and "la 2 falta" in rep and "Nº de boleto: 742473254" in rep


KARVAN = """No premiado
01/12/2026 - 12:22
Nº de boleto: 741900001
LIVE
Fútbol
Copa de Azerbaiyán
01/12/2026 - 11:00
FK Karvan - Zira Ik
Más/menos goles: + de 2,5
Resultado: - de 2,5
Cuota: 1,50
Importe apostado
10,00 €
Ganancia máxima
15,00 €
"""


def test_the_printed_over_beats_the_result_line(fresh_db, monkeypatch):
    """The AI took «Resultado: - de 2,5» for the bet: it was «+ de 2,5»."""
    assert service.printed_sides(KARVAN + RETABET + RETABET_ONE_LINE) == {"741900001": ("over", 2.5)}   # not the handicap
    wrong = raw_bet(ticket_id="741900001", placed_at="2026-12-01 12:22", event="FK Karvan vs Zira Ik", home="FK Karvan",
                    away="Zira Ik", market_raw="Más/menos goles: - de 2,5", market_type="TOTAL", selection="Menos de 2.5",
                    team_side="under", line=2.5, home_handicap=None, odds=1.5, stake=10, status="lost", payout=0)
    monkeypatch.setattr(service, "extract", fake_extract([wrong]))
    b = db.get_bet(1, run(service.ingest(1, text=KARVAN))["new"][0])
    assert b["team_side"] == "over" and b["selection"] == "Más de 2.5" and b["line"] == 2.5


def test_editing_the_selection_moves_the_side(client, monkeypatch):
    wrong = raw_bet(event="FK Karvan vs Zira Ik", home="FK Karvan", away="Zira Ik", market_raw="Total goles",
                    market_type="TOTAL", selection="Menos de 2.5", team_side="under", line=2.5, home_handicap=None)
    monkeypatch.setattr(service, "extract", fake_extract([wrong]))
    bid = run(service.ingest(UID, text="x"))["new"][0]
    client.patch("/api/bets/%d" % bid, json={"selection": "Más de 2.5"}, headers=H)
    b = db.get_bet(UID, bid)
    assert b["team_side"] == "over" and b["selection"] == "Más de 2.5"


POKERSTARS = """BETTRACKER_CASA: PokerStars

Apuesta total:
14,00€
Ganancia:
No has ganado
Ver detalle
Detalle de la hoja de apuesta

Individual

1

/1

04/12/2026 20:12:09

No has ganado
Paraguay - Primera División
4991550
Sportivo Ameliano
Club Libertad Asunción
5/12 22:00
1
1
MÁS/MENOS DE 2.5

MÁS DE (1.65)

Informe: MENOS DE

Apuesta Total:

14,00€

Cuota:

1.65

Ganancia potencial:

23,10€

Información de la hoja de apuesta

Código de la hoja de apuesta ES01FQJPFSCCMQ3UAIDT

Fecha de venta 04/12/2026 - 20:12:09

Fecha de caducidad 05/12/2026

Hoja de apuesta anterior
Entrada siguiente
Apuesta total:
10,91€
Ganancia:
19,63€
Ver detalle
Detalle de la hoja de apuesta

Individual

1

/1

05/12/2026 12:28:11

Has ganado 19,63€
Premier League
4995545
Aston Villa FC
Crystal Palace FC
5/12 16:00
2
1
EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)

MÁS DE (1.80)

Apuesta Total:

10,91€

Cuota:

1.79

Ganancia:

19,63€

Información de la hoja de apuesta

Código de la hoja de apuesta ES01FQJH3I6HZNKUAO5S

Fecha de venta 05/12/2026 - 12:28:11

Fecha de caducidad 06/12/2026
"""


def test_pokerstars_code_sale_date_and_side():
    assert book_from_text(POKERSTARS) == "PokerStars"
    placed = service.printed_placed(POKERSTARS)
    assert placed["ES01FQJPFSCCMQ3UAIDT"] == "2026-12-04 20:12"
    assert placed["ES01FQJH3I6HZNKUAO5S"] == "2026-12-05 12:28"
    sides = service.printed_sides(POKERSTARS)
    assert sides["ES01FQJPFSCCMQ3UAIDT"] == ("over", 2.5)            # not the «Informe: MENOS DE»
    assert sides["ES01FQJH3I6HZNKUAO5S"] == ("over", 2.5)
    chunks = extract.chunk_text(POKERSTARS.split("\n\n", 1)[1] * 20, size=900)
    assert len(chunks) > 5 and all(c.splitlines()[0].strip() == "Apuesta total:" for c in chunks)


def test_pokerstars_informe_is_not_the_bet(fresh_db, monkeypatch):
    wrong = raw_bet(ticket_id="ES01FQJPFSCCMQ3UAIDT", placed_at="2026-12-05 22:00", event="Sportivo Ameliano vs Club Libertad Asunción",
                    home="Sportivo Ameliano", away="Club Libertad Asunción", market_raw="MÁS/MENOS DE 2.5", market_type="TOTAL",
                    selection="Menos de 2.5", team_side="under", line=2.5, home_handicap=None, odds=1.65, stake=14,
                    status="lost", payout=0)
    monkeypatch.setattr(service, "extract", fake_extract([wrong]))
    b = db.get_bet(1, run(service.ingest(1, text=POKERSTARS))["new"][0])
    assert b["bookmaker"] == "PokerStars" and b["placed_at"] == "2026-12-04 20:12"
    assert b["team_side"] == "over" and b["selection"] == "Más de 2.5"


def test_pokerstars_ticket_without_its_information_open():
    one = POKERSTARS.split("Hoja de apuesta anterior")[1]
    one = one.split("Información de la hoja")[0]
    assert book_from_text(one) == "PokerStars"
    assert extract._site_starts(one.splitlines()) == {2}           # "", "Entrada siguiente", "Apuesta total:"


LUCKIA = """BETTRACKER_CASA: Luckia

Volver
SIMPLE
04/12/2026 12:48
PERDIDA
Dyn. Altai Barnaul - Ryazan
1
2,40
Hándicap -0.5
Rusia Vhl - 13:00 - 04/12/2026
Ver resultado
PIN:
1503024922154
Cuota total:
2,40
Importe apostado:
14,00 €
Ganancias totales:
0,00 €

Volver
SIMPLE
03/12/2026 12:16
GANADA
Dormagen - Eintracht Hagen
1
1,87
Ganador sin empate
Alemania 2. Bundesliga - 19:00 - 03/12/2026
Ver resultado
PIN:
1503012345678
Cuota total:
1,87
Importe apostado:
12,00 €
Ganancias totales:
22,44 €
"""


def test_luckia_pin_and_placed_date():
    assert book_from_text(LUCKIA) == "Luckia"
    got = service.printed_placed(LUCKIA)
    assert got["1503024922154"] == "2026-12-04 12:48"           # not 13:00, the match
    assert got["1503012345678"] == "2026-12-03 12:16"
    chunks = extract.chunk_text(LUCKIA.split("\n\n", 1)[1] * 20, size=700)
    assert len(chunks) > 5 and all(c.splitlines()[0].strip() == "Volver" for c in chunks)   # the window's first line


def test_luckia_card_then_window_is_cut_once():
    """An older copy: the closed card, then its window: one ticket, cut before the card only."""
    card = "SIMPLE 04/12/2026 12:48 PERDIDA\nDyn. Altai Barnaul - Ryazan | Hándicap -0.5\nApostado\n14,00 €\nGanancias\n0,00 €\n"
    lines = (card + LUCKIA.split("\n\n", 1)[1]).splitlines()
    assert extract._site_starts(lines) == {0, lines.index("03/12/2026 12:16") - 2}


def test_luckia_paste_is_saved_as_luckia(fresh_db, monkeypatch):
    read = raw_bet(ticket_id="1503024922154", placed_at="2026-12-04 13:00", event="Dyn. Altai Barnaul vs Ryazan",
                   home="Dyn. Altai Barnaul", away="Ryazan", market_raw="Hándicap -0.5", market_type="ASIAN_HANDICAP",
                   selection="Dyn. Altai Barnaul -0.5", team_side="home", home_handicap=-0.5, odds=2.4, stake=14,
                   status="lost", payout=0, sport="Ice hockey")
    monkeypatch.setattr(service, "extract", fake_extract([read]))
    b = db.get_bet(1, run(service.ingest(1, text=LUCKIA))["new"][0])
    assert b["bookmaker"] == "Luckia" and b["placed_at"] == "2026-12-04 12:48"
