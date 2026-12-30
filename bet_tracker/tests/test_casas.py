"""Each casa's page: profit by day / week / month / total, money in and out, real profit."""
import datetime

from app import casas, db, stats
from tests.test_web import client, UID, H  # noqa: F401  (fixture)
from tests.test_books_fresh import _bet, _oh_bet

NOW = datetime.datetime(2026, 12, 18, 12, 0)     # a Friday


def _won(book, placed, stake=10, odds=2.0, status="won", event="A vs B"):
    i = _bet(book, placed, status=status, event=event)
    db.update_bet(UID, i, stake=stake, odds=odds, tipster_id=db.add_tipster(UID, "Betinum"))
    return i


def test_casa_page(client, monkeypatch):
    monkeypatch.setattr(casas, "now_local", lambda: NOW)
    monkeypatch.setattr(stats, "oddshub_steps", lambda uid: [("2026-01-01 00:00", 8.0)])
    db.add_tipster(UID, "OddsHub")
    _won("PAF ES", "2026-12-18 10:00")                       # today: +10
    _won("PAF", "2026-12-15 10:00", status="lost")           # Monday: -10
    _won("paf", "2026-12-02 10:00")                          # this month: +10
    _won("PAF", "2026-11-20 10:00")                          # November: +10
    _won("PAF", "2026-12-18 11:00", status="pending")        # 10 in play
    _won("Retabet", "2026-12-18 10:00", status="lost")       # another casa
    _oh_bet("Stockport vs Lough", "2026-12-17 16:18")         # OddsHub, at Betfair: 2u lost = -16 €
    r = client.get("/api/casas").json()
    by = {c["name"]: c for c in r["casas"]}
    assert set(by) == {"PAF", "Retabet", "Betfair"}
    assert by["Betfair"]["total"]["profit"] == -16.0          # OddsHub's bets in euros
    paf = client.get("/api/casa?name=PAF%20ES").json()
    assert paf["name"] == "PAF"
    assert paf["today"]["profit"] == 10 and paf["week"]["profit"] == 0 and paf["month"]["profit"] == 10
    assert paf["total"]["profit"] == 20 and paf["total"]["n"] == 4
    assert paf["pending"] == 1 and paf["at_risk"] == 10
    assert [m["month"] for m in paf["months"]] == ["2026-11", "2026-12"]
    assert paf["recent"][0]["status"] == "pending" and paf["recent"][0]["tipster"] == "Betinum"
    assert paf["money"]["real"] is None                       # no money moves yet
    bf = client.get("/api/casa?name=Betfair").json()
    assert bf["recent"][0]["tipster"] == "OddsHub" and bf["recent"][0]["profit"] == -16.0

    # money: typed by hand, then pasted (read by the AI)
    r = client.post("/api/casa/moves", json={"name": "PAF", "kind": "deposit", "amount": "100", "date": "01/11/2026"},
                    headers=H).json()
    assert r["added"] == 1
    async def fake(text):
        return [{"kind": "deposit", "amount": 50, "date": "2026-12-01 09:00", "ref": "D1", "method": "Visa 4111111111111111", "pending": False},
                {"kind": "withdrawal", "amount": 80, "date": "2026-12-10 09:00", "ref": "W1", "method": "", "pending": True},
                {"kind": "deposit", "amount": 100, "date": "2026-11-01", "ref": "", "method": "", "pending": False}]  # typed already
    monkeypatch.setattr(casas, "read_moves", fake)
    r = client.post("/api/casa/moves", json={"name": "PAF ES", "text": "historial..."}, headers=H).json()
    assert (r["added"], r["repeated"]) == (2, 1)
    m = r["casa"]["money"]
    assert (m["deposits"], m["withdrawals"], m["net"], m["pending_out"]) == (150, 80, -70, 80)
    assert all("4111" not in (x["method"] or "") for x in r["casa"]["moves"])   # never a card number
    # pasted again later: nothing new, the withdrawal is paid out now
    async def fake2(text):
        return [{"kind": "withdrawal", "amount": 80, "date": "2026-12-10 09:00", "ref": "W1", "method": "", "pending": False}]
    monkeypatch.setattr(casas, "read_moves", fake2)
    r = client.post("/api/casa/moves", json={"name": "PAF", "text": "x"}, headers=H).json()
    assert r["added"] == 0 and r["casa"]["money"]["pending_out"] == 0
    # the balance makes the real profit: 80 out + 90 there + 10 in play - 150 in = +30 (bets say +20)
    r = client.post("/api/casa/balance", json={"name": "PAF", "amount": "90"}, headers=H).json()
    assert r["casa"]["money"]["real"] == 30 and r["casa"]["money"]["gap"] == 10
    by_month = {x["month"]: x for x in r["casa"]["months"]}
    assert by_month["2026-11"]["deposits"] == 100 and by_month["2026-12"]["withdrawals"] == 80
    # a move can be deleted, and the delete undone
    mid = r["casa"]["moves"][0]["id"]
    resp = client.delete("/api/casa/moves/%d?name=PAF" % mid, headers=H)
    assert len(resp.json()["casa"]["moves"]) == 2 and resp.headers.get("X-Undo-Id")
    client.post("/api/undo", json={"id": int(resp.headers["X-Undo-Id"])}, headers=H)
    assert len(casas.moves(UID, "PAF")) == 3
    assert client.post("/api/casa/moves", json={"name": "PAF", "kind": "deposit", "amount": "x", "date": "hoy"},
                       headers=H).status_code == 400
    assert client.get("/api/casa?name=").status_code == 404


def test_when():
    assert casas._when("03/12/2026 21:05") == "2026-12-03 21:05"
    assert casas._when("2026-12-03T09:00:00") == "2026-12-03 09:00"
    assert casas._when("3.12.26") == "2026-12-03"
    assert casas._when("31/02/x") is None and casas._when("") is None
