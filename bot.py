import asyncio
import json
import os

from mutagen.id3 import ID3, APIC, TIT2, TPE1
from telegram import Update, InputFile, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ─────────────────────────────────────────
# KONFIGURATION
# ─────────────────────────────────────────

TOKEN    = "8975041591:AAHdZCE2akV8uvuxjTj3AsKtBkdae5NXeKg"
OWNER_ID = 7189950846

os.makedirs("downloads", exist_ok=True)
os.makedirs("covers",    exist_ok=True)

waiting_users = {}

# ─────────────────────────────────────────
# WICHTIG: DIESE DATEIEN NIEMALS LÖSCHEN!
#   - playlist.json  → alle Songs aller User
#   - stats.json     → Spracheinstellungen der User
# ─────────────────────────────────────────

# ─────────────────────────────────────────
# STATS  (nur für Spracheinstellung!)
# ─────────────────────────────────────────

def load_stats():
    if not os.path.exists("stats.json"):
        return {"users": {}}
    with open("stats.json", "r", encoding="utf-8") as f:
        return json.load(f)

def save_stats(data):
    with open("stats.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

# ─────────────────────────────────────────
# SPRACHE  (hy = Armenisch, ru = Russisch)
# ─────────────────────────────────────────

TEXTS = {
    "hy": {
        "start":          "💜 Բարև, ես MyPlaylist Bot-ն եմ\n\n🎵 Փոխիր երգի անունը, կատարողին և նկարը\n📂 Ստեղծիր քո Playlist-ը\n\n➕ /addsong\n📋 /myplaylist\n🗑 /deletesong\n🆘 /support",
        "addsong":        "➕ Ուղարկիր երգը կամ voice-ը 🎵",
        "need_addsong":   "➕ Երգ ավելացնելու համար սկզբում գրիր /addsong",
        "ask_title":      "🎶 Երգի անունը?",
        "ask_artist":     "🎤 Ո՞վ է երգիչը?",
        "ask_photo":      "🖼 Հիմա ուղարկիր երգի նկարը։",
        "font_header":    "🎨 Ընտրիր տառատեսակ։\n\n",
        "font_footer":    "\nՈւղարկիր համարը (1-10)։",
        "invalid_font":   "⚠️ Ուղարկիր թիվ 1-ից 10։",
        "invalid_num":    "⚠️ Խնդրում եմ ուղարկիր միայն թիվ։",
        "save_question":  "💾 Պահե՞մ այս երգը քո Playlist-ում։",
        "save_yes":       "✅ Պահել",
        "save_no":        "🗑 Ջնջել",
        "song_saved":     "✅ Երգը պահվեց Playlist-ում։",
        "song_discarded": "🗑 Երգը չպահվեց։",
        "duplicate":      "⚠️ Այս երգն արդեն կա քո Playlist-ում։",
        "playlist_empty": "📭 Playlist-ը դատարկ է։",
        "delete_empty":   "📭 Playlist-ը դատարկ է, ջնջելու բան չկա։",
        "delete_ask":     "🗑 Որ երգը ջնջե՞մ։",
        "delete_done":    "🗑 «{title} — {artist}» ջնջվեց playlist-ից։",
        "support":        "🆘 Տեխնիկական խնդիրների դեպքում գրիր բոտի տիրոջը՝\n\n@mlonn1",
        "lang_changed":   "✅ Լեզուն փոխվեց հայերենի 🇦🇲",
    },
    "ru": {
        "start":          "💜 Привет, я MyPlaylist Bot\n\n🎵 Изменяй название песни, исполнителя и обложку\n📂 Создавай свой плейлист\n\n➕ /addsong\n📋 /myplaylist\n🗑 /deletesong\n🆘 /support",
        "addsong":        "➕ Отправь песню или голосовое сообщение 🎵",
        "need_addsong":   "➕ Чтобы добавить песню, сначала напиши /addsong",
        "ask_title":      "🎶 Название песни?",
        "ask_artist":     "🎤 Кто исполнитель?",
        "ask_photo":      "🖼 Теперь отправь обложку песни.",
        "font_header":    "🎨 Выбери шрифт:\n\n",
        "font_footer":    "\nОтправь номер (1-10).",
        "invalid_font":   "⚠️ Укажи число от 1 до 10.",
        "invalid_num":    "⚠️ Пожалуйста, отправь только число.",
        "save_question":  "💾 Сохранить эту песню в твой Playlist?",
        "save_yes":       "✅ Сохранить",
        "save_no":        "🗑 Удалить",
        "song_saved":     "✅ Песня сохранена в Playlist.",
        "song_discarded": "🗑 Песня не сохранена.",
        "duplicate":      "⚠️ Эта песня уже есть в твоём Playlist.",
        "playlist_empty": "📭 Плейлист пуст.",
        "delete_empty":   "📭 Плейлист пуст, нечего удалять.",
        "delete_ask":     "🗑 Какую песню удалить?",
        "delete_done":    "🗑 «{title} — {artist}» удалена из плейлиста.",
        "support":        "🆘 По техническим вопросам напишите владельцу бота:\n\n@mlonn1",
        "lang_changed":   "✅ Язык изменён на Русский 🇷🇺",
    },
}

def get_lang(user_id: int) -> str:
    stats    = load_stats()
    user_key = str(user_id)
    return stats.get("users", {}).get(user_key, {}).get("lang", "hy")

def set_lang(user_id: int, lang: str):
    stats    = load_stats()
    user_key = str(user_id)
    if user_key not in stats["users"]:
        stats["users"][user_key] = {}
    stats["users"][user_key]["lang"] = lang
    save_stats(stats)

def t(user_id: int, key: str) -> str:
    lang = get_lang(user_id)
    return TEXTS[lang][key]

def font_menu(sample: str, user_id: int) -> str:
    lang  = get_lang(user_id)
    lines = TEXTS[lang]["font_header"]
    for num, (name, fn) in FONTS.items():
        lines += f"{num}. {fn(sample)}\n"
    lines += TEXTS[lang]["font_footer"]
    return lines

# ─────────────────────────────────────────
# FONTS  (Top 10 Unicode-Schriftarten)
# ─────────────────────────────────────────

ALPHA_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
ALPHA_LOWER = "abcdefghijklmnopqrstuvwxyz"

def _convert(text: str, font_chars: str) -> str:
    font_upper = list(font_chars)[:26]
    font_lower = list(font_chars)[26:]
    result = ""
    for ch in text:
        if ch in ALPHA_UPPER:
            result += font_upper[ALPHA_UPPER.index(ch)]
        elif ch in ALPHA_LOWER:
            result += font_lower[ALPHA_LOWER.index(ch)]
        else:
            result += ch
    return result

FONTS = {
    1:  ("Normal",         lambda t: t),
    2:  ("Serif Bold",     lambda t: _convert(t, "𝐀𝐁𝐂𝐃𝐄𝐅𝐆𝐇𝐈𝐉𝐊𝐋𝐌𝐍𝐎𝐏𝐐𝐑𝐒𝐓𝐔𝐕𝐖𝐗𝐘𝐙𝐚𝐛𝐜𝐝𝐞𝐟𝐠𝐡𝐢𝐣𝐤𝐥𝐦𝐧𝐨𝐩𝐪𝐫𝐬𝐭𝐮𝐯𝐰𝐱𝐲𝐳")),
    3:  ("Serif Italic",   lambda t: _convert(t, "𝐴𝐵𝐶𝐷𝐸𝐹𝐺𝐻𝐼𝐽𝐾𝐿𝑀𝑁𝑂𝑃𝑄𝑅𝑆𝑇𝑈𝑉𝑊𝑋𝑌𝑍𝑎𝑏𝑐𝑑𝑒𝑓𝑔ℎ𝑖𝑗𝑘𝑙𝑚𝑛𝑜𝑝𝑞𝑟𝑠𝑡𝑢𝑣𝑤𝑥𝑦𝑧")),
    4:  ("Bold Italic",    lambda t: _convert(t, "𝑨𝑩𝑪𝑫𝑬𝑭𝑮𝑯𝑰𝑱𝑲𝑳𝑴𝑵𝑶𝑷𝑸𝑹𝑺𝑻𝑼𝑽𝑾𝑿𝒀𝒁𝒂𝒃𝒄𝒅𝒆𝒇𝒈𝒉𝒊𝒋𝒌𝒍𝒎𝒏𝒐𝒑𝒒𝒓𝒔𝒕𝒖𝒗𝒘𝒙𝒚𝒛")),
    5:  ("Calligraphy",    lambda t: _convert(t, "𝒜ℬ𝒞𝒟ℰℱ𝒢ℋℐ𝒥𝒦ℒℳ𝒩𝒪𝒫𝒬ℛ𝒮𝒯𝒰𝒱𝒲𝒳𝒴𝒵𝒶𝒷𝒸𝒹ℯ𝒻ℊ𝒽𝒾𝒿𝓀𝓁𝓂𝓃ℴ𝓅𝓆𝓇𝓈𝓉𝓊𝓋𝓌𝓍𝓎𝓏")),
    6:  ("Bold Calli",     lambda t: _convert(t, "𝓐𝓑𝓒𝓓𝓔𝓕𝓖𝓗𝓘𝓙𝓚𝓛𝓜𝓝𝓞𝓟𝓠𝓡𝓢𝓣𝓤𝓥𝓦𝓧𝓨𝓩𝓪𝓫𝓬𝓭𝓮𝓯𝓰𝓱𝓲𝓳𝓴𝓵𝓶𝓷𝓸𝓹𝓺𝓻𝓼𝓽𝓾𝓿𝔀𝔁𝔂𝔃")),
    7:  ("Gothic",         lambda t: _convert(t, "𝔄𝔅ℭ𝔇𝔈𝔉𝔊ℌℑ𝔍𝔎𝔏𝔐𝔑𝔒𝔓𝔔ℜ𝔖𝔗𝔘𝔙𝔚𝔛𝔜ℨ𝔞𝔟𝔠𝔡𝔢𝔣𝔤𝔥𝔦𝔧𝔨𝔩𝔪𝔫𝔬𝔭𝔮𝔯𝔰𝔱𝔲𝔳𝔴𝔵𝔶𝔷")),
    8:  ("Bold Gothic",    lambda t: _convert(t, "𝕬𝕭𝕮𝕯𝕰𝕱𝕲𝕳𝕴𝕵𝕶𝕷𝕸𝕹𝕺𝕻𝕼𝕽𝕾𝕿𝖀𝖁𝖂𝖃𝖄𝖅𝖆𝖇𝖈𝖉𝖊𝖋𝖌𝖍𝖎𝖏𝖐𝖑𝖒𝖓𝖔𝖕𝖖𝖗𝖘𝖙𝖚𝖛𝖜𝖝𝖞𝖟")),
    9:  ("Monospace",      lambda t: _convert(t, "𝙰𝙱𝙲𝙳𝙴𝙵𝙶𝙷𝙸𝙹𝙺𝙻𝙼𝙽𝙾𝙿𝚀𝚁𝚂𝚃𝚄𝚅𝚆𝚇𝚈𝚉𝚊𝚋𝚌𝚍𝚎𝚏𝚐𝚑𝚒𝚓𝚔𝚕𝚖𝚗𝚘𝚙𝚚𝚛𝚜𝚝𝚞𝚟𝚠𝚡𝚢𝚣")),
    10: ("Circled",        lambda t: _convert(t, "ⒶⒷⒸⒹⒺⒻⒼⒽⒾⒿⓀⓁⓂⓃⓄⓅⓆⓇⓈⓉⓊⓋⓌⓍⓎⓏⓐⓑⓒⓓⓔⓕⓖⓗⓘⓙⓚⓛⓜⓝⓞⓟⓠⓡⓢⓣⓤⓥⓦⓧⓨⓩ")),
}

def apply_font(text: str, font_number: int) -> str:
    _, fn = FONTS.get(font_number, FONTS[1])
    return fn(text)

# ─────────────────────────────────────────
# PLAYLIST  (JSON)
# ─────────────────────────────────────────

def load_playlist():
    if not os.path.exists("playlist.json"):
        return {}
    with open("playlist.json", "r", encoding="utf-8") as f:
        return json.load(f)

def save_playlist(data):
    with open("playlist.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

# ─────────────────────────────────────────
# /start
# ─────────────────────────────────────────

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(t(update.effective_user.id, "start"))

# ─────────────────────────────────────────
# /addsong  →  startet den Add-Flow
# ─────────────────────────────────────────

async def addsong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    waiting_users[user_id] = {"step": "waiting_audio"}
    await update.message.reply_text(t(user_id, "addsong"))

# ─────────────────────────────────────────
# AUDIO / VOICE  →  Schritt 1
# ─────────────────────────────────────────

async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    audio   = update.message.audio or update.message.voice

    if user_id not in waiting_users or waiting_users[user_id].get("step") != "waiting_audio":
        await update.message.reply_text(t(user_id, "need_addsong"))
        return

    waiting_users[user_id] = {
        "file_id":   audio.file_id,
        "file_name": getattr(audio, "file_name", f"{user_id}.mp3"),
        "step":      "title",
    }

    await update.message.reply_text(t(user_id, "ask_title"))

# ─────────────────────────────────────────
# TEXT  →  Schritte: title, title_font, artist, artist_font, delete
# ─────────────────────────────────────────

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if user_id not in waiting_users:
        return

    data = waiting_users[user_id]

    # ── Sprachwahl ───────────────────────────────────────────────────
    if data["step"] == "lang":
        text = update.message.text.strip()
        if text == "1":
            set_lang(user_id, "ru")
            del waiting_users[user_id]
            await update.message.reply_text(TEXTS["ru"]["lang_changed"])
        elif text == "2":
            set_lang(user_id, "hy")
            del waiting_users[user_id]
            await update.message.reply_text(TEXTS["hy"]["lang_changed"])
        else:
            await update.message.reply_text("⚠️ Ուղարկիր 1 կամ 2։")
        return

    # ── Titel eingeben ───────────────────────────────────────────────
    if data["step"] == "title":
        data["title_raw"] = update.message.text.strip()
        data["step"]      = "title_font"
        await update.message.reply_text(font_menu(data["title_raw"], user_id))
        return

    # ── Titel-Font wählen ────────────────────────────────────────────
    if data["step"] == "title_font":
        text = update.message.text.strip()
        if not text.isdigit() or not (1 <= int(text) <= 10):
            await update.message.reply_text(t(user_id, "invalid_font"))
            return
        data["title"] = apply_font(data["title_raw"], int(text))
        data["step"]  = "artist"
        await update.message.reply_text(t(user_id, "ask_artist"))
        return

    # ── Artist eingeben ──────────────────────────────────────────────
    if data["step"] == "artist":
        data["artist_raw"] = update.message.text.strip()
        data["step"]       = "artist_font"
        await update.message.reply_text(font_menu(data["artist_raw"], user_id))
        return

    # ── Artist-Font wählen ───────────────────────────────────────────
    if data["step"] == "artist_font":
        text = update.message.text.strip()
        if not text.isdigit() or not (1 <= int(text) <= 10):
            await update.message.reply_text(t(user_id, "invalid_font"))
            return
        data["artist"] = apply_font(data["artist_raw"], int(text))
        data["step"]   = "photo"
        await update.message.reply_text(t(user_id, "ask_photo"))
        return

# ─────────────────────────────────────────
# /lang  →  Sprachwahl mit Buttons
# ─────────────────────────────────────────

async def lang(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🇷🇺 Русский", callback_data="lang_ru"),
            InlineKeyboardButton("🇦🇲 Հայերեն", callback_data="lang_hy"),
        ]
    ])
    await update.message.reply_text("🌍", reply_markup=keyboard)

async def lang_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query   = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    if query.data == "lang_ru":
        set_lang(user_id, "ru")
        await query.edit_message_text(TEXTS["ru"]["lang_changed"])
    elif query.data == "lang_hy":
        set_lang(user_id, "hy")
        await query.edit_message_text(TEXTS["hy"]["lang_changed"])

# ─────────────────────────────────────────
# /support
# ─────────────────────────────────────────

async def support(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(t(update.effective_user.id, "support"))

# ─────────────────────────────────────────
# /deletesong  →  Inline-Buttons
# ─────────────────────────────────────────

async def deletesong(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id  = update.effective_user.id
    playlist = load_playlist()
    user_key = str(user_id)

    if user_key not in playlist or len(playlist[user_key]) == 0:
        await update.message.reply_text(t(user_id, "delete_empty"))
        return

    songs = playlist[user_key]

    buttons = []
    for i, song in enumerate(songs):
        buttons.append([
            InlineKeyboardButton(
                f"🗑 {song['title']} — {song['artist']}",
                callback_data=f"delete_{i}"
            )
        ])

    keyboard = InlineKeyboardMarkup(buttons)
    await update.message.reply_text(
        t(user_id, "delete_ask"),
        reply_markup=keyboard
    )

async def delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query    = update.callback_query
    user_id  = query.from_user.id
    await query.answer()

    index    = int(query.data.split("_")[1])
    playlist = load_playlist()
    user_key = str(user_id)
    songs    = playlist.get(user_key, [])

    if index < 0 or index >= len(songs):
        await query.edit_message_text("⚠️ Երգը չգտնվեց։")
        return

    removed = songs.pop(index)
    playlist[user_key] = songs
    save_playlist(playlist)

    audio_path = removed.get("audio_path", "")
    cover_path = removed.get("cover_path", "")

    if audio_path and os.path.exists(audio_path):
        os.remove(audio_path)

    if cover_path and os.path.exists(cover_path):
        cover_still_used = any(
            s.get("cover_path") == cover_path for s in songs
        )
        if not cover_still_used:
            os.remove(cover_path)

    await query.edit_message_text(
        t(user_id, "delete_done").format(
            title=removed["title"], artist=removed["artist"]
        )
    )

# ─────────────────────────────────────────
# PHOTO  →  Audio + Tags fertig → Frage: Speichern oder Löschen?
# ─────────────────────────────────────────

async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if user_id not in waiting_users:
        return

    data = waiting_users[user_id]

    if data["step"] != "photo":
        return

    # ── Cover herunterladen ──────────────────────────────────────────
    photo      = update.message.photo[-1]
    photo_file = await context.bot.get_file(photo.file_id)
    cover_path = f"covers/{user_id}.jpg"
    await photo_file.download_to_drive(cover_path)

    # ── Audio von Telegram herunterladen ────────────────────────────
    safe_name  = data["file_name"].replace("/", "_")
    audio_path = f"downloads/{user_id}_{safe_name}"
    telegram_audio = await context.bot.get_file(data["file_id"])
    await telegram_audio.download_to_drive(audio_path)

    # ── ID3-Tags schreiben ───────────────────────────────────────────
    try:
        audio_tags = ID3(audio_path)
    except Exception:
        audio_tags = ID3()

    audio_tags.delall("TIT2")
    audio_tags.delall("TPE1")
    audio_tags.delall("APIC")

    audio_tags.add(TIT2(encoding=3, text=data["title"]))
    audio_tags.add(TPE1(encoding=3, text=data["artist"]))

    with open(cover_path, "rb") as cover_file:
        audio_tags.add(
            APIC(
                encoding=3,
                mime="image/jpeg",
                type=3,
                desc="Cover",
                data=cover_file.read(),
            )
        )

    audio_tags.save(audio_path, v2_version=3)

    # ── Duplikat-Check ───────────────────────────────────────────────
    playlist = load_playlist()
    user_key = str(user_id)
    existing = playlist.get(user_key, [])

    already_exists = any(
        s["title"] == data["title"] and s["artist"] == data["artist"]
        for s in existing
    )

    if already_exists:
        if os.path.exists(audio_path):
            os.remove(audio_path)
        if os.path.exists(cover_path):
            os.remove(cover_path)
        del waiting_users[user_id]
        await update.message.reply_text(t(user_id, "duplicate"))
        return

    # ── Pfade im State speichern ─────────────────────────────────────
    data["audio_path"] = audio_path
    data["cover_path"] = cover_path
    data["step"]       = "confirm"

    # ── Fertiges Audio schicken ──────────────────────────────────────
    with open(audio_path, "rb") as audio_file, \
         open(cover_path, "rb") as thumb_file:

        sent = await update.message.reply_audio(
            audio     = InputFile(audio_file, filename=safe_name),
            thumbnail = InputFile(thumb_file, filename="cover.jpg"),
            title     = data["title"],
            performer = data["artist"],
            read_timeout  = 60,
            write_timeout = 60,
        )

    data["sent_file_id"] = sent.audio.file_id

    # ── Frage: Speichern oder Löschen? ───────────────────────────────
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(t(user_id, "save_yes"), callback_data="save_yes"),
        InlineKeyboardButton(t(user_id, "save_no"),  callback_data="save_no"),
    ]])

    await update.message.reply_text(
        t(user_id, "save_question"),
        reply_markup=keyboard
    )

# ─────────────────────────────────────────
# CALLBACK: Speichern / Löschen
# ─────────────────────────────────────────

async def save_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query   = update.callback_query
    user_id = query.from_user.id
    await query.answer()

    if user_id not in waiting_users or waiting_users[user_id].get("step") != "confirm":
        await query.edit_message_text("⚠️")
        return

    data = waiting_users[user_id]

    if query.data == "save_yes":
        playlist = load_playlist()
        user_key = str(user_id)

        if user_key not in playlist:
            playlist[user_key] = []

        playlist[user_key].append({
            "title":         data["title"],
            "artist":        data["artist"],
            "original_name": data["file_name"],
            "audio_path":    data["audio_path"],
            "cover_path":    data["cover_path"],
            "file_id":       data.get("sent_file_id", ""),
        })
        save_playlist(playlist)

        await query.edit_message_text(t(user_id, "song_saved"))

    elif query.data == "save_no":
        audio_path = data.get("audio_path", "")
        cover_path = data.get("cover_path", "")

        if audio_path and os.path.exists(audio_path):
            os.remove(audio_path)
        if cover_path and os.path.exists(cover_path):
            os.remove(cover_path)

        await query.edit_message_text(t(user_id, "song_discarded"))

    del waiting_users[user_id]

# ─────────────────────────────────────────
# /myplaylist  →  nur Audios schicken, kein Text
# ─────────────────────────────────────────

async def myplaylist(update: Update, context: ContextTypes.DEFAULT_TYPE):
    playlist = load_playlist()
    user_id  = str(update.effective_user.id)

    if user_id not in playlist or len(playlist[user_id]) == 0:
        await update.message.reply_text(t(int(user_id), "playlist_empty"))
        return

    songs = playlist[user_id]

    async def send_one(song):
        file_id    = song.get("file_id", "")
        audio_path = song.get("audio_path", "")
        cover_path = song.get("cover_path", "")

        if file_id:
            await update.message.reply_audio(
                audio     = file_id,
                title     = song["title"],
                performer = song["artist"],
            )
            return

        if not audio_path or not os.path.exists(audio_path):
            return

        if cover_path and os.path.exists(cover_path):
            with open(audio_path, "rb") as af, open(cover_path, "rb") as cf:
                sent = await update.message.reply_audio(
                    audio     = InputFile(af, filename=os.path.basename(audio_path)),
                    thumbnail = InputFile(cf, filename="cover.jpg"),
                    title     = song["title"],
                    performer = song["artist"],
                    read_timeout  = 60,
                    write_timeout = 60,
                )
        else:
            with open(audio_path, "rb") as af:
                sent = await update.message.reply_audio(
                    audio     = InputFile(af, filename=os.path.basename(audio_path)),
                    title     = song["title"],
                    performer = song["artist"],
                    read_timeout  = 60,
                    write_timeout = 60,
                )

        song["file_id"] = sent.audio.file_id
        save_playlist(playlist)

    await asyncio.gather(*[send_one(song) for song in songs])

# ─────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────

def main():
    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start",      start))
    app.add_handler(CommandHandler("addsong",    addsong))
    app.add_handler(CommandHandler("myplaylist", myplaylist))
    app.add_handler(CommandHandler("deletesong", deletesong))
    app.add_handler(CommandHandler("support",    support))
    app.add_handler(CommandHandler("lang",       lang))

    app.add_handler(CallbackQueryHandler(lang_callback,   pattern="^lang_"))
    app.add_handler(CallbackQueryHandler(delete_callback, pattern="^delete_"))
    app.add_handler(CallbackQueryHandler(save_callback,   pattern="^save_"))

    app.add_handler(MessageHandler(filters.AUDIO | filters.VOICE, handle_audio))
    app.add_handler(MessageHandler(filters.PHOTO,                  handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("🔥 MyPlaylist Bot läuft!")
    app.run_polling()


if __name__ == "__main__":
    main()
