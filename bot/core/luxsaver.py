"""Telethon wrapper around @LuxSaverBot.

Flow:
  1. send YouTube URL to @LuxSaverBot
  2. wait for the format-picker message (detected by inline buttons)
  3. click the inline button labelled "🎶 Audio" (or equivalent)
  4. wait for the resulting audio file
  5. return downloaded bytes + metadata (caller uploads it via Bot API)

Note: LuxSaver replies with a Telegram *Document* (mp3 wrapped in a generic
document) — *not* a proper `MessageMediaAudio`. We must therefore fall back
to `Document` attributes when `Audio` is missing. The previous code crashed
with "'Document' object has no attribute 'duration'". This version handles
both shapes safely.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Optional

from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.types import Message

from bot.config import (
    LUX_BOT_USERNAME,
    TELETHON_API_HASH,
    TELETHON_API_ID,
    TELETHON_SESSION,
)


@dataclass
class AudioResult:
    file_bytes: bytes
    title: str
    artist: str
    duration: Optional[int] = None
    file_name: str = "track.mp3"
    thumb_bytes: Optional[bytes] = None
    mime_type: str = "audio/mpeg"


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


# ── Public API ──────────────────────────────────────────

async def download_audio(youtube_url: str, _user_id: int) -> AudioResult:
    """Download the audio track for a YouTube URL through @LuxSaverBot.

    Returns an `AudioResult` whose `file_bytes` the caller streams back to
    the user via the regular Bot API (no temp files required).
    """
    client = await get_client()
    bot_peer = await client.get_entity(LUX_BOT_USERNAME)

    # 1) Send the URL
    sent: Message = await client.send_message(bot_peer, youtube_url)
    sent_id = sent.id
    sent_ts = sent.date

    # 2) Wait for the format-picker message from LuxSaver (≤60s).
    picker: Optional[Message] = None
    for _ in range(60):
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

    audio_btn = _find_audio_button(picker)
    if not audio_btn:
        raise RuntimeError("No audio button found on LuxSaver picker")

    await audio_btn.click()

    # 4) Wait for the resulting audio message.
    audio_msg: Optional[Message] = None
    picker_id = picker.id
    for _ in range(120):  # up to 2 minutes
        await asyncio.sleep(1)
        async for msg in client.iter_messages(bot_peer, limit=30):
            if msg.id in (sent_id, picker_id):
                continue
            if msg.date and sent_ts and msg.date < sent_ts:
                continue
            if _is_audio_like(msg):
                audio_msg = msg
                break
        if audio_msg:
            break

    if not audio_msg:
        raise TimeoutError("LuxSaver didn't return an audio file")

    # 5) Download into memory — no temp file.
    file_bytes = await client.download_media(audio_msg, file=bytes)
    if not isinstance(file_bytes, (bytes, bytearray)) or len(file_bytes) == 0:
        raise RuntimeError("LuxSaver returned an empty audio payload")

    title, artist, duration = _extract_meta(audio_msg)
    file_name = _extract_file_name(audio_msg)
    mime_type = _extract_mime(audio_msg)
    thumb_bytes = await _download_thumb(client, audio_msg)

    return AudioResult(
        file_bytes=bytes(file_bytes),
        title=title,
        artist=artist,
        duration=duration,
        file_name=file_name,
        thumb_bytes=thumb_bytes,
        mime_type=mime_type,
    )


# ── Helpers ─────────────────────────────────────────────

def _find_audio_button(message: Message):
    """Locate the '🎶 Audio' (or similar) button on a message."""
    if not message.buttons:
        return None
    keywords = ("audio", "🎶", "♫", "music", "mp3", "audio")
    for row in message.buttons:
        for btn in row:
            label = (btn.text or "").lower()
            if any(k in label for k in keywords):
                return btn
    # fallback: pick the LAST non-empty button (LuxSaver typically puts audio last)
    for row in reversed(message.buttons):
        for btn in reversed(row):
            if btn.text:
                return btn
    return None


def _is_audio_like(message: Message) -> bool:
    """Detect either proper Audio attribute *or* a Document with audio mime."""
    if getattr(message, "audio", None):
        return True
    doc = getattr(message, "document", None)
    if doc is None:
        return False
    mime = getattr(doc, "mime_type", "") or ""
    return mime.startswith("audio/")


def _extract_meta(message: Message) -> tuple[str, str, Optional[int]]:
    """Extract (title, artist, duration) from a LuxSaver audio message.

    Safe for both `Audio` and `Document` payloads. The bot originally only
    read Audio-typed fields and ignored Document attributes, which is why
    files came through with no title, no artist and a generic `track.mp3`
    filename. Now we read both shapes and fall back to the caption.
    """
    title = "—"
    artist = "—"
    duration: Optional[int] = None

    audio = getattr(message, "audio", None)
    if audio is not None:
        t = getattr(audio, "title", None)
        a = getattr(audio, "performer", None)
        if t:
            title = t
        if a:
            artist = a
        for attr in getattr(audio, "attributes", []) or []:
            d = getattr(attr, "duration", None)
            if isinstance(d, int):
                duration = d
                break

    doc = getattr(message, "document", None)
    if doc is not None:
        for attr in getattr(doc, "attributes", []) or []:
            d = getattr(attr, "duration", None)
            if isinstance(d, int) and duration is None:
                duration = d

    # Caption is the richest source for LuxSaver bot replies
    # (typical format: "Artist - Title" or "Title · Artist").
    raw_text = (getattr(message, "message", "") or "").strip()
    if raw_text:
        parsed = _parse_caption(raw_text)
        if parsed:
            a, t = parsed
            if title == "—":
                title = t
            if artist == "—":
                artist = a

    return title, artist, duration


def _parse_caption(text: str) -> Optional[tuple[str, str]]:
    """Parse a LuxSaver-style caption into (artist, title).

    Supports common separators used by audio bots: ' - ', ' – ', ' — ', ' · '.
    Returns None if no separator is found.
    """
    if not text:
        return None
    for sep in (" — ", " – ", " · ", " - "):
        if sep in text:
            left, right = text.split(sep, 1)
            return left.strip(), right.strip()
    return None


def _extract_file_name(message: Message) -> str:
    """Return a sensible filename with the original extension.

    LuxSaver typically sends the file as a Document whose
    DocumentAttributeFilename carries the real name (e.g. 'Song.mp3').
    """
    audio = getattr(message, "audio", None)
    if audio is not None:
        for attr in getattr(audio, "attributes", []) or []:
            fn = getattr(attr, "file_name", None)
            if fn:
                return _ensure_audio_extension(fn, _audio_mime(audio))

    doc = getattr(message, "document", None)
    if doc is not None:
        for attr in getattr(doc, "attributes", []) or []:
            fn = getattr(attr, "file_name", None)
            if fn:
                return _ensure_audio_extension(fn, _doc_mime(doc))
        fn = getattr(doc, "file_name", None)
        if fn:
            return _ensure_audio_extension(fn, _doc_mime(doc))

    # Fallback: derive a clean name from the (artist, title) tuple we know.
    title, artist, _ = _extract_meta(message)
    base = _slug(title) or "track"
    return f"{artist} - {base}.mp3".strip(" -")


def _audio_mime(audio) -> str:
    return getattr(audio, "mime_type", None) or "audio/mpeg"


def _doc_mime(doc) -> str:
    return getattr(doc, "mime_type", None) or "audio/mpeg"


_AUDIO_EXT = {
    "audio/mpeg":    "mp3",
    "audio/mp3":     "mp3",
    "audio/aac":     "aac",
    "audio/m4a":     "m4a",
    "audio/mp4":     "m4a",
    "audio/x-m4a":   "m4a",
    "audio/ogg":     "ogg",
    "audio/opus":    "opus",
    "audio/flac":    "flac",
    "audio/x-wav":   "wav",
    "audio/wav":     "wav",
}


def _ensure_audio_extension(name: str, mime: str) -> str:
    """If the filename lacks an audio extension, append one based on MIME."""
    if "." in name.rsplit("/", 1)[-1]:
        return name
    ext = _AUDIO_EXT.get((mime or "").lower())
    if not ext:
        return f"{name}.mp3"
    return f"{name}.{ext}"


def _slug(s: str) -> str:
    """Make a filesystem-safe slug for a track title."""
    import re
    s = (s or "").strip()
    if not s or s == "—":
        return ""
    s = re.sub(r"[\\/:*?\"<>|]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:80]


def _extract_mime(message: Message) -> str:
    audio = getattr(message, "audio", None)
    if audio is not None:
        m = getattr(audio, "mime_type", None)
        if m:
            return m
    doc = getattr(message, "document", None)
    if doc is not None:
        return getattr(doc, "mime_type", None) or "audio/mpeg"
    return "audio/mpeg"


async def _download_thumb(client: TelegramClient, message: Message) -> Optional[bytes]:
    """Try to fetch the cover thumbnail attached to the audio message.

    LuxSaver sometimes sends the cover as a separate photo message a few
    seconds before the audio. We look at the most recent few messages and
    grab the newest photo whose ID is greater than the audio's.
    """
    try:
        audio = getattr(message, "audio", None)
        if audio is not None:
            thumbs = getattr(audio, "thumbs", None) or []
            if thumbs:
                data = await client.download_media(thumbs[-1], file=bytes)
                if isinstance(data, (bytes, bytearray)) and len(data) > 0:
                    return bytes(data)
    except Exception:
        pass

    # Look for a recently sent photo from the same bot (cover usually preceeds audio).
    try:
        bot_peer = await client.get_entity(LUX_BOT_USERNAME)
        async for msg in client.iter_messages(bot_peer, limit=10):
            if msg.id >= message.id:
                continue
            if getattr(msg, "photo", None):
                data = await client.download_media(msg, file=bytes)
                if isinstance(data, (bytes, bytearray)) and len(data) > 0:
                    return bytes(data)
    except Exception:
        pass
    return None


# Keep import referenced (silences "unused import" warnings)


async def shutdown() -> None:
    """Disconnect the Telethon client (called on app shutdown)."""
    global _client
    if _client is not None and _client.is_connected():
        await _client.disconnect()
    _client = None
