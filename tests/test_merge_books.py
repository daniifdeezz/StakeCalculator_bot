"""Merging bets on one match placed at two bookmakers: each writes the
fixture its own way, some list the visitor first, and nothing that only
looks alike may be merged."""
import asyncio
import csv
import io

import pytest

from app import db, service, stats
from app.matching import fixture_orientation, same_team
from tests.test_flow import fake_extract, raw_bet

UID = 11


def over(line, book=None, event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe", **kw):
    b = raw_bet(event=event, home=home, away=away, market_type="TOTAL", market_raw="Más de %s" % line,
                selection="Más de %s" % line, team_side="over", line=line, home_handicap=None,
                odds=1.9, stake=10)
    b.update(kw)
    b["_book"] = book
    return b


def save(monkeypatch, bets, tipster="Pepe"):
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(UID, text="x"))
    ids = db.save_batch(UID, res["batch_id"], db.add_tipster(UID, tipster))
    return ids, service.auto_merge(UID, ids)


@pytest.mark.parametrize("x,y", [
    ("Atl. Madrid", "Atlético de Madrid"), ("Man Utd", "Manchester United"), ("PSG", "Paris Saint-Germain"),
    ("Paris SG", "Paris Saint Germain"), ("Getafe", "Getafe CF"), ("Bayern Munich", "Bayern München"),
    ("Sevilla", "Séville FC"), ("Olympique Lyonnais", "Lyon"), ("Barcelona B", "FC Barcelona II"),
    ("Real Madrid (W)", "Real Madrid Femenino"), ("España U21", "España Sub-21"),
])
def test_same_team_however_it_is_written(x, y):
    assert same_team(x, y) and same_team(y, x)


@pytest.mark.parametrize("x,y", [
    ("Real Madrid", "Real Sociedad"), ("Manchester United", "Manchester City"), ("Barcelona", "Barcelona B"),
    ("Real Madrid", "Real Madrid Femenino"), ("España", "España U21"), ("Atlético Madrid", "Athletic Club"),
    ("Bayern München", "1860 München"), ("Inter", "Getafe"), ("", "Getafe"),
])
def test_other_teams_stay_other_teams(x, y):
    assert not same_team(x, y) and not same_team(y, x)


def test_two_bookmakers_same_match_written_differently_merge(fresh_db, monkeypatch):
    ids, merged = save(monkeypatch, [
        over(2.5, "Betfair"),
        over(2.5, "Winamax", event="Real Madrid CF vs Getafe C.F.", home="Real Madrid CF", away="Getafe C.F.", odds=1.95),
    ])
    assert len(merged) == 1 and len(merged[0][2]) == 2
    g = db.get_group(UID, merged[0][0])
    assert g["stake"] == 20 and g["odds"] == pytest.approx(1.925)
    assert {b["bookmaker"] for b in db.bets_where(UID, "group_id=?", (g["id"],))} == {"Betfair", "Winamax"}
    # exported as one pick that says where each line was placed
    for b in db.bets_where(UID, "group_id=?", (g["id"],)):
        db.settle(UID, b["id"], "won")
    files, _ = service.build_exports(UID)
    rows = list(csv.DictReader(io.StringIO(files[0][1].decode()), delimiter=";"))
    assert len(rows) == 1 and "[Betfair]" in rows[0]["Comment"] and "[Winamax]" in rows[0]["Comment"]
    # one pick in the totals, each bookmaker with its own share
    rep = stats.report(UID)
    assert rep["total"]["n"] == 1 and rep["total"]["profit"] == pytest.approx(18.5)
    books = {b["name"]: b for b in rep["books"]}
    assert books["Betfair"]["profit"] == pytest.approx(9.0) and books["Winamax"]["profit"] == pytest.approx(9.5)


def test_a_later_bet_at_the_other_bookmaker_joins(fresh_db, monkeypatch):
    save(monkeypatch, [over(2.5, "Betfair")])
    _, merged = save(monkeypatch, [over(3.0, "Winamax", event="Real Madrid - Getafe CF", home="Real Madrid",
                                        away="Getafe CF", placed_at="2026-10-30 20:45")])
    assert len(merged) == 1 and merged[0][1] == "Más de 2.75"       # equal odds and stakes: an exact line


def test_lookalike_matches_are_not_merged(fresh_db, monkeypatch):
    _, merged = save(monkeypatch, [
        over(2.5, "Betfair"),
        over(2.5, "Winamax", event="Real Sociedad vs Getafe", home="Real Sociedad"),
        over(2.5, "Winamax", event="Real Madrid B vs Getafe B", home="Real Madrid B", away="Getafe B"),
        over(2.5, "Winamax", event="Real Madrid Femenino vs Getafe", home="Real Madrid Femenino"),
    ])
    assert merged == []


def test_opposite_sides_at_two_bookmakers_are_not_merged(fresh_db, monkeypatch):
    _, merged = save(monkeypatch, [over(2.5, "Betfair"),
                                   over(2.5, "Winamax", team_side="under", selection="Menos de 2.5")])
    assert merged == []


def win(team_side, book, event, home, away, **kw):
    b = raw_bet(event=event, home=home, away=away, sport="Basketball", market_type="MATCH_1X2",
                market_raw="Ganador", selection=home if team_side == "home" else away, team_side=team_side,
                home_handicap=None, odds=1.8, stake=10)
    b.update(kw)
    b["_book"] = book
    return b


def test_visitor_listed_first_at_one_bookmaker(fresh_db, monkeypatch):
    a = win("home", "Betfair", "Lakers vs Celtics", "Lakers", "Celtics")
    same_pick = win("away", "Winamax", "Boston Celtics vs LA Lakers", "Boston Celtics", "Lakers")
    assert fixture_orientation(a, same_pick) == -1
    _, merged = save(monkeypatch, [a, same_pick])
    assert len(merged) == 1                                # both back the Lakers


def test_swapped_teams_opposite_pick_is_not_merged(fresh_db, monkeypatch):
    a = win("home", "Betfair", "Lakers vs Celtics", "Lakers", "Celtics")
    other = win("home", "Winamax", "Celtics vs Lakers", "Celtics", "Lakers")      # backs the Celtics
    _, merged = save(monkeypatch, [a, other])
    assert merged == []


def test_swapped_teams_never_become_an_asian_line(fresh_db, monkeypatch):
    eh = raw_bet(stake=10, odds=2.1)                        # Real Madrid (-1) EH, home
    eh["_book"] = "Betfair"
    swapped = raw_bet(event="Getafe vs Real Madrid", home="Getafe", away="Real Madrid", team_side="away",
                      market_type="ASIAN_HANDICAP", line=-1.5, home_handicap=None,
                      selection="Real Madrid AH -1.5", market_raw="Real Madrid -1.5", stake=10, odds=2.1)
    swapped["_book"] = "Winamax"
    _, merged = save(monkeypatch, [eh, swapped])
    assert len(merged) == 1 and merged[0][3] == "position"


def test_join_by_hand_asks_before_joining_other_matches(fresh_db, monkeypatch):
    ids, merged = save(monkeypatch, [over(2.5, "Betfair", event="Alemania vs Francia", home="Alemania", away="Francia"),
                                     over(2.5, "Winamax", event="Allemagne vs France", home="Allemagne", away="France")])
    assert merged == []                                    # no rule knows Alemania = Allemagne
    with pytest.raises(service.DifferentMatch):
        service.make_group(UID, ids)
    gid, f, label = service.make_group(UID, ids, force=True)
    assert f.stake == 20 and db.get_group(UID, gid)["kind"] == "position"


def test_join_by_hand_same_match_two_wordings_needs_no_question(fresh_db, monkeypatch):
    ids, _ = save(monkeypatch, [over(2.5, "Betfair"),
                                over(3.5, "Winamax", event="R. Madrid - Getafe", home="R. Madrid", away="Getafe",
                                     team_side="under", selection="Menos de 3.5")])
    gid, f, label = service.make_group(UID, ids)             # different sides: only by hand
    assert f.stake == 20


def test_same_pick_same_stake_at_two_bookmakers_is_two_bets(fresh_db, monkeypatch):
    """The reference tells the bookmaker even without the extension's header."""
    betfair = over(2.5, None, ticket_id="O/14203801/0002512")
    winamax = over(2.5, None, ticket_id="6KUBLCMI / 2969427285", odds=1.91)
    ids, merged = save(monkeypatch, [betfair])
    assert db.get_bet(UID, ids[0])["bookmaker"] == "Betfair"
    monkeypatch.setattr(service, "extract", fake_extract([winamax]))
    res = asyncio.run(service.ingest(UID, images=[b"x"]))
    assert len(res["new"]) == 1 and db.get_bet(UID, res["new"][0])["bookmaker"] == "Winamax"
    # and a screenshot of the Winamax one without its reference is not taken for the Betfair bet
    again = over(2.5, None, odds=1.91)
    again["_book"] = "Winamax"
    monkeypatch.setattr(service, "extract", fake_extract([again]))
    res2 = asyncio.run(service.ingest(UID, text="BETTRACKER_CASA: Winamax\nx"))
    assert res2["new"] == [] and res2["dups"] == 1


def test_preview_clusters_across_wordings(fresh_db, monkeypatch):
    monkeypatch.setattr(service, "extract", fake_extract([
        over(2.5, "Betfair"), over(3.0, "Winamax", event="Real Madrid CF - Getafe", home="Real Madrid CF"),
        over(2.5, "Winamax", event="Real Sociedad vs Getafe", home="Real Sociedad")]))
    res = asyncio.run(service.ingest(UID, text="x"))
    assert sorted(len(c) for c in service.preview_clusters(UID, res["new"])) == [1, 2]
