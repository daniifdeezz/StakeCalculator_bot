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



def _csv():
    import os
    return open(os.path.join(os.path.dirname(__file__), "fixtures_oddshub.csv"), encoding="utf-8").read()


TABLE = """BETTRACKER_UNIDAD
(Valor de la unidad de OddsHub, copiado de la extensión el 2026-12-06 10:00)
2026-11-10 00:00 = 5
2026-11-11 02:00 = 6
"""


def test_unit_table_is_read_strictly():
    from app import unit_table
    assert unit_table.looks_like(TABLE) and not unit_table.looks_like("BETTRACKER_CASA: Luckia\nx")
    assert unit_table.parse(TABLE) == [("2026-11-10 00:00", 5.0), ("2026-11-11 02:00", 6.0)]
    assert unit_table.parse("BETTRACKER_UNIDAD\n2026-11-21 08:00 = 6,5 €\n2026-11-10 00:00 = 5") == \
        [("2026-11-10 00:00", 5.0), ("2026-11-21 08:00", 6.5)]
    for bad, why in [("BETTRACKER_UNIDAD\n", "ningún"), ("BETTRACKER_UNIDAD\n21/11 = 6", "no entiendo"),
                     ("BETTRACKER_UNIDAD\n2026-02-30 08:00 = 6", "no existe"),
                     ("BETTRACKER_UNIDAD\n2026-11-21 08:00 = 0", "no vale"),
                     ("BETTRACKER_UNIDAD\n2026-11-21 08:00 = 6\n2026-11-21 08:00 = 7", "misma fecha")]:
        with pytest.raises(ValueError, match=why):
            unit_table.parse(bad)
    steps = unit_table.parse(TABLE)
    assert unit_table.unit_at(steps, "2026-11-11 01:59") == 5.0
    assert unit_table.unit_at(steps, "2026-11-11 02:00") == 6.0
    assert unit_table.unit_at(steps, "2026-11-01 10:00") == 5.0          # before the first: the first


def test_oddshub_bets_in_euros_with_the_table(fresh_db):
    """Units × the value of one unit on the bet's date (the export's own date),
    as the extension's CSV for Bet-Analytix; the bookmaker's euros don't count."""
    import json
    from app import unit_table
    service.import_oddshub(1, _csv())
    units = stats.oddshub_units(1)
    assert len(units) == 16 and stats.report(1)["total"]["n"] == 0     # still out of your own stats
    first = next(u for u in units if u["label"].startswith("Pelle Larsson"))
    assert (first["stake"], first["profit"], first["ev"], first["fair"], first["clv"], first["profile"]) == \
        (2.0, 2.8, 20.0, 2.0, -5.94, "Value: cash")
    b = next(x for x in db.bets_where(1, "oh IS NOT NULL") if x["selection"].startswith("Pelle Larsson"))
    assert json.loads(b["oh"])["date"] == "2026-11-11 02:03"
    db.update_bet(1, b["id"], placed_at="2026-11-11 01:00", stake=40.0, oddshub_claimed=1)   # a bookmaker's
    steps = unit_table.parse(TABLE)
    unit_table.save(1, steps)
    euros = stats.oddshub_units(1, stats.oddshub_steps(1))
    for u, e in zip(units, euros):
        k = 6.0 if u["date"] >= "2026-11-11 02:00" else 5.0
        assert e["stake"] == pytest.approx(u["stake"] * k) and e["profit"] == pytest.approx(u["profit"] * k)
    pelle = next(e for e in euros if e["label"].startswith("Pelle Larsson"))
    assert (pelle["stake"], pelle["profit"]) == (12.0, pytest.approx(16.8))    # 02:03 -> 6 €, not the 40 €


def test_oddshub_rows_imported_before_are_filled_in(fresh_db):
    service.import_oddshub(1, _csv())
    db.update_bet(1, db.bets_where(1)[0]["id"], oh=None)             # imported before this change
    assert len(stats.oddshub_units(1)) == 15
    service.import_oddshub(1, _csv())                                # importing again fills it in
    assert len(stats.oddshub_units(1)) == 16


class Msg:
    def __init__(self):
        self.from_user = type("U", (), {"id": 1})()
        self.text = []

    async def reply_text(self, text, **kw):
        self.text.append(text)


def test_bot_graphs_only_oddshub(fresh_db):
    from app import unit_table
    bets = [raw_bet(event="A%d vs B" % i, status="won" if i % 3 else "lost", payout=21.0,
                    placed_at="2026-%02d-%02d 20:00" % (9 + i % 2, 1 + i)) for i in range(12)]
    import app.service as svc
    svc_extract = svc.extract
    svc.extract = fake_extract(bets)
    try:
        res = asyncio.run(service.ingest(1, text="x"))
    finally:
        svc.extract = svc_extract
    db.save_batch(1, res["batch_id"], db.add_tipster(1, "Uno"))
    assert "gx:m:all" in str(stats_view.keyboard(1, None).to_dict())
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, "all", "all"))       # your own bets: no graphs
    assert bot.sent[0][0] == "text" and "OddsHub" in bot.sent[0][1]
    service.import_oddshub(1, _csv())
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, "all", "all"))
    assert [k for k, _ in bot.sent] == ["photo"] * 6 + ["text"]        # in units, and how to get euros
    assert "OddsHub · en unidades" in bot.sent[0][1] and "Copiar para BetTracker" in bot.sent[-1][1]
    unit_table.save(1, unit_table.parse(TABLE))
    bot = Bot()
    asyncio.run(stats_view.send_graphs(bot, 5, 1, "overview", "2026-11"))
    assert bot.sent == [("photo", graphs.CAPTIONS_EV["overview"] + " · OddsHub · 1u = 5 € → 6 € · 11/2026")]
    menu = str(stats_view.graphs_menu("all").to_dict())
    assert "gx:o:all" in menu and "gx:p:all" in menu and "tuyas" not in menu
    assert "gx:m:2026-11" in str(stats_view.period_menu(1).to_dict())


def test_unit_table_reply(fresh_db):
    from app import unit_table
    service.import_oddshub(1, _csv())
    assert "no me lo has pasado" in stats_view.unit_table_text(1)
    unit_table.save(1, unit_table.parse(TABLE.replace("2026-11-10 00:00", "2026-11-11 01:55")))
    out = stats_view.unit_table_text(1, saved=True)
    assert "guardado" in out and "desde el 11/11/2026 02:00: 1u = <b>6 €</b>" in out
    assert "anteriores al 11/11/2026 01:55" in out
    msg = Msg()
    asyncio.run(stats_view.cmd_unit(type("Up", (), {"message": msg})(), None))
    assert "Valor de la unidad de OddsHub" in msg.text[0]


def test_unit_marks_render():
    us = _units(40)
    bufs, err = graphs.build(us, "overview", marks=[("2026-11-05 00:00", "6 €")])
    assert err is None and bufs[0].getvalue()[:4] == b"\x89PNG"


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




def test_pasting_the_table_in_the_bot(fresh_db):
    from app import bot as botmod, unit_table
    ctx = type("Ctx", (), {"bot": Bot()})()
    asyncio.run(botmod._process(ctx, 5, 1, text=TABLE))
    assert unit_table.load(1) == [("2026-11-10 00:00", 5.0), ("2026-11-11 02:00", 6.0)]
    assert "guardado" in ctx.bot.sent[-1][1]
    asyncio.run(botmod._process(ctx, 5, 1, text=TABLE + "2026-12-01 10:00 = siete\n"))
    assert "No he guardado nada" in ctx.bot.sent[-1][1]
    assert len(unit_table.load(1)) == 2                              # the one saved before stays
