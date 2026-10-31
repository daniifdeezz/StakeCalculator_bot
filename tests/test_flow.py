import asyncio
import csv
import io

import pytest

from app import db, service
from app.betlogic import clean_extracted, realized_profit
from app.export_betanalytix import export_state
from app.extract import _clean_json, chunk_text


def raw_bet(**kw):
    base = {
        "ticket_id": None, "placed_at": "2026-10-30 20:30",
        "sport": "Football", "competition": "LaLiga", "event": "Real Madrid vs Getafe",
        "home": "Real Madrid", "away": "Getafe", "kickoff": "2026-10-30 21:00",
        "is_live": False, "market_raw": "Hándicap (0:1) - Real Madrid",
        "market_type": "EURO_HANDICAP", "selection": "Real Madrid (-1) EH",
        "team_side": "home", "line": None, "home_handicap": -1, "odds": 2.10,
        "stake": 10, "currency": "EUR", "is_freebet": False, "status": "pending",
        "payout": None, "is_parlay": False, "legs": [], "confidence": 0.95, "doubts": None,
    }
    base.update(kw)
    return base


def fake_extract(bets):
    async def _fake(images=(), text="", note=""):
        return list(bets), 0
    return _fake


def run(coro):
    return asyncio.run(coro)


def parse_csv(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8")), delimiter=";"))


def test_clean_flags_missing_fields():
    b = clean_extracted(raw_bet(odds=None, home_handicap=None))
    assert b["needs_review"] and "cuota" in b["review_reasons"]
    assert "hándicap europeo" in b["review_reasons"]


def test_profit_rules():
    assert realized_profit({"status": "won", "stake": 10, "odds": 2.1}) == pytest.approx(11)
    assert realized_profit({"status": "lost", "stake": 10, "odds": 2.1, "is_freebet": 1}) == 0
    assert realized_profit({"status": "won", "stake": 10, "odds": 2.1, "is_freebet": 1}) == pytest.approx(11)
    assert realized_profit({"status": "half_lost", "stake": 10, "odds": 2.1}) == -5
    assert realized_profit({"status": "cashout", "stake": 10, "odds": 2.1, "payout": 14}) == 4


def test_export_state_keeps_profit_exact():
    assert export_state(10, 2.0, 10)[0] == "W"
    assert export_state(10, 2.0, -10)[0] == "L"
    assert export_state(10, 2.0, 0)[0] == "C"
    state, odds, stake, note = export_state(10, 2.0, 5)          # half won
    assert state == "W" and stake * (odds - 1) == pytest.approx(5) and note
    state, odds, stake, note = export_state(10, 2.0, -5)         # half lost
    assert state == "L" and stake == 5 and note


def test_full_flow(fresh_db, monkeypatch):
    uid = 1
    legs = [raw_bet(),
            raw_bet(market_raw="Hándicap (0:1) - Empate", selection="Empate (Real Madrid -1) EH",
                    team_side="draw", odds=4.0, stake=3.33),
            raw_bet(event="Betis vs Sevilla", home="Betis", away="Sevilla",
                    market_type="TOTAL", market_raw="Más de 2.5", selection="Más de 2.5",
                    team_side="over", line=2.5, home_handicap=None, odds=1.9, stake=10)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    res = run(service.ingest(uid, text="x"))
    assert len(res["new"]) == 3 and not res["updated"]

    tid = db.add_tipster(uid, "Pepe Picks")
    saved = db.save_batch(uid, res["batch_id"], tid)
    assert len(saved) == 3

    sugg = service.suggest_groups(uid, saved)
    assert len(sugg) == 1
    f, group_legs = sugg[0]
    assert (f.side, f.line) == ("home", -1.0) and len(group_legs) == 2

    # same screenshot again -> duplicates, nothing new
    res2 = run(service.ingest(uid, text="x"))
    assert res2["new"] == [] and res2["dups"] == 3

    gid, f, label = service.make_group(uid, [b["id"] for b in group_legs], allow_approx=False)
    assert label == "Real Madrid AH -1"

    # settled screenshot: Madrid won by exactly 1 -> EH home lost, EH draw won
    settled = [dict(legs[0], status="lost"), dict(legs[1], status="won", payout=13.32),
               dict(legs[2], status="won", payout=19.0)]
    monkeypatch.setattr(service, "extract", fake_extract(settled))
    res3 = run(service.ingest(uid, text="x"))
    assert len(res3["updated"]) == 3 and res3["new"] == []

    files, pending = service.build_exports(uid)
    assert pending == 0 and len(files) == 1
    name, data, n, ids = files[0]
    assert name == "betanalytix_Pepe_Picks_2026-10.csv" and n == 2
    rows = parse_csv(data)
    ah = next(r for r in rows if "AH -1" in r["Label"])
    assert ah["State"] == "C"                    # push: got the stake back (13.32 vs 13.33)
    assert ah["Stake"] == "13.33" and "@2.10" in ah["Comment"]       # legs listed
    over = next(r for r in rows if "Más de 2.5" in r["Label"])
    assert over["State"] == "W" and over["Odds"] == "1.900" and over["Date"] == "30/10/2026 20:30"
    assert over["Comment"] == ""

    db.mark_exported(uid, [i for f_ in files for i in f_[3]])
    assert service.build_exports(uid)[0] == []


def test_manual_join_over_2_75(fresh_db, monkeypatch):
    uid = 2
    legs = [raw_bet(market_type="TOTAL", market_raw="Más de 2.5", selection="Más de 2.5",
                    team_side="over", line=2.5, home_handicap=None, odds=1.80, stake=10),
            raw_bet(market_type="TOTAL", market_raw="Más de 3", selection="Más de 3",
                    team_side="over", line=3.0, home_handicap=None, odds=2.20, stake=10)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    res = run(service.ingest(uid, text="x"))
    tid = db.add_tipster(uid, "Propias")
    saved = db.save_batch(uid, res["batch_id"], tid)
    assert service.suggest_groups(uid, saved) == []          # odds differ: not automatic
    gid, f, label = service.make_group(uid, saved, allow_approx=True)
    assert label == "Más de 2.75" and not f.exact and f.odds == pytest.approx(2.0)


def test_join_refuses_other_match(fresh_db, monkeypatch):
    uid = 3
    legs = [raw_bet(), raw_bet(event="Betis vs Sevilla", home="Betis", away="Sevilla",
                               team_side="draw", odds=4.0, stake=3.33)]
    monkeypatch.setattr(service, "extract", fake_extract(legs))
    res = run(service.ingest(uid, text="x"))
    saved = db.save_batch(uid, res["batch_id"], db.add_tipster(uid, "X"))
    with pytest.raises(ValueError, match="mismo partido"):
        service.make_group(uid, saved)


def test_clean_json_tolerates_fences():
    assert _clean_json('```json\n{"bets": []}\n```') == {"bets": []}


def test_chunk_text_splits_on_blank_lines():
    text = "\n\n".join("apuesta %d\ncuota 2.0" % i for i in range(500))
    chunks = chunk_text(text, size=500)
    assert all(len(c) <= 500 for c in chunks)
    assert "".join(chunks).count("apuesta") == 500


def test_bot_builds():
    from app.bot import build_application
    app = build_application("123456:TESTTOKEN", updater=False)
    assert app.handlers


def test_parse_date_formats_and_future_year():
    from datetime import datetime
    from app.betlogic import parse_date
    now = datetime(2026, 1, 5, 12, 0)
    assert parse_date("2026-01-04 22:35", now) == ("2026-01-04 22:35", False)
    assert parse_date("04/01/2026", now) == ("2026-01-04", False)
    assert parse_date("2026-12-30 21:00", now) == ("2025-12-30 21:00", True)
    assert parse_date("mañana", now) == ("", False)


def test_missing_date_is_flagged():
    b = clean_extracted(raw_bet(placed_at=None, kickoff="2026-10-30 21:00"))
    assert b["placed_at"] == "" and b["kickoff"] == "2026-10-30 21:00"
    assert "sin fecha de apuesta" in b["review_reasons"]


def test_user_date_input(monkeypatch):
    from datetime import datetime
    from app import bot
    monkeypatch.setattr(bot, "now_local", lambda: datetime(2026, 1, 5, 12, 0))
    assert bot.parse_user_date("30/12 22:35") == "2025-12-30 22:35"
    assert bot.parse_user_date("04/01/2026") == "2026-01-04"
    assert bot.parse_user_date("2026-01-04 10:00") == "2026-01-04 10:00"
    assert bot.parse_user_date("32/01") == ""


def test_hidden_match_taken_from_same_screenshot(fresh_db, monkeypatch):
    # Betfair: first bet expanded, second collapsed (no match visible)
    shown = raw_bet(event="Sampaense Basket vs Academica/Efapel", home="Sampaense Basket",
                    away="Academica/Efapel", sport="Basketball", market_type="TOTAL",
                    market_raw="Total de puntos (prórroga incluida) Más de +160.5",
                    selection="Más de 160.5", team_side="over", line=160.5, home_handicap=None,
                    odds=1.82, stake=5, status="won", payout=9.10, placed_at="2026-10-30 21:48")
    hidden = dict(shown, event=None, home=None, away=None, competition=None, sport="Football",
                  market_raw="Más de +158.5", selection="Más de 158.5", line=158.5,
                  stake=15, payout=27.30, placed_at=None)
    monkeypatch.setattr(service, "extract", fake_extract([dict(shown, _src=0), dict(hidden, _src=0)]))
    res = asyncio.run(service.ingest(5, text="x"))
    b = db.get_bet(5, res["new"][1])
    assert b["event"] == "Sampaense Basket vs Academica/Efapel" and b["sport"] == "Basketball"
    assert "partido deducido" in b["review_reasons"] and b["needs_review"]


def test_hidden_match_not_guessed_when_ambiguous():
    from app.service import fill_missing_events
    a = clean_extracted(raw_bet(event="A vs B", home="A", away="B"))
    c = clean_extracted(raw_bet(event="C vs D", home="C", away="D"))
    h = clean_extracted(raw_bet(event=None, home=None, away=None))
    out = fill_missing_events([(0, a), (0, c), (0, h)])
    assert out[2]["event"] == "" and "partido no visible" in out[2]["review_reasons"]


def test_same_line_twice_with_different_tickets_is_two_bets(fresh_db, monkeypatch):
    a = raw_bet(ticket_id="O/1/0001")
    b = raw_bet(ticket_id="O/1/0002")                  # identical bet, second ticket
    monkeypatch.setattr(service, "extract", fake_extract([a, b]))
    res = asyncio.run(service.ingest(6, text="x"))
    assert len(res["new"]) == 2 and res["dups"] == 0
    # both settle from a screenshot that doesn't show the references
    monkeypatch.setattr(service, "extract", fake_extract(
        [dict(a, ticket_id=None, status="won"), dict(b, ticket_id=None, status="won")]))
    res2 = asyncio.run(service.ingest(6, text="x"))
    assert len(res2["updated"]) == 2 and res2["new"] == []


def kmc(**kw):
    b = raw_bet(event="KMC vs Stand United", home="KMC", away="Stand United",
                market_type="MATCH_1X2", market_raw="Resultado - 2 Goles de Ventaja",
                selection="KMC", team_side="home", home_handicap=None, odds=1.40, stake=15,
                status="won", payout=21.0, placed_at="2026-10-30 13:00")
    b.update(kw)
    return b


def test_identical_twins_in_one_screenshot_are_two_bets(fresh_db, monkeypatch):
    # Betfair: the first KMC slip collapsed (no ref, no match), the second expanded
    collapsed = kmc(event=None, home=None, away=None, placed_at=None, ticket_id=None, _src=0)
    expanded = kmc(ticket_id="O/14203801/0002410", _src=0)
    monkeypatch.setattr(service, "extract", fake_extract([collapsed, expanded]))
    res = asyncio.run(service.ingest(8, text="x"))
    assert len(res["new"]) == 2 and res["dups"] == 0
    # the same screenshot sent again: both recognised, nothing new
    res = asyncio.run(service.ingest(8, text="x"))
    assert res["new"] == [] and res["dups"] == 2


def test_overlapping_album_screenshots_are_not_double_counted(fresh_db, monkeypatch):
    seen_twice = [kmc(ticket_id=None, _src=0), kmc(ticket_id=None, _src=1)]   # bottom of shot 0 = top of shot 1
    monkeypatch.setattr(service, "extract", fake_extract(seen_twice))
    res = asyncio.run(service.ingest(9, text="x"))
    assert len(res["new"]) == 1 and res["dups"] == 1


def test_resend_after_only_one_twin_was_stored(fresh_db, monkeypatch):
    # what the user has now: only the expanded twin was stored
    expanded = kmc(ticket_id="O/14203801/0002410", _src=0)
    monkeypatch.setattr(service, "extract", fake_extract([expanded]))
    asyncio.run(service.ingest(10, text="x"))
    collapsed = kmc(event=None, home=None, away=None, placed_at=None, ticket_id=None, _src=0)
    monkeypatch.setattr(service, "extract", fake_extract([collapsed, expanded]))
    res = asyncio.run(service.ingest(10, text="x"))
    assert len(res["new"]) == 1 and res["dups"] == 1      # the missing twin is added
