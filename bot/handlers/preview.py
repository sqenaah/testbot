"""Song preview & metadata editing flow.

After downloading/receiving audio:
1. Show preview with song data (title, artist, duration, size, cover)
2. Allow inline editing of title, artist, cover
3. Once saved, add to playlist

This replaces the old "immediate add" flow.
"""
from __future__ import annotations

import io

from aiogram import Router, F, Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.core import mongo, states, id3_editor
from bot.handlers.ui import song_preview_keyboard, main_menu_keyboard, empty_keep_keyboard
from bot.texts import t

router = Router(name="preview")


def _fmt_duration(seconds: int) -> str:
    """Format seconds to MM:SS or HH:MM:SS."""
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return "00:00"
    s = int(seconds)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02}:{s:02}"
    return f"{m}:{s:02}"


def _fmt_size(n: int) -> str:
    """Format bytes to human-readable size."""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def _build_preview_text(title: str, artist: str, duration: int, file_size: int) -> str:
    return (
        f"<b>🎵 Превью песни</b>\n\n"
        f"<b>📝 Название:</b> {title or '—'}\n"
        f"<b>🎤 Исполнитель:</b> {artist or '—'}\n"
        f"<b>⏱️ Длительность:</b> {_fmt_duration(duration)}\n"
        f"<b>💾 Размер:</b> {_fmt_size(file_size)}\n\n"
        f"<i>Нажмите на кнопку, чтобы отредактировать данные</i>"
    )


async def show_song_preview(
    bot: Bot,
    user_id: int,
    title: str,
    artist: str,
    duration: int,
    file_size: int,
    cover_bytes: bytes | None,
    state: FSMContext,
    lang: str,
    *,
    file_id: str | None = None,
    file_name: str = "track.mp3",
    audio_bytes: bytes | None = None,
) -> Message | None:
    """Show a rich song preview with editable metadata and action buttons."""
    if audio_bytes is None and file_id:
        try:
            file_info = await bot.get_file(file_id)
            buf = io.BytesIO()
            await bot.download_file(file_info.file_path, buf)
            audio_bytes = buf.getvalue() or None
        except Exception:
            audio_bytes = None

    preview_title = (title or "").strip() or "—"
    preview_artist = (artist or "").strip() or "—"
    preview_text = _build_preview_text(preview_title, preview_artist, duration, file_size)

    await state.update_data(
        preview_title=preview_title,
        preview_artist=preview_artist,
        preview_duration=duration,
        preview_size=file_size,
        preview_cover_bytes=cover_bytes,
        preview_audio_bytes=audio_bytes,
        preview_file_name=file_name,
        preview_file_id=file_id or "",
    )

    existing_chat_id = (await state.get_data()).get("preview_chat_id")
    existing_message_id = (await state.get_data()).get("preview_message_id")

    if existing_chat_id is not None and existing_message_id is not None:
        try:
            if cover_bytes:
                await bot.edit_message_caption(
                    chat_id=existing_chat_id,
                    message_id=existing_message_id,
                    caption=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            else:
                await bot.edit_message_text(
                    chat_id=existing_chat_id,
                    message_id=existing_message_id,
                    text=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            await state.set_state(states.SongPreview.viewing)
            return None
        except TelegramBadRequest:
            pass
        except Exception:
            pass

    if cover_bytes:
        msg = await bot.send_photo(
            chat_id=user_id,
            photo=cover_bytes,
            caption=preview_text,
            parse_mode="HTML",
            reply_markup=song_preview_keyboard(),
        )
    else:
        msg = await bot.send_message(
            chat_id=user_id,
            text=preview_text,
            parse_mode="HTML",
            reply_markup=song_preview_keyboard(),
        )

    await state.update_data(
        preview_chat_id=msg.chat.id,
        preview_message_id=msg.message_id,
    )
    await state.set_state(states.SongPreview.viewing)
    return msg


@router.callback_query(lambda c: c.data == "preview:edit:title")
async def edit_title(call: CallbackQuery, state: FSMContext) -> None:
    """Start editing song title."""
    if await state.get_state() != states.SongPreview.viewing:
        return
    
    lang = await mongo.get_lang(call.from_user.id)
    await call.answer()
    
    data = await state.get_data()
    current_title = data.get("preview_title", "—")
    
    await state.set_state(states.SongPreview.editing_title)
    await call.message.answer(
        f"<b>Редактирование названия</b>\n\n"
        f"Текущее: <code>{current_title}</code>\n\n"
        f"Отправьте новое название или нажмите 'Оставить как есть'",
        parse_mode="HTML",
        reply_markup=empty_keep_keyboard(lang, "title"),
    )


@router.message(F.text, lambda m: True)
async def receive_title(message: Message, state: FSMContext) -> None:
    """Receive new title."""
    if await state.get_state() != states.SongPreview.editing_title:
        return
    
    new_title = (message.text or "").strip()[:100]
    if not new_title:
        new_title = "—"
    
    await state.update_data(preview_title=new_title)
    await state.set_state(states.SongPreview.viewing)
    
    await _refresh_preview(message.bot, state, fallback_message=message)


@router.callback_query(lambda c: c.data == "preview:edit:artist")
async def edit_artist(call: CallbackQuery, state: FSMContext) -> None:
    """Start editing song artist."""
    if await state.get_state() != states.SongPreview.viewing:
        return
    
    lang = await mongo.get_lang(call.from_user.id)
    await call.answer()
    
    data = await state.get_data()
    current_artist = data.get("preview_artist", "—")
    
    await state.set_state(states.SongPreview.editing_artist)
    await call.message.answer(
        f"<b>Редактирование исполнителя</b>\n\n"
        f"Текущий: <code>{current_artist}</code>\n\n"
        f"Отправьте нового исполнителя или нажмите 'Оставить как есть'",
        parse_mode="HTML",
        reply_markup=empty_keep_keyboard(lang, "artist"),
    )


@router.callback_query(lambda c: c.data == "preview:edit:cover")
async def edit_cover(call: CallbackQuery, state: FSMContext) -> None:
    """Start editing cover."""
    if await state.get_state() != states.SongPreview.viewing:
        return
    
    await call.answer()
    await call.message.answer(
        "🖼️ <b>Редактирование обложки</b>\n\n"
        "Отправьте новое фото для обложки",
        parse_mode="HTML",
    )
    await state.set_state(states.SongPreview.editing_cover)


@router.message(F.photo)
async def receive_cover_photo(message: Message, state: FSMContext) -> None:
    """Receive new cover photo."""
    if await state.get_state() != states.SongPreview.editing_cover:
        return
    
    try:
        file_id = message.photo[-1].file_id
        file = await message.bot.get_file(file_id)
        buf = io.BytesIO()
        await message.bot.download_file(file.file_path, buf)
        cover_buf = buf.getvalue() or None
        
        if cover_buf:
            await state.update_data(preview_cover_bytes=cover_buf)
            await message.answer("✅ Обложка обновлена")
    except Exception:
        await message.answer("❌ Ошибка при загрузке обложки")
    
    await state.set_state(states.SongPreview.viewing)
    await _refresh_preview(message.bot, state, fallback_message=message)


@router.callback_query(lambda c: c.data == "preview:listen")
async def listen_song(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """Send the audio to listen."""
    if await state.get_state() != states.SongPreview.viewing:
        return
    
    await call.answer()
    
    data = await state.get_data()
    audio_bytes = data.get("preview_audio_bytes")
    file_name = data.get("preview_file_name", "track.mp3")
    title = data.get("preview_title", "—")
    artist = data.get("preview_artist", "—")
    cover_bytes = data.get("preview_cover_bytes")
    
    if not audio_bytes:
        await call.message.answer("❌ Аудио не найдено")
        return
    
    try:
        from aiogram.types import BufferedInputFile
        
        audio_payload = BufferedInputFile(audio_bytes, filename=file_name)
        send_kwargs = {"audio": audio_payload}
        
        if title and title != "—":
            send_kwargs["title"] = title
        if artist and artist != "—":
            send_kwargs["performer"] = artist
        if cover_bytes:
            send_kwargs["thumbnail"] = BufferedInputFile(cover_bytes, filename="cover.jpg")
        
        await bot.send_audio(
            chat_id=call.from_user.id,
            **send_kwargs,
        )
        await call.message.answer("🎧 Слушайте ☝️")
    except Exception as e:
        await call.message.answer(f"❌ Ошибка: {str(e)[:100]}")


@router.callback_query(lambda c: c.data == "preview:share")
async def share_song(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """Start sharing the current previewed song."""
    if await state.get_state() not in (
        states.SongPreview.viewing,
        states.SongPreview.editing_title,
        states.SongPreview.editing_artist,
        states.SongPreview.editing_cover,
    ):
        return

    data = await state.get_data()
    await state.update_data(
        share_title=data.get("preview_title", "—"),
        share_artist=data.get("preview_artist", "—"),
        share_file_bytes=data.get("preview_audio_bytes"),
        share_file_name=data.get("preview_file_name", "track.mp3"),
    )

    from bot.handlers import share as share_handlers

    await call.answer()
    await share_handlers.initiate_share(call, state, bot)


@router.callback_query(lambda c: c.data == "preview:save")
async def save_song(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """Save song to playlist."""
    if await state.get_state() != states.SongPreview.viewing:
        return
    
    await call.answer()
    lang = await mongo.get_lang(call.from_user.id)
    
    data = await state.get_data()
    title = data.get("preview_title", "—")
    artist = data.get("preview_artist", "—")
    audio_bytes = data.get("preview_audio_bytes")
    cover_bytes = data.get("preview_cover_bytes")
    file_name = data.get("preview_file_name", "track.mp3")
    file_id = data.get("preview_file_id", "")
    
    # Check for duplicates
    if title != "—" and artist != "—":
        if await mongo.has_song(call.from_user.id, title, artist):
            await call.message.answer(
                f"⚠️ <b>{title}</b>\n<i>{artist}</i>\n\nУже в плейлисте!",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(lang),
            )
            await state.clear()
            return
    
    try:
        # Apply ID3 tags if we have all data
        if title != "—" and artist != "—" and audio_bytes and cover_bytes:
            try:
                audio_bytes = id3_editor.apply_tags_to_bytes(
                    audio_bytes, title, artist, cover_bytes
                )
            except Exception:
                pass
        
        # Re-upload audio to get new file_id
        from aiogram.types import BufferedInputFile
        
        audio_payload = BufferedInputFile(audio_bytes, filename=file_name)
        send_kwargs = {"audio": audio_payload}
        
        if title and title != "—":
            send_kwargs["title"] = title
        if artist and artist != "—":
            send_kwargs["performer"] = artist
        if cover_bytes:
            send_kwargs["thumbnail"] = BufferedInputFile(cover_bytes, filename="cover.jpg")
        
        try:
            sent = await bot.send_audio(
                chat_id=call.from_user.id,
                **send_kwargs,
            )
        except Exception:
            # Retry with document if audio upload fails or times out.
            sent = await bot.send_document(
                chat_id=call.from_user.id,
                document=audio_payload,
                thumbnail=BufferedInputFile(cover_bytes, filename="cover.jpg") if cover_bytes else None,
                caption=f"{title if title != '—' else ''} {artist if artist != '—' else ''}".strip() or None,
            )
        
        new_file_id = None
        if sent is not None:
            if getattr(sent, "audio", None):
                new_file_id = sent.audio.file_id
            elif getattr(sent, "document", None):
                new_file_id = sent.document.file_id
        if not new_file_id:
            new_file_id = file_id
        
        # Save to playlist
        await mongo.append_song(call.from_user.id, {
            "title": title,
            "artist": artist,
            "original_name": file_name,
            "audio_bytes_size": len(audio_bytes or b""),
            "file_id": new_file_id,
        })
        
        await call.message.answer(
            f"✅ <b>{title}</b>\n"
            f"<i>{artist}</i>\n\n"
            f"Добавлено в плейлист!",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(lang),
        )
        
    except Exception as e:
        await call.message.answer(
            f"❌ Ошибка при сохранении: {str(e)[:100]}",
            reply_markup=main_menu_keyboard(lang),
        )
    
    await state.clear()


@router.callback_query(lambda c: c.data == "preview:cancel")
async def cancel_preview(call: CallbackQuery, state: FSMContext) -> None:
    """Cancel and go back to main menu."""
    if await state.get_state() not in (
        states.SongPreview.viewing,
        states.SongPreview.editing_title,
        states.SongPreview.editing_artist,
        states.SongPreview.editing_cover,
    ):
        return
    
    await call.answer()
    lang = await mongo.get_lang(call.from_user.id)
    
    await call.message.answer(
        "❌ Отменено",
        reply_markup=main_menu_keyboard(lang),
    )
    await state.clear()


async def _refresh_preview(bot: Bot, state: FSMContext, *, fallback_message: Message | None = None) -> None:
    """Refresh the preview message in place when possible."""
    data = await state.get_data()
    
    title = data.get("preview_title", "—")
    artist = data.get("preview_artist", "—")
    duration = data.get("preview_duration", 0)
    file_size = data.get("preview_size", 0)
    cover_bytes = data.get("preview_cover_bytes")
    preview_text = _build_preview_text(title, artist, duration, file_size)
    chat_id = data.get("preview_chat_id")
    message_id = data.get("preview_message_id")
    
    if chat_id is not None and message_id is not None:
        try:
            if cover_bytes:
                await bot.edit_message_caption(
                    chat_id=chat_id,
                    message_id=message_id,
                    caption=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            else:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=message_id,
                    text=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            return
        except TelegramBadRequest:
            pass
        except Exception:
            pass

    if fallback_message is not None:
        try:
            if cover_bytes:
                sent = await fallback_message.answer_photo(
                    photo=cover_bytes,
                    caption=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            else:
                sent = await fallback_message.answer(
                    text=preview_text,
                    parse_mode="HTML",
                    reply_markup=song_preview_keyboard(),
                )
            await state.update_data(
                preview_chat_id=sent.chat.id,
                preview_message_id=sent.message_id,
            )
        except Exception:
            pass
