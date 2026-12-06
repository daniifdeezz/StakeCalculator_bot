"""Picks written by hand on one line: failures found by hand-playing the reader."""
import asyncio
import re
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from app import bot, db, picks, undo
from tests.test_picks import UID, draft, sugg


def P(home, away=None, market=None, line=None, odds=None, source=None, sport="Football"):
    return {"from_image": False, "source": source, "date": None, "sport": sport, "home": home,
            "away": away, "market": market, "line": line, "odds": odds}


def _reader(monkeypatch, answer, delay=0.0):
    """extract_picks played by hand: answer(text) is what a model following PICK_PROMPT returns."""
    sent, reads = [], []

    async def fake_read(images=(), text=""):
        reads.append(text)
        await asyncio.sleep(delay)
        return [dict(p) for p in answer(text)]

    async def fake_reply(message, text, **kw):
        sent.append((text, kw))

    async def fake_process(context, chat_id, user_id, **kw):
        sent.append(("<read as bets>", {}))
    monkeypatch.setattr(bot, "extract_picks", fake_read)
    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "_process", fake_process)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.01)
    return sent, reads


def _type(line, reply_to=None):
    """The user sends `line` (on_text, waiting for a forward that never comes)."""
    tasks = []

    async def run():
        loop = asyncio.get_running_loop()
        ctx = NS(chat_data={}, user_data={}, bot=None,
                 application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
        await bot.on_text(NS(message=NS(from_user=NS(id=UID), chat_id=1, text=line, reply_to_message=reply_to)), ctx)
        while tasks:
            await tasks.pop(0)
    asyncio.run(run())


def _tips(*names):
    return [picks.tipster_named(UID, n) for n in names]


def _picked():
    """[(home, tipster name or None, market)] of the saved picks, oldest first."""
    names = {t["id"]: t["name"] for t in db.tipsters(UID)}
    return [(p["home"], names.get(p["tipster_id"]), p["market"]) for p in reversed(db.recent_picks(UID))]


def _asia(text):
    src = next((n for n in ("sus tg", "Sus TG") if n.lower() in text.lower()), None)
    m = re.search(r"-\d+(?:\.\d+)?", text)          # the line written ("-2.5"; "-3.5" in a fix)
    line = float(m.group()) if m else -2.5
    odds = re.search(r"@\s*(\d+(?:\.\d+)?)", text)
    return [P("Asia Lions", None, "Asia Lions %s" % line, line, source=src, sport="Basketball",
              odds=float(odds.group(1)) if odds else None)] if "asia" in text.lower() else []


# ── answering the bot ───────────────────────────────────────────────────

def test_reply_to_a_written_pick_edits_it(fresh_db, monkeypatch):
    """«Responder» to a pick: _edit_pick used `context` without having it (NameError)."""
    sent, _ = _reader(monkeypatch, _asia)
    _tips("sus tg")
    _type("asia lions -2.5 sus tg")
    pid = db.recent_picks(UID)[0]["id"]
    _type("Asia Lions -3.5 @1.90", reply_to=NS(reply_markup=sent[-1][1]["reply_markup"]))
    p = db.get_pick(UID, pid)
    assert p["line"] == -3.5 and p["odds"] == 1.9 and "Cogiste" not in sent[-1][0]


def test_reply_with_the_name_to_which_tipster(fresh_db, monkeypatch):
    """Answering «¿De qué tipster es?» with a name gives the pick that tipster; it used
    to become the pick's market ('sus tg', line lost)."""
    sent, _ = _reader(monkeypatch, _asia)
    _tips("Betinum")
    _type("asia lions -2.5")
    pid = db.recent_picks(UID)[0]["id"]
    assert "¿De qué tipster es?" in sent[-1][0]
    _type("sus tg", reply_to=NS(reply_markup=sent[-1][1]["reply_markup"]))
    p = db.get_pick(UID, pid)
    assert p["market"] == "Asia Lions -2.5" and p["line"] == -2.5
    assert db.tipster(p["tipster_id"])["name"] == "sus tg"


def test_forward_after_the_wait_is_not_also_the_lines_comment(fresh_db, monkeypatch):
    """The forward comes once NOTE_WAIT is over, while the line is being read: the
    line was saved as its own pick AND applied to the forward as «Cogiste»."""
    gam = P("FC Barcelona", "Atl. Madrid", "Tiros Menos de 29,5", 29.5, 1.72)
    sent, _ = _reader(monkeypatch, lambda t: _asia(t) or [gam], delay=0.3)
    monkeypatch.setattr(bot, "NOTE_WAIT", 0.05)
    monkeypatch.setattr(undo, "_LOCKS", {})           # the user's lock is taken by both: a fresh one for this loop
    tasks = []

    async def run():
        loop = asyncio.get_running_loop()
        ctx = NS(chat_data={}, user_data={}, bot=None,
                 application=NS(create_task=lambda c: tasks.append(loop.create_task(c))))
        await bot.on_text(NS(message=NS(from_user=NS(id=UID), chat_id=1, text="asia lions -2.5 sus tg",
                                        reply_to_message=None)), ctx)
        await asyncio.sleep(0.15)                    # past NOTE_WAIT, within NOTE_WAIT + 1
        origin = NS(chat=NS(title="Las Reglas Del Juego", username=None),
                    date=datetime(2026, 12, 2, 14, 22, tzinfo=timezone.utc))
        await bot.on_forward(NS(message=NS(forward_origin=origin, from_user=NS(id=UID), chat_id=1, photo=None,
                                           document=None, media_group_id=None, text="x", caption=None)), ctx)
        while tasks:
            await tasks.pop(0)
    asyncio.run(run())
    assert not any("Cogiste" in s[0] for s in sent)
    assert [p["market"] for p in db.recent_picks(UID)] == ["Asia Lions -2.5", "Tiros Menos de 29,5"]


def _q(data):
    async def nothing(*a, **k):
        pass
    return NS(callback_query=NS(from_user=NS(id=UID), data=data, answer=nothing, edit_message_text=nothing,
                                edit_message_reply_markup=nothing, message=NS(chat_id=1)))


def test_buttons_act_on_every_pick_of_a_written_line(fresh_db, monkeypatch):
    """«Borrar» and «No es de …» only touched the first pick of 'betis … y sevilla … betinum'."""
    _reader(monkeypatch, lambda t: [P("Betis", None, "Total Over 2.5", 2.5), P("Sevilla", None, "Sevilla -1", -1)])
    _, other = _tips("Betinum", "Gamester")
    _type("betis over 2.5 y sevilla -1 betinum")
    first = db.recent_picks(UID)[-1]["id"]
    asyncio.run(bot.on_callback(_q("pq:%d:%d" % (first, other)), NS(user_data={}, bot=None)))
    assert [t for _, t, _ in _picked()] == ["Gamester", "Gamester"]
    asyncio.run(bot.on_callback(_q("pdm:%d" % first), NS(user_data={}, bot=None)))
    assert db.recent_picks(UID) == []


# ── which tipster ───────────────────────────────────────────────────────

@pytest.mark.parametrize("line", [
    "asia lions -2.5 sus tg.",            # a full stop
    "asia lions -2.5 sus tg 🔥",           # an emoji
    "de sus tg: asia lions -2.5",         # "de" before a name at the start
    "asia lions (sus tg) -2.5",           # in the middle
])
def test_known_tipster_with_punctuation_around(fresh_db, monkeypatch, line):
    _reader(monkeypatch, _asia)
    _tips("sus tg")
    _type(line)
    assert _picked() == [("Asia Lions", "sus tg", "Asia Lions -2.5")]


@pytest.mark.parametrize("line", [
    "asia lions -2.5 (sus tg)",           # brackets at the end
    "sus tg: asia lions -2.5",            # PICK_PROMPT's own example: 'betinum: Betis over 2.5'
    "[sus tg] asia lions -2.5",
    "asia lions -2.5 sus tg 🔥",
])
def test_new_tipster_with_punctuation_around(fresh_db, monkeypatch, line):
    _reader(monkeypatch, _asia)
    _type(line)
    assert _picked() == [("Asia Lions", "sus tg", "Asia Lions -2.5")]


def test_new_tipster_with_numbers_in_the_name(fresh_db, monkeypatch):
    _reader(monkeypatch, lambda t: [P("Valencia", None, "Más de 4.5 tarjetas", 4.5, source="Tipster77")])
    _type("Valencia más de 4.5 tarjetas 2u Tipster77")
    assert _picked() == [("Valencia", "Tipster77", "Más de 4.5 tarjetas")]


def test_tipster_written_without_accents_or_with_a_typo_is_not_a_new_one(fresh_db, monkeypatch):
    _tips("Análisis Total", "Betinum")
    _reader(monkeypatch, lambda t: [P("Sevilla", None, "Sevilla -0.5", -0.5, 1.95, source="analisis total")])
    _type("sevilla -0.5 @1.95 analisis total")
    _reader(monkeypatch, lambda t: [P("Getafe", None, "Getafe gana", None, 2.3, source="betinun")])
    _type("Getafe ganna @2.3 betinun")
    assert [t for _, t, _ in _picked()] == ["Análisis Total", "Betinum"]
    assert sorted(t["name"] for t in db.tipsters(UID)) == ["Análisis Total", "Betinum"]


@pytest.mark.parametrize("tipster, line, answer", [
    ("Madrid", "over 2.5 betis - real madrid", P("Betis", "Real Madrid", "Total Over 2.5", 2.5)),
    ("Madrid", "madrid -1.5 @1.80", P("Madrid", None, "Madrid -1.5", -1.5, 1.8)),
    ("Over", "over 2.5 goles betis", P("Betis", None, "Over 2.5 goles", 2.5)),
])
def test_tipster_named_like_a_word_of_the_pick(fresh_db, monkeypatch, tipster, line, answer):
    """The tipster's name was cut off the line before reading: 'Betis vs Real', '2.5 goles',
    or «No veo el partido en «-1.5 @1.80»»."""
    _tips(tipster)

    def read(text):        # what is left once the name is cut off still reads, but wrong
        if text == line:
            return [answer]
        return [] if not any(c.isalpha() for c in text.replace("goles", "")) else \
            [dict(answer, away=answer["away"] and answer["away"].split()[0], market=text[:text.find(" b")])]
    _reader(monkeypatch, read)
    _type(line)
    assert _picked() == [(answer["home"], None, answer["market"])]


def test_sign_of_the_line_after_a_tipster_at_the_start(fresh_db):
    _tips("Betinum")
    assert bot.tipster_in_line(UID, "betinum -1.5 madrid")[1] == "-1.5 madrid"


@pytest.mark.parametrize("line, answer, want", [
    ("📌 betis over 2.5 betinum", P("Betis", None, "Total Over 2.5", 2.5, source="betinum"), "Betinum"),
    ("pick asia lions -2.5 (sus tg)", P("Asia Lions", None, "Asia Lions -2.5", -2.5, source="sus tg"), "sus tg"),
    ("Pick del día: Sevilla gana @1.90 pepe tips", P("Sevilla", None, "Sevilla gana", None, 1.9, source="pepe tips"),
     "pepe tips"),
    ("pick betis over 2.5", P("Betis", None, "Total Over 2.5", 2.5), None),
])
def test_pick_prefix_never_makes_a_tipster_of_the_first_word(fresh_db, monkeypatch, line, answer, want):
    """'📌 betis over 2.5 betinum' was saved as a pick of a new tipster «betis»."""
    _tips("Betinum", "sus tg")
    _reader(monkeypatch, lambda t: [dict(answer, source=answer["source"] if answer["source"] and
                                         answer["source"] in t else None)])
    _type(line)
    assert _picked() == [(answer["home"], want, answer["market"])]
    assert not {"betis", "asia", "del"} & {t["name"] for t in db.tipsters(UID)}


def test_two_tipsters_in_one_line(fresh_db, monkeypatch):
    _tips("Betinum", "sus tg")

    def read(text):
        b = "betinum" in text
        return [P("Betis", None, "Total Over 2.5" + ("" if text.endswith("sus tg") else " betinum"), 2.5,
                  source="betinum" if b and text.endswith("sus tg") else None),
                P("Lakers", None, "Lakers -4.5", -4.5, source="sus tg" if text.endswith("sus tg") else None)]
    _reader(monkeypatch, read)
    _type("betis over 2.5 betinum, lakers -4.5 sus tg")
    assert [(h, t) for h, t, _ in _picked()] == [("Betis", "Betinum"), ("Lakers", "sus tg")]


def test_tipster_read_as_the_other_team(fresh_db, monkeypatch):
    """The reader puts the name in 'away': the pick 'Lakers vs Juanma' never finds the Lakers bet."""
    _reader(monkeypatch, lambda t: [P("Lakers", "Juanma", "Lakers -4.5", -4.5, sport="Basketball")])
    _type("lakers -4.5 juanma")
    p = db.recent_picks(UID)[0]
    assert p["away"] is None and db.tipster(p["tipster_id"])["name"].lower() == "juanma"
    b = draft(event="Los Angeles Lakers vs Boston Celtics", home="Los Angeles Lakers", away="Boston Celtics",
              sport="Basketball", market_raw="Hándicap", market_type="ASIAN_HANDICAP", selection="Lakers -4.5",
              team_side="home", line=-4.5, home_handicap=None, odds=1.9, placed_at=p["posted_at"] + " 18:00")
    assert sugg(b) and sugg(b)["pick_id"] == p["id"]


# ── what is taken as a written pick ─────────────────────────────────────

def test_a_pick_longer_than_80_characters(fresh_db, monkeypatch):
    line = "Real Madrid vs FC Barcelona más de 9.5 córners totales @1.85 stake 2u, muy seguro sus tg"
    _reader(monkeypatch, lambda t: [P("Real Madrid", "FC Barcelona", "Más de 9.5 córners", 9.5, 1.85,
                                      source="sus tg" if "sus tg" in t else None)])
    _tips("sus tg")
    _type(line)
    assert _picked() == [("Real Madrid", "sus tg", "Más de 9.5 córners")]


def test_several_picks_written_one_per_line(fresh_db, monkeypatch):
    _tips("Betinum", "sus tg")
    _reader(monkeypatch, lambda t: [P("Betis", None, "Total Over 2.5", 2.5, source="betinum")] if "betis" in t else
            [P("Lakers", None, "Lakers -4.5", -4.5, source="sus tg")] if "lakers" in t else [])
    _type("betis over 2.5 betinum\nlakers -4.5 sus tg")
    assert [(h, t) for h, t, _ in _picked()] == [("Betis", "Betinum"), ("Lakers", "sus tg")]


def test_editing_only_the_odds_keeps_the_line(fresh_db):
    tid = picks.tipster_named(UID, "Betinum")
    pid = picks.store(UID, [{"from_image": False, "source": None, "date": None, "sport": "Football",
                             "home": "Betis", "away": "Sevilla", "market": "Total Over 2.5", "line": 2.5,
                             "odds": 1.9}], tid, None, "2026-12-04", "x", dated=True)[0]
    p = picks.edit(UID, pid, "@ 1.85")
    assert p["line"] == 2.5 and p["odds"] == 1.85 and p["market"] == "Total Over 2.5"
