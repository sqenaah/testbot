"""ID3 tag editor — wraps mutagen for clean, single-purpose calls.

Supports both file-path and in-memory bytes (used by the Bot API upload flow).
Also supports audio trimming, ID3 validation, and cover downloading from URLs.
"""
from __future__ import annotations

import io
from typing import Optional, Tuple, List

from mutagen.id3 import ID3, APIC, TIT2, TPE1
import aiohttp


def apply_tags(audio_path: str, title: str, artist: str, cover_path: str) -> None:
    """Write title, artist, and embedded cover art into an audio file on disk."""
    with open(audio_path, "rb") as fh:
        data = fh.read()
    with open(cover_path, "rb") as fh:
        cover = fh.read()
    out = apply_tags_to_bytes(data, title, artist, cover)
    with open(audio_path, "wb") as fh:
        fh.write(out)


def apply_tags_to_bytes(
    audio_bytes: bytes,
    title: str,
    artist: str,
    cover_bytes: Optional[bytes] = None,
) -> bytes:
    """Embed title/artist/cover into an MP3 byte string and return the result."""
    buf = io.BytesIO(audio_bytes)
    try:
        tags = ID3(buf)
    except Exception:
        # not an MP3/ID3 file — start fresh
        tags = ID3()

    tags.delall("TIT2")
    tags.delall("TPE1")
    tags.delall("APIC")

    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))

    if cover_bytes:
        tags.add(
            APIC(
                encoding=3,
                mime="image/jpeg",
                type=3,
                desc="Cover",
                data=cover_bytes,
            )
        )

    tags.save(buf, v2_version=3)
    return buf.getvalue()


def apply_tags_partial(
    audio_bytes: bytes,
    title: Optional[str] = None,
    artist: Optional[str] = None,
    cover_bytes: Optional[bytes] = None,
) -> bytes:
    """Update only specified tags, preserving others. For quick editing."""
    buf = io.BytesIO(audio_bytes)
    try:
        tags = ID3(buf)
    except Exception:
        tags = ID3()

    if title is not None:
        tags.delall("TIT2")
        tags.add(TIT2(encoding=3, text=title))

    if artist is not None:
        tags.delall("TPE1")
        tags.add(TPE1(encoding=3, text=artist))

    if cover_bytes is not None:
        tags.delall("APIC")
        tags.add(
            APIC(
                encoding=3,
                mime="image/jpeg",
                type=3,
                desc="Cover",
                data=cover_bytes,
            )
        )

    tags.save(buf, v2_version=3)
    return buf.getvalue()


def remove_cover(audio_bytes: bytes) -> bytes:
    """Remove all embedded cover art from audio."""
    buf = io.BytesIO(audio_bytes)
    try:
        tags = ID3(buf)
    except Exception:
        return audio_bytes

    tags.delall("APIC")
    tags.save(buf, v2_version=3)
    return buf.getvalue()


def validate_id3_tags(audio_bytes: bytes) -> Tuple[bool, List[str]]:
    """Validate ID3 tags. Returns (is_valid, list_of_errors)."""
    errors = []
    buf = io.BytesIO(audio_bytes)

    try:
        tags = ID3(buf)
    except Exception as e:
        errors.append(f"Cannot parse ID3 tags: {str(e)}")
        return False, errors

    # Check for required tags
    if not tags.get("TIT2"):
        errors.append("Missing title (TIT2)")

    if not tags.get("TPE1"):
        errors.append("Missing artist (TPE1)")

    # Check cover art quality
    covers = [frame for frame in tags.values() if isinstance(frame, APIC)]
    if not covers:
        errors.append("No cover art found")
    else:
        for i, cover in enumerate(covers):
            if not cover.data:
                errors.append(f"Cover {i+1} has no data")
            elif len(cover.data) > 10 * 1024 * 1024:
                errors.append(f"Cover {i+1} is too large (>10MB)")

    return len(errors) == 0, errors


async def download_cover_from_url(url: str) -> Optional[bytes]:
    """Download cover image from URL."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    return await resp.read()
    except Exception:
        pass
    return None
