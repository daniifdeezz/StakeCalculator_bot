"""Team names that don't tell: a missing women's mark is tolerated, the AI
settles the rest (searching the web) and what it isn't sure of waits in the
Dudas tab, where your answer is remembered."""
import asyncio
from datetime import timedelta

from app import db, doubts, extract, picks, service
from app.betlogic import clean_extracted
from app.matching import loose_orientation, loose_same_team
from tests.test_flow import raw_bet

UID = 13
HEAD = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
KELTERN = ('2026-12-02T18:39:06.879Z,Basketball,"International - EuroCup, Women, Group K",'
           'Uni Girona Cb v Stars Keltern,Spread,away,-20.5,Winamax ES,1.92,2,lost,-2,1.90,1.05\n')
UNICS = ('2026-12-03T17:10:00.000Z,Basketball,Russia - VTB,Krasnodar v Unics Kazan,'
         'Spread,away,4.5,Winamax ES,1.90,2,won,1.8,1.88,1.06\n')  # the home side's line: Unics -4.5


def winamax(**kw):
    b = clean_extracted(raw_bet(**kw))
    b["bookmaker"] = "Winamax"
    return db.insert_bet(UID, db.new_batch(UID, "t"), b)


def unics_draft():
    return winamax(placed_at="2026-12-03 18:11", sport="Basketball", event="Lokomotiv Kuban vs Unics Kazan",
                   home="Lokomotiv Kuban", away="Unics Kazan", market_raw="Hándicap - Unics Kazan -4.5",
                   market_type="ASIAN_HANDICAP", selection="Unics Kazan -4.5", team_side="away", line=-4.5,
                   home_handicap=None, odds=1.88, stake=12, status="won", payout=22.56)


def fake_ai(monkeypatch, answer):
    asked = []

    async def same_teams(pairs):
        asked.extend(pairs)
        return {i: answer for i in range(len(pairs))}
    monkeypatch.setattr(extract, "same_teams", same_teams)
    return asked


def test_a_missing_womens_mark_is_the_same_team():
    assert loose_same_team("Stars Keltern", "Rutronik Stars Keltern (F)")
    assert loose_orientation({"event": "Uni Girona Cb v Stars Keltern"},
                             {"event": "Spar Uni Girona (F) vs Rutronik Stars Keltern (F)"}) == 1
    # reserves are always written: other teams
    assert not loose_same_team("Barcelona", "Barcelona B") and not loose_same_team("Ajax", "Jong Ajax")


def test_keltern_draft_goes_to_its_oddshub_row(fresh_db):
    service.import_oddshub(UID, HEAD + KELTERN)
    bid = winamax(placed_at="2026-12-02 19:38", sport="Basketball", event="Spar Uni Girona (F) vs Rutronik Stars Keltern (F)",
                  home="Spar Uni Girona (F)", away="Rutronik Stars Keltern (F)",
                  market_raw="Hándicap - Rutronik Stars Keltern (F) +20.5", market_type="ASIAN_HANDICAP",
                  selection="Rutronik Stars Keltern (F) +20.5", team_side="away", line=20.5, home_handicap=None,
                  odds=1.86, stake=12, status="lost", payout=0)
    assert service.recheck_oddshub(UID) == [bid]


def test_the_ai_settles_a_name_and_the_bet_is_saved(fresh_db, monkeypatch):
    service.import_oddshub(UID, HEAD + UNICS)
    bid = unics_draft()
    assert service.recheck_oddshub(UID) == []          # 'Lokomotiv Kuban' / 'Krasnodar': the names don't tell
    found = doubts.find(UID)
    assert [(f["kind"], f["bet"]["id"], f["pairs"]) for f in found] == [("oddshub", bid, [("Lokomotiv Kuban", "Krasnodar")])]
    asked = fake_ai(monkeypatch, (1, "Lokomotiv Kuban juega en Krasnodar"))
    r = asyncio.run(doubts.check(UID))
    assert r["asked"] == 1 and r["saved"] == [bid] and r["left"] == 0
    assert asked[0]["date"] == "2026-12-03" and asked[0]["sport"] == "Basketball"
    assert db.get_bet(UID, bid)["state"] == "oddshub"
    assert loose_same_team("Krasnodar", "Lokomotiv Kuban")             # remembered
    assert asyncio.run(doubts.check(UID))["asked"] == 0


def test_unsure_waits_in_the_tab_and_you_decide(fresh_db, monkeypatch):
    service.import_oddshub(UID, HEAD + UNICS)
    bid = unics_draft()
    fake_ai(monkeypatch, (None, "No encuentro el partido"))
    r = asyncio.run(doubts.check(UID))
    assert r["asked"] == 1 and r["saved"] == [] and r["left"] == 1
    v = doubts.view(UID)
    assert v[0]["names"][0]["why"] == "No encuentro el partido" and v[0]["other"]["who"] == "OddsHub"
    assert asyncio.run(doubts.check(UID))["asked"] == 0   # not asked again the same day
    twin = v[0]["other"]["id"]
    assert doubts.answer(UID, bid, "oddshub", twin, True) == [bid]
    assert db.get_bet(UID, bid)["state"] == "oddshub" and doubts.find(UID) == []
    assert db.team_name("Krasnodar", "Lokomotiv Kuban")["source"] == "user"
    # what you said is never overwritten by the AI
    db.set_team_name("Krasnodar", "Lokomotiv Kuban", 0, "ai", "otro club")
    assert db.team_name("Krasnodar", "Lokomotiv Kuban")["same"] == 1


def test_no_is_remembered_for_that_bet(fresh_db, monkeypatch):
    service.import_oddshub(UID, HEAD + UNICS)
    bid = unics_draft()
    twin = doubts.find(UID)[0]["other"]["id"]
    assert doubts.answer(UID, bid, "oddshub", twin, False) == []
    assert doubts.find(UID) == [] and db.get_bet(UID, bid)["state"] == "draft"


def test_the_ai_saying_no_drops_the_doubt(fresh_db, monkeypatch):
    service.import_oddshub(UID, HEAD + UNICS)
    bid = unics_draft()
    fake_ai(monkeypatch, (0, "Son dos clubes distintos"))
    r = asyncio.run(doubts.check(UID))
    assert r["saved"] == [] and r["left"] == 0 and db.get_bet(UID, bid)["state"] == "draft"


def test_a_pick_named_otherwise_is_a_doubt(fresh_db, monkeypatch):
    tid = picks.tipster_named(UID, "Gamester")
    # 30 hours before: more than a day, so one team alike is not enough on its own
    pid = db.add_pick(UID, tipster_id=tid, channel="Gamester", posted_at="2026-12-02 12:00", sport="Basketball",
                      home="Krasnodar", away="Unics Kazan", event="Krasnodar vs Unics Kazan",
                      market="Unics Kazan -4.5", line=-4.5, odds=1.90, text="Krasnodar vs Unics Kazan\nUnics -4.5 @1.90")
    bid = unics_draft()
    assert picks.suggestions(UID, [db.get_bet(UID, bid)]) == {}
    found = doubts.find(UID)
    assert [(f["kind"], f["other"]["id"]) for f in found] == [("pick", pid)]
    fake_ai(monkeypatch, (1, "Mismo club"))
    r = asyncio.run(doubts.check(UID))
    assert r["saved"] == [bid]
    b = db.get_bet(UID, bid)
    assert b["state"] == "saved" and b["tipster_id"] == tid and b["pick_id"] == pid


def test_web_tab(fresh_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import web
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    c.get(web.login_link(UID).replace("https://example.up.railway.app", ""), follow_redirects=False)
    service.import_oddshub(UID, HEAD + UNICS)
    bid = unics_draft()
    r = c.get("/api/doubts").json()
    assert r["unasked"] == 1 and r["doubts"][0]["bet"]["id"] == bid
    assert c.get("/api/drafts").json()["doubts"] == 1
    fake_ai(monkeypatch, (None, "No lo sé"))
    r = c.post("/api/doubts/check", headers={"X-BT": "1"}).json()
    assert r["asked"] == 1 and r["saved"] == 0 and len(r["doubts"]) == 1
    twin = r["doubts"][0]["other"]["id"]
    r = c.post("/api/doubts/answer", headers={"X-BT": "1"},
               json={"kind": "oddshub", "bet_id": bid, "other_id": twin, "same": True}).json()
    assert r["saved"] == 1 and r["doubts"] == []


GERMANY = ('2026-12-03T11:14:44.475Z,Football,"International - International Friendly Games, Women",Germany v Peru,'
           'Totals,over,4.5,Betfair ES,2.35,0.84,won,1.13,1.615,45.51\n')
BETFAIR_GERMANY = """BETTRACKER_CASA: Betfair

Ganada
Simple @ 2.35
Más 4,5 Goles
Cantidad apostada
5,04 €
Devoluciones
11,84 €
Germany (W) - Peru (W)
ID de Apuesta
O/14203801/0002790
Realizada
3 de diciembre de 2026 a las 12:14
Asentadas
4 de diciembre de 2026 a las 23:26
"""


def test_betfair_placed_date_is_the_printed_one(fresh_db, monkeypatch):
    """The reader took Betfair's "Asentadas" (settled, 4/12 23:26) for when the
    bet was placed: the page's "Realizada" (3/12 12:14) wins, and the bet
    meets its OddsHub row."""
    from tests.test_flow import fake_extract
    service.import_oddshub(UID, HEAD + GERMANY)
    assert service.printed_placed(BETFAIR_GERMANY) == {"O/14203801/0002790": "2026-12-03 12:14"}
    read = raw_bet(placed_at="2026-12-04 23:26", event="Germany (W) vs Peru (W)", home="Germany (W)", away="Peru (W)",
                   market_raw="Total de goles - Más/menos de 4,5", market_type="TOTAL", selection="Más 4,5 Goles",
                   team_side="over", line=4.5, home_handicap=None, odds=2.35, stake=5.04, status="won", payout=11.84,
                   ticket_id="O/14203801/0002790", bookmaker="Betfair")
    monkeypatch.setattr(service, "extract", fake_extract([read]))
    asyncio.run(service.ingest(UID, text=BETFAIR_GERMANY))
    # with the right date it is its OddsHub row: no draft left waiting
    rows = db.bets_where(UID, "1=1")
    assert len(rows) == 1 and rows[0]["placed_at"] == "2026-12-03 12:14" and rows[0]["bookmaker"] == "Betfair"
    assert db.bets_where(UID, "state='draft'") == []


def test_a_team_total_oddshub_tracked_as_the_match_total(fresh_db):
    """Betfair "Equipo local - Más/menos de 4,5 goles" @2.35 at 12:14, which
    OddsHub tracked as "Totals over 4.5" @2.35 at 12:14: the same bet. Hours
    at other odds, a team total is not the match's."""
    service.import_oddshub(UID, HEAD + GERMANY)
    def bet(**kw):
        b = clean_extracted(raw_bet(**{**dict(placed_at="2026-12-03 12:14", event="Germany (W) vs Peru (W)",
                                              home="Germany (W)", away="Peru (W)",
                                              market_raw="Equipo local - Más/menos de 4,5 goles", market_type="TEAM_TOTAL",
                                              selection="Más 4,5 Goles", team_side="over", line=4.5, home_handicap=None,
                                              odds=2.35, stake=5.06, status="won", payout=11.89), **kw}))
        b["bookmaker"] = "Betfair"
        return b
    assert db.find_unit_twin(UID, bet(), db.OUTSIDE) is not None
    assert db.find_unit_twin(UID, bet(placed_at="2026-12-04 23:26"), db.OUTSIDE) is not None   # the date read a day off
    assert db.find_unit_twin(UID, bet(odds=2.25), db.OUTSIDE) is None


def test_a_day_apart_is_still_its_oddshub_row(fresh_db):
    """The slip's date read a day off (Betfair's settled date, 35 hours after
    OddsHub's): still its row; days apart, another bet."""
    service.import_oddshub(UID, HEAD + GERMANY)
    def bet(when):
        b = clean_extracted(raw_bet(placed_at=when, event="Germany (W) vs Peru (W)", home="Germany (W)", away="Peru (W)",
                                    market_raw="Total de goles - Más/menos de 4,5", market_type="TOTAL",
                                    selection="Más 4,5 Goles", team_side="over", line=4.5, home_handicap=None,
                                    odds=2.35, stake=5.06, status="won", payout=11.89))
        b["bookmaker"] = "Betfair"
        return b
    assert db.find_unit_twin(UID, bet("2026-12-04 23:26"), db.OUTSIDE) is not None
    assert db.find_unit_twin(UID, bet("2026-12-06 12:00"), db.OUTSIDE) is None


def test_oddshub_box_says_whether_the_export_is_up_to_date(fresh_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import web
    from app.config import now_local
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://example.up.railway.app")
    app = FastAPI()
    app.include_router(web.router)
    c = TestClient(app, base_url="https://testserver")
    c.get(web.login_link(UID).replace("https://example.up.railway.app", ""), follow_redirects=False)
    assert c.get("/api/oddshub").json()["state"] == "none"
    # a Betfair bet waiting, then the export that holds it
    winamax(placed_at="2026-12-03 12:14", event="Germany (W) vs Peru (W)", home="Germany (W)", away="Peru (W)",
            market_raw="Total de goles - Más/menos de 4,5", market_type="TOTAL", selection="Más 4,5 Goles",
            team_side="over", line=4.5, home_handicap=None, odds=2.35, stake=5.06, status="won", payout=11.89)
    db.update_bet(UID, 1, bookmaker="Betfair")
    r = c.post("/api/oddshub", headers={"X-BT": "1"},
               files=[("files", ("oddshub.csv", (HEAD + GERMANY + UNICS).encode(), "text/csv"))]).json()
    assert r["rows"] == 2 and r["claimed"] == 1 and r["status"]["state"] == "ok" and r["status"]["rows"] >= 2
    assert r["status"]["newest"] == "2026-12-03 18:10"
    # a bet placed after the export was sent: it may be OddsHub's, not in it yet
    later = (now_local() + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    winamax(placed_at=later, event="A vs B", home="A", away="B", market_raw="1X2", market_type="MATCH_1X2",
            selection="A", team_side="home", line=None, home_handicap=None, odds=2.0, stake=10, status="pending", payout=None)
    st = c.get("/api/drafts").json()["oddshub"]
    assert st["state"] == "behind" and st["after"] == 1
    bad = c.post("/api/oddshub", headers={"X-BT": "1"}, files=[("files", ("x.csv", b"a,b\n1,2\n", "text/csv"))])
    assert bad.status_code == 400


def test_initials_are_the_same_club_next_to_the_same_rival(fresh_db):
    """«GV Club Deportivo San Jose de Oruro» (OddsHub) is Retabet's «CD
    Gualberto Villarroel SJ»: GV and SJ are initials."""
    row = ('2026-12-02T16:29:00.000Z,Football,Bolivia - Division Profesional,San Antonio Bulo Bulo v GV Club Deportivo '
           'San Jose de Oruro,ML,away,,Retabet ES,4.70,0.5,lost,-0.5,4.50,1.04\n')
    service.import_oddshub(UID, HEAD + row)
    b = clean_extracted(raw_bet(placed_at="2026-12-02 17:29", event="San Antonio Bulo Bulo vs CD Gualberto Villarroel SJ",
                                home="San Antonio Bulo Bulo", away="CD Gualberto Villarroel SJ", market_raw="1-X-2: 2",
                                market_type="MATCH_1X2", selection="Gana CD Gualberto Villarroel SJ", team_side="away",
                                home_handicap=None, odds=4.7, stake=5, status="lost", payout=0))
    b["bookmaker"] = "Retabet"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    assert service.recheck_oddshub(UID) == [bid]
    from app.matching import _initials_link
    assert not _initials_link("Manchester United", "Manchester City") and not _initials_link("Paris SG", "Paris FC")


def test_ai_joins_a_near_miss_the_rules_turn_down(fresh_db, monkeypatch):
    """OddsHub's 'Spread · away -11.5' read at the casa with the sign the other way
    round: the rules turn it down, the AI says it's the same bet -> OddsHub's,
    flagged; a 'no' is not asked again."""
    import asyncio
    from app import doubts, extract, service
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    csv = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
           "2026-12-02T20:41:10.363Z,Basketball,Liga,Balkan Botevgrad v PAOK BC,Spread,away,-11.5,Winamax ES,1.9,1,won,0.9,1.8,5\n")
    service.import_oddshub(UID, csv)
    b = clean_extracted(raw_bet(placed_at="2026-12-02 21:43", sport="Basketball", event="Balkan vs PAOK Salonica",
                                home="Balkan", away="PAOK Salonica", market_raw="Hándicap", market_type="ASIAN_HANDICAP",
                                selection="PAOK Salonica -11.5", team_side="away", line=-11.5, home_handicap=None,
                                odds=1.88, stake=10, status="won", payout=18.8))
    b["bookmaker"] = "Winamax"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    assert not db.find_unit_twin(UID, db.get_bet(UID, bid), db.OUTSIDE)      # the rules: another line
    asked = []

    async def fake(pairs):
        asked.append(pairs)
        return {0: (1, "OddsHub da la línea del local: es PAOK +11.5 leído con el signo al revés")}
    monkeypatch.setattr(extract, "same_bets", fake)
    from app import undo
    r = asyncio.run(doubts.check(UID, saving=lambda: undo.action(UID, "web")))   # a fresh undo action each time
    n, joined, err = r["judged"], r["joined"], r["error"]
    assert n == 1 and joined == [bid] and err is None
    assert r["joined_lines"][0].startswith("#%d " % bid) and "OddsHub" in r["joined_lines"][0]
    last = undo.recent(UID, 1)[0]
    assert last["summary"].startswith("La IA ha unido 1 apuesta") and "#%d" % bid in last["summary"]
    got = db.get_bet(UID, bid)
    assert got["state"] == "oddshub" and "unida por la IA" in got["review_reasons"]
    assert "PAOK" in asked[0][0]["a"] and "away -11.5" in asked[0][0]["b"]
    assert asyncio.run(doubts.judge(UID))[:3] == (0, [], None)                   # nothing left to ask


def test_ai_no_is_remembered(fresh_db, monkeypatch):
    import asyncio
    from app import doubts, extract, service
    from app.betlogic import clean_extracted
    from tests.test_flow import raw_bet
    csv = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
           "2026-12-02T20:41:10.363Z,Basketball,Liga,Balkan Botevgrad v PAOK BC,Totals,over,160.5,Winamax ES,1.9,1,won,0.9,1.8,5\n")
    service.import_oddshub(UID, csv)
    b = clean_extracted(raw_bet(placed_at="2026-12-02 21:43", sport="Basketball", event="Balkan vs PAOK Salonica",
                                home="Balkan", away="PAOK Salonica", market_raw="Total 1ª mitad", market_type="TOTAL",
                                selection="Más de 80.5", team_side="over", line=80.5, home_handicap=None,
                                odds=1.88, stake=10, status="won", payout=18.8))
    b["bookmaker"] = "Winamax"
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)

    async def fake(pairs):
        return {0: (0, "Una es de la 1ª mitad")}
    monkeypatch.setattr(extract, "same_bets", fake)
    assert asyncio.run(doubts.judge(UID))[0] == 1
    assert db.get_bet(UID, bid)["state"] == "draft"
    assert asyncio.run(doubts.judge(UID))[0] == 0


def test_names_with_nothing_in_common_are_no_doubt(fresh_db):
    """"Bnei" was read as short for "Braunschweig" and "Tel" for "Trelleborg":
    another country's match was asked about. The same hour and odds, or a word
    half the league has ("Hapoel"), say nothing either."""
    tid = picks.tipster_named(UID, "BetAlert")
    ours = ("Hapoel Kfar Shelem", "Bnei Yehuda Tel Aviv")
    for i, (h, a) in enumerate((("Basketball Lowen Braunschweig", "Ulm Basketball"), ("Trelleborg Pirates", "Norrort"),
                                ("Hapoel Holon", "Maccabi Tel Aviv"), ("Kfar Saba", "Ness Ziona"))):
        db.add_pick(UID, tipster_id=tid, channel="BetAlert", posted_at="2026-12-20 15:5%d" % i, sport="Basketball",
                    home=h, away=a, event="%s vs %s" % (h, a), market="Home", odds=3.1, text="%s vs %s" % (h, a))
    service.import_oddshub(UID, HEAD + '2026-12-20T15:00:00.000Z,Basketball,Germany - BBL,Lowen Braunschweig v Ulm,'
                                       'Moneyline,home,,Winamax ES,3.15,1,won,2.15,3.0,1.06\n')
    bid = winamax(placed_at="2026-12-20 16:05", sport="Basketball", event="%s vs %s" % ours, home=ours[0], away=ours[1],
                  market_raw="Ganador", market_type="MONEYLINE", selection=ours[0], team_side="home", line=None,
                  home_handicap=None, odds=3.15, stake=8, status="pending", payout=None)
    assert doubts.find(UID) == [] and doubts.near(UID) == []
    # each team with a word of its own in common: that can be asked, whichever is listed first
    pid = db.add_pick(UID, tipster_id=tid, channel="BetAlert", posted_at="2026-12-20 15:58", sport="Basketball",
                      home="Bnei Yehuda Jerusalem", away="Kfar Shelem Sharks", event="x", market="Away", odds=3.1, text="x")
    assert [(f["bet"]["id"], f["other"]["id"]) for f in doubts.find(UID)] == [(bid, pid)]


def test_all_the_names_are_asked_not_just_the_first_twelve(fresh_db, monkeypatch):
    asked = fake_ai(monkeypatch, (0, "Son dos clubes"))
    found = [{"bet": {"event": "x"}, "other": {}, "pairs": [("Equipo%d" % i, "Otro%d" % i)]} for i in range(30)]
    assert asyncio.run(doubts.ask(found)) == (30, None) and len(asked) == 30
