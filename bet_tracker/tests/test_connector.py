"""Claude's connector (POST /mcp): it reads and puts right what was read wrong, only with its own key."""
import base64
import json
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import connector, db, devices, unit_table, web
from tests.test_flow import raw_bet
from tests.test_web import UID, client  # noqa: F401

X = {"X-BT": "1"}
M = connector.META


@pytest.fixture
def key(client):  # noqa: F811
    r = client.post("/api/access/claude", json={}, headers=X).json()
    assert r["url"] == "https://example.up.railway.app/mcp" and r["key"].startswith("bt_")
    return r["key"]


@pytest.fixture
def mcp(client, key):  # noqa: F811
    app = FastAPI()
    app.include_router(connector.router)
    c = TestClient(app, base_url="https://testserver")
    c.headers["Authorization"] = "Bearer " + key
    return c


def rpc(c, method, params=None, **kw):
    return c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, **kw)


def ask(c, tool, **args):
    r = rpc(c, "tools/call", {"name": tool, "arguments": args}).json()["result"]
    text = r["content"][0]["text"]
    return text if r["isError"] else json.loads(text)


def rows(t):
    return [dict(zip(t["columnas"], f)) for f in t["filas"]]


def save(tipster=None, channel=None, state="saved", **kw):
    b = raw_bet(**dict({"status": "won", "odds": 2.0, "stake": 10, "market_type": "TOTAL"}, **kw))
    book = b.pop("bookmaker", "Winamax ES")
    bid = db.insert_bet(UID, db.new_batch(UID, "test"), dict(b, bookmaker=book))
    db.update_bet(UID, bid, state=state, tipster_id=tipster, channel=channel)
    return bid


@pytest.fixture
def some(client):  # noqa: F811
    tip = db.add_tipster(UID, "BetAlert")
    tip = tip["id"] if isinstance(tip, dict) else tip
    save(tip, "Canal A", placed_at="2026-11-02 10:00")                                                       # +10
    save(tip, "Canal A", placed_at="2026-11-03 22:15", status="lost", stake=20, odds=3.4, is_live=True)      # -20
    save(tip, "Canal B", placed_at="2026-12-05 12:00", bookmaker="Paf", sport="Basketball", stake=30, odds=1.5, event="Lakers vs Celtics")   # +15
    save(None, None, placed_at="2026-12-06 12:00", status="pending", stake=5, bookmaker="Paf")
    save(None, None, state="draft")
    save(None, None, state="discarded")
    return tip


# ── who gets in ──────────────────────────────────────────────────────────

def test_only_with_its_own_key(mcp, client, key):  # noqa: F811
    assert rpc(mcp, "ping").status_code == 200
    ext = client.post("/api/access/device", json={"name": "a"}, headers=X).json()["code"].split("#", 1)[1]
    as_key = "bt_" + base64.urlsafe_b64encode(ext.encode()).decode().rstrip("=")
    old = web._sign("claude:%d:%d:%s" % (UID, time.time() - 5, "ab12cd34"))
    unknown = web._sign("claude:%d:%d:%s" % (UID, time.time() + 1e6, "ab12cd34"))
    b64 = lambda t: "bt_" + base64.urlsafe_b64encode(t.encode()).decode().rstrip("=")
    for bad in ("", "Bearer", "Bearer " + ext, "Bearer " + as_key, "Bearer " + b64(old), "Bearer " + b64(unknown), "Bearer bt_ñ".encode("latin-1"),
                "Bearer " + key[:-2], "Basic " + key):
        r = rpc(mcp, "tools/list", headers={"Authorization": bad})
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer"), bad
    # and it opens nothing else
    token = base64.urlsafe_b64decode(key[3:] + "==").decode()
    for t in (key, token):
        assert client.post("/api/ext/ping", headers={"Authorization": "Bearer " + t}).status_code == 401
        client.cookies.set(web.COOKIE, t)
        assert client.get("/api/me").status_code == 401


def test_revoked_alone(mcp, client):  # noqa: F811
    code = client.post("/api/access/device", json={"name": "a"}, headers=X).json()["code"].split("#", 1)[1]
    a = client.get("/api/access").json()
    assert len(a["claude"]) == len(a["devices"]) == 1 and a["claude"][0]["seen"] == 0
    client.post("/api/access/revoke", json={"id": "all"}, headers=X)                     # the extension's
    assert rpc(mcp, "ping").status_code == 200
    a = client.get("/api/access").json()
    assert a["devices"] == [] and a["claude"][0]["seen"]
    assert client.post("/api/access/revoke", json={"id": a["claude"][0]["id"], "claude": True}, headers=X).json() == {"revoked": 1}
    assert rpc(mcp, "ping").status_code == 401 and client.get("/api/access").json()["claude"] == []
    assert client.post("/api/ext/ping", headers={"Authorization": "Bearer " + code}).status_code == 401


def test_asking_writes_nothing(mcp, some):
    def dump():
        with db.conn() as c:
            return "\n".join(x for x in c.iterdump() if devices.CLAUDE not in x)
    before = dump()
    for t in connector.TOOLS:
        assert isinstance(ask(mcp, t), dict)
    assert dump() == before
    for t in connector.tools():
        assert t["annotations"]["readOnlyHint"] == (t["name"] in connector.TOOLS) != t["annotations"]["destructiveHint"]


# ── the protocol ─────────────────────────────────────────────────────────

def test_with_initialize(mcp):
    r = rpc(mcp, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}).json()["result"]
    assert r["protocolVersion"] == "2025-06-18" and r["capabilities"] == {"tools": {}} and "solo si te lo pide" in r["instructions"]
    assert rpc(mcp, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-11-25"
    n = mcp.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (n.status_code, n.content) == (202, b"")
    r = rpc(mcp, "tools/list", headers={"MCP-Protocol-Version": "2025-06-18"}).json()["result"]
    assert list(r) == ["tools"] and [t["name"] for t in r["tools"]] == ["resumen", "estadisticas", "apuestas", "por_guardar", "sin_pareja", "dinero_en_casas", "corregir", "quitar_repetida", "guardar", "descartar", "enlazar", "deshacer"]
    assert mcp.get("/mcp").status_code == mcp.delete("/mcp").status_code == 405
    two = mcp.post("/mcp", json=[{"jsonrpc": "2.0", "id": 1, "method": "ping"}, {"jsonrpc": "2.0", "method": "x"}]).json()
    assert two == [{"jsonrpc": "2.0", "id": 1, "result": {}}]


def test_without_it(mcp):
    meta = {"_meta": {M + "protocolVersion": "2026-07-28", M + "clientCapabilities": {}}}
    h = {"MCP-Protocol-Version": "2026-07-28"}
    r = rpc(mcp, "server/discover", meta, headers=h).json()["result"]
    assert r["resultType"] == "complete" and "2026-07-28" in r["supportedVersions"] and r["ttlMs"] and r["cacheScope"] == "private"
    assert rpc(mcp, "tools/list", meta, headers=h).json()["result"]["ttlMs"]
    r = rpc(mcp, "tools/call", dict(meta, name="resumen"), headers=h).json()["result"]
    assert r["resultType"] == "complete" and not r["isError"] and r["_meta"][M + "serverInfo"]["name"] == "bettracker"
    for params, head, status, code in [(meta, {"MCP-Protocol-Version": "2025-06-18"}, 400, -32020), ({}, h, 400, -32602),
                                       ({"_meta": {M + "protocolVersion": "2030-01-01"}}, {}, 400, -32022)]:
        r = rpc(mcp, "tools/list", params, headers=head)
        assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    r = rpc(mcp, "resources/list", meta, headers=h)
    assert (r.status_code, r.json()["error"]["code"]) == (404, -32601)


def test_nonsense(mcp):
    assert mcp.post("/mcp", content=b"{").status_code == 400
    assert mcp.post("/mcp", content=b"x" * 70000).status_code == 413
    for m in (3, {}, {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []}, []):
        assert mcp.post("/mcp", json=m).json()["error"]["code"] == -32600, m
    assert rpc(mcp, "tools/call", {"name": "borrar"}).json()["error"]["code"] == -32602
    assert rpc(mcp, "tools/call", {"name": ["x"]}).json()["error"]["code"] == -32602


# ── what it says ─────────────────────────────────────────────────────────

def test_summary(mcp, some):
    r = ask(mcp, "resumen")
    t = r["todo"]
    assert (t["apuestas"], t["ganadas"], t["perdidas"], t["apostado"], t["beneficio"], t["yield"]) == (3, 2, 1, 60, 5, 8.33)
    assert (t["pendientes"], t["en_juego"]) == (1, 5)
    assert r["apuestas_por"]["casa"] == {"PAF": 2, "Winamax": 2}
    assert r["apuestas_por"]["canal"] == {"Canal A": 2, "Canal B": 1, "Sin canal": 1}
    assert "1 leídas" in r["aviso_por_guardar"] and (r["primera"], r["ultima"]) == ("2026-11-02 10:00", "2026-12-06 12:00")


def test_the_same_numbers_as_the_web(mcp, client, some):  # noqa: F811
    db.create_group(UID, "Real Madrid -1 AH", SimpleNamespace(axis="home", side="home", line=-1, odds=1.9, stake=30, exact=True),
                    [save(some, "Canal B", bookmaker="Paf", stake=10), save(some, "Canal B", status="lost", stake=20)])
    web_says, ours = client.get("/api/stats").json(), ask(mcp, "estadisticas", agrupar=["casa"])
    assert ours["total"]["beneficio"] == web_says["total"]["profit"] == ask(mcp, "resumen")["todo"]["beneficio"]
    assert {g["casa"]: g["beneficio"] for g in rows(ours["grupos"])} == {"Winamax": -30, "PAF": 25}      # each casa its share
    assert ask(mcp, "estadisticas")["total"]["apuestas"] == web_says["total"]["n"] == 4                    # and the two lines, one bet
    by = {g["canal"]: g for g in rows(ask(mcp, "estadisticas", agrupar=["canal"])["grupos"])}
    assert {c["name"]: c["profit"] for c in web_says["channels"]} == {k: v["beneficio"] for k, v in by.items()}


def test_groups(mcp, some):
    g = rows(ask(mcp, "estadisticas", agrupar=["canal"])["grupos"])
    assert [(x["canal"], x["apuestas"], x["beneficio"], x["yield"]) for x in g] == [
        ("Canal B", 1, 15, 50), ("Sin canal", 0, 0, 0), ("Canal A", 2, -10, -33.33)]
    assert {x["margen_yield"] for x in g} == {None}                                                       # so few say nothing
    g = rows(ask(mcp, "estadisticas", agrupar=["mes", "momento"])["grupos"])
    assert [(x["mes"], x["momento"]) for x in g] == [("2026-11", "antes del partido"), ("2026-11", "directo"), ("2026-12", "antes del partido")]
    r = ask(mcp, "estadisticas", agrupar=["canal"], minimo=2)
    assert [x["canal"] for x in rows(r["grupos"])] == ["Canal A"] and r["con_menos_del_minimo"] == {"grupos": 2, "apuestas": 1, "beneficio": 15}
    for d in connector.GROUPS:
        assert rows(ask(mcp, "estadisticas", agrupar=[d])["grupos"]), d
    assert [x["cuota"] for x in rows(ask(mcp, "estadisticas", agrupar=["cuota"])["grupos"])] == ["1.50–1.79", "2.00–2.29", "3.00–4.99"]
    assert (connector._odds_range(1.2), connector._odds_range(9), connector._odds_range(None)) == ("1.00–1.49", "5.00 o más", "Sin cuota")


def test_the_margin():
    even = [{"beneficio": p, "importe": 10, "cuota": 2, "clv": None, "ev": None} for p in [10, -10] * 50]
    assert connector.numbers(even)["margen_yield"] == pytest.approx(19.7, abs=0.1)                       # 1.96 · 1 / √100
    assert connector.numbers(even[:9])["margen_yield"] is None and connector.numbers(even[::2])["margen_yield"] is None   # few; all won


def test_list_and_filters(mcp, some):
    r = ask(mcp, "apuestas")
    assert r["hay"] == 4 and [x["estado"] for x in rows(r["apuestas"])] == ["pendiente", "ganada", "perdida", "ganada"]
    first = rows(r["apuestas"])[1]
    assert (first["casa"], first["canal"], first["tipster"], first["partido"], first["beneficio"]) == ("PAF", "Canal B", "BetAlert", "Lakers vs Celtics", 15)
    n = lambda **a: ask(mcp, "apuestas", **a)["hay"]
    assert (n(casa="winamax"), n(canal="canal"), n(canal="ninguno"), n(tipster="betalert", desde="2026-12-01")) == (2, 3, 1, 1)
    assert (n(desde="2026-11-03", hasta="2026-11-03"), n(directo=True), n(texto="lákers"), n(cuota_min=2, cuota_max=3)) == (1, 1, 1, 2)
    assert (n(estado="pendiente"), n(deporte="basketball"), n(mercado="TOTAL"), n(canal="Canal A", desde="2026-12-01")) == (1, 1, 4, 0)
    r = ask(mcp, "apuestas", orden="beneficio", cuantas=1)
    assert rows(r["apuestas"])[0]["beneficio"] == 15 and "1" in r["siguen"]
    assert [x["beneficio"] for x in rows(ask(mcp, "apuestas", orden="beneficio", al_reves=True)["apuestas"])] == [-20, 10, 15, None]
    assert ask(mcp, "apuestas", desde_la=3)["apuestas"]["filas"][0][1] == "2026-11-02 10:00"


@pytest.mark.parametrize("tool, args, says", [
    ("apuestas", {"casa": "Codere"}, "Hay: PAF, Winamax"),
    ("apuestas", {"desde": "2 de mayo"}, "AAAA-MM-DD"),
    ("apuestas", {"bookie": "Paf"}, "No existe «bookie»"),
    ("apuestas", {"cuota_min": "2"}, "no es del tipo"),
    ("apuestas", {"cuantas": True}, "no es del tipo"),
    ("apuestas", {"estado": "won"}, "puede ser"),
    ("estadisticas", {"agrupar": ["color"]}, "hasta 3 de"),
])
def test_what_it_cannot_answer_it_says(mcp, some, tool, args, says):
    r = ask(mcp, tool, **args)
    assert isinstance(r, str) and says in r


def test_empty_and_broken(mcp, monkeypatch):
    for t in connector.TOOLS:
        assert isinstance(ask(mcp, t), dict)
    monkeypatch.setattr(connector.stats, "units", lambda uid: 1 / 0)
    assert "ha fallado" in ask(mcp, "resumen")


def test_oddshub_counts_with_its_unit(mcp, some, monkeypatch):
    tip = next((t["id"] for t in db.tipsters(UID) if t["name"].lower() == db.OUTSIDE), None) or db.add_tipster(UID, "OddsHub")
    bid = save(tip if isinstance(tip, int) else tip["id"], state=db.OUTSIDE)
    db.update_bet(UID, bid, oh=json.dumps({"status": "won", "profit": 2, "stake": 1, "odds": 3, "ev": 4.5, "date": "2026-12-07 10:00"}))
    assert "Las 1 apuestas de OddsHub no cuentan" in ask(mcp, "resumen")["aviso_oddshub"]
    monkeypatch.setattr(unit_table, "load", lambda uid: [("2026-01-01", 10.0)])
    r = ask(mcp, "estadisticas", tipster="oddshub")["total"]
    assert (r["beneficio"], r["apostado"], r["ev_medio"]) == (20, 10, 4.5)


def test_repeated_of_oddshub_is_compared_in_euros(mcp, some, monkeypatch):
    tip = db.add_tipster(UID, "OddsHub")
    kw = dict(event="CSU Cluj-Napoca vs Elizur Ramla", home="CSU Cluj-Napoca", away="Elizur Ramla", market_type="ASIAN_HANDICAP", odds=1.9, bookmaker="Luckia", placed_at="2026-12-01 15:21")
    good = save(tip if isinstance(tip, int) else tip["id"], state=db.OUTSIDE, **dict(kw, selection="Elizur Ramla -35.5", team_side="away", line=-35.5, stake=1.2))
    db.update_bet(UID, good, oh=json.dumps({"status": "won", "profit": 1.08, "stake": 1.2, "odds": 1.9, "date": "2026-12-01 15:21"}))
    twin = save(some, None, selection="Elizur Ramla (-35.5)", team_side="home", line=35.5, home_handicap=35.5, **dict(kw, stake=12))
    less = save(some, None, selection="Elizur Ramla (-35.5)", team_side="away", line=-35.5, **dict(kw, stake=9))
    wait = save(None, None, state="draft", selection="Elizur Ramla -35.5", team_side="away", line=-35.5, **dict(kw, stake=12.05))
    monkeypatch.setattr(unit_table, "load", lambda uid: [])
    assert "cambia el importe (12,00 € y ?)" in ask(mcp, "quitar_repetida", repetida=twin, buena=good)
    monkeypatch.setattr(unit_table, "load", lambda uid: [("2026-01-01", 10.0), ("2026-12-15", 14.0)])
    assert "cambia el importe (9,00 € y 12,00 €)." in ask(mcp, "quitar_repetida", repetida=less, buena=good)
    assert "#%d OddsHub" % good in next(r for r in rows(ask(mcp, "por_guardar")["por_guardar"]) if r["id"] == wait)["parecida_a"]
    assert ask(mcp, "quitar_repetida", repetida=twin, buena=good)["quitada"] == twin
    assert db.get_bet(UID, good)["state"] == db.OUTSIDE and "es de OddsHub" in ask(mcp, "quitar_repetida", repetida=good, buena=less)


# ── putting right ────────────────────────────────────────────────────────

def test_fix_and_undo(mcp, client, some):  # noqa: F811
    a = save(some, "Canal A", sport="Futsal", event="Juventus vs Sassuolo", selection="Más de 2.5", team_side="over", line=2.5)
    b = save(some, None, market_type="OTHER", selection="Atalanta -0.5", odds=None)
    was = db.get_bet(UID, a), db.get_bet(UID, b)
    r = ask(mcp, "corregir", cambios=[
        {"id": a, "deporte": "Football", "apuesta": "Menos de 3.5", "partido": "Juventus Turín vs Sassuolo", "competicion": "Serie A"},
        {"id": b, "mercado": "ASIAN_HANDICAP", "canal": "canal b", "fecha": "2026-12-01 10:00", "directo": True, "cuota": 1.9}])
    assert r["corregidas"][0]["deporte"] == {"antes": "Futsal", "ahora": "Football"} and r["cambio"]
    x, y = db.get_bet(UID, a), db.get_bet(UID, b)
    assert (x["sport"], x["team_side"], x["line"], x["home"], x["competition"]) == ("Football", "under", 3.5, "Juventus Turín", "Serie A")
    assert (y["market_type"], y["channel"], y["placed_at"], y["is_live"], y["odds"]) == ("ASIAN_HANDICAP", "Canal B", "2026-12-01 10:00", 1, 1.9)
    assert all((n[k] == o[k]) for n, o in zip((x, y), was) for k in ("stake", "status", "payout", "state", "tipster_id"))
    last = client.get("/api/undo").json()["actions"][0]
    assert last["source"] == "claude" and "corregidas 2 apuestas" in last["summary"]                       # and the web can undo it
    assert ask(mcp, "corregir", cambios=[{"id": a, "deporte": "Football"}]) == {"corregidas": [], "ya_estaban_asi": [a]}
    assert ask(mcp, "deshacer")["deshecho"] == r["cambio"]
    assert (db.get_bet(UID, a), db.get_bet(UID, b)) == was
    assert "No hay ningún cambio" in ask(mcp, "deshacer")


@pytest.mark.parametrize("bad, says", [
    ({"importe": 5}, "No existe «importe»"), ({"estado": "ganada"}, "No existe «estado»"), ({"cuota": 3.0}, "ya tiene cuota"),
    ({"deporte": "Fútbol"}, "puede ser"), ({"tipster": "Nadie"}, "Hay: BetAlert"), ({"canal": "Otro"}, "Hay: Canal A"),
    ({"fecha": "ayer"}, "AAAA-MM-DD"), ({"fecha": "2099-01-01 10:00"}, "no ha llegado"), ({"partido": "Lakers"}, "Local vs Visitante"),
    ({"apuesta": ""}, "falta apuesta"), ({"id": 9999}, "No hay ninguna apuesta"), ({"id": "1"}, "no es del tipo"),
])
def test_all_or_nothing(mcp, some, bad, says):
    ids = [b["id"] for b in db.bets_where(UID, "state='saved'")]
    before = db.bets_where(UID)
    r = ask(mcp, "corregir", cambios=[{"id": ids[0], "deporte": "Tennis"}, dict({"id": ids[1]}, **bad)])
    assert isinstance(r, str) and says in r and db.bets_where(UID) == before


def test_half_done_goes_back(mcp, some, monkeypatch):
    ids, before = [b["id"] for b in db.bets_where(UID, "state='saved'")], db.bets_where(UID)
    real = connector._write
    monkeypatch.setattr(connector, "_write", lambda uid, b, new: real(uid, b, new) if b["id"] == ids[0] else 1 / 0)
    r = ask(mcp, "corregir", cambios=[{"id": i, "deporte": "Tennis"} for i in ids[:2]])
    assert "sigue como estaba" in r and db.bets_where(UID) == before


def test_lines_joined_in_one(mcp, some):
    ids = [save(some, "Canal B", stake=10), save(some, "Canal B", stake=20)]
    db.create_group(UID, "Real Madrid -1 AH", SimpleNamespace(axis="home", side="home", line=-1, odds=1.9, stake=30, exact=True), ids)
    ask(mcp, "corregir", cambios=[{"id": ids[0], "deporte": "Handball"}])
    assert {db.get_bet(UID, i)["sport"] for i in ids} == {"Handball"}
    assert "unidas" in ask(mcp, "corregir", cambios=[{"id": ids[1], "apuesta": "x"}])


def test_a_repeated_one(mcp, some):
    kw = dict(event="Keflavik Women vs Tindastoll Women", home="Keflavik Women", away="Tindastoll Women", selection="Keflavik Women -1.5",
              market_type="ASIAN_HANDICAP", team_side="home", line=-1.5, home_handicap=None, odds=1.75, status="lost", bookmaker="Betfair")
    good = save(some, None, placed_at="2026-12-16 19:56", ticket_id="O/14203801/0000045", **kw)
    twin = save(some, None, placed_at="2026-12-16 20:16", ticket_id="O/14203801/0000046", competition="Icelandic League Women", **kw)
    for other in (dict(stake=11), dict(odds=1.9), dict(status="won"), dict(bookmaker="Paf"), dict(placed_at="2026-12-20 10:00")):
        o = save(some, None, **dict(dict(kw, placed_at="2026-12-16 20:00"), **other))
        assert "no son la misma" in ask(mcp, "quitar_repetida", repetida=o, buena=good), other
    assert "Hacen falta" in ask(mcp, "quitar_repetida", repetida=twin)
    r = ask(mcp, "quitar_repetida", repetida=twin, buena=good)
    assert db.get_bet(UID, twin)["state"] == "discarded" and db.get_bet(UID, good)["state"] == "saved"
    ask(mcp, "deshacer", cambio=r["cambio"])
    assert db.get_bet(UID, twin)["state"] == "saved"


def test_it_only_undoes_its_own(mcp, client, some):  # noqa: F811
    bid = db.bets_where(UID, "state='saved'")[0]["id"]
    client.patch("/api/bets/%d" % bid, json={"stake": 12}, headers=X)
    theirs = client.get("/api/undo").json()["actions"][0]["id"]
    assert "hecho desde aquí" in ask(mcp, "deshacer", cambio=theirs) and db.get_bet(UID, bid)["stake"] == 12


def test_what_an_other_is_about(mcp, some):
    for sel, kind in (("Bookings Totals Away: under 1.5", "tarjetas"), ("Corners Totals: over 9.5", "córners"), ("Raphinha realiza 2 o más remates", "remates"),
                      ("ML HT: Empate", "parte del partido"), ("Harder 1+ remates + Yassine 3+ remates", "combinada"), ("Port FC quinto gol", "un gol concreto"),
                      ("Algo raro", None)):
        assert connector._market({"market_type": "OTHER"}, sel) == ("OTHER · " + kind if kind else "OTHER"), sel
        save(some, None, market_type="OTHER", selection=sel)
    assert ask(mcp, "apuestas", mercado="OTHER · tarjetas")["hay"] == 1 and ask(mcp, "apuestas", mercado="tarjetas")["hay"] == 1
    assert ask(mcp, "apuestas", mercado="OTHER")["hay"] == 7


# ── «Por guardar» ────────────────────────────────────────────────────────

def test_the_ones_waiting(mcp, client, some):  # noqa: F811
    kw = dict(event="Osasuna vs Betis", home="Osasuna", away="Betis", selection="Más de 2.5", team_side="over", line=2.5, stake=17, placed_at="2026-12-10 12:00")
    there, again, new = save(some, "Canal A", **kw), save(state="draft", **kw), save(state="draft", **dict(kw, event="Elche vs Eibar", home="Elche", away="Eibar", stake=9))
    r = ask(mcp, "por_guardar")
    got = {x["id"]: x for x in rows(r["por_guardar"])}
    assert r["hay"] == 3 and "#%d BetAlert" % there in got[again]["parecida_a"] and got[new]["parecida_a"] is None and got[new]["encaja"] is None
    assert ask(mcp, "por_guardar", cuantas=1)["siguen"].startswith("Pide `desde_la`: 1")
    before = db.bets_where(UID)
    for bad in (dict(apuestas=[{"id": new, "tipster": "Nadie"}]), dict(apuestas=[{"id": new, "tipster": "BetAlert"}, {"id": there, "tipster": "BetAlert"}]),
                dict(apuestas=[{"id": new}]), dict(apuestas=[]), dict(apuestas=[{"id": new, "tipster": "BetAlert"}] * 2)):
        assert isinstance(ask(mcp, "guardar", **bad), str), bad
    assert "No están" in ask(mcp, "descartar", ids=[again, there]) and isinstance(ask(mcp, "descartar", ids=["1"]), str)
    assert db.bets_where(UID) == before
    k = ask(mcp, "guardar", apuestas=[{"id": new, "tipster": "betalert"}])
    d = ask(mcp, "descartar", ids=[again])
    assert k["guardadas"] == [new] and (db.get_bet(UID, new)["state"], db.get_bet(UID, new)["tipster_id"]) == ("saved", some)
    assert db.get_bet(UID, again)["state"] == "discarded"
    for c in (d, k):
        ask(mcp, "deshacer", cambio=c["cambio"])
    assert db.get_bet(UID, again)["state"] == db.get_bet(UID, new)["state"] == "draft"


@pytest.mark.parametrize("side", ["home", "other", None])
def test_a_handicap_read_with_the_other_side(mcp, some, side):
    kw = dict(home="CSU Cluj-Napoca", away="Elizur Ramla", market_type="ASIAN_HANDICAP", odds=1.9, bookmaker="Luckia", placed_at="2026-12-01 15:21")
    good = save(some, None, event="CSU Cluj-Napoca vs Elizur Ramla", selection="Elizur Ramla -35.5", team_side="away", line=-35.5, home_handicap=None, **kw)
    twin = save(some, None, event="F/CSU Cluj-Napoca vs Elizur Ramla", selection="Elizur Ramla +35.5", team_side=side, line=35.5, home_handicap=None, **kw)
    ask(mcp, "corregir", cambios=[{"id": twin, "apuesta": "Elizur Ramla -35.5", "partido": "CSU Cluj-Napoca vs Elizur Ramla"}])
    assert (db.get_bet(UID, twin)["line"], db.get_bet(UID, twin)["team_side"]) == (-35.5, "away")
    assert ask(mcp, "quitar_repetida", repetida=twin, buena=good)["quitada"] == twin


def test_repeated_says_what_differs_and_goes_by_what_is_seen(mcp, some):
    kw = dict(event="Cluj vs Ramla", home="Cluj", away="Ramla", market_type="ASIAN_HANDICAP", odds=1.9, bookmaker="Luckia", placed_at="2026-12-01 15:21")
    good = save(some, None, selection="Ramla -35.5", team_side="home", line=35.5, home_handicap=35.5, **kw)        # kept with another side and sign
    twin = save(some, None, selection="Ramla (\u221235,5)", team_side="away", line=-35.5, home_handicap=None, **kw)
    other = save(some, None, selection="Ramla +35.5", team_side="away", line=35.5, home_handicap=None, **dict(kw, odds=2.5, bookmaker="Paf"))
    said = ask(mcp, "quitar_repetida", repetida=other, buena=good)
    assert "cambia la casa, la cuota, el lado (away y home)" in said
    assert ask(mcp, "quitar_repetida", repetida=twin, buena=good)["quitada"] == twin


def test_a_handicap_read_with_the_wrong_sign(mcp, some):
    kw = dict(event="Cluj vs Ramla", home="Cluj", away="Ramla", market_type="ASIAN_HANDICAP", team_side="away", odds=1.9, bookmaker="Luckia", placed_at="2026-12-01 15:21")
    good = save(some, None, selection="Ramla -35.5", line=-35.5, home_handicap=None, **kw)
    twin = save(some, None, selection="Ramla +35.5", line=35.5, home_handicap=-35.5, **kw)
    assert "no son la misma" in ask(mcp, "quitar_repetida", repetida=twin, buena=good)
    ask(mcp, "corregir", cambios=[{"id": twin, "apuesta": "Ramla -35.5"}])
    assert db.get_bet(UID, twin)["line"] == -35.5
    assert ask(mcp, "quitar_repetida", repetida=twin, buena=good)["quitada"] == twin


def test_unpaired(mcp):
    tid = db.add_tipster(UID, "BetAlert")
    tid = tid["id"] if isinstance(tid, dict) else tid
    one = db.add_pick(UID, tipster_id=tid, posted_at="2026-12-01 10:00", home="Lakers", away="Celtics", market="Over", text="Lakers  vs\nCeltics")
    two = db.add_pick(UID, tipster_id=tid, posted_at="2026-12-02 10:00", home="Uno", away="Dos", market="Over")
    has, lone, oh = save(event="Uno vs Dos"), save(event="Lakers vs Celtics"), save(state=db.OUTSIDE, event="De OddsHub")
    db.update_bet(UID, has, pick_id=two)
    r = ask(mcp, "sin_pareja")
    assert r["hay"] == 1 and rows(r["sin_pareja"])[0]["id"] == one and rows(r["sin_pareja"])[0]["mensaje"] == "Lakers vs Celtics"
    r = ask(mcp, "sin_pareja", que="apuestas")
    assert [x["id"] for x in rows(r["sin_pareja"])] == [lone]
    assert ask(mcp, "sin_pareja", desde="2026-12-02")["hay"] == 0
    assert "AAAA-MM-DD" in ask(mcp, "sin_pareja", desde="ayer")


def test_link(mcp):
    ids = [t["id"] if isinstance(t, dict) else t for t in (db.add_tipster(UID, "BetAlert"), db.add_tipster(UID, "Otro"))]
    pk = db.add_pick(UID, tipster_id=ids[0], posted_at="2026-12-01 10:00", home="hefe", market="hefe", channel="Canal A", text="hefe")
    a, b, other = save(ids[0], event="Hefei vs Jiaozuo"), save(ids[0], event="Hefei vs Jiaozuo"), save(ids[1])
    wait = save(state="draft")
    for bad in ([], [{"apuesta": a}], [{"apuesta": a, "pick": 999}], [{"apuesta": a, "pick": pk}, {"apuesta": other, "pick": pk}],
                [{"apuesta": wait, "pick": pk}], [{"apuesta": a, "pick": pk}, {"apuesta": a, "pick": pk}]):
        assert isinstance(ask(mcp, "enlazar", parejas=bad), str), bad
    assert db.get_bet(UID, a)["pick_id"] is None                # all or none
    r = ask(mcp, "enlazar", parejas=[{"apuesta": a, "pick": pk}, {"apuesta": b, "pick": pk}])
    assert [x["apuesta"] for x in r["enlazadas"]] == [a, b]
    for i in (a, b):
        got = db.get_bet(UID, i)
        assert (got["pick_id"], got["channel"], got["tipster_id"], got["status"], got["stake"]) == (pk, "Canal A", ids[0], "won", 10)
    assert ask(mcp, "sin_pareja")["hay"] == 0
    ask(mcp, "deshacer", cambio=r["cambio"])
    assert db.get_bet(UID, a)["pick_id"] is None and db.get_bet(UID, a)["channel"] is None and ask(mcp, "sin_pareja")["hay"] == 1
