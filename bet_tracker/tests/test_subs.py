"""Tipster subscriptions: charges so far, and the net against their bets."""
import datetime

import pytest

from app import db, stats, subs
from tests.test_web import client, UID, H  # noqa: F401  (fixture)
from tests.test_books_fresh import _bet, _oh_bet

D = datetime.date


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    monkeypatch.setattr(subs, "now_local", lambda: datetime.datetime(2026, 12, 25, 12, 0))


def _s(every="month", started="2026-11-01", ended=None):
    return {"every": every, "started": started, "ended": ended}


def test_charges():
    today = D(2026, 12, 25)
    assert subs.charges(_s(), today) == (2, D(2027, 1, 1))
    assert subs.charges(_s(started="2026-12-25"), today) == (1, D(2027, 1, 25))       # today's counts
    assert subs.charges(_s(started="2027-01-10"), today) == (0, D(2027, 1, 10))       # not started
    assert subs.charges(_s("week", "2026-12-01"), today) == (4, D(2026, 12, 29))
    assert subs.charges(_s("quarter", "2026-06-30"), today) == (2, D(2026, 12, 30))
    assert subs.charges(_s("half", "2026-01-15"), today) == (2, D(2027, 1, 15))
    assert subs.charges(_s("year", "2024-02-29"), today) == (3, D(2027, 2, 28))
    assert subs.charges(_s("once"), today) == (1, None)
    # the 31st: the month's last day where there is none, and the 31st again after
    assert [subs._nth(_s(started="2026-01-31"), k) for k in range(4)] == [D(2026, 1, 31), D(2026, 2, 28), D(2026, 3, 31), D(2026, 4, 30)]
    # access until the day of the next charge: that one isn't made
    assert subs.charges(_s(ended="2026-12-01"), today) == (1, None)
    assert subs.charges(_s(ended="2026-12-02"), today) == (2, None)
    assert subs.charges(_s(ended="2027-01-01"), today) == (2, None)


def _won(tid, placed, stake=10, status="won"):
    i = _bet("PAF", placed, status=status, event="A vs B " + placed)
    db.update_bet(UID, i, stake=stake, odds=2.0, tipster_id=tid)
    return i


def test_net_against_their_bets(client, monkeypatch):
    monkeypatch.setattr(stats, "oddshub_steps", lambda uid: [("2026-01-01 00:00", 8.0)])
    ba, oh = db.add_tipster(UID, "BetAlert"), db.add_tipster(UID, "OddsHub")
    _won(ba, "2026-11-20 10:00", 100)                        # before subscribing: not counted
    _won(ba, "2026-12-01 10:00", 60)
    _won(ba, "2026-12-10 10:00", 10, "lost")
    _won(ba, "2026-12-11 10:00", 10, "pending")
    _oh_bet("Stockport vs Lough", "2026-12-17 16:18")         # OddsHub: 2u lost = -16 €
    assert client.get("/api/subs").json()["total"] is None
    r = client.post("/api/subs", json={"tipster_id": ba, "amount": "29,90 €", "every": "month", "started": "2026-12-01"}, headers=H)
    assert r.status_code == 200 and r.headers.get("X-Undo-Id")
    r = client.post("/api/subs", json={"tipster_id": oh, "amount": "120", "every": "year", "started": "2026-12-01"}, headers=H).json()
    a, o = r["tipsters"]
    assert (a["name"], a["paid"], a["n"], a["profit"], a["net"]) == ("BetAlert", 29.9, 2, 50, 20.1)
    assert (o["name"], o["paid"], o["profit"], o["net"]) == ("OddsHub", 120, -16, -136)
    assert r["total"] == {"monthly": 39.9, "paid": 149.9, "profit": 34, "net": -115.9}
    assert r["first_bet"] == "2026-11-20"

    # two at once of the same tipster: both are paid, the bets count once
    r = client.post("/api/subs", json={"tipster_id": ba, "amount": 10, "every": "once", "started": "2026-12-05"}, headers=H).json()
    a = r["tipsters"][0]
    assert (a["paid"], a["profit"], len(a["subs"])) == (39.9, 50, 2)

    # not renewed: until the next charge, and no more
    sid = a["subs"][0]["id"]
    r = client.post("/api/subs/%d/cancel" % sid, headers=H).json()
    s = r["tipsters"][0]["subs"][0]
    assert r["ended"] == s["ended"] == "2027-01-01" and s["next"] is None and s["paid"] == 29.9 and not s["over"]
    assert r["total"]["monthly"] == 10
    assert client.post("/api/subs/%d/cancel" % sid, headers=H).status_code == 400
    # changed: the same one
    r = client.post("/api/subs", json={"id": sid, "tipster_id": ba, "amount": 20, "every": "month", "started": "2026-11-01", "ended": "2026-12-05"}, headers=H).json()
    s = r["tipsters"][0]["subs"][0]
    assert (s["id"], s["paid"], s["over"]) == (sid, 40, True)
    # deleted, and back with Deshacer
    resp = client.delete("/api/subs/%d" % sid, headers=H)
    assert len(resp.json()["tipsters"][0]["subs"]) == 1
    client.post("/api/undo", json={"id": int(resp.headers["X-Undo-Id"])}, headers=H)
    assert subs.get(UID, sid)["amount"] == 20
    log = client.get("/api/undo").json()
    assert "uscripción borrada: BetAlert · 20 €" in str(log)


def test_oddshub_without_its_unit(client, monkeypatch):
    monkeypatch.setattr(stats, "oddshub_steps", lambda uid: [])
    oh = db.add_tipster(UID, "OddsHub")
    _oh_bet("Stockport vs Lough", "2026-12-17 16:18")
    r = client.post("/api/subs", json={"tipster_id": oh, "amount": 50, "every": "month", "started": "2026-12-01"}, headers=H).json()
    assert r["tipsters"][0]["net"] is None and r["total"]["net"] is None and r["total"]["paid"] == 50


def test_bad_data_and_others(client):
    t = db.add_tipster(UID, "BetAlert")
    good = {"tipster_id": t, "amount": 10, "every": "month", "started": "2026-12-01"}
    for bad in ({"amount": "x"}, {"amount": 0}, {"amount": "nan"}, {"tipster_id": 0}, {"tipster_id": db.add_tipster(99, "Ajeno")},
                {"every": "day"}, {"started": ""}, {"started": "2026-02-31"}, {"ended": "2026-12-01"}, {"id": 12345}, {"id": "x"}):
        assert client.post("/api/subs", json=dict(good, **bad), headers=H).status_code == 400, bad
    theirs = subs.save(99, dict(good, tipster_id=db.add_tipster(99, "Ajeno")))
    assert client.delete("/api/subs/%d" % theirs, headers=H).status_code == 404
    assert client.post("/api/subs/%d/cancel" % theirs, headers=H).status_code == 400
    assert client.get("/api/subs").json()["tipsters"] == []
    # «Borrar todo» takes the subscriptions of the tipsters it deletes, and only those
    subs.save(UID, good)
    subs.save(UID, dict(good, tipster_id=db.add_tipster(UID, "Otro")))
    db.wipe_all(UID)
    assert [s["tipster_id"] for s in subs.rows(UID)] == [t]
