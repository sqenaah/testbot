"""Async MongoDB layer (via Motor). Two collections: users + playlists.

Also supports caching playlists and covers to reduce database load.
"""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone
from typing import Any, List, Optional
import hashlib
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorCollection
from pymongo import ASCENDING

from bot.config import MONGO_DB, MONGO_URI, DEFAULT_LANG, SUPPORTED_LANGS, COVERS_CACHE_DIR, PLAYLIST_CACHE_TTL


_client: Optional[AsyncIOMotorClient] = None
_db = None

# In-memory cache for playlists to avoid repeated DB hits
_playlist_cache: dict[int, dict] = {}
_playlist_cache_time: dict[int, float] = {}

# Per-user locks serializing read-modify-write playlist mutations so
# concurrent delete/update calls can't lose each other's changes.
_playlist_locks: dict[int, asyncio.Lock] = {}


def _playlist_lock(user_id: int) -> asyncio.Lock:
    lock = _playlist_locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _playlist_locks[user_id] = lock
    return lock


async def get_db():
    """Lazy-init async Mongo client. Raises on connection failure."""
    global _client, _db
    if _db is not None:
        return _db
    _client = AsyncIOMotorClient(MONGO_URI, serverSelectionTimeoutMS=8000)
    # Force connection check (async-aware ping).
    await _client.admin.command("ping")
    _db = _client[MONGO_DB]
    await _db["users"].create_index([("_id", ASCENDING)])
    await _db["playlists"].create_index([("_id", ASCENDING)])
    return _db


def users() -> AsyncIOMotorCollection:
    return _db["users"]


def playlists() -> AsyncIOMotorCollection:
    return _db["playlists"]


# ── Cache management ────────────────────────────────

def _invalidate_playlist_cache(user_id: int) -> None:
    """Clear cached playlist for a user."""
    if user_id in _playlist_cache:
        del _playlist_cache[user_id]
    if user_id in _playlist_cache_time:
        del _playlist_cache_time[user_id]


def _is_cache_valid(user_id: int) -> bool:
    """Check if cached playlist is still fresh."""
    if user_id not in _playlist_cache_time:
        return False
    import time
    age = time.time() - _playlist_cache_time[user_id]
    return age < PLAYLIST_CACHE_TTL


def _get_cover_cache_path(cover_hash: str) -> Path:
    """Get file path for cached cover image."""
    return COVERS_CACHE_DIR / f"{cover_hash}.jpg"


def _hash_cover(cover_bytes: bytes) -> str:
    """Create hash of cover bytes for caching."""
    return hashlib.md5(cover_bytes).hexdigest()


async def cache_cover(cover_bytes: bytes) -> str:
    """Save cover to disk cache, return hash."""
    cover_hash = _hash_cover(cover_bytes)
    cache_path = _get_cover_cache_path(cover_hash)
    if not cache_path.exists():
        cache_path.write_bytes(cover_bytes)
    return cover_hash


async def load_cover_from_cache(cover_hash: str) -> Optional[bytes]:
    """Load cover from disk cache."""
    cache_path = _get_cover_cache_path(cover_hash)
    if cache_path.exists():
        return cache_path.read_bytes()
    return None


# ── Users / language ────────────────────────────────────

async def has_user(user_id: int) -> bool:
    return await users().count_documents(
        {"_id": user_id, "lang": {"$in": list(SUPPORTED_LANGS)}}
    ) > 0


async def get_lang(user_id: int) -> str:
    doc = await users().find_one({"_id": user_id}, {"lang": 1})
    if doc and doc.get("lang") in SUPPORTED_LANGS:
        return doc["lang"]
    return DEFAULT_LANG


async def set_lang(user_id: int, lang: str) -> None:
    if lang not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language: {lang}")
    await users().update_one(
        {"_id": user_id},
        {"$set": {"lang": lang}},
        upsert=True,
    )


# ── Playlists ───────────────────────────────────────────

async def get_songs(user_id: int) -> List[dict]:
    """Get user's songs. Uses in-memory cache if available."""
    if _is_cache_valid(user_id):
        return _playlist_cache.get(user_id, [])

    doc = await playlists().find_one({"_id": user_id}, {"songs": 1})
    songs = list(doc.get("songs", [])) if doc else []
    
    # Update cache
    _playlist_cache[user_id] = songs
    import time
    _playlist_cache_time[user_id] = time.time()
    
    return songs


async def get_playlist_color(user_id: int) -> str:
    """Get color assigned to user's playlist. Returns hex color."""
    doc = await playlists().find_one({"_id": user_id}, {"color": 1})
    return doc.get("color", "#FF9500") if doc else "#FF9500"


async def set_playlist_color(user_id: int, color: str) -> None:
    """Set color for user's playlist."""
    await playlists().update_one(
        {"_id": user_id},
        {"$set": {"color": color}},
        upsert=True,
    )


async def append_song(user_id: int, song: dict) -> None:
    # Attach metadata and an audit entry for the append operation.
    now = datetime.now(timezone.utc)
    payload = {**song, "added_at": now}
    await playlists().update_one(
        {"_id": user_id},
        {
            "$push": {
                "songs": payload,
                "audit": {
                    "$each": [{
                        "action": "append",
                        "title": song.get("title"),
                        "artist": song.get("artist"),
                        "fingerprint": song.get("fingerprint"),
                        "at": now,
                    }],
                    "$position": 0,
                },
            },
            "$set": {"last_action": {"type": "append", "at": now}},
        },
        upsert=True,
    )
    _invalidate_playlist_cache(user_id)


async def has_song(user_id: int, title: str, artist: str) -> bool:
    return await playlists().count_documents(
        {"_id": user_id, "songs": {"$elemMatch": {"title": title, "artist": artist}}}
    ) > 0


async def has_fingerprint(user_id: int, fingerprint: str) -> bool:
    """Check whether a song with the given fingerprint already exists."""
    if not fingerprint:
        return False
    return await playlists().count_documents(
        {"_id": user_id, "songs": {"$elemMatch": {"fingerprint": fingerprint}}}
    ) > 0


async def delete_song(user_id: int, index: int) -> Optional[dict]:
    """Remove song at the given index. Returns the removed song or None."""
    async with _playlist_lock(user_id):
        songs = copy.deepcopy(await get_songs(user_id))
        if index < 0 or index >= len(songs):
            return None
        removed = songs.pop(index)
        await playlists().update_one(
            {"_id": user_id},
            {"$set": {"songs": songs}},
            upsert=True,
        )
        _invalidate_playlist_cache(user_id)
        # Record audit entry for deletion and set last_action for undo.
        await playlists().update_one(
            {"_id": user_id},
            {
                "$push": {
                    "audit": {
                        "$each": [{
                            "action": "delete",
                            "title": removed.get("title"),
                            "artist": removed.get("artist"),
                            "fingerprint": removed.get("fingerprint"),
                            "at": datetime.now(timezone.utc),
                        }],
                        "$position": 0,
                    }
                },
                "$set": {"last_action": {"type": "delete", "data": removed, "at": datetime.now(timezone.utc)}},
            },
            upsert=True,
        )
        return removed


async def update_song(user_id: int, index: int, updates: dict) -> Optional[dict]:
    """Update specific fields of a song. Returns updated song or None."""
    async with _playlist_lock(user_id):
        songs = copy.deepcopy(await get_songs(user_id))
        if index < 0 or index >= len(songs):
            return None

        songs[index].update(updates)
        await playlists().update_one(
            {"_id": user_id},
            {"$set": {"songs": songs}},
            upsert=True,
        )
        _invalidate_playlist_cache(user_id)
        # Audit the update and save last_action for undo.
        try:
            await playlists().update_one(
                {"_id": user_id},
                {
                    "$push": {
                        "audit": {
                            "$each": [{
                                "action": "update",
                                "index": index,
                                "updates": updates,
                                "at": datetime.now(timezone.utc),
                            }],
                            "$position": 0,
                        }
                    },
                    "$set": {"last_action": {"type": "update", "index": index, "updates": updates, "at": datetime.now(timezone.utc)}},
                },
                upsert=True,
            )
        except Exception:
            pass
        return songs[index]


async def update_file_id(user_id: int, title: str, artist: str, file_id: str) -> None:
    await playlists().update_one(
        {"_id": user_id, "songs.title": title, "songs.artist": artist},
        {"$set": {"songs.$.file_id": file_id}},
    )
    _invalidate_playlist_cache(user_id)


# ── Sharing and chats ──────────────────────────────────

async def save_chat_for_sharing(user_id: int, chat_id: int, chat_title: str, chat_type: str) -> None:
    """Save a chat that user can share songs to (e.g., groups, saved messages)."""
    await users().update_one(
        {"_id": user_id},
        {
            "$addToSet": {
                "share_chats": {
                    "chat_id": chat_id,
                    "title": chat_title,
                    "type": chat_type,  # 'private', 'group', 'supergroup', 'channel'
                    "added_at": datetime.now(timezone.utc),
                }
            }
        },
        upsert=True,
    )


async def get_share_chats(user_id: int) -> List[dict]:
    """Get list of chats user can share songs to."""
    doc = await users().find_one({"_id": user_id}, {"share_chats": 1})
    if not doc:
        return []
    return list(doc.get("share_chats", []))


async def record_song_share(user_id: int, song_title: str, song_artist: str, target_chat_id: int) -> None:
    """Record that a song was shared to a chat."""
    await playlists().update_one(
        {"_id": user_id},
        {
            "$push": {
                "share_history": {
                    "title": song_title,
                    "artist": song_artist,
                    "shared_to": target_chat_id,
                    "shared_at": datetime.now(timezone.utc),
                }
            }
        },
        upsert=True,
    )


async def get_share_history(user_id: int, limit: int = 10) -> List[dict]:
    """Get recent shares."""
    doc = await playlists().find_one({"_id": user_id}, {"share_history": 1})
    if not doc:
        return []
    history = doc.get("share_history", [])
    return list(reversed(history))[:limit]  # Most recent first


# ── Broadcast / Send to all ──────────────────────────

async def get_all_user_ids() -> List[int]:
    """Get all user IDs from database."""
    docs = await users().find({}, {"_id": 1}).to_list(None)
    return [doc["_id"] for doc in docs]


async def get_user_count() -> int:
    """Get total number of users in database."""
    return await users().count_documents({})
