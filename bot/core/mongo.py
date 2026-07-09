"""Async MongoDB layer (via Motor). Two collections: users + playlists."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorCollection
from pymongo import ASCENDING

from bot.config import MONGO_DB, MONGO_URI, DEFAULT_LANG, SUPPORTED_LANGS


_client: Optional[AsyncIOMotorClient] = None
_db = None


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
    doc = await playlists().find_one({"_id": user_id}, {"songs": 1})
    if not doc:
        return []
    return list(doc.get("songs", []))


async def append_song(user_id: int, song: dict) -> None:
    payload = {**song, "added_at": datetime.now(timezone.utc)}
    await playlists().update_one(
        {"_id": user_id},
        {"$push": {"songs": payload}},
        upsert=True,
    )


async def has_song(user_id: int, title: str, artist: str) -> bool:
    return await playlists().count_documents(
        {"_id": user_id, "songs": {"$elemMatch": {"title": title, "artist": artist}}}
    ) > 0


async def delete_song(user_id: int, index: int) -> Optional[dict]:
    """Remove song at the given index. Returns the removed song or None."""
    songs = await get_songs(user_id)
    if index < 0 or index >= len(songs):
        return None
    removed = songs.pop(index)
    await playlists().update_one(
        {"_id": user_id},
        {"$set": {"songs": songs}},
        upsert=True,
    )
    return removed


async def update_file_id(user_id: int, title: str, artist: str, file_id: str) -> None:
    await playlists().update_one(
        {"_id": user_id, "songs.title": title, "songs.artist": artist},
        {"$set": {"songs.$.file_id": file_id}},
    )
