"""Share songs with other chats/users.

After song is ready (from YouTube or manual add), user can share it to:
- Saved Messages
- Other chats (groups, channels, PMs)

Share history is tracked in MongoDB.
"""
from __future__ import annotations

import logging
from typing import Optional

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext

from bot.core import id3_editor, mongo
from bot.core.states import ShareSong, SongPreview
from bot.handlers.ui import share_chats_keyboard, main_menu_keyboard
from bot.texts import t

router = Router(name="share")
log = logging.getLogger("myplaylist")


async def _safe_edit_text(message: types.Message, text: str, **kwargs):
    """Edit a message when possible; otherwise send a new one."""
    try:
        return await message.edit_text(text, **kwargs)
    except TelegramBadRequest as exc:
        error_text = str(exc).lower()
        if (
            "there is no text in the message to edit" in error_text
            or "message to edit" in error_text
            or "message is not modified" in error_text
        ):
            return await message.answer(text, **kwargs)
        raise


# ── Initiate sharing ────────────────────────────────

@router.callback_query(lambda c: c.data == "add:share")
async def initiate_share(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    """User clicked 'Share' button. Show list of available chats."""
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    
    current_state = await state.get_state()
    is_youtube = current_state == "yt:done"
    is_preview = current_state in (
        SongPreview.viewing.state,
        SongPreview.editing_title.state,
        SongPreview.editing_artist.state,
        SongPreview.editing_cover.state,
    )
    
    # Get song metadata
    if is_youtube:
        title = data.get("yt_title_raw", "Unknown")
        artist = data.get("yt_artist_raw", "Unknown")
        file_bytes = data.get("yt_file_bytes")
        file_name = data.get("yt_file_name")
    elif is_preview:
        title = data.get("preview_title", data.get("title", "Unknown"))
        artist = data.get("preview_artist", data.get("artist", "Unknown"))
        file_bytes = data.get("preview_audio_bytes")
        file_name = data.get("preview_file_name")
    else:
        # AddSong flow (from pending_song)
        title = data.get("title", "Unknown")
        artist = data.get("artist", "Unknown")
        file_bytes = None
        file_name = None
    
    # Store song info for sharing
    await state.update_data(
        share_title=title,
        share_artist=artist,
        share_file_bytes=file_bytes,
        share_file_name=file_name,
    )
    
    # Get user's chats that they can share to
    user_id = call.from_user.id
    chats = await mongo.get_share_chats(user_id)
    
    await state.set_state(ShareSong.selecting_chat)
    
    await _safe_edit_text(
        call.message,
        f"📤 <b>Поделиться песней</b>\n\n"
        f"Выберите чат для отправки:\n\n"
        f"<b>{title}</b> — {artist}",
        reply_markup=share_chats_keyboard(lang, chats),
    )
    await call.answer()


# ── Select chat to share to ────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("share:chat:"))
async def share_to_chat(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    """User selected a chat to share song to."""
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    
    # Parse which chat
    target = call.data.split(":", 2)[2]  # "saved" or chat_id
    
    title = data.get("share_title", "Unknown")
    artist = data.get("share_artist", "Unknown")
    file_bytes = data.get("share_file_bytes")
    file_name = data.get("share_file_name", "track.mp3")
    
    user_id = call.from_user.id
    
    # Determine target chat ID
    if target == "saved":
        target_chat_id = user_id  # Saved Messages
        target_name = "Сохраненные сообщения"
    else:
        try:
            target_chat_id = int(target)
        except ValueError:
            await call.answer("⚠️ Invalid chat ID", show_alert=True)
            return
        # Only allow chats the user explicitly saved for sharing — otherwise
        # a crafted callback could push the bot's audio into any chat it
        # happens to be a member of.
        chats = await mongo.get_share_chats(user_id)
        if not any(c.get("chat_id") == target_chat_id for c in chats):
            await call.answer("⚠️ Chat not allowed", show_alert=True)
            return
        target_name = next(
            (c["title"] for c in chats if c["chat_id"] == target_chat_id),
            f"Chat {target_chat_id}"
        )
    
    # Show progress
    await _safe_edit_text(call.message, "⏳ Отправляю песню...")
    
    try:
        # Prepare audio
        if file_bytes:
            # YouTube flow - has actual file
            caption = f"🎵 <b>{title}</b>\n🎤 {artist}"
            
            audio_input = types.BufferedInputFile(
                file_bytes,
                filename=file_name,
            )
            
            sent = await bot.send_audio(
                chat_id=target_chat_id,
                audio=audio_input,
                title=title,
                performer=artist,
                caption=caption,
            )
        else:
            # AddSong without file - just send text
            caption = f"🎵 <b>Поделился песней</b>\n\n<b>{title}</b>\n🎤 {artist}"
            sent = await bot.send_message(
                chat_id=target_chat_id,
                text=caption,
            )
        
        # Record the share
        await mongo.record_song_share(user_id, title, artist, target_chat_id)
        
        # Confirm
        await _safe_edit_text(
            call.message,
            f"✅ Песня отправлена в <b>{target_name}</b>\n\n"
            f"🎵 {title} — {artist}",
            reply_markup=main_menu_keyboard(lang),
        )
        
        log.info(f"User {user_id} shared '{title}' to {target_chat_id}")
        
    except Exception as e:
        await _safe_edit_text(
            call.message,
            f"❌ Ошибка при отправке: {str(e)[:100]}",
            reply_markup=main_menu_keyboard(lang),
        )
        log.error(f"Share error for user {user_id}: {e}")
    
    await call.answer()
    await state.clear()


# ── Cancel sharing ──────────────────────────────────

@router.callback_query(lambda c: c.data == "share:cancel")
async def share_cancel(call: types.CallbackQuery, state: FSMContext):
    """User cancelled sharing."""
    lang = await mongo.get_lang(call.from_user.id)
    
    await _safe_edit_text(
        call.message,
        "❌ Отмена",
        reply_markup=main_menu_keyboard(lang),
    )
    await call.answer()
    await state.clear()


# ── Register forwarded message (track shared chats) ──

@router.message(F.forward_from_chat)
async def track_forward(message: types.Message):
    """When user forwards a song message, record the chat they sent it to."""
    if not message.forward_from_chat:
        return
    
    user_id = message.from_user.id
    chat_info = message.forward_from_chat
    
    # Save this chat for future sharing
    await mongo.save_chat_for_sharing(
        user_id,
        chat_id=chat_info.id,
        chat_title=chat_info.title or f"Chat {chat_info.id}",
        chat_type=chat_info.type,
    )


# ── View share history ──────────────────────────────

async def get_recent_shares(user_id: int, limit: int = 5) -> str:
    """Format share history for display."""
    history = await mongo.get_share_history(user_id, limit)
    
    if not history:
        return "Нет истории поделиться"
    
    lines = ["📤 <b>Недавние поделки:</b>"]
    for share in history:
        title = share.get("title", "—")[:30]
        artist = share.get("artist", "—")[:20]
        lines.append(f"🎵 {title} — {artist}")
    
    return "\n".join(lines)
