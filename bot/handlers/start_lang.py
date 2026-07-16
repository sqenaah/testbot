"""Start command and language picker."""
from __future__ import annotations

from aiogram import Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import mongo
from bot.handlers.ui import (
    language_keyboard,
    main_menu_keyboard,
)
from bot.texts import t

router = Router(name="start_lang")


def _welcome_greeting(lang: str) -> str:
    return t(lang, "intro")


async def _open_main(target, lang: str) -> None:
    """Send / edit a polished main-menu screen."""
    text = (
        f"{_welcome_greeting(lang)}\n\n"
        f"{t(lang, 'ask_pick_action')}"
    )
    if isinstance(target, types.Message):
        await target.answer(text, reply_markup=main_menu_keyboard(lang))
    else:
        await target.message.edit_text(text, reply_markup=main_menu_keyboard(lang))


async def _open_picker(target, *, edit: bool) -> None:
    """Send the language picker; if edit=True edit the original message."""
    cur = await mongo.get_lang(target.from_user.id)
    text = t(cur, "start_first_time_prompt") if edit else t(cur, "lang_prompt")
    kb = language_keyboard(cur)
    if isinstance(target, types.Message):
        await target.answer(text, reply_markup=kb)
    else:
        await target.message.edit_text(text, reply_markup=kb)


@router.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    await state.clear()
    user_id = message.from_user.id

    if not await mongo.has_user(user_id):
        # brand-new user — first pick language, then enter menu
        await message.answer(t("hy", "start_first_time_prompt"),
                             reply_markup=language_keyboard("hy"))
        return

    lang = await mongo.get_lang(user_id)
    await message.answer(_welcome_greeting(lang), reply_markup=main_menu_keyboard(lang))


@router.message(Command("lang"))
async def cmd_lang(message: types.Message, state: FSMContext):
    await state.clear()
    await _open_picker(message, edit=False)


@router.callback_query(lambda c: c.data == "menu:home")
async def home_callback(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(_welcome_greeting(lang),
                                 reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:lang")
async def menu_lang(call: types.CallbackQuery):
    """Direct language picker entry from the main menu."""
    await _open_picker(call, edit=True)
    await call.answer()


# Backward-compat: old "settings:lang" callback still routes to the picker.
@router.callback_query(lambda c: c.data == "settings:lang")
async def settings_lang(call: types.CallbackQuery):
    await _open_picker(call, edit=True)
    await call.answer()


# Back-button on the language picker. Returns to main menu (no-op without
# explicit handler caused the "не работает" bug the user reported).
@router.callback_query(lambda c: c.data == "settings:back")
async def settings_back(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    lang = await mongo.get_lang(call.from_user.id)
    text = (
        f"{_welcome_greeting(lang)}\n\n"
        f"{t(lang, 'ask_pick_action')}"
    )
    await call.message.edit_text(text, reply_markup=main_menu_keyboard(lang))
    await call.answer()


@router.callback_query(lambda c: c.data in ("lang:ru", "lang:hy"))
async def language_chosen(call: types.CallbackQuery, state: FSMContext):
    user_id = call.from_user.id
    new_lang = call.data.split(":", 1)[1]
    if new_lang not in ("ru", "hy"):
        await call.answer("⚠️", show_alert=True)
        return

    await mongo.set_lang(user_id, new_lang)
    confirm_key = f"lang_changed_{new_lang}"
    text = (
        f"{t(new_lang, confirm_key)}\n\n"
        f"{_welcome_greeting(new_lang)}\n\n"
        f"{t(new_lang, 'ask_pick_action')}"
    )
    await call.message.edit_text(text, reply_markup=main_menu_keyboard(new_lang))
    await state.clear()
    await call.answer()


@router.callback_query(lambda c: c.data == "menu:settings")
async def menu_settings(call: types.CallbackQuery):
    # Legacy handler — old bots may still hit this. Just route to the picker.
    await _open_picker(call, edit=True)
    await call.answer()


@router.callback_query(lambda c: c.data == "action:cancel")
async def action_cancel(call: types.CallbackQuery):
    lang = await mongo.get_lang(call.from_user.id)
    await call.message.edit_text(t(lang, "cancelled"))
    await call.answer()
