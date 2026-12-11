"""Сохраняет результат обработки статей в папки с датой."""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from urllib.parse import urlparse

from . import config
from .downloader import download_images
from .extractor import ExtractResult

log = logging.getLogger(__name__)


def _safe_name(text: str, max_len: int = 40) -> str:
    """Делает безопасное имя папки из хоста сайта."""
    text = re.sub(r"[^\w.\-]+", "_", text, flags=re.UNICODE)
    return text.strip("._")[:max_len] or "site"


def _site_name(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def build_output_dir(date: datetime | None = None) -> str:
    date = date or datetime.now()
    folder = os.path.join(config.OUTPUT_DIR, date.strftime("%Y-%m-%d"))
    os.makedirs(folder, exist_ok=True)
    return folder


def save_article(result: ExtractResult, index: int, out_dir: str) -> dict:
    """Складывает одну статью в out_dir/NN_сайт/. Возвращает сводку."""
    site = _safe_name(_site_name(result.url))
    folder_name = f"{index:02d}_{site}"
    article_dir = os.path.join(out_dir, folder_name)
    # если папка уже существует — добавляем суффикс
    suffix = 1
    base_dir = article_dir
    while os.path.exists(article_dir):
        suffix += 1
        article_dir = f"{base_dir}_{suffix}"
    os.makedirs(article_dir, exist_ok=True)

    # text.txt — чистый текст
    with open(os.path.join(article_dir, "text.txt"), "w", encoding="utf-8") as fh:
        fh.write(result.text or "")

    # text.html — с абзацами и подзаголовками
    html_doc = (
        "<!DOCTYPE html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{_html_escape(result.title)}</title>\n</head>\n<body>\n"
        f"<h1>{_html_escape(result.title)}</h1>\n"
        f"<p><em>Источник: <a href=\"{_html_escape(result.url)}\">"
        f"{_html_escape(result.url)}</a></em></p>\n"
        f"{result.text_html or ''}\n</body>\n</html>\n"
    )
    with open(os.path.join(article_dir, "text.html"), "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    # картинки
    images = download_images(result.images[: config.MAX_IMAGES_PER_ARTICLE],
                             os.path.join(article_dir, "images"))

    meta = {
        "url": result.url,
        "site": _site_name(result.url),
        "title": result.title,
        "text_length": len(result.text),
        "needs_manual_fix": result.needs_manual_fix,
        "error": result.error,
        "images": images,
        "processed_at": datetime.now().isoformat(timespec="seconds"),
    }
    with open(os.path.join(article_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)

    return {
        "folder": article_dir,
        "chars": len(result.text),
        "images": len(images),
        "needs_manual_fix": result.needs_manual_fix,
        "error": result.error,
    }


def _html_escape(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
