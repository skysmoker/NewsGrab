"""История обработанных ссылок: чтобы не скачивать одно и то же повторно."""
from __future__ import annotations

import json
import os
from datetime import datetime

from . import config

HISTORY_FILE = os.path.join(config.BASE_DIR, ".newsgrab_history.json")


def _load() -> dict:
    try:
        with open(HISTORY_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


LAST_DAY_KEY = "_last_day"


def last_day() -> str:
    """Дата последнего обработанного дня («ГГГГ-ММ-ДД») или ''."""
    value = _load().get(LAST_DAY_KEY)
    return value if isinstance(value, str) and value else ""


def remember_last_day(day: str) -> None:
    """Запоминает последний обработанный день для объединения/.doc после
    перезапуска (в т.ч. после автообновления)."""
    if not day:
        return
    data = _load()
    if data.get(LAST_DAY_KEY) != day:
        data[LAST_DAY_KEY] = day
        _save(data)


def already_downloaded(url: str) -> bool:
    """Была ли ссылка успешно обработана ранее (есть локальная папка)."""
    data = _load()
    entry = data.get(url)
    if not isinstance(entry, dict):
        return False
    folder = entry.get("folder")
    return bool(folder) and os.path.isdir(folder)


def remember(url: str, folder: str) -> None:
    data = _load()
    data[url] = {
        "folder": folder,
        "at": datetime.now().isoformat(timespec="seconds"),
    }
    _save(data)


def forget(url: str) -> None:
    data = _load()
    if data.pop(url, None) is not None:
        _save(data)


def reset() -> None:
    _save({})
