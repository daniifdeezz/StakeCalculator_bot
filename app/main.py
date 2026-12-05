"""Entry point: FastAPI serves /health and the Telegram webhook, and runs the
bot in the same process. Without a public URL (local runs) the bot polls."""

import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request
from telegram import Update

from . import db, service, web
from .bot import build_application, publish_commands, tell_cut_readings
from .config import BOT_TOKEN, PUBLIC_URL, WEBHOOK_SECRET

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("bettracker")

# Telegram only accepts [A-Za-z0-9_-] in the secret token.
SECRET = WEBHOOK_SECRET or secrets.token_urlsafe(24)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not BOT_TOKEN:
        raise RuntimeError("Falta la variable BOT_TOKEN")
    db.init()
    from . import picks
    picks.repair_divergence()
    refs = picks.drop_betalert_refs()
    if refs:
        log.info("BetAlert reference lines no longer kept as picks: %d", refs)
    unlinked = picks.unlink_wrong_picks()
    if unlinked:
        log.info("Saved bets unlinked from a pick of another market: %d", unlinked)
    if service.relabel_double_chances():
        log.info("Merged double chances relabelled")
    spreads = service.fix_oddshub_away_spreads()
    if spreads:
        log.info("OddsHub away spreads given their own line: %d", spreads)
    fixed = service.fix_handicaps()
    if fixed:
        log.info("Betfair handicaps moved to their Asian line (-1 -> -1.5): %d", fixed)
    dropped = service.drop_ticket_copies()
    if dropped:
        log.info("discarded %d copies of bets already stored (same reference)", dropped)
    tg = build_application(BOT_TOKEN, updater=not PUBLIC_URL)
    await tg.initialize()
    await tg.start()
    await publish_commands(tg)
    await tell_cut_readings(tg)
    if PUBLIC_URL:
        url = PUBLIC_URL.rstrip("/") + "/telegram"
        await tg.bot.set_webhook(url, secret_token=SECRET, drop_pending_updates=False,
                                 allowed_updates=Update.ALL_TYPES)
        log.info("webhook set: %s", url)
    else:
        await tg.bot.delete_webhook()
        await tg.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        log.info("polling (no PUBLIC_URL)")
    app.state.tg = tg
    try:
        yield
    finally:
        if tg.updater and tg.updater.running:
            await tg.updater.stop()
        await tg.stop()
        await tg.shutdown()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(web.router)


@app.get("/health")
async def health():
    return {"ok": True}


@app.post("/telegram")
async def telegram_webhook(request: Request,
                           x_telegram_bot_api_secret_token: str = Header(default="")):
    if not secrets.compare_digest(x_telegram_bot_api_secret_token, SECRET):
        raise HTTPException(status_code=403)
    tg = request.app.state.tg
    await tg.update_queue.put(Update.de_json(await request.json(), tg.bot))
    return {"ok": True}
