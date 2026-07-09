"""Application entrypoint — wires up handlers and starts polling."""
from __future__ import annotations

import logging

from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from bot import handlers
from bot.config import BOT_TOKEN
from bot.core import mongo, luxsaver


def build_app():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # ── Commands ────────────────────────────────────
    app.add_handler(CommandHandler("start",      handlers.commands.start))
    app.add_handler(CommandHandler("addsong",    handlers.commands.addsong))
    app.add_handler(CommandHandler("myplaylist", handlers.commands.myplaylist))
    app.add_handler(CommandHandler("deletesong", handlers.commands.deletesong))
    app.add_handler(CommandHandler("support",    handlers.commands.support))
    app.add_handler(CommandHandler("lang",       handlers.commands.lang))
    app.add_handler(CommandHandler("youtube",    handlers.youtube_flow.youtube_cmd))

    # ── Callbacks ───────────────────────────────────
    # language switcher (matches before menu callbacks)
    app.add_handler(CallbackQueryHandler(handlers.callbacks.lang_callback,   pattern="^lang_"))
    # main menu (YouTube / addsong / etc.)
    app.add_handler(CallbackQueryHandler(handlers.callbacks.menu_callback,  pattern="^menu_"))
    # YT flow
    app.add_handler(CallbackQueryHandler(handlers.youtube_flow.handle_yt_callback, pattern="^yt_"))
    # delete
    app.add_handler(CallbackQueryHandler(handlers.callbacks.delete_callback, pattern="^delete_"))
    # save
    app.add_handler(CallbackQueryHandler(handlers.callbacks.save_callback,   pattern="^save_"))

    # ── Messages ────────────────────────────────────
    app.add_handler(MessageHandler(filters.AUDIO | filters.VOICE,         handlers.audio.handle_audio))
    app.add_handler(MessageHandler(filters.PHOTO,                          handlers.photo.handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,        handlers.text.handle_text))

    return app


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        level=logging.INFO,
    )
    log = logging.getLogger("myplaylist")

    # Fail fast on Mongo misconfig
    try:
        mongo.get_db()
        log.info("✅ Connected to MongoDB")
    except Exception as e:
        log.error("❌ MongoDB connection failed: %s", e)
        raise

    app = build_app()

    # Disconnect Telethon on shutdown
    async def _on_shutdown(_app):
        await luxsaver.shutdown()
    app.post_shutdown = _on_shutdown

    log.info("🔥 MyPlaylist Bot läuft!")
    app.run_polling()


if __name__ == "__main__":
    main()
