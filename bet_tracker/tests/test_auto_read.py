"""«📥 Leer apuestas»: the web asks, the extension reads every casa's new bets,
stopping at the tickets the tracker has, and tells how it went."""
from types import SimpleNamespace as NS

from app import books_fresh, db, web
from tests.test_web import client, UID, H  # noqa: F401  (fixture)


def _client(c):
    c.app.state.tg = NS(bot=None)
    return c, {"Authorization": "Bearer " + web.ext_code(UID).split("#", 1)[1]}


def _bet(batch, book, ticket, status="won"):
    return db.insert_bet(UID, batch, {"bookmaker": book, "ticket_id": ticket, "status": status,
                                      "placed_at": "2026-12-01 10:00", "selection": "x", "odds": 1.9, "stake": 10, "legs": []})


def test_known_tickets_of_one_casa(client, monkeypatch):
    c, auth = _client(client)
    batch = db.new_batch(UID, "web")
    _bet(batch, "Betfair", "O/14203801/0000121")
    _bet(batch, "Betfair Sportsbook", "O/14203801/0000122", status="pending")
    _bet(batch, "Winamax", "6KUBLCMI / 2969427285")
    _bet(batch, "Betfair", None)
    assert c.post("/api/ext/known", json={"book": "Betfair"}).status_code == 401
    r = c.post("/api/ext/known", json={"book": "Betfair"}, headers=auth).json()
    assert r["book"] == "Betfair"
    assert [{k: t[k] for k in ("id", "pending")} for t in r["tickets"]] == [{"id": "O/14203801/0000122", "pending": True}, {"id": "O/14203801/0000121", "pending": False}]
    assert c.post("/api/ext/known", json={}, headers=auth).status_code == 400


def test_nothing_new_marks_the_casa_read_only_when_whole(client, monkeypatch):
    c, auth = _client(client)
    r = c.post("/api/ext/history", json={"book": "Winamax", "text": "", "whole": False}, headers=auth)
    assert r.status_code == 200 and r.json()["new"] == 0
    assert "winamax" not in (db.setting(UID, books_fresh.COPIED) or "")
    c.post("/api/ext/history", json={"book": "Winamax", "text": "  ", "whole": True}, headers=auth)
    assert "winamax" in db.setting(UID, books_fresh.COPIED)


def test_history_is_ingested_with_its_casa(client, monkeypatch):
    c, auth = _client(client)
    seen = {}

    async def ingest(uid, images=(), text="", source="telegram", note=""):
        seen.update(uid=uid, text=text, source=source)
        return {"new": [1, 2], "updated": [3], "dups": 4, "failed": 0, "ask_hcap": {}}
    monkeypatch.setattr(web.service, "ingest", ingest)
    r = c.post("/api/ext/history", json={"book": "Betfair", "text": "Apuesta 1"}, headers=auth).json()
    assert r == {"new": 2, "updated": 1, "dups": 4, "trashed": 0, "failed": 0, "ask_hcap": []}
    assert seen["text"].startswith("BETTRACKER_CASA: Betfair\n\n") and seen["source"] == "web"
    c.post("/api/ext/history", json={"book": "Betfair", "text": "BETTRACKER_CASA: Betfair\n\nApuesta 2"}, headers=auth)
    assert seen["text"].count("BETTRACKER_CASA") == 1


def test_web_asks_and_the_extension_takes_it_once(client, monkeypatch):
    c, auth = _client(client)
    assert c.get("/api/read/status").json() == {"state": "none"}
    assert c.post("/api/read/request", headers=H).json()["state"] == "requested"
    assert c.post("/api/ext/inbox", headers=auth, json={"for": "alerts"}).json()["read"] is False   # Apostar leaves it for Tracker
    assert c.post("/api/ext/inbox", headers=auth, json={"for": "read"}).json() == {"alerts": [], "read": True}
    assert c.post("/api/ext/inbox", headers=auth).json()["read"] is False
    assert c.get("/api/read/status").json()["state"] == "taken"
    c.post("/api/ext/read-report", json={"running": False, "casas": [
        {"book": "Betfair", "state": "ok", "text": "✅ 2 nuevas"}, {"book": "Luckia", "state": "rara", "text": "x" * 900}]}, headers=auth)
    st = c.get("/api/read/status").json()
    assert st["state"] == "done"
    assert st["casas"][0] == {"book": "Betfair", "state": "ok", "text": "✅ 2 nuevas"}
    assert st["casas"][1]["state"] == "wait" and len(st["casas"][1]["text"]) == 500


def test_an_old_request_is_forgotten(client, monkeypatch):
    c, auth = _client(client)
    db.set_setting(UID, web.READ_REQ, "1000")
    assert c.post("/api/ext/inbox", headers=auth).json()["read"] is False
