"""The stake calculator bot's /summary graphs, in the tracker."""
import asyncio

import pytest

from app import db, graphs, service, stats, stats_view
from tests.test_flow import fake_extract, raw_bet


def _units(n=30, clv=True):
    out = []
    for i in range(n):
        out.append({"tipster_id": 1 + i % 2, "book": ["Bet365", "Luckia", ""][i % 3], "sport": ["Football", "Basketball"][i % 2],
                    "date": "2026-%02d-%02d 20:00" % (10 + i % 3, 1 + i % 27), "odds": 1.6 + (i % 7) * 0.8,
                    "stake": 10.0, "profit": 12.0 if i % 3 else -10.0 if i % 5 else 0.0,
                    "clv": (i % 9 - 3) * 1.5 if clv else None})
    return out


@pytest.mark.parametrize("which", list(graphs.KINDS))
def test_each_set_renders(which):
    bufs, err = graphs.build(_units(), which, {1: "Uno", 2: "Dos"})
    assert err is None and len(bufs) == 1 and bufs[0].name == which + ".png"
    assert bufs[0].getvalue()[:4] == b"\x89PNG"


def test_all_and_without_clv():
    bufs, _ = graphs.build(_units(), "all")
    assert [b.name for b in bufs] == [k + ".png" for k in graphs.KINDS]
    bufs, _ = graphs.build(_units(clv=False), "all")      # no CLV: that set is left out
    assert "clv.png" not in [b.name for b in bufs] and len(bufs) == 5
    assert graphs.build(_units(clv=False), "clv") == (None, "no_clv")
    assert graphs.build(_units(1), "all") == (None, "no_dates")
    bufs, _ = graphs.build(_units(5), "all")              # few bets: placeholders, no crash
    assert len(bufs) == 6


def test_periods():
    us = _units()
    assert len(graphs.in_period(us, "2026-11")) == 10
    assert graphs.in_period(us, "all") == us
    assert graphs.period_of("last30")[2] == "últimos 30 días"
    assert graphs.period_of("x") is None


class Bot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(("text", text))

    async def send_photo(self, chat_id, photo, caption=None, **kw):
        self.sent.append(("photo", caption))


def test_bot_flow(fresh_db, monkeypatch):
    bets = [raw_bet(event="A%d vs B" % i, status="won" if i % 3 else "lost", payout=21.0,
                    placed_at="2026-%02d-%02d 20:00" % (9 + i % 2, 1 + i)) for i in range(12)]
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(1, text="x"))
    t1 = db.add_tipster(1, "Uno")
    db.save_batch(1, res["batch_id"], t1)
    assert "gx:m:0:all" in str(stats_view.keyboard(1, None).to_dict())
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, None, "all", "all"))
    assert [k for k, _ in bot.sent] == ["photo"] * 5 and "Todos" in bot.sent[0][1]   # no CLV yet
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, t1, "overview", "2026-10"))
    assert bot.sent == [("photo", graphs.CAPTIONS["overview"] + " · Uno · 10/2026")]
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, None, "clv", "all"))
    assert bot.sent[0][0] == "text" and "CLV" in bot.sent[0][1]
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, None, "all", "2025-01"))
    assert bot.sent[0][0] == "text"
    kb = str(stats_view.period_menu(1, 0).to_dict())
    assert "gx:m:0:2026-10" in kb and "gx:m:0:last30" in kb
    assert stats.units(1)[0][0]["clv"] is None


def test_oddshub_graphs(fresh_db):
    """OddsHub's bets: the export's own figures are kept, and its graphs carry
    the EV panels, as the stake calculator bot's."""
    import json
    import os
    csv = open(os.path.join(os.path.dirname(__file__), "fixtures_oddshub.csv"), encoding="utf-8").read()
    old = csv.replace(",value:vp", ",x", 1)                    # what an earlier import left: no "oh"
    service.import_oddshub(1, csv)
    us = stats.oddshub_units(1)
    assert len(us) == 16 and stats.report(1)["total"]["n"] == 0     # still out of your own stats
    first = next(u for u in us if u["label"].startswith("Pelle Larsson"))
    assert (first["stake"], first["profit"], first["ev"], first["fair"], first["clv"], first["profile"]) == \
        (2.0, 2.8, 20.0, 2.0, -5.94, "Value: cash")
    db.update_bet(1, db.bets_where(1)[0]["id"], oh=None)             # imported before this change
    assert len(stats.oddshub_units(1)) == 15
    service.import_oddshub(1, old)                                    # importing again fills it in
    assert len(stats.oddshub_units(1)) == 16
    assert json.loads(db.bets_where(1)[0]["oh"])["status"] in ("won", "lost", "void")
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, stats_view.ODDSHUB, "all", "all"))
    assert [k for k, _ in bot.sent] == ["photo"] * 6
    assert bot.sent[1][1].startswith("2/6 · " + graphs.CAPTIONS_EV["breakdown"]) and "OddsHub" in bot.sent[1][1]
    menu = str(stats_view.graphs_menu(stats_view.ODDSHUB, "all").to_dict())
    assert "gx:m:0:all" in menu and "gx:o:-1:all" in menu
    assert "gx:m:-1:all" in str(stats_view.graphs_menu(0, "all").to_dict())


def test_claimed_bet_keeps_the_export_row(fresh_db, monkeypatch):
    """A bet read from a bookmaker (euros) and claimed by the export: the
    OddsHub graphs use the export's units, once."""
    import os
    from app import oddshub
    csv = open(os.path.join(os.path.dirname(__file__), "fixtures_oddshub.csv"), encoding="utf-8").read()
    row = oddshub.parse(csv)[0]
    twin = {"id": 999, "batch_id": 1}
    monkeypatch.setattr(db, "find_unit_twin", lambda uid, b, state, exclude=(): twin if state == "draft"
                        and b["selection"] == row["selection"] else None)
    monkeypatch.setattr(db, "save_batch", lambda *a, **k: [])
    seen = {}
    real = db.update_bet
    monkeypatch.setattr(db, "update_bet", lambda uid, bid, **f: seen.setdefault(bid, {}).update(f) or real(uid, bid, **f))
    service.import_oddshub(1, csv)
    assert "oh" in seen[999] and '"ev": 20.0' in seen[999]["oh"]


def test_oddshub_in_euros(fresh_db):
    """Units to euros: /unidad, or worked out from the bets read from a
    bookmaker too, which keep what they really staked and won."""
    import json
    import os
    csv = open(os.path.join(os.path.dirname(__file__), "fixtures_oddshub.csv"), encoding="utf-8").read()
    service.import_oddshub(1, csv)
    assert stats.oddshub_unit(1) == (None, None)
    assert "/unidad" in stats_view._oh_name(1)
    units = stats.oddshub_units(1)
    db.set_setting(1, "oddshub_unit", 10)
    assert stats.oddshub_unit(1) == (10.0, "set")
    euros = stats.oddshub_units(1, 10.0)
    assert [e["stake"] for e in euros] == [u["stake"] * 10 for u in units]
    assert [e["profit"] for e in euros] == pytest.approx([u["profit"] * 10 for u in units])
    assert stats_view._oh_name(1) == "OddsHub · 1u = 10 €"
    db.set_setting(1, "oddshub_unit", None)
    # bets read from the bookmaker: 25 € for 2u, 12 € for 1u, 13 € for 1u -> 12.50 €/u
    rows = db.bets_where(1, "oh IS NOT NULL")
    for b, (stake, u) in zip(rows[:3], [(25.0, 2.0), (12.0, 1.0), (13.0, 1.0)]):
        oh = json.loads(b["oh"])
        oh["stake"] = u
        db.update_bet(1, b["id"], oddshub_claimed=1, stake=stake, oh=json.dumps(oh))
    assert stats.oddshub_unit(1) == (12.5, "guess")
    one = json.loads(db.bets_where(1, "oh IS NOT NULL")[0]["oh"])
    got = next(e for e in stats.oddshub_units(1, 12.5) if e["date"] == stats._date(rows[0]))
    assert got["stake"] == 25.0                                 # the bookmaker's real stake
    b0 = db.get_bet(1, rows[0]["id"])
    from app.betlogic import realized_profit
    assert got["profit"] == pytest.approx(realized_profit(b0) if b0["status"] != "pending" else one["profit"] * 12.5)


def _claimed(n_units_euros):
    """Bets in OddsHub and a bookmaker's history: [(date, units, euros)]."""
    import json
    for i, (date, u, e) in enumerate(n_units_euros):
        bid = db.insert_bet(1, db.new_batch(1, "t"), dict(raw_bet(event="T%d vs U" % i, placed_at=date,
                                                                 stake=e, status="won", payout=e * 2)))
        db.update_bet(1, bid, state="oddshub", oddshub_claimed=1,
                      oh=json.dumps({"stake": u, "profit": u, "odds": 2.0, "status": "won"}))


def test_unit_going_up_is_read_from_the_bets(fresh_db):
    from app.betlogic import clean_extracted  # noqa: F401
    rows = [("2026-10-%02d 20:00" % d, 1.0, 10.0) for d in range(1, 8)]
    rows.insert(3, ("2026-10-03 21:00", 1.0, 6.0))                        # under the bookmaker's limit
    rows += [("2026-11-%02d 20:00" % d, 2.0, 30.0) for d in range(1, 6)]   # 15 €/u from November
    _claimed(rows)
    steps, how = stats.oddshub_steps(1)
    assert how == "guess" and steps == [("", 10.0), ("2026-11-01 20:00", 15.0)]
    assert stats.unit_at(steps, "2026-10-20") == 10.0 and stats.unit_at(steps, "2026-11-02") == 15.0
    assert stats.unit_at(steps, "2026-09-01") == 10.0
    assert stats_view._oh_name(1) == "OddsHub · 1u = 10 € → 15 € (calculado)"
    assert stats_view._marks(1, stats_view.ODDSHUB) == [("2026-11-01 20:00", "1u = 15 €")]


def test_csv_only_bets_take_the_unit_of_their_day(fresh_db):
    import json
    for i, date in enumerate(["2026-10-10 20:00", "2026-11-25 20:00"]):
        bid = db.insert_bet(1, db.new_batch(1, "t"), dict(raw_bet(event="V%d vs W" % i, placed_at=date, stake=2.0)))
        db.update_bet(1, bid, state="oddshub",
                      oh=json.dumps({"stake": 2.0, "profit": -2.0, "odds": 2.0, "status": "lost"}))
    steps = [("", 10.0), ("2026-11-20", 20.0)]
    got = stats.oddshub_units(1, steps)
    assert [(u["stake"], u["profit"]) for u in got] == [(20.0, -20.0), (40.0, -40.0)]


class Msg:
    def __init__(self):
        self.from_user = type("U", (), {"id": 1})()
        self.text = []

    async def reply_text(self, text, **kw):
        self.text.append(text)


def _unit(*args):
    msg = Msg()
    upd = type("Up", (), {"message": msg})()
    ctx = type("C", (), {"args": list(args)})()
    asyncio.run(stats_view.cmd_unit(upd, ctx))
    return msg.text[-1]


def test_unit_command(fresh_db):
    assert "No sé cuánto" in _unit()
    assert "Primero dime" in _unit("15", "desde", "20/11/2026")
    assert "al principio: 1u = <b>10 €</b>" in _unit("10")
    out = _unit("15", "desde", "20/11/2026")
    assert "desde el 20/11/2026: 1u = <b>15 €</b>" in out
    _unit("12,5", "01/11/2026")
    assert stats.oddshub_steps(1) == ([("", 10.0), ("2026-11-01", 12.5), ("2026-11-20", 15.0)], "set")
    assert "No tengo" in _unit("quitar", "02/11/2026")
    _unit("quitar", "01/11/2026")
    assert stats.oddshub_steps(1)[0] == [("", 10.0), ("2026-11-20", 15.0)]
    assert "Uso" in _unit("mucho")
    _unit("auto")
    assert stats.oddshub_steps(1) == ([], None)
