"""Сохранение статей в output/<дата>/<Раздел>/NN_сайт/ и сводные файлы.

Каждая статья сохраняется вместе с сырым HTML извлекательной разметки
(`content.html`) — из него строятся объединённые документы с сохранением
полужирного, курсива, подзаголовков и ссылок.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime
from html import escape
from urllib.parse import urlparse

from lxml import etree, html as lhtml

from . import config
from .downloader import download_images
from .extractor import ExtractResult
from .sections import all_sections

log = logging.getLogger(__name__)

UNSORTED = "_Без раздела"
MERGED_FILE = "merged"
SOURCE_FILE = "source.html"

ALLOWED_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "b", "strong", "i", "em", "u",
    "a", "ul", "ol", "li", "blockquote", "br", "hr", "figure", "figcaption",
    "img", "table", "thead", "tbody", "tr", "td", "th", "sup", "sub", "code",
    "pre", "span", "div",
}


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


def archive_summary(root: str | None = None) -> dict:
    """Что лежит в архиве: сколько дней и сколько папок статей."""
    root = root or config.OUTPUT_DIR
    days = 0
    articles = 0
    if os.path.isdir(root):
        for name in os.listdir(root):
            day = os.path.join(root, name)
            if not os.path.isdir(day):
                continue
            days += 1
            for section in os.listdir(day):
                section_dir = os.path.join(day, section)
                if not os.path.isdir(section_dir):
                    continue
                articles += sum(
                    1 for item in os.listdir(section_dir)
                    if os.path.isdir(os.path.join(section_dir, item))
                    and item[:1].isdigit())
    return {"days": days, "articles": articles, "path": root}


def clear_archive(root: str | None = None) -> dict:
    """Удаляет архив скачанных статей (папку output целиком).

    Возвращает сводку: сколько дней и папок статей удалено.
    """
    root = root or config.OUTPUT_DIR
    summary = archive_summary(root)
    if os.path.isdir(root):
        shutil.rmtree(root)
        log.info("архив очищен: %s (%d дней, %d статей)",
                 root, summary["days"], summary["articles"])
    return summary


_EMBEDDED_ATTRS = {"class", "id", "style", "width", "height", "srcset", "data-src"}

# Цвет текста статьи: тёмно-серый из темы сайтов заменяем на чистый чёрный
PAGE_STYLE = (
    "<style>\n"
    "body{color:#000;background:#fff;font:17px/1.65 -apple-system,'Segoe UI',"
    "Roboto,Arial,sans-serif;margin:0}\n"
    "main{max-width:820px;margin:0 auto;padding:28px 20px 60px}\n"
    "p,h1,h2,h3,h4,h5,h6,li,td,th,div,span,blockquote,figcaption{color:#000}\n"
    "a{color:#2563eb;text-decoration:none}a:hover{text-decoration:underline}\n"
    "img{max-width:100%;height:auto;border-radius:8px;margin:12px 0}\n"
    "</style>\n"
)


def _strip_scripts(doc: etree._Element) -> None:
    for el in list(doc.iter()):
        if isinstance(el.tag, str) and el.tag.lower() in ("script", "noscript"):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)


_COLOR_RE = re.compile(r"(?<![\w-])color\s*:\s*[^;\"'}]+;?", re.I)


def _strip_text_colors(doc: etree._Element) -> None:
    """Убирает цвет шрифта из инлайн-стилей: текст должен быть чёрным."""
    for el in doc.iter():
        if not isinstance(el.tag, str):
            continue
        style = el.get("style")
        if not style:
            continue
        if el.tag.lower() == "img":
            # у картинок цвет не важен, остальное оформление тоже не нужно
            el.attrib.pop("style", None)
            continue
        cleaned = _COLOR_RE.sub("", style).strip(" ;")
        if cleaned:
            el.set("style", cleaned)
        else:
            del el.attrib["style"]


def _strip_text_colors_html(markup: str) -> str:
    """Убирает цвет шрифта из готовой разметки статьи (текст — чёрный)."""
    if "color" not in markup:
        return markup
    return _COLOR_RE.sub("", markup)


def _keep_content_images(doc: etree._Element, folder: str) -> None:
    """Оставляет в исходной странице картинки, сохранённые в папку статьи.

    В `meta.json` записан список скачанных файлов (`img_01.jpg`, …), а порядок
    картинок на странице может отличаться (превью og:image идёт первым).
    Первые `<img>` страницы привязываем к скачанным файлам по порядку, а
    лишние (рекламные баннеры, пиксели) убираем — так в `source.html` не
    остаётся мусора, а при объединении легко найти картинки статьи.
    """
    images_dir = os.path.join(folder, "images")
    if not os.path.isdir(images_dir):
        return
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as fh:
            saved = [item.get("file", "") for item in json.load(fh).get("images") or []]
    except (OSError, ValueError):
        saved = []
    saved = [name for name in saved if os.path.isfile(os.path.join(images_dir, name))]
    if not saved:
        saved = sorted(os.listdir(images_dir))
    for position, img in enumerate(list(doc.iter("img"))):
        if position < len(saved):
            img.attrib.clear()
            img.set("src", f"images/{saved[position]}")
        else:
            parent = img.getparent()
            if parent is not None:
                parent.remove(img)


def _save_source(folder: str, result: ExtractResult) -> None:
    """Сохраняет исходный HTML статьи для повторного разбора при объединении."""
    raw = getattr(result, "raw_html", "") or ""
    if not raw.strip():
        # нет исходной страницы — сохраняем уже извлечённую разметку
        if not (result.text_html or "").strip():
            return
        with open(os.path.join(folder, SOURCE_FILE), "w", encoding="utf-8") as fh:
            fh.write(result.text_html)
        return
    try:
        doc = lhtml.fromstring(raw)
    except (etree.ParserError, ValueError):
        with open(os.path.join(folder, SOURCE_FILE), "w", encoding="utf-8") as fh:
            fh.write(raw)
        return
    _strip_scripts(doc)
    _strip_text_colors(doc)
    _keep_content_images(doc, folder)
    # таблицы стилей и скрипты на странице не нужны: они перекрашивают текст
    for style in list(doc.iter("style")):
        parent = style.getparent()
        if parent is not None:
            parent.remove(style)
    for el in list(doc.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.lower()
        if tag in ("link", "iframe", "embed", "object", "svg", "canvas", "button"):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
            continue
        for attr in list(el.attrib):
            if attr not in _EMBEDDED_ATTRS and attr != "href" and attr != "src":
                del el.attrib[attr]
    with open(os.path.join(folder, SOURCE_FILE), "w", encoding="utf-8") as fh:
        fh.write(etree.tostring(doc, encoding="unicode", method="html"))


def _date_from_saved(article_dir: str, result: ExtractResult) -> str:
    """Дата публикации из сохранённого source.html (если экстрактор её не нашёл)."""
    try:
        from .extractor import extract_published_date
        raw = ""
        path = os.path.join(article_dir, SOURCE_FILE)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                raw = fh.read()
        return extract_published_date(raw or result.raw_html, result.text)
    except Exception:  # noqa: BLE001 — дата не критична для сохранения статьи
        return ""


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

    # извлечённая разметка отдельным файлом — её и объединяем позже
    with open(os.path.join(article_dir, "content.html"), "w", encoding="utf-8") as fh:
        fh.write(result.text_html or "")

    # исходная страница: по ней объединение строит разметку с <b>/<i>/<a>
    if not result.error:
        try:
            _save_source(article_dir, result)
        except OSError as exc:  # noqa: BLE001 — не роняем сохранение статьи
            log.warning("не удалось сохранить исходный HTML: %s", exc)

    # картинки могли скачаться позже — дополняем source.html

    html_doc = (
        "<!DOCTYPE html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
        f"<title>{escape(title)}</title>\n{PAGE_STYLE}</head>\n<body>\n<main>\n"
        f"<h1>{escape(title)}</h1>\n"
        f"<p><em>Источник: <a href=\"{escape(result.url)}\">{escape(result.url)}</a></em></p>\n"
        f"{_strip_text_colors_html(result.text_html or '')}\n</main>\n</body>\n</html>\n"
    )
    with open(os.path.join(article_dir, "text.html"), "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    images = download_images(result.images[: config.MAX_IMAGES_PER_ARTICLE],
                             os.path.join(article_dir, "images"))
    if images and not result.error:
        try:
            _save_source(article_dir, result)
        except OSError as exc:  # noqa: BLE001
            log.warning("не удалось обновить исходный HTML: %s", exc)

    meta = {
        "url": result.url,
        "site": _site_name(result.url),
        "section": section or UNSORTED,
        "source_title": result.title,
        "title": title,
        "text_length": len(result.text),
        "needs_manual_fix": result.needs_manual_fix,
        "error": result.error,
        "images": images,
        "published_at": result.published_at or _date_from_saved(article_dir, result),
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
    sections = all_sections() + [UNSORTED]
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
        ".merged{margin-top:30px;padding:12px 16px;background:#fff;border-radius:10px;"
        "box-shadow:0 1px 3px rgba(20,30,50,.06)}\n"
        ".merged a{margin-right:18px}\n"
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
        merged = f"{MERGED_FILE}/{_safe_name(section)}"
        has_merged = os.path.isfile(os.path.join(out_dir, merged + ".html"))
        docx_name = f"{MERGED_FILE}/{_safe_name(section)}.docx"
        doc_name = f"{MERGED_FILE}/{_safe_name(section)}.doc"
        has_docx = os.path.isfile(os.path.join(out_dir, docx_name))
        has_doc = os.path.isfile(os.path.join(out_dir, doc_name))
        if has_merged or has_docx or has_doc:
            links = ""
            if has_merged:
                links += (f"<a href=\"{escape(merged)}.html\">HTML</a>"
                          f"<a href=\"{escape(merged)}.txt\">TXT</a>")
            if has_docx:
                links += f"<a href=\"{escape(docx_name)}\">Word (.docx)</a>"
            if has_doc:
                links += f"<a href=\"{escape(doc_name)}\">Word 97-2003 (.doc)</a>"
            parts.append(
                "<div class=\"merged\">Объединённый документ раздела: "
                + links + "</div>\n")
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
