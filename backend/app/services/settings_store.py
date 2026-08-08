"""Tiny key/value settings store backed by the app_settings table."""
from __future__ import annotations

from ..config import settings as env_settings
from ..database import SessionLocal
from ..models import AppSetting

_DEFAULTS = {
    "reminder_email": lambda: env_settings.reminder_email,
    "timezone": lambda: env_settings.timezone,
}


def get_setting(key: str, default: str = "") -> str:
    db = SessionLocal()
    try:
        row = db.get(AppSetting, key)
        if row and row.value:
            return row.value
    finally:
        db.close()
    fallback = _DEFAULTS.get(key)
    return fallback() if fallback else default


def set_setting(key: str, value: str) -> None:
    db = SessionLocal()
    try:
        row = db.get(AppSetting, key)
        if row:
            row.value = value
        else:
            db.add(AppSetting(key=key, value=value))
        db.commit()
    finally:
        db.close()


def get_timezone() -> str:
    return get_setting("timezone") or env_settings.timezone
