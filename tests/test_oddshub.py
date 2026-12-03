"""OddsHub CSV export: read without AI, saved under the tipster OddsHub with
bookmaker, closing odds and CLV; importing it again adds nothing."""
import os

from app import db, oddshub, service
from app.export_betanalytix import bet_row

UID = 11
CSV = open(os.path.join(os.path.dirname(__file__), "fixtures_oddshub.csv"), encoding="utf-8").read()


def test_recognised_and_parsed():
    assert oddshub.looks_like(CSV) and not oddshub.looks_like("Ganada\nSimple @ 1.80")
    rows = oddshub.parse(CSV)
    assert len(rows) == 16
    first = rows[0]
    assert first["placed_at"] == "2026-11-11 02:03"                     # UTC -> Madrid
    assert first["market_type"] == "PLAYER_PROP" and first["_bookmaker"] == "PokerStars"
    assert first["status"] == "won" and first["payout"] == 4.8 and first["_clv"] == -5.94
    tennis = rows[4]
    assert tennis["event"] == "Yeonwoo Ku vs Eri Shimizu" and tennis["selection"] == "Eri Shimizu"
    assert tennis["team_side"] == "away" and tennis["status"] == "lost" and tennis["payout"] == 0
    under = next(r for r in rows if r["selection"] == "Menos de 151.5")
    assert under["market_type"] == "TOTAL" and under["status"] == "void" and under["payout"] == 2.0
    spread = next(r for r in rows if r["market_type"] == "ASIAN_HANDICAP" and r["away"] == "PAOK BC")
    assert spread["selection"] == "PAOK BC +12.5" and spread["line"] == 12.5


def test_import_saves_under_oddshub_and_twice_adds_nothing(fresh_db):
    r = service.import_oddshub(UID, CSV)
    assert r["rows"] == 16 and len(r["new"]) == 16 and r["dups"] == 0
    tips = {t["name"]: t["id"] for t in db.tipsters(UID)}
    bets = db.bets_where(UID, "state='saved'")
    assert len(bets) == 16 and {b["tipster_id"] for b in bets} == {tips["OddsHub"]}
    b = next(x for x in bets if x["selection"].startswith("Pelle Larsson"))
    assert b["bookmaker"] == "PokerStars" and abs(b["closing_odds"] - 2.5516) < 1e-3 and b["clv"] == -5.94
    assert bet_row(b)[12] == "2.552"                                    # Closing column for Bet-Analytix
    again = service.import_oddshub(UID, CSV)
    assert again["new"] == [] and again["dups"] == 16
    assert len(db.bets_where(UID, "state='saved'")) == 16


def test_pending_then_settled(fresh_db):
    pending = CSV.replace(",won,2.80,", ",pending,,", 1)
    service.import_oddshub(UID, pending)
    b = next(x for x in db.bets_where(UID) if x["selection"].startswith("Pelle Larsson"))
    assert b["status"] == "pending"
    r = service.import_oddshub(UID, CSV)
    assert len(r["updated"]) == 1 and db.get_bet(UID, b["id"])["status"] == "won"


def test_export_one_tipster(fresh_db):
    from app.bot import export_args, _parse_month
    service.import_oddshub(UID, CSV)
    other = db.add_tipster(UID, "Gamester")
    b = next(x for x in db.bets_where(UID, "state='saved'") if x["selection"].startswith("Pelle Larsson"))
    db.update_bet(UID, b["id"], tipster_id=other)
    files, _ = service.build_exports(UID, "all", tipster_id=other)
    assert len(files) == 1 and files[0][0].startswith("betanalytix_Gamester_") and files[0][3] == [b["id"]]
    every, _ = service.build_exports(UID, "all")
    assert any("OddsHub" in f[0] for f in every) and any("Gamester" in f[0] for f in every)
    # /exportar game · /exportar Gamester oct · /exportar oddshub todo · a month is not a tipster
    assert export_args(UID, ["game"])[2]["id"] == other
    mode, month, tip, err = export_args(UID, ["Gamester", "oct"])
    assert mode == "month" and month.endswith("-10") and tip["id"] == other and not err
    assert export_args(UID, ["oddshub", "todo"])[:1] == ("all",)
    assert export_args(UID, ["nadie"])[3] and _parse_month("marathon") is None and _parse_month("marzo")
