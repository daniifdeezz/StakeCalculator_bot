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
    # OddsHub writes the home side's line: "away 12.5" is PAOK -12.5 (the favourite away)
    assert spread["selection"] == "PAOK BC -12.5" and spread["line"] == -12.5


def test_import_is_remembered_not_kept_and_twice_adds_nothing(fresh_db):
    r = service.import_oddshub(UID, CSV)
    assert r["rows"] == 16 and len(r["new"]) == 16 and r["dups"] == 0
    assert db.bets_where(UID, "state='saved'") == []                    # tracked in OddsHub, not here
    kept = db.bets_where(UID, "state='oddshub'")
    assert len(kept) == 16
    b = next(x for x in kept if x["selection"].startswith("Pelle Larsson"))
    assert db.find_existing(UID, b)["id"] == b["id"]                    # a pasted history recognises it
    assert service.build_exports(UID, "all")[0] == []
    from app import stats
    assert stats.report(UID)["total"]["n"] == 0
    again = service.import_oddshub(UID, CSV)
    assert again["new"] == [] and again["dups"] == 16
    assert len(db.bets_where(UID, "state='oddshub'")) == 16


def test_pending_then_settled(fresh_db):
    pending = CSV.replace(",won,2.80,", ",pending,,", 1)
    service.import_oddshub(UID, pending)
    b = next(x for x in db.bets_where(UID) if x["selection"].startswith("Pelle Larsson"))
    assert b["status"] == "pending"
    r = service.import_oddshub(UID, CSV)
    assert len(r["updated"]) == 1 and db.get_bet(UID, b["id"])["status"] == "won"


def test_export_one_tipster(fresh_db):
    from app.bot import export_args, _parse_month
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    gam, bal = db.add_tipster(UID, "Gamester"), db.add_tipster(UID, "BetAlert")
    ids = {}
    for tid, ev in ((gam, "Betis vs Sevilla"), (bal, "Lakers vs Celtics")):
        h, a = ev.split(" vs ")
        bid = db.insert_bet(UID, db.new_batch(UID, "t"), clean_extracted(raw_bet(
            event=ev, home=h, away=a, status="won", payout=18.5, placed_at="2026-11-20 12:00")))
        db.save_batch(UID, db.get_bet(UID, bid)["batch_id"], tid)
        ids[tid] = bid
    files, _ = service.build_exports(UID, "all", tipster_id=gam)
    assert len(files) == 1 and files[0][0].startswith("betanalytix_Gamester_") and files[0][3] == [ids[gam]]
    assert len(service.build_exports(UID, "all")[0]) == 2
    # /exportar game · /exportar Gamester oct · /exportar betalert todo · a month is not a tipster
    assert export_args(UID, ["game"])[2]["id"] == gam
    mode, month, tip, err = export_args(UID, ["Gamester", "oct"])
    assert mode == "month" and month.endswith("-10") and tip["id"] == gam and not err
    assert export_args(UID, ["betalert", "todo"])[:1] == ("all",)
    assert export_args(UID, ["nadie"])[3] and _parse_month("marathon") is None and _parse_month("marzo")


def test_bets_saved_as_oddshub_before_stop_being_kept(fresh_db):
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    oh = db.add_tipster(UID, "OddsHub")
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), clean_extracted(raw_bet()))
    with db.conn() as c:                                              # as an older version saved it
        c.execute("UPDATE bets SET state='saved', tipster_id=? WHERE id=?", (oh, bid))
    db.init()
    assert db.get_bet(UID, bid)["state"] == "oddshub"
    db.discard(UID, [bid])
    db.restore(UID, bid)
    assert db.get_bet(UID, bid)["state"] == "oddshub"


BRONCOS = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
           "2026-12-02T20:41:10.363Z,Ice Hockey,Alps Hockey League,WSV Broncos v EK Zeller Eisbaren,ML,home,,"
           "Winamax ES,3.35,1.87,won,4.39,2.52,18.37\n")


def test_recheck_finds_a_bet_named_otherwise_and_without_side(fresh_db):
    """Winamax: 'Broncos' in 'Wipptal Broncos Weihenstephan vs EK Die Zeller
    Eisbären', no side read; OddsHub: 'WSV Broncos v EK Zeller Eisbaren', home."""
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    service.import_oddshub(UID, BRONCOS)
    b = clean_extracted(raw_bet(placed_at="2026-12-02 21:41", sport="Ice hockey", event="Wipptal Broncos Weihenstephan vs EK Die Zeller Eisbären",
                                home="Wipptal Broncos Weihenstephan", away="EK Die Zeller Eisbären", market_raw="Broncos",
                                market_type="OTHER", selection="Broncos", team_side=None, home_handicap=None,
                                odds=3.35, stake=11.2, status="won", payout=37.52))
    b["bookmaker"] = "Winamax"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    assert service.recheck_oddshub(UID) == [bid]
    assert db.get_bet(UID, bid)["state"] == "oddshub"
    assert service.recheck_oddshub(UID) == []


NAVA = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
        "2026-12-17T19:34:00.000Z,Handball,Spain,BM Nava v Eon Horneo Alicante,Draw No Bet,home,,Speedybet ES,2.45,1,won,1.45,2.3,1\n")


def test_speedybet_read_as_paf_is_oddshubs_speedybet_bet(fresh_db):
    """Speedybet's history reads like Paf's: OddsHub (which knows the casa)
    still finds it, and the bet takes OddsHub's casa."""
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    service.import_oddshub(UID, NAVA)
    b = clean_extracted(raw_bet(placed_at="2026-12-17 20:35", sport="Handball", event="Viveros Herol Bm. Nava vs Eon Horneo Alicante",
                                home="Viveros Herol Bm. Nava", away="Eon Horneo Alicante", market_raw="Empate no válido",
                                market_type="DNB", selection="Viveros Herol Bm. Nava", team_side="home", home_handicap=None,
                                odds=2.45, stake=6.89, status="won", payout=16.88))
    b["bookmaker"] = "Paf"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    assert service.recheck_oddshub(UID) == [bid]
    assert db.get_bet(UID, bid)["bookmaker"] == "Speedybet ES" or db.get_bet(UID, bid)["bookmaker"].startswith("Speedybet")
    # another casa is still another bet
    b2 = dict(b, bookmaker="Winamax")
    assert not db.find_unit_twin(UID, b2, db.OUTSIDE)


def test_same_pick_at_two_casas_both_are_oddshubs(fresh_db):
    """The same pick placed at Paf and at Speedybet; OddsHub tracked one (one casa
    per bet): its twin is the bet at its casa, and the other one is the same
    pick, OddsHub's too, keeping its own casa."""
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    service.import_oddshub(UID, NAVA)
    ids = []
    for book, odds in (("Paf", 2.35), ("Speedybet", 2.45)):
        b = clean_extracted(raw_bet(placed_at="2026-12-17 20:35", sport="Handball", event="BM Nava vs Eon Horneo Alicante",
                                    home="BM Nava", away="Eon Horneo Alicante", market_raw="Empate no válido",
                                    market_type="DNB", selection="BM Nava", team_side="home", home_handicap=None,
                                    odds=odds, stake=5, status="won", payout=5 * odds))
        b["bookmaker"] = book
        ids.append(db.insert_bet(UID, db.new_batch(UID, "t" + book), b))
    assert sorted(service.recheck_oddshub(UID)) == sorted(ids)
    assert db.get_bet(UID, ids[0])["state"] == "oddshub" and db.get_bet(UID, ids[0])["bookmaker"] == "Paf"
    assert db.get_bet(UID, ids[1])["bookmaker"] == "Speedybet"


def test_same_pick_at_another_casa_read_later_is_oddshubs(fresh_db, monkeypatch):
    """Read from the second casa's history after OddsHub's bet is known: OddsHub's
    at once. Another pick of the match (the other side) is still asked."""
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    from tests.test_flow import fake_extract
    service.import_oddshub(UID, HULL)
    one = dict(placed_at="2026-12-18 13:40", sport="Football", event="Manchester City FC vs Hull City",
               home="Manchester City FC", away="Hull City", market_raw="Tarjetas Hull City", market_type="TEAM_TOTAL",
               selection="Hull City Menos de 2.5 tarjetas", team_side="under", line=2.5, home_handicap=None,
               odds=2.3, stake=10, status="lost", payout=0, bookmaker="Winamax")
    one = raw_bet(**one)
    other = dict(one, selection="Hull City Más de 2.5 tarjetas", team_side="over", odds=1.6)
    import asyncio
    monkeypatch.setattr(service, "extract", fake_extract([one, other]))
    r = asyncio.run(service.ingest(UID, text="historial"))
    assert r["oh_dups"] == 1 and len(r["new"]) == 1
    assert db.get_bet(UID, r["new"][0])["team_side"] == "over"


HULL = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
        "2026-12-18T12:32:55.685Z,Football,England - Premier League,Manchester City v Hull City,Bookings Totals Away,"
        "under,2.5,PokerStars ES,2.4,2,lost,-2.00,1.793,25.65\n")


def test_a_teams_cards_read_with_the_team_as_its_side(fresh_db):
    """PokerStars' "Hull City Menos de 2.5 tarjetas" read with side "away" (or
    none), under a market saying "Más/Menos": OddsHub's away bookings, under."""
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    service.import_oddshub(UID, HULL)
    ids = []
    for side, raw in (("away", "Hull City - Total de tarjetas Más/Menos"), (None, "Tarjetas Hull City")):
        b = clean_extracted(raw_bet(placed_at="2026-12-18 13:32", sport="Football", event="Manchester City FC vs Hull City",
                                    home="Manchester City FC", away="Hull City", market_raw=raw, market_type="TEAM_TOTAL",
                                    selection="Hull City Menos de 2.5 tarjetas", team_side=side, line=2.5, home_handicap=None,
                                    odds=2.4, stake=16, status="lost", payout=0))
        b["bookmaker"] = "PokerStars"
        d = db.get_bet(UID, db.insert_bet(UID, db.new_batch(UID, "t%s" % side), b))
        assert db.find_unit_twin(UID, d, db.OUTSIDE), side
        # más is not menos
        assert not db.find_unit_twin(UID, dict(d, selection="Hull City Más de 2.5 tarjetas", team_side="over"), db.OUTSIDE)


def test_halves_teams_and_winter_sports(fresh_db):
    """"Totals HT" passed for the whole match, "Team Total Home" lost its team and skiing was «Other»;
    what an earlier export left so is put right when the export is sent again."""
    from app import db, oddshub, service
    head = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
    rows = ("2026-12-05T10:00:00.000Z,Football,X,Alpha FC v Beta FC,Totals HT,over,1.5,Paf ES,2.1,1,lost,-1,2,1\n"
            "2026-12-05T10:00:00.000Z,Football,X,Alpha FC v Beta FC,Team Total Home,over,1.5,Paf ES,1.8,1,lost,-1,2,1\n"
            "2026-12-05T10:00:00.000Z,Winter,Alpine Skiing - Val Gardena,Ana Ski v Eva Nieve,ML,home,,Paf ES,1.9,1,won,0.9,2,1\n")
    a, b, c = oddshub.parse(head + rows)
    assert (a["market_type"], a["selection"]) == ("OTHER", "Totals HT: over 1.5")
    assert (b["market_type"], b["selection"]) == ("TEAM_TOTAL", "Alpha FC Más de 1.5") and c["sport"] == "Winter sports"
    service.import_oddshub(UID, head + rows)
    ids = [x["id"] for x in db.bets_where(UID)]
    db.update_bet(UID, ids[0], market_type="TOTAL", selection="Más de 1.5", dedup_key="x")
    db.update_bet(UID, ids[1], selection="Más de 1.5")
    db.update_bet(UID, ids[2], sport="Other")
    r = service.import_oddshub(UID, head + rows)
    got = db.bets_where(UID)
    assert r["new"] == [] and [x["id"] for x in got] == ids
    assert [x["selection"] for x in got][:2] == ["Totals HT: over 1.5", "Alpha FC Más de 1.5"] and got[2]["sport"] == "Winter sports"


def test_double_chance_is_its_own_market():
    from app.oddshub import _pick
    for s, side, say in (("1X", "home_draw", "Lazio o empate"), ("home/draw", "home_draw", "Lazio o empate"), ("Draw or Away", "draw_away", "Roma o empate"),
                         ("Lazio or Draw", "home_draw", "Lazio o empate"), ("12", "home_away", "Lazio o Roma")):
        assert _pick("Double Chance", s, None, "Lazio", "Roma") == ("DOUBLE_CHANCE", side, say, None)
    assert _pick("1st Half Double Chance", "1X", None, "Lazio", "Roma")[0] == "OTHER"
    assert _pick("Double Chance", "?", None, "Lazio", "Roma")[0] == "OTHER"
