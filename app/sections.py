"""Разделы новостей: стандартные, пользовательские и нормализация названий."""
from __future__ import annotations

import json
import os
import re

from . import config

# Порядок важен: он задаёт порядок папок и вкладок
SECTIONS: list[str] = [
    "Аналитика",
    "Интеграции",
    "Страны СНГ",
    "Наука",
]

# Варианты написания, которые встречаются в файлах — приводим к каноничному
ALIASES: dict[str, str] = {
    "аналитика": "Аналитика",
    "analytics": "Аналитика",
    "анализ": "Аналитика",
    "интеграции": "Интеграции",
    "integrations": "Интеграции",
    "интеграция": "Интеграции",
    "страны снг": "Страны СНГ",
    "снг": "Страны СНГ",
    "cis": "Страны СНГ",
    "страны содружества": "Страны СНГ",
    "наука": "Наука",
    "science": "Наука",
    "научные исследования": "Наука",
}

# Пользовательские разделы (вкладки, которые добавил сам пользователь)
CONFIG_FILE = os.path.join(config.BASE_DIR, ".newsgrab_sections.json")

MAX_SECTION_LEN = 40
_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def is_broken_name(value: str) -> bool:
    """Название испорчено (вместо букв — «?» или мусорные символы)."""
    if "?" in value:
        return True
    return bool(re.search(r"[\uFFFD\uFFFE]", value))


def clean_section_name(value: str) -> str:
    """Приводит название к виду, годному для вкладки и папки."""
    name = " ".join((value or "").split())
    name = _INVALID_CHARS.sub("", name).strip(" .")
    if is_broken_name(name):
        return ""
    return name[:MAX_SECTION_LEN]


def _key(value: str) -> str:
    return " ".join((value or "").strip().lower().split())


def all_sections() -> list[str]:
    """Стандартные разделы, затем пользовательские — в порядке вкладок."""
    return list(SECTIONS) + list(custom_sections())


def normalize_section(value: str) -> str | None:
    """Возвращает каноничное имя раздела или None, если раздел не распознан.

    Пользовательский раздел из файла настроек тоже распознаётся.
    """
    if not value:
        return None
    key = _key(value)
    if key in ALIASES:
        return ALIASES[key]
    for section in all_sections():
        if _key(section) == key:
            return section
    return None


def is_custom(section: str) -> bool:
    return _key(section) not in {_key(s) for s in SECTIONS}


def load_custom(path: str | None = None) -> list[str]:
    """Читает пользовательские разделы из файла (пусто, если файла нет)."""
    path = path or CONFIG_FILE
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    names = data.get("sections") if isinstance(data, dict) else None
    result: list[str] = []
    seen = {_key(s) for s in SECTIONS}
    for raw in names or []:
        name = clean_section_name(str(raw))
        key = _key(name)
        if name and key not in seen:
            seen.add(key)
            result.append(name)
    return result


def save_custom(names: list[str], path: str | None = None) -> None:
    """Сохраняет пользовательские разделы (только они, стандартные не пишутся)."""
    path = path or CONFIG_FILE
    custom: list[str] = []
    seen = {_key(s) for s in SECTIONS}
    for raw in names:
        name = clean_section_name(raw)
        key = _key(name)
        if name and key not in seen:
            seen.add(key)
            custom.append(name)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"sections": custom}, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


def add_custom(name: str) -> str:
    """Добавляет раздел (или возвращает существующий с таким названием)."""
    cleaned = clean_section_name(name)
    existing = normalize_section(cleaned)
    if existing:
        return existing
    custom = load_custom()
    custom.append(cleaned)
    save_custom(custom)
    return cleaned


def remove_custom(name: str) -> bool:
    """Удаляет пользовательский раздел. Стандартные разделы не удаляются."""
    custom = load_custom()
    key = _key(name)
    left = [s for s in custom if _key(s) != key]
    if len(left) == len(custom):
        return False
    save_custom(left)
    return True


def custom_sections() -> list[str]:
    """Пользовательские разделы (читаются из файла настроек)."""
    return load_custom()
