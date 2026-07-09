"""Slash commands: /start /addsong /myplaylist /deletesong /support /lang /youtube.

Also builds the persistent main menu.
"""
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

    if not mongo.has_user(user_id):
        # brand-new user — language picker first
        await _send_language_picker(update, context, is_first_time=True)
        return

    await update.message.reply_text(
        t(mongo.get_lang(user_id), "start"),
        reply_markup=_main_menu_keyboard(user_id),
    )


# ── /lang — send a NEW message (do not edit) ──────────

async def lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _send_language_picker(update, context, is_first_time=False)


async def _send_language_picker(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                 is_first_time: bool):
    user_id = update.effective_user.id
    # current language for label localisation
    cur = mongo.get_lang(user_id)
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(cur, "lang_ru"),
                callback_data="lang_ru",
            ),
            InlineKeyboardButton(
                t(cur, "lang_hy"),
                callback_data="lang_hy",
            ),
        ]
    ])
    text_key = "start_first_time_prompt" if is_first_time else "lang_prompt"
    await update.message.reply_text(t(cur, text_key), reply_markup=keyboard)


def _main_menu_keyboard(user_id: int) -> InlineKeyboardMarkup:
    """Persistent menu attached under the start screen."""
    lang = mongo.get_lang(user_id)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 YouTube", callback_data="menu_youtube")],
        [InlineKeyboardButton("➕ " + t(lang, "addsong").lstrip("➕ "), callback_data="menu_addsong")],
        [InlineKeyboardButton("📋 /myplaylist",   callback_data="menu_myplaylist")],
        [InlineKeyboardButton("🗑 /deletesong",   callback_data="menu_deletesong")],
        [InlineKeyboardButton("🆘 " + t(lang, "support").split("\n")[0], callback_data="menu_support")],
    ])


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

        kwargs = {}
        if cover_path and os.path.exists(cover_path):
            kwargs["thumbnail"] = InputFile(open(cover_path, "rb"), filename="cover.jpg")

        with open(audio_path, "rb") as af:
            sent = await update.message.reply_audio(
                audio=InputFile(af, filename=os.path.basename(audio_path)),
                title=song["title"],
                performer=song["artist"],
                read_timeout=60,
                write_timeout=60,
                **kwargs,
            )

        mongo.update_file_id(user_id, song["title"], song["artist"], sent.audio.file_id)

    await asyncio.gather(*[send_one(s) for s in songs])
