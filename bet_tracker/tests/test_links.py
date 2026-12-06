import pytest
"""Links between bets and picks through what you do: the same bet at two
bookmakers, picks arriving late, changing a bet, deleting a pick; and the
readings they depend on (line alerts, OddsHub exports, dates)."""

from app import db, oddshub, picks, service
from app.betlogic import clean_extracted, dedup_key, parse_date
from tests.test_flow import raw_bet
from tests.test_picks import GAMESTER, SHOTS_BET, UID, draft, pick, sugg

WIN = {"home": "FC Barcelona", "away": "Atl. Madrid", "market": "Ganador: Barcelona", "line": None, "odds": 2.1,
       "sport": "Football", "date": None}
WIN_BET = dict(SHOTS_BET, market_raw="1X2", market_type="MATCH_1X2", selection="Barcelona", team_side="home",
               line=None, odds=2.1)


def saved(b, tipster):
    tid = picks.tipster_named(UID, tipster)
    db.save_batch(UID, b["batch_id"], tid, only_bet=b["id"])
    return tid


def test_the_same_bet_at_two_bookmakers_is_not_a_doubt(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", WIN)
    a = draft(**WIN_BET)
    b = draft(**dict(WIN_BET, placed_at="2026-12-02 15:42", odds=2.05))
    got = picks.suggestions(UID, [a, b])
    assert all(got[x["id"]]["sure"] and got[x["id"]]["pick_id"] == pid for x in (a, b))


def test_two_picks_two_bets_each_its_own(fresh_db):
    over = pick("BetAlert", "Prelive Hard", "2026-12-02 15:00", dict(GAMESTER, market="Over 2.5", line=2.5))
    under = pick("BetAlert", "Prelive Hard", "2026-12-02 19:00", dict(GAMESTER, market="Under 2.5", line=2.5))
    a = draft(**dict(SHOTS_BET, market_raw="Total goles", selection="Más de 2.5", team_side="over", line=2.5,
                     placed_at="2026-12-02 15:05"))
    b = draft(**dict(SHOTS_BET, market_raw="Total goles", selection="Menos de 2.5", team_side="under", line=2.5,
                     placed_at="2026-12-02 19:03"))
    got = picks.suggestions(UID, [a, b])
    assert got[a["id"]]["sure"] and got[a["id"]]["pick_id"] == over
    assert got[b["id"]]["sure"] and got[b["id"]]["pick_id"] == under


def test_a_late_pick_offers_only_the_bets_it_explains(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", WIN)
    b = draft(**WIN_BET)
    saved(b, "Betinum")
    other = pick("Gamester", "GAMESTER🦈", "2026-12-03 18:00", {"home": "LA Lakers", "away": "Boston Celtics",
                 "market": "Over 225.5", "line": 225.5, "odds": 1.9, "sport": "Basketball", "date": None})
    assert picks.late_link(UID, [other]) == ([], None)


def test_saved_bet_gets_its_own_tipsters_pick(fresh_db):
    pick("Betinum", "Betinum", "2026-12-02 15:20", dict(GAMESTER, market="Más de 2.5", line=2.5))
    own = pick("BetAlert", "Prelive Hard", "2026-12-02 15:22", dict(GAMESTER, market="Más de 2.75", line=2.75))
    b = draft(**dict(SHOTS_BET, market_raw="Total goles", selection="Más de 2.5", team_side="over", line=2.5))
    saved(b, "BetAlert")
    picks.stamp(UID, [b["id"]])
    assert db.get_bet(UID, b["id"])["pick_id"] == own


def test_changing_the_tipster_drops_the_old_pick(fresh_db):
    pick("BetAlert", "Divergence LIVE Hard", "2026-12-02 15:22", GAMESTER)
    b = draft(**SHOTS_BET)
    saved(b, "BetAlert")
    picks.stamp(UID, [b["id"]])
    assert db.get_bet(UID, b["id"])["pick_id"]
    service.set_tipster(UID, b["id"], picks.tipster_named(UID, "Gamester"))
    b = db.get_bet(UID, b["id"])
    assert b["pick_id"] is None and b["channel"] is None


def test_deleting_a_pick_unlinks_its_bets(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    b = draft(**SHOTS_BET)
    saved(b, "Gamester")
    picks.stamp(UID, [b["id"]])
    assert db.get_bet(UID, b["id"])["pick_id"] == pid
    db.delete_pick(UID, pid)
    assert db.get_bet(UID, b["id"])["pick_id"] is None


def test_editing_the_match_reads_its_teams_again(fresh_db):
    b = draft(**SHOTS_BET)
    db.update_bet(UID, b["id"], event="Real Betis vs Sevilla")
    service.bet_edited(UID, b["id"], {"event"})
    b = db.get_bet(UID, b["id"])
    assert (b["home"], b["away"]) == ("Real Betis", "Sevilla")


def test_wrong_links_of_another_match_are_cleaned(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", dict(GAMESTER, home="LA Lakers", away="Boston Celtics"))
    b = draft(**SHOTS_BET)
    saved(b, "Gamester")
    db.update_bet(UID, b["id"], pick_id=pid)
    assert picks.unlink_wrong_picks() == 1 and db.get_bet(UID, b["id"])["pick_id"] is None


# ── readings ─────────────────────────────────────────────────────────────

def test_odds_alerts_are_not_line_alerts():
    text = "BET365 Drops\nHome win (2.10) Bet365\nPinnacle (1.95)\nΔ 7%"
    p = picks.fix_divergence({"market": "Home win", "odds": 2.1, "line": None}, text)
    assert p["odds"] == 2.1 and p["line"] is None


def test_line_alert_with_two_blocks_uses_the_picks_own():
    text = "Total Over (3.0) Bet365\nPinnacle (4.25)\nΔ 1.25\n\nHome Spread (-3.5) Bet365\nPinnacle (-5.5)\nΔ 2.0"
    p = picks.fix_divergence({"market": "Home Spread", "odds": -5.5, "line": None}, text)
    assert p["line"] == -3.5 and p["odds"] is None


def test_kickoff_days_ahead_keeps_its_year():
    from datetime import datetime
    b = clean_extracted(raw_bet(placed_at="2026-12-03 10:00", kickoff="2026-12-10 21:00"), now=datetime(2026, 12, 3, 12))
    assert b["kickoff"] == "2026-12-10 21:00"


def test_winamax_seconds():
    assert parse_date("01/11/2026 01:30:59")[0] == "2026-11-01 01:30"


def test_minus_zero_is_zero():
    a = clean_extracted(raw_bet(line="-0", market_type="ASIAN_HANDICAP", home_handicap=None))
    b = clean_extracted(raw_bet(line=0, market_type="ASIAN_HANDICAP", home_handicap=None))
    assert dedup_key(a) == dedup_key(b)


HEAD = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"


def test_oddshub_markets_with_a_part_or_a_stat_are_their_own():
    rows = oddshub.parse(HEAD + "2026-12-02T14:00:00.000Z,Football,X,Alpha v Beta,1st Half Totals,over,0.5,Betfair,1.5,1,pending,,,\n"
                                "2026-12-02T14:00:00.000Z,Football,X,Alpha v Beta,Total Goals,over,2.5,Betfair,1.9,1,pending,,,\n"
                                "2026-12-02T14:00:00.000Z,Football,X,Alpha v Beta,Spread,away,0,Betfair,1.9,1,pending,,,\n")
    assert rows[0]["market_type"] == "OTHER" and rows[0]["line"] == 0.5
    assert rows[1]["market_type"] == "TOTAL" and rows[1]["line"] == 2.5
    assert str(rows[2]["line"]) == "0.0"


def test_oddshub_row_with_an_extra_comma_does_not_stop_the_import():
    rows = oddshub.parse(HEAD + "2026-12-02T14:00:00.000Z,Football,X,Alpha v Beta,ML,home,,Betfair,1.5,1,pending,,,,extra\n")
    assert len(rows) == 1


def test_oddshub_team_total_claims_only_its_teams_bet(fresh_db):
    b = draft(**dict(raw_bet(event="Alpha FC vs Beta FC", home="Alpha FC", away="Beta FC", market_raw="Goles de Beta FC",
                             market_type="TEAM_TOTAL", selection="Beta FC Más de 1.5", team_side="over", line=1.5,
                             home_handicap=None, odds=1.9, placed_at="2026-12-02 15:00", ticket_id=None,
                             bookmaker="Betfair")))
    service.import_oddshub(UID, HEAD + "2026-12-02T14:00:00.000Z,Football,X,Alpha FC v Beta FC,Team Totals,home over,1.5,"
                                      "Betfair,1.9,1,pending,,,\n")
    assert db.get_bet(UID, b["id"])["state"] == "draft"


def _ps_cards(raw, sel, line, odds=2.4):
    return draft(**dict(raw_bet(event="Chelsea FC vs Liverpool FC", home="Chelsea FC", away="Liverpool FC", market_raw=raw,
                                market_type="OTHER", selection=sel, team_side="over", line=line, home_handicap=None,
                                odds=odds, placed_at="2026-12-04 14:45", ticket_id="ES01FQJJJFKRQ46EBUOX",
                                bookmaker="PokerStars")))


def _oh_cards(market, sel, line, odds=2.4):
    return HEAD + "2026-12-04T13:44:00.000Z,Football,Premier League,Chelsea FC v Liverpool FC,%s,%s,%s,PokerStars ES,%s,1.3,won,1.82,,\n" \
        % (market, sel, line, odds)


TEAM_CARDS = ("EQUIPO 2: MÁS/MENOS DE 2.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)", "Liverpool FC Más de 2.5 tarjetas", 2.5)


@pytest.mark.parametrize("market,sel", [("Bookings Totals Away", "over"), ("Bookings Totals", "away over")])
def test_oddshub_bookings_away_claims_the_team_named_by_the_bookmaker(fresh_db, market, sel):
    """OddsHub says «Bookings Totals Away», PokerStars names the team: the same bet."""
    b = _ps_cards(*TEAM_CARDS)
    service.import_oddshub(UID, _oh_cards(market, sel, 2.5))
    assert db.get_bet(UID, b["id"])["state"] != "draft"


def test_oddshub_bookings_of_the_other_team_or_the_match_is_another_bet(fresh_db):
    b = _ps_cards(*TEAM_CARDS)
    service.import_oddshub(UID, _oh_cards("Bookings Totals Home", "over", 2.5))
    service.import_oddshub(UID, _oh_cards("Bookings Totals", "over", 2.5))
    assert db.get_bet(UID, b["id"])["state"] == "draft"
    m = _ps_cards("MÁS/MENOS DE 4.5 PUNTOS POR TARJETAS (MÁX. 2 POR JUGADOR)", "Más de 4.5 tarjetas", 4.5, odds=1.9)
    service.import_oddshub(UID, _oh_cards("Bookings Totals Away", "over", 4.5, odds=1.9))
    assert db.get_bet(UID, m["id"])["state"] == "draft"
    service.import_oddshub(UID, _oh_cards("Bookings Totals", "over", 4.5, odds=1.9))
    assert db.get_bet(UID, m["id"])["state"] != "draft"


def test_a_pick_placed_in_two_bets_is_oddshubs_twice(fresh_db):
    """6,70 € and then 2,30 € on the same pick (the bookmaker's limit): OddsHub
    tracks it once, both are its. Another team's cards are not."""
    raw, _, _ = TEAM_CARDS
    def ps(ticket, at, stake, sel="Liverpool FC Menos de 1.5 tarjetas", raw_=raw):
        return draft(**dict(raw_bet(event="Chelsea FC vs Liverpool FC", home="Chelsea FC", away="Liverpool FC",
                                    market_raw=raw_.replace("2.5", "1.5"), market_type="OTHER", selection=sel,
                                    team_side="under", line=1.5, home_handicap=None, odds=2.3, stake=stake,
                                    placed_at=at, ticket_id=ticket, bookmaker="PokerStars")))
    big = ps("ES01FQJPFTFKMVHUBDQN", "2026-12-04 20:13", 6.7)
    top = ps("ES01FQJPFFECMZGIA4GN", "2026-12-04 20:12", 2.3)
    other = ps("ES01FQJPFFECMZGIA4GX", "2026-12-04 20:14", 5, sel="Chelsea FC Menos de 1.5 tarjetas",
               raw_=raw.replace("EQUIPO 2", "EQUIPO 1"))
    service.import_oddshub(UID, HEAD + "2026-12-04T19:13:00.000Z,Football,PL,Chelsea FC v Liverpool FC,Bookings Totals Away,"
                                      "under,1.5,PokerStars ES,2.3,0.9,won,1.17,,\n")
    B, T = db.get_bet(UID, big["id"]), db.get_bet(UID, top["id"])
    assert B["state"] != "draft"
    assert T["state"] != "draft"
    assert db.get_bet(UID, other["id"])["state"] == "draft"
