import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db, service, undo, web
from app.betlogic import clean_extracted
from tests.test_flow import fake_extract, raw_bet

UID = 7


def read(monkeypatch, *bets):
    monkeypatch.setattr(service, "extract", fake_extract(list(bets)))
    return asyncio.run(service.ingest(UID, text="x"))


def test_a_read_is_one_action_and_can_be_undone_and_redone(fresh_db, monkeypatch):
    res = read(monkeypatch, raw_bet(), raw_bet(home="Betis", away="Sevilla", event="Betis vs Sevilla"))
    assert len(res["new"]) == 2
    act = undo.last_open(UID)
    assert act["summary"] == "2 apuestas leídas"
    u = undo.undo(UID, act["id"])
    assert db.bets_where(UID) == []
    assert u.summary == "Deshecho: 2 apuestas leídas"
    assert undo.recent(UID)[1]["undone_at"]                 # the read is marked undone
    r = undo.undo(UID, u.id)                                # redo
    assert r.summary == "Rehecho: 2 apuestas leídas"
    assert [b["id"] for b in db.bets_where(UID)] == res["new"]
    assert not undo.get(UID, act["id"])["undone_at"]         # the read is on again
    with pytest.raises(undo.UndoError):
        undo.undo(UID, u.id)                                 # already undone


def test_undo_a_save_and_keep_what_changed_later(fresh_db, monkeypatch):
    res = read(monkeypatch, raw_bet())
    bid = res["new"][0]
    tid = db.add_tipster(UID, "Betinum")
    with undo.recording(UID) as save:
        db.save_batch(UID, res["batch_id"], tid)
    assert save.summary == "1 guardada como Betinum"
    with undo.recording(UID):
        db.settle(UID, bid, "won", 21.0)                      # later: the result comes
    undo.undo(UID, save.id)
    b = db.get_bet(UID, bid)
    assert b["state"] == "draft" and b["tipster_id"] is None
    assert b["status"] == "won"                              # the later change stays


def test_undo_wiping_everything(fresh_db, monkeypatch):
    res = read(monkeypatch, raw_bet())
    tid = db.add_tipster(UID, "Pepe")
    db.save_batch(UID, res["batch_id"], tid)
    with undo.recording(UID) as wipe:
        db.wipe_all(UID)
    assert db.bets_where(UID) == [] and "Pepe" not in {t["name"] for t in db.tipsters(UID)}
    assert "1 apuesta borrada" in wipe.summary
    undo.undo(UID, wipe.id)
    assert [b["tipster_id"] for b in db.bets_where(UID)] == [tid]
    assert "Pepe" in {t["name"] for t in db.tipsters(UID)}


def test_nothing_changed_records_nothing(fresh_db):
    with undo.recording(UID) as act:
        db.tipsters(UID)
    assert act.id is None and undo.recent(UID) == []


def test_web_changes_say_how_to_undo_them(fresh_db, monkeypatch):
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    res = read(monkeypatch, raw_bet())
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    c.get(web.login_link(UID).replace("https://example.up.railway.app", ""), follow_redirects=False)
    H = {"X-BT": "1"}
    r = c.post("/api/bets/discard", json={"ids": res["new"]}, headers=H)
    assert r.status_code == 200 and r.headers["X-Undo-Id"]
    assert db.get_bet(UID, res["new"][0])["state"] == "discarded"
    listed = c.get("/api/undo").json()["actions"]
    assert listed[0]["summary"] == "1 eliminada" and not listed[0]["undone"]
    r = c.post("/api/undo", json={"id": int(r.headers["X-Undo-Id"])}, headers=H)
    assert r.status_code == 200 and r.json()["summary"].startswith("Deshecho")
    assert db.get_bet(UID, res["new"][0])["state"] == "draft"


def test_bot_buttons_are_recorded_and_undone_from_the_list(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    from app import bot
    res = read(monkeypatch, raw_bet())
    tid = db.add_tipster(UID, "Gamester")
    edits = []

    async def edit(text, **kw):
        edits.append(text)

    async def press(data):
        q = NS(data=data, from_user=NS(id=UID), message=NS(chat_id=1, reply_markup=None),
               edit_message_text=edit, edit_message_reply_markup=edit, answer=lambda *a, **k: asyncio.sleep(0))

        class B:
            async def send_message(self, chat_id, text, **kw):
                edits.append(text)
        await bot.tracked(bot.on_callback)(NS(callback_query=q, effective_user=NS(id=UID)),
                                           NS(bot=B(), user_data={}))
    asyncio.run(press("bt:%d:%d" % (res["batch_id"], tid)))
    assert db.get_bet(UID, res["new"][0])["state"] == "saved"
    act = undo.last_open(UID)
    assert act["summary"] == "1 guardada como Gamester"
    assert "1 guardada como Gamester" in bot.undo_view(UID)["text"]
    asyncio.run(press("ud:%d" % act["id"]))
    assert db.get_bet(UID, res["new"][0])["state"] == "draft"
    assert edits[-1].startswith("Deshecho: 1 guardada como Gamester")
    # the undo is one action (not also recorded again as the button's own change)
    assert [a["summary"] for a in undo.recent(UID)][:2] == ["Deshecho: 1 guardada como Gamester",
                                                            "1 guardada como Gamester"]


def test_saved_bets_say_why_they_are_their_tipsters(fresh_db, monkeypatch):
    from app import picks
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    ba = db.add_tipster(UID, "BetAlert")
    gm = db.add_tipster(UID, "Gamester")
    pid = picks.store(UID, [{"home": "Real Madrid", "away": "Getafe", "market": "Hándicap Real Madrid -1",
                       "line": -1, "odds": 2.30, "sport": "Football"}], ba, "BetAlert Hard",
                "2026-10-30 20:00", "x")[0]
    res = read(monkeypatch, raw_bet(), raw_bet(home="Betis", away="Sevilla", event="Betis vs Sevilla",
                                               ticket_id="T2"))
    a, b = res["new"]
    db.save_batch(UID, res["batch_id"], ba, only_bet=a)
    db.save_batch(UID, res["batch_id"], gm, only_bet=b)
    db.update_bet(UID, a, pick_id=pid)                      # recognised by that pick when saved
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    c.get(web.login_link(UID).replace("https://example.up.railway.app", ""), follow_redirects=False)
    why = {x["id"]: x["why"] for x in c.get("/api/bets").json()["bets"]}
    assert why[a]["kind"] == "pick" and "Real Madrid" in why[a]["what"]
    assert why[a]["worse_odds"] == 2.30                    # took 2.10, the pick said 2.30
    assert why[b] == {"kind": "manual"}


def test_the_log_says_what_changed_exactly(fresh_db):
    """Each action, line by line: the bet (selection, match, odds, casa) and each
    field it changed, old → new."""
    import json
    from app import undo
    tid = db.add_tipster(UID, "Betinum")
    b = clean_extracted(raw_bet(selection="Hull City Menos de 2.5 tarjetas", event="Man City vs Hull City", odds=2.4))
    b["bookmaker"] = "Paf"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    with undo.recording(UID, "web") as act:
        db.update_bet(UID, bid, bookmaker="Speedybet", tipster_id=tid, state="saved")
    lines = undo.details(json.loads(undo.get(UID, act.id)["data"]))
    assert len(lines) == 1
    line = lines[0]
    assert "Hull City Menos de 2.5 tarjetas" in line and "(Man City vs Hull City)" in line and "@ 2,4" in line
    assert "casa: Paf → Speedybet" in line and "tipster: — → Betinum" in line and "estado: por guardar → guardada" in line
