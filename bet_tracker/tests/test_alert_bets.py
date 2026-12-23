"""Bets placed from an alert, saved as they go in (alert_bets.py), and the
casa's history read later: one bet, never two."""
import asyncio
from datetime import datetime, timedelta

import pytest

from app import alert_bets, db, live_alerts, service, staking, undo
from tests.test_flow import raw_bet
from tests.test_live_alerts import ALERT, Bot, _body
from tests.test_web import H, UID, client  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 21, 20, 0)
EV = {"id": 74237002, "home": "Debreceni EAC", "away": "BC Kormend", "sport": "basketball", "league": "Hungary NB I"}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    for m in (alert_bets, service, live_alerts):
        monkeypatch.setattr(m, "now_local", lambda: NOW)


def bet(aid="1", **kw):
    return dict({"id": aid, "event": EV, "market": "Spread", "side": "a", "hdp": -15.5, "book": "Speedybet ES", "odds": 1.9, "stake": 20,
                 "key": "74237002|alert1", "alert": ALERT, "live": True}, **kw)


def save(*a, **kw):
    return alert_bets.save(UID, bet(*a, **kw))


def history(**kw):
    """The same bet as its casa's history says it, read by the tracker."""
    raw = raw_bet(**dict({"ticket_id": "9912345678", "placed_at": "2026-12-21 20:01", "event": "Debreceni EAC - BC Kormend", "home": "Debreceni EAC",
                          "away": "BC Kormend", "market_raw": "Hándicap", "market_type": "ASIAN_HANDICAP", "selection": "Debreceni EAC -15.5",
                          "team_side": "home", "line": -15.5, "odds": 1.9, "stake": 20.0, "status": "won", "payout": 38.0, "sport": "Basketball"}, **kw))
    raw["_book"], raw["_told"], raw["_src"] = kw.get("_book", "Speedybet"), True, ("txt", 0)
    return service._store_read(UID, [raw], 0, None, "web", "x", ())


def test_saved_with_the_alerts_tipster_and_pick(fresh_db):
    out = asyncio.run(live_alerts.update(Bot(), UID, _body(manual=True)))
    r = save()
    assert (r["state"], r["tipster"]) == ("new", "BetAlert")
    b = db.get_bet(UID, r["id"])
    assert (b["state"], b["status"], b["bookmaker"], b["pick_id"]) == ("saved", "pending", "Speedybet", out["pick_id"])
    assert (b["event"], b["selection"], b["line"], b["team_side"], b["market_type"]) == \
        ("Debreceni EAC vs BC Kormend", "Debreceni EAC -15.5", -15.5, "home", "ASIAN_HANDICAP")
    assert (b["odds"], b["stake"], b["placed_at"], b["sport"], b["is_live"]) == (1.9, 20.0, "2026-12-21 20:00", "Basketball", 1)
    assert not b["needs_review"]
    assert [x["stake"] for x in staking.placed(UID, out["pick_id"])] == [20.0]       # counted in the alert's cap


@pytest.mark.parametrize("market,side,hdp,sel,line,team", [
    ("Spread", "b", -15.5, "BC Kormend +15.5", 15.5, "away"), ("Totals", "a", 176.5, "Más de 176.5", 176.5, "over"),
    ("Totals", "b", 2.25, "Menos de 2.25", 2.25, "under")])
def test_sides_and_lines(fresh_db, market, side, hdp, sel, line, team):
    b = db.get_bet(UID, save(market=market, side=side, hdp=hdp)["id"])
    assert (b["selection"], b["line"], b["team_side"]) == (sel, line, team)


def test_sent_again_is_the_same_bet_and_a_second_receipt_another(fresh_db):
    a = save()
    assert save() == {**a, "state": "known"}
    assert save(odds=1.88, stake=25)["state"] == "updated"
    b = db.get_bet(UID, a["id"])
    assert (b["odds"], b["stake"]) == (1.88, 25.0)
    second = save("2", odds=1.88, stake=25)                      # the same line taken twice
    assert second["state"] == "new" and second["id"] != a["id"]
    assert len(db.bets_where(UID)) == 2


def test_the_history_completes_and_settles_it(fresh_db):
    a = save()
    r = history()
    assert (r["new"], r["updated"]) == ([], [(a["id"], "pending", "won")])
    b = db.get_bet(UID, a["id"])
    assert (b["ticket_id"], b["status"], b["payout"]) == ("9912345678", "won", 38.0)
    assert save(odds=1.7)["state"] == "known" and db.get_bet(UID, a["id"])["odds"] == 1.9        # the casa's word stays


@pytest.mark.parametrize("kw", [
    {"event": "Alemania - España", "home": "Alemania", "away": "España", "selection": "Alemania -15.5"},          # translated names
    {"event": "Alemania - España", "home": "Alemania", "away": "España", "selection": "1 (-15,5)", "market_type": "OTHER", "team_side": "other"}])
def test_the_history_with_other_names(fresh_db, kw):
    a = save(event={**EV, "home": "Germany", "away": "Spain"})
    r = history(**kw)
    assert r["new"] == [] and [u[0] for u in r["updated"]] == [a["id"]]


@pytest.mark.parametrize("kw", [
    {"odds": 1.8, "payout": 36.0}, {"stake": 30.0, "payout": 57.0}, {"line": -12.5, "selection": "Alemania -12.5"},
    {"placed_at": "2026-12-21 21:30"}, {"_book": "Winamax"}])
def test_another_bet_of_the_history_stays_another(fresh_db, kw):
    save(event={**EV, "home": "Germany", "away": "Spain"})
    r = history(**{"event": "Alemania - España", "home": "Alemania", "away": "España", "selection": "Alemania -15.5", **kw})
    assert len(r["new"]) == 1


def test_the_history_read_first(fresh_db):
    first = history(status="pending", payout=None)["new"][0]
    r = save()
    assert (r["state"], r["id"], r["tipster"]) == ("known", first, "BetAlert")
    assert db.get_bet(UID, first)["state"] == "saved" and len(db.bets_where(UID)) == 1
    assert alert_bets.remove(UID, "1")["state"] == "kept"                          # it is the casa's: «Quitar marca» leaves it
    # the same line taken hours before is another bet
    history(ticket_id="77123456", placed_at="2026-12-21 12:00", status="pending", payout=None, stake=33.0)
    assert save("2", stake=33)["state"] == "new"


def test_without_a_sure_tipster_it_waits_for_one(fresh_db):
    r = save(key="", alert="Lakers over 177.5")
    assert (r["state"], r["tipster"]) == ("new", None) and db.get_bet(UID, r["id"])["state"] == "draft"
    r = save("2", key="", alert="", channel="Gamester VIP", stake=11)
    assert r["tipster"] == "Gamester"


def test_removed_and_trashed(fresh_db):
    a = save()
    assert alert_bets.remove(UID, "1") == {"ok": True, "state": "removed"} and not db.bets_where(UID)
    assert alert_bets.remove(UID, "1")["state"] == "none"
    assert history()["new"]                                       # placed after all: the history brings it
    db.discard(UID, [save("2", stake=44)["id"]])
    assert save("2", stake=44)["state"] == "trash"                # deleted in the web: stays deleted
    assert a


@pytest.mark.parametrize("kw", [{"odds": 1}, {"odds": "x"}, {"stake": 0}, {"hdp": None}, {"side": "c"}, {"market": "Corners"}, {"event": {}},
                                {"book": ""}, {"id": " "}, {"odds": float("nan")}])
def test_what_isnt_a_bet(fresh_db, kw):
    with pytest.raises(ValueError):
        alert_bets.save(UID, bet(**kw))
    assert not db.bets_where(UID)


def test_a_wrong_clock_is_now(fresh_db):
    ms = lambda d: (d - datetime(1970, 1, 1)).total_seconds() * 1000 - 3600e3      # Madrid in December
    assert db.get_bet(UID, save(at=ms(NOW - timedelta(hours=3)))["id"])["placed_at"] == "2026-12-21 17:00"
    assert db.get_bet(UID, save("2", stake=5, at=ms(NOW + timedelta(days=2)))["id"])["placed_at"] == "2026-12-21 20:00"


def test_web(client):  # noqa: F811
    from app import web
    head = {"Authorization": "Bearer " + web.ext_code(UID).split("#")[1]}
    assert client.post("/api/ext/bet", json=bet()).status_code == 401
    r = client.post("/api/ext/bet", json=bet(), headers=head)
    assert r.status_code == 200 and r.json()["state"] == "new"
    assert client.post("/api/ext/bet", json=bet("2", odds=0), headers=head).status_code == 400
    acts = undo.recent(UID)
    assert len(acts) == 1                                         # one change, which can be undone
    undo.undo(UID, acts[0]["id"])
    assert not db.bets_where(UID)
    client.post("/api/ext/bet", json=bet(), headers=head)
    assert client.post("/api/ext/bet", json={"id": "1", "remove": True}, headers=head).json()["state"] == "removed"
    # the stake rule: the bot's
    staking.update(UID, "banca 800")
    staking.update(UID, "live 20%")
    s = client.post("/api/ext/inbox", json={"for": "alerts"}, headers=head).json()["stake"]
    assert (s["bank"], s["live"]["kelly"], s["pre"]["tiers"], s["min_ev"]) == (800, 0.2, [[8, 3], [15, 5], [30, 10]], 8.0)
    assert "stake" not in client.post("/api/ext/inbox", json={"for": "read"}, headers=head).json()
