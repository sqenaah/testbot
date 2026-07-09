"""Slash commands: /start /addsong /myplaylist /deletesong /support /lang."""
from __future__ import annotations

import asyncio
import os
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    Update,
)
from telegram.ext import ContextTypes

from bot.core import mongo, states
from bot.config import DOWNLOADS_DIR, COVERS_DIR
from bot.texts import t


# ── /start ─────────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text(t(mongo.get_lang(user_id), "start"))


# ── /lang ──────────────────────────────────────────────

async def lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            t(mongo.get_lang(user_id), "lang_ru"),
            callback_data="lang_ru",
        ),
        InlineKeyboardButton(
            t(mongo.get_lang(user_id), "lang_hy"),
            callback_data="lang_hy",
        ),
    ]])
    await update.message.reply_text(
        t(mongo.get_lang(user_id), "lang_prompt"),
        reply_markup=keyboard,
    )


# ── /addsong ───────────────────────────────────────────

async def addsong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    states.set_state(user_id, step="waiting_audio")
    await update.message.reply_text(t(mongo.get_lang(user_id), "addsong"))


# ── /support ───────────────────────────────────────────

async def support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update.message.reply_text(t(mongo.get_lang(user_id), "support"))


# ── /deletesong ────────────────────────────────────────

async def deletesong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    songs = mongo.get_songs(user_id)

    if not songs:
        await update.message.reply_text(t(mongo.get_lang(user_id), "delete_empty"))
        return

    buttons = [
        [InlineKeyboardButton(
            f"🗑 {s['title']} — {s['artist']}",
            callback_data=f"delete_{i}",
        )]
        for i, s in enumerate(songs)
    ]
    await update.message.reply_text(
        t(mongo.get_lang(user_id), "delete_ask"),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


# ── /myplaylist ────────────────────────────────────────

async def myplaylist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    songs = mongo.get_songs(user_id)

    if not songs:
        await update.message.reply_text(t(mongo.get_lang(user_id), "playlist_empty"))
        return

    async def send_one(song: dict):
        file_id = song.get("file_id", "")
        audio_path = song.get("audio_path", "")
        cover_path = song.get("cover_path", "")

        if file_id:
            await update.message.reply_audio(
                audio=file_id,
                title=song["title"],
                performer=song["artist"],
            )
            return

        if not audio_path or not os.path.exists(audio_path):
            return

        thumb_ctx = {}
        if cover_path and os.path.exists(cover_path):
            thumb_ctx["thumbnail"] = InputFile(open(cover_path, "rb"), filename="cover.jpg")

        with open(audio_path, "rb") as af:
            sent = await update.message.reply_audio(
                audio=InputFile(af, filename=os.path.basename(audio_path)),
                title=song["title"],
                performer=song["artist"],
                read_timeout=60,
                write_timeout=60,
                **thumb_ctx,
            )

        mongo.update_file_id(user_id, song["title"], song["artist"], sent.audio.file_id)

    await asyncio.gather(*[send_one(s) for s in songs])
