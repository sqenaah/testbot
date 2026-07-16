"""Playlist views: list / play / delete / support / stats.

The playlist is presented as ONE message with inline buttons:
  * Two songs per row, each button shows '<index>. <title> - <artist>'.
  * A pagination row (⬅️ / page counter / ➡️) when more than one page.
  * Tapping a song button sends the audio to the user as a real
    ``send_audio`` (player + cover, no caption re-write).
  * Tapping ⬅️ / ➡️ flips the page in-place.
"""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.config import BASE_DIR, is_admin
from bot.core import mongo
from bot.core.states import QuickEdit
from bot.handlers.ui import (
    delete_confirm_keyboard,
    delete_playlist_keyboard,
    main_menu_keyboard,
    rebuild_playlist_keyboard,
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


# ── Open playlist ───────────────────────────────────────

@router.message(Command("myplaylist"))
async def cmd_playlist(message: types.Message, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist_page(message, user_id, lang, page=0, bot=bot)


@router.callback_query(lambda c: c.data == "menu:playlist")
async def menu_playlist(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = call.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist_page(call.message, user_id, lang, page=0, bot=bot,
                              edit=True)
    await call.answer()


async def _send_playlist_page(
    target,
    user_id: int,
    lang: str,
    *,
    page: int,
    bot: Bot,
    edit: bool = False,
):
    """Show one page of the user's playlist as inline buttons."""
    songs = await mongo.get_songs(user_id)
    if not songs:
        text = t(lang, "playlist_empty")
        kb = main_menu_keyboard(lang)
        if edit and isinstance(target, types.Message):
            await target.edit_text(text, reply_markup=kb)
        else:
            await target.answer(text, reply_markup=kb)
        return

    header = t(lang, "playlist_header").format(count=len(songs))
    # Page 0: include the intro line; subsequent pages: just the header.
    if page == 0:
        body = (
            f"{t(lang, 'intro')}\n\n"
            f"{header}\n\n"
            f"{t(lang, 'playlist_hint')}"
        )
    else:
        body = header
    kb = rebuild_playlist_keyboard(lang, page, songs)

    if edit and isinstance(target, types.Message):
        await target.edit_text(body, reply_markup=kb)
    else:
        await target.answer(body, reply_markup=kb)


# ── Pagination handler ─────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("pl:page:"))
async def playlist_page(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    lang = await mongo.get_lang(call.from_user.id)
    try:
        page = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer("⚠️", show_alert=True)
        return
    await _send_playlist_page(call.message, call.from_user.id, lang,
                              page=page, bot=bot, edit=True)
    await call.answer()


@router.callback_query(lambda c: c.data == "pl:noop")
async def playlist_noop(call: types.CallbackQuery):
    # The page counter button is just a label — never trigger a real action.
    await call.answer()


# ── Play a single song ─────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("pl:play:"))
async def playlist_play(call: types.CallbackQuery, bot: Bot):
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
    file_id = s.get("file_id") or ""
    title = s.get("title") or "—"
    artist = s.get("artist") or "—"

    if not file_id:
        await call.answer(t(lang, "stale"), show_alert=True)
        return

    try:
        await bot.send_audio(
            chat_id=user_id,
            audio=file_id,
            title=title,
            performer=artist,
        )
        await call.answer("🎧")
    except Exception as e:
        log.warning("Failed to send audio for user=%s idx=%s: %s", user_id, idx, e)
        await call.answer(t(lang, "stale"), show_alert=True)


# ── Delete a song (from /deletesong) ────────────────────

@router.message(Command("deletesong"))
async def cmd_delete(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await _show_delete(message, message.from_user.id, lang)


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


# ── Quick edit (изменить теги без полного перезаполнения) ──────

@router.callback_query(lambda c: c.data and c.data.startswith("qedit:song:"))
async def quick_edit_song(call: types.CallbackQuery, state: FSMContext):
    """Start quick edit flow for a song."""
    lang = await mongo.get_lang(call.from_user.id)
    user_id = call.from_user.id
    
    try:
        idx = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer("⚠️", show_alert=True)
        return
    
    songs = await mongo.get_songs(user_id)
    if idx < 0 or idx >= len(songs):
        await call.answer(t(lang, "song_not_found"), show_alert=True)
        return
    
    song = songs[idx]
    await state.update_data(editing_song_idx=idx, editing_song=song)
    
    from bot.core.states import QuickEdit
    from bot.handlers.ui import quick_edit_keyboard
    
    await state.set_state(QuickEdit.selecting_field)
    await call.message.edit_text(
        f"📝 <b>Быстрое редактирование</b>\n\n"
        f"Название: <b>{song.get('title', '—')}</b>\n"
        f"Исполнитель: <b>{song.get('artist', '—')}</b>\n\n"
        f"Выберите поле для редактирования:",
        reply_markup=quick_edit_keyboard(lang),
    )
    await call.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("qedit:field:"))
async def quick_edit_field_select(call: types.CallbackQuery, state: FSMContext):
    """User selected which field to edit."""
    lang = await mongo.get_lang(call.from_user.id)
    
    field = call.data.split(":")[2]  # title, artist, or cover
    data = await state.get_data()
    
    from bot.core.states import QuickEdit
    
    if field == "title":
        await state.set_state(QuickEdit.editing_title)
        await call.message.edit_text(
            "Введите новое название песни:",
            reply_markup=None,
        )
    elif field == "artist":
        await state.set_state(QuickEdit.editing_artist)
        await call.message.edit_text(
            "Введите имя исполнителя:",
            reply_markup=None,
        )
    elif field == "cover":
        await state.set_state(QuickEdit.editing_cover)
        from bot.handlers.ui import cover_upload_keyboard
        await call.message.edit_text(
            "Выберите источник для обложки:",
            reply_markup=cover_upload_keyboard(lang),
        )
    
    await call.answer()


@router.message(QuickEdit.editing_title)
async def quick_edit_title_input(message: types.Message, state: FSMContext):
    """User entered new title."""
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    data = await state.get_data()
    
    new_title = message.text.strip()
    if not new_title:
        await message.answer("❌ Название не может быть пустым")
        return
    
    idx = data.get("editing_song_idx")
    song = await mongo.update_song(user_id, idx, {"title": new_title})
    
    if song:
        await message.answer(
            f"✅ Название обновлено: <b>{new_title}</b>",
            reply_markup=main_menu_keyboard(lang),
        )
        _stats["songs_edited"] += 1
    else:
        await message.answer("❌ Не удалось обновить песню")
    
    await state.clear()


@router.message(QuickEdit.editing_artist)
async def quick_edit_artist_input(message: types.Message, state: FSMContext):
    """User entered new artist."""
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    data = await state.get_data()
    
    new_artist = message.text.strip()
    if not new_artist:
        await message.answer("❌ Исполнитель не может быть пустым")
        return
    
    idx = data.get("editing_song_idx")
    song = await mongo.update_song(user_id, idx, {"artist": new_artist})
    
    if song:
        await message.answer(
            f"✅ Исполнитель обновлен: <b>{new_artist}</b>",
            reply_markup=main_menu_keyboard(lang),
        )
        _stats["songs_edited"] += 1
    else:
        await message.answer("❌ Не удалось обновить песню")
    
    await state.clear()


# ── Support / stats (owner) ────────────────────────────

@router.message(Command("support"))
async def cmd_support(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await _send_support(message.bot, message.chat.id, lang, message)


@router.callback_query(lambda c: c.data == "menu:support")
async def menu_support(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    # Inline messages can be replaced with a text edit, but since this
    # screen now has a banner image attached, we delete the old message
    # and send a fresh photo+text combo so the image actually appears.
    try:
        await call.message.delete()
    except Exception:
        pass
    await _send_support(call.bot, call.message.chat.id, lang, None)
    await call.answer()


# Public CDN URL for the support banner. Telegram will download and cache
# it on Telegram's servers; we send it via ``send_photo`` so the caption
# is rendered right under the image.
_SUPPORT_BANNER_URL = "https://iili.io/C0xETap.jpg"


async def _send_support(
    bot: Bot,
    chat_id: int,
    lang: str,
    reply_to: types.Message | None,
) -> None:
    """Render the support screen with the banner image attached."""
    caption = t(lang, "support")
    kb = main_menu_keyboard(lang)
    try:
        await bot.send_photo(
            chat_id=chat_id,
            photo=_SUPPORT_BANNER_URL,
            caption=caption,
            reply_markup=kb,
            reply_to_message_id=reply_to.message_id if reply_to else None,
        )
    except Exception:
        # Fall back to plain text if Telegram refuses the image (rate
        # limits, network blip, etc.) — the user still gets the support
        # info.
        await bot.send_message(
            chat_id=chat_id,
            text=caption,
            reply_markup=kb,
            reply_to_message_id=reply_to.message_id if reply_to else None,
        )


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


# ── Stats helpers + owner-only commands ────────────────

def _owner_only(message: types.Message) -> bool:
    return bool(message.from_user and is_admin(message.from_user.id))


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


def _welcome(lang: str) -> str:
    return t(lang, "intro")


def _lbl(lang: str, key: str) -> str:
    return t(lang, key)
