"""Playlist views: list / delete / support / stats."""
from __future__ import annotations

from aiogram import Bot, F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import mongo
from bot.handlers.ui import (
    delete_confirm_keyboard,
    delete_playlist_keyboard,
    main_menu_keyboard,
    playlist_keyboard,
)
from bot.texts import t

router = Router(name="playlist")


@router.message(Command("myplaylist"))
async def cmd_playlist(message: types.Message, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = message.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist(message, user_id, lang, bot)


@router.callback_query(lambda c: c.data == "menu:playlist")
async def menu_playlist(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    user_id = call.from_user.id
    lang = await mongo.get_lang(user_id)
    await _send_playlist(call.message, user_id, lang, bot)
    await call.answer()


async def _send_playlist(target, user_id: int, lang: str, bot: Bot):
    songs = await mongo.get_songs(user_id)

    if not songs:
        text = t(lang, "playlist_empty")
        if isinstance(target, types.Message):
            await target.answer(text, reply_markup=playlist_keyboard(lang, 0))
        else:
            await target.edit_text(text, reply_markup=playlist_keyboard(lang, 0))
        return

    # header
    header = t(lang, "playlist_header").format(count=len(songs))
    if isinstance(target, types.Message):
        await target.answer(header)
    else:
        await target.edit_text(header)

    # send each song
    for s in songs:
        file_id = s.get("file_id") or ""
        title = s.get("title") or "—"
        artist = s.get("artist") or "—"
        try:
            if file_id:
                await bot.send_audio(
                    chat_id=user_id,
                    audio=file_id,
                    title=title,
                    performer=artist,
                )
            else:
                await bot.send_message(
                    chat_id=user_id,
                    text=f"🎶 {title}\n🎤 {artist}\n\n⚠️ {t(lang, 'stale')}",
                )
        except Exception:
            await bot.send_message(
                chat_id=user_id,
                text=f"🎶 {title}\n🎤 {artist}\n\n⚠️ {t(lang, 'stale')}",
            )

    # close with a menu (reply to header message)
    if isinstance(target, types.Message):
        await target.answer(t(lang, "menu_back"),
                            reply_markup=playlist_keyboard(lang, len(songs)))
    else:
        await target.answer(
            t(lang, "menu_back"),
            reply_markup=playlist_keyboard(lang, len(songs)),
        )


@router.message(Command("deletesong"))
async def cmd_delete(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await _show_delete(message.message if hasattr(message, "message") else message, message.from_user.id, lang)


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


@router.message(Command("support"))
async def cmd_support(message: types.Message, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(message.from_user.id)
    await message.answer(t(lang, "support"), reply_markup=main_menu_keyboard(lang))


@router.callback_query(lambda c: c.data == "menu:support")
async def menu_support(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(t(lang, "support"),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:stats")
async def menu_stats(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    songs = await mongo.get_songs(call.from_user.id)
    await call.message.edit_text(
        t(lang, "stats_title").format(
            count=len(songs),
            searches=0,
            lang=("Русский 🇷🇺" if lang == "ru" else "Հայերեն 🇦🇲"),
        ),
        reply_markup=main_menu_keyboard(lang),
    )
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:share")
async def menu_share(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📲 Telegram",
                                 url=f"https://t.me/share/url?url=@YourBotUsername"),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_back"),
                                 callback_data="menu:home"),
        ],
    ])
    await call.message.edit_text(t(lang, "share_chooser"), reply_markup=kb)
    await call.answer()


def _lbl(lang: str, key: str) -> str:
    from bot.texts import t as _t
    return _t(lang, key)
