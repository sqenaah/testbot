"""Application entrypoint — wires up handlers and starts polling."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import BOT_TOKEN
from bot.core import luxsaver, mongo
from bot.handlers import addsong, playlist, start_lang, youtube, cover_mgmt, share, admin, preview


async def main() -> None:
    from pathlib import Path
    from bot.config import BASE_DIR

    log_path = BASE_DIR / "logs.txt"
    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        level=logging.INFO,
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    log = logging.getLogger("myplaylist")
    log.info("📝 Logging to %s", log_path)

    # Fail-fast on Mongo misconfig
    try:
        await mongo.get_db()
        log.info("✅ Connected to MongoDB")
    except Exception as e:
        log.error("❌ MongoDB connection failed: %s", e)
        raise

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Routers — order matters for fuzzy callbacks. Static-command routers first.
    dp.include_router(start_lang.router)
    dp.include_router(admin.router)
    dp.include_router(addsong.router)
    dp.include_router(cover_mgmt.router)
    dp.include_router(preview.router)
    dp.include_router(share.router)
    dp.include_router(playlist.router)
    dp.include_router(youtube.router)

    log.info("🔥 MyPlaylist Bot v3 (aiogram 3) is starting…")
    try:
        await dp.start_polling(bot)
    finally:
        await luxsaver.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
