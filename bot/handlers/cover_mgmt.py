"""Cover management: preview, upload from URL, delete, cache.

Handlers for:
1. Showing cover preview before saving
2. Uploading covers from URL
3. Removing covers (option for "no cover")
4. Validating ID3 tags
5. Caching covers to avoid redownloading
"""
from __future__ import annotations

import logging
from typing import Optional

from aiogram import Bot, F, Router, types
from aiogram.fsm.context import FSMContext

from bot.core import id3_editor, mongo
from bot.core.states import CoverUpload
from bot.handlers.ui import cover_preview_keyboard, cover_upload_keyboard, main_menu_keyboard
from bot.texts import t

router = Router(name="cover_mgmt")
log = logging.getLogger("myplaylist")


# ── Cover upload: URL or file ───────────────────────

@router.callback_query(lambda c: c.data == "cover:source:url")
async def cover_from_url(call: types.CallbackQuery, state: FSMContext):
    """User chose to upload cover from URL."""
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state(CoverUpload.url_input)
    await call.message.edit_text(
        t(lang, "cover_send_url_prompt"),
        reply_markup=None,
    )
    await call.answer()


@router.message(CoverUpload.url_input)
async def process_cover_url(message: types.Message, state: FSMContext, bot: Bot):
    """Download cover from URL."""
    lang = await mongo.get_lang(message.from_user.id)
    
    url = message.text.strip()
    if not url.startswith("http"):
        await message.answer(t(lang, "cover_invalid_url"))
        return
    
    await message.answer(t(lang, "cover_downloading"))
    
    cover_bytes = await id3_editor.download_cover_from_url(url)
    if not cover_bytes:
        await message.answer(t(lang, "cover_download_failed"))
        return
    
    # Cache the cover
    cover_hash = await mongo.cache_cover(cover_bytes)
    await state.update_data(cover_bytes=cover_bytes, cover_hash=cover_hash)
    
    # Show preview
    await message.answer_photo(
        photo=types.BufferedInputFile(cover_bytes, filename="cover.jpg"),
        caption=t(lang, "cover_preview_caption"),
        reply_markup=cover_preview_keyboard(lang, has_cover=True),
    )
    await state.set_state(CoverUpload.file_input)


@router.callback_query(lambda c: c.data == "cover:source:file")
async def cover_from_file(call: types.CallbackQuery, state: FSMContext):
    """User chose to upload cover from file."""
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state(CoverUpload.file_input)
    await call.message.edit_text(
        t(lang, "cover_send_file_prompt"),
        reply_markup=None,
    )
    await call.answer()


@router.message(CoverUpload.file_input, F.photo)
async def process_cover_file(message: types.Message, state: FSMContext, bot: Bot):
    """Process uploaded cover image."""
    lang = await mongo.get_lang(message.from_user.id)
    
    if not message.photo:
        await message.answer(t(lang, "cover_send_image_expected"))
        return
    
    await message.answer(t(lang, "cover_saving"))
    
    # Download the photo
    photo = message.photo[-1]  # Get the highest quality
    file = await bot.get_file(photo.file_id)
    cover_bytes = await bot.download_file(file.file_path)
    cover_data = cover_bytes.getvalue() if hasattr(cover_bytes, 'getvalue') else cover_bytes.read()
    
    # Cache it
    cover_hash = await mongo.cache_cover(cover_data)
    await state.update_data(cover_bytes=cover_data, cover_hash=cover_hash)
    
    # Show preview
    await message.answer_photo(
        photo=types.BufferedInputFile(cover_data, filename="cover.jpg"),
        caption=t(lang, "cover_preview_caption"),
        reply_markup=cover_preview_keyboard(lang, has_cover=True),
    )


@router.callback_query(lambda c: c.data == "cover:source:remove")
async def cover_remove(call: types.CallbackQuery, state: FSMContext):
    """User wants to remove cover."""
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    
    # If we're editing a song, update it without cover
    if editing_idx := data.get("editing_song_idx"):
        await mongo.update_song(call.from_user.id, editing_idx, {"cover_hash": None})
        await call.message.edit_text(
            t(lang, "cover_deleted"),
            reply_markup=main_menu_keyboard(lang),
        )
    else:
        await state.update_data(cover_hash=None)
        await call.message.edit_text(
            t(lang, "cover_not_added"),
            reply_markup=main_menu_keyboard(lang),
        )
    
    await call.answer()


@router.callback_query(lambda c: c.data == "cover:delete")
async def cover_delete_existing(call: types.CallbackQuery, state: FSMContext):
    """Delete cover from existing song."""
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    
    if editing_idx := data.get("editing_song_idx"):
        await mongo.update_song(call.from_user.id, editing_idx, {"cover_hash": None})
        await call.message.edit_text(
            t(lang, "cover_deleted"),
            reply_markup=main_menu_keyboard(lang),
        )
        await call.answer()


@router.callback_query(lambda c: c.data == "cover:confirm")
async def cover_confirm(call: types.CallbackQuery, state: FSMContext):
    """Confirm and save the cover."""
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    
    cover_hash = data.get("cover_hash")
    if cover_hash:
        await call.message.edit_text(
            t(lang, "cover_saved"),
            reply_markup=main_menu_keyboard(lang),
        )
    
    await call.answer()
    await state.clear()


@router.callback_query(lambda c: c.data == "cover:change")
async def cover_change(call: types.CallbackQuery, state: FSMContext):
    """Go back to cover source selection."""
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state(CoverUpload.choosing_source)
    await call.message.edit_text(
        t(lang, "cover_choose_source"),
        reply_markup=cover_upload_keyboard(lang),
    )
    await call.answer()


# ── ID3 tag validation ──────────────────────────────

async def validate_and_log_tags(audio_bytes: bytes) -> dict:
    """Validate ID3 tags and return validation results."""
    is_valid, errors = id3_editor.validate_id3_tags(audio_bytes)
    return {
        "valid": is_valid,
        "errors": errors,
    }


# ── Cover caching utilities ────────────────────────

async def get_cover_from_cache_or_download(
    song: dict,
    bot: Optional[Bot] = None,
) -> Optional[bytes]:
    """Get cover from cache, or download if not cached."""
    if cover_hash := song.get("cover_hash"):
        return await mongo.load_cover_from_cache(cover_hash)
    
    if file_id := song.get("file_id"):
        if bot:
            try:
                # Try to get thumbnail from the audio file
                file = await bot.get_file(file_id)
                return await bot.download_file(file.file_path)
            except Exception:
                pass
    
    return None
