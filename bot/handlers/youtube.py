"""YouTube → LuxSaver flow, rewritten on aiogram 3."""
from __future__ import annotations

import io
import re

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import luxsaver, mongo, youtube
from bot.core.states import AddSong
from bot.handlers.playlist import record_download, record_edit, record_search
from bot.handlers.ui import (
    cancel_keyboard,
    empty_keep_keyboard,
    main_menu_keyboard,
    yt_done_keyboard,
    yt_pick_keyboard,
)
from bot.texts import t

# Best-effort limit for send_audio on the Bot API.
_AUDIO_MAX_BYTES = 50 * 1024 * 1024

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

@router.message(F.text, lambda m: True)
async def universal_text(message: types.Message, state: FSMContext):
    """Catch-all for plain text input. Only runs when we are in the
    'yt:waiting_query' state — otherwise returns immediately so it never
    steals messages from other flows (e.g. addsong title input).
    """
    cur_state = await state.get_state()
    if cur_state != "yt:waiting_query":
        return  # not our concern; let aiogram try other routers / states

    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    query = (message.text or "").strip()
    if not query:
        await message.answer(t(lang, "yt_ask_query"))
        return

    msg = await message.answer(t(lang, "yt_searching"))

    try:
        results = await youtube.search_videos(query, max_results=6)
        record_search()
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

    await state.update_data(
        yt_results=[results, [r["id"] for r in results]],
        yt_channels={r["id"]: r.get("channel") for r in results},
    )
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
    channels = data.get("yt_channels", {}) or {}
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

    progress = await call.message.edit_text(t(lang, "yt_progress_title"))

    async def _bar_callback(pct: int) -> None:
        """Hook left in place in case LuxSaver emits progress events later."""
        pass

    await state.set_state("yt:downloading")

    try:
        # Pass the YouTube uploader name through so luxsaver can use it
        # as an artist fallback if the LuxSaver reply carries no caption.
        result = await luxsaver.download_audio(
            picked["url"],
            call.from_user.id,
            fallback_channel=picked.get("channel"),
        )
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
        yt_channel=channels.get(vid) or picked.get("channel"),
    )
    await state.set_state("yt:done")

    try:
        sent_first = await _send_audio_to_user(bot, call.from_user.id, result)
        record_download()
    except Exception as e:
        await progress.edit_text(
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    # Remember the file_id so subsequent Save doesn't re-encode the file.
    first_id = ""
    if sent_first is not None and getattr(sent_first, "audio", None):
        first_id = sent_first.audio.file_id
    await state.update_data(yt_sent_file_id=first_id)

    # The audio was already delivered to the user as a single
    # ``send_audio`` message (player + cover). Now show the action menu.
    await progress.edit_text(
        t(lang, "yt_done").format(
            title=result.title,
            artist=result.artist,
            duration=_fmt_dur(result.duration),
        ),
        reply_markup=yt_done_keyboard(lang),
    )
    await call.answer()


def _fmt_dur(seconds) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return ""
    s = int(seconds)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02}:{s:02}"
    return f"{m}:{s:02}"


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
    mime: str = data.get("yt_mime") or "audio/mpeg"
    title = data.get("yt_title_raw", "—")
    artist = data.get("yt_artist_raw", "—")

    if not file_bytes:
        await call.message.edit_text(t(lang, "yt_err_empty"),
                                     reply_markup=main_menu_keyboard(lang))
        await state.clear()
        await call.answer()
        return

    # Re-use the file_id that was already produced the first time we sent
    # the audio to the user. Re-sending the same bytes is wasteful and the
    # new upload might re-encode / strip metadata.
    cached_id = data.get("yt_sent_file_id") or ""
    if not cached_id:
        # Edge case: yt_pick failed to send and only stored bytes (no file_id
        # yet). Send once now and remember the id for future re-saves.
        result = luxsaver.AudioResult(
            file_bytes=file_bytes,
            title=title,
            artist=artist,
            file_name=file_name,
            thumb_bytes=thumb_bytes,
            mime_type=mime,
        )
        sent = await _send_audio_to_user(bot, call.from_user.id, result)
        cached_id = (sent.audio.file_id if sent and getattr(sent, "audio", None) else "")
        if cached_id:
            await state.update_data(yt_sent_file_id=cached_id)

    await mongo.append_song(call.from_user.id, {
        "title": title,
        "artist": artist,
        "original_name": file_name,
        "audio_bytes_size": len(file_bytes),
        "file_id": cached_id,
    })
    record_edit()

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
    # Carry over the audio bytes + original metadata so the user can keep
    # them via the 'keep as-is' skip buttons.
    await state.clear()
    await state.set_state(AddSong.title_input)
    await state.update_data(
        # Title prompt pre-fills with whatever LuxSaver caption parsed.
        orig_title=data.get("yt_title_raw", ""),
        orig_artist=data.get("yt_artist_raw", ""),
        file_id=data.get("yt_sent_file_id") or "",
        file_name=data.get("yt_file_name") or "track.mp3",
        yt_file_bytes=data.get("yt_file_bytes"),
        yt_file_name=data.get("yt_file_name"),
        yt_thumb_bytes=data.get("yt_thumb_bytes"),
    )
    await call.message.edit_text(t(lang, "ask_title"),
                                 reply_markup=empty_keep_keyboard(lang, "title"))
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
        data = await state.get_data()
        result = await luxsaver.download_audio(
            url,
            call.from_user.id,
            fallback_channel=data.get("yt_channel"),
        )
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

    # Try sending the freshly re-downloaded audio so the user gets a real
    # player, not just a stale message.
    try:
        await _send_audio_to_user(call.bot, call.from_user.id, result)
        record_download()
    except Exception:
        pass

    await progress.edit_text(
        t(lang, "yt_done").format(
            title=result.title,
            artist=result.artist,
            duration=_fmt_dur(result.duration),
        ),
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


async def _send_audio_to_user(bot: Bot, user_id: int, result: luxsaver.AudioResult):
    """Send the LuxSaver payload to the user, preserving the original file
    bytes verbatim (no re-encoding, no tag re-write).

    Behaviour:
      * If the payload is recognised as audio by mime AND fits within the
        Bot API audio upload limit, send via ``send_audio`` so it shows up
        as a proper audio track with the original title/performer (parsed
        from LuxSaver's caption) and original cover thumbnail. Crucially we
        pass ``title=`` and ``performer=`` so Telegram's player shows the
        real song name and author — we do NOT mutate the file bytes
        (no ID3 re-write happens here).
      * If it doesn't look like audio (rare: ogg/opus wrapped weirdly), is
        too large, or send_audio refuses it, fall back to ``send_document``
        with the original filename so the user still gets a downloadable
        file with its real extension.
    """
    payload = types.BufferedInputFile(result.file_bytes, filename=result.file_name)
    thumb = (
        types.BufferedInputFile(result.thumb_bytes, filename="cover.jpg")
        if result.thumb_bytes else None
    )

    looks_like_audio = bool(result.mime_type) and result.mime_type.startswith("audio/")
    has_meta = bool(result.title and result.title != "—") and bool(
        result.artist and result.artist != "—"
    )
    fits_audio = len(result.file_bytes) <= _AUDIO_MAX_BYTES

    # 1) Preferred path: send as audio with the original metadata + thumb.
    if looks_like_audio and fits_audio:
        try:
            kwargs = dict(audio=payload)
            if has_meta:
                kwargs["title"] = result.title
                kwargs["performer"] = result.artist
            if thumb:
                kwargs["thumbnail"] = thumb
            return await bot.send_audio(chat_id=user_id, **kwargs)
        except Exception:
            # aiogram rejects payloads that aren't real audio; fall through.
            pass

    # 2) Fallback: deliver the original file as a document so the user
    # still gets the bytes with the real filename + cover thumb.
    return await bot.send_document(
        chat_id=user_id,
        document=payload,
        thumbnail=thumb,
    )
