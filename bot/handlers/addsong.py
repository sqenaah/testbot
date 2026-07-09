"""Add-song flow: receive audio → title font → artist font → photo → confirm."""
from __future__ import annotations

import io
from typing import Optional

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import fonts, id3_editor, mongo
from bot.core.states import AddSong
from bot.handlers.ui import (
    cancel_keyboard,
    confirm_keyboard,
    main_menu_keyboard,
)
from bot.texts import t

router = Router(name="addsong")


def _sample_preview(text: str, lang: str) -> str:
    head = t(lang, "font_header")
    foot = t(lang, "font_footer")
    return fonts.font_menu(text, head, foot)


@router.message(Command("addsong"))
async def cmd_addsong(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    await state.set_state(AddSong.waiting_audio)
    await message.answer(t(lang, "addsong"), reply_markup=cancel_keyboard(lang))


async def _safe_get_user_lang(user_id: int) -> str:
    return await mongo.get_lang(user_id)


def _fmt_duration(seconds) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return ""
    s = int(seconds)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02}:{s:02}"
    return f"{m}:{s:02}"


def _fmt_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


@router.message(AddSong.waiting_audio, F.audio | F.voice)
async def receive_audio(message: types.Message, state: FSMContext, bot: Bot):
    lang = await _safe_get_user_lang(message.from_user.id)
    audio = message.audio or message.voice

    if audio.file_size and audio.file_size > 50 * 1024 * 1024:
        await message.answer(t(lang, "audio_too_big").format(size=_fmt_size(audio.file_size)))
        return

    duration = _fmt_duration(getattr(audio, "duration", 0))
    title = (
        t(lang, "audio_received").format(
            i_name=getattr(audio, "title", None) or getattr(audio, "file_name", "track"),
            duration=duration,
        )
        if duration else
        t(lang, "audio_received_unknown_duration").format(
            i_name=getattr(audio, "title", None) or getattr(audio, "file_name", "track"),
        )
    )

    await state.update_data(
        file_id=audio.file_id,
        file_name=getattr(audio, "file_name", None) or f"{message.from_user.id}.mp3",
    )
    await state.set_state(AddSong.title_input)
    await message.answer(title)


@router.message(AddSong.title_input)
async def receive_title(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    title = (message.text or "").strip()
    if not title:
        await message.answer(t(lang, "ask_title"))
        return

    await state.update_data(title_raw=title)
    await state.set_state(AddSong.title_font)
    await message.answer(_sample_preview(title, lang))


@router.message(AddSong.title_font)
async def receive_title_font(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    text = (message.text or "").strip()

    data = await state.get_data()
    raw = data.get("title_raw", "")
    if not text.isdigit() or not (1 <= int(text) <= 10):
        await message.answer(t(lang, "invalid_font"))
        return

    chosen = int(text)
    await state.update_data(
        title=fonts.apply_font(raw, chosen) if chosen != 1 else raw,
        title_font_num=chosen,
    )
    await state.set_state(AddSong.artist_input)
    await message.answer(t(lang, "ask_artist"))


@router.message(AddSong.artist_input)
async def receive_artist(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    artist = (message.text or "").strip()
    if not artist:
        await message.answer(t(lang, "ask_artist"))
        return

    await state.update_data(artist_raw=artist)
    await state.set_state(AddSong.artist_font)
    await message.answer(_sample_preview(artist, lang))


@router.message(AddSong.artist_font)
async def receive_artist_font(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    text = (message.text or "").strip()

    data = await state.get_data()
    raw = data.get("artist_raw", "")
    if not text.isdigit() or not (1 <= int(text) <= 10):
        await message.answer(t(lang, "invalid_font"))
        return

    chosen = int(text)
    await state.update_data(
        artist=fonts.apply_font(raw, chosen) if chosen != 1 else raw,
        artist_font_num=chosen,
    )
    await state.set_state(AddSong.photo)
    await message.answer(t(lang, "ask_photo"))


@router.message(AddSong.photo, F.photo)
async def receive_photo(message: types.Message, state: FSMContext, bot: Bot):
    user_id = message.from_user.id
    lang = await _safe_get_user_lang(user_id)
    data = await state.get_data()

    title = data.get("title")
    artist = data.get("artist")
    if not title or not artist:
        await message.answer(t(lang, "stale"))
        await state.clear()
        return

    # download the photo into bytes
    photo = message.photo[-1]
    file_info = await bot.get_file(photo.file_id)
    buf = io.BytesIO()
    await bot.download_file(file_info.file_path, buf)
    cover_bytes = buf.getvalue()

    # download the original audio into bytes
    audio_buf = io.BytesIO()
    audio_info = await bot.get_file(data["file_id"])
    await bot.download_file(audio_info.file_path, audio_buf)
    audio_bytes = audio_buf.getvalue()

    # write the bytes into an in-memory MP3 object and tag it
    try:
        id3_editor.apply_tags_to_bytes(audio_bytes, title, artist, cover_bytes)
    except Exception:
        pass

    if await mongo.has_song(user_id, title, artist):
        await message.answer(t(lang, "duplicate").format(title=title, artist=artist))
        await state.clear()
        return

    # upload the audio bytes back to Telegram so we get a stable file_id
    doc_buf = io.BytesIO(audio_bytes)
    doc_buf.name = data.get("file_name", "track.mp3")
    sent = await message.answer_audio(
        audio=types.BufferedInputFile(audio_bytes, filename=doc_buf.name),
        title=title,
        performer=artist,
        thumbnail=types.BufferedInputFile(cover_bytes, filename="cover.jpg"),
    )

    await mongo.append_song(user_id, {
        "title": title,
        "artist": artist,
        "original_name": doc_buf.name,
        "audio_bytes_size": len(audio_bytes),
        "cover_bytes_size": len(cover_bytes),
        "file_id": sent.audio.file_id if sent.audio else "",
    })
    await state.clear()

    await message.answer(
        t(lang, "song_saved").format(title=title, artist=artist),
        reply_markup=main_menu_keyboard(lang),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("menu:addsong"))
async def menu_addsong(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state(AddSong.waiting_audio)
    await call.message.edit_text(t(lang, "addsong"), reply_markup=cancel_keyboard(lang))
    await call.answer()
