"""YouTube → LuxSaver flow, rewritten on aiogram 3."""
from __future__ import annotations

import io
import re

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import luxsaver, mongo, youtube
from bot.core.states import AddSong
from bot.handlers.ui import (
    cancel_keyboard,
    main_menu_keyboard,
    yt_done_keyboard,
    yt_pick_keyboard,
)
from bot.texts import t

router = Router(name="youtube")


@router.message(Command("youtube"))
async def cmd_youtube(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    await state.clear()
    await state.set_state("yt:waiting_query")
    await message.answer(t(lang, "yt_ask_query"), reply_markup=cancel_keyboard(lang))


@router.callback_query(lambda c: c.data == "menu:youtube")
async def menu_youtube(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state("yt:waiting_query")
    await call.message.edit_text(t(lang, "yt_ask_query"),
                                 reply_markup=cancel_keyboard(lang))
    await call.answer()


# ── User typed a search query ──────────────────────────

@router.message(lambda m: True)
async def universal_text(message: types.Message, state: FSMContext):
    cur_state = await state.get_state()
    if cur_state != "yt:waiting_query":
        # unrelated text — drop
        return

    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    query = (message.text or "").strip()
    if not query:
        await message.answer(t(lang, "yt_ask_query"))
        return

    msg = await message.answer(t(lang, "yt_searching"))

    try:
        results = await youtube.search_videos(query, max_results=6)
    except Exception as e:
        await msg.edit_text(
            t(lang, "yt_err_generic").format(error=str(e)[:200])
        )
        await state.clear()
        return

    if not results:
        await msg.edit_text(t(lang, "yt_no_results"))
        await state.clear()
        return

    await state.update_data(yt_results=[results, [r["id"] for r in results]])
    await state.set_state("yt:picking")
    await msg.edit_text(t(lang, "yt_pick_one"),
                        reply_markup=yt_pick_keyboard(lang, results))


# ── User picked a video ────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("yt:pick:"))
async def yt_pick(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()

    pair = data.get("yt_results")
    if not pair:
        await call.message.edit_text(t(lang, "stale"))
        await call.answer()
        return
    results, ids = pair
    try:
        vid = call.data.split(":", 2)[2]
    except IndexError:
        await call.answer()
        return
    if vid not in ids:
        await call.answer(t(lang, "stale"), show_alert=True)
        return
    picked = next((r for r in results if r["id"] == vid), None)
    if not picked:
        await call.answer(t(lang, "yt_no_results"), show_alert=True)
        return

    progress = await call.message.edit_text(t(lang, "yt_progress_title") + "\n\n▓░░░░░░░░░ 0%")

    async def _bar_callback(pct: int) -> None:
        """Update the progress message — currently the LuxSaver bot doesn't
        emit percentage events, so we animate a 5s-then-finish sweep."""
        # We do simple visual updates while waiting.
        pass

    await state.set_state("yt:downloading")

    try:
        result = await luxsaver.download_audio(picked["url"], call.from_user.id)
    except TimeoutError:
        await progress.edit_text(t(lang, "yt_err_timeout"),
                                 reply_markup=_back(lang))
        await state.clear()
        await call.answer()
        return
    except Exception as e:
        await progress.edit_text(
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    if not result.file_bytes:
        await progress.edit_text(t(lang, "yt_err_empty"),
                                 reply_markup=_back(lang))
        await state.clear()
        await call.answer()
        return

    await state.update_data(
        yt_file_bytes=result.file_bytes,
        yt_file_name=result.file_name,
        yt_mime=result.mime_type,
        yt_thumb_bytes=result.thumb_bytes,
        yt_title_raw=result.title,
        yt_artist_raw=result.artist,
        yt_url=picked["url"],
    )
    await state.set_state("yt:done")

    try:
        await bot.send_audio(
            chat_id=call.from_user.id,
            audio=types.BufferedInputFile(result.file_bytes,
                                          filename=result.file_name),
            title=result.title,
            performer=result.artist,
            thumbnail=(
                types.BufferedInputFile(result.thumb_bytes, filename="cover.jpg")
                if result.thumb_bytes else None
            ),
        )
    except Exception as e:
        await progress.edit_text(
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    await progress.edit_text(
        t(lang, "yt_done").format(title=result.title, artist=result.artist),
        reply_markup=yt_done_keyboard(lang),
    )
    await call.answer()


def _back(lang: str):
    from bot.handlers.ui import home_keyboard
    return home_keyboard(lang)


# ── "Save to playlist" from YT flow ────────────────────

@router.callback_query(lambda c: c.data == "yt:save")
async def yt_save(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    if await state.get_state() != "yt:done":
        await call.message.edit_text(t(lang, "stale"))
        await call.answer()
        return

    file_bytes: bytes = data.get("yt_file_bytes", b"")
    file_name: str = data.get("yt_file_name", "track.mp3")
    thumb_bytes = data.get("yt_thumb_bytes")
    title = data.get("yt_title_raw", "—")
    artist = data.get("yt_artist_raw", "—")

    if not file_bytes:
        await call.message.edit_text(t(lang, "yt_err_empty"),
                                     reply_markup=main_menu_keyboard(lang))
        await state.clear()
        await call.answer()
        return

    sent = await bot.send_audio(
        chat_id=call.from_user.id,
        audio=types.BufferedInputFile(file_bytes, filename=file_name),
        title=title,
        performer=artist,
        thumbnail=(
            types.BufferedInputFile(thumb_bytes, filename="cover.jpg")
            if thumb_bytes else None
        ),
    )

    await mongo.append_song(call.from_user.id, {
        "title": title,
        "artist": artist,
        "original_name": file_name,
        "audio_bytes_size": len(file_bytes),
        "file_id": sent.audio.file_id if sent.audio else "",
    })

    await call.message.edit_text(
        t(lang, "yt_added").format(title=title, artist=artist),
        reply_markup=main_menu_keyboard(lang),
    )
    await state.clear()
    await call.answer(t(lang, "ok"))


# ── "Edit" → переключаемся в AddSong FSM ───────────────

@router.callback_query(lambda c: c.data == "yt:edit")
async def yt_edit(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    if await state.get_state() != "yt:done":
        await call.message.edit_text(t(lang, "stale"))
        await call.answer()
        return
    data = await state.get_data()
    await state.clear()
    await state.set_state(AddSong.title_input)
    await state.update_data(
        title_raw=data.get("yt_title_raw", ""),
        artist_raw=data.get("yt_artist_raw", ""),
        yt_file_bytes=data.get("yt_file_bytes"),
        yt_file_name=data.get("yt_file_name"),
        yt_thumb_bytes=data.get("yt_thumb_bytes"),
    )
    from bot.handlers.addsong import _sample_preview
    await call.message.edit_text(_sample_preview(data.get("yt_title_raw", ""), lang))
    await call.answer()


# ── "Re-download" / "Cancel" ───────────────────────────

@router.callback_query(lambda c: c.data == "yt:redownload")
async def yt_redownload(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    url = data.get("yt_url")
    if not url:
        await call.message.edit_text(t(lang, "stale"),
                                     reply_markup=main_menu_keyboard(lang))
        await state.clear()
        await call.answer()
        return
    await state.set_state("yt:downloading")
    progress = await call.message.edit_text(t(lang, "yt_progress_title"))
    try:
        result = await luxsaver.download_audio(url, call.from_user.id)
    except Exception as e:
        await progress.edit_text(
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=main_menu_keyboard(lang),
        )
        await state.clear()
        await call.answer()
        return

    await state.update_data(
        yt_file_bytes=result.file_bytes,
        yt_file_name=result.file_name,
        yt_mime=result.mime_type,
        yt_thumb_bytes=result.thumb_bytes,
        yt_title_raw=result.title,
        yt_artist_raw=result.artist,
        yt_url=url,
    )
    await state.set_state("yt:done")
    await progress.edit_text(
        t(lang, "yt_done").format(title=result.title, artist=result.artist),
        reply_markup=yt_done_keyboard(lang),
    )
    await call.answer()


@router.callback_query(lambda c: c.data == "yt:cancel")
async def yt_cancel(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.clear()
    await call.message.edit_text(_welcome(lang),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data == "yt:more")
async def yt_more(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state("yt:waiting_query")
    await call.message.edit_text(t(lang, "yt_ask_query"),
                                 reply_markup=cancel_keyboard(lang))
    await call.answer()


def _welcome(lang: str) -> str:
    return t(lang, "intro")
