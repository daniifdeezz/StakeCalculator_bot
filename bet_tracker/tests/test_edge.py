"""Rough edge of a line taken on a BetAlert line alert."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from app import bot, db, edge, picks
from tests.test_picks import UID

FOOT = """Divergence Football
🟢⚽️ Myanmar League Women
⏰ starts in 32m
Yangon United FC (W) vs Zwekapin United (W)
Total Over (4.25) Bet365
Pinnacle (5.25)
Δ 1.0 for 0s"""

DROP = """Late prematch basket drops
🏀 Uruguay Liga
Goes vs Defensor Sporting
Home spread from -6.50 to -9.50
about to start"""

LIVE = """divergence live basket
🔴🏀 BIH Prvenstvo League
⏱ 4 - 07:24
Drina 67:58 Promo
Total Over (153.5) Bet365
Pinnacle (159.0)
Δ 5.5 for 45s"""


def test_alerts_are_read():
    a = edge.alert(FOOT)
    assert (a["sport"], a["kind"], a["side"], a["pin"], a["soft"], a["live"]) == ("football", "total", "over", 5.25, 4.25, False)
    a = edge.alert(DROP)
    assert (a["sport"], a["kind"], a["side"], a["pin"]) == ("basketball", "spread", "home", -9.5)
    a = edge.alert(LIVE)
    assert a["live"] and a["score"] == (67, 58) and a["left"] == pytest.approx((7 + 24 / 60) / 40)
    assert edge.alert("Home win (2.10) Bet365\nPinnacle (1.95)\nΔ 7%") is None      # odds, not a line
    assert edge.alert("Betis - Sevilla over 2.5") is None


def test_pinnacle_line_is_fair():
    for text, line in ((FOOT, "over 5.25 @2"), (DROP, "-9.5 @2"), (LIVE, "over 159 @2")):
        e = edge.estimate(text, line)
        assert e["ev"] == pytest.approx(0, abs=0.01)


def test_football_total():
    e = edge.estimate(FOOT, "over 3.5 @1.6")
    assert e["side"] == "over" and e["line"] == 3.5 and e["odds"] == 1.6
    assert 0.7 < e["win"] < 0.88 and e["ev"] > 0.1 and e["push"] == 0
    q = edge.estimate(FOOT, "@1.9")                   # only the odds: the alert's line (4.25), half pushes
    assert q["line"] == 4.25 and q["push"] > 0
    assert edge.estimate(FOOT, "under 5.5 @1.5")["ev"] < 0


def test_basket_spread_drop():
    e = edge.estimate(DROP, "-7.5 @1.85")
    assert e["side"] == "home" and 0.52 < e["win"] < 0.65 and e["ev"] > 0
    a = edge.estimate(DROP, "+7.5 @1.9")             # the other side, from the sign
    assert a["side"] == "away" and a["win"] < 0.5 and a["ev"] < 0
    w = edge.estimate(DROP, "-10 @1.9")               # a whole line pushes
    assert w["push"] > 0


def test_live_basket_uses_the_score():
    e = edge.estimate(LIVE, "over 153.5 @1.85")
    assert "67:58" in e["note"] and e["win"] > 0.7
    pre = edge.estimate(LIVE.replace("🔴", "").replace("⏱ 4 - 07:24\n", "").replace(" 67:58 ", " vs "),
                        "over 153.5 @1.85")
    assert pre["win"] < e["win"]                       # prematch: the whole game still to play
    assert edge.estimate(LIVE, "over 3.5 @1.6") is None


def _taken4(text, a, strict=False):
    t = edge.taken(text, a, strict)
    return t and t[:4]


edge.taken4 = _taken4


def test_taken_lines():
    a = edge.alert(FOOT)
    assert edge.taken4("o4.5 1.85", a) == ("over", 4.5, 1.85, None)
    assert edge.taken4("más de 3,5 a 1,70", a) == ("over", 3.5, 1.7, None)
    assert edge.taken4("u 5.5 @2", a) == ("under", 5.5, 2.0, None)
    assert edge.taken4("over 3.5", a) is None              # no odds
    assert edge.taken4("home -1 @1.9", a) is None          # a handicap on a total alert
    assert edge.taken4("betis over 3.5 @1.6", a, strict=True) is None
    assert edge.taken4("over 3.5 @1.6 10€", a, strict=True) is None


def test_describe():
    t = edge.describe(edge.estimate(FOOT, "over 3.5 @1.6"))
    assert "Ventaja estimada" in t and "Over 3.5 @1.6" in t and "EV +" in t and "Pinnacle Over 5.25 tomada como justa" in t


# ── in the bot ──────────────────────────────────────────────────────────

def _bot(monkeypatch):
    sent = []

    async def fake_read(images=(), text=""):
        return []

    async def fake_reply(message, text, **kw):
        sent.append(text)

    async def fake_process(context, chat_id, user_id, **kw):
        sent.append("<read as bets>")
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "_process", fake_process)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.01)
    return sent


def _type(line, reply_to=None):
    tasks = []

    async def run():
        loop = asyncio.get_running_loop()
        ctx = NS(chat_data={}, user_data={}, bot=None,
                 application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
        await bot.on_text(NS(message=NS(from_user=NS(id=UID), chat_id=1, text=line, reply_to_message=reply_to)), ctx)
        while tasks:
            await tasks.pop(0)
    asyncio.run(run())


def _alert(text, channel="Divergence Football"):
    tid = picks.tipster_named(UID, "BetAlert")
    return picks.store(UID, [{"home": "Yangon United FC (W)", "away": "Zwekapin United (W)",
                              "market": "Total Over", "line": 4.25}], tid, channel, "2026-12-15 10:00", text)[0]


def test_line_after_a_betalert_alert(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _alert(FOOT)
    _type("over 3.5 @1.6")
    assert "Ventaja estimada" in sent[-1] and "Over 3.5 @1.6" in sent[-1]
    p = db.get_pick(UID, pid)
    assert p["odds"] == 1.6 and p["line"] == 3.5          # what you took, on the pick


def test_line_alone_without_alert_is_as_before(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    tid = picks.tipster_named(UID, "Gamester")
    picks.store(UID, [{"home": "Betis", "away": "Sevilla", "market": "Over 2.5", "line": 2.5}], tid, "Gamester",
                "2026-12-15 10:00", "Betis - Sevilla over 2.5")
    _type("over 3.5 @1.6")
    assert not any("Ventaja" in t for t in sent)


def test_reply_to_the_alert_card(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _alert(DROP, "Late prematch basket drops")
    card = bot.pick_message(UID, db.get_pick(UID, pid))
    _type("-7.5 @1.85", reply_to=NS(reply_markup=card["reply_markup"]))
    assert "Ventaja estimada" in sent[-1] and "Local -7.5" in sent[-1]


def test_old_alert_is_not_used(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _alert(FOOT)
    with db.conn() as c:
        c.execute("UPDATE picks SET created_at='2026-01-01 10:00' WHERE id=?", (pid,))
    _type("over 3.5 @1.6")
    assert not any("Ventaja" in t for t in sent)


def test_comment_with_the_forward(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    picks.tipster_named(UID, "BetAlert")
    msg = NS(from_user=NS(id=UID), chat_id=1)
    asyncio.run(bot._save_forward(None, msg, "Divergence LIVE Hard", "2026-12-15 10:00", [], LIVE, "over 155 @1.9"))
    assert "Cogiste" in sent[0] and "Ventaja estimada" in sent[0] and "Over 155 @1.9" in sent[0]


def test_pinnacle_odds():
    """Pinnacle's no-vig odds of the alert's line: over 5.25 at 1.92 (the over a bit likelier than 50/50)."""
    e = edge.estimate(FOOT, "o3.5 @1.6 pin 1.92")
    assert e["pin_odds"] == 1.92 and e["win"] == pytest.approx(0.8017, abs=0.002)
    assert e["ev"] == pytest.approx(0.283, abs=0.005)
    assert e["ev"] > edge.estimate(FOOT, "o3.5 @1.6")["ev"]
    check = edge.estimate(FOOT, "over 5.25 @1.92 pinnacle 1,92")         # its own line: no edge
    assert check["ev"] == pytest.approx(0, abs=0.005)
    under = edge.estimate(FOOT, "under 5.25 @2.08 pin 1.92")              # the other side: 1/(1-1/1.92)
    assert under["ev"] == pytest.approx(0, abs=0.005)
    assert "Over 5.25 a 1.92 (sin margen)" in edge.describe(e)
    assert edge.taken4("o3.5 1.6 pin 1.92", edge.alert(FOOT), strict=True) == ("over", 3.5, 1.6, 1.92)
    s = edge.estimate(DROP, "+7.5 @1.9 pin 1.95")                         # home -9.5 at 1.95: away +9.5 at 2.05
    assert edge.estimate(DROP, "away +9.5 @2.053 pin 1.95")["ev"] == pytest.approx(0, abs=0.01)
    assert s["side"] == "away"


def test_pinnacle_odds_in_the_bot(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _alert(FOOT)
    _type("o3.5 @1.6 pin 1.92")
    assert "Ventaja estimada" in sent[-1] and "a 1.92 (sin margen)" in sent[-1] and "EV +28." in sent[-1]
    p = db.get_pick(UID, pid)
    assert p["odds"] == 1.6 and "pin" not in (p["market"] or "")


def test_pinnacle_line_and_odds():
    """Pinnacle's price on another line than the alert's: "pin o5.5 1.85"."""
    a = edge.alert(FOOT)
    for text in ("o3.5 @1.6 pin o5.5 1.85", "o3.5 @1.6 pin 5.5 1.85", "o3.5 @1.6 pin over 5.5 a 1,85",
                 "pin o5.5 @1.85 o3.5 @1.6"):
        t = edge.taken(text, a, strict=True)
        assert t[:3] == ("over", 3.5, 1.6) and t[4]["pin"] == 5.5 and t[3] == 1.85, text
    u = edge.estimate(FOOT, "o3.5 @1.6 pin u5.5 2.18")          # the under's price: the over at 1/(1-1/2.18)
    o = edge.estimate(FOOT, "o3.5 @1.6 pin o5.5 %.4f" % (1 / (1 - 1 / 2.18)))
    assert u["ev"] == pytest.approx(o["ev"], abs=1e-4)
    assert "Under 5.5 a 2.18 (sin margen)" in edge.describe(u)
    assert edge.estimate(FOOT, "over 5.5 @1.85 pin o5.5 1.85")["ev"] == pytest.approx(0, abs=0.005)
    only = edge.estimate(FOOT, "o3.5 @1.6 pin o5.5")                # a line only: 50/50 there
    assert only["pin_odds"] is None and "Over 5.5 tomada como justa" in edge.describe(only)
    assert only["ev"] > edge.estimate(FOOT, "o3.5 @1.6")["ev"]      # 50/50 at 5.5: more goals than at 5.25
    # spreads: Pinnacle on the other side, by its sign
    s1 = edge.estimate(DROP, "-7.5 @1.85 pin +8.5 2.0")
    s2 = edge.estimate(DROP, "-7.5 @1.85 pin -8.5 2.0")
    assert s1["ev"] == pytest.approx(s2["ev"], abs=0.003)
    assert edge.estimate(DROP, "-8.5 @2 pin -8.5 2.0")["ev"] == pytest.approx(0, abs=0.005)
    assert edge.estimate(FOOT, "o3.5 @1.6 pin -1.5 1.9") is None    # a spread's price on a total alert
    assert edge.without_pin("o3.5 @1.6 pin o5,25 1,92") == "o3.5 @1.6"


# ── Pinnacle's line moved: sent again ───────────────────────────────────

def test_pin_update_parsing():
    assert edge.pin_update("pin -10.5 1.95") == ((None, -10.5, 1.95), "")
    assert edge.pin_update("Pinnacle (-10.5) @1,95") == ((None, -10.5, 1.95), "")
    assert edge.pin_update("pinny se ha movido a -10.5") == ((None, -10.5, None), "")
    assert edge.pin_update("-7.5 @1.85 pin -10.5 1.95") == ((None, -10.5, 1.95), "-7.5 @1.85")
    assert edge.pin_update("pinnacle")[0] is None
    a = edge.alert(DROP)
    row = edge.pin_row(a, (None, -10.5, 1.95))
    text = edge.with_pin_row(DROP, row)
    moved = edge.alert(text)
    assert moved["pin"] == -10.5 and moved["pin_odds"] == 1.95 and moved["soft"] == -6.5
    again = edge.alert(edge.with_pin_row(text, edge.pin_row(a, (None, -11.5, None))))
    assert again["pin"] == -11.5 and again["pin_odds"] is None          # only the last one counts
    assert edge.pin_row(edge.alert(FOOT), (None, -1.5, None)) is None   # not a line of this alert


def _drop_pick():
    tid = picks.tipster_named(UID, "BetAlert")
    return picks.store(UID, [{"home": "Goes", "away": "Defensor Sporting", "market": "Home spread", "line": -9.5,
                              "sport": "Basketball"}], tid, "Late prematch basket drops", "2026-12-16 10:00", DROP)[0]


def test_corregir_with_pinnacle_only_keeps_the_pick(fresh_db, monkeypatch):
    """«✏️ Corregir» → "pin -10.5 1.95": Pinnacle moved; the pick was rewritten with it."""
    sent = _bot(monkeypatch)
    pid = _drop_pick()
    before = db.get_pick(UID, pid)
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "pin -10.5 1.95"))
    p = db.get_pick(UID, pid)
    assert (p["market"], p["line"], p["odds"], p["home"]) == (before["market"], before["line"], before["odds"], "Goes")
    assert "Pinnacle ahora" in sent[-1] and "Local -10.5 a 1.95" in sent[-1] and "cogiste" in sent[-1]
    assert edge.alert(p["text"])["pin"] == -10.5
    # then what you took: the edge against the new line
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "-7.5 @1.85"))
    assert "Ventaja estimada" in sent[-1] and "Local -10.5 a 1.95" in sent[-1]
    # Pinnacle moves again: the edge of what you took, worked out again
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "pinnacle -11.5"))
    assert "Local -11.5 (50/50)" in sent[-1] and "Ventaja estimada" in sent[-1] and "Local -7.5 @1.85" in sent[-1]
    assert db.get_pick(UID, pid)["odds"] == 1.85


def test_pinnacle_line_sent_alone_after_the_alert(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _drop_pick()
    _type("pin -10.5 1.95")
    assert "Pinnacle ahora" in sent[-1]
    assert edge.alert(db.get_pick(UID, pid)["text"])["pin"] == -10.5
    assert len(db.recent_picks(UID)) == 1                                # no new pick


def test_bad_pinnacle_line(fresh_db, monkeypatch):
    sent = _bot(monkeypatch)
    pid = _drop_pick()
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "pinnacle"))
    assert "No leo la línea de Pinnacle" in sent[-1] and db.get_pick(UID, pid)["text"] == DROP


def test_handicap_2_is_away_and_score_beside_the_clock():
    """«Handicap 2 (+29.5) Bet365 / Pinnacle (+26.0)» is the away team's line, and
    the score sits on the clock's row: «away +30.5@1.80» got no EV at all."""
    t = ("🔴🏀 Iceland Division 1\n⏱ 1 - 06:00 Skallagrimur 10:3 KV Reykjavik\n"
         "Handicap 2 (+29.5) Bet365\nPinnacle (+26.0)\nΔ 3.5 for 34s")
    a = edge.alert(t)
    assert a["side"] == "away" and a["pin"] == 26.0 and a["score"] == (10, 3) and a["left"] == 0.9
    e = edge.estimate(t, "away +30.5@1.80")
    assert e["side"] == "away" and e["line"] == 30.5 and e["ev"] > 0.1
    assert "marcador 10:3" in e["note"]
    assert edge.alert("🔴⚽ Liga\n⏱ 67' Betis 1:0 Getafe\nTotal Over (2.5) Bet365\nPinnacle (1.75)\nΔ 0.75")["score"] == (1, 0)


def test_score_sent_with_the_bet_moves_pinnacles_line():
    """The alert said 10:3 and Pinnacle +26 for the away side; you bet at 14:3
    (home 4 more points): Pinnacle's +26 then is +30 now, so +30.5 is no edge."""
    t = ("🔴🏀 Iceland Division 1\n⏱ 1 - 06:00 Skallagrimur 10:3 KV Reykjavik\n"
         "Handicap 2 (+29.5) Bet365\nPinnacle (+26.0)\nΔ 3.5 for 34s")
    at_alert = edge.estimate(t, "away +30.5@1.80")
    later = edge.estimate(t, "away +30.5 @1.80 14:3 q1 4:00", strict=True)
    assert later["pin"] == 30.0 and later["ev"] < 0 < at_alert["ev"]
    assert "en la alerta +26 con 10:3; movida con tu marcador 14:3" in edge.describe(later)
    assert edge.estimate(t, "+30.5 1.8 10-7", strict=True)["pin"] == 22.0      # away scored: more edge
    assert edge.now_state("away +30.5 @1.80 14:9 q2 5:00") == ("away +30.5 @1.80", (14, 9), ("q", 2, 5.0))
    assert edge.now_state("over 2.5 @1.9 1-0 70'") == ("over 2.5 @1.9", (1, 0), ("min", 70))
    assert edge.now_state("home -7.5 @1.85") == ("home -7.5 @1.85", None, None)
    assert edge.without_pin("o3.5 @1.6 2:1 pin o5.25 1.92") == "o3.5 @1.6"
    goals = "🔴⚽ Liga\n⏱ 67' Betis 1:0 Getafe\nTotal Over (2.5) Bet365\nPinnacle (1.75)\nΔ 0.75"
    assert edge.estimate(goals, "over 2.5 @1.9 2:0 70'")["pin"] == 2.75


def test_line_alert_with_a_lagging_delta():
    """«Handicap 1 (+1.5) Bet365 / Pinnacle (-4.0) / Δ 3.5»: the Δ is not the gap
    (5.5), but it is about a line: still read, so the EV is worked out."""
    t = ("🔴🏀 Switzerland SB League Women\n⏱ 2 - 05:00 Baden 54 (W) 18:24 Geneve Elite Basket (W)\n"
         "Handicap 1 (+1.5) Bet365\nPinnacle (-4.0)\nΔ 3.5 for 18s")
    a = edge.alert(t)
    assert a["side"] == "home" and a["pin"] == -4.0 and a["score"] == (18, 24)
    e = edge.estimate(t, "Home -1.5@1.80 21:26")
    assert e["pin"] == -5.0 and e["ev"] > 0
    from app import picks
    assert picks._line_alerts("Home win (2.10) Bet365\nPinnacle (1.95)\nΔ 7%") == []   # odds alert: still not


def test_stake_under_the_edge(fresh_db, monkeypatch):
    """How much to put: Kelly on the edge, more for late pre-match than live, in whole euros."""
    from app import staking
    sent = _bot(monkeypatch)
    pid = _alert(DROP, "Late prematch basket drops")
    card = bot.pick_message(UID, db.get_pick(UID, pid))
    _type("-7.5 @1.85", reply_to=NS(reply_markup=card["reply_markup"]))
    assert "dime tu banca" in sent[-1]                                  # no bankroll, no unit yet
    assert staking.update(UID, "banca 800") is None
    assert staking.update(UID, "prematch 25%") is None and staking.update(UID, "live 15%") is None
    assert staking.update(UID, "min 2") is None                         # the default is 8 %
    assert staking.update(UID, "lo que sea")
    _type("-7.5 @1.85", reply_to=NS(reply_markup=card["reply_markup"]))
    e = edge.estimate(DROP, "-7.5 @1.85")
    cap = 8 * staking.cap_units(staking.TIERS["pre"], e["ev"] * 100)
    want = round(min(cap, 800 * 0.25 * staking.kelly(e["win"], e["lose"], 1.85)))
    assert "💶 Stake: <b>%d €</b>" % want in sent[-1] and "late prematch, Kelly 25 %" in sent[-1]
    # only other odds, answering the card: the same line at them
    _type("1.70", reply_to=NS(reply_markup=card["reply_markup"]))
    assert "Local -7.5 @1.7" in sent[-1] and "Stake" in sent[-1]
    # live: its own fraction and cap; a huge EV is flagged
    live = edge.estimate(LIVE, "over 150 @1.9")
    s = staking.stake(UID, live, live["live"])
    assert s["kind"] == "live" and s["eur"] <= 40
    assert staking.stake(UID, dict(live, ev=0.3), True)["too_good"]
    assert staking.stake(UID, dict(live, ev=0.01), True)["reason"] == "low"
    assert staking.kelly(0.5, 0.5, 2.0) == 0 and round(staking.kelly(0.6, 0.4, 2.0), 3) == 0.2
    assert round(staking.kelly(0.5, 0.25, 2.0), 3) == round((0.5 - 0.25) / 0.75, 3)   # pushes left out


def test_stake_cap_by_ev_and_what_you_already_have(fresh_db, monkeypatch):
    """The cap grows with the EV (tiers in units) and is for the whole alert:
    what you answered it with counts, so another line elsewhere gets the rest."""
    from app import staking
    sent = _bot(monkeypatch)
    assert staking.update(UID, "banca 800") is None                  # 1u = 8 €
    assert staking.cap_units(staking.TIERS["pre"], 9) == 3 and staking.cap_units(staking.TIERS["pre"], 20) == 5
    assert staking.cap_units(staking.TIERS["pre"], 45) == 10 and staking.cap_units(staking.TIERS["live"], 45) == 5
    huge = {"ev": 0.6, "win": 0.87, "lose": 0.13, "odds": 1.83}
    s = staking.stake(UID, huge, False)
    assert s["capped"] and s["cap"] == 80 and s["eur"] == 80
    assert staking.stake(UID, huge, True)["eur"] == 40
    assert staking.stake(UID, huge, False, already=50)["eur"] == 30
    assert staking.update(UID, "tramos prematch 8:3 15:5 30:12") is None
    assert staking.stake(UID, huge, False)["eur"] == 96 and "≥ 30 %: hasta 12 u (96 €)" in staking.plan_text(UID)
    assert staking.update(UID, "prematch 20%") is None and staking.plan(UID)["pre"]["tiers"][-1] == [30, 12]
    # on a real alert: 40 € answered on it, then another line at another casa
    pid = _alert(DROP, "Late prematch basket drops")
    card = bot.pick_message(UID, db.get_pick(UID, pid))
    _type("40€ -7.5 @1.85 betfair", reply_to=NS(reply_markup=card["reply_markup"]))
    assert [(b["stake"], b["odds"], b["bookmaker"]) for b in staking.placed(UID, pid)] == [(40, 1.85, "Betfair")]
    _type("-8 @1.95", reply_to=NS(reply_markup=card["reply_markup"]))
    out = next(x for x in reversed(sent) if "Stake" in x)
    e = edge.estimate(DROP, "-8 @1.95")
    cap = 8 * staking.cap_units(staking.TIERS["pre"], e["ev"] * 100)
    want = max(0, round(min(cap, 800 * 0.20 * staking.kelly(e["win"], e["lose"], 1.95)) - 40))
    assert "Llevas <b>40 €</b> en esta alerta (40 € @1,85 Betfair)" in out
    assert ("<b>%d € más</b>" % want in out) if want else "ya tienes lo que toca" in out
    # the same bet saved later and linked to the alert: still 40 €, not 80
    with db.conn() as c:
        c.execute("INSERT INTO bets (user_id, created_at, state, stake, odds, bookmaker, pick_id) "
                  "VALUES (?, '2026-12-15 10:05', 'saved', 40, 1.85, 'Betfair ES', ?)", (UID, pid))
    assert sum(b["stake"] for b in staking.placed(UID, pid)) == 40
    # two lines at the same casa, one message, one bet per line
    got = staking.note_bet(UID, pid, "betfair 30€ -13.5 @1.85\n20€ -14.5 @1,95")
    assert [(b["stake"], b["odds"], b["bookmaker"]) for b in got] == [(30, 1.85, "Betfair"), (20, 1.95, "Betfair")]
    assert sum(b["stake"] for b in staking.placed(UID, pid)) == 90


def test_prematch_alert_formats():
    """Late prematch alerts (red dot but "starts in", or Bet365's "0:0"): not live."""
    t = "🔴⚽️ Malawi League Women\n⏰ starts in 0s  MDF Lioness (W) vs FACT Ladies (W)\nHandicap 2 (+3.25) Bet365\nPinnacle (+2.5)\nΔ 0.75 for 30m 57s"
    a = edge.alert(t)
    assert (a["sport"], a["kind"], a["side"], a["pin"], a["live"]) == ("football", "spread", "away", 2.5, False)
    a = edge.alert("🏀 WNCAAB\nFlorida State (W) 0:0 NC State (W)\nTotal under from 137.50 to 135.50")
    assert (a["kind"], a["side"], a["pin"], a["live"]) == ("total", "under", 135.5, False)
    a = edge.alert("🔴🏀 Slovakia Extraliga\n⏱ 2 - 03:00 MBK Handlova 40:24 Inter Bratislava\nHandicap 2 (+26.5) Bet365\nPinnacle (+23.0)\nΔ 3.5 for 42s")
    assert a["live"] and a["side"] == "away" and a["score"] == (40, 24)
