"""YouTube search via yt-dlp — returns top N results with metadata."""
from __future__ import annotations

import asyncio
from typing import List, Dict

import yt_dlp


def _search(query: str, max_results: int) -> List[Dict]:
    """Blocking yt-dlp search executed in a worker thread."""
    opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "noplaylist": True,
    }
    search_url = f"ytsearch{max_results}:{query}"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(search_url, download=False)
    entries = (info or {}).get("entries", []) or []
    return [e for e in entries if e]


async def search_videos(query: str, max_results: int = 5) -> List[Dict]:
    """Async wrapper around yt-dlp search.

    Each entry: { id, title, url (watch URL), duration, channel }.
    """
    loop = asyncio.get_running_loop()
    raw = await loop.run_in_executor(None, _search, query, max_results)
    results: List[Dict] = []
    for e in raw:
        vid = e.get("id")
        if not vid:
            continue
        results.append({
            "id":       vid,
            "title":    e.get("title", "—"),
            "url":      f"https://www.youtube.com/watch?v={vid}",
            "duration": e.get("duration"),
            "channel":  e.get("channel") or e.get("uploader") or "—",
            "thumbnail": e.get("thumbnails", [{}])[-1].get("url") if e.get("thumbnails") else None,
        })
    return results
