"""Tipsters' picks: which pick (and so which tipster) each new bet comes from."""

import sys

import tests.test_web
from app import bot, db, picks
from app.betlogic import clean_extracted
from tests.test_flow import raw_bet
from tests.test_web import client  # noqa: F401

UID = 7


def draft(**kw):
    b = clean_extracted(raw_bet(**kw))
    bid = db.insert_bet(UID, db.new_batch(UID, "test"), b)
    return db.get_bet(UID, bid)


def pick(tipster, channel, posted, read=None, text=None, dated=False):
    tid = picks.tipster_named(UID, tipster)
    return picks.store(UID, [read] if read else [], tid, channel, posted, text, dated=dated)[0]


def sugg(b):
    return picks.suggestions(UID, [b]).get(b["id"])


GAMESTER = {"home": "FC Barcelona", "away": "Atl. Madrid", "market": "Número de tiros Menos de 29,5",
            "line": 29.5, "odds": 1.72, "sport": "Football", "date": None}
SHOTS_BET = dict(event="Barcelona vs Atlético de Madrid", home="Barcelona", away="Atlético de Madrid",
                 market_raw="Total de tiros - Menos de 29,5", market_type="TOTAL", selection="Menos de 29.5",
                 team_side="under", line=29.5, home_handicap=None, odds=1.72, placed_at="2026-12-02 15:40")
BETALERT_TEXT = ("🔴🏀 NBA\n⏱ 3 - 10:24 CLE Cavaliers 63:63 MIA Heat\nTotal Over (227.5) Bet365\n"
                 "Pinnacle (235.0)\nΔ 7.5 for 18s")


def test_channel_names_tell_the_tipster(fresh_db):
    assert picks.guess_tipster("GAMESTER🦈") == "Gamester"
    assert picks.guess_tipster("Las Reglas Del Juego") == "Gamester"
    for t in ("Divergence LIVE Hard", "BET365 Drops Medium", "ARBS bf LIVE Soft", "Betfair Hard",
              "Pinnacle Late Prematch Soft", "Bet365 prelive Soft", "Line Divergence LIVE Soft"):
        assert picks.guess_tipster(t) == "BetAlert", t
    assert picks.guess_tipster("Canal de Pepe") is None
    tid = picks.tipster_of_channel(UID, "Divergence LIVE Hard")
    assert db.tipster(tid)["name"] == "BetAlert"
    assert picks.tipster_of_channel(UID, "Betfair Soft") == tid           # one tipster for all its channels
    assert picks.tipster_of_channel(UID, "Canal de Pepe") is None          # asked once


def test_existing_tipster_is_reused_whatever_the_case(fresh_db):
    old = db.add_tipster(UID, "gamester")
    assert picks.tipster_named(UID, "Gamester") == old


def test_gamester_pick_is_found(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    s = sugg(draft(**SHOTS_BET))
    assert s and s["sure"] and s["pick_id"] == pid
    assert db.tipster(s["tipster_id"])["name"] == "Gamester"


def test_other_market_on_the_same_match_is_only_offered(fresh_db):
    """The market of the alert may not be open: you take another one of the
    same match. Offered as the pick's, never taken for sure."""
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    b = draft(**dict(SHOTS_BET, market_raw="1X2 - Barcelona", market_type="MATCH_1X2", selection="Barcelona",
                     team_side="home", line=None))
    s = sugg(b)
    assert s and s["other_market"] and not s["sure"]
    assert "otro mercado" in bot._why(UID, s)


def test_same_market_pick_wins_over_another_market(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    pid = pick("Betinum", "Betinum", "2026-12-02 15:25", {"home": "Barcelona", "away": "Atlético de Madrid",
               "market": "Ganador: Barcelona", "line": None, "odds": 2.1, "sport": "Football", "date": None})
    b = draft(**dict(SHOTS_BET, market_raw="1X2 - Barcelona", market_type="MATCH_1X2", selection="Barcelona",
                     team_side="home", line=None))
    s = sugg(b)
    assert s["pick_id"] == pid and s["sure"] and not s["other_market"]


def test_bet_days_before_the_pick_or_days_later_is_not_from_it(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-11-28 13:00"))) is None
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-12-08 13:00"))) is None
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-12-02 15:10")))    # clocks: a few minutes early is fine
    # the pick's time is its message's: forwarded or written hours after you bet
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-12-02 11:43")))
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-11-30 20:00")))


def test_alert_not_read_is_matched_on_its_words(fresh_db):
    # the AI couldn't read it: only the text is kept
    pick("BetAlert", "Divergence LIVE Hard", "2026-12-02 22:58", text=BETALERT_TEXT)
    b = draft(sport="Basketball", event="Cleveland Cavaliers vs Miami Heat", home="Cleveland Cavaliers",
              away="Miami Heat", market_raw="Total de puntos - Más de 227,5", market_type="TOTAL",
              selection="Más de 227.5", team_side="over", line=227.5, home_handicap=None,
              placed_at="2026-12-02 23:00", is_live=True)
    s = sugg(b)
    assert s and s["sure"] and s["channel"] == "Divergence LIVE Hard"


def test_similar_names_are_other_teams(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", dict(GAMESTER, home="Real Madrid", away="Getafe"))
    b = draft(**dict(SHOTS_BET, event="Real Sociedad vs Getafe", home="Real Sociedad", away="Getafe"))
    assert sugg(b) is None


def test_list_pick_carries_its_day(fresh_db):
    # Betinum: a list, each pick with the day of the match
    pick("Betinum", None, "2026-11-30", dict(GAMESTER, date="2026-12-03"), dated=True)
    assert db.get_pick(UID, 1)["posted_at"] == "2026-12-03"
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-12-02 10:00")))
    assert sugg(draft(**dict(SHOTS_BET, placed_at="2026-11-25 10:00"))) is None


def test_two_tipsters_with_the_same_pick_are_asked(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    pick("Betinum", None, "2026-12-02", dict(GAMESTER, date="2026-12-02"), dated=True)
    s = sugg(draft(**SHOTS_BET))
    assert s and not s["sure"] and len(s["others"]) == 2


def test_saved_bet_keeps_its_pick_and_channel(fresh_db):
    pid = pick("BetAlert", "Divergence LIVE Hard", "2026-12-02 15:22", GAMESTER)
    b = draft(**SHOTS_BET)
    tid = picks.tipster_named(UID, "BetAlert")
    db.save_batch(UID, b["batch_id"], tid, only_bet=b["id"])
    picks.stamp(UID, [b["id"]])
    b = db.get_bet(UID, b["id"])
    assert b["pick_id"] == pid and b["channel"] == "Divergence LIVE Hard"


YAMAL = dict(SHOTS_BET, market_raw="Lamine Yamal - Faltas recibidas", market_type="PLAYER_PROP",
             selection="Lamine Yamal 2+ faltas recibidas", team_side=None, line=None, odds=1.9,
             placed_at="2026-12-02 20:49")


def test_a_players_fouls_are_not_the_matchs_shots(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    b = draft(**YAMAL)
    s = sugg(b)
    assert not s or (not s["sure"] and s["other_market"])
    tid = picks.tipster_named(UID, "Gamester")
    db.save_batch(UID, b["batch_id"], tid, only_bet=b["id"])
    picks.stamp(UID, [b["id"]])
    assert db.get_bet(UID, b["id"])["pick_id"] is None
    # a player's shots are not the match's shots either
    shots = draft(**dict(YAMAL, market_raw="Lamine Yamal - Tiros", selection="Lamine Yamal 3+ tiros"))
    s = sugg(shots)
    assert not s or s.get("pick_id") != pid or not s["sure"]


def test_saved_bets_linked_to_another_markets_pick_are_unlinked(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    tid = picks.tipster_named(UID, "Gamester")
    wrong, right = draft(**YAMAL), draft(**SHOTS_BET)
    for b in (wrong, right):
        db.save_batch(UID, b["batch_id"], tid, only_bet=b["id"])
        db.update_bet(UID, b["id"], pick_id=pid, channel="GAMESTER🦈")
    assert picks.unlink_wrong_picks() == 1
    w, r = db.get_bet(UID, wrong["id"]), db.get_bet(UID, right["id"])
    assert w["pick_id"] is None and w["tipster_id"] == tid
    assert r["pick_id"] == pid and r["channel"] == "GAMESTER🦈"
    assert picks.unlink_wrong_picks() == 0


def test_assigning_a_channel_moves_its_picks(fresh_db):
    pid = pick("Pepe", "Canal de Pepe", "2026-12-02 15:22", GAMESTER)
    db.set_pick_tipster(UID, pid, None)
    other = db.add_tipster(UID, "Juan")
    db.set_channel_tipster(UID, "Canal de Pepe", other)
    assert db.get_pick(UID, pid)["tipster_id"] == other
    assert db.channel_tipster(UID, "Canal de Pepe") == other


def test_batch_message_offers_one_tap(fresh_db):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    b1 = draft(**SHOTS_BET)
    b2 = db.insert_bet(UID, b1["batch_id"], clean_extracted(raw_bet(event="Betis vs Sevilla", home="Betis",
                                                                      away="Sevilla")))
    m = bot.batch_message(UID, {"new": [b1["id"], b2], "batch_id": b1["batch_id"], "updated": [],
                                "dups": 0, "failed": 0})
    assert "Reconocidas por tus picks: 1 de 2" in m["text"] and "pick de <b>Gamester</b>" in m["text"]
    first = m["reply_markup"].inline_keyboard[0][0]
    assert first.callback_data == "bs:%d" % b1["batch_id"] and "reconocida" in first.text


# ── web ──
from tests.test_web import H, UID as WEB_UID, client  # noqa: E402,F401
from app import web  # noqa: E402


def test_web_drafts_show_the_pick_and_lists_are_read(client, monkeypatch):
    tid = db.add_tipster(WEB_UID, "Betinum")

    async def fake(images=(), text=""):
        return [dict(GAMESTER, date="2026-12-02")]
    monkeypatch.setattr(web, "extract_picks", fake)
    r = client.post("/api/picks/list", json={"tipster_id": tid, "text": "Barça - Atleti tiros -29,5 @1,72"}, headers=H)
    assert r.status_code == 200 and r.json()["saved"] == 1
    b = clean_extracted(raw_bet(**SHOTS_BET))
    bid = db.insert_bet(WEB_UID, db.new_batch(WEB_UID, "t"), b)
    d = {x["id"]: x for x in client.get("/api/drafts").json()["bets"]}[bid]
    assert {k: d["pick"][k] for k in ("tipsters", "sure", "channel")} == {"tipsters": [tid], "sure": True, "channel": ""}
    assert d["pick"]["what"].startswith("FC Barcelona vs Atl. Madrid")
    # the parts and the message as it came: what the (i) of Por guardar sets against the bet
    assert d["pick"]["event"].startswith("FC Barcelona") and d["pick"]["odds"] == 1.72 and d["pick"]["market"]
    assert "text" in d["pick"]
    r = client.post("/api/drafts/save", json={"items": [{"id": bid, "tipster_id": tid}]}, headers=H)
    assert r.json()["saved"] == 1 and db.get_bet(WEB_UID, bid)["pick_id"] == 1


# ── bot: a forwarded message ──
import asyncio  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402


def test_forwarded_message_becomes_a_pick(fresh_db, monkeypatch):
    sent = []

    async def fake_read(images=(), text=""):
        return [GAMESTER]

    async def fake_reply(message, text, **kw):
        sent.append((text, kw.get("reply_markup")))
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    origin = NS(chat=NS(title="Las Reglas Del Juego", username=None),
                date=datetime(2026, 12, 2, 14, 22, tzinfo=timezone.utc))
    msg = NS(forward_origin=origin, from_user=NS(id=UID), chat_id=1, photo=None, document=None, media_group_id=None,
             text=None, caption="🥚🥚 Una apuesta de Gamester.")
    title, posted = bot._origin(msg)
    assert title == "Las Reglas Del Juego" and posted == "2026-12-02 15:22"     # Madrid time
    asyncio.run(bot._save_forward(None, msg, title, posted, [], msg.caption))
    p = db.get_pick(UID, 1)
    assert db.tipster(p["tipster_id"])["name"] == "Gamester" and p["home"] == "FC Barcelona"
    assert sent[0][0].startswith("<b>Pick de Gamester</b> (Las Reglas Del Juego)\nFC Barcelona vs Atl. Madrid")
    # an unknown channel is asked once
    msg.forward_origin = NS(chat=NS(title="Canal de Pepe", username=None), date=origin.date)
    asyncio.run(bot._save_forward(None, msg, "Canal de Pepe", posted, [], "x"))
    assert "¿De qué tipster es este canal?" in sent[1][0]


def test_stats_by_channel(fresh_db):
    from app import stats
    tid = picks.tipster_named(UID, "BetAlert")
    for ch, status in (("Divergence LIVE Hard", "won"), ("Betfair Hard", "lost"), ("Betfair Hard", "lost")):
        b = draft(**dict(SHOTS_BET, status=status, payout=17.2 if status == "won" else 0))
        db.save_batch(UID, b["batch_id"], tid, only_bet=b["id"])
        db.update_bet(UID, b["id"], channel=ch)
    rep = stats.report(UID, tid)
    ch = {c["name"]: c for c in rep["channels"]}
    assert ch["Betfair Hard"]["n"] == 2 and ch["Betfair Hard"]["profit"] == -20
    assert ch["Divergence LIVE Hard"]["profit"] > 0


def test_image_pick_first_and_ladder_kept(fresh_db, monkeypatch):
    from app import extract

    async def fake(client, content, **kw):
        return [{"from_image": False, "home": "Leverkusen", "away": "Leipzig", "market": "Escalera: 3 de Baumgartner, 2 de Nusa, 1 de Baku", "odds": 5.3},
                {"from_image": True, "home": "Leverkusen", "away": "Leipzig", "market": "Remates: Nusa 1+, Baumgartner 2+", "odds": 1.72}]
    monkeypatch.setattr(extract, "_call", fake)
    got = asyncio.run(extract.extract_picks(images=[(b"x", "image/png")], text="🪜 3 de Baumgartner"))
    assert [p["odds"] for p in got] == [1.72, 5.3]
    ids = picks.store(UID, got, picks.tipster_named(UID, "Gamester"), "Las Reglas Del Juego", "2026-12-02 22:58", "")
    m = bot.pick_message(UID, db.get_pick(UID, ids[0]), extra=[db.get_pick(UID, ids[1])])
    assert "Leverkusen vs Leipzig · Remates: Nusa 1+, Baumgartner 2+ @ 1.72" in m["text"]
    assert "Escalera: 3 de Baumgartner, 2 de Nusa, 1 de Baku @ 5.3" in m["text"]


def test_forwarding_again_replaces_and_delete_button(fresh_db, monkeypatch):
    async def fake_read(images=(), text=""):
        return [GAMESTER]
    sent = []

    async def fake_reply(message, text, **kw):
        sent.append(kw.get("reply_markup"))
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    msg = NS(from_user=NS(id=UID), chat_id=1)
    for _ in range(2):
        asyncio.run(bot._save_forward(None, msg, "GAMESTER🦈", "2026-12-02 15:22", [], "x"))
    assert len(db.recent_picks(UID)) == 1
    assert sent[-1].inline_keyboard[0][-1].callback_data.startswith("pdm:")
    p = db.recent_picks(UID)[0]
    assert db.delete_message_picks(UID, p["channel"], p["posted_at"]) == 1


def test_screenshot_with_pick_caption(fresh_db, monkeypatch):
    tid = db.add_tipster(UID, "Gamester")
    sent = []

    async def fake_read(images=(), text=""):
        assert images
        return [{"from_image": True, "home": "Espanyol", "away": "Getafe", "sport": "Football", "date": None,
                 "market": "El jugador recibe una o más tarjetas Pol Lozano", "line": None, "odds": 2.95}]

    async def fake_reply(message, text, **kw):
        sent.append(text)
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    assert bot.PICK_NOTE.match("pick game").group(1) == "game"
    assert not bot.PICK_NOTE.match("mismo partido")
    msg = NS(from_user=NS(id=UID), chat_id=1)
    asyncio.run(bot._save_manual_pick(None, msg, "game", [(b"x", "image/png")], ""))
    p = db.recent_picks(UID)[0]
    assert p["tipster_id"] == tid and len(p["posted_at"]) == 10          # a day: valid if sent after betting
    assert "<b>Pick de Gamester</b>\nEspanyol vs Getafe" in sent[0]
    b = draft(**dict(SHOTS_BET, event="Espanyol vs Getafe", home="Espanyol", away="Getafe",
                     market_raw="Jugador recibe tarjeta - Pol Lozano", selection="Pol Lozano", line=None,
                     placed_at=p["posted_at"] + " 08:00"))
    assert sugg(b)["tipster_id"] == tid


def test_web_picks_tab(client, monkeypatch):
    tid = db.add_tipster(WEB_UID, "Gamester")

    async def fake(images=(), text=""):
        return [dict(GAMESTER, from_image=bool(images))]
    monkeypatch.setattr(web, "extract_picks", fake)
    r = client.post("/api/picks", data={"tipster_id": str(tid), "text": ""},
                    files=[("files", ("t.png", b"x", "image/png"))], headers=H)
    assert r.status_code == 200 and r.json()["saved"] == 1
    assert client.post("/api/picks", data={"tipster_id": "0", "text": "x"}, headers=H).status_code == 400
    lst = client.get("/api/picks").json()["picks"]
    assert lst[0]["tipster"] == "Gamester" and "FC Barcelona vs Atl. Madrid" in lst[0]["what"] and lst[0]["bets"] == []
    assert client.delete("/api/picks/%d" % lst[0]["id"], headers=H).json()["deleted"] == 1
    assert client.get("/api/picks").json()["picks"] == []


def test_picks_command_view(fresh_db):
    assert "Aún no tienes picks" in bot.picks_view(UID)["text"]
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    v = bot.picks_view(UID)
    assert "02/12 15:22 · <b>Gamester</b> · FC Barcelona vs Atl. Madrid" in v["text"]
    assert v["reply_markup"].inline_keyboard[0][0].callback_data == "pdl:1"


def test_wipe_keeps_what_was_just_uploaded(fresh_db):
    from datetime import datetime
    old = draft(**SHOTS_BET)
    new = draft(**SHOTS_BET)
    with db.conn() as c:
        c.execute("UPDATE bets SET created_at='2026-11-20 10:00' WHERE id=?", (old["id"],))
        c.execute("UPDATE bets SET created_at='2026-12-02 23:30' WHERE id=?", (new["id"],))
    n, rows = bot.wipe_options(UID, now=datetime(2026, 12, 2, 23, 50))
    assert n == 2 and rows[0][1] == 1 and rows[0][2] == "wipe:before:202612022250"
    assert db.live_before(UID, "2026-12-02 22:50") == [old["id"]]


def test_edit_pick_to_what_you_took(fresh_db):
    assert picks.parse_edit("Over 229.5 @ 1.85") == ("Over 229.5", 229.5, 1.85)
    assert picks.parse_edit("Más de 2,5 1,90") == ("Más de 2,5", 2.5, 1.9)
    assert picks.parse_edit("Krka -3.5 @1.95") == ("Krka -3.5", -3.5, 1.95)
    assert picks.parse_edit("Home win 1.70") == ("Home win", None, 1.7)
    assert picks.parse_edit("Más de 2.5") == ("Más de 2.5", 2.5, None)
    assert picks.parse_edit("Over 229.5 cuota 1,85") == ("Over 229.5", 229.5, 1.85)
    # the alert said Over 227.5; you took 229.5 at another price: the bet is still found
    pid = pick("BetAlert", "Divergence LIVE Hard", "2026-12-02 22:58", text=BETALERT_TEXT)
    p = picks.edit(UID, pid, "Over 229.5 @ 1.85")
    assert p["market"] == "Over 229.5" and p["line"] == 229.5 and p["odds"] == 1.85
    b = draft(sport="Basketball", event="Cleveland Cavaliers vs Miami Heat", home="Cleveland Cavaliers",
              away="Miami Heat", market_raw="Total de puntos - Más de 229,5", market_type="TOTAL",
              selection="Más de 229.5", team_side="over", line=229.5, home_handicap=None,
              placed_at="2026-12-02 23:01", odds=1.85)
    assert sugg(b)["pick_id"] == pid
    assert picks.edit(UID, pid, "   ") is None


def test_reply_to_a_pick_finds_it(fresh_db):
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    m = bot.pick_message(UID, db.get_pick(UID, pid))
    datas = [b.callback_data for b in m["reply_markup"].inline_keyboard[0]]
    assert datas[0] == "pe:%d" % pid
    msg = NS(reply_to_message=NS(reply_markup=m["reply_markup"]))
    assert bot.replied_pick(UID, msg)["id"] == pid
    assert bot.replied_pick(UID, NS(reply_to_message=None)) is None


def test_web_edit_pick(client):
    tid = db.add_tipster(WEB_UID, "BetAlert")
    pid = picks.store(WEB_UID, [GAMESTER], tid, "Betfair Hard", "2026-12-02 15:22", None)[0]
    r = client.patch("/api/picks/%d" % pid, json={"text": "Menos de 28,5 @ 1.80"}, headers=H)
    assert r.status_code == 200 and r.json()["what"].endswith("Menos de 28,5 @ 1.8")
    assert client.patch("/api/picks/%d" % pid, json={"text": ""}, headers=H).status_code == 400


# ── linking: a photo of the bet, or the whole history ──
from app import service  # noqa: E402
from tests.test_flow import fake_extract  # noqa: E402


def _ingest(monkeypatch, rows, text="x", images=()):
    monkeypatch.setattr(service, "extract", fake_extract([dict(r, _src=("txt", 0)) for r in rows]))
    return asyncio.run(service.ingest(UID, text=text, images=images))


def test_photo_of_the_bet_comes_out_with_its_tipster(fresh_db, monkeypatch):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    res = _ingest(monkeypatch, [raw_bet(**SHOTS_BET)], text="", images=[(b"x", "image/png")])
    m = bot.batch_message(UID, res)
    assert "Reconocidas por tus picks: 1 de 1</b> (Gamester 1)" in m["text"]
    assert m["reply_markup"].inline_keyboard[0][0].text == "Guardar con su tipster"


def test_history_tells_oddshub_from_picks_and_asks_the_rest(fresh_db, monkeypatch):
    oh = picks.tipster_named(UID, "OddsHub")
    # already tracked from the OddsHub CSV
    tracked = raw_bet(event="Betis vs Sevilla", home="Betis", away="Sevilla", ticket_id="T1",
                      placed_at="2026-12-02 12:00")
    r = _ingest(monkeypatch, [tracked])
    db.save_batch(UID, r["batch_id"], oh)
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    # the whole history: the OddsHub bet, the Gamester one, and one of nobody yet
    other = raw_bet(event="Lakers vs Celtics", home="Lakers", away="Celtics", sport="Basketball",
                    placed_at="2026-12-02 20:00", ticket_id="T3")
    res = _ingest(monkeypatch, [tracked, dict(raw_bet(**SHOTS_BET), ticket_id="T2"), other])
    m = bot.batch_message(UID, res)
    assert "1 ya la tenías (OddsHub 1)" in m["text"] and "<b>2 faltaban</b>" in m["text"]
    assert "Reconocidas por tus picks: 1 de 2</b> (Gamester 1)" in m["text"]
    datas = [b.callback_data for row in m["reply_markup"].inline_keyboard for b in row]
    assert datas[0] == "bs:%d" % res["batch_id"] and "bk:%d" % res["batch_id"] in datas


def test_pasting_again_shows_bets_still_without_tipster(fresh_db, monkeypatch):
    # pasted before forwarding the pick: left without a tipster
    first = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")])
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")])
    assert res["new"] == [] and res["waiting"] == first["new"]
    assert db.get_bet(UID, first["new"][0])["batch_id"] == res["batch_id"]
    m = bot.batch_message(UID, res)
    assert "sigue sin tipster" in m["text"] and "Reconocidas por tus picks: 1 de 1" in m["text"]
    assert m["reply_markup"].inline_keyboard[0][0].callback_data == "bs:%d" % res["batch_id"]


def test_the_rest_are_oddshub_keeps_the_recognised(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    other = raw_bet(event="Lakers vs Celtics", home="Lakers", away="Celtics", sport="Basketball",
                    placed_at="2026-12-02 20:00", ticket_id="T3")
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2"), other])
    m = bot.batch_message(UID, res)
    assert any(b.text == "Las demás son de OddsHub" for row in m["reply_markup"].inline_keyboard for b in row)
    sent = []

    async def edit_markup(kb):
        sent.append(kb)

    async def reply_text(text, **kw):
        sent.append(text)
    q = NS(data="bk:%d" % res["batch_id"], from_user=NS(id=UID),
           message=NS(chat_id=1, reply_markup=m["reply_markup"], reply_text=reply_text),
           edit_message_reply_markup=edit_markup, answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q, effective_user=NS(id=UID)), NS(bot=None, user_data={})))
    lakers = db.bets_where(UID, "event='Lakers vs Celtics'")[0]
    assert lakers["state"] == "oddshub"
    shots = db.get_bet(UID, [i for i in res["new"] if i != lakers["id"]][0])
    assert shots["state"] == "draft"                                   # still there for ✅
    assert sent[0].inline_keyboard[0][0].callback_data == "bs:%d" % res["batch_id"]
    assert "1 apuesta de OddsHub" in sent[1] and "Quedan las que coinciden" in sent[1]


def test_pick_forwarded_after_its_bet_offers_to_save_it(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")], text="", images=[(b"x", "image/png")])
    bet = res["new"][0]
    assert db.get_bet(UID, bet)["state"] == "draft"                 # no pick yet: asked
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    sent = []

    async def send_message(chat_id, text, **kw):
        sent.append((text, kw.get("reply_markup")))
    asyncio.run(bot._offer_waiting(NS(bot=NS(send_message=send_message)), 1, UID, [pid]))
    text, kb = sent[0]
    assert "Encontrada su apuesta" in text and "#%d" % bet in text
    data = kb.inline_keyboard[0][0].callback_data
    assert kb.inline_keyboard[0][0].text == "Guardar con Gamester" and data.endswith(":%d" % bet)
    edits = []

    async def edit(text, **kw):
        edits.append(text)
    q = NS(data=data, from_user=NS(id=UID), message=NS(chat_id=1), edit_message_text=edit,
           answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=NS(send_message=send_message), user_data={})))
    b = db.get_bet(UID, bet)
    assert b["state"] == "saved" and b["pick_id"] == pid and b["channel"] == "GAMESTER🦈"


def test_saved_bet_gets_its_pick_when_it_arrives_later(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")], text="", images=[(b"x", "image/png")])
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "Gamester"))   # chosen by hand
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    found, _ = picks.late_link(UID, [pid])
    assert found == [] and db.get_bet(UID, res["new"][0])["pick_id"] == pid


def test_pick_note_on_one_line(fresh_db):
    picks.tipster_named(UID, "Betinum")
    assert bot.split_pick_note(UID, "Betinum Betis - Sevilla más de 2,5 @ 1.90") == ("Betinum", "Betis - Sevilla más de 2,5 @ 1.90")
    assert bot.split_pick_note(UID, "beti Betis gana 1.80") == ("Betinum", "Betis gana 1.80")
    assert bot.split_pick_note(UID, "Juan Pérez") == ("Juan Pérez", "")
    assert bot.split_pick_note(UID, "Pepe Betis over 2.5") == ("Pepe", "Betis over 2.5")


def test_oddshub_button_never_takes_a_bet_with_a_pick(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    pick("BetAlert", "Betfair Hard", "2026-12-02 15:25", GAMESTER)   # same pick, two tipsters: not sure
    other = raw_bet(event="Lakers vs Celtics", home="Lakers", away="Celtics", sport="Basketball",
                    placed_at="2026-12-02 20:00", ticket_id="T3")
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2"), other])
    m = bot.batch_message(UID, res)
    out = []

    async def edit_markup(kb):
        out.append(kb)

    async def reply_text(text, **kw):
        out.append(text)
    q = NS(data="bk:%d" % res["batch_id"], from_user=NS(id=UID),
           message=NS(chat_id=1, reply_markup=m["reply_markup"], reply_text=reply_text),
           edit_message_reply_markup=edit_markup, answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=None, user_data={})))
    shots = next(db.get_bet(UID, i) for i in res["new"] if db.get_bet(UID, i)["event"] != "Lakers vs Celtics")
    assert shots["state"] == "draft"                                 # two tipsters' pick: still asked
    assert db.bets_where(UID, "event='Lakers vs Celtics'")[0]["state"] == "oddshub"
    assert out[0] is not None and not any((b.callback_data or "").startswith("bk:")
                                          for row in out[0].inline_keyboard for b in row)


KRKA_PICK = {"home": "Krka", "away": "Cedevita Olimpija", "market": "Krka Handicap -1.5", "line": -1.5,
             "odds": 1.95, "sport": "Basketball", "date": None}


def krka(line, ticket, **kw):
    return dict(raw_bet(event="Krka vs Cedevita Olimpija", home="Krka", away="Cedevita Olimpija", sport="Basketball",
                        market_raw="Apuestas con hándicap", market_type="ASIAN_HANDICAP", team_side="home",
                        line=line, selection="Krka %+g" % line, odds=1.9, stake=10, placed_at="2026-12-02 15:10",
                        ticket_id=ticket), _book="Betfair", **kw)


def test_two_lines_of_one_alert_go_to_its_tipster_and_merge(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    pick("BetAlert", "Line Divergence", "2026-12-02 15:00", KRKA_PICK)
    # Betfair prints its 3-outcome handicap as -1 / -2: really -1.5 / -2.5
    res = _ingest(monkeypatch, [krka(-1, "O/1/1"), krka(-2, "O/1/2")])
    bets = [db.get_bet(UID, i) for i in res["new"]]
    assert sorted(b["line"] for b in bets) == [-2.5, -1.5]
    assert bets[0]["selection"].endswith("(Betfair -1)") or bets[1]["selection"].endswith("(Betfair -1)")
    s = picks.suggestions(UID, bets)
    assert all(s[b["id"]]["sure"] for b in bets)
    clusters = bot.service.preview_clusters(UID, res["new"])
    assert len(clusters) == 1 and len(clusters[0]) == 2                # one bet in Bet-Analytix
    m = bot.batch_message(UID, res)
    assert "Reconocidas por tus picks: 1 de 1</b> (BetAlert 1)" in m["text"]
    edits = []

    async def edit(text, **kw):
        edits.append(text)

    async def send(*a, **k):
        pass
    q = NS(data="bs:%d" % res["batch_id"], from_user=NS(id=UID), message=NS(chat_id=1), edit_message_text=edit,
           answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=NS(send_message=send), user_data={})))
    saved = [db.get_bet(UID, i) for i in res["new"]]
    assert all(b["state"] == "saved" and b["channel"] == "Line Divergence" for b in saved)
    assert saved[0]["group_id"] and saved[0]["group_id"] == saved[1]["group_id"]


def test_betfair_handicap_rules():
    from app.betlogic import betfair_handicap
    def conv(book, line, raw=None, side="home", mt="ASIAN_HANDICAP"):
        b = clean_extracted(raw_bet(market_type=mt, team_side=side, line=line, selection="Equipo %+g" % line,
                                    market_raw=raw))
        betfair_handicap(b, book)
        return b["line"]
    assert conv("Betfair", -1) == -1.5 and conv("Betfair", 1) == 0.5 and conv("Betfair", 0) == -0.5
    assert conv("Betfair", -1, raw="Hándicap asiático") == -1             # a real Asian line stays
    assert conv("Winamax", -1) == -1 and conv("Betfair", -1.5) == -1.5 and conv("Betfair", -1.25) == -1.25
    assert conv(None, -1) == -1                                         # unknown bookmaker: untouched


def test_stored_betfair_handicaps_are_fixed_once(fresh_db):
    b = clean_extracted(raw_bet(market_type="ASIAN_HANDICAP", team_side="home", line=-1, selection="Krka -1",
                                ticket_id="O/14203801/0000123"))
    bid = db.insert_bet(UID, db.new_batch(UID, "t"), b)
    assert service.fix_handicaps() == 1
    assert db.get_bet(UID, bid)["line"] == -1.5 and service.fix_handicaps() == 0


def test_unknown_bookmaker_handicap_is_asked_once(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    row = lambda line, t: dict(krka(line, t), _book="Codere")
    res = _ingest(monkeypatch, [row(-1, "C1")])
    assert res["ask_hcap"] == {"Codere": "Krka -1"}
    assert db.get_bet(UID, res["new"][0])["line"] == -1                # left as read until answered
    m = bot.hcap_question("Codere", "Krka -1")
    data = m["reply_markup"].inline_keyboard[0][0].callback_data
    assert data == "hc:e:Codere"
    edits = []

    async def edit(text, **kw):
        edits.append(text)
    q = NS(data=data, from_user=NS(id=UID), message=NS(chat_id=1), edit_message_text=edit,
           answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=None, user_data={})))
    assert "1 apuesta corregida" in edits[0]
    assert db.get_bet(UID, res["new"][0])["line"] == -1.5                # the stored one follows the answer
    again = _ingest(monkeypatch, [row(-2, "C2")])
    assert again["ask_hcap"] == {} and db.get_bet(UID, again["new"][0])["line"] == -2.5
    assert service.unknown_hcap_books(UID) == {}
    service.set_hcap_rule(UID, "Sportium", "asian")
    sp = _ingest(monkeypatch, [dict(krka(-1, "S1"), _book="Sportium")])
    assert sp["ask_hcap"] == {} and db.get_bet(UID, sp["new"][0])["line"] == -1


def test_three_way_minus_one_and_its_draw_make_asian_minus_one(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [
        dict(krka(-1, "O/1/7"), odds=2.5, stake=15, event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe",
             sport="Football", selection="Real Madrid -1"),
        dict(raw_bet(event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe", market_type="EURO_HANDICAP",
                     team_side="draw", home_handicap=-1, line=None, selection="Empate (Real Madrid -1)",
                     odds=4.0, stake=5, placed_at="2026-12-02 15:11", ticket_id="O/1/8"), _book="Betfair")])
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "Gamester"))
    gid, f, label = service.make_group(UID, res["new"], allow_approx=False)
    assert "-1" in label and "1.5" not in label and abs(f.odds - 1.875) < 1e-3 and abs(f.stake - 20) < 1e-6


def _rm_and_draw(monkeypatch, draw_stake, draw_odds=4.0, tickets=("D/1", "D/2")):
    return _ingest(monkeypatch, [
        dict(krka(-1, tickets[0]), odds=2.5, stake=15, event="Real Madrid vs Getafe", home="Real Madrid",
             away="Getafe", sport="Football", selection="Real Madrid -1"),
        dict(raw_bet(event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe", market_type="EURO_HANDICAP",
                     team_side="draw", home_handicap=-1, line=None, selection="Empate (Real Madrid -1)",
                     odds=draw_odds, stake=draw_stake, placed_at="2026-12-02 15:11", ticket_id=tickets[1]),
             _book="Betfair")])


def _save_all(res):
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "Gamester"))
    return service.auto_merge(UID, res["new"])


def test_minus_one_and_a_half_with_its_draw_join_on_their_own(fresh_db, monkeypatch):
    merged = _save_all(_rm_and_draw(monkeypatch, 5))          # the draw refunds the 20 staked
    assert len(merged) == 1
    gid, label, legs, kind = merged[0]
    g = db.get_group(UID, gid)
    assert kind == "asian" and label == "Real Madrid AH -1" and len(legs) == 2
    assert abs(g["odds"] - 1.875) < 1e-3 and abs(g["stake"] - 20) < 1e-6


def test_draw_refunding_half_makes_minus_one_and_a_quarter(fresh_db, monkeypatch):
    merged = _save_all(_rm_and_draw(monkeypatch, 2.5))        # 10 back of 17.50: about half
    assert [m[1] for m in merged] == ["Real Madrid AH -1.25"]


def test_draw_close_enough_still_joins_but_far_off_does_not(fresh_db, monkeypatch):
    assert [m[1] for m in _save_all(_rm_and_draw(monkeypatch, 5.5))] == ["Real Madrid AH -1"]   # 22 back of 20.50
    # 40 back of 25: about what winning by 2 pays (37.50), so it is really -0.5
    assert [m[1] for m in _save_all(_rm_and_draw(monkeypatch, 10, tickets=("D/3", "D/4")))] == ["Real Madrid AH -0.5"]
    assert _save_all(_rm_and_draw(monkeypatch, 25, tickets=("D/5", "D/6"))) == []                 # 100 back of 40


def test_draw_placed_later_joins_the_handicap_already_saved(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [dict(krka(-1, "L/1"), odds=2.5, stake=15, event="Real Madrid vs Getafe",
                                     home="Real Madrid", away="Getafe", sport="Football", selection="Real Madrid -1")])
    assert _save_all(res) == []
    draw = _ingest(monkeypatch, [dict(raw_bet(
        event="Real Madrid vs Getafe", home="Real Madrid", away="Getafe", market_type="EURO_HANDICAP",
        team_side="draw", home_handicap=-1, line=None, selection="Empate (Real Madrid -1)", odds=4.0, stake=5,
        placed_at="2026-12-02 18:40", ticket_id="L/2"), _book="Betfair")])
    assert [m[1] for m in _save_all(draw)] == ["Real Madrid AH -1"]


# ── An OddsHub bet (Real Madrid to win) and an alert's two Betfair handicaps on the same match ──

HEAD = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
OH_CSV = HEAD + "2026-12-02T14:00:00.000Z,Football,Spain - LaLiga,Getafe v Real Madrid,ML,away,,Betfair,1.55,10,pending,,,\n"
RM_PICK = {"home": "Getafe", "away": "Real Madrid", "market": "Real Madrid Handicap -1", "line": -1.0,
        "odds": 2.4, "sport": "Football", "date": None}


def rm_bf(**kw):
    base = dict(event="Getafe v Real Madrid", home="Getafe", away="Real Madrid", sport="Football",
                placed_at="2026-12-02 15:20", stake=10)
    base.update(kw)
    return dict(raw_bet(**base), _book="Betfair")


RM_ML = lambda: rm_bf(market_raw="Cuotas de partido", market_type="MATCH_1X2", team_side="away", line=None,
                selection="Real Madrid", odds=1.55, placed_at="2026-12-02 15:00", ticket_id="O/9/1")
RM_H1 = lambda: rm_bf(market_raw="Apuestas con hándicap", market_type="ASIAN_HANDICAP", team_side="away", line=-1,
                selection="Real Madrid -1", odds=2.4, ticket_id="O/9/2")
RM_H2 = lambda: rm_bf(market_raw="Apuestas con hándicap", market_type="ASIAN_HANDICAP", team_side="away", line=-2,
                selection="Real Madrid -2", odds=4.2, ticket_id="O/9/3", placed_at="2026-12-02 15:21")




def _alert_shape(res):
    sg = picks.suggestions(UID, [db.get_bet(UID, i) for i in res["new"]])
    return {db.get_bet(UID, i)["selection"]: None if i not in sg else "otro mercado" if sg[i]["other_market"]
            else sg[i]["tipster_id"] for i in res["new"]}


def test_oddshub_bet_on_the_alert_match_when_the_csv_came_first(fresh_db, monkeypatch):
    service.import_oddshub(UID, OH_CSV)
    pick("BetAlert", "Line Divergence", "2026-12-02 15:15", RM_PICK)
    res = _ingest(monkeypatch, [RM_ML(), RM_H1(), RM_H2()])
    alert = picks.tipster_named(UID, "BetAlert")
    assert res["dups"] == 1 and res["known"] == {"OddsHub": 1}               # remembered, not asked
    assert _alert_shape(res) == {"Real Madrid -1.5 (Betfair -1)": alert, "Real Madrid -2.5 (Betfair -2)": alert}
    assert "Real Madrid AH -2.5 / -1.5" in bot.batch_message(UID, res)["text"]


def test_oddshub_bet_on_the_alert_match_when_the_history_came_first(fresh_db, monkeypatch):
    pick("BetAlert", "Line Divergence", "2026-12-02 15:15", RM_PICK)
    res = _ingest(monkeypatch, [RM_ML(), RM_H1(), RM_H2()])
    alert = picks.tipster_named(UID, "BetAlert")
    # Betfair's "Cuotas de partido" is the match winner: not the handicap alert's bet
    assert _alert_shape(res) == {"Real Madrid": "otro mercado", "Real Madrid -1.5 (Betfair -1)": alert,
                                 "Real Madrid -2.5 (Betfair -2)": alert}
    ml = next(i for i in res["new"] if db.get_bet(UID, i)["selection"] == "Real Madrid")
    assert service.import_oddshub(UID, OH_CSV)["claimed"] == [ml]
    assert db.get_bet(UID, ml)["state"] == db.OUTSIDE


def test_screenshot_of_a_channel_pick_is_kept_as_a_pick(fresh_db, monkeypatch):
    """A capture of Betinum's message (an unplaced bet365 slip) has no bet in it:
    it becomes a pick, Betinum's by the channel name at the top."""
    shown = []

    async def no_bets(*a, **k):
        return [], 0

    async def fake_read(images=(), text=""):
        return [{"from_image": True, "source": "PREMIUM - BETINUM", "date": "2026-12-04", "sport": "Ice Hockey",
                 "home": "HC 05 Banska Bystrica", "away": "Spisska Nova Ves",
                 "market": "Draw No Bet HC 05 Banska Bystrica", "line": None, "odds": 1.8}]

    class Status:
        async def edit_text(self, text=None, **kw):
            shown.append(text)

    class Bot:
        async def send_message(self, chat_id, text, **kw):
            shown.append(text)
            return Status()
    monkeypatch.setattr(service, "extract", no_bets)
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    asyncio.run(bot._process(NS(bot=Bot()), 1, UID, images=[(b"x", "image/png")]))
    p = db.recent_picks(UID, 1)[0]
    assert db.tipster(p["tipster_id"])["name"] == "Betinum" and p["home"] == "HC 05 Banska Bystrica"
    assert shown[-1].startswith("No es una apuesta hecha") and "Betinum" in shown[-1]
    # the next capture from that channel goes to Betinum too; one with no pick at all says so
    async def nothing(images=(), text=""):
        return []
    monkeypatch.setattr(bot, "extract_picks", nothing)
    asyncio.run(bot._process(NS(bot=Bot()), 1, UID, images=[(b"x", "image/png")]))
    assert shown[-1] == "No he encontrado ninguna apuesta."


# ── Cases from a real day: OddsHub stakes in units, (F)/(W), a winner for a -0.75 alert ──

OH_UNITS = HEAD + ("2026-12-03T09:02:00.000Z,Football,India - Bangalore,FC Agniputhra v SC Bengaluru,ML,away,,"
                   "Betfair ES,1.62,1.25,won,0.77,,\n"
                   "2026-12-02T21:10:00.000Z,Basketball,Brazil - NBB,Esporte Clube Uniao Corinthians v Fortaleza Basquete Cearense,"
                   "Spread,away,-11.5,Betfair ES,1.85,1.12,lost,-1.12,,\n")          # the home side's line, as exported
AGNI_ML = lambda: dict(raw_bet(event="FC Agniputhra vs Sporting Club Bengaluru", home="FC Agniputhra",
                               away="Sporting Club Bengaluru", market_raw="Cuotas de partido", market_type="MATCH_1X2",
                               team_side="away", line=None, selection="Sporting Club Bengaluru", odds=1.60, stake=12.5,
                               status="won", payout=20.0, placed_at="2026-12-03 10:04", ticket_id="O/7/1"), _book="Betfair")
FORT = lambda: dict(raw_bet(event="Esporte Clube Uniao Cor vs Fortaleza Basquete Cear", home="Esporte Clube Uniao Cor",
                            away="Fortaleza Basquete Cear", sport="Basketball", market_raw="Hándicap",
                            market_type="ASIAN_HANDICAP", team_side="away", line=11.5,
                            selection="Fortaleza Basquete Cear +11.5", odds=1.85, stake=11.2, status="lost", payout=0,
                            placed_at="2026-12-02 22:12", ticket_id="O/7/2"), _book="Betfair")


def test_oddshub_units_csv_first_then_history_in_euros(fresh_db, monkeypatch):
    service.import_oddshub(UID, OH_UNITS)
    res = _ingest(monkeypatch, [AGNI_ML(), FORT()])
    assert res["new"] == [] and res["dups"] == 2 and res["known"] == {"OddsHub": 2}


def test_history_in_euros_first_then_oddshub_units_csv_claims_them(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [AGNI_ML(), FORT()])
    r = service.import_oddshub(UID, OH_UNITS)
    assert sorted(r["claimed"]) == sorted(res["new"]) and r["new"] == []
    assert all(db.get_bet(UID, i)["state"] == db.OUTSIDE for i in res["new"])
    assert service.import_oddshub(UID, OH_UNITS)["new"] == []           # again: nothing added


def test_women_written_f_or_w_is_the_same_team():
    from app.matching import same_team
    assert same_team("Fjölnir (W)", "Fjolnir Reykjavik (F)") and same_team("KR Reykjavik (W)", "KR Reykjavik (F)")
    assert not same_team("KR Reykjavik (F)", "KR Reykjavik") and not same_team("F. Bilbao", "Bilbao (F)")


def test_betinum_capture_finds_the_winamax_bet_of_the_women_match(fresh_db):
    tid = picks.tipster_named(UID, "Betinum")
    picks.store(UID, [{"home": "KR Reykjavik (W)", "away": "Fjölnir (W)", "sport": "Basketball",
                       "market": "Point Spread: Fjölnir (W) +33.5", "line": 33.5, "odds": 1.66}],
                tid, None, "2026-12-03", "", dated=True)
    b = draft(event="KR Reykjavik (F) vs Fjolnir Reykjavik (F)", home="KR Reykjavik (F)", away="Fjolnir Reykjavik (F)",
              sport="Basketball", market_raw="Hándicap", market_type="ASIAN_HANDICAP", team_side="away", line=32.5,
              selection="Fjolnir Reykjavik (F) +32.5", odds=1.82, placed_at="2026-12-01 20:02")
    assert (sugg(b) or {}).get("tipster_id") == tid


def test_match_winner_taken_for_a_minus_three_quarters_alert(fresh_db):
    pick("BetAlert", "⚽ Divergence Late Prematch Soft", "2026-12-03 09:59",
         {"home": "FC Agniputhra", "away": "SC Bengaluru", "market": "Handicap 2 (-0.75)", "line": -0.75,
          "odds": None, "sport": "Football", "date": None})
    b = draft(**{k: v for k, v in AGNI_ML().items() if not k.startswith("_")})
    assert (sugg(b) or {}).get("tipster_id") == picks.tipster_named(UID, "BetAlert")


def test_reader_doubt_about_a_betfair_minus_one_push_is_dropped(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [dict(krka(-1, "Q/1"), doubts="con 1-2, el hándicap -1 sería nulo, no perdido",
                                     status="lost", payout=0)])
    b = db.get_bet(UID, res["new"][0])
    assert b["line"] == -1.5 and "nulo" not in (b["review_reasons"] or "") and not b["needs_review"]


def test_oddshub_csv_sent_again_claims_the_history_read_since(fresh_db, monkeypatch):
    service.import_oddshub(UID, OH_UNITS)                                # first: nothing to claim yet
    # a history read in between that didn't know them (as before the fix): drafts in euros
    real, real_split = db.find_unit_twin, db.find_split_sibling
    db.find_unit_twin = db.find_split_sibling = lambda *a, **k: None
    try:
        res = _ingest(monkeypatch, [AGNI_ML(), FORT()])
    finally:
        db.find_unit_twin, db.find_split_sibling = real, real_split
    assert len(res["new"]) == 2
    r = service.import_oddshub(UID, OH_UNITS)
    assert sorted(r["claimed"]) == sorted(res["new"]) and r["new"] == []


def test_a_read_cut_by_a_restart_says_so(fresh_db):
    db.reading_start(1, 55)
    db.reading_start(1, 56)
    db.reading_end(1, 56)                                  # finished normally
    edited = []

    class B:
        async def edit_message_text(self, text, chat_id, message_id):
            edited.append((chat_id, message_id, text))
    asyncio.run(bot.tell_cut_readings(NS(bot=B())))
    assert [(c, m) for c, m, _ in edited] == [(1, 55)] and "reinició" in edited[0][2]
    assert db.readings_cut() == []


def test_two_histories_sent_together_are_read_one_after_another(fresh_db, monkeypatch):
    order, texts = [], []

    async def slow_ingest(user_id, images=(), text="", source="", note=""):
        order.append(("start", text))
        await asyncio.sleep(0.05)
        order.append(("end", text))
        return {"new": [], "updated": [], "dups": 0, "failed": 0, "batch_id": 1}

    class Status:
        def __init__(self, t):
            texts.append(t)
            self.message_id = len(texts)

        async def edit_text(self, text=None, **kw):
            texts.append(text)

    class Bot:
        async def send_message(self, chat_id, text, **kw):
            return Status(text)
    monkeypatch.setattr(service, "ingest", slow_ingest)
    ctx = NS(bot=Bot())

    async def both():
        await asyncio.gather(bot._process(ctx, 1, UID, text="Betfair " + "1" * 40),
                             bot._process(ctx, 1, UID, text="Winamax " + "2" * 40))
    asyncio.run(both())
    assert [o[0] for o in order] == ["start", "end", "start", "end"]          # never both at once
    assert any("En cola" in t for t in texts if t) and db.readings_cut() == []
    assert bot.build_application("1:x", updater=False).update_processor.max_concurrent_updates > 1
    bot._READ_LOCKS.clear()


def test_a_save_to_the_wrong_tipster_can_be_undone(fresh_db, monkeypatch):
    res = _ingest(monkeypatch, [krka(-1, "U/1"), krka(-2, "U/2"), dict(raw_bet(**SHOTS_BET), ticket_id="U/3")])
    tid = picks.tipster_named(UID, "Gamester")
    ids = db.save_batch(UID, res["batch_id"], tid)
    text, kb = bot.saved_view(UID, ids, "Gamester")                    # the two Krka lines get merged
    assert db.get_bet(UID, ids[0])["group_id"]
    undo = kb.inline_keyboard[-1][0]
    assert undo.text == "Deshacer: no son de Gamester"
    v = bot.undo_view(UID)
    assert "3 apuestas leídas" in v["text"]                            # the log of changes
    sent, edits = [], []

    async def edit(text, **kw):
        edits.append(text)

    class B:
        async def send_message(self, chat_id, text, **kw):
            sent.append(text)
    q = NS(data=undo.callback_data, from_user=NS(id=UID), message=NS(chat_id=1, reply_markup=None),
           edit_message_text=edit, answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=B(), user_data={})))
    assert edits[0].startswith("3 apuestas otra vez por guardar")
    bets = [db.get_bet(UID, i) for i in ids]
    assert all(b["state"] == "draft" and b["tipster_id"] is None and b["group_id"] is None for b in bets)
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM groups").fetchone()[0] == 0
    assert sent and "Krka" in sent[0]                                   # shown again to choose


# ── A long read: a short summary, and the bets one at a time ──

def _cb(data):
    edits = []

    async def edit(text=None, **kw):
        edits.append((text, kw.get("reply_markup")))

    async def edit_kb(kb):
        edits.append((None, kb))
    q = NS(data=data, from_user=NS(id=UID), message=NS(chat_id=1, reply_markup=None),
           edit_message_text=edit, edit_message_reply_markup=edit_kb, answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=None, user_data={})))
    return edits[-1]


def test_long_read_is_a_summary_and_a_viewer(fresh_db, monkeypatch):
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    for n in ("Betinum", "BetAlert"):
        picks.tipster_named(UID, n)
    teams = [("Lakers", "Celtics"), ("Bulls", "Knicks"), ("Suns", "Heat"), ("Jazz", "Magic")]
    others = [raw_bet(event="%s vs %s" % t, home=t[0], away=t[1], sport="Basketball",
                      placed_at="2026-12-02 1%d:00" % k, ticket_id="R%d" % k) for k, t in enumerate(teams)]
    others[1]["odds"] = None                                                  # one to check
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="R9")] + others, text="historial")
    m = bot.batch_message(UID, res)
    t = m["text"]
    assert "<b>5 por guardar</b>" in t and "1 de Gamester, por su pick" in t
    assert "4 sin pick" in t and "⚠️ 1 a revisar" in t and "#" not in t      # no list of bets
    labels = [b.text for r in m["reply_markup"].inline_keyboard for b in r]
    assert labels[:2] == ["Guardar la reconocida", "Ver una a una"]
    assert not any(l in ("Gamester", "Betinum", "BetAlert") for l in labels)       # no stray one-tap "all to X"
    # the viewer: first bet, why it is Gamester's, a button per tipster
    text, kb = _cb("v:%d:0:a" % res["batch_id"])
    assert text.startswith("<b>1 de 5</b>") and "Pick de <b>Gamester</b>: FC Barcelona vs Atl. Madrid" in text
    first = kb.inline_keyboard[0][0]
    assert first.text == "Es de Gamester"
    text, kb = _cb(first.callback_data)
    assert text.startswith("#") and "guardada como" in text and "<b>1 de 4</b>" in text and "Sin pick." in text
    assert kb.inline_keyboard[0][0].text == "Deshacer"
    gid = db.recent_saves(UID)[0]
    assert gid["n"] == 1
    # undo, then OddsHub for one
    text, kb = _cb(kb.inline_keyboard[0][0].callback_data)
    assert "otra vez por guardar" in text and "<b>1 de 5</b>" in text
    oh = next(b for r in kb.inline_keyboard for b in r if b.text == "OddsHub")
    text, kb = _cb(oh.callback_data)
    assert "de OddsHub" in text and "<b>1 de 4</b>" in text
    # only the ones to check
    text, kb = _cb("v:%d:0:w" % res["batch_id"])
    assert "<b>1 de 1</b> (a revisar)" in text and "¿cuota?" in text
    # «Todas a un tipster…» is a second step
    _, kb = _cb("ball:%d" % res["batch_id"])
    assert [b.text for b in kb.inline_keyboard[-1]] == ["⬅️ Volver"]


def test_wipe_absolutely_everything_keeps_only_the_built_in_tipsters(fresh_db, monkeypatch):
    service.import_oddshub(UID, OH_UNITS)
    pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    pick("BetAlert", "Line Divergence", "2026-12-02 15:00", KRKA_PICK)
    db.add_tipster(UID, "Stilian")
    db.add_tipster(UID, "betinum")                                         # another case: not doubled
    res = _ingest(monkeypatch, [krka(-1, "W/1")])
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "Stilian"))
    db.discard(UID, res["new"])
    n, gone = db.wipe_all(UID)
    assert n == 3 and gone == 2                                             # Stilian, OddsHub
    assert sorted(t["name"].lower() for t in db.tipsters(UID)) == ["betalert", "betinum", "gamester"]
    with db.conn() as c:
        for t in ("bets", "picks", "groups", "batches"):
            assert c.execute("SELECT COUNT(*) FROM %s WHERE user_id=?" % t, (UID,)).fetchone()[0] == 0, t
    assert picks.tipster_of_channel(UID, "Line Divergence") == picks.tipster_named(UID, "BetAlert")


def test_pick_after_bets_marked_oddshub_brings_them_back(fresh_db, monkeypatch):
    """Bets first (no pick yet: you marked them OddsHub), then the pick: found."""
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")], text="", images=[(b"x", "image/png")])
    bet = res["new"][0]
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "OddsHub"))
    assert db.get_bet(UID, bet)["state"] == "oddshub"
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    found, tid = picks.late_link(UID, [pid])
    assert [b["id"] for b in found] == [bet] and tid == picks.tipster_named(UID, "Gamester")
    assert db.get_bet(UID, bet)["state"] == "draft"


def test_pick_after_bet_saved_by_hand_with_another_tipster(fresh_db, monkeypatch):
    from types import SimpleNamespace as NS
    res = _ingest(monkeypatch, [dict(raw_bet(**SHOTS_BET), ticket_id="T2")], text="", images=[(b"x", "image/png")])
    bet = res["new"][0]
    db.save_batch(UID, res["batch_id"], picks.tipster_named(UID, "Betinum"))
    pid = pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", GAMESTER)
    sent = []

    async def send_message(chat_id, text, **kw):
        sent.append((text, kw.get("reply_markup")))
    asyncio.run(bot._offer_waiting(NS(bot=NS(send_message=send_message)), 1, UID, [pid]))
    text, kb = sent[0]
    assert "La guardaste como Betinum" in text
    data = kb.inline_keyboard[0][0].callback_data

    async def edit(text, **kw):
        pass
    q = NS(data=data, from_user=NS(id=UID), message=NS(chat_id=1), edit_message_text=edit,
           answer=lambda *a, **k: asyncio.sleep(0))
    asyncio.run(bot.on_callback(NS(callback_query=q), NS(bot=NS(send_message=send_message), user_data={})))
    b = db.get_bet(UID, bet)
    assert b["tipster_id"] == picks.tipster_named(UID, "Gamester") and b["pick_id"] == pid


def test_forward_comment_is_what_you_took(fresh_db, monkeypatch):
    """Alert for one market, you took another: the forward's comment says which."""
    sent, tasks = [], []

    async def fake_read(images=(), text=""):
        return [GAMESTER]

    async def fake_reply(message, text, **kw):
        sent.append(text)
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.2)

    async def run():
        loop = asyncio.get_running_loop()
        ctx = NS(chat_data={}, user_data={}, bot=None,
                 application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
        # Telegram: the comment arrives first, then the forwarded message
        note = NS(from_user=NS(id=UID), chat_id=1, text="más de 1,5 goles Barcelona", reply_to_message=None)
        await bot.on_text(NS(message=note), ctx)
        origin = NS(chat=NS(title="Las Reglas Del Juego", username=None),
                    date=datetime(2026, 12, 2, 14, 22, tzinfo=timezone.utc))
        fwd = NS(forward_origin=origin, from_user=NS(id=UID), chat_id=1, photo=None, document=None,
                 media_group_id=None, text=None, caption="Una apuesta de Gamester.")
        await bot.on_forward(NS(message=fwd), ctx)
        await asyncio.gather(*tasks)
    asyncio.run(run())
    assert len(sent) == 1 and "Cogiste: <b>más de 1,5 goles Barcelona</b>" in sent[0]   # no help, no bets read
    p = db.recent_picks(UID, 1)[0]
    assert p["market"] == "más de 1,5 goles Barcelona" and p["line"] == 1.5
    b = draft(**dict(SHOTS_BET, market_raw="Más de 1,5 goles - Barcelona", market_type="TOTAL",
                     selection="Barcelona más de 1.5", line=1.5, team_side="over"))
    s = sugg(b)
    assert s and s["sure"] and s["pick_id"] == p["id"]


def test_short_text_without_forward_is_answered(fresh_db, monkeypatch):
    sent, tasks = [], []

    async def fake_reply(message, text, **kw):
        sent.append(text)
    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.05)

    async def run():
        loop = asyncio.get_running_loop()
        ctx = NS(chat_data={}, user_data={}, application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
        await bot.on_text(NS(message=NS(from_user=NS(id=UID), chat_id=1, text="hola", reply_to_message=None)), ctx)
        await asyncio.gather(*tasks)
    asyncio.run(run())
    assert sent == [bot.HELP]


GOZ = dict(event="Goztepe vs Erciyes 38 FSK", home="Goztepe", away="Erciyes 38 FSK", sport="Football",
           placed_at="2026-12-03 17:34")


def test_team_total_pick_is_not_the_match_total(fresh_db):
    """BetAlert: Goztepe over 2.5 (its goals). The match's over 3.5 was OddsHub's."""
    for market in ("Goztepe Total Over (2.5)", "Home Total Over 2.5", "Over 2.5", "Goztepe vs Erciyes 38 FSK: Over 2.5"):
        db.init()
        pid = pick("BetAlert", "Prelive Hard", "2026-12-03 17:20", {
            "home": "Goztepe", "away": "Erciyes 38 FSK", "market": market, "line": 2.5, "odds": 1.5,
            "sport": "Football", "date": None})
        team = draft(**dict(GOZ, market_raw="Goles de Goztepe", market_type="TEAM_TOTAL",
                            selection="Goztepe Más de 2.5", team_side="over", line=2.5, odds=1.5))
        # the slip may be read as a plain total: still the team's
        team2 = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                             selection="Goztepe Más de 2.5", team_side="over", line=2.5, odds=1.5))
        match = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                             selection="Más de 3.5", team_side="over", line=3.5, odds=1.8))
        assert sugg(team)["sure"] and sugg(team)["pick_id"] == pid
        assert sugg(team2)["sure"] and sugg(team2)["pick_id"] == pid, market
        m = sugg(match)
        assert m and not m["sure"] and (m["other_market"] or m["doubt"]), market   # to look at, not saved
        db.delete_pick(UID, pid)


def test_names_with_letters_the_bookmaker_drops(fresh_db):
    """Pinnacle 'Hørsholm 79ers (W)', Betfair 'Hrsholm 79ers Women'."""
    pid = pick("BetAlert", "Pinnacle Late Prematch Hard", "2026-12-03 17:40", {
        "home": "AKS Falcon (W)", "away": "Hørsholm 79ers (W)", "market": "Away spread +19.00 -> +14.00",
        "line": 14.0, "odds": None, "sport": "Basketball", "date": None})
    b = draft(event="AKS Falcon Women vs Hrsholm 79ers Women", home="AKS Falcon Women", away="Hrsholm 79ers Women",
              sport="Basketball", market_raw="Hándicap asiático", market_type="ASIAN_HANDICAP",
              selection="Hrsholm 79ers Women (+18.5) AH", team_side="away", line=18.5, odds=1.8,
              placed_at="2026-12-03 17:47")
    s = sugg(b)
    assert s and s["sure"] and s["pick_id"] == pid


def test_oddshub_export_claims_the_betfair_bet_with_initials(fresh_db, monkeypatch):
    """OddsHub 'Erciyes 38 Futbol Kulubu Spor', Betfair 'Erciyes 38 FSK'."""
    res = _ingest(monkeypatch, [dict(raw_bet(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                                                   selection="Más de 3.5", team_side="over", line=3.5, odds=1.8,
                                                   stake=10)), ticket_id="O/1/1")])
    csv = ("Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"
           "2026-12-03T16:36:03.194Z,Football,Turkiye - Turkiye Kupasi,Goztepe Izmir v Erciyes 38 Futbol Kulubu Spor,"
           "Totals,over,3.5,Betfair ES,1.8,1.7,won,1.36,1.515,11.32\n")
    assert service.import_oddshub(UID, csv)["claimed"] == res["new"]


def test_team_total_read_as_plain_total_still_leaves_the_match_total_in_doubt(fresh_db):
    """The user's case: both read as TOTAL, the pick only says 'Over 2.5'."""
    pid = pick("BetAlert", "Prelive Hard", "2026-12-03 17:20", {
        "home": "Goztepe", "away": "Erciyes 38 FSK", "market": "Over 2.5", "line": 2.5, "odds": 1.5,
        "sport": "Football", "date": None})
    match = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                         selection="Más de 3.5", team_side="over", line=3.5, odds=1.8))
    team = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL", placed_at="2026-12-03 17:40",
                        selection="Goztepe Más de 2.5", team_side="over", line=2.5, odds=1.5))
    got = picks.suggestions(UID, [match, team])
    assert got[team["id"]]["sure"] and got[team["id"]]["pick_id"] == pid
    assert not got[match["id"]]["sure"] and got[match["id"]]["doubt"]


def test_any_worse_fit_on_the_same_pick_is_to_review(fresh_db):
    """Over and under of the same pick's match: the one the pick says is its, the other to look at."""
    pick("BetAlert", "Prelive Hard", "2026-12-03 17:20", {
        "home": "Goztepe", "away": "Erciyes 38 FSK", "market": "Over 2.5", "line": 2.5, "odds": 1.5,
        "sport": "Football", "date": None})
    over = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                        selection="Más de 2.5", team_side="over", line=2.5, odds=1.5))
    under = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                         selection="Menos de 3.5", team_side="under", line=3.5, odds=1.4))
    got = picks.suggestions(UID, [over, under])
    assert got[over["id"]]["sure"] and not got[under["id"]]["sure"] and got[under["id"]]["other_market"]


def test_same_pick_without_line_two_bets_both_to_review(fresh_db):
    """The pick read without its line: nothing tells them apart, so neither is taken."""
    for market in ("Over", None):
        pid = pick("BetAlert", "Prelive Hard", "2026-12-03 17:20", {
            "home": "Goztepe", "away": "Erciyes", "market": market, "line": None, "odds": 1.5,
            "sport": "Football", "date": None})
        match = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL",
                             selection="Más de 3.5", team_side="over", line=3.5, odds=1.8))
        team = draft(**dict(GOZ, market_raw="Más/menos goles", market_type="TOTAL", placed_at="2026-12-03 17:40",
                            selection="Goztepe Más de 2.5", team_side="over", line=2.5, odds=1.5))
        got = picks.suggestions(UID, [match, team])
        assert got[match["id"]]["doubt"] and got[team["id"]]["doubt"], market
        db.delete_pick(UID, pid)
        db.discard(UID, [match["id"], team["id"]])


def test_line_inside_the_market_counts(fresh_db):
    assert picks.pick_line({"market": "Total Over (2.5)", "line": None}) == 2.5
    assert picks.pick_line({"market": "Erciyes 38 Over 2,5", "line": None}) == 2.5
    assert picks.pick_line({"market": "Over 2.5", "line": 3.0}) == 3.0


DIV_TEXT = ("🔴⚽ Cameroon Elite One\n⏰ starts in 0s  Victoria Utd Limbe vs APEJES Academy\nTotal Over (3.0) Bet365\n"
            "Pinnacle (4.25)\nΔ 1.25 for 14m 26s")


def test_line_alert_lines_are_not_odds_and_names_half_alike(fresh_db):
    """BetAlert Divergence: (3.0) and (4.25) are lines. 'APEJES Academy' is Betfair's 'Apejes de Mfou'."""
    read = {"home": "Victoria Utd Limbe", "away": "APEJES Academy", "market": "Total Over (3.0)", "line": 3.0,
            "odds": 4.25, "sport": "Football", "date": None}                 # the model's slip
    pid = pick("BetAlert", "Divergence Late Prematch Hard", "2026-12-03 15:05", read, text=DIV_TEXT)
    p = db.get_pick(UID, pid)
    assert p["odds"] is None and p["line"] == 3.0
    b = draft(event="Victoria United Limbe vs Apejes de Mfou", home="Victoria United Limbe", away="Apejes de Mfou",
              sport="Football", market_raw="Más/menos goles", market_type="TOTAL", selection="Más de 3.5",
              team_side="over", line=3.5, odds=1.95, placed_at="2026-12-03 15:15")
    s = sugg(b)
    assert s and s["sure"] and s["pick_id"] == pid
    # names that only share a common word are not the same club
    from app.picks import _half_same
    assert not _half_same("Leeds United", "Newcastle United") and not _half_same("APEJES Academy", "Coton Academy")


def test_saved_line_alerts_are_repaired(fresh_db):
    tid = picks.tipster_named(UID, "BetAlert")
    pid = db.add_pick(UID, tipster_id=tid, channel="Divergence", posted_at="2026-12-03 15:05", sport="Football",
                      home="Victoria Utd Limbe", away="APEJES Academy", event="Victoria Utd Limbe vs APEJES Academy",
                      market="Total Over (3.0)", line=None, odds=4.25, text=DIV_TEXT)
    picks.repair_divergence()
    p = db.get_pick(UID, pid)
    assert p["odds"] is None and p["line"] == 3.0


FORT_ROW = ("2026-12-02T21:12:15.806Z,Basketball,Brazil - NBB,EC Uniao Corinthians v Fortaleza Basquete Cearense,"
            "Spread,away,-11.5,Betfair ES,1.85,1.87,lost,-1.87,2.19,-23.37\n")
OH_HEAD = "Date,Sport,League,Event,Market,Selection,Line,Bookmaker,Odds,Stake,Result,Profit,Closing Odds,CLV %\n"


def fortaleza_draft(monkeypatch):
    return _ingest(monkeypatch, [dict(raw_bet(
        event="Esporte Clube Uniao Cor vs Fortaleza Basquete Cear", home="Esporte Clube Uniao Cor",
        away="Fortaleza Basquete Cear", sport="Basketball", market_raw="Hándicap asiático",
        market_type="ASIAN_HANDICAP", selection="Fortaleza Basquete Cear AH +11.5", team_side="away", line=11.5,
        odds=1.85, stake=11.2, placed_at="2026-12-02 22:12", ticket_id="O/7/7"), _book="Betfair")])


def test_oddshub_away_spread_is_the_away_teams_line(fresh_db, monkeypatch):
    """OddsHub 'away -11.5' is Fortaleza +11.5 (the home side's line); 'EC' is 'Esporte Clube'."""
    from app import oddshub
    r = oddshub.parse(OH_HEAD + FORT_ROW)[0]
    assert r["line"] == 11.5 and r["selection"] == "Fortaleza Basquete Cearense +11.5"
    res = fortaleza_draft(monkeypatch)
    assert service.import_oddshub(UID, OH_HEAD + FORT_ROW)["claimed"] == res["new"]


def test_oddshub_away_spreads_imported_before_are_fixed_once(fresh_db, monkeypatch):
    from app import oddshub
    real_pick = oddshub._pick
    # imported as it was read before: the home side's line kept as the away team's
    monkeypatch.setattr(oddshub, "_pick", lambda m, s, line, h, a: real_pick(m, "AWAY", line, h, a)[:1]
                        + ("away", "%s %+g" % (a, line), line))
    service.import_oddshub(UID, OH_HEAD + FORT_ROW)
    monkeypatch.setattr(oddshub, "_pick", real_pick)
    old = db.bets_where(UID, "state=?", (db.OUTSIDE,))[0]
    assert old["line"] == -11.5
    res = fortaleza_draft(monkeypatch)
    assert db.get_bet(UID, res["new"][0])["state"] == "draft"
    assert service.fix_oddshub_away_spreads() == 1
    assert db.get_bet(UID, old["id"])["line"] == 11.5
    assert db.get_bet(UID, res["new"][0])["state"] == db.OUTSIDE            # recognised as OddsHub's now
    assert service.fix_oddshub_away_spreads() == 0                           # once


def _note_env(monkeypatch, reads):
    sent = []

    async def fake_read(images=(), text=""):
        reads.append(text)
        if "asia" not in text.lower():
            return []
        return [{"from_image": False, "source": "sus tg" if "sus tg" in text.lower() else None, "date": None,
                 "sport": "Basketball", "home": "Asia Lions", "away": None, "market": "Asia Lions -2.5",
                 "line": -2.5, "odds": None}]

    async def fake_reply(message, text, **kw):
        sent.append(text)
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    return sent, NS(from_user=NS(id=UID), chat_id=1)


def test_tipster_in_line(fresh_db):
    tid = picks.tipster_named(UID, "Sus TG")
    assert bot.tipster_in_line(UID, "asia lions -2.5 sus tg") == (tid, "asia lions -2.5")
    assert bot.tipster_in_line(UID, "asia lions -2.5 de sus tg") == (tid, "asia lions -2.5")
    assert bot.tipster_in_line(UID, "Asia Lions -2.5 → (Sus TG)") == (tid, "Asia Lions -2.5")
    assert bot.tipster_in_line(UID, "sus tg: asia lions -2.5") == (tid, "asia lions -2.5")
    assert bot.tipster_in_line(UID, "asia lions -2.5") is None
    assert bot.tipster_in_line(UID, "sus tg") is None


def test_one_line_pick_with_known_tipster(fresh_db, monkeypatch):
    tid = picks.tipster_named(UID, "sus tg")
    reads = []
    sent, msg = _note_env(monkeypatch, reads)
    assert asyncio.run(bot._note_pick(None, msg, "asia lions -2.5 sus tg"))
    assert reads == ["asia lions -2.5 sus tg"]          # the whole line: the reader confirms the name
    p = db.recent_picks(UID)[0]
    assert p["tipster_id"] == tid and "Pick de sus tg" in sent[0]


def test_one_line_pick_with_new_tipster(fresh_db, monkeypatch):
    sent, msg = _note_env(monkeypatch, [])
    assert asyncio.run(bot._note_pick(None, msg, "asia lions -2.5 sus tg"))
    p = db.recent_picks(UID)[0]
    assert db.tipster(p["tipster_id"])["name"] == "sus tg" and "Tipster nuevo" in sent[0]


def test_one_line_pick_without_tipster_asks(fresh_db, monkeypatch):
    sent, msg = _note_env(monkeypatch, [])
    assert asyncio.run(bot._note_pick(None, msg, "asia lions -2.5"))
    assert db.recent_picks(UID)[0]["tipster_id"] is None and "¿De qué tipster es?" in sent[0]


def test_one_line_that_is_not_a_pick(fresh_db, monkeypatch):
    reads = []
    sent, msg = _note_env(monkeypatch, reads)
    assert not asyncio.run(bot._note_pick(None, msg, "over local"))
    assert not asyncio.run(bot._note_pick(None, msg, "asia lions -2.5 a 1.90 10€"))   # a bet: read as before
    assert reads == ["over local"] and not db.recent_picks(UID)


def test_pick_prefix_with_new_two_word_tipster(fresh_db, monkeypatch):
    sent, msg = _note_env(monkeypatch, [])
    asyncio.run(bot._save_manual_pick(None, msg, "sus tg asia lions -2.5", [], ""))
    p = db.recent_picks(UID)[0]
    assert db.tipster(p["tipster_id"])["name"] == "sus tg"


def test_a_draw_that_makes_up_a_draw_no_bet_pick_is_the_picks(fresh_db):
    """"Betis sin empate" placed as Betis 1X2 7.5 @ 2.10 + draw 3 @ 3.50 (= AH 0 @ 1.50):
    the draw is the pick's too, and both are joined."""
    pick("Pepe", "PEPE", "2026-12-04 15:20", {"home": "Betis", "away": "Sevilla", "market": "Betis sin empate",
                                             "line": 0, "odds": 1.5, "sport": "Football", "date": None})
    base = dict(event="Betis vs Sevilla", home="Betis", away="Sevilla", market_type="MATCH_1X2", line=None,
                home_handicap=None, placed_at="2026-12-04 15:40")
    home = draft(**base, market_raw="1X2 - Betis", selection="Betis", team_side="home", odds=2.1, stake=7.5)
    draw = draft(**base, market_raw="1X2 - Empate", selection="Empate", team_side="draw", odds=3.5, stake=3)
    tid = picks.tipster_named(UID, "Pepe")
    got = picks.suggestions(UID, [home, draw])
    assert got[home["id"]]["sure"] and got[draw["id"]]["sure"] and got[draw["id"]]["tipster_id"] == tid
    ids = db.save_batch(UID, home["batch_id"], tid) + db.save_batch(UID, draw["batch_id"], tid)
    (f, legs), = service.suggest_groups(UID, ids)
    assert (f.side, f.line, f.odds, f.stake, f.exact) == ("home", 0.0, 1.5, 10.5, True)


def test_a_draw_that_does_not_refund_is_not_taken_for_the_pick(fresh_db):
    pick("Pepe", "PEPE", "2026-12-04 15:20", {"home": "Betis", "away": "Sevilla", "market": "Betis sin empate",
                                             "line": 0, "odds": 1.5, "sport": "Football", "date": None})
    base = dict(event="Betis vs Sevilla", home="Betis", away="Sevilla", market_type="MATCH_1X2", line=None,
                home_handicap=None, placed_at="2026-12-04 15:40")
    home = draft(**base, market_raw="1X2 - Betis", selection="Betis", team_side="home", odds=2.1, stake=7.5)
    draw = draft(**base, market_raw="1X2 - Empate", selection="Empate", team_side="draw", odds=3.5, stake=10)
    assert not picks.suggestions(UID, [home, draw])[draw["id"]]["sure"]


YARMANYA = dict(event="Yarmanya United vs Kachin United FC", home="Yarmanya United", away="Kachin United FC",
                market_raw="Total de goles - Más de 5,5", market_type="TOTAL", selection="Más de 5,5",
                team_side="over", line=5.5, home_handicap=None, odds=2.0, placed_at="2026-12-03 10:33")


def test_betalert_first_line_is_the_pick_and_another_name_of_the_rival(fresh_db):
    """BetAlert: 'Yarmanya United FC vs Manaw FC · Total Over (5.5) @ 1.98' in
    bold, 'Total Under (5.5) @ 3.15' under it; Winamax calls the rival Kachin
    United FC and pays 2.0. The first line is the pick, the odds only a reference."""
    tid = picks.tipster_named(UID, "BetAlert")
    read = [{"home": "Yarmanya United FC", "away": "Manaw FC", "market": "Total Over (5.5)", "line": 5.5, "odds": 1.98, "sport": "Football"},
            {"home": "Yarmanya United FC", "away": "Manaw FC", "market": "Total Under (5.5)", "line": 5.5, "odds": 3.15, "sport": "Football"}]
    ids = picks.store(UID, read, tid, "Betfair Hard", "2026-12-03 10:30", "x")
    assert len(ids) == 1 and db.get_pick(UID, ids[0])["market"] == "Total Over (5.5)"
    s = sugg(draft(**YARMANYA))
    assert s and s["sure"] and s["pick_id"] == ids[0]
    # a day later it is not that match any more (one team alike is not enough)
    assert sugg(draft(**dict(YARMANYA, placed_at="2026-12-04 15:00"))) is None
    # tennis: one player plays every day
    assert sugg(draft(**dict(YARMANYA, sport="Tennis"))) is None


def test_old_betalert_reference_lines_are_dropped(fresh_db):
    tid = picks.tipster_named(UID, "Gamester")            # stored as two picks by an older version
    ids = picks.store(UID, [dict(GAMESTER), dict(GAMESTER, market="Número de tiros Más de 29,5")], tid, "c", "2026-12-02 15:22", "alert")
    with db.conn() as c:
        c.execute("UPDATE tipsters SET name='BetAlert' WHERE id=?", (tid,))
    assert picks.drop_betalert_refs() == 1
    assert db.get_pick(UID, ids[0]) and not db.get_pick(UID, ids[1])


def test_a_one_team_draw_no_bet_pick_is_not_a_draw_pick(fresh_db):
    """SUS tg: "Mashhad" · "Apuesta sin empate", placed as Mashhad 7.5 @ 2.10 +
    draw 3 @ 3.50. "sin empate" names the draw to rule it out: the team bet is
    the pick's, and the draw with it."""
    pick("SUS tg", "SUS tg", "2026-12-04 12:20", {"home": "Mashhad", "away": None, "market": "Apuesta sin empate",
                                                  "line": None, "odds": None, "sport": "Football", "date": None})
    base = dict(event="FC Tzofi Haifa vs FC Mashhad", home="FC Tzofi Haifa", away="FC Mashhad",
                market_type="MATCH_1X2", line=None, home_handicap=None, placed_at="2026-12-04 12:36")
    team = draft(**base, market_raw="Cuotas de partido", selection="FC Mashhad", team_side="away", odds=2.1, stake=7.5)
    draw = draft(**base, market_raw="Cuotas de partido", selection="Empate", team_side="draw", odds=3.5, stake=3)
    got = picks.suggestions(UID, [team, draw])
    assert got[team["id"]]["sure"] and not got[team["id"]]["other_market"]
    assert got[draw["id"]]["sure"] and got[draw["id"]].get("covers") == team["id"]


def test_an_asian_total_pick_is_a_total(fresh_db):
    """BetAlert: "Over 4.75 AH" (an Asian total, not a handicap), placed as
    más de 4.5 and más de 5 at the same stake: both are its bet."""
    pid = pick("BetAlert", "Divergence Late Prematch Soft", "2026-12-04 20:25",
               {"home": "Spain (W)", "away": "Venezuela (W)", "market": "Over 4.75 AH", "line": 4.75,
                "odds": None, "sport": "Football", "date": None})
    base = dict(event="España (F) vs Venezuela (F)", home="España (F)", away="Venezuela (F)",
                market_raw="Total de goles", market_type="TOTAL", team_side="over", home_handicap=None,
                placed_at="2026-12-04 20:27", stake=7)
    five = draft(**base, selection="Más de 5", line=5, odds=1.78)
    half = draft(**base, selection="Más de 4,5", line=4.5, odds=1.54)
    got = picks.suggestions(UID, [five, half])
    for b in (five, half):
        assert got[b["id"]]["sure"] and got[b["id"]]["pick_id"] == pid and not got[b["id"]]["other_market"]
    from app import service
    for b in (five, half):
        db.save_batch(UID, b["batch_id"], got[b["id"]]["tipster_id"], only_bet=b["id"])
    assert [m[1] for m in service.auto_merge(UID, [five["id"], half["id"]])] == ["Más de 4.5 / 5"]


def test_double_chance_and_draw_no_bet_make_up_a_quarter_line(fresh_db):
    """Betinum: "AD Ceuta FC B +0.25 AH", placed as Ceuta o empate + Ceuta sin
    empate: the two halves of +0.25, both the pick's (not one in doubt)."""
    pid = pick("Betinum", "PREMIUM - BETINUM", "2026-12-05 13:09",
               {"home": "Sevilla C", "away": "AD Ceuta FC B", "market": "AD Ceuta FC B +0.25 AH", "line": 0.25,
                "odds": 1.83, "sport": "Football", "date": None})
    base = dict(event="Sevilla FC C vs AD Ceuta B", home="Sevilla FC C", away="AD Ceuta B", line=None,
                home_handicap=None, placed_at="2026-12-05 13:14", stake=7.5)
    dc = draft(**base, market_raw="Doble oportunidad", market_type="DOUBLE_CHANCE", selection="AD Ceuta B o empate",
               team_side="draw_away", odds=1.56)
    dnb = draft(**base, market_raw="Apuesta sin empate", market_type="DNB", selection="AD Ceuta B (sin empate)",
                team_side="away", odds=2.25)
    got = picks.suggestions(UID, [dc, dnb])
    for b in (dc, dnb):
        assert got[b["id"]]["sure"] and got[b["id"]]["pick_id"] == pid, got[b["id"]]
    # saved, the two halves are one bet
    from app import service
    for b in (dc, dnb):
        db.save_batch(UID, b["batch_id"], got[b["id"]]["tipster_id"], only_bet=b["id"])
    merged = service.auto_merge(UID, [dc["id"], dnb["id"]])
    assert len(merged) == 1 and {l["id"] for l in merged[0][2]} == {dc["id"], dnb["id"]}
    assert merged[0][1] == "AD Ceuta B +0.25 (aprox.)"
    # one saved before the label: renamed at start
    with db.conn() as c:
        c.execute("UPDATE groups SET label='AD Ceuta B o empate / AD Ceuta B (sin empate)'")
    assert service.relabel_double_chances() == 1
    assert db.get_group(UID, merged[0][0])["label"] == "AD Ceuta B +0.25 (aprox.)"


def test_team_to_score_the_nth_goal(fresh_db):
    """Flautistadas: "Chelsea marca el 2º gol" @1.94, the bet the same words at
    the same odds: it is its pick, not another market of the match."""
    match = {"home": "Chelsea", "away": "Liverpool", "sport": "Football", "date": None}
    pick("Gamester", "GAMESTER🦈", "2026-12-05 12:00", {**match, "market": "Más de 2,5 goles", "line": 2.5, "odds": 1.7})
    pick("Betinum", "PREMIUM - BETINUM", "2026-12-05 13:00", {**match, "market": "Liverpool -0.25 AH", "line": -0.25, "odds": 2.0})
    pid = pick("Flautistadas", "Flautistadas", "2026-12-05 14:56",
               {**match, "market": "Chelsea marca el 2º gol", "line": None, "odds": 1.94})
    b = draft(event="Chelsea vs Liverpool", home="Chelsea", away="Liverpool", market_raw="2º gol",
              market_type="OTHER", selection="Chelsea marca el 2º gol", team_side="home", line=None,
              home_handicap=None, placed_at="2026-12-05 14:55", odds=1.94, stake=5)
    s = sugg(b)
    assert s["sure"] and s["pick_id"] == pid and not s["other_market"]
    # the other team, or another goal, is not that pick
    for sel, raw in (("Liverpool marca el 2º gol", "2º gol"), ("Chelsea marca el 3er gol", "3er gol")):
        o = draft(event="Chelsea vs Liverpool", home="Chelsea", away="Liverpool", market_raw=raw,
                  market_type="OTHER", selection=sel, team_side=None, line=None, home_handicap=None,
                  placed_at="2026-12-05 14:58", odds=2.1, stake=5)
        assert picks.market_fit(o, db.get_pick(UID, pid)) is None, sel


def test_edit_pick_sign_apart_is_the_line(fresh_db):
    # "Emlak + 19.5" (a space after the sign) is the line +19.5, not the odds 19.5
    assert picks.parse_edit("Emlak + 19.5") == ("Emlak +19.5", 19.5, None)
    assert picks.parse_edit("Emlak + 19.5 @ 1.91") == ("Emlak +19.5", 19.5, 1.91)
    assert picks.parse_edit("Madrid - 1.5") == ("Madrid -1.5", -1.5, None)
    assert picks.parse_edit("Over 2.5 - 1.85") == ("Over 2.5", 2.5, 1.85)
    text = ("🏀 Turkiye TKBSL Women\nBesiktas (W) vs Emlak Konut (W)\nAway spread from +21.00 to +16.00\n"
            "starts in 25m")
    read = {"home": "Besiktas (W)", "away": "Emlak Konut (W)", "market": "Away spread +16.0", "line": 16.0,
            "odds": None, "sport": "Basketball", "date": None}
    pid = pick("BetAlert", "Pinnacle 🏀 Late Prematch Hard", "2026-12-06 14:35", read=read, text=text)
    p = picks.edit(UID, pid, "Emlak + 19.5")
    assert p["market"] == "Emlak +19.5" and p["line"] == 19.5 and p["odds"] is None
    # and a second bet when the line dropped again (+18.5) is the same pick's
    b = draft(sport="Basketball", event="Besiktas JK Women vs Emlak Konut SK Women", home="Besiktas JK Women",
              away="Emlak Konut SK Women", market_raw="Apuestas con hándicap", market_type="HANDICAP",
              selection="Emlak Konut SK Women (+18.5)", team_side="away", line=18.5, home_handicap=-18.5,
              placed_at="2026-12-06 14:38", odds=1.91)
    assert sugg(b)["pick_id"] == pid


GENEVE = {"home": "Baden 54 (W)", "away": "Geneve Elite Basket (W)", "sport": "Basketball"}


def test_forwarded_alert_with_what_you_took_finds_the_other_name(fresh_db):
    """'Geneve Elite Basket (W)' in the alert, 'Ravens de Geneve Women' in the slip:
    the same home team and a word of its own in common, the same day."""
    pid = pick("BetAlert", "Pinnacle 🏀 Late Prematch Hard", "2026-12-19 14:55", GENEVE,
               text="🏀 Switzerland SB League Women\nBaden 54 (W) vs Geneve Elite Basket (W)\n"
                    "Away spread from +11.00 to +6.00\nstarts in 6m")
    picks.edit(UID, pid, "Away +10.5@1.83")
    b = draft(event="Baden Basket 54 Women vs Ravens de Geneve Women", home="Baden Basket 54 Women",
              away="Ravens de Geneve Women", sport="Basketball", market_type="SPREAD", market_raw="Hándicap",
              selection="Ravens de Geneve Women +10.5", line=10.5, odds=1.83, placed_at="2026-12-19 14:54")
    s = sugg(b)
    assert s and s["pick_id"] == pid and s["sure"]
    # 'Real Madrid' / 'Real Sociedad': a word many clubs share is not the same club
    pick("Gamester", "GAMESTER🦈", "2026-12-19 14:00", {"home": "Getafe", "away": "Real Madrid", "sport": "Football",
                                                        "market": "Getafe +1.5", "line": 1.5, "odds": 1.8})
    b2 = draft(event="Getafe vs Real Sociedad", home="Getafe", away="Real Sociedad", sport="Football",
               market_type="SPREAD", selection="Getafe +1.5", line=1.5, odds=1.8, placed_at="2026-12-19 14:10")
    assert not sugg(b2)


def test_the_line_and_odds_you_wrote_are_the_pick(fresh_db):
    """The comment forwarded with the alert ("Under 167.5@1.71") has the bet's
    line and odds: the pick's, even if the slip's market reads oddly."""
    pid = pick("BetAlert", "Divergence LIVE Soft", "2026-12-18 18:48",
               {"home": "Anadolu Efes", "away": "Milano", "sport": "Basketball"},
               text="🔴🏀 Euroleague\n⏱ 1 - 00:00 Anadolu Efes 18:23 Milano\nTotal Under (168.5) Bet365\n"
                    "Pinnacle (164.0)\nΔ 4.5 for 28s")
    picks.edit(UID, pid, "Under 167.5@1.71")
    b = draft(event="Anadolu Efes vs Milano", home="Anadolu Efes", away="Milano", sport="Basketball",
              market_type="TOTAL", market_raw="Hándicap y totales", selection="Menos de 167.5", team_side="under",
              line=167.5, odds=1.71, placed_at="2026-12-18 18:49")
    s = sugg(b)
    assert s and s["pick_id"] == pid and s["sure"] and not s["other_market"]
    # más, not menos: still another market
    b2 = draft(**dict(b, selection="Más de 167.5", team_side="over"))
    assert sugg(b2)["other_market"]
    assert picks.parse_edit("Home -1.5@1.80 21:26") == ("Home -1.5", -1.5, 1.8)


def test_two_way_total_and_a_team_alone(fresh_db):
    """'Total 2-Way Over 170.5' is the match's total, not the away team's (a line
    moved by a point is still it); 'St. Patrick F.C. (descanso)' is the 1st-half winner."""
    pid = pick("SUS tg", "OFM", "2026-12-19 11:40", {"home": "Korfez Basket", "away": "Bursaspor", "sport": "Basketball",
                                                     "market": "Total 2-Way Over 170.5", "line": 170.5, "odds": 1.8})
    b = draft(event="Glint Korfez Basket vs Bursaspor", home="Glint Korfez Basket", away="Bursaspor", sport="Basketball",
              market_type="TOTAL", market_raw="Total de puntos", selection="Más de 171.5", team_side="over", line=171.5, odds=1.8,
              placed_at="2026-12-19 11:41")
    s = sugg(b)
    assert s and s["pick_id"] == pid and not s["other_market"]
    pid = pick("SUS tg", "OFM", "2026-12-19 19:20", {"home": "Saint Patrick FC Zabbar", "away": "Gudja United",
                                                     "sport": "Football", "market": "Home -0.5 First Half",
                                                     "line": -0.5, "odds": 1.75})
    b = draft(event="Zabbar St. Patrick F.C. vs Gudja United", home="Zabbar St. Patrick F.C.", away="Gudja United",
              sport="Football", market_type="OTHER", market_raw="Descanso", selection="St. Patrick F.C. (descanso)",
              odds=1.7, placed_at="2026-12-19 19:25")
    s = sugg(b)
    assert s and s["pick_id"] == pid and not s["other_market"]
    # the other team alone at the break is not it
    b2 = draft(**dict(b, selection="Gudja United (descanso)", team_side="away"))
    assert sugg(b2)["other_market"]


def test_review_finds_what_sending_them_again_would(client, monkeypatch):  # noqa: F811
    """«Revisar todos los picks»: waiting, taken for OddsHub's by hand, saved with another tipster, saved without its pick."""
    import asyncio

    from app import web
    monkeypatch.setattr(sys.modules[__name__], "UID", tests.test_web.UID)
    tips = {n: picks.tipster_named(UID, n) for n in ("Gamester", "Betinum", "OddsHub")}
    towns = [("Zamora", "Lugo"), ("Teruel", "Cuenca"), ("Soria", "Huelva"), ("Burgos", "Ceuta"), ("Oviedo", "Albacete")]
    want = []
    for i, (state, tip) in enumerate([("draft", None), ("oddshub", "OddsHub"), ("saved", "Betinum"), ("saved", "Gamester"), ("draft", None)]):
        home, away = towns[i]
        b = draft(**dict(SHOTS_BET, event="%s vs %s" % (home, away), home=home, away=away, stake=10 + i))
        db.update_bet(UID, b["id"], state=state, tipster_id=tips.get(tip))
        want.append(b["id"])
        if i < 4:
            pick("Gamester", "GAMESTER🦈", "2026-12-02 15:22", dict(GAMESTER, home=home, away=away))
    # one whose message was kept but never read
    now = picks.now_local().strftime("%Y-%m-%d 12:00")
    db.update_bet(UID, want[4], placed_at=now)
    raw = pick("Gamester", "GAMESTER🦈", now, text="el pick de hoy")

    async def read(images=(), text=""):
        await asyncio.sleep(0)
        assert text == "el pick de hoy"
        return [dict(GAMESTER, home="Oviedo", away="Albacete")]
    monkeypatch.setattr(web, "extract_picks", read)
    h = {"X-BT": "1"}
    before = [db.get_bet(UID, i)["state"] for i in want]
    r = client.post("/api/picks/review", json={}, headers=h).json()
    assert (r["linked"], r["read"], r["unsure"]) == (1, 1, 0), r
    assert [db.get_bet(UID, i)["state"] for i in want] == before              # nothing saved by itself
    got = {x["id"]: x for x in r["found"]}
    assert set(got) == {want[0], want[1], want[2], want[4]} and {x["tipster"] for x in r["found"]} == {"Gamester"}
    assert [got[want[i]]["saved_as"] for i in (0, 1, 2, 4)] == ["", "OddsHub", "Betinum", ""] and got[want[4]]["pick_id"] == raw
    s = client.post("/api/picks/review/save", json={"items": r["found"]}, headers=h).json()
    assert s == {"saved": 4}
    for i in want:
        b = db.get_bet(UID, i)
        assert (b["state"], b["tipster_id"]) == ("saved", tips["Gamester"]) and b["pick_id"], i
    r = client.post("/api/picks/review", json={}, headers=h).json()
    assert (r["linked"], r["read"], r["unsure"], r["found"]) == (0, 0, 0, [])
