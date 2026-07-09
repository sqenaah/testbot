# 🎵 MyPlaylist Bot (v3 — aiogram 3)

Telegram bot for building personal playlists, downloading tracks from
YouTube via @LuxSaverBot, and editing song metadata (title, artist,
cover art). Localized in **Armenian** 🇦🇲 and **Russian** 🇷🇺.

Built on:

* [aiogram 3](https://docs.aiogram.dev/) — modern asyncio Telegram
  framework with built-in FSM.
* [yt-dlp](https://github.com/yt-dlp/yt-dlp) — YouTube search.
* [Telethon](https://docs.telethon.dev/) — communication with
  @LuxSaverBot (picks the audio button and downloads the file).
* [Motor](https://motor.readthedocs.io/) (async MongoDB driver) +
  [pymongo](https://pymongo.readthedocs.io/).
* [mutagen](https://mutagen.readthedocs.io/) — ID3 tags.

## Structure

```
playlist-/
├── bot/
│   ├── main.py                  # entrypoint (aiogram + asyncio)
│   ├── config.py                # env / defaults
│   ├── core/
│   │   ├── fonts.py             # 10 Unicode fonts
│   │   ├── id3_editor.py        # mutagen wrapper (bytes + file path)
│   │   ├── mongo.py             # async MongoDB layer (Motor)
│   │   ├── states.py            # FSM state groups
│   │   ├── youtube.py           # yt-dlp search
│   │   └── luxsaver.py          # Telethon wrapper around @LuxSaverBot
│   ├── handlers/
│   │   ├── ui.py                # pretty keyboards + utilities
│   │   ├── start_lang.py        # /start, /lang, language picker, settings
│   │   ├── addsong.py           # manual add-song flow (FSM)
│   │   ├── playlist.py          # /myplaylist, /deletesong, /support, stats, share
│   │   └── youtube.py           # /youtube + search → LuxSaver → audio (FSM)
│   └── texts/
│       ├── hy.json              # Armenian strings
│       ├── ru.json              # Russian strings
│       └── loader.py            # locale cache
├── requirements.txt
├── Procfile
├── start
└── .gitignore
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m bot.main
```

All credentials have an `.env` fallback but ship with sane defaults in
`bot/config.py`. To override, set:

```
BOT_TOKEN=...
OWNER_ID=...
MONGO_URI=...
MONGO_DB=myplaylist
TELETHON_API_ID=...
TELETHON_API_HASH=...
TELETHON_SESSION=...
LUX_BOT_USERNAME=LuxSaverBot
```

## MongoDB collections

* `users` — `{ _id: <user_id>, lang: "hy" | "ru" }`
* `playlists` — `{ _id: <user_id>, songs: [ { title, artist, original_name, audio_bytes_size, cover_bytes_size, file_id, added_at } ] }`

## YouTube → Audio flow (fixed bug)

1. User taps **📥 YouTube** (or sends `/youtube`).
2. Bot asks for the search query.
3. yt-dlp returns top results — user picks one.
4. Bot shows a progress message.
5. Telethon sends the URL to **@LuxSaverBot** and clicks the **🎶
   Audio** button.
6. Bot uploads the audio to the user, then offers
   **➕ Add / ✏️ Edit / 🔄 Re-download / ↩️ Cancel**.

The previous code crashed on LuxSaver's `Document`-typed reply
(`'Document' object has no attribute 'duration'`). The new
`luxsaver._extract_meta` handles both `Audio` and `Document`
payloads safely.

## Commands

| Command          | Description                              |
|------------------|------------------------------------------|
| `/start`         | welcome / language picker on first run   |
| `/lang`          | change language                          |
| `/youtube`       | YouTube search flow                      |
| `/addsong`       | manual add-song flow (send a song file)  |
| `/myplaylist`    | list your songs                          |
| `/deletesong`    | pick a song to delete                    |
| `/support`       | contact info (with banner image)         |

## UI

The top-level main menu shows only four top-level actions:
📥 YouTube, 📋 My Playlist, 🌐 Language, 🆘 Support.

The ➕ Add and 🗑 Delete buttons were moved into the playlist view
itself, so you can manage your tracks without leaving the playlist.
The YouTube search screen uses a single 🔙 Гdelays մenjoy button (no
❌ Փakdelays) and its result list shows music-note-prefixed buttons
without numbering, with the “Искать ещё” / “Гdelays մenjoy” row at the
bottom.

## Languages

* 🇦🇲 Armenian (`hy`)
* 🇷🇺 Russian  (`ru`)

All strings live in `bot/texts/{hy,ru}.json`. Fallback chain: requested
language → default (`hy`).
