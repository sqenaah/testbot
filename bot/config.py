"""Centralised configuration. All runtime values are stored here in code."""
from pathlib import Path


# ── Telegram bot ───────────────────────────────────────
BOT_TOKEN: str = "8031656183:AAHcaKVjL1COx-TbgHPAldCpbKrRG4xwOcQ"
OWNER_ID: int = 8557740388

# ── MongoDB ────────────────────────────────────────────
MONGO_URI: str = "mongodb+srv://Harut:cHX3Ozcx9xfUgSRX@cluster0.pk5v8ug.mongodb.net/?appName=Cluster0"
MONGO_DB: str = "myplaylist"

# ── Telethon userbot (для связи с @LuxSaverBot) ───────
# StringSession сам содержит auth-key, поэтому API_ID/HASH фиктивные,
# но Telethon требует non-None значения.
TELETHON_API_ID: int = 1
TELETHON_API_HASH: str = "1"
TELETHON_SESSION: str = (
    "1ApWapzMBu1nLpf7EVKSht5TlOPDpv0Z8NAi9yshnYJp2ex4D3VMYbaT6T4Zk_w3wBP1x9Zh4iZNNwEA1GS8WvYSCkq8YKikCjt-wjKZo0OzjMND0pdUTkQacm5x4oAwbVaOiPq4hDDo8rfOz3cyUdcsRW4Hc_78BiQxOjRqWjYbKDWnG5AgWj6DbuiWy7sC_Hb1miFBCnDi5QpO-D894d0osTBJmrCjzL5vaHfzDm1ZbO77zRDtf_5IS80bE3nw1Tzso2vIx82eUv56VUx2Z63hHQw-NUPBmVIdyjZIaWmVuFla_s7RiRnIuPU9p42FHNLAOtFmaP5JxKYTrc8ih8MI6rvwFrg0="
)
LUX_BOT_USERNAME: str = "LuxSaverBot"

# ── YouTube / search ───────────────────────────────────
YT_SEARCH_OPTS = {
    "default_search": "ytsearch5",
    "noplaylist": True,
    "quiet": True,
    "skip_download": True,
}

# ── Locale ─────────────────────────────────────────────
DEFAULT_LANG: str = "hy"  # hy | ru
SUPPORTED_LANGS = ("hy", "ru")

# ── Folders ────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
COVERS_DIR = BASE_DIR / "covers"
YT_COVERS_DIR = BASE_DIR / "yt_covers"
YT_AUDIO_DIR = BASE_DIR / "yt_audio"

for d in (DOWNLOADS_DIR, COVERS_DIR, YT_COVERS_DIR, YT_AUDIO_DIR):
    d.mkdir(parents=True, exist_ok=True)
