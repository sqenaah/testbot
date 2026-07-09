"""Callback query handlers — language, save, delete, and main-menu actions."""
from __future__ import annotations

import os

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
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

    # Show a fresh confirmation message + main menu (do NOT edit; user asked for
    # a new message flow). Edit only the picker to the confirmation line.
    await query.edit_message_text(t(new_lang, "lang_changed"))
    # Then send a new main-menu message
    await context.bot.send_message(
        chat_id=user_id,
        text=t(new_lang, "start"),
        reply_markup=_main_menu_keyboard(new_lang),
    )


def _main_menu_keyboard(lang: str):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 YouTube", callback_data="menu_youtube")],
        [InlineKeyboardButton("➕ " + t(lang, "addsong").lstrip("➕ "), callback_data="menu_addsong")],
        [InlineKeyboardButton("📋 /myplaylist",   callback_data="menu_myplaylist")],
        [InlineKeyboardButton("🗑 /deletesong",   callback_data="menu_deletesong")],
        [InlineKeyboardButton("🆘 " + t(lang, "support").split("\n")[0], callback_data="menu_support")],
    ])


# ── Save / discard confirmation (audio-from-user flow) ─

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

    audio_path = removed.get("audio_path", "")
    cover_path = removed.get("cover_path", "")
    _safe_remove(audio_path)

    if cover_path and not mongo.cover_still_used(user_id, cover_path):
        _safe_remove(cover_path)

    await query.edit_message_text(
        t(lang, "delete_done").format(title=removed["title"], artist=removed["artist"])
    )


# ── Main-menu buttons (start screen) ─────────────────

async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    lang = mongo.get_lang(user_id)
    await query.answer()

    action = query.data.split("_", 1)[1]  # youtube / addsong / myplaylist / deletesong / support
    actions = {
        "youtube":    _menu_youtube,
        "addsong":    _menu_addsong,
        "myplaylist": _menu_myplaylist,
        "deletesong": _menu_deletesong,
        "support":    _menu_support,
    }
    fn = actions.get(action)
    if not fn:
        return
    await fn(update, context, user_id, lang)


async def _menu_youtube(update, context, user_id, lang):
    states.set_state(user_id, step="yt_waiting_query")
    await update.effective_message.reply_text(
        t(lang, "yt_ask_query"),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(lang, "yt_back"), callback_data="yt_back")]
        ]),
    )


async def _menu_addsong(update, context, user_id, lang):
    states.set_state(user_id, step="waiting_audio")
    await update.effective_message.reply_text(t(lang, "addsong"))


async def _menu_myplaylist(update, context, user_id, lang):
    # Reuse the commands flow by sending a new message
    from bot.handlers.commands import myplaylist
    # Fake a command message to reuse the function
    # (commands.myplaylist expects update.message to exist)
    await update.effective_message.reply_text(t(lang, "stale"))  # placeholder
    # Simplest: just trigger the same logic via a context command
    # But to avoid re-implementing, call its inner logic:
    # We could do a wrapper command-style call. Here we just re-invoke handler.
    # Instead, simpler: send a "loading" + show list
    songs = mongo.get_songs(user_id)
    if not songs:
        await update.effective_message.reply_text(t(lang, "playlist_empty"))
        return
    # Send each song (simple sequential to avoid open file handle issues)
    for s in songs:
        file_id = s.get("file_id", "")
        if file_id:
            try:
                await context.bot.send_audio(
                    chat_id=user_id,
                    audio=file_id,
                    title=s["title"],
                    performer=s["artist"],
                )
            except Exception:
                pass


async def _menu_deletesong(update, context, user_id, lang):
    songs = mongo.get_songs(user_id)
    if not songs:
        await update.effective_message.reply_text(t(lang, "delete_empty"))
        return
    buttons = [
        [InlineKeyboardButton(
            f"🗑 {s['title']} — {s['artist']}",
            callback_data=f"delete_{i}",
        )]
        for i, s in enumerate(songs)
    ]
    await update.effective_message.reply_text(
        t(lang, "delete_ask"),
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def _menu_support(update, context, user_id, lang):
    await update.effective_message.reply_text(t(lang, "support"))


# ── helpers ────────────────────────────────────────────

def _safe_remove(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass
