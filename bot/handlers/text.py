"""Text handler — drives the state machine for title, artist, font, and the YouTube flow."""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot.core import fonts, mongo, states
from bot.handlers import youtube_flow
from bot.texts import t


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    data = states.get(user_id)
    step = data.get("step", "")

    if not data:
        return

    # ── YouTube flow first (it owns the input) ─────────
    if step.startswith("yt_"):
        await youtube_flow.handle_yt_text(update, context, user_id, data)
        return

    if step not in ("title", "title_font", "artist", "artist_font"):
        return

    text = update.message.text.strip()
    lang = mongo.get_lang(user_id)

    # ── title input ──────────────────────────────────
    if step == "title":
        states.set_state(user_id, title_raw=text, step="title_font")
        await update.message.reply_text(_font_menu(text, lang))
        return

    # ── title font choice ────────────────────────────
    if step == "title_font":
        if not text.isdigit() or not (1 <= int(text) <= 10):
            await update.message.reply_text(t(lang, "invalid_font"))
            return
        states.set_state(
            user_id,
            title=fonts.apply_font(data["title_raw"], int(text)),
            step="artist",
        )
        await update.message.reply_text(t(lang, "ask_artist"))
        return

    # ── artist input ─────────────────────────────────
    if step == "artist":
        states.set_state(user_id, artist_raw=text, step="artist_font")
        await update.message.reply_text(_font_menu(text, lang))
        return

    # ── artist font choice ───────────────────────────
    if step == "artist_font":
        if not text.isdigit() or not (1 <= int(text) <= 10):
            await update.message.reply_text(t(lang, "invalid_font"))
            return
        states.set_state(
            user_id,
            artist=fonts.apply_font(data["artist_raw"], int(text)),
            step="photo",
        )
        await update.message.reply_text(t(lang, "ask_photo"))
        return


def _font_menu(sample: str, lang: str) -> str:
    """Build the font picker message for the given language."""
    header = t(lang, "font_header")
    footer = t(lang, "font_footer")
    return fonts.font_menu(sample, header, footer)
