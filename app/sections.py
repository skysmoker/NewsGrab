"""Разделы новостей и нормализация их названий."""
from __future__ import annotations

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


def normalize_section(value: str) -> str | None:
    """Возвращает каноничное имя раздела или None, если раздел не распознан."""
    if not value:
        return None
    key = " ".join(value.strip().lower().split())
    if key in ALIASES:
        return ALIASES[key]
    for section in SECTIONS:
        if section.lower() == key:
            return section
    return None
