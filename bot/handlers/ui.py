"""UI helpers — keep keyboards and 'pretty' layouts in one place."""
from __future__ import annotations

from typing import Iterable, List, Optional, Tuple

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)

from bot.texts import t


# ── Wrapper used everywhere in the bot ─────────────────

def _lbl(lang: str, key: str) -> str:
    return t(lang, key)


# ── Top-level keyboard builders ─────────────────────────

def main_menu_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Main menu.

    Per the latest request the ➕ Новая песня and 🗑 Удалить кнопки
    are removed from here — adding and deleting songs now happens from
    inside the playlist view (which always has its own add / delete
    actions). That keeps the top-level menu focused on top-level tasks.
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_youtube"),  callback_data="menu:youtube"),
            InlineKeyboardButton(text=_lbl(lang, "menu_playlist"), callback_data="menu:playlist"),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_lang"),     callback_data="menu:lang"),
            InlineKeyboardButton(text=_lbl(lang, "menu_support"),  callback_data="menu:support"),
        ],
    ])


def playlist_keyboard(lang: str, count: int) -> InlineKeyboardMarkup:
    """Same as main menu but the playlist button shows the count."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text=_lbl(lang, "menu_playlist_count").format(count=count),
                callback_data="menu:playlist",
            ),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_youtube"),  callback_data="menu:youtube"),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_lang"),     callback_data="menu:lang"),
            InlineKeyboardButton(text=_lbl(lang, "menu_support"),  callback_data="menu:support"),
        ],
    ])


# Kept for backward-compatibility (some handlers still reference it).
def settings_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=_lbl(lang, "settings_language"), callback_data="settings:lang")],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_back"),   callback_data="menu:home"),
            InlineKeyboardButton(text=_lbl(lang, "menu_close"),  callback_data="action:cancel"),
        ],
    ])


def language_keyboard(current: str) -> InlineKeyboardMarkup:
    flag_ru = "✅ " if current == "ru" else ""
    flag_hy = "✅ " if current == "hy" else ""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"{flag_ru}🇷🇺 Русский", callback_data="lang:ru"),
            InlineKeyboardButton(text=f"{flag_hy}🇦🇲 Հայերեն", callback_data="lang:hy"),
        ],
        [
            InlineKeyboardButton(text="🔙 Back", callback_data="settings:back"),
        ],
    ])


def yt_pick_keyboard(lang: str, results: Iterable[dict]) -> InlineKeyboardMarkup:
    """Build the YouTube search-results keyboard.

    Layout (per request):
      1. One button per result (no numbering, music-note prefix 🎵).
      2. Trailing row: 🔍 Ուրdelays + 🔙 Գdelays մenjoy (search-again + back).
    """
    buttons: List[List[InlineKeyboardButton]] = []
    for r in results:
        dur = _fmt_duration(r.get("duration"))
        ch = r.get("channel") or "—"
        title = (r.get("title") or "—")[:48]
        text = f"⬇️ {title}  ·  {ch}"
        if dur:
            text += f"  ·  ⏱ {dur}"
        buttons.append([
            InlineKeyboardButton(text=text, callback_data=f"yt:pick:{r['id']}")
        ])
    # Trailing action row — moved to the very end of the keyboard.
    buttons.append([
        InlineKeyboardButton(
            text=_lbl(lang, "yt_more"),
            callback_data="yt:more",
        ),
        InlineKeyboardButton(
            text=_lbl(lang, "menu_back"),
            callback_data="menu:home",
        ),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def yt_done_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=_lbl(lang, "yt_add"),        callback_data="yt:save"),
            InlineKeyboardButton(text=_lbl(lang, "yt_edit"),       callback_data="yt:edit"),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "yt_redownload"),  callback_data="yt:redownload"),
            InlineKeyboardButton(text=_lbl(lang, "menu_back"),      callback_data="yt:cancel"),
        ],
    ])


def confirm_keyboard(lang: str, yes_cb: str, no_cb: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=_lbl(lang, "save_yes"), callback_data=yes_cb),
            InlineKeyboardButton(text=_lbl(lang, "save_no"),  callback_data=no_cb),
        ],
    ])


def delete_playlist_keyboard(lang: str, songs: List[dict]) -> InlineKeyboardMarkup:
    buttons: List[List[InlineKeyboardButton]] = []
    for i, s in enumerate(songs):
        title = (s.get("title") or "—")[:32]
        artist = (s.get("artist") or "—")[:24]
        buttons.append([
            InlineKeyboardButton(
                text=f"🗑 {title} — {artist}",
                callback_data=f"del:ask:{i}",
            )
        ])
    buttons.append([
        InlineKeyboardButton(text=_lbl(lang, "menu_back"), callback_data="menu:home"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def delete_confirm_keyboard(lang: str, index: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=_lbl(lang, "delete_yes"),
                                 callback_data=f"del:do:{index}"),
            InlineKeyboardButton(text=_lbl(lang, "delete_no"),
                                 callback_data="del:cancel"),
        ],
    ])


def yt_back_keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=_lbl(lang, "menu_back"),
                              callback_data="menu:home")],
    ])


def cancel_keyboard(lang: str, *, with_close: bool = False) -> InlineKeyboardMarkup:
    """Inline keyboard shown while the bot is waiting for a piece of input
    (e.g. the YouTube search query, or the AddSong prompt).

    Per the latest user request, the YouTube search screen should only
    show the 🔙 Гdelays մenjoy button (no ❌ Փakdelays). Other input flows
    (e.g. AddSong's initial prompt) can opt back into the second button
    by passing ``with_close=True``.
    """
    if with_close:
        return InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text=_lbl(lang, "menu_back"),
                                     callback_data="menu:home"),
                InlineKeyboardButton(text=_lbl(lang, "menu_close"),
                                     callback_data="action:cancel"),
            ],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_back"),
                                 callback_data="menu:home"),
        ],
    ])


def add_or_edit_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Buttons that live under the preview audio.

    They are attached to the audio message itself (via reply_markup on
    send_audio), so the user sees:

      ▶️ Track
      ┌─────────────────────────────┐
      │ 🎧 title — artist  🔊 3:45  │
      │ ┌──────────────────────────┐ │
      │ │    ▶  ⏸  ⏭  ⏮          │ │
      │ └──────────────────────────┘ │
      └─────────────────────────────┘
      ┌──────────────────────────────┐
      │ ➕ Add  │  ✏️ Edit           │
      └──────────────────────────────┘
      ┌──────────────────────────────┐
      │ ❌ Cancel                    │
      └──────────────────────────────┘
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text=_lbl(lang, "add_to_playlist"),
                callback_data="add:confirm",
            ),
            InlineKeyboardButton(
                text=_lbl(lang, "add_edit"),
                callback_data="add:edit",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_lbl(lang, "add_cancel"),
                callback_data="add:cancel",
            ),
        ],
    ])


def empty_keep_keyboard(lang: str, field: str) -> InlineKeyboardMarkup:
    """Two buttons under every 'enter X' prompt.

    field is one of: 'title', 'artist', 'photo'. The callback_data is
    'edit:skip:empty:<field>' or 'edit:skip:keep:<field>' so the handlers
    can route cleanly without string parsing of free-form user input.
    """
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text=_lbl(lang, "btn_empty"),
                callback_data=f"edit:skip:empty:{field}",
            ),
            InlineKeyboardButton(
                text=_lbl(lang, "btn_keep"),
                callback_data=f"edit:skip:keep:{field}",
            ),
        ],
        [
            InlineKeyboardButton(text=_lbl(lang, "menu_back"),
                                 callback_data="menu:home"),
            InlineKeyboardButton(text=_lbl(lang, "menu_close"),
                                 callback_data="action:cancel"),
        ],
    ])


def home_keyboard(lang: str) -> InlineKeyboardMarkup:
    return main_menu_keyboard(lang)


# ── Misc utilities ──────────────────────────────────────

def _fmt_duration(d) -> str:
    if not isinstance(d, (int, float)) or d <= 0:
        return ""
    d = int(d)
    m, s = divmod(d, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02}:{s:02}"
    return f"{m}:{s:02}"


def split_song_into_rows(items: List[Tuple[int, dict]], per_row: int = 2) -> List[List[InlineKeyboardButton]]:
    rows: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []
    for idx, _ in items:
        if len(row) >= per_row:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


# ── Playlist pagination ────────────────────────────────

PLAYLIST_PAGE_SIZE = 10  # 5 rows × 2 songs = 10 songs per page


def _truncate(text: str, limit: int) -> str:
    text = (text or "—").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def playlist_page_keyboard(
    lang: str,
    page: int,
    total_pages: int,
    songs_on_page: List[dict],
) -> InlineKeyboardMarkup:
    """Deprecated — kept for backward compatibility. Use
    :func:`rebuild_playlist_keyboard` instead, which builds the keyboard
    directly from the full song list and a page index.
    """
    return rebuild_playlist_keyboard(lang, page, songs_on_page)


def rebuild_playlist_keyboard(
    lang: str,
    page: int,
    songs: List[dict],
) -> InlineKeyboardMarkup:
    """Build a complete inline keyboard for a single playlist page.

    ``songs`` is the FULL list of songs in the user's playlist. ``page`` is
    0-based. This function slices the list, builds the song buttons, and
    adds the pagination / menu rows.
    """
    total = len(songs)
    total_pages = max(1, (total + PLAYLIST_PAGE_SIZE - 1) // PLAYLIST_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))

    start = page * PLAYLIST_PAGE_SIZE
    end = start + PLAYLIST_PAGE_SIZE
    on_page = songs[start:end]

    rows: List[List[InlineKeyboardButton]] = []

    def _label(s: dict, display_index: int) -> str:
        title = _truncate(s.get("title") or "—", 26)
        artist = _truncate(s.get("artist") or "—", 18)
        return f"▶️ {display_index}. {title} — {artist}"

    # Song rows: 2 per row, callback = pl:play:<absolute-index>
    for i in range(0, len(on_page), 2):
        row: List[InlineKeyboardButton] = []
        for j in range(i, min(i + 2, len(on_page))):
            absolute_idx = start + j
            row.append(InlineKeyboardButton(
                text=_label(on_page[j], absolute_idx + 1),
                callback_data=f"pl:play:{absolute_idx}",
            ))
        rows.append(row)

    # Pagination row
    if total_pages > 1:
        nav: List[InlineKeyboardButton] = []
        if page > 0:
            nav.append(InlineKeyboardButton(
                text="⬅️",
                callback_data=f"pl:page:{page - 1}",
            ))
        nav.append(InlineKeyboardButton(
            text=f"📄 {page + 1}/{total_pages}",
            callback_data="pl:noop",
        ))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(
                text="➡️",
                callback_data=f"pl:page:{page + 1}",
            ))
        rows.append(nav)

    # Trailing menu — add / delete now live here, since the top-level
    # main menu no longer carries those buttons. Add opens the YouTube
    # search flow (the only way to add a track is via YouTube now);
    # delete opens the in-playlist delete picker.
    rows.append([
        InlineKeyboardButton(
            text=_lbl(lang, "menu_addsong"),
            callback_data="menu:youtube",
        ),
        InlineKeyboardButton(
            text=_lbl(lang, "menu_delete"),
            callback_data="menu:delete",
        ),
    ])
    rows.append([
        InlineKeyboardButton(
            text=_lbl(lang, "menu_back"),
            callback_data="menu:home",
        ),
    ])

    return InlineKeyboardMarkup(inline_keyboard=rows)


# ── Quick edit / cover keyboards ────────────────────

def quick_edit_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Select which field to quick edit."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✏️ Название",
                callback_data="qedit:field:title",
            ),
            InlineKeyboardButton(
                text="🎤 Исполнитель",
                callback_data="qedit:field:artist",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🖼️ Обложка",
                callback_data="qedit:field:cover",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🔙 Назад",
                callback_data="menu:home",
            ),
        ],
    ])


def cover_upload_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Choose cover source: URL or file."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🔗 Из URL",
                callback_data="cover:source:url",
            ),
            InlineKeyboardButton(
                text="📁 Из файла",
                callback_data="cover:source:file",
            ),
        ],
        [
            InlineKeyboardButton(
                text="❌ Удалить обложку",
                callback_data="cover:source:remove",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🔙 Назад",
                callback_data="menu:home",
            ),
        ],
    ])


def cover_preview_keyboard(lang: str, has_cover: bool) -> InlineKeyboardMarkup:
    """Preview and confirm cover."""
    buttons: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text="✅ Сохранить",
                callback_data="cover:confirm",
            ),
            InlineKeyboardButton(
                text="🔄 Изменить",
                callback_data="cover:change",
            ),
        ],
    ]
    if has_cover:
        buttons.append([
            InlineKeyboardButton(
                text="❌ Удалить обложку",
                callback_data="cover:delete",
            ),
        ])
    buttons.append([
        InlineKeyboardButton(
            text="🔙 Отмена",
            callback_data="menu:home",
        ),
    ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def trim_controls_keyboard(lang: str) -> InlineKeyboardMarkup:
    """Audio trimming: start/end time input."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⏱️ Начало (mm:ss)",
                callback_data="trim:start",
            ),
        ],
        [
            InlineKeyboardButton(
                text="⏱️ Конец (mm:ss)",
                callback_data="trim:end",
            ),
        ],
        [
            InlineKeyboardButton(
                text="✅ Обрезать",
                callback_data="trim:apply",
            ),
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data="menu:home",
            ),
        ],
    ])


def share_chats_keyboard(lang: str, chats: List[dict]) -> InlineKeyboardMarkup:
    """List of chats to share song to."""
    buttons: List[List[InlineKeyboardButton]] = []
    
    # Add "Saved Messages" option
    buttons.append([
        InlineKeyboardButton(
            text="💾 Сохраненные сообщения",
            callback_data="share:chat:saved",
        ),
    ])
    
    # Add user's chats
    for chat in chats[:10]:  # Limit to 10 chats
        chat_id = chat.get("chat_id")
        title = chat.get("title", "—")[:30]
        chat_type = chat.get("type", "group")
        
        # Emoji based on chat type
        emoji = "👥" if chat_type in ("group", "supergroup") else "📢" if chat_type == "channel" else "👤"
        
        buttons.append([
            InlineKeyboardButton(
                text=f"{emoji} {title}",
                callback_data=f"share:chat:{chat_id}",
            ),
        ])
    
    # Add navigation
    buttons.append([
        InlineKeyboardButton(
            text="🔙 Назад",
            callback_data="share:cancel",
        ),
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def add_or_edit_keyboard_with_share(lang: str) -> InlineKeyboardMarkup:
    """Buttons under audio: Add, Edit, Share, Cancel."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text=_lbl(lang, "add_to_playlist"),
                callback_data="add:confirm",
            ),
            InlineKeyboardButton(
                text=_lbl(lang, "add_edit"),
                callback_data="add:edit",
            ),
        ],
        [
            InlineKeyboardButton(
                text="📤 Поделиться",
                callback_data="add:share",
            ),
            InlineKeyboardButton(
                text=_lbl(lang, "add_cancel"),
                callback_data="add:cancel",
            ),
        ],
    ])


# ── Broadcast / Send to all ────────────────────────────

def broadcast_preview_keyboard() -> InlineKeyboardMarkup:
    """Preview keyboard for broadcast message: Send and Add Button."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📤 Отправить",
                callback_data="broadcast:send",
            ),
            InlineKeyboardButton(
                text="➕ Добавить кнопку",
                callback_data="broadcast:add_button",
            ),
        ],
    ])


def broadcast_with_buttons_keyboard(buttons: List[Tuple[str, str]]) -> InlineKeyboardMarkup:
    """Keyboard showing broadcast buttons for preview."""
    kb_buttons = []
    for btn_name, btn_url in buttons:
        kb_buttons.append([
            InlineKeyboardButton(
                text=btn_name,
                url=btn_url,
            ),
        ])
    
    # Add control buttons at bottom
    kb_buttons.append([
        InlineKeyboardButton(
            text="📤 Отправить",
            callback_data="broadcast:send",
        ),
        InlineKeyboardButton(
            text="➕ Добавить кнопку",
            callback_data="broadcast:add_button",
        ),
    ])
    
    kb_buttons.append([
        InlineKeyboardButton(
            text="❌ Удалить последнюю кнопку",
            callback_data="broadcast:delete_button",
        ),
    ])
    
    return InlineKeyboardMarkup(inline_keyboard=kb_buttons)


def broadcast_sending_keyboard() -> InlineKeyboardMarkup:
    """Keyboard during broadcast sending (disabled state)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="⏹ Остановить",
                callback_data="broadcast:stop",
            ),
        ],
    ])


# ── Song Preview & Metadata Editing ────────────────────

def song_preview_keyboard() -> InlineKeyboardMarkup:
    """Buttons for song preview: edit title, artist, cover, save."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="📝 Название",
                callback_data="preview:edit:title",
            ),
            InlineKeyboardButton(
                text="🎤 Исполнитель",
                callback_data="preview:edit:artist",
            ),
        ],
        [
            InlineKeyboardButton(
                text="🖼️ Обложка",
                callback_data="preview:edit:cover",
            ),
            InlineKeyboardButton(
                text="🎧 Послушать",
                callback_data="preview:listen",
            ),
        ],
        [
            InlineKeyboardButton(
                text="✅ Сохранить",
                callback_data="preview:save",
            ),
            InlineKeyboardButton(
                text="📤 Поделиться",
                callback_data="preview:share",
            ),
        ],
        [
            InlineKeyboardButton(
                text="❌ Отмена",
                callback_data="preview:cancel",
            ),
        ],
    ])
