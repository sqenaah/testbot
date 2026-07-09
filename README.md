# 🎵 MyPlaylist Bot (modular edition)

Telegram bot for building personal playlists — edit song titles, artist names, and
cover art before saving.

## Structure

```
playlist-/
├── bot/
│   ├── main.py              # entrypoint
│   ├── config.py            # env-driven config
│   ├── core/
│   │   ├── fonts.py         # 10 Unicode font variants
│   │   ├── id3_editor.py    # mutagen wrapper
│   │   ├── mongo.py         # MongoDB layer (users + playlists)
│   │   └── states.py        # in-memory flow state
│   ├── handlers/
│   │   ├── commands.py      # /start /addsong /myplaylist /deletesong /lang /support
│   │   ├── audio.py         # audio/voice
│   │   ├── photo.py         # photo + tag embed
│   │   ├── text.py          # title/artist/font state machine
│   │   └── callbacks.py     # inline button handlers
│   └── texts/
│       ├── hy.json          # Armenian strings
│       ├── ru.json          # Russian strings
│       └── loader.py        # locale loader with cache
├── requirements.txt
├── .env.example
└── README.md
```

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# edit .env with your BOT_TOKEN and MONGO_URI
python -m bot.main
```

## MongoDB

Two collections in the configured database:

* `users` — `{ _id: <user_id>, lang: "hy" | "ru" }`
* `playlists` — `{ _id: <user_id>, songs: [ { title, artist, original_name, audio_path, cover_path, file_id, added_at } ] }`

The bot pings Mongo on startup and refuses to start if it can't connect.

## Localised strings

`bot/texts/<lang>.json` — add a new file (e.g. `en.json`) and register the code
in `bot/config.py:SUPPORTED_LANGS` to add a new language. No code changes needed
beyond the loader.

## Commands

* `/start` — welcome message
* `/addsong` — start the add-song flow
* `/myplaylist` — list songs
* `/deletesong` — pick a song to delete
* `/lang` — switch language (Armenian / Russian)
* `/support` — contact info
