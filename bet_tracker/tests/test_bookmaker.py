"""The extension heads what it copies with 'BETTRACKER_CASA: X': every bet
in that text is marked as placed at X."""
from app import db, service, stats
from tests.test_flow import raw_bet, run

UID = 9


def capture(monkeypatch, per_part):
    """extract() returning per_part[i] for the i-th text part it is given."""
    seen = []

    async def _fake(images=(), text="", note=""):
        seen.append(text)
        return list(per_part[len(seen) - 1]), 0
    monkeypatch.setattr(service, "extract", _fake)
    return seen


def test_split_by_bookmaker():
    assert service.split_by_bookmaker("hola") == [(None, "hola")]
    parts = service.split_by_bookmaker("BETTRACKER_CASA: Betfair\n\nA\nBETTRACKER_CASA: Winamax\nB")
    assert [(b, t.strip()) for b, t in parts] == [("Betfair", "A"), ("Winamax", "B")]


def test_history_marks_bookmaker_and_completes_screenshot_bets(fresh_db, monkeypatch):
    shot = raw_bet(event="Lakers vs Celtics", home="Lakers", away="Celtics", selection="Lakers",
                   market_type="MATCH_1X2", team_side="home", home_handicap=None, odds=1.9)
    capture(monkeypatch, [[shot]])
    first = run(service.ingest(UID, images=[b"x"]))["new"][0]
    assert db.get_bet(UID, first)["bookmaker"] is None
    other = raw_bet(event="Getafe vs Osasuna", home="Getafe", away="Osasuna", ticket_id="O/1/2")
    seen = capture(monkeypatch, [[shot, other]])
    r = run(service.ingest(UID, text="BETTRACKER_CASA: Betfair\n\nlas apuestas"))
    assert "BETTRACKER_CASA" not in seen[0]
    assert r["dups"] == 1 and len(r["new"]) == 1
    assert db.get_bet(UID, first)["bookmaker"] == "Betfair"           # completed from the history
    assert db.get_bet(UID, r["new"][0])["bookmaker"] == "Betfair"


def test_two_files_two_bookmakers(fresh_db, monkeypatch):
    a = raw_bet(event="A vs B", home="A", away="B")
    c = raw_bet(event="C vs D", home="C", away="D")
    capture(monkeypatch, [[a], [c]])
    r = run(service.ingest(UID, text="BETTRACKER_CASA: Betfair\nx\n\nBETTRACKER_CASA: Winamax\ny"))
    assert sorted(db.get_bet(UID, i)["bookmaker"] for i in r["new"]) == ["Betfair", "Winamax"]


def test_same_bet_at_two_bookmakers_is_two_bets(fresh_db, monkeypatch):
    b = raw_bet(event="A vs B", home="A", away="B")
    capture(monkeypatch, [[b]])
    run(service.ingest(UID, text="BETTRACKER_CASA: Betfair\nx"))
    capture(monkeypatch, [[b]])
    assert len(run(service.ingest(UID, text="BETTRACKER_CASA: Winamax\ny"))["new"]) == 1


def test_stats_by_bookmaker(fresh_db, monkeypatch):
    bets = [raw_bet(event="E%d vs F" % i, home="E%d" % i, away="F", status="won" if i % 2 else "lost",
                    payout=21.0 if i % 2 else 0) for i in range(4)]
    capture(monkeypatch, [bets[:2], bets[2:]])
    r = run(service.ingest(UID, text="BETTRACKER_CASA: Betfair\nx\nBETTRACKER_CASA: Winamax\ny"))
    tid = db.add_tipster(UID, "Pepe")
    for i in r["new"]:
        db.save_batch(UID, r["batch_id"], tid, only_bet=i)
    books = {b["name"]: b for b in stats.report(UID)["books"]}
    assert set(books) == {"Betfair", "Winamax"} and books["Betfair"]["n"] == 2


def test_copied_again_from_its_casa_fixes_the_casa(fresh_db, monkeypatch):
    """Speedybet's bets saved as Paf's (its history is on Paf's pages): the same ticket
    copied again from Speedybet takes Speedybet."""
    bet = raw_bet(event="A vs B", home="A", away="B", ticket_id="13430798391")
    capture(monkeypatch, [[bet]])
    first = run(service.ingest(UID, text="BETTRACKER_CASA: Paf\n\nx"))["new"][0]
    assert db.get_bet(UID, first)["bookmaker"] == "Paf"
    capture(monkeypatch, [[bet]])
    r = run(service.ingest(UID, text="BETTRACKER_CASA: Speedybet\n\nx"))
    assert r["dups"] == 1 and not r["new"]
    assert db.get_bet(UID, first)["bookmaker"] == "Speedybet"


def test_casa_from_the_note_or_first_line(fresh_db, monkeypatch):
    """Speedybet's history pasted by hand reads like Paf's ("ID del cupón"): the note, or
    the casa alone on the first line, says it is Speedybet's."""
    a = raw_bet(event="A vs B", home="A", away="B", ticket_id="111111111")
    capture(monkeypatch, [[a]])
    r = run(service.ingest(UID, text="ID del cupón: 111111111", note="son de speedybet"))
    assert db.get_bet(UID, r["new"][0])["bookmaker"] == "Speedybet"
    c = raw_bet(event="C vs D", home="C", away="D", ticket_id="222222222")
    seen = capture(monkeypatch, [[c]])
    r = run(service.ingest(UID, text="Speedybet\nID del cupón: 222222222"))
    assert db.get_bet(UID, r["new"][0])["bookmaker"] == "Speedybet" and not seen[0].startswith("Speedybet")
    # without saying it: Paf, as before; and that guess never changes a casa already said
    e = raw_bet(event="E vs F", home="E", away="F", ticket_id="333333333")
    capture(monkeypatch, [[e]])
    r = run(service.ingest(UID, text="ID del cupón: 333333333"))
    assert db.get_bet(UID, r["new"][0])["bookmaker"] == "Paf"
    capture(monkeypatch, [[a]])
    run(service.ingest(UID, text="ID del cupón: 111111111"))
    assert db.get_bet(UID, db.find_existing(UID, {"ticket_id": "111111111"})["id"])["bookmaker"] == "Speedybet"
    # Paf's saved before, pasted again saying Speedybet: Speedybet
    capture(monkeypatch, [[e]])
    run(service.ingest(UID, text="ID del cupón: 333333333", note="speedybet"))
    assert db.find_existing(UID, {"ticket_id": "333333333"})["bookmaker"] == "Speedybet"


def test_note_just_paf_or_speedy(fresh_db, monkeypatch):
    """«speedy» or «paf» alone in the note is enough to tell the Kambi twins apart."""
    a = raw_bet(event="G vs H", home="G", away="H", ticket_id="444444444")
    capture(monkeypatch, [[a]])
    r = run(service.ingest(UID, text="ID del cupón: 444444444", note="speedy"))
    assert db.get_bet(UID, r["new"][0])["bookmaker"] == "Speedybet"
    capture(monkeypatch, [[a]])
    run(service.ingest(UID, text="ID del cupón: 444444444", note="paf"))
    assert db.find_existing(UID, {"ticket_id": "444444444"})["bookmaker"] == "Paf"


def test_a_casa_is_one_however_it_is_written(fresh_db):
    """OddsHub's "PAF", "888Sport" or a name with something you can't see: the same casa."""
    from app import casas, connector
    tid = db.add_tipster(UID, "Pepe")
    for name in ("Paf", "PAF ES", "paf", "888sport", "888Sport", "Betfair", "Betfair\u200b", "Betfair\u00a0ES", "Betfair Sportsbook",
                 "Nuevabet", "Nuevabet", "NuevaBet", None):
        i = db.insert_bet(UID, db.new_batch(UID, "t"), dict(raw_bet(status="won", odds=2.0, stake=10), bookmaker=name))
        db.update_bet(UID, i, state="saved", tipster_id=tid)
    want = {"PAF": 3, "888sport": 2, "Betfair": 4, "Nuevabet": 3, "Sin casa": 1}
    rep = stats.report(UID)["books"]
    assert {b["name"]: b["n"] for b in rep} == want and len(rep) == len(want)
    assert connector.summary(UID, {})["apuestas_por"]["casa"] == want
    assert {c["name"]: c["total"]["n"] for c in casas.overview(UID)["casas"]}["Betfair"] == 4
