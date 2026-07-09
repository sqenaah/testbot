"""Centralised configuration. Reads from .env if present."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    # dotenv optional
    pass


# ── Telegram ───────────────────────────────────────────
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "PUT_YOUR_TOKEN_HERE")
OWNER_ID: int = int(os.getenv("OWNER_ID", "0"))

# ── MongoDB ────────────────────────────────────────────
MONGO_URI: str = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB: str = os.getenv("MONGO_DB", "myplaylist")

# ── Locale ─────────────────────────────────────────────
DEFAULT_LANG: str = os.getenv("DEFAULT_LANG", "hy")  # hy | ru
SUPPORTED_LANGS = ("hy", "ru")

# ── Folders ────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
COVERS_DIR = BASE_DIR / "covers"

for d in (DOWNLOADS_DIR, COVERS_DIR):
    d.mkdir(parents=True, exist_ok=True)
