"""A code per device and the widget's key."""
import time

from app import devices, web
from tests.test_web import UID, client  # noqa: F401

X = {"X-BT": "1"}


def ping(c, code):
    return c.post("/api/ext/ping", headers={"Authorization": "Bearer " + code.split("#", 1)[1]}).status_code


def new(c, name):
    return c.post("/api/access/device", json={"name": name}, headers=X).json()["code"]


def names(c):
    return [d["name"] for d in c.get("/api/access").json()["devices"]]


def test_one_revoked_the_others_stay(client):  # noqa: F811
    a, b = new(client, " Portátil  viejo "), new(client, "Sobremesa")
    assert ping(client, a) == ping(client, b) == 200
    ds = client.get("/api/access").json()["devices"]
    assert [d["name"] for d in ds] == ["Portátil viejo", "Sobremesa"] and all(d["seen"] for d in ds)
    assert client.post("/api/access/revoke", json={"id": ds[0]["id"]}, headers=X).json() == {"revoked": 1}
    assert ping(client, a) == 401 and ping(client, b) == 200 and names(client) == ["Sobremesa"]
    assert client.post("/api/access/revoke", json={}, headers=X).json() == {"revoked": 0}


def old_code(ago=0):
    return "x#" + web._sign("ext:%d:%d:%s" % (UID, time.time() - ago + web.EXT_TTL, "ab12cd34"))


def test_codes_from_before_work_and_show_up(client):  # noqa: F811
    old = old_code(5)
    assert names(client) == [] and ping(client, old) == 200 and names(client) == [devices.OLD]
    client.post("/api/access/revoke", json={"id": "ab12cd34"}, headers=X)
    assert ping(client, old) == 401 and names(client) == []


def test_revoke_all_reaches_the_unseen(client):  # noqa: F811
    a = new(client, "a")
    client.post("/api/access/revoke", json={"id": "all"}, headers=X)
    assert ping(client, a) == ping(client, old_code(5)) == 401
    assert ping(client, new(client, "b")) == 200


def test_a_code_is_no_session(client):  # noqa: F811
    code = new(client, "a").split("#", 1)[1]
    client.cookies.clear()
    assert client.get("/api/access").status_code == 401
    client.cookies.set(web.COOKIE, code)
    assert client.get("/api/access").status_code == 401


def test_widget_key(client):  # noqa: F811
    assert client.get("/api/widget").status_code == 200 and client.get("/api/access").json()["widget"] == ""
    first = client.post("/api/access/widget", json={}, headers=X).json()["widget"]
    assert first == client.get("/api/access").json()["widget"]
    path = first.replace("https://example.up.railway.app", "")
    assert client.get("/api/widget").status_code == client.get("/api/widget?k=ñ").status_code == 401
    assert client.get(path).status_code == 200
    client.post("/api/access/widget", json={}, headers=X)
    assert client.get(path).status_code == 401
