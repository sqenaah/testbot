"""Photo handler — final step: download audio, embed tags, ask to save.

Two entry modes:
  * normal — user uploaded a song, then sent a photo as cover art.
  * edit_mode (YouTube flow) — user already has a file on disk, we skip
    the cover-art step and go straight to confirm.
"""
from __future__ import annotations

import os
import shutil

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.ext import ContextTypes

from bot.config import COVERS_DIR, DOWNLOADS_DIR
from bot.core import id3_editor, mongo, states
from bot.texts import t


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    data = states.get(user_id)

    if not data or states.step(user_id) != "photo":
        return

    lang = mongo.get_lang(user_id)

    # ── Cover from photo ──────────────────────────────
    photo = update.message.photo[-1]
    photo_file = await context.bot.get_file(photo.file_id)
    cover_path = str(COVERS_DIR / f"{user_id}.jpg")
    await photo_file.download_to_drive(cover_path)

    # ── Audio ─────────────────────────────────────────
    safe_name = data["file_name"].replace("/", "_")
    audio_path = str(DOWNLOADS_DIR / f"{user_id}_{safe_name}")

    if data.get("edit_mode") and data.get("audio_path"):
        # Already on disk from the YouTube flow; just move/copy to the canonical spot
        shutil.copy(data["audio_path"], audio_path)
    else:
        tg_audio = await context.bot.get_file(data["file_id"])
        await tg_audio.download_to_drive(audio_path)

    # ── Embed ID3 tags ────────────────────────────────
    id3_editor.apply_tags(audio_path, data["title"], data["artist"], cover_path)

    # ── Duplicate check ───────────────────────────────
    if mongo.has_song(user_id, data["title"], data["artist"]):
        _safe_remove(audio_path)
        _safe_remove(cover_path)
        states.clear(user_id)
        await update.message.reply_text(t(lang, "duplicate"))
        return

    # ── Persist paths, ask user to confirm ────────────
    states.set_state(
        user_id,
        audio_path=audio_path,
        cover_path=cover_path,
        step="confirm",
    )

    with open(audio_path, "rb") as af, open(cover_path, "rb") as cf:
        sent = await update.message.reply_audio(
            audio=InputFile(af, filename=safe_name),
            thumbnail=InputFile(cf, filename="cover.jpg"),
            title=data["title"],
            performer=data["artist"],
            read_timeout=60,
            write_timeout=60,
        )

    states.set_state(user_id, sent_file_id=sent.audio.file_id)


def _safe_remove(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
