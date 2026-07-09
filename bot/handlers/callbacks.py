"""Callback query handlers — inline buttons: language, save, delete."""
from __future__ import annotations

import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.core import mongo, states
from bot.texts import t


# ── Language switcher ──────────────────────────────────

async def lang_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    new_lang = query.data.split("_", 1)[1]  # "ru" | "hy"
    if new_lang not in ("ru", "hy"):
        return
    mongo.set_lang(user_id, new_lang)
    await query.edit_message_text(t(new_lang, "lang_changed"))


# ── Save / discard confirmation ────────────────────────

async def save_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    data = states.get(user_id)
    lang = mongo.get_lang(user_id)

    if states.step(user_id) != "confirm":
        await query.edit_message_text(t(lang, "stale"))
        return

    if query.data == "save_yes":
        mongo.append_song(user_id, {
            "title": data["title"],
            "artist": data["artist"],
            "original_name": data["file_name"],
            "audio_path": data["audio_path"],
            "cover_path": data["cover_path"],
            "file_id": data.get("sent_file_id", ""),
        })
        await query.edit_message_text(t(lang, "song_saved"))
    else:
        _safe_remove(data.get("audio_path", ""))
        _safe_remove(data.get("cover_path", ""))
        await query.edit_message_text(t(lang, "song_discarded"))

    states.clear(user_id)


# ── Delete from playlist ───────────────────────────────

async def delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()
    lang = mongo.get_lang(user_id)

    try:
        index = int(query.data.split("_", 1)[1])
    except (IndexError, ValueError):
        await query.edit_message_text(t(lang, "delete_not_found"))
        return

    removed = mongo.delete_song(user_id, index)
    if not removed:
        await query.edit_message_text(t(lang, "delete_not_found"))
        return

    # Clean up local files
    audio_path = removed.get("audio_path", "")
    cover_path = removed.get("cover_path", "")
    _safe_remove(audio_path)

    if cover_path and not mongo.cover_still_used(user_id, cover_path):
        _safe_remove(cover_path)

    await query.edit_message_text(
        t(lang, "delete_done").format(title=removed["title"], artist=removed["artist"])
    )


def _safe_remove(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
