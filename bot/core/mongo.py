"""MongoDB layer. Replaces the old JSON files.

Two collections:
  • users      → { _id: user_id(int), lang: str }
  • playlists  → { _id: user_id(int), songs: [ { ... } ] }
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from pymongo import MongoClient, ASCENDING
from pymongo.collection import Collection
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError

from bot.config import MONGO_URI, MONGO_DB, DEFAULT_LANG, SUPPORTED_LANGS


# ── Client bootstrap ────────────────────────────────────
_client: Optional[MongoClient] = None
_db = None


def get_db():
    """Lazy-init the Mongo client. Raises on connection failure."""
    global _client, _db
    if _db is not None:
        return _db

    _client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=8000)
    # Fail fast if unreachable
    try:
        _client.admin.command("ping")
    except (ConnectionFailure, ServerSelectionTimeoutError) as e:
        raise RuntimeError(f"Cannot connect to MongoDB: {e}") from e

    _db = _client[MONGO_DB]
    _db["users"].create_index([("_id", ASCENDING)])
    _db["playlists"].create_index([("_id", ASCENDING)])
    return _db


def users() -> Collection:
    return get_db()["users"]


def playlists() -> Collection:
    return get_db()["playlists"]


# ── Users / language ────────────────────────────────────

def has_user(user_id: int) -> bool:
    """True only if the user has explicitly chosen a language before."""
    return users().count_documents({"_id": user_id, "lang": {"$in": list(SUPPORTED_LANGS)}}) > 0


def get_lang(user_id: int) -> str:
    doc = users().find_one({"_id": user_id}, {"lang": 1})
    if doc and doc.get("lang") in SUPPORTED_LANGS:
        return doc["lang"]
    return DEFAULT_LANG


def set_lang(user_id: int, lang: str) -> None:
    if lang not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language: {lang}")
    users().update_one(
        {"_id": user_id},
        {"$set": {"lang": lang}},
        upsert=True,
    )


# ── Playlists ──────────────────────────────────────────

def get_songs(user_id: int) -> List[dict]:
    doc = playlists().find_one({"_id": user_id}, {"songs": 1})
    if not doc:
        return []
    return list(doc.get("songs", []))


def append_song(user_id: int, song: dict) -> None:
    song = {**song, "added_at": datetime.now(timezone.utc)}
    playlists().update_one(
        {"_id": user_id},
        {"$push": {"songs": song}},
        upsert=True,
    )


def has_song(user_id: int, title: str, artist: str) -> bool:
    return playlists().count_documents(
        {"_id": user_id, "songs": {"$elemMatch": {"title": title, "artist": artist}}}
    ) > 0


def delete_song(user_id: int, index: int) -> Optional[dict]:
    """Remove song at the given index. Returns the removed song or None."""
    songs = get_songs(user_id)
    if index < 0 or index >= len(songs):
        return None
    removed = songs.pop(index)
    playlists().update_one(
        {"_id": user_id},
        {"$set": {"songs": songs}},
        upsert=True,
    )
    return removed


def update_file_id(user_id: int, title: str, artist: str, file_id: str) -> None:
    playlists().update_one(
        {"_id": user_id, "songs.title": title, "songs.artist": artist},
        {"$set": {"songs.$.file_id": file_id}},
    )


def cover_still_used(user_id: int, cover_path: str, exclude_index: int = -1) -> bool:
    """Check if a cover file is referenced by any other song of the user."""
    songs = get_songs(user_id)
    return any(
        i != exclude_index and s.get("cover_path") == cover_path
        for i, s in enumerate(songs)
    )
