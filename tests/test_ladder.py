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


def _album(monkeypatch):
    bets = [basket(160.5, 5, status="won"), basket(158.5, 15, status="won"),
            basket(-14.5, 5, market_type="ASIAN_HANDICAP", side="home", selection="Sampaense -14.5"),
            raw_bet(event="Betis vs Sevilla", home="Betis", away="Sevilla")]
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    return asyncio.run(service.ingest(UID, text="x"))


def test_batch_message_shows_what_will_be_merged(fresh_db, monkeypatch):
    from app import bot
    res = dict(_album(monkeypatch), history=False)       # screenshots, not a pasted history
    msg = bot.batch_message(UID, res)["text"]
    assert "4 apuestas nuevas</b> → <b>3 apuestas en Bet-Analytix" in msg
    assert "<b>Se unirán en una</b>: <b>Más de 158.5 / 160.5</b> · 20,00 € · +16,40 € · 2 líneas" in msg
    assert msg.count("Se unirán en una") == 1


def test_saved_view_and_split_button(fresh_db, monkeypatch):
    from app import bot
    res = _album(monkeypatch)
    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "Stilian"))
    text, kb = bot.saved_view(UID, ids, "Stilian")
    assert "4 guardadas como Stilian</b> → <b>3 apuestas en Bet-Analytix" in text
    assert "<b>Unidas</b>: " in text
    assert [b.text for r in kb.inline_keyboard for b in r] == ["Separar «Más de 158.5 / 160.5»",
                                                             "Deshacer: no son de Stilian"]


def test_browser_lists_group_once(fresh_db, monkeypatch):
    from types import SimpleNamespace
    from app import browse
    from tests.test_browse import callbacks, press
    res = _album(monkeypatch)
    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "Stilian"))
    service.auto_merge(UID, ids)
    ctx = SimpleNamespace(user_data={})
    text, kb = browse.list_view(UID, browse.state(ctx))
    labels = [b.text for r in kb.inline_keyboard for b in r]
    assert "3 apuestas (🔗 1 unida)" in text
    group_btn = [l for l in labels if l.startswith("🔗")]
    assert len(group_btn) == 1 and "Más de 158.5 / 160.5 @1.82 +16.40 (2)" in group_btn[0]
    gid = db.get_bet(UID, ids[0])["group_id"]
    q = press(ctx, UID, "lg:%d" % gid)
    assert "Apuesta unida" in q.text and "una sola apuesta" in q.text
    legs = [c for c in callbacks(q.markup) if c.startswith("lb:")]
    assert len(legs) == 2
    q = press(ctx, UID, legs[0])                           # open a line
    assert "lg:%d" % gid in callbacks(q.markup)            # back to its group

    other = db.add_tipster(UID, "Otro")                    # tipster change applies to the group
    press(ctx, UID, "lbs:%s:%d" % (legs[0][3:], other))
    assert {l["tipster_id"] for l in db.bets_where(UID, "group_id=?", (gid,))} == {other}

    q = press(ctx, UID, "lgs:%d" % gid)                    # split from the group card
    assert "separada en 2 apuestas sueltas" in q.text and "4 apuestas" in q.text


def test_deleting_a_line_dissolves_two_line_group(fresh_db, monkeypatch):
    res = _album(monkeypatch)
    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, "Stilian"))
    service.auto_merge(UID, ids)
    gid = db.get_bet(UID, ids[0])["group_id"]
    service.discard_bets(UID, [ids[0]])
    assert db.get_group(UID, gid) is None and db.get_bet(UID, ids[1])["group_id"] is None


def test_handicap_labelled_european_still_joins_the_ladder(fresh_db, monkeypatch):
    """#23: the expanded slip was read as a European handicap, its collapsed
    siblings as Asian; they are the same handicap ladder on Rae Koss."""
    def rae(line, odds, stake, mt="ASIAN_HANDICAP"):
        return raw_bet(event="Rae Koss vs Reinar Halliku Korvpallikool", home="Rae Koss",
                       away="Reinar Halliku Korvpallikool", sport="Basketball", market_type=mt,
                       market_raw="Rae Koss %s" % line, selection="Rae Koss %s" % line, team_side="home",
                       line=None if mt == "EURO_HANDICAP" else line,
                       home_handicap=line if mt == "EURO_HANDICAP" else None,
                       odds=odds, stake=stake, status="won", placed_at="2026-10-30 18:55")
    _, merged = save(monkeypatch, [rae(-14.5, 1.80, 5, mt="EURO_HANDICAP"), rae(-14.5, 1.80, 10),
                                   rae(-10, 1.65, 15), rae(-10, 1.50, 8)])
    assert len(merged) == 1
    gid, label, legs, kind = merged[0]
    assert label == "Rae Koss AH -14.5 / -10" and len(legs) == 4
    assert db.get_group(UID, gid)["odds"] == pytest.approx(63.75 / 38, abs=1e-3)


def test_join_a_loose_bet_into_a_group_from_its_card(fresh_db, monkeypatch):
    from types import SimpleNamespace
    from tests.test_browse import callbacks, press
    ids, merged = save(monkeypatch, [basket(158.5, 15), basket(160.5, 5)])
    gid = merged[0][0]
    loose, _ = save(monkeypatch, [basket(162.5, 10, side="under", selection="Menos de 162.5")],
                    tipster="Otro")                   # other side and tipster: not auto-merged
    ctx = SimpleNamespace(user_data={})
    q = press(ctx, UID, "lb:%d" % loose[0])
    assert "lj:%d" % loose[0] in callbacks(q.markup)
    q = press(ctx, UID, "lj:%d" % loose[0])
    assert "lJ:%d:g%d" % (loose[0], gid) in callbacks(q.markup)
    q = press(ctx, UID, "lJ:%d:g%d" % (loose[0], gid))
    assert "Apuesta unida" in q.text and "3 líneas" in q.text
    legs = db.bets_where(UID, "group_id=?", (gid,))
    assert len(legs) == 3 and len({l["tipster_id"] for l in legs}) == 1
    assert legs[0]["tipster_id"] == db.get_bet(UID, ids[0])["tipster_id"]   # the group's tipster won


def test_split_bets_can_be_joined_again_by_hand(fresh_db, monkeypatch):
    _, merged = save(monkeypatch, [basket(158.5, 15), basket(160.5, 5)])
    legs = [l["id"] for l in merged[0][2]]
    db.ungroup(UID, merged[0][0])
    gid, f, label = service.make_group(UID, legs)
    assert label == "Más de 158.5 / 160.5"
    assert all(not db.get_bet(UID, i)["no_group"] for i in legs)
