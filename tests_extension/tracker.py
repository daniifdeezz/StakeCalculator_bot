"""The real tracker (its web API and its database) for the extension's tests,
with the AI replaced by a reader of the made-up bets of casas.js. No Telegram,
nothing leaves this machine. Prints one JSON line: its port and the bot's code."""
import json
import os
import re
import socket
import sys
import tempfile
from pathlib import Path

os.environ.update(DATA_DIR=tempfile.mkdtemp(prefix="bt_test_"), ALLOWED_USERS="42", BOT_TOKEN="1:test",
                  OPENROUTER_API_KEY="", PUBLIC_URL="https://example.up.railway.app")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bet_tracker"))

import uvicorn  # noqa: E402
from fastapi import FastAPI, Request  # noqa: E402

from app import db, extract, service, web  # noqa: E402

UID = 42
AI = {"skip": [], "never": [], "down": 0}      # bets it leaves out among others, always; calls that fail


def read(card):
    n = re.search(r"Local(\d+)", card)
    if not n:
        return None
    n = int(n.group(1))
    ref = re.search(r"[0-9A-Z]{8} / \d{9,}|\b[A-Z]/\d{6,}/\d+|(?:cup[oó]n|boleto|apuesta|PIN):?\s+([A-Z0-9]{8,})\b", card)
    status = "lost" if re.search(r"Perdid[ao]|No has ganado|No premiado", card) else "won" if re.search(r"Ganad[ao]|Has ganado|Premiado", card) else "pending"
    d = re.search(r"placed (\d{4}-\d\d-\d\d \d\d:\d\d)", card)
    return {"ticket_id": ref and (ref.group(1) or ref.group(0)), "placed_at": d and d.group(1), "sport": "Football",
            "competition": "LaLiga", "event": f"Local{n} vs Visitante{n}", "home": f"Local{n}", "away": f"Visitante{n}",
            "kickoff": d and d.group(1), "is_live": False, "market_raw": "Total", "market_type": "TOTAL",
            "selection": "Más de 2.5", "team_side": "over", "line": 2.5, "home_handicap": None, "odds": 1.8,
            "stake": 10.0, "currency": "EUR", "is_freebet": False, "status": status,
            "payout": {"won": 18.0, "lost": 0}.get(status), "is_parlay": False, "legs": [], "confidence": 0.95,
            "doubts": None, "n": n}


async def fake_ai(images=(), text="", note="", typed=False):
    if AI.get("rules"):                        # the real reader: its rules, and no AI behind them
        return await REAL(images=images, text=text, note=note, typed=typed)
    if AI["down"]:
        AI["down"] -= 1
        raise extract.ExtractError("caído")
    cards = re.split(extract.CARD_MARK, text)
    bets = [b for b in map(read, cards) if b]
    out = [b for b in bets if b["n"] not in AI["never"] and not (len(bets) > 1 and b["n"] in AI["skip"])]
    return [{k: v for k, v in b.items() if k != "n"} for b in out], 0


REAL = extract.extract
service.extract = fake_ai
db.init()
app = FastAPI()
app.include_router(web.router)


@app.post("/_test/reset")
async def reset(request: Request):
    db.wipe_all(UID)
    db.set_setting(UID, "read_state", "{}")
    db.set_setting(UID, "read_runs", "{}")
    AI.update({"skip": [], "never": [], "down": 0, "rules": 0}, **(await request.json()))
    return {}


@app.get("/_test/bets")
async def bets():
    keys = ("ticket_id", "event", "status", "state", "bookmaker", "placed_at", "sport", "competition")
    return [{k: b.get(k) for k in keys} for b in db.bets_where(UID, order="id")]


@app.get("/_test/full")
async def full():
    names = {t["id"]: t["name"] for t in db.tipsters(UID)}
    return [dict(b, tipster=names.get(b["tipster_id"])) for b in db.bets_where(UID, order="id")]


@app.get("/_test/picks")
async def picks_():
    names = {t["id"]: t["name"] for t in db.tipsters(UID)}
    return [dict(p, tipster=names.get(p["tipster_id"])) for p in db.recent_picks(UID)]


@app.post("/_test/stake")
async def stake(request: Request):
    from app import staking
    for words in await request.json():
        staking.update(UID, words)
    return {}


@app.post("/_test/trash")
async def trash(request: Request):
    refs = await request.json()
    service.discard_bets(UID, [b["id"] for b in db.bets_where(UID) if b["ticket_id"] in refs])
    return {}


@app.post("/_test/forget")
async def forget():
    db.set_setting(UID, "read_state", "{}")
    return {}


@app.get("/_test/state")
async def state():
    return json.loads(db.setting(UID, "read_state") or "{}")


if __name__ == "__main__":
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    print(json.dumps({"port": port, "code": f"http://127.0.0.1:{port}#{web.ext_code(UID).split('#', 1)[1]}"}), flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level="warning")).run(sockets=[s])
