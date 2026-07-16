"""Locale loader. Caches JSON files in memory."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from bot.config import DEFAULT_LANG, SUPPORTED_LANGS

_TEXTS_DIR = Path(__file__).resolve().parent
_cache: Dict[str, dict] = {}


def get_texts(lang: str) -> dict:
    """Return all strings for a language; fall back to default if missing."""
    if lang in _cache:
        return _cache[lang]

    path = _TEXTS_DIR / f"{lang}.json"
    if not path.exists():
        path = _TEXTS_DIR / f"{DEFAULT_LANG}.json"

    with path.open("r", encoding="utf-8") as f:
        _cache[lang] = json.load(f)
    return _cache[lang]


def t(lang: str, key: str, **kwargs) -> str:
    """Get a translated string with safe fallback."""
    texts = get_texts(lang)
    raw = texts.get(key) or get_texts(DEFAULT_LANG).get(key, key)
    try:
        return raw.format(**kwargs)
    except (KeyError, IndexError, ValueError):
        return raw


def reload() -> None:
    """Clear cache (useful in tests)."""
    _cache.clear()
