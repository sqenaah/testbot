"""Admin-only commands: /send broadcasts to all users with buttons support.

Workflow:
  1. Admin uses /send or replies to message with /send
  2. Bot shows preview with buttons: [Send] and [Add Button]
  3. Admin can:
     - Add buttons (asks for name + URL)
     - Delete last button
     - Send to all users
  4. During send, shows progress: X/Y sent
  5. Copies all message types (text, photo, video, audio, document, etc.)
     with original formatting preserved.
"""
from __future__ import annotations

from typing import List, Optional, Tuple
import asyncio
import time

from aiogram import Router, F, Bot
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command

from bot.config import is_admin
from bot.core import mongo, states
from bot.handlers import ui
from bot.texts import t

router = Router()


def _get_parse_mode(msg: Message) -> str:
    return getattr(msg, "parse_mode", None) or "HTML"


# ── Send command handler ────────────────────────────

@router.message(Command("send"))
async def send_command(message: Message, state: FSMContext, bot: Bot) -> None:
    """Initiate broadcast. Can be used as /send or as reply with /send."""
    
    # Only owner can use this
    lang = await mongo.get_lang(message.from_user.id)
    if not is_admin(message.from_user.id):
        await message.answer(t(lang, "broadcast_only_admin"))
        return
    
    # Check if it's a reply
    if message.reply_to_message:
        # Copy the message type to state
        target_msg = message.reply_to_message
        await state.update_data(
            message_to_send=target_msg,
            buttons=[],  # Start with no buttons
        )
        await _send_broadcast_preview(message, state)
    else:
        # Wait for message input
        await state.set_state(states.SendBroadcast.waiting_message)
        await message.answer(t(lang, "broadcast_input_hint"))


@router.message(states.SendBroadcast.waiting_message)
async def receive_broadcast_message(message: Message, state: FSMContext) -> None:
    """Receive the message to broadcast."""
    if not is_admin(message.from_user.id):
        return
    
    # Store the message
    await state.update_data(
        message_to_send=message,
        buttons=[],  # Start with empty buttons
    )
    
    await _send_broadcast_preview(message, state)


# ── Preview & buttons ────────────────────────────────

async def _send_broadcast_preview(message: Message, state: FSMContext) -> None:
    """Send preview of broadcast message with control buttons."""
    data = await state.get_data()
    target_msg = data.get("message_to_send")
    buttons = data.get("buttons", [])
    
    if not target_msg:
        lang = await mongo.get_lang(message.from_user.id)
        await message.answer(t(lang, "broadcast_no_message"))
        return
    
    # Get total user count
    user_count = await mongo.get_user_count()
    
    # Build preview text
    lang = await mongo.get_lang(message.from_user.id)
    preview_text = t(lang, "broadcast_preview", count=user_count, buttons=len(buttons))
    
    try:
        # Send message copy with buttons
        if buttons:
            # Build keyboard
            kb_buttons = []
            for btn_name, btn_url in buttons:
                kb_buttons.append([
                    InlineKeyboardButton(
                        text=btn_name,
                        url=btn_url,
                    ),
                ])
            
            kb_buttons.append([
                InlineKeyboardButton(
                    text=t(lang, "broadcast_send_button"),
                    callback_data="broadcast:send",
                ),
                InlineKeyboardButton(
                    text=t(lang, "broadcast_add_button"),
                    callback_data="broadcast:add_button",
                ),
            ])
            
            kb_buttons.append([
                InlineKeyboardButton(
                    text=t(lang, "broadcast_delete_last_button"),
                    callback_data="broadcast:delete_button",
                ),
            ])
            
            keyboard = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
        else:
            keyboard = ui.broadcast_preview_keyboard()
        
        # Copy the message with preview text
        await _copy_message_with_preview(
            message,
            target_msg,
            preview_text,
            keyboard,
        )
        
        await state.set_state(states.SendBroadcast.confirming_send)
        
    except Exception as e:
        lang = await mongo.get_lang(message.from_user.id)
        await message.answer(t(lang, "broadcast_preview_error", error=str(e)))


async def _copy_message_with_preview(
    to_chat: Message,
    from_msg: Message,
    preview_text: str,
    keyboard: InlineKeyboardMarkup,
) -> None:
    """Copy message (with all types) and add preview + keyboard."""
    chat_id = to_chat.chat.id
    bot = to_chat.bot
    
    # Send preview first
    await bot.send_message(
        chat_id,
        preview_text,
        parse_mode="HTML",
        reply_markup=keyboard,
    )
    
    # Then copy the original message
    if from_msg.text:
        # Text message
        await bot.send_message(
            chat_id,
            from_msg.text,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=None,
        )
    elif from_msg.photo:
        # Photo
        file_id = from_msg.photo[-1].file_id  # Highest quality
        await bot.send_photo(
            chat_id,
            file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )
    elif from_msg.video:
        # Video
        await bot.send_video(
            chat_id,
            from_msg.video.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )
    elif from_msg.audio:
        # Audio
        await bot.send_audio(
            chat_id,
            from_msg.audio.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )
    elif from_msg.document:
        # Document
        await bot.send_document(
            chat_id,
            from_msg.document.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )
    elif from_msg.voice:
        # Voice message
        await bot.send_voice(
            chat_id,
            from_msg.voice.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )
    elif from_msg.animation:
        # GIF/Animation
        await bot.send_animation(
            chat_id,
            from_msg.animation.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
        )


# ── Callback handlers ────────────────────────────────

@router.callback_query(lambda c: c.data == "broadcast:send")
async def start_broadcast(call: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    """Start sending broadcast to all users with progress."""
    lang = await mongo.get_lang(call.from_user.id)
    if not is_admin(call.from_user.id):
        await call.answer(t(lang, "broadcast_start_only_admin"), show_alert=True)
        return
    
    await call.answer()
    
    data = await state.get_data()
    target_msg = data.get("message_to_send")
    buttons = data.get("buttons", [])
    
    if not target_msg:
        await call.message.edit_text(t(lang, "broadcast_message_lost"))
        return
    
    # Get all user IDs
    user_ids = await mongo.get_all_user_ids()
    total = len(user_ids)
    
    if total == 0:
        await call.message.edit_text(t(lang, "broadcast_no_users"))
        return
    
    # Build keyboard for buttons
    keyboard = None
    if buttons:
        kb_buttons = []
        for btn_name, btn_url in buttons:
            kb_buttons.append([
                InlineKeyboardButton(
                    text=btn_name,
                    url=btn_url,
                ),
            ])
        keyboard = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    
    # Update message to show sending status
    await call.message.edit_text(
        t(lang, "broadcast_sending_start", total=total),
        parse_mode="HTML",
        reply_markup=None,
    )
    
    await state.set_state(states.SendBroadcast.sending)
    
    # Send to all users
    sent = 0
    failed = 0
    last_update = time.time()
    
    for i, user_id in enumerate(user_ids):
        try:
            await _send_message_to_user(
                bot,
                user_id,
                target_msg,
                keyboard,
            )
            sent += 1
        except Exception:
            failed += 1
        
        # Update progress every 10 messages or every 2 seconds
        if (i + 1) % 10 == 0 or (time.time() - last_update) > 2:
            try:
                await call.message.edit_text(
                    t(lang, "broadcast_sending_update", sent=sent, total=total, failed=failed),
                    parse_mode="HTML",
                    reply_markup=None,
                )
            except Exception:
                pass  # Ignore edit errors
            
            last_update = time.time()
        
        # Small delay to avoid rate limiting
        if i % 30 == 0 and i > 0:
            await asyncio.sleep(1)
    
    # Final message
    await call.message.edit_text(
        t(lang, "broadcast_sending_final", sent=sent, failed=failed, total=total),
        parse_mode="HTML",
        reply_markup=None,
    )
    
    await state.clear()


async def _send_message_to_user(
    bot: Bot,
    user_id: int,
    from_msg: Message,
    keyboard: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """Send message to a specific user with proper type handling."""
    
    if from_msg.text:
        # Text message
        await bot.send_message(
            user_id,
            from_msg.text,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.photo:
        # Photo
        file_id = from_msg.photo[-1].file_id
        await bot.send_photo(
            user_id,
            file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.video:
        # Video
        await bot.send_video(
            user_id,
            from_msg.video.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.audio:
        # Audio
        await bot.send_audio(
            user_id,
            from_msg.audio.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.document:
        # Document
        await bot.send_document(
            user_id,
            from_msg.document.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.voice:
        # Voice message
        await bot.send_voice(
            user_id,
            from_msg.voice.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )
    elif from_msg.animation:
        # GIF/Animation
        await bot.send_animation(
            user_id,
            from_msg.animation.file_id,
            caption=from_msg.caption,
            parse_mode=_get_parse_mode(from_msg),
            reply_markup=keyboard,
        )


@router.callback_query(lambda c: c.data == "broadcast:add_button")
async def add_button_name(call: CallbackQuery, state: FSMContext) -> None:
    """Start adding button - ask for name."""
    lang = await mongo.get_lang(call.from_user.id)
    if not is_admin(call.from_user.id):
        await call.answer(t(lang, "broadcast_start_only_admin"), show_alert=True)
        return

    await call.answer()
    await state.set_state(states.SendBroadcast.button_name)
    await call.message.answer(t(lang, "broadcast_ask_button_name"))


@router.message(states.SendBroadcast.button_name)
async def receive_button_name(message: Message, state: FSMContext) -> None:
    """Receive button name and ask for URL."""
    if not is_admin(message.from_user.id):
        return
    
    button_name = message.text.strip()[:30]  # Limit to 30 chars
    
    await state.update_data(button_name=button_name)
    await state.set_state(states.SendBroadcast.button_url)
    lang = await mongo.get_lang(message.from_user.id)
    await message.answer(t(lang, "broadcast_ask_button_url", button_name=button_name))


@router.message(states.SendBroadcast.button_url)
async def receive_button_url(message: Message, state: FSMContext) -> None:
    """Receive button URL and add to buttons list."""
    if not is_admin(message.from_user.id):
        return
    
    lang = await mongo.get_lang(message.from_user.id)
    button_url = message.text.strip()
    data = await state.get_data()
    button_name = data.get("button_name", t(lang, "broadcast_default_button_name"))
    buttons = data.get("buttons", [])
    
    # Add new button
    buttons.append((button_name, button_url))
    
    await state.update_data(buttons=buttons)
    await state.set_state(states.SendBroadcast.confirming_send)
    
    # Show updated preview
    await _send_broadcast_preview(message, state)


@router.callback_query(lambda c: c.data == "broadcast:delete_button")
async def delete_last_button(call: CallbackQuery, state: FSMContext) -> None:
    """Delete the last added button."""
    lang = await mongo.get_lang(call.from_user.id)
    if not is_admin(call.from_user.id):
        await call.answer(t(lang, "broadcast_start_only_admin"), show_alert=True)
        return

    await call.answer()

    data = await state.get_data()
    buttons = data.get("buttons", [])

    if not buttons:
        await call.answer(t(lang, "broadcast_no_buttons"), show_alert=True)
        return

    # Remove last button
    removed_btn = buttons.pop()
    await state.update_data(buttons=buttons)

    await call.answer(t(lang, "broadcast_button_deleted", name=removed_btn[0]), show_alert=True)

    # Show updated preview
    await _send_broadcast_preview(call.message, state)


@router.callback_query(lambda c: c.data == "broadcast:stop")
async def stop_broadcast(call: CallbackQuery, state: FSMContext) -> None:
    """Stop ongoing broadcast."""
    if not is_admin(call.from_user.id):
        await call.answer("❌ Только администратор.", show_alert=True)
        return
    
    await call.answer()
    await call.message.edit_text("⏹ Рассылка остановлена.")
    await state.clear()
