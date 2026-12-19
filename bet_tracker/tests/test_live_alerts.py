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
    assert "<blockquote>" in msg and "Debreceni EAC – BC Kormend" in msg and "🔴 85:72" in msg
    # the alert's side first, with its stake; below the minimum EV: no stake
    assert msg.index("Speedybet") < msg.index("PokerStars · Debreceni EAC -15.5 @<b>1,7</b>")
    e = {"ev": 0.58 * 1.90 - 1, "win": 0.58, "lose": 0.42, "odds": 1.90}
    assert "→ <b>%d €</b>" % staking.stake(UID, e, True)["eur"] in msg
    assert "Otras con valor: PAF Más 176.5 @1,9" in msg and "BC Kormend +15,5" not in msg
    # the same reading again: no edit; other odds: the message is edited
    asyncio.run(live_alerts.update(bot, UID, _body()))
    assert not bot.edits
    asyncio.run(live_alerts.update(bot, UID, _body(odds=1.95)))
    assert len(bot.sent) == 1 and bot.edits and "@<b>1,95</b>" in bot.edits[-1][1]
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
