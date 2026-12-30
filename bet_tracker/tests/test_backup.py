"""The daily copy of the database: once a day, after a restart too."""
import asyncio
import io
import sqlite3
import zipfile
from datetime import datetime
from types import SimpleNamespace as NS

from app import bot, db

UID = 5


class Tg:
    def __init__(self, fail=False):
        self.sent, self.fail, self.bot = [], fail, self

    async def send_document(self, chat, document=None, **kw):
        if self.fail:
            raise RuntimeError("telegram")
        self.sent.append((chat, document))


def _run(tg, *when):
    return asyncio.run(bot.daily_backup(NS(bot=tg), now=datetime(*when)))


def test_one_copy_a_day(fresh_db, monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "ALLOWED_USERS", {UID})
    monkeypatch.setattr(bot, "DB_PATH", fresh_db.DB_PATH)
    monkeypatch.setattr(bot, "BACKUP_HOUR", 5)
    tg = Tg()
    assert not _run(tg, 2026, 12, 21, 6, 0) and not tg.sent             # nothing to copy yet
    db.set_setting(0, bot.BACKUP_DAY, None)
    db.insert_bet(UID, db.new_batch(UID, "web"), {"selection": "Betis", "status": "pending", "legs": []})
    assert not _run(tg, 2026, 12, 21, 4, 59)
    assert not _run(Tg(fail=True), 2026, 12, 21, 5, 0)                   # Telegram down: tried again later
    assert _run(tg, 2026, 12, 21, 5, 30)
    assert not _run(tg, 2026, 12, 21, 23, 0) and len(tg.sent) == 1
    assert _run(tg, 2026, 12, 22, 5, 0) and len(tg.sent) == 2
    chat, doc = tg.sent[0]
    path = tmp_path / "copy.db"
    path.write_bytes(doc.getvalue())
    assert chat == UID and sqlite3.connect(path).execute("SELECT selection FROM bets").fetchone()[0] == "Betis"
    monkeypatch.setattr(bot, "BACKUP_HOUR", -1)
    assert not _run(tg, 2026, 12, 23, 12, 0)


def test_a_big_copy_goes_zipped(fresh_db, monkeypatch):
    doc = io.BytesIO(b"x" * 100)
    doc.name = "a.db"
    z = bot._zipped(doc)
    assert z.name == "a.db.zip" and zipfile.ZipFile(z).read("a.db") == b"x" * 100
