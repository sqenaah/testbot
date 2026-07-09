"""Add-song flow: receive audio → title → artist → photo → save.

The flow exposes a pair of skip-buttons under every prompt so the user
can either leave the field empty or keep whatever metadata already exists
in the uploaded audio / Telegram attachment.
"""
from __future__ import annotations

import io
from typing import Optional

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import fonts, id3_editor, mongo
from bot.core.states import AddSong
from bot.handlers.playlist import record_edit
from bot.handlers.ui import (
    cancel_keyboard,
    empty_keep_keyboard,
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
    await state.clear()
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


def _original_title(audio) -> str:
    """Best-effort original title from a Telegram Audio attachment."""
    return (
        getattr(audio, "title", None)
        or getattr(audio, "file_name", None)
        or ""
    )


def _original_artist(audio) -> str:
    return getattr(audio, "performer", None) or ""


# ── 1. Receive audio file ───────────────────────────────

@router.message(AddSong.waiting_audio, F.audio | F.voice | F.document)
async def receive_audio(message: types.Message, state: FSMContext, bot: Bot):
    lang = await _safe_get_user_lang(message.from_user.id)

    # Accept Telegram Audio, Voice, or a generic audio Document.
    audio = message.audio or message.voice or message.document
    if audio is None:
        return

    # Reject obviously non-audio documents (images, archives).
    if message.document is not None:
        mime = (getattr(audio, "mime_type", "") or "").lower()
        if not mime.startswith("audio/"):
            await message.answer(t(lang, "addsong"))
            return

    if audio.file_size and audio.file_size > 50 * 1024 * 1024:
        await message.answer(t(lang, "audio_too_big").format(size=_fmt_size(audio.file_size)))
        return

    duration = _fmt_duration(getattr(audio, "duration", 0))
    name = _original_title(audio) or "track"
    if duration:
        ack = t(lang, "audio_received").format(i_name=name, duration=duration)
    else:
        ack = t(lang, "audio_received_unknown_duration").format(i_name=name)

    await state.update_data(
        file_id=audio.file_id,
        file_name=getattr(audio, "file_name", None) or f"{message.from_user.id}.mp3",
        # Snapshot the original metadata so "keep as-is" can restore it.
        orig_title=_original_title(audio),
        orig_artist=_original_artist(audio),
    )
    await state.set_state(AddSong.title_input)
    await message.answer(ack)
    await message.answer(t(lang, "ask_title"),
                         reply_markup=empty_keep_keyboard(lang, "title"))


# ── 1b. Catch-all: any audio without an active state ─────
#
# When the user simply forwards a song or sends a voice message without
# pressing ➕ Add first, we want the bot to behave as if they HAD pressed
# the button. This handler runs only when no other state is active and
# only on audio-shaped messages. It clears any unrelated state, then sets
# AddSong.waiting_audio and re-dispatches the same payload into the
# state-bound handler via a tiny inline branch.
#
# Why an inline branch (not a re-send): re-sending the same Telegram
# media would require re-downloading the file, doubling the bandwidth
# and risking a 'message is too old' error. Instead we just call the
# same receive_audio() body with state already pre-set.

@router.message(F.audio | F.voice | F.document)
async def catch_all_audio(message: types.Message, state: FSMContext, bot: Bot):
    # Ignore if we're already inside a meaningful state — other handlers
    # (e.g. the YouTube flow) own the message in that case.
    cur = await state.get_state()
    if cur is not None:
        return

    audio = message.audio or message.voice or message.document
    if audio is None:
        return

    # Reject obviously non-audio documents (images, archives).
    if message.document is not None:
        mime = (getattr(audio, "mime_type", "") or "").lower()
        if not mime.startswith("audio/"):
            return

    if audio.file_size and audio.file_size > 50 * 1024 * 1024:
        lang = await _safe_get_user_lang(message.from_user.id)
        await message.answer(t(lang, "audio_too_big").format(
            size=_fmt_size(audio.file_size)
        ))
        return

    # Switch into the AddSong flow and let the state-bound handler do the
    # rest of the work (ack message, title prompt, etc.).
    await state.set_state(AddSong.waiting_audio)
    await receive_audio(message, state, bot)


# ── 2a. Title: text input ───────────────────────────────

@router.message(AddSong.title_input)
async def receive_title(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    title = (message.text or "").strip()
    if not title:
        await message.answer(t(lang, "ask_title"),
                             reply_markup=empty_keep_keyboard(lang, "title"))
        return

    await state.update_data(title_raw=title)
    await state.set_state(AddSong.title_font)
    await message.answer(_sample_preview(title, lang))


# ── 2b. Title font ──────────────────────────────────────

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
    await message.answer(t(lang, "ask_artist"),
                         reply_markup=empty_keep_keyboard(lang, "artist"))


# ── 3a. Artist: text input ──────────────────────────────

@router.message(AddSong.artist_input)
async def receive_artist(message: types.Message, state: FSMContext):
    lang = await _safe_get_user_lang(message.from_user.id)
    artist = (message.text or "").strip()
    if not artist:
        await message.answer(t(lang, "ask_artist"),
                             reply_markup=empty_keep_keyboard(lang, "artist"))
        return

    await state.update_data(artist_raw=artist)
    await state.set_state(AddSong.artist_font)
    await message.answer(_sample_preview(artist, lang))


# ── 3b. Artist font ─────────────────────────────────────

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
    await message.answer(t(lang, "ask_photo"),
                         reply_markup=empty_keep_keyboard(lang, "photo"))


# ── 4. Photo input (image, OR document-as-image, OR skip button) ──

@router.message(AddSong.photo, F.photo | F.document)
async def receive_photo(message: types.Message, state: FSMContext, bot: Bot):
    cover_bytes = await _download_any_image(message, bot)
    if cover_bytes is None:
        return
    await _finalize_with_cover(message, state, cover_bytes)


async def _download_any_image(message: types.Message, bot: Bot) -> Optional[bytes]:
    """Pull image bytes whether the user sent a compressed photo OR a
    document-image (uncompressed, original quality). Returns None if the
    document isn't a recognised image format.
    """
    if message.photo:
        photo = message.photo[-1]
        file_info = await bot.get_file(photo.file_id)
        buf = io.BytesIO()
        await bot.download_file(file_info.file_path, buf)
        return buf.getvalue()

    if message.document:
        doc = message.document
        mime = (getattr(doc, "mime_type", "") or "").lower()
        if not mime.startswith("image/"):
            return None
        file_info = await bot.get_file(doc.file_id)
        buf = io.BytesIO()
        await bot.download_file(file_info.file_path, buf)
        return buf.getvalue()

    return None


async def _finalize_with_cover(message: types.Message, state: FSMContext, cover_bytes: bytes):
    user_id = message.from_user.id
    lang = await _safe_get_user_lang(user_id)
    data = await state.get_data()

    title = data.get("title")
    artist = data.get("artist")
    if title is None or artist is None:
        await message.answer(t(lang, "stale"))
        await state.clear()
        return

    await _save_song(user_id, lang, data, title, artist, cover_bytes, message, state)


# ── 5. Skip-buttons for title / artist / photo ──────────

@router.callback_query(lambda c: c.data and c.data.startswith("edit:skip:"))
async def skip_field(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    """Handle 'empty' / 'keep' buttons for every prompt field."""
    user_id = call.from_user.id
    lang = await _safe_get_user_lang(user_id)
    parts = (call.data or "").split(":")
    # shape: ['edit', 'skip', 'empty'|'keep', 'title'|'artist'|'photo']
    if len(parts) != 4:
        await call.answer("⚠️", show_alert=True)
        return
    _, _, action, field = parts
    if field not in ("title", "artist", "photo"):
        await call.answer("⚠️", show_alert=True)
        return

    data = await state.get_data()
    cur_state = await state.get_state()

    if field == "title":
        await _skip_title(call, state, lang, data, cur_state, action)
    elif field == "artist":
        await _skip_artist(call, state, lang, data, cur_state, action)
    else:  # photo
        await _skip_photo(call, state, lang, data, cur_state, action, bot)


# ── helpers per field ───────────────────────────────────

async def _skip_title(call, state, lang, data, cur_state, action):
    if cur_state != AddSong.title_input.state:
        await call.answer(t(lang, "stale"), show_alert=True)
        return
    if action == "empty":
        await state.update_data(title="", title_font_num=1)
        await call.message.edit_text(t(lang, "title_empty"))
        await state.set_state(AddSong.artist_input)
        await call.message.answer(t(lang, "ask_artist"),
                                  reply_markup=empty_keep_keyboard(lang, "artist"))
    else:  # keep
        orig = (data.get("orig_title") or "").strip() or "—"
        await state.update_data(title=orig, title_font_num=1)
        await call.message.edit_text(t(lang, "title_kept").format(value=orig))
        await state.set_state(AddSong.artist_input)
        await call.message.answer(t(lang, "ask_artist"),
                                  reply_markup=empty_keep_keyboard(lang, "artist"))
    await call.answer()


async def _skip_artist(call, state, lang, data, cur_state, action):
    if cur_state != AddSong.artist_input.state:
        await call.answer(t(lang, "stale"), show_alert=True)
        return
    if action == "empty":
        await state.update_data(artist="", artist_font_num=1)
        await call.message.edit_text(t(lang, "artist_empty"))
        await state.set_state(AddSong.photo)
        await call.message.answer(t(lang, "ask_photo"),
                                  reply_markup=empty_keep_keyboard(lang, "photo"))
    else:  # keep
        orig = (data.get("orig_artist") or "").strip() or "—"
        await state.update_data(artist=orig, artist_font_num=1)
        await call.message.edit_text(t(lang, "artist_kept").format(value=orig))
        await state.set_state(AddSong.photo)
        await call.message.answer(t(lang, "ask_photo"),
                                  reply_markup=empty_keep_keyboard(lang, "photo"))
    await call.answer()


async def _skip_photo(call, state, lang, data, cur_state, action, bot):
    if cur_state != AddSong.photo.state:
        await call.answer(t(lang, "stale"), show_alert=True)
        return
    title = data.get("title")
    artist = data.get("artist")
    if title is None or artist is None:
        await call.message.edit_text(t(lang, "stale"))
        await state.clear()
        await call.answer()
        return

    if action == "empty":
        await call.message.edit_text(t(lang, "photo_empty"))
        await _save_song(call.from_user.id, lang, data, title, artist, b"", call.message, state,
                         via_callback=True)
    else:  # keep
        # Use whatever cover thumbnail Telegram already had on the audio,
        # so the saved song keeps its original artwork.
        await call.message.edit_text(t(lang, "photo_kept"))
        try:
            thumb = await _grab_existing_thumb(call.bot, data.get("file_id"))
        except Exception:
            thumb = None
        await _save_song(call.from_user.id, lang, data, title, artist, thumb or b"",
                         call.message, state, via_callback=True)
    await call.answer()


async def _grab_existing_thumb(bot: Bot, file_id: Optional[str]) -> Optional[bytes]:
    """Try to fetch the cover that Telegram already stored on the original
    audio file (works for properly tagged Telegram Audio attachments)."""
    if not file_id:
        return None
    try:
        file = await bot.get_file(file_id)
        buf = io.BytesIO()
        await bot.download_file(file.file_path, buf)
        return buf.getvalue()
    except Exception:
        return None


# ── 6. Final save ───────────────────────────────────────

async def _save_song(
    user_id: int,
    lang: str,
    data: dict,
    title: str,
    artist: str,
    cover_bytes: bytes,
    target_msg: types.Message,
    state: FSMContext,
    *,
    via_callback: bool = False,
):
    # download the original audio into bytes
    try:
        audio_buf = io.BytesIO()
        audio_info = await target_msg.bot.get_file(data["file_id"])
        await target_msg.bot.download_file(audio_info.file_path, audio_buf)
        audio_bytes = audio_buf.getvalue()
    except Exception:
        if via_callback:
            await target_msg.answer(t(lang, "stale"))
        else:
            await target_msg.answer(t(lang, "stale"))
        await state.clear()
        return

    # Rewrite ID3 only if we actually have a title/artist AND a cover to
    # embed. If the user kept everything 'as-is' or chose 'empty', we leave
    # the file bytes alone (the original file is preserved verbatim).
    has_title = bool(title and title != "—")
    has_artist = bool(artist and artist != "—")
    if has_title and has_artist and cover_bytes:
        try:
            audio_bytes = id3_editor.apply_tags_to_bytes(
                audio_bytes, title, artist, cover_bytes
            )
        except Exception:
            pass

    # dup check (only when both fields are non-empty so we don't dedupe on "" )
    if has_title and has_artist and await mongo.has_song(user_id, title, artist):
        await target_msg.answer(
            t(lang, "duplicate").format(title=title, artist=artist),
            reply_markup=main_menu_keyboard(lang),
        )
        await state.clear()
        return

    # Upload back to Telegram so we get a stable file_id.
    file_name = data.get("file_name", "track.mp3")
    doc_buf = io.BytesIO(audio_bytes)
    doc_buf.name = file_name
    audio_payload = types.BufferedInputFile(audio_bytes, filename=file_name)

    send_kwargs = dict(audio=audio_payload)
    if has_title:
        send_kwargs["title"] = title
    if has_artist:
        send_kwargs["performer"] = artist
    if cover_bytes:
        send_kwargs["thumbnail"] = types.BufferedInputFile(
            cover_bytes, filename="cover.jpg"
        )

    try:
        sent = await target_msg.bot.send_audio(
            chat_id=user_id, **send_kwargs
        )
    except Exception:
        # aiogram rejects payloads that aren't real audio; fall back to doc.
        sent = await target_msg.bot.send_document(
            chat_id=user_id,
            document=audio_payload,
            thumbnail=types.BufferedInputFile(cover_bytes, filename="cover.jpg")
            if cover_bytes else None,
        )

    new_id = (sent.audio.file_id if sent and getattr(sent, "audio", None)
              else (sent.document.file_id if sent and getattr(sent, "document", None) else ""))

    await mongo.append_song(user_id, {
        "title": title or "—",
        "artist": artist or "—",
        "original_name": file_name,
        "audio_bytes_size": len(audio_bytes),
        "cover_bytes_size": len(cover_bytes) if cover_bytes else 0,
        "file_id": new_id,
    })
    record_edit()
    await state.clear()

    await target_msg.answer(
        t(lang, "song_saved").format(
            title=title or "—", artist=artist or "—"
        ),
        reply_markup=main_menu_keyboard(lang),
    )


# ── 7. Menu callback ────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("menu:addsong"))
async def menu_addsong(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.clear()
    await state.set_state(AddSong.waiting_audio)
    await call.message.edit_text(t(lang, "addsong"), reply_markup=cancel_keyboard(lang))
    await call.answer()