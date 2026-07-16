"""YouTube → LuxSaver flow, rewritten on aiogram 3.

After LuxSaver returns the audio bytes we send ONE message:

    [ 🎧 audio player + cover ]   ← single Telegram audio
    [ ➕ Add  │ ✏️ Edit ]          ← inline buttons UNDER the audio
    [ ❌ Cancel ]

The audio IS the action menu — no separate text bubble, no separate
'yt_done' screen. The user either:
  * taps ➕ Add  → song lands in their playlist,
  * taps ✏️ Edit → switches to the AddSong flow with the LuxSaver
    caption pre-filled, or
  * taps ❌ Cancel → discard the song, back to main menu.
"""
from __future__ import annotations

from aiogram import Bot, F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from bot.core import luxsaver, mongo, youtube
from bot.core.states import AddSong
from bot.handlers import preview
from bot.handlers.playlist import record_download, record_edit, record_search
from bot.handlers.ui import (
    add_or_edit_keyboard,
    add_or_edit_keyboard_with_share,
    cancel_keyboard,
    empty_keep_keyboard,
    main_menu_keyboard,
    yt_pick_keyboard,
)
from bot.texts import t

# Best-effort limit for send_audio on the Bot API.
_AUDIO_MAX_BYTES = 50 * 1024 * 1024

router = Router(name="youtube")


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
    await _safe_edit_text(
        call.message,
        t(lang, "yt_ask_query"),
        reply_markup=cancel_keyboard(lang),
    )
    await call.answer()


# ── User typed a search query ──────────────────────────

@router.message(F.text, lambda m: True)
async def universal_text(message: types.Message, state: FSMContext):
    cur_state = await state.get_state()
    if cur_state != "yt:waiting_query":
        return  # not our concern; let other routers / states handle it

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
        await _safe_edit_text(
            msg,
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        return

    if not results:
        await _safe_edit_text(
            msg,
            t(lang, "yt_no_results"),
            reply_markup=_back(lang),
        )
        await state.clear()
        return

    await state.update_data(
        yt_results=[results, [r["id"] for r in results]],
        yt_channels={r["id"]: r.get("channel") for r in results},
    )
    await state.set_state("yt:picking")

    preview_lines = [t(lang, "yt_results_found").format(count=len(results))]
    for idx, result in enumerate(results[:6], start=1):
        title = (result.get("title") or "—").strip()[:70]
        channel = (result.get("channel") or "—").strip()[:40]
        duration = _fmt_dur(result.get("duration"))
        preview_lines.append(
            f"\n{idx}. 🎵 <b>{title}</b>\n   🎤 {channel}\n   ⏱ {duration or '—'}"
        )

    await _safe_edit_text(
        msg,
        "\n".join(preview_lines),
        parse_mode="HTML",
        reply_markup=yt_pick_keyboard(lang, results),
    )


# ── User picked a video ────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("yt:pick:"))
async def yt_pick(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()

    pair = data.get("yt_results")
    if not pair:
        await _safe_edit_text(call.message, t(lang, "stale"))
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

    # Show a 'downloading…' status. We edit it to 'stale' at the end so
    # the audio message is the only thing on the user's screen.
    progress = await _safe_edit_text(call.message, t(lang, "yt_progress_title"))

    await state.set_state("yt:downloading")

    try:
        result = await luxsaver.download_audio(
            picked["url"],
            call.from_user.id,
            fallback_channel=picked.get("channel"),
        )
    except TimeoutError:
        await _safe_edit_text(
            progress,
            t(lang, "yt_err_timeout"),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return
    except Exception as e:
        await _safe_edit_text(
            progress,
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    if not result.file_bytes:
        await _safe_edit_text(
            progress,
            t(lang, "yt_err_empty"),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    if not getattr(result, "title", None) and not getattr(result, "artist", None):
        result.title = picked.get("title") or "Untitled"
        result.artist = picked.get("channel") or "Unknown artist"

    # Stash the song in FSM state so the add/edit/cancel buttons can act
    # on it without re-running LuxSaver.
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

    # Send ONE audio message with the add/edit/cancel buttons attached.
    # If we can, we send as audio (player + cover). If not, we fall back
    # to send_document but STILL attach the same keyboard, so the UX is
    # consistent.
    try:
        await _send_audio_with_actions(
            bot, call.from_user.id, result, lang, state,
        )
        record_download()
    except Exception as e:
        await _safe_edit_text(
            progress,
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    # Remember the file_id the first time around.
    first_id = ""
    # Note: file_id will be set when user saves from preview
    await state.update_data(yt_sent_file_id=first_id)

    # Replace the progress text with a short status that points to the
    # audio message above. The actual buttons are on the audio itself.
    await _safe_edit_text(
        progress,
        t(lang, "yt_done_inline").format(
            title=result.title,
            artist=result.artist,
            duration=_fmt_dur(result.duration),
        ),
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


# ── Buttons UNDER the YouTube audio ────────────────────
#
# We reuse the same add/edit/cancel callbacks as the AddSong flow. The
# only difference is that AddSong reads 'pending_song' from state while
# YT reads 'yt_title_raw' / 'yt_file_bytes' / etc. So we add two thin
# wrappers here that translate YT state into the same Mongo write.

@router.callback_query(
    lambda c: c.data in ("add:confirm", "add:edit", "add:cancel"),
)
async def yt_preview_buttons(call: types.CallbackQuery, state: FSMContext, bot: Bot):
    # Only act when the YT flow actually owns the state. This keeps us
    # from clashing with the AddSong.confirm handler that uses the same
    # callback_data but different state.
    if await state.get_state() != "yt:done":
        return
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()

    if call.data == "add:confirm":
        title = data.get("yt_title_raw") or "—"
        artist = data.get("yt_artist_raw") or "—"
        file_id = data.get("yt_sent_file_id") or ""
        file_name = data.get("yt_file_name") or "track.mp3"

        if (title and title != "—" and artist and artist != "—"
                and await mongo.has_song(call.from_user.id, title, artist)):
            try:
                await call.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            await call.message.answer(
                t(lang, "duplicate").format(title=title, artist=artist),
                reply_markup=main_menu_keyboard(lang),
            )
            await state.clear()
            await call.answer()
            return

        await mongo.append_song(call.from_user.id, {
            "title": title,
            "artist": artist,
            "original_name": file_name,
            "audio_bytes_size": len(data.get("yt_file_bytes") or b""),
            "file_id": file_id,
        })
        record_edit()

        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await call.message.answer(
            t(lang, "yt_added").format(title=title, artist=artist),
            reply_markup=main_menu_keyboard(lang),
        )
        await state.clear()
        await call.answer(t(lang, "ok"))
        return

    if call.data == "add:edit":
        # Hand off to AddSong flow with the LuxSaver metadata pre-loaded.
        await state.set_state(AddSong.title_input)
        await state.update_data(
            orig_title=data.get("yt_title_raw") or "",
            orig_artist=data.get("yt_artist_raw") or "",
            orig_cover=data.get("yt_thumb_bytes"),
            file_id=data.get("yt_sent_file_id") or "",
            file_name=data.get("yt_file_name") or "track.mp3",
        )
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


# ── "Re-download" / "More search" / "Cancel" ──────────

@router.callback_query(lambda c: c.data == "yt:redownload")
async def yt_redownload(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    data = await state.get_data()
    url = data.get("yt_url")
    if not url:
        await _safe_edit_text(
            call.message,
            t(lang, "stale"),
            reply_markup=main_menu_keyboard(lang),
        )
        await state.clear()
        await call.answer()
        return
    await state.set_state("yt:downloading")
    progress = await _safe_edit_text(call.message, t(lang, "yt_progress_title"))
    try:
        result = await luxsaver.download_audio(
            url,
            call.from_user.id,
            fallback_channel=data.get("yt_channel"),
        )
    except Exception as e:
        await _safe_edit_text(
            progress,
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

    try:
        await _send_audio_with_actions(call.bot, call.from_user.id, result, lang, state)
        record_download()
    except Exception as e:
        await _safe_edit_text(
            progress,
            t(lang, "yt_err_generic").format(error=str(e)[:200]),
            reply_markup=_back(lang),
        )
        await state.clear()
        await call.answer()
        return

    await _safe_edit_text(
        progress,
        t(lang, "yt_done_inline").format(
            title=result.title,
            artist=result.artist,
            duration=_fmt_dur(result.duration),
        ),
    )
    await call.answer()


@router.callback_query(lambda c: c.data == "yt:cancel")
async def yt_cancel(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.clear()
    await _safe_edit_text(
        call.message,
        _welcome(lang),
        reply_markup=main_menu_keyboard(lang),
    )
    await call.answer()


@router.callback_query(lambda c: c.data == "yt:more")
async def yt_more(call: types.CallbackQuery, state: FSMContext):
    lang = await mongo.get_lang(call.from_user.id)
    await state.set_state("yt:waiting_query")
    await _safe_edit_text(
        call.message,
        t(lang, "yt_ask_query"),
        reply_markup=cancel_keyboard(lang),
    )
    await call.answer()


def _welcome(lang: str) -> str:
    return t(lang, "intro")


# ── Low-level send helper ─────────────────────────────

async def _send_audio_with_actions(
    bot: Bot,
    user_id: int,
    result: luxsaver.AudioResult,
    lang: str,
    state: FSMContext,
):
    """Show song preview instead of direct audio message."""
    
    # Store audio data in state for later saving
    await state.update_data(
        preview_audio_bytes=result.file_bytes,
        preview_file_name=result.file_name,
        preview_file_id="",  # Will be set after re-upload
    )
    
    # Show preview with metadata
    await preview.show_song_preview(
        bot=bot,
        user_id=user_id,
        title=result.title or "—",
        artist=result.artist or "—",
        duration=int(result.duration or 0),
        file_size=len(result.file_bytes),
        cover_bytes=result.thumb_bytes,
        state=state,
        lang=lang,
    )
