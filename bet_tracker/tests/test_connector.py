"""Claude's connector (POST /mcp): it only reads, and only with its own key."""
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


def test_it_writes_nothing(mcp, some):
    def dump():
        with db.conn() as c:
            return "\n".join(x for x in c.iterdump() if devices.CLAUDE not in x)
    before = dump()
    for t in connector.TOOLS:
        assert isinstance(ask(mcp, t), dict)
    assert dump() == before
    assert all(t["annotations"]["readOnlyHint"] for t in connector.tools())


# ── the protocol ─────────────────────────────────────────────────────────

def test_with_initialize(mcp):
    r = rpc(mcp, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}).json()["result"]
    assert r["protocolVersion"] == "2025-06-18" and r["capabilities"] == {"tools": {}} and "Solo lectura" in r["instructions"]
    assert rpc(mcp, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"] == "2025-11-25"
    n = mcp.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert (n.status_code, n.content) == (202, b"")
    r = rpc(mcp, "tools/list", headers={"MCP-Protocol-Version": "2025-06-18"}).json()["result"]
    assert list(r) == ["tools"] and [t["name"] for t in r["tools"]] == ["resumen", "estadisticas", "apuestas", "dinero_en_casas"]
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
