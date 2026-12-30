import io
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import charts, db, service, stats, web
from tests.test_flow import fake_extract, raw_bet

UID = 42
H = {"X-BT": "1"}


@pytest.fixture
def client(fresh_db, monkeypatch):
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    link = web.login_link(UID)
    r = c.get(link.replace("https://example.up.railway.app", ""), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/web"
    return c


def test_login_is_one_time_and_required(fresh_db, monkeypatch):
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/me").status_code == 401
    path = web.login_link(UID).split("://", 1)[1].split("/", 1)[1]
    assert c.get("/" + path, follow_redirects=False).headers["location"] == "/web"
    c2 = TestClient(app, base_url="https://testserver")                  # reusable while valid
    assert c2.get("/" + path, follow_redirects=False).headers["location"] == "/web"
    assert c.get("/web/login?t=forged.token", follow_redirects=False).headers["location"].endswith("expired")


def test_mutations_need_header(client):
    assert client.post("/api/tipsters", json={"name": "X"}).status_code == 403
    assert client.post("/api/tipsters", json={"name": "X"}, headers=H).status_code == 200


def test_web_flow(client, monkeypatch):
    legs = [raw_bet(),
            raw_bet(market_raw="Hándicap (0:1) - Empate", selection="Empate (Real Madrid -1) EH",
                    team_side="draw", odds=4.0, stake=3.33)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    r = client.post("/api/import", data={"text": "", "note": ""},
                    files=[("files", ("a.png", b"\x89PNG", "image/png"))], headers=H)
    assert r.status_code == 200 and r.json()["new"] == 2

    drafts = client.get("/api/drafts").json()["bets"]
    assert len(drafts) == 2 and drafts[0]["date_source"] == "slip"
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]

    # edit a draft cell before saving
    b = client.patch("/api/bets/%d" % drafts[0]["id"], json={"date": "30/10/2026 20:40"}, headers=H).json()
    assert b["date"] == "2026-10-30 20:40"
    assert client.patch("/api/bets/%d" % drafts[0]["id"], json={"odds": "0.5"}, headers=H).status_code == 400

    r = client.post("/api/drafts/save", json={"items": [{"id": d["id"], "tipster_id": tid} for d in drafts]},
                    headers=H).json()
    # the handicap and the draw that covers it join on their own
    assert r["saved"] == 2 and [m["label"] for m in r["merged"]] == ["Real Madrid AH -1"] and r["suggestions"] == []

    bets = client.get("/api/bets?sec=p").json()
    # the merged pair is ONE row: summed stake, combined odds, its lines underneath
    assert len(bets["bets"]) == 1 and bets["months"] == ["2026-10"] and bets["counts"]["p"] == 1
    g = bets["bets"][0]
    assert g["kind"] == "group" and g["selection"] == "Real Madrid AH -1" and g["group"]["label"] == "Real Madrid AH -1"
    assert len(g["legs"]) == 2 and g["stake"] == round(sum(l["stake"] for l in g["legs"]), 2)
    assert g["odds"] == g["group"]["odds"] and g["status"] == "pending" and g["profit"] is None

    # settle: Madrid won by exactly 1 -> push for the group
    home = next(x for x in g["legs"] if x["selection"].startswith("Real Madrid"))
    draw = next(x for x in g["legs"] if x["selection"].startswith("Empate"))
    client.patch("/api/bets/%d" % home["id"], json={"status": "lost"}, headers=H)
    client.patch("/api/bets/%d" % draw["id"], json={"status": "won"}, headers=H)

    g = client.get("/api/bets?sec=f").json()["bets"][0]
    assert g["kind"] == "group" and g["status"] == "void" and abs(g["profit"]) < 0.02
    assert client.get("/api/bets?sec=p").json()["bets"] == []
    st = client.get("/api/stats").json()
    assert st["total"]["n"] == 1 and st["total"]["pushes"] == 1     # group counts once
    assert st["months"][0]["month"] == "2026-10"

    # by month, as the extension: how many in all and how many new, per tipster too
    st = client.get("/api/export/status").json()
    tid_ = str(st["tipsters"][0]["id"])
    assert [(x["month"], x["n"], x["new"], x["by"][tid_]) for x in st["months"]] == [("2026-10", 1, 1, [1, 1])]
    assert client.post("/api/export", json={"mode": "newmonth", "month": "2026-09"}, headers=H).status_code == 404
    r = client.post("/api/export", json={"mode": "newmonth", "month": "2026-10"}, headers=H)
    assert r.status_code == 200 and r.headers["x-rows"] == "1"
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist() == ["betanalytix_Pepe_2026-10_nuevas.csv"]
    st = client.get("/api/export/status").json()
    assert st["new"] == 0 and st["months"][0]["n"] == 1 and st["months"][0]["new"] == 0
    with db.conn() as c:                                                # again new, for the plain «new» below
        c.execute("UPDATE bets SET exported_at=NULL")

    r = client.post("/api/export", json={"mode": "new"}, headers=H)
    assert r.status_code == 200 and r.headers["x-files"] == "1"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert len(z.namelist()) == 1 and z.namelist()[0].startswith("betanalytix_Pepe_nuevas_")
    assert client.post("/api/export", json={"mode": "new"}, headers=H).status_code == 404
    st = client.get("/api/export/status").json()
    assert st["state"] == "ok" and st["new"] == 0
    pepe = st["tipsters"][0]
    assert pepe["name"] == "Pepe" and pepe["exported"] == 1 and pepe["last_n"] == 1
    # the last export again, for that tipster: its CSV, not a ZIP; still nothing new
    r = client.post("/api/export", json={"mode": "last", "tipster_id": pepe["id"]}, headers=H)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["x-rows"] == "1" and "betanalytix_Pepe_ultima.csv" in r.headers["content-disposition"]
    assert client.get("/api/export/status").json()["new"] == 0


def test_page_served(client):
    r = client.get("/web")
    assert r.status_code == 200 and "BetTracker" in r.text


def test_stats_and_charts(fresh_db, monkeypatch):
    import asyncio
    from app import db
    bets = [raw_bet(event="A%d vs B" % i, status="won" if i % 3 else "lost", payout=21.0,
                    placed_at="2026-%02d-%02d 20:00" % (9 + i % 2, 1 + i)) for i in range(12)]
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(1, text="x"))
    t1, t2 = db.add_tipster(1, "Uno"), db.add_tipster(1, "Dos")
    for i, bid in enumerate(res["new"]):
        db.save_batch(1, res["batch_id"], t1 if i % 2 else t2, only_bet=bid)
    rep = stats.report(1)
    assert rep["total"]["n"] == 12 and len(rep["tipsters"]) == 2
    assert rep["total"]["wins"] == 8 and rep["total"]["profit"] == pytest.approx(8 * 11 - 4 * 10)
    png = charts.compare_chart(rep, rep["color_order"]).getvalue()
    assert png[:4] == b"\x89PNG"
    one = stats.report(1, t1)
    assert one["total"]["n"] == 6
    assert charts.tipster_chart(one, one["color_order"]).getvalue()[:4] == b"\x89PNG"
    from app.stats_view import format_report
    assert "Ranking" in format_report(rep) and "Por mes" in format_report(one)


def test_view_filters(client):
    tid = client.post("/api/tipsters", json={"name": "Basket"}, headers=H).json()["id"]
    r = client.post("/api/filters", json={"tipster_id": tid, "sport": "Basketball", "stake": "15,00 €",
                                          "text": "  NBA "}, headers=H).json()["filters"]
    assert len(r) == 1 and r[0]["tipster_id"] == tid and r[0]["stake"] == 15.0 and r[0]["text"] == "NBA"
    client.post("/api/filters", json={}, headers=H)                  # empty filter, no tipster yet
    fid = r[0]["id"]
    assert client.post("/api/filters", json={"sport": "Curling"}, headers=H).status_code == 400
    assert client.post("/api/filters", json={"stake": "x"}, headers=H).status_code == 400
    assert client.post("/api/filters", json={"tipster_id": 999}, headers=H).status_code == 400
    assert client.patch("/api/filters/999", json={}, headers=H).status_code == 404
    r = client.patch("/api/filters/%d" % fid, json={"tipster_id": "", "sport": "", "stake": ""},
                     headers=H).json()["filters"]
    assert r[0]["tipster_id"] is None and r[0]["sport"] is None and r[0]["stake"] is None
    assert len(client.get("/api/me").json()["filters"]) == 2
    assert len(client.delete("/api/filters/%d" % fid, headers=H).json()["filters"]) == 1


def test_old_tipster_filters_migrate(fresh_db):
    from app import db
    tid = db.add_tipster(1, "Quince")
    with db.conn() as c:
        c.execute("UPDATE tipsters SET f_stake=15 WHERE id=?", (tid,))
    db.init()
    db.init()                                                        # idempotent
    f = db.filters(1)
    assert len(f) == 1 and f[0]["tipster_id"] == tid and f[0]["stake"] == 15


def test_saving_one_leg_saves_its_draft_group(client, monkeypatch):
    from app import db
    legs = [raw_bet(),
            raw_bet(market_raw="Hándicap (0:1) - Empate", selection="Empate (Real Madrid -1) EH",
                    team_side="draw", odds=4.0, stake=3.33)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    client.post("/api/import", data={"text": "", "note": ""},
                files=[("files", ("a.png", b"\x89PNG", "image/png"))], headers=H)
    ids = [d["id"] for d in client.get("/api/drafts").json()["bets"]]
    with db.conn() as c:                                      # joined while still drafts
        gid = c.execute("INSERT INTO groups (user_id, created_at, label, axis, side, line, odds, stake, exact)"
                        " VALUES (?, '2026-10-30 20:00', 'x', 'diff', 'home', -1, 2, 13.33, 1)", (UID,)).lastrowid
        c.execute("UPDATE bets SET group_id=? WHERE id IN (?, ?)", (gid, *ids))
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    r = client.post("/api/drafts/save", json={"items": [{"id": ids[0], "tipster_id": tid}]}, headers=H).json()
    assert r["saved"] == 2 and client.get("/api/drafts").json()["bets"] == []
    assert {db.get_bet(UID, i)["tipster_id"] for i in ids} == {tid}


def test_reset_deletes_bets_keeps_tipsters(client, monkeypatch):
    from app import db
    monkeypatch.setattr(service, "extract", fake_extract([raw_bet(), raw_bet(event="A vs B")]))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    client.post("/api/filters", json={"tipster_id": tid, "stake": "15"}, headers=H)
    assert client.post("/api/reset", json={"confirm": "no"}, headers=H).status_code == 400
    assert client.post("/api/reset", json={"confirm": "BORRAR"}, headers=H).json()["deleted"] == 2
    assert db.count_live(UID) == 0 and client.get("/api/drafts").json()["bets"] == []
    me = client.get("/api/me").json()
    assert [t["name"] for t in me["tipsters"]] == ["Pepe"] and len(me["filters"]) == 1


def test_join_other_looking_matches_asks_first(client, monkeypatch):
    a = raw_bet(event="Alemania vs Francia", home="Alemania", away="Francia", market_type="MATCH_1X2",
                home_handicap=None, selection="Alemania")
    b = raw_bet(event="Allemagne vs France", home="Allemagne", away="France", market_type="MATCH_1X2",
                home_handicap=None, selection="Allemagne", odds=2.2)
    monkeypatch.setattr(service, "extract", fake_extract([a, b]))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    ids = [d["id"] for d in client.get("/api/drafts").json()["bets"]]
    r = client.post("/api/drafts/save", json={"items": [{"id": i, "tipster_id": tid} for i in ids]}, headers=H).json()
    assert r["saved"] == 2 and r["merged"] == []
    r = client.post("/api/groups", json={"ids": ids}, headers=H)
    assert r.status_code == 409 and "mismo partido" in r.json()["detail"]
    r = client.post("/api/groups", json={"ids": ids, "force": True}, headers=H)
    assert r.status_code == 200 and r.json()["stake"] == 20


def test_delete_can_be_undone(client, monkeypatch):
    legs = [raw_bet(), raw_bet(event="A vs B", home="A", away="B"), raw_bet(event="A vs B", home="A", away="B")]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    ids = [d["id"] for d in client.get("/api/drafts").json()["bets"]]
    assert len(ids) == 3
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    client.post("/api/drafts/save", json={"items": [{"id": ids[0], "tipster_id": tid}]}, headers=H)
    client.post("/api/bets/discard", json={"ids": ids}, headers=H)
    assert client.get("/api/drafts").json()["bets"] == [] and client.get("/api/bets").json()["bets"] == []
    bin_ = client.get("/api/discarded").json()["bets"]
    assert {b["id"] for b in bin_} == set(ids) and all(b["discarded_at"] for b in bin_)
    r = client.post("/api/bets/restore", json={"ids": ids}, headers=H).json()
    assert r == {"restored": 3, "skipped": 0}             # the identical twins both come back
    assert len(client.get("/api/drafts").json()["bets"]) == 2          # back to waiting for a tipster
    saved = client.get("/api/bets").json()["bets"]
    assert len(saved) == 1 and saved[0]["tipster"] == "Pepe"          # back with its tipster
    assert client.get("/api/discarded").json()["bets"] == []


def test_a_deleted_bet_does_not_come_back_by_reading_it_again(client, monkeypatch):
    monkeypatch.setattr(service, "extract", fake_extract([raw_bet(ticket_id="O/1/0000001")]))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    old = client.get("/api/drafts").json()["bets"][0]["id"]
    client.post("/api/bets/discard", json={"ids": [old]}, headers=H)
    r = client.post("/api/import", data={"text": "x", "note": ""}, headers=H).json()          # read again
    assert r["trashed"] == 1 and r["new"] == 0
    assert client.get("/api/drafts").json()["bets"] == []
    assert [b["id"] for b in client.get("/api/discarded").json()["bets"]] == [old]
    assert client.post("/api/bets/restore", json={"ids": [old]}, headers=H).json() == {"restored": 1, "skipped": 0}
    r = client.post("/api/import", data={"text": "x", "note": ""}, headers=H).json()
    assert r["dups"] == 1 and r["trashed"] == 0


def test_reset_absolutely_everything(fresh_db):
    from app import db, web
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(web.router)
    app.dependency_overrides[web.current_user] = lambda: 5
    db.add_tipster(5, "Pepe")
    c = TestClient(app)
    assert c.post("/api/reset", json={"confirm": "no", "all": True}, headers=H).status_code == 400
    r = c.post("/api/reset", json={"confirm": "BORRAR", "all": True}, headers=H).json()
    assert r["tipsters_deleted"] == 1 and sorted(t["name"] for t in r["tipsters"]) == ["BetAlert", "Betinum", "Gamester"]


def test_unit_table_pasted_in_the_web(client):
    from app import unit_table
    r = client.post("/api/import", data={"text": "BETTRACKER_UNIDAD\n2026-11-10 00:00 = 5\n", "note": ""}, headers=H)
    assert r.status_code == 200 and r.json()["unit_table"] == 1
    assert unit_table.load(UID) == [("2026-11-10 00:00", 5.0)]
    r = client.post("/api/import", data={"text": "BETTRACKER_UNIDAD\nmal\n", "note": ""}, headers=H)
    assert r.status_code == 400 and "no he guardado nada" in r.json()["detail"]


def _fake_oddshub(monkeypatch):
    """OddsHub's bets (kept in OddsHub, read from its export) as its tipster's."""
    from app import db as _db
    tid = _db.add_tipster(UID, "OddsHub")
    done = {"tipster_id": tid, "book": "PAF", "sport": "Football", "channel": "", "date": "2026-12-13 20:30",
            "event": "Real Potosi vs Always Ready", "label": "Más de 3.5", "odds": 1.65, "stake": 10.0,
            "profit": 6.5, "clv": 11.29, "status": "won"}
    waiting = dict(done, date="2026-12-14 10:00", stake=5.0)
    for k in ("odds", "profit", "clv", "status"):
        waiting.pop(k)
    monkeypatch.setattr(stats, "oddshub_as_tipster",
                        lambda uid: ([done], [waiting], {"tipster_id": tid, "rows": 2, "unit": True}))


def test_stats_and_widget_count_oddshub(client, monkeypatch):
    """A web.py uploaded by hand dropped with_oddshub: OddsHub's bets left the stats."""
    _fake_oddshub(monkeypatch)
    rep = client.get("/api/stats").json()
    assert rep["total"]["n"] == 1 and rep["total"]["profit"] == pytest.approx(6.5)
    w = client.get("/api/widget").json()
    assert w["total"]["n"] == 1 and w["total"]["profit"] == pytest.approx(6.5)
    assert w["pending"] == 1 and w["at_risk"] == pytest.approx(5.0)


def test_widget_week_from_monday(client, monkeypatch):
    """The widget shows this week (from Monday) under the month."""
    from datetime import datetime
    from app import web
    _fake_oddshub(monkeypatch)                                   # a win on Sunday 13 Dec
    monkeypatch.setattr(web, "now_local", lambda: datetime(2026, 12, 13, 22, 0))
    assert client.get("/api/widget").json()["week"]["n"] == 1   # Sunday: still its week
    monkeypatch.setattr(web, "now_local", lambda: datetime(2026, 12, 16, 9, 0))
    w = client.get("/api/widget").json()
    assert w["week"]["n"] == 0 and w["month"]["n"] == 1         # Wednesday: a new week
