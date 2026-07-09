"""ID3 tag editor — wraps mutagen for clean, single-purpose calls.

Supports both file-path and in-memory bytes (used by the Bot API upload flow).
"""
from __future__ import annotations

import io
from typing import Optional

from mutagen.id3 import ID3, APIC, TIT2, TPE1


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
