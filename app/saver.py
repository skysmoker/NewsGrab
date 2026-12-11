"""Сохраняет статьи в output/<дата>/<Раздел>/NN_сайт/ и строит index.html."""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from html import escape
from urllib.parse import urlparse

from . import config
from .downloader import download_images
from .extractor import ExtractResult
from .sections import SECTIONS

log = logging.getLogger(__name__)

UNSORTED = "_Без раздела"


def _safe_name(text: str, max_len: int = 40) -> str:
    text = re.sub(r"[^\w.\-]+", "_", text, flags=re.UNICODE)
    return text.strip("._")[:max_len] or "site"


def _site_name(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def build_output_dir(date: datetime | None = None, base: str | None = None) -> str:
    date = date or datetime.now()
    root = base or config.OUTPUT_DIR
    folder = os.path.join(root, date.strftime("%Y-%m-%d"))
    os.makedirs(folder, exist_ok=True)
    return folder


def _unique_dir(parent: str, prefix: str, site: str) -> str:
    candidate = os.path.join(parent, f"{prefix}_{site}")
    suffix = 1
    while os.path.exists(candidate):
        suffix += 1
        candidate = os.path.join(parent, f"{prefix}_{site}_{suffix}")
    return candidate


def save_article(result: ExtractResult, index: int, out_dir: str,
                 section: str | None = None, title_override: str = "") -> dict:
    """Складывает одну статью в out_dir/<Раздел>/NN_сайт/. Возвращает сводку."""
    section_dir = os.path.join(out_dir, section or UNSORTED)
    os.makedirs(section_dir, exist_ok=True)

    article_dir = _unique_dir(section_dir, f"{index:02d}", _safe_name(_site_name(result.url)))
    os.makedirs(article_dir, exist_ok=True)

    title = title_override or result.title

    with open(os.path.join(article_dir, "text.txt"), "w", encoding="utf-8") as fh:
        fh.write(result.text or "")

    html_doc = (
        "<!DOCTYPE html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{escape(title)}</title>\n</head>\n<body>\n"
        f"<h1>{escape(title)}</h1>\n"
        f"<p><em>Источник: <a href=\"{escape(result.url)}\">{escape(result.url)}</a></em></p>\n"
        f"{result.text_html or ''}\n</body>\n</html>\n"
    )
    with open(os.path.join(article_dir, "text.html"), "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    images = download_images(result.images[: config.MAX_IMAGES_PER_ARTICLE],
                             os.path.join(article_dir, "images"))

    meta = {
        "url": result.url,
        "site": _site_name(result.url),
        "section": section or UNSORTED,
        "source_title": result.title,
        "title": title_override,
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
        "relative": os.path.relpath(article_dir, out_dir).replace("\\", "/"),
        "url": result.url,
        "section": section or UNSORTED,
        "site": _site_name(result.url),
        "title": title,
        "chars": len(result.text),
        "images": len(images),
        "needs_manual_fix": result.needs_manual_fix,
        "error": result.error,
    }


STATUS_STYLE = {
    "ok": ("#e7f6ec", "#146c43", "ок"),
    "short": ("#fff6e0", "#8a5b00", "мало текста"),
    "error": ("#fdecea", "#b42318", "ошибка"),
}


def _status(summary: dict) -> str:
    if summary["error"]:
        return "error"
    if summary["needs_manual_fix"]:
        return "short"
    return "ok"


def write_index(summaries: list[dict], out_dir: str) -> str:
    """Создаёт index.html — сводную таблицу всех статей за день."""
    sections = SECTIONS + [UNSORTED]
    grouped: dict[str, list[dict]] = {s: [] for s in sections}
    for item in summaries:
        grouped.setdefault(item["section"], []).append(item)

    ok = sum(1 for s in summaries if _status(s) == "ok")
    short = sum(1 for s in summaries if _status(s) == "short")
    err = sum(1 for s in summaries if _status(s) == "error")

    parts: list[str] = []
    parts.append(
        "<!DOCTYPE html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>Новости {os.path.basename(out_dir)}</title>\n"
        "<style>\n"
        "body{font:15px/1.5 -apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
        "margin:0;background:#f6f7f9;color:#1d2330}\n"
        "main{max-width:1150px;margin:0 auto;padding:24px}\n"
        "h1{font-size:24px;margin:0 0 6px}\n"
        ".summary{color:#6b7486;margin-bottom:22px}\n"
        ".chip{display:inline-block;padding:2px 9px;border-radius:20px;font-size:13px;margin-right:8px}\n"
        ".chip.ok{background:#e7f6ec;color:#146c43}\n"
        ".chip.short{background:#fff6e0;color:#8a5b00}\n"
        ".chip.error{background:#fdecea;color:#b42318}\n"
        "h2{font-size:18px;margin:26px 0 10px;padding-bottom:6px;border-bottom:2px solid #e2e6ec}\n"
        "table{width:100%;border-collapse:collapse;background:#fff;border-radius:10px;"
        "overflow:hidden;box-shadow:0 1px 3px rgba(20,30,50,.06)}\n"
        "th,td{text-align:left;padding:9px 11px;border-bottom:1px solid #eef1f5;font-size:14px;vertical-align:top}\n"
        "th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#6b7486;background:#fafbfc}\n"
        "td.n{color:#9aa2b1;width:36px}\n"
        "a{color:#2563eb;text-decoration:none}\n"
        "a:hover{text-decoration:underline}\n"
        ".empty{color:#9aa2b1;padding:10px 2px}\n"
        "</style>\n</head>\n<body>\n<main>\n"
        f"<h1>Новости за {escape(os.path.basename(out_dir))}</h1>\n"
        f"<div class=\"summary\">Всего: <b>{len(summaries)}</b> &nbsp; "
        f"<span class=\"chip ok\">ок: {ok}</span>"
        f"<span class=\"chip short\">мало текста: {short}</span>"
        f"<span class=\"chip error\">ошибок: {err}</span></div>\n"
    )

    for section in sections:
        items = grouped.get(section, [])
        if not items and section == UNSORTED:
            continue
        parts.append(f"<h2>{escape(section)} <span style=\"color:#9aa2b1;"
                     f"font-weight:400;font-size:14px\">({len(items)})</span></h2>\n")
        if not items:
            parts.append("<p class=\"empty\">Нет статей в этом разделе.</p>\n")
            continue
        parts.append("<table>\n<thead><tr><th>#</th><th>Заголовок</th><th>Сайт</th>"
                     "<th>Текст</th><th>Картинок</th><th>Статус</th><th>Папка</th></tr></thead>\n<tbody>\n")
        for i, item in enumerate(items, 1):
            status = _status(item)
            bg, fg, label = STATUS_STYLE[status]
            title = escape(item["title"] or "(без заголовка)")
            url = escape(item["url"])
            folder = escape(item["relative"])
            parts.append(
                "<tr>"
                f"<td class=\"n\">{i}</td>"
                f"<td><a href=\"{url}\" target=\"_blank\" rel=\"noopener\">{title}</a></td>"
                f"<td>{escape(item['site'])}</td>"
                f"<td>{item['chars']}</td>"
                f"<td>{item['images']}</td>"
                f"<td><span style=\"background:{bg};color:{fg};padding:2px 8px;"
                f"border-radius:20px;font-size:12px\">{label}</span></td>"
                f"<td><a href=\"{folder}/text.html\">открыть</a></td>"
                "</tr>\n"
            )
        parts.append("</tbody>\n</table>\n")

    parts.append("</main>\n</body>\n</html>\n")

    index_path = os.path.join(out_dir, "index.html")
    with open(index_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))
    return index_path
