"""Alerts followed live: the extension's reading of OddsHub becomes one bot
message with where to bet it (EV, stake), edited as the odds move."""
import asyncio
from types import SimpleNamespace as NS

from app import db, live_alerts, staking, web

UID = 7
ALERT = """🔴🏀 Hungary NB I
⏱ 4 - 06:00 Debreceni EAC 85:72 BC Kormend
Home Handicap (-12.5) Bet365
Pinnacle (-16.5)
Δ 4.0 for 30s"""


class Bot:
    def __init__(self):
        self.sent, self.edits = [], []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(text)
        return NS(message_id=len(self.sent))

    async def edit_message_text(self, text, chat_id=None, message_id=None, **kw):
        self.edits.append((message_id, text, kw.get("reply_markup")))


def _body(odds=1.90, **kw):
    rows = [
        # the alert's line: home spread
        {"book": "Speedybet ES", "market": "Spread", "kind": "spread", "side": "a", "hdp": -15.5, "odds": odds,
         "win": 0.58, "lose": 0.42, "push": 0, "how": "exacta"},
        {"book": "PokerStars ES", "market": "Spread", "kind": "spread", "side": "a", "hdp": -15.5, "odds": 1.70,
         "win": 0.58, "lose": 0.42, "push": 0, "how": "exacta"},
        # the other side and another market: not the alert's
        {"book": "PokerStars ES", "market": "Spread", "kind": "spread", "side": "b", "hdp": -15.5, "odds": 1.76,
         "win": 0.42, "lose": 0.58, "push": 0, "how": "exacta"},
        {"book": "PAF ES", "market": "Totals", "kind": "total", "side": "a", "hdp": 176.5, "odds": 1.9,
         "win": 0.62, "lose": 0.38, "push": 0, "how": "modelo"},
    ]
    return dict({"key": "74237002|alert1", "alert": ALERT, "live": True, "until": "20:10",
                 "event": {"id": 74237002, "home": "Debreceni EAC", "away": "BC Kormend", "status": "live",
                           "sport": "basketball", "scores": {"home": 85, "away": 72}}, "rows": rows}, **kw)


def test_alert_message_posted_edited_and_stopped(fresh_db):
    staking.update(UID, "banca 800")
    bot = Bot()
    r = asyncio.run(live_alerts.update(bot, UID, _body()))
    assert r["ok"] and not r["stop"] and len(bot.sent) == 1
    msg = bot.sent[0]
    # like the channel's: league, match with its score, Pinnacle's line (red = closed, not live)
    assert msg.startswith("🟢🏀 Hungary NB I\n⏱ <b>Debreceni EAC 85:72 BC Kormend</b>\n"
                          "📣 Alerta: <b>Debreceni EAC -12,5</b> (Bet365) · Pinnacle <b>-16,5</b>\n")
    # the alert's side with value only: casa · line @odds · EV · stake
    e = {"ev": 0.58 * 1.90 - 1, "win": 0.58, "lose": 0.42, "odds": 1.90}
    assert "Speedybet · Debreceni EAC -15,5 @1,90 · +10 %% · <b>%d €</b>" % staking.stake(UID, e, True)["eur"] in msg
    assert "PokerStars" not in msg and "PAF" not in msg
    # the same reading again: no edit; other odds: the message is edited
    asyncio.run(live_alerts.update(bot, UID, _body()))
    assert not bot.edits
    asyncio.run(live_alerts.update(bot, UID, _body(odds=1.95)))
    assert len(bot.sent) == 1 and bot.edits and "@1,95 ·" in bot.edits[-1][1]
    # it is a BetAlert pick: a bet answered on it counts in the cap
    pid = r["pick_id"]
    staking.note_bet(UID, pid, "20€ -15.5 @1.95 speedybet")
    asyncio.run(live_alerts.update(bot, UID, _body(odds=1.96)))
    assert "Llevas <b>20 €</b>" in bot.edits[-1][1]
    # «Parar»: the extension is told to stop
    assert live_alerts.stop(UID, pid)
    assert asyncio.run(live_alerts.update(bot, UID, _body(odds=2.0)))["stop"]
    # the extension's code: only for alerts, of this user
    code = web.ext_code(UID)
    assert web._verify(code.split("#", 1)[1], "ext") == UID and web._verify(code.split("#", 1)[1], "session") is None


def test_ext_endpoint_needs_the_code(fresh_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://bt.example")
    app = FastAPI()
    app.include_router(web.router)
    bot = Bot()
    app.state.tg = NS(bot=bot)
    c = TestClient(app)
    token = web.ext_code(UID).split("#", 1)[1]
    assert c.post("/api/ext/alert", json=_body()).status_code == 401
    assert c.post("/api/ext/alert", json=_body(), headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.post("/api/ext/ping", headers={"Authorization": "Bearer " + token}).json() == {"ok": True}
    r = c.post("/api/ext/alert", json=_body(), headers={"Authorization": "Bearer " + token})
    assert r.status_code == 200 and r.json()["stop"] is False and len(bot.sent) == 1


def test_separate_alerts_bot(fresh_db):
    """With the alerts bot: only «Parar» on the message, and answering it with
    a bet counts in the alert's cap."""
    from app import alerts_bot
    from telegram.error import Forbidden
    staking.update(UID, "banca 800")
    bot = Bot()
    sent_kw = []
    orig = bot.send_message

    async def send(chat_id, text, **kw):
        sent_kw.append(kw)
        return await orig(chat_id, text, **kw)
    bot.send_message = send
    r = asyncio.run(live_alerts.update(bot, UID, _body(), separate=True))
    kb = sent_kw[0]["reply_markup"].inline_keyboard
    assert [b.callback_data for row in kb for b in row] == ["xs:%d" % r["pick_id"]]
    assert live_alerts.pick_of_message(UID, 1) == r["pick_id"]
    # an answer to it, in the alerts bot
    answers = []

    async def reply_text(text, **kw):
        answers.append(text)
    msg = NS(from_user=NS(id=UID), text="30€ -15.5 @1.90 speedybet\n10€ -16.5 @2.05",
             reply_to_message=NS(message_id=1), reply_text=reply_text)
    asyncio.run(alerts_bot.on_text(NS(message=msg), None))
    assert "Llevas <b>40 €</b>" in answers[-1]
    assert sum(b["stake"] for b in staking.placed(UID, r["pick_id"])) == 40
    # not an answer to an alert: how to do it
    msg.reply_to_message = None
    asyncio.run(alerts_bot.on_text(NS(message=msg), None))
    assert "responde a una con lo que has metido" in answers[-1]
    # the alerts bot never started: the extension is told
    class Shut(Bot):
        async def send_message(self, chat_id, text, **kw):
            raise Forbidden("bot can't initiate conversation with a user")
    out = asyncio.run(live_alerts.update(Shut(), UID, dict(_body(), key="other"), separate=True))
    assert out["ok"] is False and "Iniciar" in out["error"]


def test_alert_not_found_in_oddshub(fresh_db):
    bot = Bot()
    body = {"key": "nf|x", "alert": ALERT, "notfound": "No encuentro ese partido", "event": {"home": "Vellaznimi", "away": "Rahoveci 029"},
            "rows": [], "live": False, "final": True}
    asyncio.run(live_alerts.update(bot, UID, body))
    assert "No encuentro este partido en OddsHub" in bot.sent[0] and "⏰ <b>Vellaznimi vs Rahoveci 029</b>\n" in bot.sent[0]
    assert "⏹ Parado" in bot.sent[0]


def test_alert_gone_red(fresh_db):
    """The channel turned the alert red (Bet365 lost the difference): said, and still followed."""
    bot = Bot()
    staking.update(UID, "banca 800")
    asyncio.run(live_alerts.update(bot, UID, _body(key="g|x", gone=True)))
    assert bot.sent[0].startswith("🔴🏀 Hungary NB I\n⏱ <b>Debreceni EAC 85:72 BC Kormend</b>") and "⏹ Parado" not in bot.sent[0]


def test_market_of_a_cut_alert():
    """Telegram's chat list cut it before «Pinnacle (…)»: the market still comes from it."""
    cut = "Divergence LIVE Soft\n🟢🏀 NCAAB ⏱ 1 - 08:26 Temple 16:16 Wright State Total Over (140.5) Bet3…"
    assert live_alerts._side_of_alert(cut) == ("totals", "a")
    assert live_alerts._side_of_alert("🟢🏀 Germany Pro A ⏱ 2 - 05:00 Artland Dragons 15:26 Crailsheim Merlins Handicap 2 (+16.5) B…") == ("spread", "b")


def test_one_line_per_casa_more_than_7(fresh_db):
    """Only casas with more than 7 % EV, each once: its line with most EV, and on the
    same EV its main line (over / under closest)."""
    staking.update(UID, "banca 800")
    row = lambda book, hdp, side, odds, win: {"book": book, "market": "Spread", "kind": "spread", "side": side, "hdp": hdp,
                                             "odds": odds, "win": win, "lose": 1 - win, "push": 0, "how": "exacta"}
    rows = [row("Winamax ES", -14.5, "a", 1.95, 0.57), row("Winamax ES", -14.5, "b", 1.85, 0.43),     # +11 %, main
            row("Winamax ES", -12.5, "a", 1.60, 0.693), row("Winamax ES", -12.5, "b", 2.30, 0.307),   # +11 %, not main
            row("Winamax ES", -16.5, "a", 2.30, 0.45),                                               # +3,5 %
            row("PAF ES", -15.5, "a", 1.90, 0.565),                                                  # +7,4 %: shown
            row("Luckia ES", -15.5, "a", 1.88, 0.565)]                                               # +6,2 %: not
    bot = Bot()
    asyncio.run(live_alerts.update(bot, UID, dict(_body(), rows=rows)))
    msg = bot.sent[0]
    assert msg.count("Winamax") == 1 and "🟢 Winamax · Debreceni EAC -14,5 @1,95 · +11 %" in msg
    assert "🟢 PAF · Debreceni EAC -15,5 @1,90 · +7 % · <b>0 €</b> (tu mínimo es 8 %)" in msg and "Luckia" not in msg


def test_nothing_sent_without_line_or_value(fresh_db, monkeypatch):
    """None of your casas has the line: nothing sent, follow stops. It has but no
    value: waits 2 minutes for value (sent then), else nothing."""
    staking.update(UID, "banca 800")
    bot = Bot()
    other = [r for r in _body()["rows"] if r["market"] == "Totals"]      # only another market
    out = asyncio.run(live_alerts.update(bot, UID, dict(_body(), key="a", rows=other)))
    assert out["stop"] and out["skipped"] == "no line" and not bot.sent
    # the line without value: waiting; with value within 2 min: sent
    clock = [1000.0]
    monkeypatch.setattr(live_alerts.time, "time", lambda: clock[0])
    out = asyncio.run(live_alerts.update(bot, UID, _body(key="b", odds=1.70)))
    assert out["waiting"] and not out["stop"] and not bot.sent
    clock[0] += 60
    out = asyncio.run(live_alerts.update(bot, UID, _body(key="b", odds=1.95)))
    assert not out["stop"] and len(bot.sent) == 1
    # without value for 2 minutes: given up, nothing sent
    out = asyncio.run(live_alerts.update(bot, UID, _body(key="c", odds=1.70)))
    clock[0] += 121
    out = asyncio.run(live_alerts.update(bot, UID, _body(key="c", odds=1.70)))
    assert out["stop"] and out["skipped"] == "no value" and len(bot.sent) == 1


def test_cut_alert_never_quarters(fresh_db):
    """An alert cut before its market: only the full game's handicap / total, no quarters or halves."""
    staking.update(UID, "banca 800")
    cut = "Divergence LIVE Soft\n🟢🏀 Spain Liga ACB ⏱ 2 - 07:58 Forca Lleida 42:46 Rio Breogan Lugo Lleida…"
    row = lambda market, odds: {"book": "Winamax ES", "market": market, "kind": "total", "side": "a", "hdp": 45.5,
                                "odds": odds, "win": 0.6, "lose": 0.4, "push": 0, "how": "exacta"}
    body = dict(_body(), key="q", alert=cut, rows=[row("Totals Q3", 2.2), row("Totals 1st Half", 2.1), row("Totals", 1.9)])
    bot = Bot()
    asyncio.run(live_alerts.update(bot, UID, body))
    assert "@1,90" in bot.sent[0] and "@2,20" not in bot.sent[0] and "@2,10" not in bot.sent[0]


def test_clock_like_the_alert():
    """The period as the channel writes it: "1st Quarter" -> "1"."""
    c = lambda d, p=None: live_alerts._clock({"clock": {"statusDetail": d, "period": p}})
    assert c("1st Quarter") == "1" and c("End of 2nd Quarter") == "Fin 2" and c("Halftime") == "Descanso"
    assert c("2nd Half") == "2" and c("67'") == "67'" and c(None, 3) == "3" and live_alerts._clock({}) == ""


def test_an_alert_sent_to_the_alerts_bot(fresh_db):
    """Forwarded to the alerts bot: queued for the extension (taken once); the
    extension's reading, marked manual, is answered even with no line."""
    assert live_alerts.looks_like_alert(ALERT) and not live_alerts.looks_like_alert("hola, ¿qué tal?")
    live_alerts.enqueue(UID, "Divergence LIVE Hard\n" + ALERT)
    got = live_alerts.take_inbox(UID)
    assert len(got) == 1 and got[0]["text"].startswith("Divergence LIVE Hard\n🔴🏀") and got[0]["at"] > 1e12
    assert live_alerts.take_inbox(UID) == []
    bot = Bot()
    other = [r for r in _body()["rows"] if r["market"] == "Totals"]      # none of your casas has the line
    out = asyncio.run(live_alerts.update(bot, UID, dict(_body(), key="m", rows=other, manual=True)))
    assert len(bot.sent) == 1 and not out.get("skipped")


def test_alerts_bot_takes_a_forwarded_alert(fresh_db):
    from app import alerts_bot
    replies = []

    async def reply_text(text, **kw):
        replies.append(text)
    msg = NS(from_user=NS(id=UID), reply_to_message=None, text=ALERT, caption=None,
             forward_origin=NS(chat=NS(title="Divergence LIVE Hard")), reply_text=reply_text)
    asyncio.run(alerts_bot.on_text(NS(message=msg), NS()))
    assert "Recibida" in replies[0]
    assert live_alerts.take_inbox(UID)[0]["text"].startswith("Divergence LIVE Hard\n")


def test_only_betalert_alerts_are_followed_live(fresh_db):
    """Any alert can be sent to the alerts bot; only BetAlert's (the channels the
    extension follows) are followed live, the rest only «where is it?»."""
    from app import alerts_bot
    replies = []

    async def reply_text(text, **kw):
        replies.append(text)

    def send(text, title):
        o = NS(chat=NS(title=title)) if title else None
        msg = NS(from_user=NS(id=UID), reply_to_message=None, text=text, caption=None,
                 forward_origin=o, reply_text=reply_text)
        asyncio.run(alerts_bot.on_text(NS(message=msg), NS()))
    send(ALERT, "Divergence LIVE Hard")
    send("Getafe vs Sevilla\nGetafe +1 @1.85", "Gamester ⚽")
    send("Real Madrid - Barcelona\nMás de 165.5 @1.90", None)              # pasted
    send(ALERT, None)                                                       # pasted, BetAlert's shape
    got = live_alerts.take_inbox(UID)
    assert [x["follow"] for x in got] == [True, False, False, True]
    assert "en directo" in replies[0] and "en qué casas" in replies[1]


def test_where_is_it_goes_from_the_alerts_bot(fresh_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(web, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(web, "PUBLIC_URL", "https://bt.example")
    app = FastAPI()
    app.include_router(web.router)
    main, alerts = Bot(), Bot()
    app.state.tg, app.state.alerts = NS(bot=main), NS(bot=alerts)
    c = TestClient(app)
    token = web.ext_code(UID).split("#", 1)[1]
    body = {"text": "🔎 ¿Dónde está? A vs B\n⚪ Winamax · Más de 165,5 @2,1 · +3 % <b>", "alert": "Gamester ⚽\nA vs B"}
    assert c.post("/api/ext/where", json=body).status_code == 401
    r = c.post("/api/ext/where", json=body, headers={"Authorization": "Bearer " + token})
    assert r.json() == {"ok": True} and main.sent == [] and len(alerts.sent) == 1
    assert alerts.sent[0].startswith("<i>Gamester ⚽</i>\n🔎") and "&lt;b&gt;" in alerts.sent[0]


def test_alert_says_its_line_pinnacles_then_and_now(fresh_db):
    """The alert's line and casa, Pinnacle's when it came and now; each casa's line said plainly."""
    staking.update(UID, "banca 800")
    text = ("🟢🏀 Divergence LIVE Soft\n⏱ 3 - 05:00 Beijing Ducks 59:49 Liaoning Flying Leopards\n"
            "Total Over (179.5) Bet365\nPinnacle (183.0)\nΔ 3.5 for 39s")
    ev = {"id": "x", "home": "Beijing Ducks", "away": "Liaoning Flying Leopards", "sport": "basketball",
          "status": "live", "scores": {"home": 59, "away": 49}}
    rows = [{"book": "Speedybet ES", "market": "Totals", "kind": "total", "side": "a", "hdp": 184.5, "odds": 2.04,
             "win": 0.54, "lose": 0.46}]
    body = {"key": "t", "alert": text, "event": ev, "rows": rows, "live": True,
            "pin": {"Totals": {"hdp": 189.5, "a": 1.87, "b": 1.93}}}
    bot = Bot()
    asyncio.run(live_alerts.update(bot, UID, body))
    msg = bot.sent[0]
    assert "📣 Alerta: <b>Más de 179,5</b> (Bet365) · Pinnacle <b>183</b>\n📌 Pinnacle ahora: <b>189,5</b>" in msg
    assert "🟢 Speedybet · Más de 184,5 @2,04 · +10 %" in msg
    # the Kambi casas share prices: one line for them, while line and odds are the same
    same = [dict(rows[0], book="PAF ES"), rows[0], dict(rows[0], book="Winamax ES")]
    for key, extra, want in (("k", same, "🟢 PAF · Speedybet · Más de 184,5 @2,04"), ("l", [dict(same[0], odds=2.1), rows[0]], "🟢 PAF · Más de 184,5 @2,10")):
        bot = Bot()
        asyncio.run(live_alerts.update(bot, UID, dict(body, key=key, rows=[dict(r) for r in extra])))
        assert want in bot.sent[0] and bot.sent[0].count("Más de 184,5 @") == 2
    bot = Bot()
    asyncio.run(live_alerts.update(bot, UID, dict(body, key="u", pin={"Totals": {"hdp": 183, "a": 1.9, "b": 1.9}})))
    assert "Pinnacle <b>183</b> (sigue igual)" in bot.sent[0]
