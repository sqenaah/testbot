"""Add-song flow: receive audio → title → artist → photo → preview + buttons.

After the user finishes title/artist/photo we DON'T auto-save to the
playlist. Instead we send the finished track as a single Telegram audio
message (player + cover) WITH two inline buttons underneath:

  ➕ Add to my Playlist   — persists the song to Mongo
  ✏️ Edit                — re-opens the title/artist/photo flow

This matches the user's request: 'bot should not add it automatically;
instead show two buttons under the song'.

Design notes
------------
* The original Telegram audio's thumbnail is downloaded ONCE at receive
  time and stashed in FSM state. When the user later picks ♾️ Keep as-is
  for the cover, we reuse those bytes — no white thumbnail, no broken
  re-fetch.
* The final audio message carries a `reply_markup` directly (aiogram
  supports this for send_audio / send_document). The buttons live on the
  audio message itself, not on a separate text bubble.
* Each button click operates on the song that was last sent for the
  user. The state stores a small "pending song" envelope.
"""
from __future__ import annotations

import io
import hashlib
from mutagen import File as MutagenFile
from typing import Optional

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import fonts, id3_editor, mongo
from bot.core.states import AddSong
from bot.handlers.playlist import record_edit
from bot.handlers.ui import (
    add_or_edit_keyboard,
    add_or_edit_keyboard_with_share,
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
    await message.answer(t(lang, "addsong"), reply_markup=cancel_keyboard(lang, with_close=True))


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


async def _fetch_telegram_thumb(bot: Bot, file_id: str) -> Optional[bytes]:
    """Best-effort download of a Telegram audio file's thumbnail.

    Telegram Audio objects expose a ``thumbnail`` field that's a
    ``PhotoSize``. We can't re-fetch it via ``get_file(file_id)`` because
    that file_id refers to the *audio*, not to the cover photo. So we
    only return bytes that we already captured at receive time (see
    ``_capture_audio_thumb``). The function is a no-op fallback kept for
    API symmetry.
    """
    return None


async def _capture_audio_thumb(bot: Bot, audio) -> Optional[bytes]:
    """Download the cover photo of a Telegram Audio attachment.

    Telegram attaches the cover as a ``PhotoSize`` inside ``audio.thumb``
    (or ``audio.thumbs``). The file_id of that photo can be re-fetched via
    ``bot.download_file`` *if* you have a file_path — and we get that from
    ``bot.get_file(thumb.file_id)``. This is the only way to recover the
    original cover; if the audio was a generic ``Document`` with no
    thumbnail, we return None and the user must upload a cover manually.
    """
    if audio is None:
        return None
    # Try the modern thumbs[] first, then the legacy thumb field.
    thumbs = []
    if getattr(audio, "thumbs", None):
        thumbs = list(audio.thumbs) or []
    elif getattr(audio, "thumb", None):
        thumbs = [audio.thumb]
    if not thumbs:
        return None
    # Pick the biggest thumb.
    thumb = max(thumbs, key=lambda t: getattr(t, "file_size", 0) or 0)
    file_id = getattr(thumb, "file_id", None)
    if not file_id:
        return None
    try:
        file_info = await bot.get_file(file_id)
        if not file_info.file_path:
            return None
        buf = io.BytesIO()
        await bot.download_file(file_info.file_path, buf)
        return buf.getvalue() or None
    except Exception:
        return None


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

    # Capture the original cover (if Telegram already had one on the
    # Audio object) so ♾️ Keep as-is on the photo step can reuse it.
    orig_cover = await _capture_audio_thumb(bot, audio)

    await state.update_data(
        file_id=audio.file_id,
        file_name=getattr(audio, "file_name", None) or f"{message.from_user.id}.mp3",
        # Snapshot the original metadata so "keep as-is" can restore it.
        orig_title=_original_title(audio),
        orig_artist=_original_artist(audio),
        # Stored cover bytes (from the original Telegram attachment, if any).
        orig_cover=orig_cover,
    )
    await state.set_state(AddSong.title_input)
    await message.answer(ack)
    await message.answer(t(lang, "ask_title"),
                         reply_markup=empty_keep_keyboard(lang, "title"))


# ── 1b. Catch-all: any audio without an active state ─────

@router.message(F.audio | F.voice | F.document)
async def catch_all_audio(message: types.Message, state: FSMContext, bot: Bot):
    # Ignore if we're already inside a meaningful state — other handlers
    # own the message in that case.
    cur = await state.get_state()
    if cur is not None:
        return

    audio = message.audio or message.voice or message.document
    if audio is None:
        return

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

    # We're not inside an add-song flow. If the incoming Telegram
    # attachment already carries title/artist/thumbnail metadata, send
    # an immediate preview with action buttons so the user can Save or
    # Edit right away. Otherwise fall back to the normal interactive
    # add-song flow.
    audio = message.audio or message.voice or message.document
    # Capture possible thumbnail and original metadata and stash in
    # state so later edits can reuse them.
    orig_cover = await _capture_audio_thumb(bot, audio)
    await state.update_data(
        file_id=audio.file_id,
        file_name=getattr(audio, "file_name", None) or f"{message.from_user.id}.mp3",
        orig_title=_original_title(audio),
        orig_artist=_original_artist(audio),
        orig_cover=orig_cover,
    )

    # If the attachment already contains a title or artist, show the
    # preview immediately. Use '—' for empty fields so the preview
    # logic treats them as intentionally empty.
    title = (getattr(audio, "title", None) or _original_title(audio) or "").strip()
    artist = (getattr(audio, "performer", None) or _original_artist(audio) or "").strip()
    if title or artist or orig_cover:
        # Use '—' for missing but presentable values to make UI stable.
        title_send = title or "—"
        artist_send = artist or "—"
        await state.set_state(AddSong.waiting_audio)
        await _send_preview(
            message.from_user.id,
            await _safe_get_user_lang(message.from_user.id),
            await state.get_data(),
            title_send,
            artist_send,
            orig_cover or b"",
            bot=bot,
            ack_target=message,
            state=state,
            via_callback=False,
        )
        return

    # No metadata present — fall back to interactive flow.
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


async def _finalize_with_cover(
    message: types.Message,
    state: FSMContext,
    cover_bytes: bytes,
    *,
    via_callback: bool = False,
):
    user_id = message.from_user.id
    lang = await _safe_get_user_lang(user_id)
    data = await state.get_data()

    title = data.get("title")
    artist = data.get("artist")
    if title is None or artist is None:
        await message.answer(t(lang, "stale"))
        await state.clear()
        return

    # Same code path as the skip-button variants, but with user-supplied
    # cover bytes. We pass message=message so any answer goes to the user.
    await _send_preview(user_id, lang, data, title, artist, cover_bytes,
                        bot=message.bot, ack_target=message, state=state,
                        via_callback=via_callback)


# ── 5. Skip-buttons for title / artist / photo ──────────

@router.callback_query(lambda c: c.data and c.data.startswith("edit:skip:"))
async def skip_field(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    user_id = call.from_user.id
    lang = await _safe_get_user_lang(user_id)
    parts = (call.data or "").split(":")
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
    else:
        await _skip_photo(call, state, lang, data, cur_state, action, bot)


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
    else:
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
    else:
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
        await _send_preview(
            call.from_user.id, lang, data, title, artist, b"",
            bot=bot, ack_target=call.message, state=state, via_callback=True,
        )
    else:
        await call.message.edit_text(t(lang, "photo_kept"))
        # Prefer the cover we captured at receive time, fall back to
        # whatever is in state.
        cover = data.get("orig_cover") or b""
        await _send_preview(
            call.from_user.id, lang, data, title, artist, cover,
            bot=bot, ack_target=call.message, state=state, via_callback=True,
        )
    await call.answer()


# ── 6. Build & send the preview audio WITH inline buttons ───

async def _send_preview(
    user_id: int,
    lang: str,
    data: dict,
    title: str,
    artist: str,
    cover_bytes: bytes,
    *,
    bot: Bot,
    ack_target: types.Message,
    state: FSMContext,
    via_callback: bool = False,
):
    """Build the final audio payload and send it with the add/edit buttons.

    Steps:
      1. Download the original audio bytes.
      2. If we have title/artist/cover, rewrite ID3 tags.
      3. send_audio (with reply_markup=AddOrEdit keyboard) so the user
         gets a single message that is BOTH the player AND the action
         menu. No extra text bubble.
      4. Remember the new file_id in FSM state so subsequent
         `add:confirm` / `add:edit` callbacks can re-use it.
    """
    # 1) Download original audio bytes.
    try:
        audio_buf = io.BytesIO()
        audio_info = await bot.get_file(data["file_id"])
        await bot.download_file(audio_info.file_path, audio_buf)
        audio_bytes = audio_buf.getvalue()
        if not audio_bytes:
            raise RuntimeError("empty audio bytes")
        # Compute simple fingerprint (SHA256 of bytes) for deduplication.
        fingerprint = hashlib.sha256(audio_bytes).hexdigest()
        audio_bytes_size = len(audio_bytes)
        # Try to extract duration and bitrate using mutagen.
        duration_sec = None
        bitrate = None
        try:
            m = MutagenFile(io.BytesIO(audio_bytes))
            if m and getattr(m, "info", None):
                duration_sec = int(getattr(m.info, "length", 0) or 0)
                bitrate = int(getattr(m.info, "bitrate", 0) or 0)
        except Exception:
            duration_sec = None
    except Exception:
        await ack_target.answer(t(lang, "stale"))
        await state.clear()
        return

    # 2) Optional ID3 rewrite. Skip if the user left title/artist empty.
    has_title = bool(title and title != "—")
    has_artist = bool(artist and artist != "—")
    if has_title and has_artist and cover_bytes:
        try:
            audio_bytes = id3_editor.apply_tags_to_bytes(
                audio_bytes, title, artist, cover_bytes
            )
        except Exception:
            pass

    # 3) Re-upload as audio WITH reply_markup so the buttons sit on the
    #    player message itself.
    file_name = data.get("file_name", "track.mp3")
    audio_payload = types.BufferedInputFile(audio_bytes, filename=file_name)

    send_kwargs: dict = dict(audio=audio_payload)
    if has_title:
        send_kwargs["title"] = title
    if has_artist:
        send_kwargs["performer"] = artist
    if cover_bytes:
        send_kwargs["thumbnail"] = types.BufferedInputFile(
            cover_bytes, filename="cover.jpg"
        )

    kb = add_or_edit_keyboard_with_share(lang)

    try:
        sent = await bot.send_audio(
            chat_id=user_id, reply_markup=kb, **send_kwargs
        )
        new_id = sent.audio.file_id if sent and getattr(sent, "audio", None) else ""
    except Exception:
        # aiogram rejects payloads that aren't real audio; fall back to doc.
        sent = await bot.send_document(
            chat_id=user_id,
            document=audio_payload,
            reply_markup=kb,
            thumbnail=types.BufferedInputFile(cover_bytes, filename="cover.jpg")
            if cover_bytes else None,
        )
        new_id = (sent.document.file_id if sent and getattr(sent, "document", None) else "")

    # 4) Stash the pending song envelope in FSM state. The button
    #    handlers will use this for save / re-edit.
    pending = {
        "title": title or "—",
        "artist": artist or "—",
        "original_name": file_name,
        "file_id": new_id,
        "has_title": has_title,
        "has_artist": has_artist,
        "fingerprint": fingerprint,
        "audio_bytes_size": audio_bytes_size,
        "duration": duration_sec,
        "bitrate": bitrate,
    }
    await state.update_data(pending_song=pending)
    # We do NOT clear the state here — the add/edit buttons need it.
    # They will clear it on success / cancellation.
    await state.set_state(AddSong.confirm)


# ── 7. Buttons under the preview audio ──────────────────

@router.callback_query(
    lambda c: c.data in ("add:confirm", "add:edit", "add:cancel"),
    AddSong.confirm,
)
async def preview_buttons(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    lang = await _safe_get_user_lang(call.from_user.id)
    data = await state.get_data()
    pending = data.get("pending_song") or {}
    if not pending:
        await call.answer(t(lang, "stale"), show_alert=True)
        return

    if call.data == "add:confirm":
        # 1) Duplicate checks: prefer exact fingerprint match, then
        #    fallback to title+artist match if fingerprint isn't present.
        fp = pending.get("fingerprint")
        if fp and await mongo.has_fingerprint(call.from_user.id, fp):
            await call.message.edit_reply_markup(reply_markup=None)
            await call.message.answer(
                t(lang, "duplicate").format(
                    title=pending["title"], artist=pending["artist"]
                ),
                reply_markup=main_menu_keyboard(lang),
            )
            await state.clear()
            await call.answer()
            return

        if (pending.get("has_title") and pending.get("has_artist")
                and await mongo.has_song(
                    call.from_user.id, pending["title"], pending["artist"]
                )):
            await call.message.edit_reply_markup(reply_markup=None)
            await call.message.answer(
                t(lang, "duplicate").format(
                    title=pending["title"], artist=pending["artist"]
                ),
                reply_markup=main_menu_keyboard(lang),
            )
            await state.clear()
            await call.answer()
            return

        # 2) Persist to Mongo.
        await mongo.append_song(call.from_user.id, {
            "title": pending["title"],
            "artist": pending["artist"],
            "original_name": pending.get("original_name", "track.mp3"),
            "audio_bytes_size": pending.get("audio_bytes_size", 0),
            "file_id": pending.get("file_id", ""),
            "fingerprint": pending.get("fingerprint"),
            "duration": pending.get("duration"),
            "bitrate": pending.get("bitrate"),
        })
        record_edit()

        # 3) Strip the buttons from the audio message and confirm.
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await call.message.answer(
            t(lang, "song_saved").format(
                title=pending["title"], artist=pending["artist"]
            ),
            reply_markup=main_menu_keyboard(lang),
        )
        await state.clear()
        await call.answer(t(lang, "ok"))
        return

    if call.data == "add:edit":
        # Re-open the title/artist/photo flow with the previously chosen
        # values pre-loaded into raw fields. We keep file_id / cover in
        # state so the user can press ♾️ Keep as-is again and get the
        # same cover.
        await state.update_data(
            title_raw=pending["title"] if pending.get("has_title") else "",
            artist_raw=pending["artist"] if pending.get("has_artist") else "",
        )
        await state.set_state(AddSong.title_input)
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await call.message.answer(
            t(lang, "ask_title"),
            reply_markup=empty_keep_keyboard(lang, "title"),
        )
        await call.answer()
        return

    # add:cancel
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await call.message.answer(
        t(lang, "cancelled"),
        reply_markup=main_menu_keyboard(lang),
    )
    await state.clear()
    await call.answer()


# ── 8. Menu callback ────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("menu:addsong"))
async def menu_addsong(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.clear()
    await state.set_state(AddSong.waiting_audio)
    await call.message.edit_text(t(lang, "addsong"), reply_markup=cancel_keyboard(lang, with_close=True))
    await call.answer()
