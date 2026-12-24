"""The fixes from the review of main: an export that can be undone, the
duplicate lookup narrowed without changing what it finds, a consistent
backup, one-off repairs run once, upload limits, tipsters by user."""

import io
import sqlite3

from app import bot, db, repairs, service, web
from app.betlogic import clean_extracted
from app.config import now_local
from tests.test_flow import fake_extract, raw_bet
from tests.test_web import H, UID, client  # noqa: F401  (fixture)


def _settled(client, monkeypatch, n=2):
    legs = [raw_bet(event="T%d vs U%d" % (i, i), home="T%d" % i, away="U%d" % i, status="won", payout=21,
                    ticket_id="O/9/%07d" % i) for i in range(n)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    ids = [d["id"] for d in client.get("/api/drafts").json()["bets"]]
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    client.post("/api/drafts/save", json={"items": [{"id": i, "tipster_id": tid} for i in ids]}, headers=H)
    return ids


def test_export_can_be_undone(client, monkeypatch):
    """The file may never arrive: marking the bets as exported is one change
    that «Deshacer» takes back, and they are new again."""
    _settled(client, monkeypatch)
    assert client.get("/api/export/status").json()["new"] == 2
    r = client.post("/api/export", json={"mode": "new"}, headers=H)
    assert r.status_code == 200 and r.headers.get("X-Undo-Id")
    assert client.get("/api/export/status").json()["new"] == 0
    client.post("/api/undo", json={"id": int(r.headers["X-Undo-Id"])}, headers=H)
    assert client.get("/api/export/status").json()["new"] == 2


def test_export_all_marks_nothing(client, monkeypatch):
    _settled(client, monkeypatch)
    r = client.post("/api/export", json={"mode": "all"}, headers=H)
    assert r.status_code == 200 and not r.headers.get("X-Undo-Id")
    assert client.get("/api/export/status").json()["new"] == 2


def _stored(**kw):
    b = clean_extracted(raw_bet(**kw), now=now_local())
    bid = db.insert_bet(UID, db.new_batch(UID, "web"), b)
    return bid


def test_lookup_by_stake_keeps_what_it_found(fresh_db):
    """Only the rows _similar() could take are compared: the same bet read
    without a date or with a slightly different date is still found; one
    placed days apart never was."""
    near = _stored(placed_at="2026-10-30 20:30")
    probe = clean_extracted(raw_bet(placed_at="2026-10-31 10:00", market_raw="Real Madrid -1",
                                    selection="Real Madrid -1"), now=now_local())
    probe["dedup_key"] = "other"
    assert db.find_existing(UID, probe)["id"] == near
    db.discard(UID, [near])
    undated = _stored(placed_at=None)
    assert db.find_existing(UID, probe)["id"] == undated
    db.discard(UID, [undated])
    _stored(placed_at="2026-10-20 20:30")                   # ten days before: another bet
    assert db.find_existing(UID, probe) is None


def test_reference_written_another_way(fresh_db):
    bid = _stored(ticket_id="6KUBLCMI / 2969427285")
    probe = clean_extracted(raw_bet(ticket_id="6KUBLCMI"), now=now_local())
    assert db.find_existing(UID, probe)["id"] == bid
    other = clean_extracted(raw_bet(ticket_id="7ZZZZZZZ"), now=now_local())
    assert db.find_existing(UID, other) is None


def test_backup_is_a_whole_database(fresh_db, monkeypatch, tmp_path):
    _stored()
    monkeypatch.setattr(bot, "DB_PATH", db.DB_PATH)
    data = bot._backup_doc().getvalue()
    path = tmp_path / "copy.db"
    path.write_bytes(data)
    c = sqlite3.connect(path)
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c.execute("SELECT COUNT(*) FROM bets").fetchone()[0] == 1


def test_repairs_run_once(fresh_db, monkeypatch):
    calls = []
    monkeypatch.setattr(repairs, "_repairs", lambda: (("one", 1, lambda: calls.append(1) or 3, "x"),))
    assert repairs.run() == ["one"] and calls == [1]
    assert repairs.run() == [] and calls == [1]             # remembered: a restart doesn't run it again
    monkeypatch.setattr(repairs, "_repairs", lambda: (("one", 2, lambda: calls.append(2), None),))
    assert repairs.run() == ["one"] and calls == [1, 2]     # a new version runs once more


def test_real_repairs_run_on_an_empty_database(fresh_db):
    assert len(repairs.run()) == len(repairs._repairs())
    assert repairs.run() == []


def test_upload_too_big_is_refused(client, monkeypatch):
    monkeypatch.setattr(web, "MAX_FILE_BYTES", 1000)
    r = client.post("/api/import", data={"text": "", "note": ""},
                    files=[("files", ("a.png", b"\x89PNG" + b"0" * 2000, "image/png"))], headers=H)
    assert r.status_code == 400 and "pesa demasiado" in r.json()["detail"]
    monkeypatch.setattr(web, "MAX_FILE_BYTES", 1500)
    monkeypatch.setattr(web, "MAX_TOTAL_BYTES", 2000)
    r = client.post("/api/import", data={"text": "", "note": ""},
                    files=[("files", ("%d.png" % i, b"\x89PNG" + b"0" * 1000, "image/png")) for i in range(3)], headers=H)
    assert r.status_code == 400 and "80 MB" in r.json()["detail"]


def test_tipster_of_another_user(fresh_db):
    mine = db.add_tipster(UID, "Pepe")
    theirs = db.add_tipster(UID + 1, "Juan")
    assert db.tipster(mine, UID)["name"] == "Pepe"
    assert db.tipster(theirs, UID) is None
    assert db.tipster(theirs)["name"] == "Juan"            # without a user: as before


def test_stats_month_by_month_ignores_the_chosen_month(client, monkeypatch):
    """The month bars show every month, with each tipster's part, whatever
    month is open."""
    legs = [raw_bet(event="T%d vs U%d" % (i, i), home="T%d" % i, away="U%d" % i, status="won", payout=21,
                    ticket_id="M/9/%07d" % i, placed_at="2026-%02d-10 12:00" % (9 + i),
                    kickoff="2026-%02d-10 20:00" % (9 + i)) for i in range(2)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    client.post("/api/import", data={"text": "x", "note": ""}, headers=H)
    ids = [d["id"] for d in client.get("/api/drafts").json()["bets"]]
    tid = client.post("/api/tipsters", json={"name": "Pepe"}, headers=H).json()["id"]
    client.post("/api/drafts/save", json={"items": [{"id": i, "tipster_id": tid} for i in ids]}, headers=H)
    r = client.get("/api/stats?month=2026-09").json()
    assert r["total"]["n"] == 1
    assert [m["month"] for m in r["by_month"]] == ["2026-09", "2026-10"]
    assert all(m["by"][str(tid)] == m["profit"] == 11 for m in r["by_month"])


def test_fonts_are_served_and_nothing_else(client):
    r = client.get("/web/fonts/Inter-var.woff2")
    assert r.status_code == 200 and r.headers["content-type"] == "font/woff2" and "immutable" in r.headers["cache-control"]
    assert client.get("/web/fonts/..%2Fweb.py").status_code == 404
    assert client.get("/web/fonts/index.html").status_code == 404


def test_stats_count_oddshub_in_euros_once_the_unit_is_known(client, monkeypatch):
    """OddsHub's bets are kept in OddsHub, not as saved bets: the web's stats
    take them from its export, in euros with the unit's value on each date.
    Without that value they add nothing (units and euros don't add up), and
    the web is told why. The bot's report stays without them."""
    from app import stats, unit_table
    from tests.test_graphs import TABLE, _csv
    service.import_oddshub(UID, _csv())
    _settled(client, monkeypatch)                                      # Pepe: 2 won bets, +11 € each
    r = client.get("/api/stats").json()
    oh = r["oddshub"]
    assert oh["unit"] is False and oh["rows"] == 16
    assert r["total"]["n"] == 2 and r["total"]["profit"] == 22
    assert not [t for t in r["tipsters"] if t["tipster_id"] == oh["tipster_id"]]

    unit_table.save(UID, unit_table.parse(TABLE))
    euros = stats.oddshub_units(UID, stats.oddshub_steps(UID))
    r = client.get("/api/stats").json()
    assert r["oddshub"]["unit"] is True
    row = next(t for t in r["tipsters"] if t["tipster_id"] == oh["tipster_id"])
    assert row["n"] == len(euros) and row["profit"] == round(sum(u["profit"] for u in euros), 2)
    assert r["total"]["n"] == len(euros) + 2
    assert r["total"]["profit"] == round(sum(u["profit"] for u in euros) + 22, 2)
    page = client.get("/api/stats?tipster=%d" % oh["tipster_id"]).json()
    assert page["total"]["n"] == len(euros) and 0 < len(page["recent"]) <= 8
    assert page["recent"][0]["date"] >= page["recent"][-1]["date"]
    assert stats.report(UID)["total"]["n"] == 2                       # the bot's: without OddsHub


def test_the_tab_has_its_icon(client):
    import re
    page = client.get("/web").text
    icons = re.findall(r'<link rel="(?:icon|apple-touch-icon)" href="([^"]+)"', page)
    assert len(icons) == 3
    for href in icons:
        r = client.get(href)
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/")
    assert client.get("/web/icons/index.html").status_code == 404
