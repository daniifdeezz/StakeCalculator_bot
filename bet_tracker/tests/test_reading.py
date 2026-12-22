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
