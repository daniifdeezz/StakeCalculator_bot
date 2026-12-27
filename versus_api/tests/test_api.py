import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import binbag, main
from app.client import CDN, Client, Unavailable
from app.search import matches
from app.store import Store

from .build import slice_

WORDS = ["Fútbol", "España", "La Liga", "Atlético de Madrid", "FC Barcelona", "Resultado del partido",
         "{0}||1|1|", "Empate||X|2|", "{1}||2|3|", "Total goles", "Más de|+|O|0|", "Menos de|-|U|1|", "2.5",
         "{1} tiros", "Pedri|+|O|0|"]
D = {w: i + 1 for i, w in enumerate(WORDS)}
EVENT = 500


def market(node, name, kind=10, line=0, shown=True):
    return {"node_id": node, "parent_node_id": EVENT, "market_type_id": kind, "dictionary_id": D[name],
            "is_active": True, "is_displayed": shown, "market_handicap": line}


def result(node, parent, name, odd, line=None):
    return {"node_id": node, "parent_node_id": parent, "dictionary_id": D[name],
            "handicap_dictionary_id": D[line] if line else 0, "odd_map_id": odd}


BASE = {
    "RepoContentSlice": [{"origin_timestamp": 1000}],
    "DictionaryEntry": [{"id": i, "value": w} for w, i in D.items()],
    "OddMap": [{"id": i, "dec": d} for i, d in ((1, 2100), (2, 3400), (3, 3250), (4, 1909), (5, 1000), (6, 2500))],
    "MarketType": [{"id": 10, "market_type": "MRES"}],
    "Structure": [
        {"node_id": 1, "parent_node_id": 0, "node_type_id": 1, "dictionary_id": D["Fútbol"]},
        {"node_id": 2, "parent_node_id": 1, "node_type_id": 2, "dictionary_id": D["España"]},
        {"node_id": 3, "parent_node_id": 2, "node_type_id": 3, "dictionary_id": D["La Liga"]}]}
FULL = {
    "Event": [{"node_id": EVENT, "parent_node_id": 3, "start_date": 1798398000,
               "participant_home_dictionary_id": D["Atlético de Madrid"],
               "participant_away_dictionary_id": D["FC Barcelona"], "is_displayed": True, "is_active": True}],
    "Market": [market(600, "Resultado del partido"), market(601, "Total goles", line=10),
               market(602, "Total goles", shown=False)],
    "Result": [result(700, 600, "{1}||2|3|", 3), result(701, 600, "{0}||1|1|", 1), result(702, 600, "Empate||X|2|", 2),
               result(703, 601, "Más de|+|O|0|", 4, "2.5"), result(704, 601, "Menos de|-|U|1|", 5, "2.5")]}
UPDATE = {"ResultSmall": [{"node_id": 701, "odd_map_id": 6}], "RepoContentSlice": [{"origin_timestamp": 2000}]}
LIVE = {"NodesInPlayDetail": [{"node_id": EVENT, "data": json.dumps(
    {"inPlay": True, "totalScores": {"home": "1", "away": "0"}})}]}
# Older than the update: its 701 is still at the first price
DETAIL = {"Market": [market(600, "Resultado del partido"), market(610, "{1} tiros")],
          "Result": [result(701, 600, "{0}||1|1|", 1), result(710, 610, "Pedri|+|O|0|", 2, "2.5")]}


class Site:
    """A stand-in for Versus' CDN."""

    def __init__(self):
        self.meta = {"repositoryId": 9, "baseIndex": 1, "fullIndex": 10, "fullPartitions": 1,
                     "upd2fullIndex": 11, "updateToFullPartitions": 1, "partialIndex": 12}
        self.files = {"9_8_es_1_0": BASE, "9_2_es_10_0": FULL, "9_3_es_11_0": UPDATE, "9_1_es_12_0": LIVE,
                      "event/full/9/10/500/es": DETAIL}
        self.asked, self.down = [], False

    def __call__(self, request):
        path = str(request.url)[len(CDN):]
        self.asked.append(path)
        if self.down:
            return httpx.Response(404)
        if path == "getmeta":
            return httpx.Response(200, json=self.meta)
        return httpx.Response(200, content=slice_(self.files[path[len("getslice/"):-len(".bin")]]))


class Clock:
    now = 5000.0

    def __call__(self):
        return self.now


@pytest.fixture
def site():
    return Site()


@pytest.fixture
def client(site):
    return Client(ttl=10, max_age=120, http=httpx.Client(transport=httpx.MockTransport(site)), clock=Clock())


@pytest.fixture
def api(client, monkeypatch):
    monkeypatch.setattr(main, "client", client)
    monkeypatch.setattr(main, "API_KEY", "clave")
    return TestClient(main.app, headers={"X-API-Key": "clave"})


def test_reads_every_column_type():
    t = binbag.load(slice_({"X": [{"node_id": 2**40, "is_active": i % 3 == 0, "value": f"ñ{i}", "market_handicap": -i}
                                  for i in range(20)]}))["X"]
    assert t["node_id"][0] == 2**40 and t["value"][19] == "ñ19" and t["market_handicap"][5] == -5
    assert t["is_active"] == [i % 3 == 0 for i in range(20)]


@pytest.mark.parametrize("raw", [b"", b"<html>no</html>", slice_(FULL)[:200]])
def test_unknown_format_is_an_error(raw):
    with pytest.raises(binbag.FormatError):
        binbag.load(raw)


def test_event_with_its_markets(api):
    r = api.get("/eventos/500", params={"completo": False}).json()
    e = r["evento"]
    assert e["nombre"] == "Atlético de Madrid - FC Barcelona" and e["competicion"] == "La Liga"
    assert e["en_directo"] and e["marcador"] == "1-0" and e["inicio"] == "2026-12-27T20:00:00+01:00"
    assert e["enlace"].endswith("/soccer/events/500")
    first, goals = r["mercados"]                                # 602 is hidden
    # in the site's order, with the update's price for the home side
    assert [(s["seleccion"], s["cuota"]) for s in first["selecciones"]] == [
        ("Atlético de Madrid", 2.5), ("Empate", 3.4), ("FC Barcelona", 3.25)]
    assert goals["linea"] == 2.5
    assert [(s["linea"], s["cuota"]) for s in goals["selecciones"]] == [("2.5", 1.909), ("2.5", None)]   # withdrawn


def test_full_event_adds_markets_without_undoing_updates(api):
    r = api.get("/eventos/500").json()
    assert r["completo"] is True
    m = {x["mercado"]: x for x in r["mercados"]}
    assert m["FC Barcelona tiros"]["selecciones"][0]["seleccion"] == "Pedri"
    assert m["Resultado del partido"]["selecciones"][0]["cuota"] == 2.5


def test_quick_search(api):
    def ask(**p):
        return [(c["seleccion"], c["cuota"]) for c in api.get("/cuotas", params=p).json()["cuotas"]]
    assert ask(q="barsa") == []
    assert ask(q="atletico barc", mercado="resultado", seleccion="empate") == [("Empate", 3.4)]
    assert ask(q="la liga", linea=2.5) == [("Más de", 1.909)]
    assert ask(q="atletico", cuota_min=3.3) == [("Empate", 3.4)]
    assert ask(q="barcelona", mercado="tiros", completo=True) == [("Pedri", 3.4)]
    assert ask(q="barcelona", directo=False) == []


def test_lists(api):
    assert api.get("/deportes").json()["deportes"] == [{"deporte": "Fútbol", "eventos": 1}]
    assert api.get("/competiciones", params={"deporte": "futbol"}).json()["competiciones"][0]["id"] == 3
    assert api.get("/eventos", params={"competicion": "3"}).json()["total"] == 1
    assert api.get("/eventos/1").status_code == 404


def test_needs_the_key(api, monkeypatch):
    assert api.get("/deportes", headers={"X-API-Key": "otra"}).status_code == 401
    monkeypatch.setattr(main, "API_KEY", "")
    assert api.get("/deportes", headers={"X-API-Key": ""}).status_code == 503
    assert api.get("/health").status_code == 200


def test_asks_versus_no_more_than_needed(client, site):
    client.refresh()
    client.refresh()
    assert site.asked.count("getmeta") == 1                     # within the ttl
    client.clock.now += 11
    client.refresh()
    assert site.asked.count("getmeta") == 2
    assert site.asked.count("getslice/9_2_es_10_0.bin") == 1    # the snapshot is not read again


def test_new_snapshot_replaces_the_old_one(client, site):
    client.refresh()
    site.meta.update(fullIndex=20, upd2fullIndex=10, partialIndex=20)
    site.files["9_2_es_20_0"] = {**FULL, "Event": [{**FULL["Event"][0], "node_id": 501}]}
    client.clock.now += 11
    assert [e["id"] for e in client.refresh().events()] == [501]


def test_never_serves_old_odds(client, site):
    client.refresh()
    site.down = True
    client.clock.now += 60
    client.refresh()                                            # a short failure is tolerated
    client.clock.now += 100
    with pytest.raises(Unavailable):
        client.refresh()
    with pytest.raises(Unavailable):                            # nor within the ttl
        client.refresh()
    site.down = False
    client.clock.now += 11
    client.refresh()


def test_search_words():
    assert matches("barc real", "FC Barcelona - Real Madrid")
    assert not matches("real", "Montreal")
    assert matches("mas de 2.5", "Más de", "2.5")


def test_changes_for_unknown_nodes_do_not_break():
    s = Store()
    s.apply({"ResultSmall": {"node_id": [1], "odd_map_id": [2]}, "MarketSmall": {"node_id": [3], "is_active": [True]},
             "EventSmall": {"node_id": [4], "is_displayed": [True]}})
    assert list(s.events()) == [] and s.event(4) is None
