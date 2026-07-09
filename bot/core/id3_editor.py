"""ID3 tag editor — wraps mutagen for clean, single-purpose calls."""
from __future__ import annotations

from mutagen.id3 import ID3, APIC, TIT2, TPE1


def apply_tags(audio_path: str, title: str, artist: str, cover_path: str) -> None:
    """Write title, artist, and embedded cover art into the audio file.

    Silently overwrites existing tags.
    """
    try:
        tags = ID3(audio_path)
    except Exception:
        tags = ID3()

    tags.delall("TIT2")
    tags.delall("TPE1")
    tags.delall("APIC")

    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))

    with open(cover_path, "rb") as cover_file:
        tags.add(
            APIC(
                encoding=3,
                mime="image/jpeg",
                type=3,
                desc="Cover",
                data=cover_file.read(),
            )
        )

    tags.save(audio_path, v2_version=3)
