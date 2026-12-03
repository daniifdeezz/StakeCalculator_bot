import asyncio

import pytest

from app import db, service
from app.betlogic import clean_extracted
from app.extract import chunk_text
from tests.test_flow import fake_extract, raw_bet

WINAMAX = """Referencia\tFecha \tTipo\tEstatus\tImporte (€) \tGanancias (€) 

Todos

Todos
6KTB7WAW / 2967746184\t01/11/2026 01:30:59\tSimple\tGanado\t5,00\t12,25
Baloncesto - Estados Unidos - NBA - Memphis Grizzlies / Sacramento Kings
Número total de puntos : Más de 222,5
6KU0US6P / 2968488453\t01/11/2026 13:28:37\tSimple\tAnulado\t5,00\t
Fútbol - Noruega - 3. Division - Skjetten / Skedsmo
Número total de goles : Menos de 7
6KU33PX4 / 2968664288\t01/11/2026 14:31:33\tSimple\tEn curso\t15,00\t
Fútbol - Italia - Serie A - Lazio / Cagliari   
Effectue 2 tirs ou plus : Davide Frattesi
Nombre de tirs cadrés : Plus de 5,5
6KU3VMWN / 2968729759\t01/11/2026 14:53:16\tSimple\tGanado\t10,00\t16,00
Fútbol - Estonia - Meistriliiga - Flora Tallinn / Trans Narva
Resultado : Flora Tallinn
6KU5F35S / 2968848206\t01/11/2026 15:36:23\tSimple\tEn curso\t15,00\t
Baloncesto - Suiza - LNB - Villars Basket / Lugano Tigers U23
Ganador : Villars Basket
6KU5F3YG / 2968848241\t01/11/2026 15:36:24\tSimple\tEn curso\t5,00\t
Baloncesto - Suiza - LNB - Villars Basket / Lugano Tigers U23
Hándicap de puntos (handicap) : Villars Basket -3.5"""

UID = 21


def nba(**kw):
    b = raw_bet(ticket_id="6KTB7WAW / 2967746184", placed_at="2026-11-01 01:30", sport="Basketball",
                competition="Estados Unidos - NBA", event="Memphis Grizzlies vs Sacramento Kings",
                home="Memphis Grizzlies", away="Sacramento Kings", kickoff=None,
                market_type="TOTAL", market_raw="Número total de puntos : Más de 222,5",
                selection="Más de 222.5", team_side="over", line=222.5, home_handicap=None,
                odds=None, stake=5.0, status="won", payout=12.25)
    b.update(kw)
    return b


def test_chunks_only_cut_at_winamax_references():
    chunks = chunk_text(WINAMAX, size=300)
    assert len(chunks) > 2
    for c in chunks[1:]:
        assert c.split(" / ")[0].isalnum() and len(c.split(" / ")[0]) == 8   # starts at a reference
    assert sum(c.count(" / 29") for c in chunks) == 6


def test_odds_from_return_and_missing_odds_flagged():
    won = clean_extracted(nba())
    assert won["odds"] == 2.45 and "falta la cuota" not in won["review_reasons"]
    void = clean_extracted(nba(status="void", payout=None))
    assert void["odds"] is None and "falta la cuota" in void["review_reasons"]


def test_history_then_screenshot_completes_the_odds(fresh_db, monkeypatch):
    open_bet = nba(ticket_id="6KU5F3YG / 2968848241", status="pending", payout=None,
                   market_type="ASIAN_HANDICAP", selection="Villars Basket -3.5", team_side="home",
                   line=-3.5, event="Villars Basket vs Lugano Tigers U23", home="Villars Basket",
                   away="Lugano Tigers U23")
    monkeypatch.setattr(service, "extract", fake_extract([open_bet]))
    res = asyncio.run(service.ingest(UID, text="x"))
    db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "T"))
    bid = res["new"][0]
    assert db.get_bet(UID, bid)["odds"] is None
    # later: the settled screenshot of the same ticket, which shows the odds
    shot = dict(open_bet, odds=1.85, status="won", payout=9.25)
    monkeypatch.setattr(service, "extract", fake_extract([shot]))
    res = asyncio.run(service.ingest(UID, text="x"))
    b = db.get_bet(UID, bid)
    assert res["new"] == [] and b["odds"] == 1.85 and b["status"] == "won"
    assert "falta la cuota" not in (b["review_reasons"] or "")


def test_export_skips_bets_without_odds(fresh_db, monkeypatch):
    bets = [nba(), nba(ticket_id="6KU0US6P / 2968488453", status="lost", payout=None,
                       event="Skjetten vs Skedsmo", home="Skjetten", away="Skedsmo", sport="Football")]
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(UID, text="x"))
    db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "T"))
    files, pending = service.build_exports(UID)
    assert sum(n for _, _, n, _ in files) == 1                    # only the priced NBA win
    assert [b["id"] for b in service.missing_odds(UID)] == [res["new"][1]]
    from app.betlogic import realized_profit
    assert realized_profit(db.get_bet(UID, res["new"][0])) == pytest.approx(7.25)


def test_fill_missing_odds_from_the_browser(fresh_db, monkeypatch):
    from types import SimpleNamespace
    from app import bot
    from tests.test_browse import callbacks, press
    lost = nba(status="lost", payout=None)
    monkeypatch.setattr(service, "extract", fake_extract([lost, nba(ticket_id="X / 1")]))
    res = asyncio.run(service.ingest(UID, text="x"))
    db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "T"))
    bid = res["new"][0]
    ctx = SimpleNamespace(user_data={})
    from app import browse
    text, kb = browse.list_view(UID, browse.state(ctx))
    assert "lnq" in callbacks(kb)
    q = press(ctx, UID, "lnq")
    assert "sin cuota" in q.text and "1 apuesta" in q.text
    q = press(ctx, UID, "lbo:%d" % bid)
    assert ctx.user_data["await"] == ("odds", bid)

    replies = []

    async def reply_text(text, **kw):
        replies.append(text)
    msg = SimpleNamespace(text="1,9", from_user=SimpleNamespace(id=UID), chat_id=1, reply_text=reply_text)
    asyncio.run(bot.on_text(SimpleNamespace(message=msg), SimpleNamespace(
        user_data=ctx.user_data, chat_data={}, application=None)))
    assert db.get_bet(UID, bid)["odds"] == 1.9 and "Ya no queda ninguna sin cuota" in replies[0]
    assert service.missing_odds(UID) == []


def test_pasted_history_is_a_check(fresh_db, monkeypatch):
    from app import bot
    # added earlier by screenshot (with odds)
    shot = nba(odds=2.45, status="pending", payout=None)
    monkeypatch.setattr(service, "extract", fake_extract([shot]))
    res = asyncio.run(service.ingest(UID, images=[(b"x", "image/png")]))
    db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "T"))
    # the history: that one (now won) + one that was never sent by screenshot
    missing = nba(ticket_id="6KU0US6P / 2968488453", status="lost", payout=None,
                  event="Skjetten vs Skedsmo", home="Skjetten", away="Skedsmo", sport="Football",
                  market_type="TOTAL", selection="Menos de 7", team_side="under", line=7.0)
    monkeypatch.setattr(service, "extract", fake_extract([nba(), missing]))
    res = asyncio.run(service.ingest(UID, text=WINAMAX))
    msg = bot.batch_message(UID, res)["text"]
    assert "Historial comprobado</b>: 2 apuestas" in msg and "1 faltaba" in msg
    assert "1 no trae la cuota" in msg and "Menos de 7" in msg
    stored = db.bets_where(UID, "ticket_id=?", ("6KTB7WAW / 2967746184",))[0]
    assert stored["status"] == "won" and stored["odds"] == 2.45      # screenshot's odds kept

    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "T"))
    text, kb = bot.saved_view(UID, ids, "T")
    assert "Falta la cuota" in text
    assert [b.callback_data for r in kb.inline_keyboard for b in r][:-1] == ["lbo:%d" % ids[0]]

    # nothing missing the next time
    res = asyncio.run(service.ingest(UID, text=WINAMAX))
    assert "No falta ninguna" in bot.batch_message(UID, res)["text"]


def test_extension_since_header_ignores_older_bets(fresh_db, monkeypatch):
    from app import bot
    seen = {}

    async def fake(images=(), text="", note=""):
        seen["text"] = text
        return [nba(), nba(ticket_id="OLD / 1", placed_at="2026-09-15 20:00")], 0
    monkeypatch.setattr(service, "extract", fake)
    res = asyncio.run(service.ingest(UID, text="BETTRACKER_DESDE: 2026-10-01\n" + WINAMAX))
    assert "BETTRACKER_DESDE" not in seen["text"]
    assert len(res["new"]) == 1 and res["older"] == 1
    assert "1 apuesta anterior al 01/10/2026 ignorada" in bot.batch_message(UID, res)["text"]


def test_betfair_history_with_collapsed_bets(fresh_db, monkeypatch):
    """The user's Betfair file: one bet expanded (BK Opava), the rest collapsed."""
    from app import bot
    # already in the tracker from screenshots
    stored = raw_bet(event="Sampaense Basket vs Academica/Efapel", home="Sampaense Basket",
                     away="Academica/Efapel", sport="Basketball", market_type="TOTAL",
                     market_raw="Total de puntos Más de +158.5", selection="Más de 158.5",
                     team_side="over", line=158.5, home_handicap=None, odds=1.82, stake=15,
                     status="won", payout=27.30, placed_at="2026-10-30 21:48")
    monkeypatch.setattr(service, "extract", fake_extract([stored]))
    asyncio.run(service.ingest(UID, images=[(b"x", "image/png")]))

    src = ("txt", 0)
    opava = raw_bet(event="BK Opava II vs Basket Brno U23", home="BK Opava II", away="Basket Brno U23",
                    sport="Basketball", market_type="ASIAN_HANDICAP", selection="BK Opava II +4.5",
                    team_side="home", line=4.5, home_handicap=None, odds=1.85, stake=15, status="won",
                    payout=27.75, ticket_id="O/14203801/0002428", placed_at="2026-11-01 12:54")
    hidden = dict(event=None, home=None, away=None, placed_at=None, kickoff=None, ticket_id=None,
                  competition=None)
    rows = [dict(opava, _src=src),
            dict(raw_bet(**hidden, market_type="MATCH_1X2", selection="BK Opava II", team_side="home",
                         odds=2.55, stake=5, status="won", payout=12.75), _src=src),
            dict(raw_bet(**hidden, market_type="MATCH_1X2", selection="Empate", team_side="draw",
                         odds=2.40, stake=10, status="won", payout=24.0), _src=src),
            dict(raw_bet(**hidden, market_type="TOTAL", selection="Más de +158.5", team_side="over",
                         line=158.5, home_handicap=None, odds=1.82, stake=15, status="won", payout=27.30),
                 _src=src)]
    monkeypatch.setattr(service, "extract", fake_extract(rows))
    res = asyncio.run(service.ingest(UID, text="BETTRACKER_DESDE: 2026-10-01\nhistorial"))
    assert res["dups"] == 1                                        # the 158.5 one, matched without its match
    new = {db.get_bet(UID, i)["selection"]: db.get_bet(UID, i) for i in res["new"]}
    assert new["BK Opava II"]["event"] == "BK Opava II vs Basket Brno U23"   # names the team
    assert "Empate" not in new and res["unreadable"] == 1          # not given BK Opava's match, not added
    assert "1 plegada sin fecha ni partido" in bot.batch_message(UID, res)["text"]


def test_finished_cards_are_cut_at_simple_not_at_short_dates():
    card = ("\nSimple\n\n{st}\n01/11\nEquipo{i}\n106\n83\nRival{i}\nNúmero total de puntos\n\nMás de 19{i},5\n\n"
            "1,5{i}\nImporte\n10,00 €\nGanancias\n0,00 €\nRef: 6KUB{i:04d} / 29694{i:05d}\n18:29 - 1 noviembre 2026")
    text = "".join(card.format(i=i, st="Perdida" if i % 2 else "Ganada") for i in range(40))
    chunks = chunk_text(text, size=1200)
    assert len(chunks) > 4
    for c in chunks:
        assert c.splitlines()[0] == "Simple"                       # starts at a card
        assert c.count("Simple") == c.count("Ref:")                # no card split in two
    assert sum(c.count("Ref:") for c in chunks) == 40
