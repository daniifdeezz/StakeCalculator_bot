"""Private API with the odds of versus.es."""

import logging
import os
import secrets
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware

from .client import Client, Unavailable
from .search import matches, norm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

API_KEY = os.environ.get("VERSUS_API_KEY", "")
TZ = ZoneInfo(os.environ.get("BOT_TIMEZONE", "Europe/Madrid"))
client = Client(ttl=max(5, float(os.environ.get("VERSUS_TTL", "10"))))


def need_key(x_api_key: str = Header("")):
    if not API_KEY:
        raise HTTPException(503, "Falta la variable VERSUS_API_KEY")
    if not secrets.compare_digest(x_api_key.encode(), API_KEY.encode()):
        raise HTTPException(401, "Clave incorrecta: cabecera X-API-Key")


app = FastAPI(title="Cuotas de Versus", version="1.0")
app.add_middleware(GZipMiddleware, minimum_size=1000)
private = [Depends(need_key)]


# Plain "def" endpoints: FastAPI runs them in threads, and the client's lock
# keeps a refresh from changing the store while it is being read.
def fresh():
    try:
        return client.refresh()
    except Unavailable as e:
        raise HTTPException(503, str(e))


def local(ts):
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(TZ).isoformat() if ts else None


def show(event):
    return {**event, "inicio": local(event["inicio"])}


def find(store, q="", deporte="", competicion="", directo=None, horas=None):
    now, out = time.time(), []
    for e in store.events():
        if deporte and norm(deporte) != norm(e["deporte"]):
            continue
        if competicion and competicion != str(e["competicion_id"]) and not matches(competicion, e["competicion"], e["categoria"]):
            continue
        if directo is not None and e["en_directo"] != directo:
            continue
        if horas is not None and not (e["en_directo"] or now <= e["inicio"] <= now + horas * 3600):
            continue
        if q and not matches(q, e["nombre"], e["competicion"]):
            continue
        out.append(e)
    return sorted(out, key=lambda e: (e["inicio"] or 0, e["id"]))


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/deportes", dependencies=private)
def deportes():
    with client.lock:
        store, count = fresh(), {}
        for e in store.events():
            count[e["deporte"]] = count.get(e["deporte"], 0) + 1
        return {"actualizado": local(store.updated_at),
                "deportes": [{"deporte": d, "eventos": n} for d, n in sorted(count.items(), key=lambda x: -x[1])]}


@app.get("/competiciones", dependencies=private)
def competiciones(deporte: str = ""):
    with client.lock:
        store, out = fresh(), {}
        for e in find(store, deporte=deporte):
            c = out.setdefault(e["competicion_id"], {
                "id": e["competicion_id"], "competicion": e["competicion"], "categoria": e["categoria"],
                "deporte": e["deporte"], "eventos": 0})
            c["eventos"] += 1
        return {"actualizado": local(store.updated_at), "competiciones": sorted(out.values(), key=lambda c: -c["eventos"])}


@app.get("/eventos", dependencies=private)
def eventos(q: str = "", deporte: str = "", competicion: str = "", directo: bool | None = None,
            horas: float | None = Query(None, gt=0), limite: int = Query(100, ge=1, le=2000)):
    with client.lock:
        store = fresh()
        found = find(store, q, deporte, competicion, directo, horas)
        return {"actualizado": local(store.updated_at), "total": len(found), "eventos": [show(e) for e in found[:limite]]}


@app.get("/eventos/{evento_id}", dependencies=private)
def evento(evento_id: int, mercado: str = "", completo: bool = True):
    """An event with all its markets. completo=false: only the main ones."""
    with client.lock:
        store = fresh()
        if not store.event(evento_id):
            raise HTTPException(404, "Ese evento no está en Versus")
        whole = client.load_event(evento_id) if completo else False
        e = store.event(evento_id)
        markets = [m for m in store.markets(e) if not mercado or matches(mercado, m["mercado"])]
        return {"actualizado": local(store.updated_at), "completo": whole, "evento": show(e), "mercados": markets}


@app.get("/cuotas", dependencies=private)
def cuotas(q: str = Query(min_length=2), mercado: str = "", seleccion: str = "", linea: float | None = None,
           deporte: str = "", competicion: str = "", directo: bool | None = None,
           horas: float | None = Query(None, gt=0), cuota_min: float = 0, completo: bool = False,
           limite: int = Query(200, ge=1, le=2000)):
    """Quick search: one row per price. completo=true also reads the markets
    outside the snapshot (players), for up to 5 events."""
    with client.lock:
        store = fresh()
        events = find(store, q, deporte, competicion, directo, horas)
        whole = completo and len(events) <= 5
        if whole:
            whole = all([client.load_event(e["id"]) for e in events])
        rows = []
        for e in events:
            for m in store.markets(e):
                if not m["activo"] or (mercado and not matches(mercado, m["mercado"])):
                    continue
                for s in m["selecciones"]:
                    if not s["cuota"] or s["cuota"] < cuota_min:
                        continue
                    if seleccion and not matches(seleccion, s["seleccion"], s["linea"]):
                        continue
                    if linea is not None and _number(s["linea"]) != linea:
                        continue
                    rows.append({"evento_id": e["id"], "evento": e["nombre"], "competicion": e["competicion"],
                                 "inicio": local(e["inicio"]), "en_directo": e["en_directo"], "mercado": m["mercado"],
                                 "seleccion": s["seleccion"], "linea": s["linea"], "cuota": s["cuota"], "id": s["id"], "enlace": e["enlace"]})
        return {"actualizado": local(store.updated_at), "completo": whole, "eventos": len(events),
                "total": len(rows), "cuotas": rows[:limite]}


def _number(s):
    try:
        return float((s or "").replace(",", "."))
    except ValueError:
        return None
