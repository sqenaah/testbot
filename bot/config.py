"""Centralised configuration. All runtime values live here."""
from __future__ import annotations

import os
from pathlib import Path


def _env_or(name: str, default: str) -> str:
    val = os.getenv(name)
    if val is None or val == "":
        return default
    return val


def _env_or_int(name: str, default: int) -> int:
    val = os.getenv(name)
    if val is None or val == "":
        return default
    try:
        return int(val)
    except ValueError:
        return default


# ── Telegram bot ────────────────────────────────────────
BOT_TOKEN: str = _env_or(
    "BOT_TOKEN",
    "8031656183:AAHMnpKIXNYoYUdJ0iaLezkQiHYTk8tJ99g",
)
OWNER_ID: int = _env_or_int("OWNER_ID", 8557740388)


def _env_or_int_list(name: str, default: str) -> tuple[int, ...]:
    raw = _env_or(name, default)
    values: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(int(part))
        except ValueError:
            continue
    return tuple(dict.fromkeys(values))


ADMIN_IDS: tuple[int, ...] = _env_or_int_list(
    "ADMIN_IDS",
    f"{OWNER_ID},7189950846",
)


def is_admin(user_id: int | None) -> bool:
    return bool(user_id is not None and user_id in ADMIN_IDS)

# ── MongoDB ─────────────────────────────────────────────
# Async-friendly via Motor (under the hood it still uses pymongo driver).
MONGO_URI: str = _env_or(
    "MONGO_URI",
    "mongodb+srv://Harut:cHX3Ozcx9xfUgSRX@cluster0.pk5v8ug.mongodb.net/?appName=Cluster0",
)
MONGO_DB: str = _env_or("MONGO_DB", "myplaylist")

# ── Telethon userbot (for @LuxSaverBot communication) ──
TELETHON_API_ID: int = _env_or_int("TELETHON_API_ID", 1)
TELETHON_API_HASH: str = _env_or("TELETHON_API_HASH", "1")
TELETHON_SESSION: str = _env_or(
    "TELETHON_SESSION",
    "1ApWapzMBu1nLpf7EVKSht5TlOPDpv0Z8NAi9yshnYJp2ex4D3VMYbaT6T4Zk_w3wBP1x9Zh4iZNNwEA1GS8WvYSCkq8YKikCjt-wjKZo0OzjMND0pdUTkQacm5x4oAwbVaOiPq4hDDo8rfOz3cyUdcsRW4Hc_78BiQxOjRqWjYbKDWnG5AgWj6DbuiWy7sC_Hb1miFBCnDi5QpO-D894d0osTBJmrCjzL5vaHfzDm1ZbO77zRDtf_5IS80bE3nw1Tzso2vIx82eUv56VUx2Z63hHQw-NUPBmVIdyjZIaWmVuFla_s7RiRnIuPU9p42FHNLAOtFmaP5JxKYTrc8ih8MI6rvwFrg0=",
)
LUX_BOT_USERNAME: str = _env_or("LUX_BOT_USERNAME", "LuxSaverBot")

# ── Locale ─────────────────────────────────────────────
DEFAULT_LANG: str = "ru"
SUPPORTED_LANGS: tuple[str, ...] = ("hy", "ru")

# ── Working dir (kept minimal — only for one-shot in-memory tempfile) ─
BASE_DIR = Path(__file__).resolve().parent.parent
WORK_DIR = BASE_DIR / "tmp"
WORK_DIR.mkdir(parents=True, exist_ok=True)

# ── Caching ──────────────────────────────────────────
CACHE_DIR = BASE_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
COVERS_CACHE_DIR = CACHE_DIR / "covers"
COVERS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
PLAYLIST_CACHE_TTL = 300  # 5 minutes in seconds
