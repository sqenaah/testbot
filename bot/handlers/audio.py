"""Audio/voice message handler — first step of the add-song flow."""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot.core import mongo, states
from bot.texts import t


async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    audio = update.message.audio or update.message.voice

    if states.step(user_id) != "waiting_audio":
        await update.message.reply_text(t(mongo.get_lang(user_id), "need_addsong"))
        return

    states.set_state(
        user_id,
        file_id=audio.file_id,
        file_name=getattr(audio, "file_name", f"{user_id}.mp3"),
        step="title",
    )
    await update.message.reply_text(t(mongo.get_lang(user_id), "ask_title"))
