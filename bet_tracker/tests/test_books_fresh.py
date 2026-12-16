"""How far each casa has been read: the date of its last bet."""
from app import books_fresh, db, web
from tests.test_web import client, UID, H  # noqa: F401  (fixture)


def _bet(book, placed, status="won", kickoff=None, state="saved", source="text", event="A vs B"):
    batch = db.new_batch(UID, source)
    i = db.insert_bet(UID, batch, {"placed_at": placed, "kickoff": kickoff, "bookmaker": book, "status": status,
                                   "event": event, "odds": 1.9, "stake": 10, "legs": []})
    db.update_bet(UID, i, state=state)
    return i


def _by_book():
    return {b["book"]: b for b in books_fresh.freshness(UID)}


def test_last_bet_of_each_casa(fresh_db, monkeypatch):
    monkeypatch.setattr(books_fresh, "now_local", lambda: __import__("datetime").datetime(2026, 12, 16, 12, 0))
    _bet("Retabet", "2026-12-10 20:00")
    _bet("Retabet", "2026-12-14 21:30", status="pending", event="Late vs Match")
    _bet("Retabet", "2026-12-12 18:00", state="draft")
    _bet("PokerStars ES", "2026-12-15 10:00")
    _bet("PokerStars", "2026-12-16 09:00", source="typed")          # typed in the chat: not read from the casa
    _bet("Betfair Sportsbook", "2026-12-15 22:00", kickoff="2026-12-16 01:00", status="pending")
    _bet("Betfair", "2026-12-13 23:00", kickoff="2026-12-14 20:00", event="Settled vs Late")
    _bet("Betfair", "2026-12-14 12:00", kickoff="2026-12-14 15:00")
    _bet("Winamax", "2026-12-01 10:00", state="discarded")
    b = _by_book()
    assert set(b) == {"Retabet", "PokerStars", "Betfair"}
    assert b["Retabet"]["mode"] == "placed" and b["Retabet"]["last"] == "2026-12-14 21:30"   # pending ones too
    assert b["Retabet"]["pending"] == 1 and b["Retabet"]["oldest_pending"] == "2026-12-14 21:30"
    assert b["PokerStars"]["last"] == "2026-12-15 10:00" and b["PokerStars"]["days"] == 1
    # Betfair lists its history by settlement: its last settled bet, by when its match was played
    assert b["Betfair"]["mode"] == "settled" and b["Betfair"]["last"] == "2026-12-14 20:00"
    assert b["Betfair"]["event"] == "Settled vs Late" and b["Betfair"]["pending"] == 1
    assert [x["book"] for x in books_fresh.freshness(UID)] == ["Betfair", "Retabet", "PokerStars"]   # most behind first
    # switched: Retabet by settlement
    assert books_fresh.set_order(UID, "Retabet", "settled") == "settled"
    assert _by_book()["Retabet"]["last"] == "2026-12-12 18:00"
    books_fresh.set_order(UID, "retabet", "placed")                    # back to its default: nothing kept
    assert books_fresh.orders(UID) == {}
    assert books_fresh.set_order(UID, "Retabet", "whatever") is None


def test_web(client):
    _bet("Luckia", "2026-12-15 10:00")
    r = client.get("/api/books/fresh").json()
    assert r["books"][0]["book"] == "Luckia" and r["books"][0]["mode"] == "placed"
    r = client.post("/api/books/order", json={"book": "Luckia", "mode": "settled"}, headers=H).json()
    assert r["books"][0]["mode"] == "settled"
    assert client.post("/api/books/order", json={"book": "", "mode": "settled"}, headers=H).status_code == 400
