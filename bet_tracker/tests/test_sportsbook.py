"""OddsHub lists Betfair as 'Betfair ES' and as 'Betfair Sportsbook' (its
links open the event): one Betfair account for the tracker."""
from app import db, oddshub, service
from app.betlogic import canonical_book

UID = 7
HEAD = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
ROW = ("2026-12-11T18:15:17.045Z,Basketball,Spain - Liga ACB,Basquet Girona v CB San Pablo Burgos,"
       "Totals,over,180.5,{book},2.45,1.5,won,2.18,2.52,-2.91\n")


def test_sportsbook_is_betfair():
    assert oddshub._bookmaker("Betfair Sportsbook") == "Betfair"
    assert oddshub._bookmaker("Betfair ES") == "Betfair"
    assert oddshub._bookmaker("PokerStars ES") == "PokerStars"
    assert canonical_book("Betfair Sportsbook") == "Betfair"


def test_import_and_old_rows(fresh_db):
    service.import_oddshub(UID, HEAD + ROW.format(book="Betfair Sportsbook"))
    assert {b["bookmaker"] for b in db.bets_where(UID)} == {"Betfair"}
    with db.conn() as c:                               # stored by older code
        c.execute("UPDATE bets SET bookmaker='Betfair Sportsbook' WHERE user_id=?", (UID,))
    assert service.fix_sportsbook_names() == 1
    assert {b["bookmaker"] for b in db.bets_where(UID)} == {"Betfair"}
