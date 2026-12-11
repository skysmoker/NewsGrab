"""Чтение ссылок из .txt / .csv / .xlsx и из строк вида «URL ; раздел»."""
from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass

from .sections import normalize_section

URL_RE = re.compile(r"https?://\S+", re.I)


@dataclass
class LinkItem:
    url: str
    section: str | None = None
    title: str = ""


def parse_line(line: str, default_section: str | None = None) -> LinkItem | None:
    """Разбирает строку: 'URL', 'URL ; раздел', 'URL | раздел'."""
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    match = URL_RE.search(line)
    if not match:
        return None
    url = match.group(0).rstrip(",;")
    rest = line[match.end():].strip(" \t;,|")
    section = normalize_section(rest) if rest else None
    return LinkItem(url=url, section=section or default_section)


def read_text_file(path: str, default_section: str | None = None) -> list[LinkItem]:
    items: list[LinkItem] = []
    with open(path, encoding="utf-8-sig") as fh:
        for line in fh:
            item = parse_line(line, default_section)
            if item:
                items.append(item)
    return items


def _section_from_headers(headers: list[str]) -> dict[str, int]:
    """Ищет индексы колонок url / раздел / заголовок (с учётом разных названий)."""
    mapping: dict[str, int] = {}
    for index, raw in enumerate(headers):
        name = (raw or "").strip().lower()
        if name in {"url", "ссылка", "link", "адрес"}:
            mapping.setdefault("url", index)
        elif name in {"раздел", "section", "рубрика", "категория"}:
            mapping.setdefault("section", index)
        elif name in {"заголовок", "title", "название", "заголовок для публикации"}:
            mapping.setdefault("title", index)
    return mapping


def read_csv_file(path: str, default_section: str | None = None) -> list[LinkItem]:
    items: list[LinkItem] = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        # определяем разделитель: ; , или табуляция
        delimiter = ";" if sample.count(";") > sample.count(",") else ","
        if "\t" in sample and sample.count("\t") > sample.count(delimiter):
            delimiter = "\t"
        reader = csv.reader(fh, delimiter=delimiter)
        rows = list(reader)

    if not rows:
        return items

    columns = _section_from_headers(rows[0])
    has_header = "url" in columns
    data_rows = rows[1:] if has_header else rows

    for row in data_rows:
        if not row:
            continue
        if has_header:
            url_cell = row[columns["url"]] if columns["url"] < len(row) else ""
            match = URL_RE.search(url_cell or "")
            if not match:
                continue
            url = match.group(0).rstrip(",;")
            section = None
            if "section" in columns and columns["section"] < len(row):
                section = normalize_section(row[columns["section"]])
            title = ""
            if "title" in columns and columns["title"] < len(row):
                title = (row[columns["title"]] or "").strip()
            items.append(LinkItem(url=url, section=section or default_section, title=title))
        else:
            item = parse_line(delimiter.join(row), default_section)
            if item:
                items.append(item)
    return items


def read_xlsx_file(path: str, default_section: str | None = None) -> list[LinkItem]:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()

    if not rows:
        return []

    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    columns = _section_from_headers(header)
    has_header = "url" in columns
    data_rows = rows[1:] if has_header else rows

    items: list[LinkItem] = []
    for row in data_rows:
        if not row:
            continue

        def cell(name: str) -> str:
            idx = columns.get(name)
            if idx is None or idx >= len(row) or row[idx] is None:
                return ""
            return str(row[idx]).strip()

        if has_header:
            match = URL_RE.search(cell("url"))
            if not match:
                continue
            url = match.group(0).rstrip(",;")
            section = normalize_section(cell("section")) or default_section
            items.append(LinkItem(url=url, section=section, title=cell("title")))
        else:
            joined = " ; ".join(str(c) for c in row if c is not None)
            item = parse_line(joined, default_section)
            if item:
                items.append(item)
    return items


def read_links(path: str, default_section: str | None = None) -> list[LinkItem]:
    """Читает список ссылок по расширению файла. Бросает ValueError для неподдерживаемых."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ""):
        return read_text_file(path, default_section)
    if ext in (".csv", ".tsv"):
        return read_csv_file(path, default_section)
    if ext == ".xlsx":
        return read_xlsx_file(path, default_section)
    raise ValueError(f"Неподдерживаемый формат файла: {ext or '(без расширения)'}")
