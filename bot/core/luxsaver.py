"""Telethon wrapper around @LuxSaverBot.

Flow:
  1. send YouTube URL to @LuxSaverBot
  2. wait for the format-picker message (detected by inline buttons)
  3. click the inline button labelled "🎶 Audio" (or equivalent)
  4. wait for the resulting audio file
  5. return the downloaded file path + metadata
"""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Optional

from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.types import Message

from bot.config import (
    TELETHON_API_ID,
    TELETHON_API_HASH,
    TELETHON_SESSION,
    LUX_BOT_USERNAME,
    YT_AUDIO_DIR,
)


@dataclass
class AudioResult:
    file_path: str
    title: str
    artist: str
    duration: Optional[int] = None
    thumb_path: Optional[str] = None


# ── Single shared client ───────────────────────────────
_client: Optional[TelegramClient] = None
_client_lock = asyncio.Lock()


async def get_client() -> TelegramClient:
    """Lazy-init the Telethon client. Re-uses it across calls."""
    global _client
    if _client is not None and _client.is_connected():
        return _client
    async with _client_lock:
        if _client is not None and _client.is_connected():
            return _client
        _client = TelegramClient(
            StringSession(TELETHON_SESSION),
            TELETHON_API_ID,
            TELETHON_API_HASH,
        )
        await _client.connect()
        if not await _client.is_user_authorized():
            await _client.disconnect()
            _client = None
            raise RuntimeError("Telethon session is not authorized")
    return _client


# ── Public API ─────────────────────────────────────────

async def download_audio(youtube_url: str, user_id: int) -> AudioResult:
    """Download the audio track for a YouTube URL through @LuxSaverBot.

    Raises on timeout or if the bot rejects the URL.
    """
    client = await get_client()
    bot_peer = await client.get_entity(LUX_BOT_USERNAME)

    # 1) Send the URL
    sent: Message = await client.send_message(bot_peer, youtube_url)
    sent_id = sent.id
    sent_ts = sent.date

    # 2) Wait for the format-picker message from LuxSaver.
    # Note: bot conversations don't support reply_to in iter_messages
    # (causes PeerIdInvalid), so we filter by date and content.
    picker: Optional[Message] = None
    for _ in range(60):  # up to ~60s
        await asyncio.sleep(1)
        async for msg in client.iter_messages(bot_peer, limit=20):
            if msg.id == sent_id:
                continue
            if msg.date and sent_ts and msg.date < sent_ts:
                continue
            if msg.buttons:
                picker = msg
                break
        if picker:
            break

    if not picker:
        raise TimeoutError("LuxSaver didn't reply with format options")

    # 3) Find the 🎶 Audio button (case-insensitive substring match)
    audio_btn = _find_audio_button(picker)
    if not audio_btn:
        raise RuntimeError("No audio button found on LuxSaver picker")

    await audio_btn.click()

    # 4) Wait for the resulting audio message
    audio_msg: Optional[Message] = None
    picker_id = picker.id
    for _ in range(120):  # up to 2 minutes
        await asyncio.sleep(1)
        async for msg in client.iter_messages(bot_peer, limit=30):
            if msg.id in (sent_id, picker_id):
                continue
            if msg.date and sent_ts and msg.date < sent_ts:
                continue
            if msg.audio or (msg.document and _is_audio_mime(msg)):
                audio_msg = msg
                break
        if audio_msg:
            break

    if not audio_msg:
        raise TimeoutError("LuxSaver didn't return an audio file")

    # 5) Download to disk
    out_path = str(YT_AUDIO_DIR / f"{user_id}_{audio_msg.id}.mp3")
    await client.download_media(audio_msg, file=out_path)

    title, artist = _extract_meta(audio_msg)
    thumb_path = await _download_thumb(audio_msg, user_id, audio_msg.id)

    return AudioResult(
        file_path=out_path,
        title=title,
        artist=artist,
        duration=audio_msg.audio.duration if audio_msg.audio else None,
        thumb_path=thumb_path,
    )


# ── Helpers ────────────────────────────────────────────

def _find_audio_button(message: Message):
    """Locate the '🎶 Audio' (or similar) button on a message."""
    if not message.buttons:
        return None
    keywords = ("audio", "🎶", "♫", "music", "mp3")
    for row in message.buttons:
        for btn in row:
            label = (btn.text or "").lower()
            if any(k in label for k in keywords):
                return btn
    # fall back: pick the LAST button (LuxSaver usually puts audio last)
    for row in reversed(message.buttons):
        for btn in row:
            if btn.text:
                return btn
    return None


def _is_audio_mime(message: Message) -> bool:
    doc = message.document
    if not doc:
        return False
    mime = getattr(doc, "mime_type", "") or ""
    return mime.startswith("audio/")


def _extract_meta(message: Message) -> tuple[str, str]:
    """Extract (title, artist) from a LuxSaver audio message."""
    title = "—"
    artist = "—"

    audio = message.audio
    if audio:
        title = getattr(audio, "title", None) or "—"
        artist = getattr(audio, "performer", None) or "—"

    if title == "—" and message.message:
        # Sometimes the bot writes a caption like "Artist - Title"
        text = message.message.strip()
        if " - " in text:
            a, t = text.split(" - ", 1)
            artist, title = a.strip(), t.strip()
        else:
            title = text

    return title, artist


async def _download_thumb(message: Message, user_id: int, msg_id: int) -> Optional[str]:
    """Try to download a cover thumbnail attached to the audio message."""
    try:
        if not message.audio or not message.audio.thumbs:
            return None
        thumb_path = str(YT_AUDIO_DIR / f"{user_id}_{msg_id}_thumb.jpg")
        await message.client.download_media(
            message.audio.thumbs[-1], file=thumb_path
        )
        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
            return thumb_path
    except Exception:
        pass
    return None


async def shutdown() -> None:
    """Disconnect the Telethon client (call on app shutdown)."""
    global _client
    if _client is not None and _client.is_connected():
        await _client.disconnect()
    _client = None
