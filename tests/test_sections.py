"""Тесты разделов, чтения источников и сохранения с разделами."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import config, saver
from app.extractor import ExtractResult
from app.sections import SECTIONS, normalize_section
from app.sources import LinkItem, parse_line, read_links


# ---------- sections ----------
def test_sections_count():
    assert SECTIONS == ["Аналитика", "Интеграции", "Страны СНГ", "Наука"]


@pytest.mark.parametrize("raw,expected", [
    ("Аналитика", "Аналитика"),
    ("аналитика", "Аналитика"),
    ("analytics", "Аналитика"),
    ("Страны СНГ", "Страны СНГ"),
    ("снг", "Страны СНГ"),
    ("cis", "Страны СНГ"),
    ("наука", "Наука"),
    ("science", "Наука"),
    ("Интеграции", "Интеграции"),
])
def test_normalize_section(raw, expected):
    assert normalize_section(raw) == expected


def test_normalize_unknown():
    assert normalize_section("Спорт") is None
    assert normalize_section("") is None


# ---------- sources ----------
def test_parse_line_url_only():
    item = parse_line("https://ria.ru/1")
    assert item.url == "https://ria.ru/1"
    assert item.section is None


def test_parse_line_with_section():
    item = parse_line("https://ria.ru/1 ; Аналитика")
    assert item.url == "https://ria.ru/1"
    assert item.section == "Аналитика"


def test_parse_line_ignores_comments_and_empty():
    assert parse_line("# https://x.ru/1") is None
    assert parse_line("   ") is None
    assert parse_line("нет ссылки") is None


def test_read_text_file(tmp_path):
    p = tmp_path / "l.txt"
    p.write_text("https://a.ru/1 ; Наука\nhttps://a.ru/2\n", encoding="utf-8")
    items = read_links(str(p), default_section="Интеграции")
    assert items[0].section == "Наука"
    assert items[1].section == "Интеграции"


def test_read_csv_with_header(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("url;раздел;заголовок\nhttps://a.ru/1;снг;Т\n", encoding="utf-8")
    items = read_links(str(p))
    assert items[0].section == "Страны СНГ"
    assert items[0].title == "Т"


def test_read_xlsx(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["url", "раздел", "заголовок"])
    ws.append(["https://a.ru/1", "наука", "Заголовок"])
    path = tmp_path / "l.xlsx"
    wb.save(path)
    items = read_links(str(path))
    assert len(items) == 1
    assert items[0].section == "Наука"
    assert items[0].title == "Заголовок"


def test_read_unsupported(tmp_path):
    p = tmp_path / "l.json"
    p.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        read_links(str(p))


# ---------- saver с разделами ----------
def test_save_article_into_section(tmp_path):
    r = ExtractResult(url="https://example.com/x", title="T", text="txt")
    summary = saver.save_article(r, 1, str(tmp_path), section="Наука")
    assert summary["relative"] == "Наука/01_example.com"
    assert os.path.isdir(os.path.join(str(tmp_path), "Наука", "01_example.com"))


def test_save_article_without_section(tmp_path):
    r = ExtractResult(url="https://example.com/x", title="T", text="txt")
    summary = saver.save_article(r, 1, str(tmp_path))
    assert summary["relative"].startswith(saver.UNSORTED)


def test_index_contains_sections(tmp_path):
    r = ExtractResult(url="https://example.com/x", title="T", text="txt")
    s1 = saver.save_article(r, 1, str(tmp_path), section="Аналитика")
    s2 = saver.save_article(r, 2, str(tmp_path), section="Наука")
    index = saver.write_index([s1, s2], str(tmp_path))
    html = open(index, encoding="utf-8").read()
    for name in SECTIONS:
        assert name in html
    assert "https://example.com/x" in html


def test_title_override_saved(tmp_path):
    r = ExtractResult(url="https://example.com/x", title="Исходный", text="txt")
    s = saver.save_article(r, 1, str(tmp_path), section="Наука", title_override="Мой")
    import json
    meta = json.load(open(os.path.join(s["folder"], "meta.json"), encoding="utf-8"))
    assert meta["title"] == "Мой"
    assert meta["source_title"] == "Исходный"
