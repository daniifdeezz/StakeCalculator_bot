"""Bets the user writes by hand in the chat ("Betis over 2.5 a 1.90 10€ en Bet365")."""

import asyncio
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from app import bot, db, picks, service
from app.betlogic import clean_extracted
from app.extract import BET_SCHEMA, ExtractError
from tests.test_flow import raw_bet

UID = 7
BETIS = dict(event=None, home="Betis", away=None, competition=None, kickoff=None, placed_at=None,
             market_raw="Betis over 2.5", market_type="TOTAL", selection="Más de 2.5", team_side="over",
             line=2.5, home_handicap=None, odds=1.9, stake=10)


def typed(monkeypatch, rows, text="Betis over 2.5 a 1.90 10€ en Bet365"):
    async def fake(images=(), text="", note="", **kw):
        return [dict(raw_bet(**r), _src=("txt", 0)) for r in rows], 0
    monkeypatch.setattr(service, "extract", fake)
    return asyncio.run(service.ingest(UID, text=text, source=service.TYPED))


def chat(monkeypatch, picks_read=()):
    """A fake chat: what the bot replied and what it sent to be read as bets."""
    sent, processed, tasks = [], [], []

    async def fake_reply(message, text, **kw):
        sent.append(text)

    async def fake_process(context, chat_id, user_id, images=(), text="", source="telegram", note=""):
        processed.append((text, source, note))

    async def fake_picks(images=(), text=""):
        return list(picks_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "_process", fake_process)
    monkeypatch.setattr(bot, "extract_picks", fake_picks)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.01)

    def send(text, user_data=None, reply_to=None):
        async def go():
            loop = asyncio.get_running_loop()
            ctx = NS(chat_data={}, user_data=dict(user_data or {}), bot=None,
                     application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
            await bot.on_text(NS(message=NS(from_user=NS(id=UID), chat_id=1, text=text,
                                            reply_to_message=reply_to)), ctx)
            while tasks:
                await tasks.pop(0)
        asyncio.run(go())
    return sent, processed, send


PICK_READ = {"from_image": False, "source": None, "date": None, "sport": "Football", "home": "Betis",
             "away": None, "market": "Total Over 2.5", "line": 2.5, "odds": 1.9}


# ── router ──

@pytest.mark.parametrize("line", [
    "Betis over 2.5 @1.9 10 e b365",
    "Madrid -1 1.95 10eur codere",
    "Sevilla gana 2.10 10 pavos retabet",
    "Celta ambos marcan 1.80 stake 10 pinna",
    "Betis over 2.5 ganada",
])
def test_a_bet_line_is_not_kept_as_a_pick(fresh_db, monkeypatch, line):
    sent, processed, send = chat(monkeypatch, [dict(PICK_READ, source=line.split()[-1])])
    send(line)
    assert not db.recent_picks(UID) and not db.tipsters(UID)
    assert processed and processed[0][0] == line


def test_a_known_tipster_in_a_bet_line_does_not_make_it_a_pick(fresh_db, monkeypatch):
    picks.tipster_named(UID, "Betinum")
    sent, processed, send = chat(monkeypatch, [PICK_READ])
    send("Betis over 2.5 1.90 10€ betinum")
    assert not db.recent_picks(UID) and processed


def test_a_bookmaker_is_never_taken_for_the_tipster(fresh_db):
    assert bot._written_name("codere", "Madrid -1 1.95 codere") is None
    assert bot._written_name("wina", "Osasuna X2 1.55 wina") is None
    assert bot._written_name("sus tg", "asia lions -2.5 sus tg") == "sus tg"


def test_a_very_short_bet_is_read_not_answered_with_help(fresh_db, monkeypatch):
    sent, processed, send = chat(monkeypatch)
    send("Betis 1.9 10€")
    assert processed and processed[0][1] == service.TYPED and bot.HELP not in sent


def test_a_pick_without_money_is_still_a_pick(fresh_db, monkeypatch):
    sent, processed, send = chat(monkeypatch, [PICK_READ])
    send("Villarreal over 1.5 1.40")
    assert db.recent_picks(UID) and not processed


def test_typed_or_pasted():
    assert bot.typed_by_hand("Betis over 2.5 1.90 10€\nasia lions -2.5 1.85 20€ wina")
    assert not bot.typed_by_hand("6KTB7WAW / 2967746184\t01/11/2026 01:30:59\tSimple\tGanado\t5,00\t12,25")
    assert not bot.typed_by_hand("Simple\nGanada\n01/11\nBetis\n2\n1\nSevilla")


# ── what is stored ──

def test_the_bookmaker_written_is_kept(fresh_db, monkeypatch):
    assert "bookmaker" in BET_SCHEMA["properties"] and "bookmaker" in BET_SCHEMA["required"]
    res = typed(monkeypatch, [dict(BETIS, bookmaker="b365")])
    assert db.get_bet(UID, res["new"][0])["bookmaker"] == "Bet365"


def test_betfair_rule_applies_to_a_typed_whole_line_handicap(fresh_db, monkeypatch):
    res = typed(monkeypatch, [dict(BETIS, market_type="ASIAN_HANDICAP", selection="Betis -1", team_side="home",
                                   line=-1, bookmaker="betfair")], text="Betis -1 a 2,10 10€ betfair")
    assert db.get_bet(UID, res["new"][0])["line"] == -1.5


def test_a_typed_pending_bet_is_dated_now_and_not_a_history(fresh_db, monkeypatch):
    monkeypatch.setattr(service, "now_local", lambda: datetime(2026, 12, 4, 11, 0))
    res = typed(monkeypatch, [BETIS])
    b = db.get_bet(UID, res["new"][0])
    assert b["placed_at"] == "2026-12-04 11:00" and "sin fecha" not in b["review_reasons"]
    assert not res["history"]                             # not "Historial comprobado / estaban plegadas"


def test_typed_bets_on_other_teams_are_not_duplicates(fresh_db, monkeypatch):
    typed(monkeypatch, [BETIS], "Betis over 2.5 1.90 10€")
    res = typed(monkeypatch, [dict(BETIS, home="Celta", market_raw="Celta over 2.5")], "Celta over 2.5 1.90 10€")
    assert len(res["new"]) == 1 and res["dups"] == 0


def test_the_same_typed_bet_a_week_later_is_another_bet(fresh_db, monkeypatch):
    monkeypatch.setattr(service, "now_local", lambda: datetime(2026, 11, 27, 18, 0))
    typed(monkeypatch, [BETIS])
    monkeypatch.setattr(service, "now_local", lambda: datetime(2026, 12, 4, 18, 0))
    res = typed(monkeypatch, [BETIS])
    assert len(res["new"]) == 1


def test_a_typed_result_settles_the_bet_typed_before(fresh_db, monkeypatch):
    first = typed(monkeypatch, [BETIS])["new"][0]
    res = typed(monkeypatch, [dict(BETIS, odds=None, stake=None, status="won", status_raw="ganada")],
                "Betis over 2.5 ganada")
    assert not res["new"] and res["updated"] == [(first, "pending", "won")]


def test_a_stake_in_units_is_flagged():
    b = clean_extracted(raw_bet(stake=2, currency="u"))
    assert b["needs_review"] and "stake en u" in b["review_reasons"]


# ── prompts and replies ──

def test_a_name_prompt_does_not_swallow_a_typed_bet(fresh_db, monkeypatch):
    sent, processed, send = chat(monkeypatch)
    bid = db.new_batch(UID, "text")
    send("Betis over 2.5 a 1.90 10€ en Bet365", user_data={"await": ("tipster_batch", bid)})
    assert not db.tipsters(UID) and processed


def test_the_odds_prompt_reads_the_usual_ways_and_lets_a_bet_through(fresh_db, monkeypatch):
    assert [bot._num(v) for v in ("1,90", "@1.90", "a 1,90", "x1.9", "15 euros", "15e", "15 €")] == \
        [1.9, 1.9, 1.9, 1.9, 15.0, 15.0, 15.0]
    sent, processed, send = chat(monkeypatch)
    send("Betis over 2.5 a 1.90 10€ en Bet365", user_data={"await": ("odds", 1)})
    assert processed and not any("cancelado" in s for s in sent)


def _pick_with_buttons():
    tid = picks.tipster_named(UID, "Betinum")
    pid = picks.store(UID, [dict(PICK_READ, away="Sevilla")], tid, None, "2026-12-04", "x", dated=True)[0]
    return pid, NS(reply_markup=bot.pick_message(UID, db.get_pick(UID, pid))["reply_markup"])


def test_answering_a_pick_edits_it_without_crashing(fresh_db, monkeypatch):
    pid, rt = _pick_with_buttons()
    sent, processed, send = chat(monkeypatch)
    send("Over 3.5 @ 2.40", reply_to=rt)                  # NameError: context (bot.py:890) before the fix
    p = db.get_pick(UID, pid)
    assert p["line"] == 3.5 and p["odds"] == 2.4 and sent


def test_answering_a_pick_with_money_records_the_bet(fresh_db, monkeypatch):
    pid, rt = _pick_with_buttons()
    sent, processed, send = chat(monkeypatch)
    send("lo cogí a 1.85 10€ en bet365", reply_to=rt)
    assert processed and "Betis" in processed[0][2]
    assert db.get_pick(UID, pid)["market"] == "Total Over 2.5"      # the pick is left as it was


# ── when the reader fails ──

def test_a_typed_bet_is_kept_when_it_cannot_be_read(fresh_db, monkeypatch):
    async def broken(*a, **k):
        raise ExtractError("falta OPENROUTER_API_KEY")
    monkeypatch.setattr(service, "ingest", broken)
    shown = []

    class Status:
        async def edit_text(self, text=None, **kw):
            shown.append(text)
    text = "Betis over 2.5 1.90 10€\nCelta btts 1.80 5€"
    asyncio.run(bot._read_and_answer(NS(bot=None), Status(), 1, UID, (), text, service.TYPED, ""))
    drafts = db.bets_where(UID, "state='draft'")
    assert [b["selection"] for b in drafts] == text.splitlines() and "/web" in shown[-1]


def test_a_pick_for_a_known_tipster_is_kept_when_it_cannot_be_read(fresh_db, monkeypatch):
    tid = picks.tipster_named(UID, "Betinum")

    async def broken(images=(), text=""):
        raise ExtractError("falta OPENROUTER_API_KEY")
    sent = []

    async def fake_reply(message, text, **kw):
        sent.append(text)
    monkeypatch.setattr(bot, "extract_picks", broken)
    monkeypatch.setattr(bot, "reply", fake_reply)
    msg = NS(from_user=NS(id=UID), chat_id=1)
    assert asyncio.run(bot._note_pick(None, msg, "Betis over 2.5 1.90 betinum"))
    p = db.recent_picks(UID)[0]
    assert p["tipster_id"] == tid and "No veo el partido" not in sent[0]
