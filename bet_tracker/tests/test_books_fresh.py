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


def _oh_bet(event, placed, status="lost"):
    import json
    i = _bet("Betfair ES", placed, status=status, event=event)
    db.update_bet(UID, i, state=db.OUTSIDE, selection="Stockport County (W)",
                  oh=json.dumps({"date": placed, "odds": 2.6, "stake": 2.0, "status": status, "profit": -2.0}))
    return i


def test_search_finds_oddshub_bets(client):
    """An OddsHub bet is not listed (kept in OddsHub): searching for it said nothing at all."""
    _oh_bet("Stockport County Lfc vs Loughborough Lightning Women", "2026-12-12 16:18")
    _bet("Betfair", "2026-12-12 10:00", event="Stockport County vs Other")
    r = client.get("/api/bets?q=stock").json()
    assert len(r["bets"]) == 1 and len(r["oddshub"]) == 1
    x = r["oddshub"][0]
    assert x["event"].startswith("Stockport") and x["odds"] == 2.6 and x["units"] == 2.0 and x["status"] == "lost"
    assert x["profit_u"] == -2.0 and x["stake"] is None                         # no unit value pasted: units only
    assert len(client.get("/api/bets").json()["oddshub"]) == 1                  # also without a search
    assert client.get("/api/bets?q=stock&sec=p").json()["oddshub"] == []        # pending only: it is settled
    assert client.get("/api/bets?q=stock&month=2026-11").json()["oddshub"] == []


def test_dups_say_oddshub():
    from app import bot
    assert bot.dups_note(2) == "2 ya estaban registradas."
    assert bot.dups_note(1, 1) == ("1 ya estaba registrada. Está en OddsHub: no sale en la lista porque se lleva en "
                                   "OddsHub, y cuenta en Estadísticas como OddsHub. En la web, búscala en Apuestas.")
    assert bot.dups_note(3, 2).startswith("3 ya estaban registradas. 2 están en OddsHub: no salen")


def test_oddshub_bets_in_euros(client, monkeypatch):
    from app import stats
    monkeypatch.setattr(stats, "oddshub_steps", lambda uid: [("2026-01-01", 6.0)])
    _oh_bet("Stockport County Lfc vs Loughborough Lightning Women", "2026-12-12 16:18")
    r = client.get("/api/bets").json()
    assert r["oh_unit"] and r["oddshub"][0]["stake"] == 12.0 and r["oddshub"][0]["profit"] == -12.0
    other = db.add_tipster(UID, "Gamester")
    assert client.get("/api/bets?tipster=%d" % other).json()["oddshub"] == []   # another tipster: none of OddsHub's


def test_casa_filter_groups_spellings(client):
    """The casa filter showed «Versus» and missed the bet saved as «Versus ES»."""
    _bet("Versus ES", "2026-12-16 11:34", event="Life FC SihanoukVille vs Kirivong Soksen Chey")
    _bet("versus", "2026-12-15 11:34", event="Life FC vs Other")
    _bet("Winamax", "2026-12-06 11:51", event="FC Svay Rieng vs Life FC")
    _oh_bet("Life FC vs Third", "2026-12-10 10:00")
    r = client.get("/api/bets?q=life").json()
    assert sorted(b["casa"] for b in r["bets"]) == ["Versus", "Versus", "Winamax"]
    assert r["oddshub"][0]["casa"] == "Betfair"


def test_closed_casa_hidden_unless_pending(fresh_db):
    # LeoVegas closed the account: no reminder to read it...
    _bet("LeoVegas ES", "2026-12-10 20:00")
    assert "LeoVegas" not in _by_book()
    # ...unless a bet there is still waiting for its result
    _bet("LeoVegas", "2026-12-11 20:00", status="pending")
    assert _by_book()["LeoVegas"]["pending"] == 1


def test_last_copy_of_each_casa(fresh_db, monkeypatch):
    """When each casa's history was copied last; OddsHub's CSV rows don't count."""
    import datetime
    monkeypatch.setattr(books_fresh, "now_local", lambda: datetime.datetime(2026, 12, 16, 12, 0))
    _bet("Retabet", "2026-12-10 20:00")
    _bet("Winamax", "2026-12-15 20:00", source="oddshub")              # OddsHub's CSV: not read from the casa
    b = _by_book()
    assert set(b) == {"Retabet"}
    assert b["Retabet"]["copied"]                                       # before: the upload that saved it
    monkeypatch.setattr("app.config.now_local", lambda: datetime.datetime(2026, 12, 16, 11, 30))
    books_fresh.copied(UID, ["Retabet ES", "PokerStars", None])
    b = _by_book()
    assert b["Retabet"]["copied"] == "2026-12-16 11:30" and b["Retabet"]["copied_days"] == 0


def test_copied_by_hand(client):
    """«Al día» (nothing new) or another date: kept as the casa's last copy."""
    _bet("Luckia", "2026-12-15 10:00")
    r = client.post("/api/books/copied", json={"book": "Luckia"}, headers=H).json()
    assert r["books"][0]["copied"] and r["books"][0]["copied_days"] == 0
    r = client.post("/api/books/copied", json={"book": "Luckia", "at": "2026-12-01T09:30"}, headers=H).json()
    assert r["books"][0]["copied"] == "2026-12-01 09:30"
    assert client.post("/api/books/copied", json={"book": "Luckia", "at": "ayer"}, headers=H).status_code == 400
    assert client.post("/api/books/copied", json={"book": ""}, headers=H).status_code == 400


def test_oddshub_bet_casa_by_hand(client):
    """OddsHub read a Speedybet bet as Paf's: its casa can be changed from the web."""
    i = _oh_bet("Foo vs Bar", "2026-12-12 16:18")
    assert client.patch("/api/bets/%d" % i, json={"bookmaker": "Speedybet"}, headers=H).status_code == 200
    x = client.get("/api/bets?q=foo").json()["oddshub"][0]
    assert x["book"] == "Speedybet" and x["casa"] == "Speedybet"
