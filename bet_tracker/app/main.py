"""Entry point: FastAPI serves /health and the Telegram webhook, and runs the
bot in the same process. Without a public URL (local runs) the bot polls."""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager

from fastapi.middleware.gzip import GZipMiddleware
from fastapi import FastAPI, Header, HTTPException, Request
from telegram import Update

from . import connector, db, repairs, web
from .bot import backups, build_application, publish_commands, tell_cut_readings
from .config import ALERTS_BOT_TOKEN, BOT_TOKEN, PUBLIC_URL, WEBHOOK_SECRET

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
    repairs.run()                      # data stored by older code, once per database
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
    app.state.alerts = alerts = None
    if ALERTS_BOT_TOKEN:                       # the second bot, only for the followed alerts
        from . import alerts_bot
        alerts = alerts_bot.build(ALERTS_BOT_TOKEN, updater=not PUBLIC_URL)
        await alerts.initialize()
        await alerts.start()
        if PUBLIC_URL:
            await alerts.bot.set_webhook(PUBLIC_URL.rstrip("/") + "/telegram-alerts", secret_token=SECRET,
                                         drop_pending_updates=False, allowed_updates=Update.ALL_TYPES)
        else:
            await alerts.bot.delete_webhook()
            await alerts.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        app.state.alerts = alerts
        log.info("alerts bot on")
    copies = asyncio.create_task(backups(tg))
    try:
        yield
    finally:
        copies.cancel()
        if alerts:
            if alerts.updater and alerts.updater.running:
                await alerts.updater.stop()
            await alerts.stop()
            await alerts.shutdown()
        if tg.updater and tg.updater.running:
            await tg.updater.stop()
        await tg.stop()
        await tg.shutdown()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)    # the bets list is ~0.5 KB a bet
app.include_router(web.router)
app.include_router(connector.router)


@app.post("/telegram-alerts")
async def telegram_alerts_webhook(request: Request,
                                  x_telegram_bot_api_secret_token: str = Header(default="")):
    if not secrets.compare_digest(x_telegram_bot_api_secret_token, SECRET):
        raise HTTPException(status_code=403)
    alerts = getattr(request.app.state, "alerts", None)
    if alerts is None:
        raise HTTPException(status_code=404)
    await alerts.update_queue.put(Update.de_json(await request.json(), alerts.bot))
    return {"ok": True}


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
