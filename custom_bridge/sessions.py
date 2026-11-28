"""Atomic per-user session, model preference, and workspace bookmark persistence."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Optional

from config import BASE_DIR, DEFAULT_WORKSPACE, SESSIONS_FILE, load_models_catalog

logger = logging.getLogger(__name__)
SESSION_LOCK = asyncio.Lock()


def _default_favorites() -> list[str]:
    return [str(DEFAULT_WORKSPACE), str(BASE_DIR)]


def _default_model_key() -> str:
    _, default_key = load_models_catalog()
    return default_key


def new_session_id() -> str:
    """Generate a short deterministic-format session key for Hermes continuity."""
    return uuid.uuid4().hex[:12]


def load_sessions(sessions_file: Path = SESSIONS_FILE) -> dict[str, dict]:
    """Load user sessions with normalized fields."""
    default_model = _default_model_key()
    default_favs = _default_favorites()

    if sessions_file.exists():
        try:
            raw = sessions_file.read_text(encoding="utf-8")
            data = json.loads(raw)
            normalized: dict[str, dict] = {}
            for uid, val in data.items():
                uid_str = str(uid)
                if isinstance(val, str):
                    normalized[uid_str] = {
                        "session_id": val,
                        "model": default_model,
                        "workspace": str(DEFAULT_WORKSPACE),
                        "favorites": list(default_favs),
                        "initialized": True,
                    }
                elif isinstance(val, dict):
                    favs = val.get("favorites")
                    if not isinstance(favs, list) or not favs:
                        favs = list(default_favs)
                    sid = val.get("session_id") or val.get("conversation_id")
                    normalized[uid_str] = {
                        "session_id": sid,
                        "model": val.get("model", default_model),
                        "workspace": val.get("workspace", str(DEFAULT_WORKSPACE)),
                        "favorites": favs,
                        "initialized": bool(val.get("initialized", bool(sid))),
                    }
            return normalized
        except Exception as e:
            logger.error(f"Error loading sessions: {e}")
    return {}


def save_sessions(sessions: dict[str, dict], sessions_file: Path = SESSIONS_FILE) -> None:
    """Write sessions.json atomically using temp file + fsync + os.replace."""
    try:
        sessions_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = sessions_file.with_suffix(f".tmp.{os.getpid()}")
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(sessions, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_file, sessions_file)
    except Exception as e:
        logger.error(f"Error saving sessions atomically: {e}")


def get_or_init_user_data(sessions: dict[str, dict], user_id: str) -> dict:
    """Return user session record, initializing defaults if absent."""
    if user_id not in sessions:
        sessions[user_id] = {
            "session_id": new_session_id(),
            "model": _default_model_key(),
            "workspace": str(DEFAULT_WORKSPACE),
            "favorites": _default_favorites(),
            "initialized": False,
        }
    elif not sessions[user_id].get("session_id"):
        sessions[user_id]["session_id"] = new_session_id()
    return sessions[user_id]


async def reset_user_session(user_id: str, sessions_file: Path = SESSIONS_FILE) -> str:
    """Reset user's conversation session ID while preserving model, workspace, and favorites."""
    async with SESSION_LOCK:
        sessions = load_sessions(sessions_file)
        existing = sessions.get(user_id, {})
        fresh_sid = new_session_id()
        sessions[user_id] = {
            "session_id": fresh_sid,
            "model": existing.get("model", _default_model_key()),
            "workspace": existing.get("workspace", str(DEFAULT_WORKSPACE)),
            "favorites": existing.get("favorites") or _default_favorites(),
            "initialized": False,
        }
        save_sessions(sessions, sessions_file)
        return fresh_sid


async def mark_session_initialized(
    user_id: str,
    session_id: Optional[str] = None,
    sessions_file: Path = SESSIONS_FILE,
) -> None:
    """Mark the current user session as having received its initial persona prompt."""
    async with SESSION_LOCK:
        sessions = load_sessions(sessions_file)
        u_data = get_or_init_user_data(sessions, user_id)
        if session_id:
            u_data["session_id"] = session_id
        u_data["initialized"] = True
        save_sessions(sessions, sessions_file)
