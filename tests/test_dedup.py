"""A bet read twice (screenshot, then the pasted history) must be found even
when the two reads word it differently, and different bets must stay apart."""
from app import service
from tests.test_flow import fake_extract, raw_bet, run

UID = 7


def ingest(monkeypatch, bets, text=""):
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    return run(service.ingest(UID, images=[] if text else [b"x"], text=text))


def first(monkeypatch, **kw):
    return ingest(monkeypatch, [raw_bet(**kw)])["new"]


def again(monkeypatch, **kw):
    r = ingest(monkeypatch, [raw_bet(**kw)], text="historial")
    return len(r["new"]), r["dups"] + len(r["updated"])


SAME = [
    # fixture written another way
    dict(event="Atl. Madrid - Barcelona", home="Atl. Madrid", away="Barcelona"),
    dict(event="Atlético de Madrid vs FC Barcelona", home="Atlético de Madrid", away="FC Barcelona"),
    # odds read slightly differently, or missing in the history (a lost Winamax row)
    dict(odds=1.81),
    dict(odds=None, status="lost"),
    # the model classified the market differently / no line on one read
    dict(market_type="OTHER", selection="Atlético Madrid gana"),
    # minutes apart (one read shows the match time, the other the slip time)
    dict(placed_at="2026-10-30 21:00"),
    # reference only on the history row
    dict(ticket_id="6KUBLCMI / 2969427285"),
]
BASE = dict(event="Atlético Madrid vs Barcelona", home="Atlético Madrid", away="Barcelona",
            market_type="MATCH_1X2", selection="Atlético Madrid", team_side="home",
            home_handicap=None, odds=1.80, stake=10)


def test_same_bet_read_differently_is_found(fresh_db, monkeypatch):
    for k, variant in enumerate(SAME):
        bets = [raw_bet(**dict(BASE, placed_at="2026-10-%02d 20:30" % (1 + 3 * k), event="%s" % BASE["event"]))]
        # each case on its own day so cases don't see each other
        first_ids = ingest(monkeypatch, bets)["new"]
        assert len(first_ids) == 1
        v = dict(BASE, **variant)
        v["placed_at"] = variant.get("placed_at", "2026-10-30 20:30").replace("2026-10-30", "2026-10-%02d" % (1 + 3 * k))
        new, found = again(monkeypatch, **v)
        assert (new, found) == (0, 1), variant


def test_ticket_formats_match(fresh_db, monkeypatch):
    ingest(monkeypatch, [raw_bet(**dict(BASE, ticket_id="6KUBLCMI"))])
    assert again(monkeypatch, **dict(BASE, ticket_id="6KUBLCMI / 2969427285", event="Otro vs Partido")) == (0, 1)


def test_betfair_account_prefix_is_not_a_match(fresh_db, monkeypatch):
    for i in range(4):                                  # the user's references share "14203801"
        ingest(monkeypatch, [raw_bet(**dict(BASE, ticket_id="O/14203801/000012%d" % i,
                                            placed_at="2026-10-0%d 20:30" % (i + 1)))])
    new, _ = again(monkeypatch, **dict(BASE, ticket_id="O/14203801/0000999", placed_at="2026-10-01 20:30"))
    assert new == 1


DIFFERENT = [
    dict(selection="Barcelona", team_side="away"),                       # other side
    dict(odds=1.95),                                                     # other price
    dict(stake=15),                                                      # other stake
    dict(placed_at="2026-10-25 20:30"),                                  # days apart
    dict(event="Atlético Madrid vs Sevilla", away="Sevilla"),            # other match
    dict(market_type="TOTAL", selection="Más de 2.5", team_side="over", line=2.5),   # other market
    dict(ticket_id="X1Y2Z3W4Q"),                                          # both referenced, differently
]


def test_different_bets_stay_apart(fresh_db, monkeypatch):
    ingest(monkeypatch, [raw_bet(**dict(BASE, ticket_id="AAAAA11111"))])
    for variant in DIFFERENT:
        new, found = again(monkeypatch, **dict(BASE, **variant))
        assert (new, found) == (1, 0), variant
        from app import db
        db.discard(UID, [b["id"] for b in db.bets_where(UID, "state='draft' AND batch_id!=1")])


def test_over_and_under_same_line_are_two_bets(fresh_db, monkeypatch):
    tot = dict(BASE, market_type="TOTAL", line=2.5, team_side=None)
    ingest(monkeypatch, [raw_bet(**dict(tot, selection="Más de 2.5"))])
    assert again(monkeypatch, **dict(tot, selection="Menos de 2.5"))[0] == 1


def test_ladder_lines_same_stake_stay_apart(fresh_db, monkeypatch):
    tot = dict(BASE, market_type="TOTAL", team_side="over", odds=1.90)
    ingest(monkeypatch, [raw_bet(**dict(tot, selection="Más de 2.5", line=2.5))])
    assert again(monkeypatch, **dict(tot, selection="Más de 3", line=3.0, odds=1.91))[0] == 1


# ── cash-out ─────────────────────────────────────────────────────────────

def clean(**kw):
    from app.betlogic import clean_extracted
    from app.config import now_local
    return clean_extracted(raw_bet(**kw), now=now_local())


def test_cashout_from_the_printed_word():
    for word in ("Cash Out", "Cashout 5,96 €", "Cash-out realizado", "Retirada", "Vendida", "Cerrada con Cash Out"):
        b = clean(status="won", status_raw=word, payout=5.96, stake=5, odds=4.10)
        assert b["status"] == "cashout", word
    assert clean(status="won", status_raw="Ganada", payout=21, stake=10, odds=2.10)["status"] == "won"
    assert clean(status="won", status_raw="Cerrada", payout=21, stake=10, odds=2.10)["status"] == "won"
    assert clean(status="won", status_raw="Pago anticipado", payout=21, stake=10, odds=2.10)["status"] == "won"


def test_cashout_from_the_money():
    b = clean(status="won", payout=12.5, stake=10, odds=2.10)          # paid less than 21
    assert b["status"] == "cashout" and "cashout deducido" in b["review_reasons"]
    assert clean(status="lost", payout=3.2, stake=10, odds=2.10)["status"] == "cashout"
    assert clean(status="void", payout=7.0, stake=10, odds=2.10)["status"] == "cashout"
    b = clean(status="won", payout=11.0, stake=10, odds=2.10)          # net winnings read as payout
    assert b["status"] == "won" and b["payout"] == 21.0
    assert clean(status="lost", payout=0, stake=10, odds=2.10)["status"] == "lost"
    b = clean(status="lost", payout=21, stake=10, odds=2.10)            # potential return read
    assert b["status"] == "lost" and b["payout"] == 0
    assert clean(status="void", payout=10, stake=10, odds=2.10)["status"] == "void"
    assert clean(status="won", payout=0.5, stake=1, odds=46, is_freebet=True)["status"] == "won"


def test_later_read_does_not_undo_a_cashout(fresh_db, monkeypatch):
    from app import db
    ingest(monkeypatch, [raw_bet(**dict(BASE, status="cashout", payout=6.0))])
    ingest(monkeypatch, [raw_bet(**dict(BASE, status="won", payout=18.0))], text="historial")
    assert db.bets_where(UID)[0]["status"] == "cashout"


def test_same_reference_twice_in_one_paste_is_one_bet(fresh_db, monkeypatch):
    # a page that repeats every card (Betfair, extension 2.3.x) -> each bet x4 in the text
    bets = []
    for k in range(3):
        bets += [raw_bet(**dict(BASE, ticket_id="O/14203801/000243%d" % k,
                                placed_at="2026-11-01 1%d:00" % k))] * 4
    r = ingest(monkeypatch, bets, text="historial")
    assert len(r["new"]) == 3 and r["dups"] == 9
    # pasting it again: all known
    r = ingest(monkeypatch, bets, text="historial")
    assert len(r["new"]) == 0 and r["dups"] == 12


def test_identical_rows_without_reference_are_still_twins(fresh_db, monkeypatch):
    r = ingest(monkeypatch, [raw_bet(**BASE)] * 2, text="historial")
    assert len(r["new"]) == 2
