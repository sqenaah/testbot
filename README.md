# 🎵 MyPlaylist Bot (v2.1)

Telegram bot for building personal playlists, downloading tracks from YouTube
via @LuxSaverBot, and editing song metadata (title, artist, cover art).

## Structure

```
playlist-/
├── bot/
│   ├── main.py              # entrypoint
│   ├── config.py            # all runtime config in code (token, Mongo, Telethon)
│   ├── core/
│   │   ├── fonts.py         # 10 Unicode font variants
│   │   ├── id3_editor.py    # mutagen wrapper
│   │   ├── mongo.py         # MongoDB layer (users + playlists)
│   │   ├── states.py        # in-memory flow state
│   │   ├── youtube.py       # yt-dlp search
│   │   └── luxsaver.py      # Telethon wrapper around @LuxSaverBot
│   ├── handlers/
│   │   ├── commands.py      # /start /addsong /myplaylist /deletesong /lang /support
│   │   ├── audio.py         # audio/voice
│   │   ├── photo.py         # photo + tag embed
│   │   ├── text.py          # title/artist/font state machine
│   │   ├── callbacks.py     # language, save, delete, main-menu
│   │   └── youtube_flow.py  # /youtube + search → LuxSaver → audio
│   └── texts/
│       ├── hy.json          # Armenian strings
│       ├── ru.json          # Russian strings
│       └── loader.py        # locale loader with cache
├── requirements.txt
├── README.md
└── .gitignore
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m bot.main
```

> All credentials live in `bot/config.py`. Edit them there, no `.env` needed.

## MongoDB collections

* `users` — `{ _id: <user_id>, lang: "hy" | "ru" }`
* `playlists` — `{ _id: <user_id>, songs: [ { title, artist, original_name, audio_path, cover_path, file_id, added_at } ] }`

## YouTube → Audio flow

1. User taps **📥 YouTube** (or sends `/youtube`).
2. Bot asks for a search query and shows a **⬅️ Назад** button.
3. yt-dlp searches and returns the top 5 results as inline buttons.
4. User picks one — bot shows **⏳ Скачиваю…**
5. Telethon client sends the URL to **@LuxSaverBot** and clicks the **🎶 Audio** button.
6. Bot forwards the audio to the user with two buttons: **➕ Добавить** (save) / **✏️ Редактировать** (open the title/artist/font editor).

## First-time language picker

When a brand-new user hits `/start`, the bot sends the language picker
**before** the menu. After they pick, a fresh menu message is sent. The picker
itself is then replaced with a confirmation line. The `/lang` command also
sends a **new** message (never edits an existing one).

## Commands

* `/start` — welcome / language picker on first run
* `/youtube` — YouTube search flow
* `/addsong` — start the manual add-song flow (send a song file)
* `/myplaylist` — list songs
* `/deletesong` — pick a song to delete
* `/lang` — switch language
* `/support` — contact info
