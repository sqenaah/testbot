"""In-memory state for the multi-step 'add song' flow.

State is per-user and tracked across handlers. Lost on bot restart
(by design — Mongo holds the durable playlist).
"""
from threading import RLock
from typing import Any, Dict


_states: Dict[int, Dict[str, Any]] = {}
_lock = RLock()


def get(user_id: int) -> Dict[str, Any]:
    with _lock:
        return _states.get(user_id, {})


def set_state(user_id: int, **fields) -> None:
    with _lock:
        current = _states.get(user_id, {})
        current.update(fields)
        _states[user_id] = current


def clear(user_id: int) -> None:
    with _lock:
        _states.pop(user_id, None)


def step(user_id: int) -> str:
    return get(user_id).get("step", "")
