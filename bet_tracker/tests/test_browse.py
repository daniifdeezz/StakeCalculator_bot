import asyncio
from types import SimpleNamespace

from app import browse, db, service
from tests.test_flow import fake_extract, raw_bet


class FakeQuery:
    def __init__(self, data, user_id):
        self.data = data
        self.from_user = SimpleNamespace(id=user_id)
        self.message = SimpleNamespace(reply_text=self._reply)
        self.text = None
        self.markup = None
        self.replies = []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, **kw):
        self.text, self.markup = text, reply_markup

    async def _reply(self, text, **kw):
        self.replies.append(text)


def press(context, user_id, data):
    q = FakeQuery(data, user_id)
    asyncio.run(browse.on_browse(SimpleNamespace(callback_query=q), context))
    return q


def callbacks(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def seed(monkeypatch, uid, n_pending=10, n_won=5):
    bets = []
    for i in range(n_pending):
        bets.append(raw_bet(event="Equipo%d vs Rival%d" % (i, i), placed_at="2026-10-%02d 20:00" % (i + 1)))
    for i in range(n_won):
        bets.append(raw_bet(event="Madrid%d vs Getafe" % i, status="won", payout=21.0,
                            placed_at="2026-09-%02d 18:00" % (i + 1)))
    monkeypatch.setattr(service, "extract", fake_extract(bets))
    res = asyncio.run(service.ingest(uid, text="x"))
    db.save_batch(uid, res["batch_id"], db.add_tipster(uid, "Pepe"))
    return res["new"]


def test_pages_filters_and_detail(fresh_db, monkeypatch):
    uid = 9
    ids = seed(monkeypatch, uid)
    ctx = SimpleNamespace(user_data={})
    st = browse.state(ctx)
    text, kb = browse.list_view(uid, st)
    assert "15 apuestas" in text and "Página 1/2" in text
    cbs = callbacks(kb)
    assert sum(c.startswith("lb:") for c in cbs) == browse.PAGE_SIZE
    assert "lp:1" in cbs

    q = press(ctx, uid, "lp:1")
    assert "Página 2/2" in q.text

    q = press(ctx, uid, "ls:f")                       # settled only
    assert "5 apuestas" in q.text and "+55,00 €" in q.text and "yield +110.0%" in q.text

    q = press(ctx, uid, "lmo:2026-10")                # settled + october = none
    assert "No hay apuestas" in q.text
    q = press(ctx, uid, "ls:p")
    assert "10 apuestas" in q.text and "oct 2026" in q.text

    q = press(ctx, uid, "lc")                         # clear filters
    assert "10 apuestas" in q.text

    bet = ids[0]
    q = press(ctx, uid, "lb:%d" % bet)
    assert "#%d" % bet in q.text and "Pepe" in q.text
    assert "lr:%d:w" % bet in callbacks(q.markup)

    q = press(ctx, uid, "lr:%d:w" % bet)              # mark won from the card
    assert db.get_bet(uid, bet)["status"] == "won" and "Ganada" in q.text
    assert "lr:%d:p" % bet in callbacks(q.markup)

    q = press(ctx, uid, "lbd:%d" % bet)
    q = press(ctx, uid, "lbD:%d" % bet)
    assert db.get_bet(uid, bet)["state"] == "discarded" and "Borrada" in q.text


def test_search_and_tipster_change(fresh_db, monkeypatch):
    uid = 10
    ids = seed(monkeypatch, uid, n_pending=3, n_won=2)
    ctx = SimpleNamespace(user_data={})
    st = browse.state(ctx, q="madrid1")
    text, kb = browse.list_view(uid, st)
    assert "1 apuesta" in text
    assert any("Madrid1" in b.text for row in kb.inline_keyboard for b in row)

    other = db.add_tipster(uid, "Otro")
    q = press(ctx, uid, "lbt:%d" % ids[0])
    assert "lbs:%d:%d" % (ids[0], other) in callbacks(q.markup)
    press(ctx, uid, "lbs:%d:%d" % (ids[0], other))
    assert db.get_bet(uid, ids[0])["tipster_id"] == other

    press(ctx, uid, "lc")                             # drop the search, then filter by tipster
    q = press(ctx, uid, "lti:%d" % other)
    assert "👤 Otro" in q.text and "1 apuesta" in q.text


def test_button_label_fits_telegram():
    b = {"id": 123, "status": "won", "selection": "x" * 80, "odds": 2.0, "stake": 10,
         "event": "A vs B", "placed_at": "2026-10-30 22:35"}
    assert len(browse.button_label(b)) <= 64
