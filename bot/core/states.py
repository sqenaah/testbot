"""FSM state definitions for aiogram 3.

In aiogram 3 the recommended way is `StatesGroup` + `State` objects,
which the framework stores per-user inside a `MemoryStorage` (or Redis/etc).
"""
from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class AddSong(StatesGroup):
    """Manual add-song flow: user uploads → title → font → artist → font → photo."""
    waiting_audio = State()
    title_input   = State()
    title_font    = State()
    artist_input  = State()
    artist_font   = State()
    photo         = State()
    confirm       = State()


class QuickEdit(StatesGroup):
    """Quick edit flow: select field to edit → edit value."""
    selecting_field = State()
    editing_title   = State()
    editing_artist  = State()
    editing_cover   = State()


class CoverUpload(StatesGroup):
    """Cover upload flow: URL or file."""
    choosing_source = State()  # URL or file
    url_input       = State()
    file_input      = State()


class AudioTrim(StatesGroup):
    """Audio trimming: select start and end times."""
    waiting_start = State()
    waiting_end   = State()


class ShareSong(StatesGroup):
    """Share song with other chats/users."""
    selecting_chat = State()


class YouTubeFlow(StatesGroup):
    """YouTube search → pick → download → optional edit flow."""
    waiting_query = State()


class SendBroadcast(StatesGroup):
    """Broadcast/send to all users: prepare message → add buttons → send."""
    waiting_message = State()  # Awaiting message via /send or reply
    confirming_send = State()  # Preview & confirm
    adding_button = State()  # Adding button to broadcast
    button_name = State()  # Getting button name
    button_url = State()  # Getting button URL
    sending = State()  # Currently sending to all users


class SongPreview(StatesGroup):
    """Song preview & metadata editing flow."""
    viewing = State()  # Viewing preview with edit buttons
    editing_title = State()  # Editing song title
    editing_artist = State()  # Editing song artist
    editing_cover = State()  # Editing cover
    picking       = State()
    downloading   = State()
    done          = State()
