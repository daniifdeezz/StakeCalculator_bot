import asyncio
import csv
import io
import sqlite3

import pytest

from app import db, service, stats
from tests.test_flow import fake_extract, raw_bet

UID = 7


def basket(line, stake, status="pending", payout=None, side="over", placed="2026-10-30 21:48", **kw):
    b = raw_bet(event="Sampaense Basket vs Academica/Efapel", home="Sampaense Basket",
                away="Academica/Efapel", sport="Basketball", market_type="TOTAL",
                market_raw="Total de puntos Más de +%s" % line,
                selection=("Menos de %s" if side == "under" else "Más de %s") % line,
                team_side=side, line=line, home_handicap=None, odds=1.82, stake=stake,
                status=status, payout=payout, placed_at=placed)
    b.update(kw)
    return b


def save(monkeypatch, bets, tipster="Stilian"):
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(UID, text="x"))
    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, tipster))
    return ids, service.auto_merge(UID, ids)


def test_lines_on_one_match_merge_and_export(fresh_db, monkeypatch):
    ids, merged = save(monkeypatch, [basket(158.5, 15), basket(160.5, 5)])
    assert len(merged) == 1
    gid, label, legs, kind = merged[0]
    assert kind == "position" and label == "Más de 158.5 / 160.5" and len(legs) == 2
    g = db.get_group(UID, gid)
    assert g["stake"] == 20 and g["odds"] == pytest.approx(1.82)

    # a later line on the same match joins the same bet
    ids2, merged2 = save(monkeypatch, [basket(162.5, 10, placed="2026-10-30 23:10")])
    assert len(merged2) == 1 and merged2[0][1] == "Más de 158.5 / 160.5 / 162.5"
    assert merged2[0][0] == gid                           # same group, now 3 legs
    assert db.get_group(UID, gid)["stake"] == 30

    # 105-99 = 204 points: 158.5 and 160.5 win, 162.5... also wins; make one lose
    for b in db.bets_where(UID, "group_id=?", (gid,)):
        db.settle(UID, b["id"], "lost" if b["line"] == 162.5 else "won")
    files, pending = service.build_exports(UID)
    rows = list(csv.DictReader(io.StringIO(files[0][1].decode()), delimiter=";"))
    assert len(rows) == 1
    r = rows[0]
    assert r["Label"].startswith("Más de 158.5 / 160.5 / 162.5") and r["Stake"] == "30.00"
    assert r["State"] == "W"
    profit = 15 * 0.82 + 5 * 0.82 - 10
    assert float(r["Stake"]) * (float(r["Odds"]) - 1) == pytest.approx(profit, abs=0.02)
    assert "Más de 162.5 @1.82 10.00€ perdida (-10.00)" in r["Comment"]
    assert "Más de 158.5 @1.82 15.00€ ganada (+12.30)" in r["Comment"]
    assert stats.report(UID)["total"]["n"] == 1           # one pick, not three


def test_not_merged_across_tipster_side_or_days(fresh_db, monkeypatch):
    save(monkeypatch, [basket(158.5, 10)], tipster="A")
    _, merged = save(monkeypatch, [basket(160.5, 10)], tipster="B")
    assert merged == []                                    # other tipster
    _, merged = save(monkeypatch, [basket(170.5, 10, side="under")], tipster="A")
    assert merged == []                                    # other side
    _, merged = save(monkeypatch, [basket(159.5, 10, placed="2026-11-08 20:00")], tipster="A")
    assert merged == []                                    # same teams, a week later


def test_split_is_respected(fresh_db, monkeypatch):
    _, merged = save(monkeypatch, [basket(158.5, 15), basket(160.5, 5)])
    db.ungroup(UID, merged[0][0])                          # user pressed "Separar"
    _, merged = save(monkeypatch, [basket(162.5, 10, placed="2026-10-30 22:30")])
    assert merged == []


def test_basket_spread_ladder_is_not_a_football_line(fresh_db, monkeypatch):
    legs = [basket(-5.5, 10, market_type="ASIAN_HANDICAP", side="home", selection="Sampaense AH -5.5"),
            basket(-6.5, 10, market_type="ASIAN_HANDICAP", side="home", selection="Sampaense AH -6.5")]
    _, merged = save(monkeypatch, legs)
    assert merged[0][3] == "position" and merged[0][1] == "Sampaense Basket AH -6.5 / -5.5"


def test_football_same_side_exact_line_keeps_asian_label(fresh_db, monkeypatch):
    legs = [raw_bet(market_type="TOTAL", market_raw="Más de 2.5", selection="Más de 2.5",
                    team_side="over", line=2.5, home_handicap=None, odds=1.9, stake=10),
            raw_bet(market_type="TOTAL", market_raw="Más de 3", selection="Más de 3",
                    team_side="over", line=3.0, home_handicap=None, odds=1.9, stake=10)]
    _, merged = save(monkeypatch, legs)
    assert merged[0][3] == "asian" and merged[0][1] == "Más de 2.75"


def test_migration_adds_columns(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE groups (id INTEGER PRIMARY KEY, user_id INTEGER, created_at TEXT,
        label TEXT, axis TEXT, side TEXT, line REAL, odds REAL, stake REAL, exact INTEGER);
        CREATE TABLE bets (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, batch_id INTEGER,
        state TEXT, created_at TEXT, status TEXT, dedup_key TEXT, group_id INTEGER);""")
    c.close()
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init()
    c = sqlite3.connect(path)
    assert "kind" in [r[1] for r in c.execute("PRAGMA table_info(groups)")]
    assert "no_group" in [r[1] for r in c.execute("PRAGMA table_info(bets)")]


def test_real_betfair_album(fresh_db, monkeypatch):
    """The three Betfair screenshots: most bets collapsed (no match, no date)."""
    def rae(line, odds, stake, shown=False, **kw):
        b = raw_bet(event="Rae Koss vs Reinar Halliku Korvpallikool" if shown else None,
                    home="Rae Koss" if shown else None,
                    away="Reinar Halliku Korvpallikool" if shown else None,
                    sport="Basketball" if shown else "Football", market_type="ASIAN_HANDICAP",
                    market_raw="Rae Koss %s" % line, selection="Rae Koss %s" % line,
                    team_side="home", line=line, home_handicap=None, odds=odds, stake=stake,
                    status="won", placed_at="2026-10-30 18:55" if shown else None, competition=None)
        b.update(kw)
        return b
    shot0 = [rae(-10, 1.65, 15, confidence=0.5), rae(-10, 1.50, 8)]
    shot1 = [rae(-14.5, 1.80, 5, shown=True), rae(-14.5, 1.80, 10)]
    shot2 = [basket(160.5, 5, status="won"), basket(158.5, 15, status="won", event=None, home=None,
                                                      away=None, placed_at=None, sport="Football",
                                                      confidence=0.5,
                                                      doubts="falta mercado y partido; deporte inferido")]
    bets = [dict(b, _src=i) for i, shot in enumerate([shot0, shot1, shot2]) for b in shot]
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(UID, text="x"))
    got = [db.get_bet(UID, i) for i in res["new"]]
    assert all(g["event"] for g in got)
    rae_bets = [g for g in got if "Rae Koss" in g["selection"]]
    assert {g["event"] for g in rae_bets} == {"Rae Koss vs Reinar Halliku Korvpallikool"}
    assert all(g["sport"] == "Basketball" and g["placed_at"] == "2026-10-30 18:55" for g in rae_bets)
    assert not any("lectura dudosa" in g["review_reasons"] for g in rae_bets)
    over = next(g for g in got if g["line"] == 158.5)
    assert over["placed_at"] == "2026-10-30 21:48" and over["sport"] == "Basketball"
    assert "fecha deducida" in over["review_reasons"]
    assert "lectura dudosa" not in over["review_reasons"] and "deporte" not in over["review_reasons"]

    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "Stilian"))
    merged = {label: legs for _, label, legs, _ in service.auto_merge(UID, ids)}
    assert set(merged) == {"Más de 158.5 / 160.5", "Rae Koss AH -14.5 / -10"}
    assert len(merged["Rae Koss AH -14.5 / -10"]) == 4
