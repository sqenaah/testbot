"""Playlist views: list / delete / support / stats."""
from __future__ import annotations

import logging
from pathlib import Path

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.config import BASE_DIR, OWNER_ID
from bot.core import mongo
from bot.handlers.ui import (
    delete_confirm_keyboard,
    delete_playlist_keyboard,
    main_menu_keyboard,
    playlist_keyboard,
)
from bot.texts import t

router = Router(name="playlist")
log = logging.getLogger("myplaylist")

# Stats counters (kept in-memory; persists for the lifetime of the process).
_stats = {
    "songs_downloaded": 0,   # YT→LuxSaver downloads that reached the user
    "songs_edited":     0,   # manual addsong / yt-edit that landed in DB
    "youtube_searches": 0,   # /youtube queries executed
}


@router.message(Command("myplaylist"))
async def cmd_playlist(message: types.Message, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist(message, user_id, lang, bot)


@router.callback_query(lambda c: c.data == "menu:playlist")
async def menu_playlist(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = call.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist(call.message, user_id, lang, bot)
    await call.answer()


async def _send_playlist(target, user_id: int, lang: str, bot: Bot):
    songs = await mongo.get_songs(user_id)

    if not songs:
        text = t(lang, "playlist_empty")
        if isinstance(target, types.Message):
            await target.answer(text, reply_markup=playlist_keyboard(lang, 0))
        else:
            await target.edit_text(text, reply_markup=playlist_keyboard(lang, 0))
        return

    # header
    header = t(lang, "playlist_header").format(count=len(songs))
    if isinstance(target, types.Message):
        await target.answer(header)
    else:
        await target.edit_text(header)

    # send each song
    for s in songs:
        file_id = s.get("file_id") or ""
        title = s.get("title") or "—"
        artist = s.get("artist") or "—"
        try:
            if file_id:
                await bot.send_audio(
                    chat_id=user_id,
                    audio=file_id,
                    title=title,
                    performer=artist,
                )
            else:
                await bot.send_message(
                    chat_id=user_id,
                    text=f"🎶 {title}\n🎤 {artist}\n\n⚠️ {t(lang, 'stale')}",
                )
        except Exception:
            await bot.send_message(
                chat_id=user_id,
                text=f"🎶 {title}\n🎤 {artist}\n\n⚠️ {t(lang, 'stale')}",
            )

    # close with a menu (reply to header message)
    if isinstance(target, types.Message):
        await target.answer(t(lang, "menu_back"),
                            reply_markup=playlist_keyboard(lang, len(songs)))
    else:
        await target.answer(
            t(lang, "menu_back"),
            reply_markup=playlist_keyboard(lang, len(songs)),
        )


@router.message(Command("deletesong"))
async def cmd_delete(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await _show_delete(message.message if hasattr(message, "message") else message, message.from_user.id, lang)


# ── Owner-only stats + logs ────────────────────────────

def _owner_only(message: types.Message) -> bool:
    return bool(message.from_user and message.from_user.id == OWNER_ID)


def record_download() -> None:
    """Called by the YT flow after a successful send to the user."""
    _stats["songs_downloaded"] += 1


def record_edit() -> None:
    """Called by addsong + yt:save when a song lands in the DB."""
    _stats["songs_edited"] += 1


def record_search() -> None:
    """Called by the YT flow once a search query has been executed."""
    _stats["youtube_searches"] += 1


@router.message(Command("logs"))
async def cmd_logs(message: types.Message):
    """Send the full bot log file to the owner."""
    if not _owner_only(message):
        await message.answer("⛔")
        return

    log_path = BASE_DIR / "logs.txt"
    if not log_path.exists():
        await message.answer("⚠️ logs.txt not found — nothing has been logged yet.")
        return

    # Telegram caps a single document upload at 50 MB; we assume the log
    # file stays well below that for normal bot operation.
    await message.answer_document(
        document=types.FSInputFile(str(log_path), filename="logs.txt"),
        caption=f"📄 logs.txt · {log_path.stat().st_size // 1024} KB",
    )


@router.message(Command("stats"))
async def cmd_stats(message: types.Message):
    """Show concrete bot-wide counts to the owner."""
    if not _owner_only(message):
        await message.answer("⛔")
        return

    # user / playlist totals come from Mongo
    try:
        total_users = await mongo.users().count_documents({})
        playlists_with_songs = await mongo.playlists().count_documents(
            {"songs.0": {"$exists": True}}
        )
        total_songs = 0
        async for doc in mongo.playlists().find({}, {"songs": 1}):
            total_songs += len(doc.get("songs", []))
    except Exception as e:
        await message.answer(f"❌ Mongo error: {e}")
        return

    text = (
        "📊 <b>Bot Stats</b>\n\n"
        f"👥 Total users:        <b>{total_users}</b>\n"
        f"📂 Playlists with songs: <b>{playlists_with_songs}</b>\n"
        f"🎵 Total songs stored:  <b>{total_songs}</b>\n\n"
        f"⬇️ Songs downloaded (LuxSaver): <b>{_stats['songs_downloaded']}</b>\n"
        f"✏️ Songs edited / saved:        <b>{_stats['songs_edited']}</b>\n"
        f"🔍 YouTube searches:            <b>{_stats['youtube_searches']}</b>\n"
    )
    await message.answer(text)


@router.callback_query(lambda c: c.data == "menu:delete")
async def menu_delete(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(call.from_user.id)
    await _show_delete(call.message, call.from_user.id, lang)
    await call.answer()


async def _show_delete(target, user_id: int, lang: str):
    songs = await mongo.get_songs(user_id)
    if not songs:
        if isinstance(target, types.Message):
            await target.answer(t(lang, "delete_empty"), reply_markup=main_menu_keyboard(lang))
        else:
            await target.edit_text(t(lang, "delete_empty"),
                                   reply_markup=main_menu_keyboard(lang))
        return
    if isinstance(target, types.Message):
        await target.answer(t(lang, "delete_ask"),
                            reply_markup=delete_playlist_keyboard(lang, songs))
    else:
        await target.edit_text(t(lang, "delete_ask"),
                               reply_markup=delete_playlist_keyboard(lang, songs))


@router.callback_query(lambda c: c.data and c.data.startswith("del:ask:"))
async def del_ask(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    user_id = call.from_user.id
    try:
        idx = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer("⚠️", show_alert=True)
        return
    songs = await mongo.get_songs(user_id)
    if idx < 0 or idx >= len(songs):
        await call.answer(t(lang, "delete_not_found"), show_alert=True)
        return
    s = songs[idx]
    await call.message.edit_text(
        t(lang, "delete_confirm").format(
            title=s.get("title", "—"),
            artist=s.get("artist", "—"),
        ),
        reply_markup=delete_confirm_keyboard(lang, idx),
    )
    await call.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("del:do:"))
async def del_do(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    user_id = call.from_user.id
    try:
        idx = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer("⚠️", show_alert=True)
        return
    removed = await mongo.delete_song(user_id, idx)
    if not removed:
        await call.message.edit_text(t(lang, "delete_not_found"),
                                     reply_markup=main_menu_keyboard(lang))
        await call.answer()
        return
    await call.message.edit_text(
        t(lang, "delete_done").format(
            title=removed.get("title", "—"),
            artist=removed.get("artist", "—"),
        ),
        reply_markup=main_menu_keyboard(lang),
    )
    await call.answer(t(lang, "ok"))


@router.callback_query(lambda c: c.data == "del:cancel")
async def del_cancel(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(t(lang, "cancelled"),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.message(Command("support"))
async def cmd_support(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await message.answer(t(lang, "support"), reply_markup=main_menu_keyboard(lang))


@router.callback_query(lambda c: c.data == "menu:support")
async def menu_support(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(t(lang, "support"),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:stats")
async def menu_stats(call: types.CallbackQuery):
    # Legacy handler — kept so older clients don't get 'unknown callback' errors.
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(_welcome(lang),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:share")
async def menu_share(call: types.CallbackQuery):
    # Legacy handler — kept so older clients don't get 'unknown callback' errors.
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(_welcome(lang),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


def _welcome(lang: str) -> str:
    from bot.texts import t as _t
    return _t(lang, "intro")


def _lbl(lang: str, key: str) -> str:
    from bot.texts import t as _t
    return _t(lang, key)
