"""The codes of the extension, one per device, and the keys of Claude's connector,
each revocable by itself, and the key of the phone's widget. Nothing here is a secret: a code is signed in
web.py and only its id is kept."""
import json
import secrets
import time

from . import db

DEVICES = "ext_devices"        # {since, list: [{id, name, made, seen, off}]}
CLAUDE = "claude_keys"         # the same, for the connector
WIDGET = "widget_key"          # the id its key is made from; without it, open as before
SEEN_EVERY = 300               # the extension asks every 30 s: noted every 5 min
OLD = "Código anterior"


def _load(uid, where=DEVICES):
    try:
        d = json.loads(db.setting(uid, where) or "null")
    except ValueError:
        d = None
    return d if isinstance(d, dict) else {"since": 0, "list": []}


def _save(uid, d, where=DEVICES):
    db.set_setting(uid, where, json.dumps(d, ensure_ascii=False))


def add(uid, name="", where=DEVICES):
    """A new device -> its id, which goes in its code."""
    d, now = _load(uid, where), int(time.time())
    x = {"id": secrets.token_hex(4), "name": " ".join(str(name or "").split())[:40] or "Sin nombre", "made": now, "seen": 0, "off": False}
    d["list"].append(x)
    _save(uid, d, where)
    return x["id"]


def allowed(uid, id, made, where=DEVICES):
    """Whether the device's code still counts (its signature is already checked).
    One made before there were devices appears in the list when it is used."""
    d, now = _load(uid, where), int(time.time())
    x = next((x for x in d["list"] if x["id"] == id), None)
    if x is None:
        if where != DEVICES or made <= d["since"]:
            return False
        x = {"id": id, "name": OLD, "made": int(made), "seen": 0, "off": False}
        d["list"].append(x)
    if x["off"]:
        return False
    if now - x["seen"] >= SEEN_EVERY:
        x["seen"] = now
        _save(uid, d, where)
    return True


def active(uid, where=DEVICES):
    return [{k: x[k] for k in ("id", "name", "made", "seen")} for x in _load(uid, where)["list"] if not x["off"]]


def revoke(uid, id, where=DEVICES):
    """One, or "all": also the ones from before that haven't been used since."""
    d, n = _load(uid, where), 0
    for x in d["list"]:
        if not x["off"] and id in (x["id"], "all"):
            x["off"] = True
            n += 1
    if id == "all":
        d["since"] = int(time.time())
    _save(uid, d, where)
    return n


def widget_id(uid):
    return db.setting(uid, WIDGET) or ""


def new_widget(uid):
    db.set_setting(uid, WIDGET, secrets.token_hex(8))
