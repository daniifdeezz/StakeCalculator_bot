"""✏️ Corregir: what the reader got wrong, written again by the user."""

import asyncio
from types import SimpleNamespace as NS

from app import bot, db, picks, service
from tests.test_typed_bets import BETIS, PICK_READ, UID, chat, typed

ASIA = {"from_image": False, "source": None, "date": None, "sport": "Basketball", "home": "Asia Lions",
        "away": "Tokyo", "market": "Asia Lions -2.5", "line": -2.5, "odds": 1.9}


def _pick(tipster="sus tg", channel=None, posted="2026-12-04"):
    tid = picks.tipster_named(UID, tipster)
    return picks.store(UID, [ASIA], tid, channel, posted, "asia lions -2.5 sus tg", dated=True)[0], tid


def _buttons(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def test_pick_card_has_the_fix_button(fresh_db):
    pid, _ = _pick()
    assert "pe:%d" % pid in _buttons(bot.pick_message(UID, db.get_pick(UID, pid))["reply_markup"])
    lone = picks.store(UID, [ASIA], None, None, "2026-12-04", "x", dated=True)[0]
    assert "pe:%d" % lone in _buttons(bot.pick_message(UID, db.get_pick(UID, lone))["reply_markup"])


def test_a_pick_written_again_replaces_what_was_read(fresh_db, monkeypatch):
    pid, tid = _pick(channel="SUS TG VIP", posted="2026-12-04 10:15")
    read = [dict(ASIA, home="Seoul Knights", away="Busan", market="Seoul Knights -1.5", line=-1.5, odds=None)]
    sent, processed, send = chat(monkeypatch, read)
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "Seoul Knights - Busan -1.5"))
    p = db.get_pick(UID, pid)
    assert (p["home"], p["away"], p["market"], p["line"]) == ("Seoul Knights", "Busan", "Seoul Knights -1.5", -1.5)
    assert p["odds"] == 1.9                                       # not written: kept
    assert (p["tipster_id"], p["channel"], p["posted_at"]) == (tid, "SUS TG VIP", "2026-12-04 10:15")
    assert "Corregido" in sent[0]


def test_one_team_of_the_match_keeps_the_match(fresh_db, monkeypatch):
    pid, _ = _pick()
    sent, processed, send = chat(monkeypatch, [dict(ASIA, away=None, market="Asia Lions -3.5", line=-3.5, odds=1.8)])
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "asia lions -3.5 @1.80"))
    p = db.get_pick(UID, pid)
    assert (p["home"], p["away"], p["line"], p["odds"]) == ("Asia Lions", "Tokyo", -3.5, 1.8)


def test_only_the_line_and_odds_you_took(fresh_db, monkeypatch):
    pid, _ = _pick()
    sent, processed, send = chat(monkeypatch, [])                 # the reader sees no match in it
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "Asia Lions -3.5 @ 1.85"))
    p = db.get_pick(UID, pid)
    assert p["home"] == "Asia Lions" and p["line"] == -3.5 and p["odds"] == 1.85


def test_another_tipster_written_in_the_fix(fresh_db, monkeypatch):
    pid, _ = _pick()
    other = picks.tipster_named(UID, "Betinum")
    sent, processed, send = chat(monkeypatch, [dict(ASIA, source="betinum")])
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "asia lions -2.5 betinum"))
    assert db.get_pick(UID, pid)["tipster_id"] == other


def test_a_pick_that_was_your_bet(fresh_db, monkeypatch):
    pid, _ = _pick()
    sent, processed, send = chat(monkeypatch)
    asyncio.run(bot._fix_pick(None, NS(from_user=NS(id=UID), chat_id=1), UID, pid, "asia lions -2.5 1.90 10€ wina"))
    assert db.get_pick(UID, pid) is None
    assert processed == [("asia lions -2.5 1.90 10€ wina", service.TYPED, "")]


def test_replying_to_a_pick_card_fixes_it(fresh_db, monkeypatch):
    pid, _ = _pick()
    rt = NS(reply_markup=bot.pick_message(UID, db.get_pick(UID, pid))["reply_markup"])
    sent, processed, send = chat(monkeypatch, [dict(ASIA, home="Seoul Knights", away=None, market="Seoul Knights -1.5")])
    send("seoul knights -1.5", reply_to=rt)
    assert db.get_pick(UID, pid)["home"] == "Seoul Knights"


def test_bet_card_fix_button_and_reply(fresh_db, monkeypatch):
    res = typed(monkeypatch, [BETIS])
    m = bot.batch_message(UID, res)
    assert "bfx:%d" % res["batch_id"] in _buttons(m["reply_markup"])
    assert bot.replied_batch(NS(reply_to_message=NS(reply_markup=m["reply_markup"]))) == res["batch_id"]
    sent, processed, send = chat(monkeypatch)
    send("Betis - Sevilla over 2.5 @1.95 10€ b365", reply_to=NS(reply_markup=m["reply_markup"]))
    assert db.get_bet(UID, res["new"][0])["state"] == "discarded"
    assert processed == [("Betis - Sevilla over 2.5 @1.95 10€ b365", service.TYPED, "")]


def test_a_bet_that_was_a_pick(fresh_db, monkeypatch):
    res = typed(monkeypatch, [BETIS])
    picks.tipster_named(UID, "Betinum")
    sent, processed, send = chat(monkeypatch, [dict(PICK_READ, source="betinum")])
    send("betis over 2.5 betinum", user_data={"await": ("bet_fix", res["batch_id"], None)})
    assert db.get_bet(UID, res["new"][0])["state"] == "discarded" and not processed
    assert db.recent_picks(UID)[0]["home"] == "Betis"


def test_a_read_with_several_bets_is_fixed_one_by_one(fresh_db, monkeypatch):
    res = typed(monkeypatch, [BETIS, dict(BETIS, home="Celta", market_raw="Celta over 2.5")],
                "Betis over 2.5 1.90 10€\nCelta over 2.5 1.90 10€")
    sent, processed, send = chat(monkeypatch)
    send("Celta over 3.5 1.90 10€", user_data={"await": ("bet_fix", res["batch_id"], None)})
    assert "una a una" in sent[0] and not processed
    view = bot.bet_view(UID, res["batch_id"], 1)
    fix = next(c for c in _buttons(view["reply_markup"]) if c.startswith("vf:"))
    anchor = int(fix.split(":")[3])
    send("Celta over 3.5 1.90 10€", user_data={"await": ("bet_fix", res["batch_id"], anchor)})
    states = {b["id"]: b["state"] for b in db.bets_where(UID, "batch_id=?", (res["batch_id"],))}
    assert states[anchor] == "discarded" and list(states.values()).count("draft") == 1 and processed
