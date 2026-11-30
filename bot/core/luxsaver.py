"""Telethon wrapper around @LuxSaverBot.

Flow:
  1. send YouTube URL to @LuxSaverBot
  2. wait for the format-picker message (detected by inline buttons)
  3. click the inline button labelled "🎶 Audio" (or equivalent)
  4. wait for the resulting audio file
  5. return downloaded bytes + metadata (caller uploads it via Bot API)

This version is hardened against LuxSaver quirks:
  * LuxSaver replies with a Telegram *Document* (mp3 wrapped in a generic
    document) — *not* a proper ``MessageMediaAudio``. We therefore look at
    Document attributes, file name AND caption to extract real metadata.
  * Duration can come from any of: ``Audio.duration``, document attribute
    ``DocumentAttributeAudio.duration``, OR a ``m:ss`` token in the caption
    / file name.
  * The caption sometimes contains noise like "🎧 Нажми чтобы скачать".
    We strip such noise before splitting on " - " / " — " etc.
  * If we cannot determine the artist from any source, we use the channel
    name (i.e. the YouTube uploader) as a sane fallback, NEVER a generic
    placeholder glued to the title.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Optional, Tuple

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

# All LuxSaver conversations share ONE user account, so replies interleave
# in a single chat. Without serialization, two concurrent downloads would
# each pick up the *other* request's audio reply — the wrong song would be
# delivered. Serialize the whole request/response cycle.
_download_lock = asyncio.Lock()


async def download_audio(
    youtube_url: str,
    user_id: int,
    *,
    fallback_channel: Optional[str] = None,
) -> AudioResult:
    async with _download_lock:
        return await _download_audio_unlocked(
            youtube_url, user_id, fallback_channel=fallback_channel
        )


async def _download_audio_unlocked(
    youtube_url: str,
    user_id: int,
    *,
    fallback_channel: Optional[str] = None,
) -> AudioResult:
    """Download the audio track for a YouTube URL through @LuxSaverBot.

    Returns an :class:`AudioResult` whose ``file_bytes`` the caller streams
    back to the user via the regular Bot API (no temp files required).

    ``fallback_channel`` is the YouTube uploader name (from yt-dlp). It is
    used as the artist when the LuxSaver reply carries no usable artist
    information, so the user never sees a weird glued "title - title"
    string.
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

    title, artist, duration = _extract_meta(audio_msg, fallback_channel=fallback_channel)
    file_name = _extract_file_name(audio_msg, title=title, artist=artist)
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
    if mime.startswith("audio/"):
        return True
    # Some LuxSaver replies arrive as a generic octet-stream document with
    # an audio file name. Be a bit lenient and accept any document whose
    # file_name ends in a known audio extension.
    fn = (getattr(doc, "file_name", "") or "").lower()
    return fn.endswith((".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wav"))


# ── Metadata extraction (hardened) ─────────────────────

# Captions from LuxSaver sometimes look like one of:
#   "Artist - Title"
#   "Artist — Title"
#   "Artist - Title  ⏱ 3:45"
#   "🎵 Artist - Title\n\nСкачать..."
#   "Title by Artist"
# We strip URLs / noise / "Скачать" / "Download" / etc. before splitting.

_NOISE_PATTERNS = [
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"t\.me/\S+", re.IGNORECASE),
    re.compile(r"@\w+"),
    re.compile(r"скачать", re.IGNORECASE),
    re.compile(r"download", re.IGNORECASE),
    re.compile(r"нажми", re.IGNORECASE),
    re.compile(r"press", re.IGNORECASE),
    re.compile(r"🎵|🎶|♫|🎧|⬇️|🔗"),
    re.compile(r"\bmp3\b", re.IGNORECASE),
]

# Trailing duration token like "3:45" or "1:02:33"
_DURATION_RE = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")

# File-name duration like "3.45" or "1-02-33" used by some bots
_FILENAME_DUR_RE = re.compile(r"(\d{1,2})[-.](\d{2})(?:[-.](\d{2}))?")


def _clean_caption(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    for pat in _NOISE_PATTERNS:
        cleaned = pat.sub(" ", cleaned)
    # collapse whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _parse_duration_token(token: str) -> Optional[int]:
    """Convert 'm:ss' or 'h:mm:ss' to seconds. Returns None on garbage."""
    if not token:
        return None
    parts = token.split(":")
    try:
        parts = [int(p) for p in parts]
    except ValueError:
        return None
    if not parts or any(p < 0 for p in parts):
        return None
    if len(parts) == 2:  # m:ss
        m, s = parts
        if s >= 60:
            return None
        return m * 60 + s
    if len(parts) == 3:  # h:mm:ss
        h, m, s = parts
        if m >= 60 or s >= 60:
            return None
        return h * 3600 + m * 60 + s
    return None


def _extract_duration_from_text(text: str) -> Optional[int]:
    if not text:
        return None
    m = _DURATION_RE.search(text)
    if m:
        secs = _parse_duration_token(m.group(1))
        if secs is not None and secs > 0:
            return secs
    return None


def _parse_caption(text: str) -> Optional[Tuple[str, str]]:
    """Parse a LuxSaver-style caption into ``(artist, title)``.

    Supports common separators used by audio bots: `` - ``, `` – ``, `` — ``,
    `` · ``. Also handles the ``"Title by Artist"`` pattern.

    Returns None if no separator is found AND we couldn't detect a "by" pattern.
    """
    cleaned = _clean_caption(text)
    if not cleaned:
        return None

    # 1) "Artist - Title" / "Artist — Title" / ...
    for sep in (" — ", " – ", " · ", " - "):
        if sep in cleaned:
            left, right = cleaned.split(sep, 1)
            left, right = left.strip(), right.strip()
            if left and right:
                # If the right side still contains a separator, take only
                # the part before any embedded " - " (some captions chain).
                for inner in (" - ", " — ", " · "):
                    if inner in right:
                        right = right.split(inner, 1)[0].strip()
                return left, right

    # 2) "Title by Artist"
    m = re.search(r"(.+?)\s+by\s+(.+)$", cleaned, flags=re.IGNORECASE)
    if m:
        title, artist = m.group(1).strip(), m.group(2).strip()
        if title and artist:
            return artist, title

    return None


def _extract_meta(
    message: Message,
    *,
    fallback_channel: Optional[str] = None,
) -> Tuple[str, str, Optional[int]]:
    """Extract ``(title, artist, duration)`` from a LuxSaver audio message.

    Order of preference (each field independent):
      1. ``Audio.title`` / ``Audio.performer`` / ``Audio`` duration attribute
      2. ``Document`` filename + ``DocumentAttributeAudio`` (if present)
      3. Caption parsing (cleaned) — primary source for the artist/title
      4. File-name parsing — last resort for title
      5. ``fallback_channel`` (YouTube uploader) for artist if still empty
      6. Duration fallback: parse m:ss from caption or from file name
    """
    title = ""
    artist = ""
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
            if isinstance(d, int) and d > 0:
                duration = d
                break

    doc = getattr(message, "document", None)
    fn = ""
    if doc is not None:
        fn = getattr(doc, "file_name", None) or ""
        # Many documents expose a "file_name" in attributes too
        for attr in getattr(doc, "attributes", []) or []:
            cls = attr.__class__.__name__
            d = getattr(attr, "duration", None)
            if isinstance(d, int) and d > 0 and duration is None:
                duration = d
            if cls == "DocumentAttributeAudio":
                if not title and getattr(attr, "title", None):
                    title = attr.title
                if not artist and getattr(attr, "performer", None):
                    artist = attr.performer
            if cls == "DocumentAttributeFilename" and not fn:
                fn = getattr(attr, "file_name", "") or ""

    # Caption is the richest source for LuxSaver replies.
    raw_text = (getattr(message, "message", "") or "").strip()
    if raw_text:
        parsed = _parse_caption(raw_text)
        if parsed:
            a, t = parsed
            if not title and t:
                title = t
            if not artist and a:
                artist = a
        # Last-chance duration: parse "3:45" token from caption.
        if duration is None:
            d = _extract_duration_from_text(raw_text)
            if d:
                duration = d

    # If file name carries a duration token like "...-3.45.mp3" or
    # "...-3-45.mp3", use it as a fallback.
    if duration is None and fn:
        m = _FILENAME_DUR_RE.search(fn)
        if m:
            g1, g2, g3 = m.group(1), m.group(2), m.group(3)
            try:
                if g3 is not None:
                    duration = int(g1) * 3600 + int(g2) * 60 + int(g3)
                else:
                    duration = int(g1) * 60 + int(g2)
            except ValueError:
                pass

    # Title fallback from file name (strip extension + trailing duration).
    if not title and fn:
        base = re.sub(r"\.[a-z0-9]{2,5}$", "", fn, flags=re.IGNORECASE)
        base = _FILENAME_DUR_RE.sub("", base)
        base = re.sub(r"[_\.]+", " ", base)
        base = re.sub(r"\s+", " ", base).strip(" -_.")
        if base:
            title = base

    # Final fallbacks so the user never sees placeholder "—".
    if not title or title == "—":
        title = "Track"
    if (not artist or artist == "—") and fallback_channel:
        artist = fallback_channel
    if not artist or artist == "—":
        artist = "Unknown artist"

    return title, artist, duration


def _extract_file_name(message: Message, *, title: str, artist: str) -> str:
    """Return a sensible filename with the original extension.

    LuxSaver typically sends the file as a Document whose
    ``DocumentAttributeFilename`` carries the real name (e.g. ``Song.mp3``).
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

    base = _slug(title) or "track"
    return f"{_slug(artist)} - {base}.mp3".strip(" -")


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


async def shutdown() -> None:
    """Disconnect the Telethon client (called on app shutdown)."""
    global _client
    if _client is not None and _client.is_connected():
        await _client.disconnect()
    _client = None
