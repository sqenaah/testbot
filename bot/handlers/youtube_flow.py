"""YouTube → LuxSaver flow.

States (in core.states):
  yt_waiting_query  → user is typing a song name
  yt_picking        → user must pick a video from the list
  yt_downloading    → download in progress (lock step)
"""
from __future__ import annotations

import asyncio
import os
import shutil

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputFile,
    Update,
)
from telegram.ext import ContextTypes

from bot.core import id3_editor, luxsaver, mongo, states, youtube
from bot.config import (
    COVERS_DIR,
    DOWNLOADS_DIR,
    YT_AUDIO_DIR,
    YT_COVERS_DIR,
)
from bot.texts import t


# ── /youtube ───────────────────────────────────────────

async def youtube_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    lang = mongo.get_lang(user_id)
    states.set_state(user_id, step="yt_waiting_query")
    await update.message.reply_text(
        t(lang, "yt_ask_query"),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(lang, "yt_back"), callback_data="yt_back")]
        ]),
    )


# ── text handler entry (called from text.py) ──────────

async def handle_yt_text(update: Update, context: ContextTypes.DEFAULT_TYPE,
                         user_id: int, data: dict) -> bool:
    """Returns True if the input was consumed (so text.py stops)."""
    step = data.get("step", "")
    lang = mongo.get_lang(user_id)
    query = update.message.text.strip()

    if step == "yt_waiting_query":
        await update.message.reply_text(t(lang, "yt_searching"))
        try:
            results = await youtube.search_videos(query, max_results=5)
        except Exception as e:
            await update.message.reply_text(
                t(lang, "yt_err_generic").format(error=str(e))
            )
            states.clear(user_id)
            return True

        if not results:
            await update.message.reply_text(t(lang, "yt_no_results"))
            return True

        # show list of buttons
        buttons = [
            [InlineKeyboardButton(
                f"🎬 {i+1}. {r['title']} — {r['channel']}",
                callback_data=f"yt_pick:{r['id']}",
            )]
            for i, r in enumerate(results)
        ]
        buttons.append([InlineKeyboardButton(
            t(lang, "yt_back"), callback_data="yt_back",
        )])

        states.set_state(
            user_id,
            step="yt_picking",
            yt_results=results,
        )
        await update.message.reply_text(
            t(lang, "yt_pick_one"),
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return True

    return False


# ── callback handler entry ────────────────────────────

async def handle_yt_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Returns True if the callback was consumed."""
    query = update.callback_query
    user_id = query.from_user.id
    await query.answer()
    lang = mongo.get_lang(user_id)
    data = states.get(user_id)

    # back button — works in any yt_* state
    if query.data == "yt_back":
        states.clear(user_id)
        await query.edit_message_text(t(lang, "start"))
        return True

    # user picked a result
    if query.data.startswith("yt_pick:"):
        if not data or data.get("step") != "yt_picking":
            await query.edit_message_text(t(lang, "stale"))
            return True
        vid_id = query.data.split(":", 1)[1]
        results = data.get("yt_results", [])
        picked = next((r for r in results if r["id"] == vid_id), None)
        if not picked:
            await query.edit_message_text(t(lang, "yt_no_results"))
            return True

        await query.edit_message_text(t(lang, "yt_downloading"))

        try:
            result = await luxsaver.download_audio(picked["url"], user_id)
        except TimeoutError:
            await query.edit_message_text(t(lang, "yt_err_timeout"))
            states.clear(user_id)
            return True
        except Exception as e:
            await query.edit_message_text(
                t(lang, "yt_err_generic").format(error=str(e)[:120])
            )
            states.clear(user_id)
            return True

        # Persist to state as a pending song, surface to user with action buttons
        states.set_state(
            user_id,
            step="yt_done",
            yt_audio_path=result.file_path,
            yt_thumb_path=result.thumb_path,
            yt_title_raw=result.title,
            yt_artist_raw=result.artist,
        )

        thumb = None
        if result.thumb_path and os.path.exists(result.thumb_path):
            thumb = InputFile(open(result.thumb_path, "rb"), filename="cover.jpg")

        with open(result.file_path, "rb") as af:
            await context.bot.send_audio(
                chat_id=user_id,
                audio=InputFile(af, filename=os.path.basename(result.file_path)),
                title=result.title,
                performer=result.artist,
                thumbnail=thumb,
                read_timeout=60,
                write_timeout=60,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(t(lang, "yt_add"),  callback_data="yt_save")],
                    [InlineKeyboardButton(t(lang, "yt_edit"), callback_data="yt_edit")],
                    [InlineKeyboardButton(t(lang, "yt_back"), callback_data="yt_back")],
                ]),
            )
        # delete the format-picker message
        try:
            await query.delete_message()
        except Exception:
            pass
        return True

    # save to playlist
    if query.data == "yt_save":
        if not data or data.get("step") != "yt_done":
            await query.edit_message_text(t(lang, "stale"))
            return True
        _save_yt_song(user_id, data)
        await query.edit_message_text(t(lang, "yt_added"))
        states.clear(user_id)
        return True

    # edit — go through the same add-song editing flow
    if query.data == "yt_edit":
        if not data or data.get("step") != "yt_done":
            await query.edit_message_text(t(lang, "stale"))
            return True

        # Reuse the standard add-song state machine: title → font → artist → font → photo
        states.set_state(
            user_id,
            step="title",
            file_id="",  # will be re-uploaded later
            file_name=os.path.basename(data["yt_audio_path"]),
            audio_path=data["yt_audio_path"],  # pre-loaded
            title_raw=data["yt_title_raw"],
            artist_raw=data["yt_artist_raw"],
            edit_mode=True,
        )
        await query.edit_message_text(t(lang, "ask_title"))
        return True

    return False


# ── persistence helper ─────────────────────────────────

def _save_yt_song(user_id: int, data: dict) -> None:
    """Move YT-downloaded assets into the canonical playlist paths + tag them."""
    src_audio = data["yt_audio_path"]
    src_thumb = data.get("yt_thumb_path")

    safe_name = os.path.basename(src_audio)
    final_audio = str(DOWNLOADS_DIR / f"{user_id}_{safe_name}")
    shutil.move(src_audio, final_audio)

    final_thumb = str(COVERS_DIR / f"{user_id}.jpg")
    if src_thumb and os.path.exists(src_thumb):
        shutil.move(src_thumb, final_thumb)

    # Embed ID3 tags (id3_editor handles missing cover)
    try:
        id3_editor.apply_tags(
            final_audio, data["yt_title_raw"], data["yt_artist_raw"], final_thumb,
        )
    except Exception:
        pass

    mongo.append_song(user_id, {
        "title": data["yt_title_raw"],
        "artist": data["yt_artist_raw"],
        "original_name": safe_name,
        "audio_path": final_audio,
        "cover_path": final_thumb,
        "file_id": "",
    })
