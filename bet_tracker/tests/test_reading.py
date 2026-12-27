"""«📥 Leer apuestas», the tracker's side: what it says it has, how far down a
casa's history has to be read, and an answer for every bet it is handed."""
import asyncio
import json
from datetime import datetime

import pytest

from app import db, reading, service, undo
from app.extract import ExtractError
from tests.test_flow import raw_bet
from tests.test_web import H, UID, client  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 21, 20, 0)


def ps(n):
    return "ES01FQJH3I6HZNKUAO%02d" % n


def raw(n, **kw):
    b = raw_bet(ticket_id=ps(n), placed_at="2026-12-20 12:%02d" % n, event="Local %d vs Visitante %d" % (n, n),
                home="Local %d" % n, away="Visitante %d" % n, market_raw="Total", market_type="TOTAL",
                selection="Más de 2.5", team_side="over", line=2.5, odds=1.8, stake=10.0, status="lost", payout=0)
    b.update(kw)
    return b


def card(n, open_=False, ref=True):
    return {"ref": ps(n) if ref else None, "open": open_,
            "text": "Apuesta total: 10,00€\nNo has ganado\nLocal %d\nVisitante %d\nCódigo de la hoja de apuesta %s" % (n, n, ps(n))}


@pytest.fixture
def ai(fresh_db, monkeypatch):
    """The AI: reads each card by its number; `skip` it leaves out when there
    are several together, `never` always, `down` fails."""
    class AI:
        skip, never, down, calls, answer = set(), set(), False, [], staticmethod(raw)
    me = AI()
    me.calls = []

    async def extract(images=(), text="", note="", typed=False):
        ns = [n for n in range(60) if ps(n) in text]
        me.calls.append(ns)
        if me.down is True or me.down == "many" and len(ns) > 1:
            raise ExtractError("caído")
        return [me.answer(n) for n in ns if n not in me.never and not (len(ns) > 1 and n in me.skip)], 0
    monkeypatch.setattr(service, "extract", extract)
    return me


def ingest(*cards, book="PokerStars"):
    return asyncio.run(reading.ingest(UID, book, list(cards)))


def states(r):
    return [x["state"] for x in r["results"]]


def test_every_card_has_its_answer(ai):
    r = ingest(card(1), card(2), card(3))
    assert states(r) == ["new"] * 3 and r["new"] == 3
    again = ingest(card(1), card(2), card(4))
    assert states(again) == ["dup", "dup", "new"]
    assert len(db.bets_where(UID)) == 4                          # sending it twice repeats nothing


def test_a_card_the_ai_skips_is_read_alone(ai):
    ai.skip = {2}
    r = ingest(card(1), card(2), card(3))
    assert states(r) == ["new"] * 3 and ai.calls == [[1, 2, 3], [2]]


def test_a_wrong_reference_does_not_pass_for_another_bet(ai):
    ai.answer = lambda n: raw(n, ticket_id="ES01FQJH3I6HZNKUAX99" if n == 2 else ps(n))
    r = ingest(card(1), card(2), card(3))
    assert states(r) == ["new"] * 3
    assert sorted(b["ticket_id"] for b in db.bets_where(UID)) == [ps(1), ps(2), ps(3)]


def test_unread_waits_with_its_text_and_is_filled_in_later(ai):
    ai.never = {2}
    r = ingest(card(1), card(2))
    assert states(r) == ["new", "unread"]
    left = db.get_bet(UID, r["results"][1]["id"])
    assert left["state"] == "draft" and "Local 2" in left["selection"] and left["needs_review"] and service.is_unread(left)
    known = reading.known(UID, "PokerStars", now=NOW)["tickets"]
    assert [t["id"] for t in known] == [ps(1)]                  # the unread one is asked for again
    assert ingest(card(2))["unread"] == 1 and len(db.bets_where(UID)) == 2
    ai.never = set()
    r = ingest(card(2))
    b = db.get_bet(UID, left["id"])
    assert states(r) == ["updated"] and len(db.bets_where(UID)) == 2
    assert (b["selection"], b["status"], b["event"]) == ("Más de 2.5", "lost", "Local 2 vs Visitante 2")
    assert "no he podido" not in (b["review_reasons"] or "") and not service.is_unread(b)


def test_what_you_completed_by_hand_is_not_written_over(ai):
    ai.never = {2}
    bid = ingest(card(2))["results"][0]["id"]
    db.update_bet(UID, bid, selection="Lo que cogí")
    ai.never = set()
    ingest(card(2))
    assert db.get_bet(UID, bid)["selection"] == "Lo que cogí"


def test_ai_down_leaves_nothing_behind(ai):
    ai.down = True
    r = ingest(card(1), card(2))
    assert states(r) == ["failed", "failed"] and not db.bets_where(UID)
    ai.down = "many"
    assert states(ingest(card(1), card(2))) == ["new", "new"]


def test_open_bets_are_pending_and_settle_later(ai):
    ai.answer = lambda n: raw(n, status="won", payout=18)
    assert states(ingest(card(1, open_=True))) == ["new"]
    assert db.bets_where(UID)[0]["status"] == "pending"
    assert states(ingest(card(1))) == ["updated"]
    b = db.bets_where(UID)[0]
    assert (b["status"], b["payout"]) == ("won", 18)


def test_a_capture_without_reference_gets_it(ai):
    db.insert_bet(UID, db.new_batch(UID, "telegram"),
                  dict(service.clean_extracted(raw(7, ticket_id=None, status="pending", payout=None), now=NOW), bookmaker="PokerStars"))
    k = reading.known(UID, "PokerStars", now=NOW)
    assert k["noref"] == 1 and not k["tickets"]
    assert states(ingest(card(7))) == ["updated"]
    b, = db.bets_where(UID)
    assert (b["ticket_id"], b["status"]) == (ps(7), "lost")


def test_oddshub_bets_are_not_sent_every_time(ai, monkeypatch):
    twin = {"id": 99, "tipster_id": 1}
    monkeypatch.setattr(db, "find_unit_twin", lambda *a, **k: twin)
    assert states(ingest(card(1))) == ["dup"] and not db.bets_where(UID)
    assert reading.known(UID, "PokerStars", now=NOW)["tickets"] == [{"id": ps(1), "pending": False, "placed": ""}]
    db.wipe(UID)
    assert not reading.known(UID, "PokerStars", now=NOW)["tickets"]


def test_cards_without_reference_are_read_one_by_one(ai):
    r = ingest(card(1), dict(card(2), ref=None), dict(card(3), ref=None))
    assert states(r) == ["new"] * 3
    assert sorted(ai.calls) == [[1], [2], [3]]


# ── how far down ────────────────────────────────────────────────────────

def bet(ticket, placed, status="won", book="Winamax", **kw):
    return db.insert_bet(UID, db.new_batch(UID, "web"), dict({
        "ticket_id": ticket, "placed_at": placed, "status": status, "bookmaker": book, "selection": "x",
        "odds": 1.9, "stake": 10, "legs": []}, **kw))


def floor(book="Winamax", **kw):
    return reading.known(UID, book, now=NOW, **kw)["floor"]


def _read(book, at, open_=True):
    st = reading._states(UID)
    st[book.lower()] = {"at": at, "open": open_}
    db.set_setting(UID, reading.STATE, __import__("json").dumps(st))


def test_first_time_the_last_month(fresh_db):
    k = reading.known(UID, "Winamax", now=NOW)
    assert k["first"] and k["order"] == "placed" and k["floor"] == "2026-11-21 20:00"


def test_down_to_the_oldest_bet_still_open(fresh_db):
    _read("Winamax", "2026-12-20 22:00")
    assert floor() == "2026-12-19 22:00"
    bet("6KTB7WAW / 2967746184", "2026-12-14 10:00", "pending")
    assert floor() == "2026-12-13 10:00"                        # a list by date of the bet: down to it
    bet(None, "2026-12-10 10:00", "pending")
    assert floor() == "2026-12-09 10:00"                        # a capture without reference too
    bet("6KTB0000 / 2960000000", "2026-01-10 10:00", "pending")
    assert floor() == "2026-12-09 10:00"                        # one forgotten for a year doesn't
    assert floor(days=60) == "2026-10-22 20:00"


def test_base_leaves_out_the_pending_it_can_recognise(fresh_db):
    _read("Winamax", "2026-12-20 10:00")
    bet("6KTB7WAW / 2967746184", "2026-10-20 12:00", "pending")
    k = reading.known(UID, "Winamax", now=NOW)
    assert k["floor"].startswith("2026-10-19") and k["base"].startswith("2026-12-19")
    bet(None, "2026-12-10 12:00", "pending")                      # no reference: only its date
    bet(None, "2026-10-10 12:00", "pending")                      # and not for ever
    assert reading.known(UID, "Winamax", now=NOW)["base"].startswith("2026-12-09")


def test_open_bets_not_seen_more_margin(fresh_db):
    _read("Winamax", "2026-12-20 22:00", open_=False)
    assert floor() == "2026-12-10 22:00"


def test_by_settlement_only_the_overdue_hold_it_back(fresh_db):
    _read("Betfair", "2026-12-20 22:00")
    bet("O/14203801/0000001", "2026-12-01 10:00", "pending", "Betfair", kickoff="2026-12-28 21:00")
    assert floor("Betfair") == "2026-12-19 22:00"
    bet("O/14203801/0000002", "2026-12-12 10:00", "pending", "Betfair", kickoff="2026-12-15 21:00")
    assert floor("Betfair") == "2026-12-14 21:00"


def test_discarded_bets_are_known_and_wait_for_nothing(fresh_db):
    _read("Winamax", "2026-12-20 22:00")
    bid = bet("6KTB7WAW / 2967746184", "2026-12-01 10:00", "pending")
    db.update_bet(UID, bid, state="discarded")
    k = reading.known(UID, "Winamax", now=NOW)
    assert k["floor"] == "2026-12-19 22:00" and k["tickets"][0]["pending"] is False


# ── the endpoint ────────────────────────────────────────────────────────

def test_endpoint(client, monkeypatch):
    from app import web
    auth = {"Authorization": "Bearer " + web.ext_code(UID).split("#", 1)[1]}

    async def extract(images=(), text="", note="", typed=False):
        return [raw(n) for n in range(60) if ps(n) in text], 0
    monkeypatch.setattr(service, "extract", extract)
    post = lambda body, path="history": client.post("/api/ext/" + path, json=body, headers=auth)
    assert client.post("/api/ext/history", json={"book": "PokerStars", "cards": []}).status_code == 401
    r = post({"book": "PokerStars", "cards": [card(1), card(2)]}).json()
    assert [x["state"] for x in r["results"]] == ["new", "new"] and r["results"][0]["ref"] == ps(1)
    assert post({"book": "PokerStars"}, "known").json()["first"] is True       # not whole until it says so
    assert post({"book": "PokerStars", "cards": [], "done": True, "open_seen": True}).json()["results"] == []
    k = post({"book": "PokerStars"}, "known").json()
    assert k["first"] is False and {t["id"] for t in k["tickets"]} == {ps(1), ps(2)}
    assert post({"book": "PokerStars", "cards": [{"ref": "x"}]}).status_code == 400
    assert post({"book": "PokerStars", "cards": [card(1)] * 61}).status_code == 413


def test_a_reading_is_undone_whole(ai):
    """Its batches and its date go together; what was there before stays."""
    ingest(card(1))
    reading.finish(UID, "PokerStars", True)
    was = reading._states(UID)

    def batch(*cards):
        with reading.run(UID, "PokerStars", "r2") as saved:
            ingest(*cards)
        return saved
    assert batch(card(1)) == {}                          # nothing new: nothing to undo
    assert batch(card(2), card(3)) == {"undo": True}
    assert batch(card(4)) == {"undo": True}
    db.set_setting(UID, reading.STATE, json.dumps({"pokerstars": {"at": "2030-01-01 00:00", "open": True}}))
    with pytest.raises(undo.UndoError):
        asyncio.run(reading.undo_run(UID, "PokerStars", "otra"))
    asyncio.run(reading.undo_run(UID, "PokerStars", "r2"))
    assert len(db.bets_where(UID)) == 1
    assert reading._states(UID) == was
    with pytest.raises(undo.UndoError):                  # once
        asyncio.run(reading.undo_run(UID, "PokerStars", "r2"))


# ── the Papelera, and «Comprobar» ───────────────────────────────────────

def test_a_deleted_bet_is_not_read_again(ai):
    first = ingest(card(1), card(2), card(3))
    gone = first["results"][1]["id"]
    service.discard_bets(UID, [gone])
    ai.calls.clear()
    r = ingest(card(1), card(2), card(4))
    assert states(r) == ["dup", "trash", "new"] and r["trashed"] == 1 and r["results"][1]["id"] == gone
    assert all(2 not in ns for ns in ai.calls)                      # nor paid for
    assert len(db.bets_where(UID, "state!='discarded'")) == 3


def test_a_deleted_bet_without_reference_stays_deleted_unless_typed(fresh_db, monkeypatch):
    async def extract(images=(), text="", note="", typed=False):
        return [raw(1, ticket_id=None)], 0
    monkeypatch.setattr(service, "extract", extract)
    a = asyncio.run(service.ingest(UID, text="x"))
    service.discard_bets(UID, a["new"])
    b = asyncio.run(service.ingest(UID, text="x"))
    assert b["new"] == [] and b["trashed"] == 1
    c = asyncio.run(service.ingest(UID, text="x", source=service.TYPED))
    assert len(c["new"]) == 1                                       # you wrote it: you want it


def test_deleting_a_copy_does_not_hide_the_one_that_stays(ai):
    a = ingest(card(1))["results"][0]["id"]
    db.insert_bet(UID, db.new_batch(UID, "web"), {**db.get_bet(UID, a), "state": "draft"})
    service.discard_bets(UID, [a])
    assert states(ingest(card(1))) == ["dup"]


def check(*cards, book="PokerStars"):
    return reading.check(UID, book, [{"placed": None, **c} for c in cards])


def test_check_says_what_is_missing_and_changes_nothing(ai):
    ingest(card(1), card(2), card(3, open_=True))
    service.discard_bets(UID, [db.find_existing(UID, {"ticket_id": ps(2)})["id"]])
    before = db.bets_where(UID)
    ai.calls.clear()
    r = check(card(1), card(2), card(3), card(3, open_=True), card(4))
    assert [x["state"] for x in r] == ["have", "trash", "stale", "have", "absent"]
    assert ai.calls == [] and db.bets_where(UID) == before


def test_check_oddshub_ones_by_their_reference(fresh_db):
    db.add_read_ref(UID, "pokerstars", ps(7), True)
    assert [x["state"] for x in check(card(7), card(8))] == ["have", "absent"]


def test_check_against_bets_kept_without_a_reference(fresh_db):
    def keep(n, **kw):
        b = service.clean_extracted(raw(n, ticket_id=None, **kw), now=NOW)
        b["bookmaker"] = "PokerStars"
        return db.insert_bet(UID, db.new_batch(UID, "web"), b)
    bid = keep(1)
    c = lambda n: {**card(n), "placed": "2026-12-20 11:00", "text": card(n)["text"] + "\nMás de 2,5 @ 1,80"}
    r = check(c(1), {**c(1), "ref": ps(9)}, c(2))
    assert [x["state"] for x in r] == ["maybe", "absent", "absent"]          # one bet explains one card
    assert r[0]["id"] == bid and "Local 1" in r[0]["like"]
    now = {**c(1), "placed": "2026-12-20 12:02"}                             # placed at the same time: it is that one
    assert [(x["state"], x["id"]) for x in check(now, {**now, "ref": ps(9)})] == [("have", bid), ("absent", None)]
    far = {**c(1), "placed": "2026-12-10 12:00"}
    assert check(far)[0]["state"] == "absent"
    assert check({**c(1), "text": c(1)["text"].replace("1,80", "2,10")})[0]["state"] == "absent"


def test_check_numbers():
    assert reading._numbers("1.234,56 € @ 1,80 y 2.5") >= {1234.56, 1.8, 2.5}
    assert {1234.0, 1.234} <= reading._numbers("1.234 €")


def test_check_endpoint(client):
    from app import web
    auth = {"Authorization": "Bearer " + web.ext_code(UID).split("#", 1)[1]}
    url = "/api/ext/check"
    assert client.post(url, json={"book": "PokerStars", "cards": []}).status_code == 401
    r = client.post(url, json={"book": "PokerStars", "cards": [card(1)]}, headers=auth)
    assert r.json()["results"] == [{"state": "absent", "id": None}]
    assert client.post(url, json={"book": "PokerStars", "cards": ["x"]}, headers=auth).status_code == 400
    assert client.post(url, json={"book": "", "cards": []}, headers=auth).status_code == 400
    assert client.post(url, json={"book": "PokerStars", "cards": [{}] * 5001}, headers=auth).status_code == 413


def test_odd_endpoint(client):
    from app import web
    auth = {"Authorization": "Bearer " + web.ext_code(UID).split("#", 1)[1]}
    url = "/api/ext/odd"
    card = ("Sencilla\n @ \n3.30\nPerdida\n20 dic 2026 • 15:45\nID del cupón: 10000000005\nTotal de goles: Más de 5.5\n"
            "Academia del Balompie Boliviano - CD Mineros Potosi\nApuesta: \n9.00€")
    assert client.post(url, json={"book": "Paf", "cards": []}).status_code == 401
    r = client.post(url, json={"book": "Speedybet", "cards": [card, "x"]}, headers=auth).json()
    assert r["ruled"] and r["results"][0] is None and r["results"][1]["kind"] == "formato nuevo"
    assert client.post(url, json={"book": "Codere", "cards": ["x"]}, headers=auth).json() == {"ruled": False, "results": [{"kind": "sin reglas", "detail": ""}]}
    for bad, code in (({"book": "Paf", "cards": [{}]}, 400), ({"book": "", "cards": []}, 400), ({"book": "Paf", "cards": ["x"] * 5001}, 413)):
        assert client.post(url, json=bad, headers=auth).status_code == code


def test_a_combined_bet_read_shut_gets_its_selections_when_read_again(ai):
    legs = [{"event": "A vs B", "selection": "A", "odds": 1.5}, {"event": "C vs D", "selection": "Más de 2,5", "odds": 1.2}]
    shut = dict(event="Combinada", home=None, away=None, market_type="OTHER", team_side="other", line=None, is_parlay=True, market_raw=None)
    ai.answer = lambda n: raw(n, **shut, selection="Combinada (2)", legs=[])
    ingest(card(1))
    bid = db.bets_where(UID)[0]["id"]
    db.update_bet(UID, bid, state="saved", placed_at="2026-10-02 12:00")
    # not asked to read again: it is known, as ever; asked: it is looked for, as far as it is
    k = reading.known(UID, "PokerStars", now=NOW)
    assert [t["id"] for t in k["tickets"]] == [ps(1)] and k["floor"] > "2026-11"
    k = reading.known(UID, "PokerStars", days=30, now=NOW)
    assert k["tickets"] == [] and k["floor"] == "2026-10-01 12:00"
    ai.answer = lambda n: raw(n, **dict(shut, event="Combinada: A/B, C/D"), selection="Combinada (2)", legs=legs)
    r = ingest(card(1))
    assert states(r) == ["dup"]
    b, = db.bets_where(UID)
    assert (b["id"], b["selection"], len(b["legs"]), b["event"]) == (bid, "A + Más de 2,5", 2, "Combinada: A/B, C/D")
    assert b["stake"] == 10 and b["status"] == "lost" and b["state"] == "saved"
    assert [t["id"] for t in reading.known(UID, "PokerStars", days=30, now=NOW)["tickets"]] == [ps(1)]


@pytest.mark.parametrize("sel,shut", [("Combinada (3)", True), ("Combinada", True), ("Crea tu apuesta (2 selecciones)", True), ("Local vs Visitante (2 selecciones)", True), ("Séptuple de 7 selecciones", True),
                                      ("10 selecciones combinadas", True), ("Combinada (3): A, B, C", False),
                                      ("A + B", False), ("2", False), ("Más de 2.5", False), ("", False), (None, False)])
def test_what_a_shut_combined_bet_looks_like(sel, shut):
    assert service.is_folded({"selection": sel, "legs": []}) is shut


def test_a_void_bet_printed_at_odds_one(fresh_db):
    """Luckia prints a cancelled bet at 1,00: it is still the one OddsHub's export has at 2.04."""
    from tests.test_rules_casas import LK
    text = LK[5].replace("Bm Granollers - Hc Dresden", "Vfl Bad Schwartau - Hc Elbflorenz Dresden")
    kept = dict(raw(1), ticket_id=None, event="VfL Lubeck Schwartau vs HC Elbflorenz 2006", home="VfL Lubeck Schwartau", away="HC Elbflorenz 2006",
                sport="Handball", market_raw="Draw No Bet", market_type="DNB", selection="HC Elbflorenz 2006 (empate no válido)", team_side="away",
                line=None, odds=2.04, status="void", payout=10, placed_at="2026-11-14 13:11")
    c = {"ref": "1500000000006", "text": text, "placed": "2026-11-14 13:11", "open": False}
    for state in ("saved", db.OUTSIDE):
        db.wipe_all(UID)
        b = service.clean_extracted(kept, now=NOW)
        b["bookmaker"] = "Luckia ES"
        bid = db.insert_bet(UID, db.new_batch(UID, "oddshub"), b)
        db.update_bet(UID, bid, state=state)
        assert [(x["state"], x["id"]) for x in check(c, book="Luckia")] == [("have", bid)]
        r = ingest(dict(c), book="Luckia")
        assert states(r) == ["dup"] and len(db.bets_where(UID)) == 1
        assert db.bets_where(UID)[0]["odds"] == 2.04
    db.update_bet(UID, bid, status="won")                                    # settled otherwise: not it
    assert check({**c, "ref": "1500000000007"}, book="Luckia")[0]["state"] == "absent"


@pytest.mark.parametrize("card_, kept, got", [
    (("GANADA", "Al Waab - Al Duhail", "2", "2,00", "Hándicap 1.5", "Qsl Cup", "10,00", "20,00"),
     dict(event="AL Waab vs Al Duhail SC", home="AL Waab", away="Al Duhail SC", sport="Football", market_raw="Spread", market_type="ASIAN_HANDICAP",
          selection="Al Duhail SC -1.5", team_side="away", line=-1.5, odds=2.0, status="won", payout=2.5),
     dict(event="Al Waab vs Al Duhail", home="Al Waab", away="Al Duhail", sport="Football", market_raw="Hándicap 1.5", market_type="ASIAN_HANDICAP",
          selection="Al Duhail +1.5", team_side="away", line=1.5, odds=2.0, status="won", payout=20)),
    (("CANCELADA", "Vfl Bad Schwartau - Hc Elbflorenz Dresden", "2", "1,00", "Ganador sin empate", "Alemania 2. Bundesliga", "10,00", "10,00"),
     dict(event="VfL Lubeck Schwartau vs HC Elbflorenz 2006", home="VfL Lubeck Schwartau", away="HC Elbflorenz 2006", sport="Handball", market_raw="Draw No Bet",
          market_type="DNB", selection="HC Elbflorenz 2006 (empate no válido)", team_side="away", line=None, odds=2.04, status="void", payout=1.25),
     dict(event="Vfl Bad Schwartau vs Hc Elbflorenz Dresden", home="Vfl Bad Schwartau", away="Hc Elbflorenz Dresden", sport="Handball", market_raw="Ganador sin empate",
          market_type="DNB", selection="Hc Elbflorenz Dresden", team_side="away", line=None, odds=1.0, status="void", payout=10)),
])
def test_luckia_read_by_the_ai_is_still_oddshubs(ai, card_, kept, got):
    """Their league doesn't say the sport, so the AI reads them; OddsHub counts in units."""
    from tests.test_rules_casas import lk
    b = service.clean_extracted(dict(raw(1), ticket_id=None, placed_at="2026-11-14 13:11", stake=1.25, **kept), now=NOW)
    b["bookmaker"] = "Luckia ES"
    bid = db.insert_bet(UID, db.new_batch(UID, "oddshub"), b)
    db.update_bet(UID, bid, state=db.OUTSIDE)
    async def read(images=(), text="", note="", typed=False):
        return [dict(raw(1), ticket_id="1500000000008", placed_at="2026-11-14 13:11", **got)], 0
    service.extract = read                              # (put back by the `ai` fixture)
    r = ingest({"ref": "1500000000008", "text": lk(8, *card_), "open": False}, book="Luckia")
    if kept["status"] == "won":
        assert states(r) == ["dup"] and len(db.bets_where(UID)) == 1
    else:                                               # both names differ: asked in «Dudas»
        new = db.get_bet(UID, r["results"][0]["id"])
        assert not new["odds"] and db.find_unit_twin(UID, new, db.OUTSIDE, names=False)["id"] == bid
