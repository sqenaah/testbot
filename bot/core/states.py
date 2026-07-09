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


class YouTubeFlow(StatesGroup):
    """YouTube search → pick → download → optional edit flow."""
    waiting_query = State()
    picking       = State()
    downloading   = State()
    done          = State()
