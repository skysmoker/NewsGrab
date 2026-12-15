"""Извлечение текста и картинок из статей на произвольных сайтах.

Основной экстрактор — trafilatura, fallback — readability-lxml.
"""
from __future__ import annotations

import io
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

import requests
import trafilatura
from lxml import html as lhtml
from PIL import Image

from .config import (
    MIN_GOOD_TEXT,
    MIN_IMAGE_HEIGHT,
    MIN_IMAGE_WIDTH,
    REQUEST_TIMEOUT,
    USER_AGENT,
)

log = logging.getLogger(__name__)


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Cache-Control": "no-cache",
}

# Подстроки — вероятная реклама, счётчики, служебная графика
JUNK_PATTERNS = (
    "logo", "banner", "advert", "/ads", "ad/", "sponsor", "sprite", "icon",
    "avatar", "emoji", "pixel", "counter", "1x1", "blank.gif", "loader",
    "placeholder", "tracking", "doubleclick", "googletag",
    "rec=1", "idsite=", "metrika", "gtag", "/pixel", "advert_",
)

# Хосты с типовыми картинками-заглушками сайта (700x450.png и т.п. — общие для всех страниц)
GENERIC_IMAGE_HOSTS = ("/ftproot/press/", "/contentflex/images/", "/assets/webpack/images/")

# Маркеры «социальной карточки сайта» — og:image, одинаковая для всех страниц.
# Только точные имена файлов, не подстроки вроде "og" или "share".
OG_JUNK_MARKERS = (
    "lenta_og.", "site-og", "sitename", "default-og", "default_og", "/og_image.",
    "/og-image.", "og-default", "opengraph-default", "interfax_icon", "favicon",
    "lenta_ru.png", "habr_ru.png", "habr_og",
)

# Признаки «соц-карточки сайта»: /og/<путь сайта>/img.png — одинаковая для всех страниц
_OG_CARD_RE = re.compile(r"/og/[a-z0-9.\-]+/[a-z0-9_\-]+\.(?:png|jpe?g|webp)", re.I)


@dataclass
class ImageCandidate:
    url: str
    width: int = 0
    height: int = 0
    alt: str = ""
    source: str = "article"  # article | og | search
    score: float = 0.0


@dataclass
class ExtractResult:
    url: str
    title: str = ""
    text: str = ""
    text_html: str = ""
    raw_html: str = ""       # исходная страница (для повторного разбора разметки)
    images: list[ImageCandidate] = field(default_factory=list)
    error: str = ""          # пусто => успех
    needs_manual_fix: bool = False
    published_at: str = ""   # дата публикации (ISO «ГГГГ-ММ-ДД»), если найдена


def fetch_html(url: str) -> str:
    """Скачивает страницу. Ретраи при 403/429, затем fallback trafilatura.fetch_url."""
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            if resp.status_code in (403, 429) and attempt < 2:
                log.info("%s вернул %s — пауза и повтор", url, resp.status_code)
                time.sleep(2 + attempt * 2)
                last_exc = requests.HTTPError(f"HTTP {resp.status_code}")
                continue
            resp.raise_for_status()
            return _decode_response(resp)
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    log.info("requests не смог (%s), пробуем trafilatura для %s", last_exc, url)
    try:
        html = trafilatura.fetch_url(url)
    except Exception as exc:  # noqa: BLE001
        log.warning("trafilatura.fetch_url упал: %s", exc)
        html = None
    if not html:
        raise last_exc or RuntimeError("не удалось скачать страницу")
    return html


_CHARSET_RE = re.compile(rb'charset=["\']?\s*([a-zA-Z0-9_\-]+)', re.I)
_KNOWN = {"utf-8", "utf8", "windows-1251", "cp1251", "koi8-r", "koi8-u",
          "iso-8859-1", "iso-8859-5", "cp1252", "windows-1252"}


def _decode_response(resp: requests.Response) -> str:
    """Корректно декодирует HTML: заголовок → <meta charset> → эвристика requests."""
    # 1) Из HTTP-заголовка, если там явно указана кодировка
    http_charset = None
    ct = resp.headers.get("Content-Type", "")
    m = re.search(r"charset=([a-zA-Z0-9_\-]+)", ct, re.I)
    if m:
        http_charset = m.group(1).lower()

    raw = resp.content
    # 2) Из <meta charset="..."> в первых 4 КБ
    meta_charset = None
    mm = _CHARSET_RE.search(raw[:4096])
    if mm:
        meta_charset = mm.group(1).decode("ascii", "ignore").lower()

    candidates = [http_charset, meta_charset]
    for cs in candidates:
        if not cs:
            continue
        if cs in ("utf-8", "utf8"):
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
        try:
            return raw.decode(cs)
        except (UnicodeDecodeError, LookupError):
            continue

    # 3) Эвристика: utf-8, затем windows-1251 (частый случай для сайтов СНГ)
    for cs in ("utf-8", "windows-1251"):
        try:
            text = raw.decode(cs)
            if cs == "utf-8" or text.count("\ufffd") < 5:
                return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _looks_like_og_junk(url: str) -> bool:
    """og:image часто указывает на общую соц-карточку сайта, а не на иллюстрацию."""
    low = url.lower()
    if any(marker in low for marker in OG_JUNK_MARKERS):
        return True
    if _OG_CARD_RE.search(low):
        return True
    # Логотип/иконка сайта в og:image — тоже не иллюстрация
    return _looks_like_junk(low, "")


def _looks_like_junk(src: str, alt: str) -> bool:
    haystack = (src + " " + alt).lower()
    if any(p in haystack for p in JUNK_PATTERNS):
        return True
    return any(p in src.lower() for p in GENERIC_IMAGE_HOSTS)


def _parse_size(el, src: str) -> tuple[int, int]:
    """Пытается определить размеры картинки: атрибуты, data-атрибуты, URL."""
    def to_int(v):
        try:
            return int(re.sub(r"\D", "", v or ""))
        except (TypeError, ValueError):
            return 0

    w = to_int(el.get("width"))
    h = to_int(el.get("height"))
    if w and h:
        return w, h
    for attr in ("data-width", "w"):
        v = el.get(attr)
        if v and not w:
            w = to_int(v)
    for attr in ("data-height", "h"):
        v = el.get(attr)
        if v and not h:
            h = to_int(v)
    m = re.search(r"(\d{2,4})x(\d{2,4})", src)
    if m and not (w and h):
        w, h = w or int(m.group(1)), h or int(m.group(2))
    return w, h


def _score_image(src: str, alt: str, w: int, h: int, position: int) -> float:
    """Чем выше score, тем вероятнее это содержательная иллюстрация."""
    score = 0.0
    if w >= MIN_IMAGE_WIDTH and h >= MIN_IMAGE_HEIGHT:
        score += 2.0
        score += min((w * h) / 2_000_000, 1.5)  # бонус за разрешение
    elif w or h:
        score -= 2.0
    if position == 0:
        score += 0.5  # первая картинка статьи — часто главная
    if not _looks_like_junk(src, alt):
        score += 0.5
    if any(ext in src.lower() for ext in (".jpg", ".jpeg", ".png", ".webp")):
        score += 0.5
    if ".svg" in src.lower() or ".gif" in src.lower():
        score -= 1.5
    return score


def _collect_article_images(doc, base_url: str) -> list[ImageCandidate]:
    """Все <img> + srcset, с фильтрацией мусора и сортировкой по score."""
    found: dict[str, ImageCandidate] = {}
    for pos, el in enumerate(doc.iter("img")):
        src = el.get("src") or el.get("data-src") or ""
        if not src or src.startswith("data:"):
            # srcset: берём самый крупный вариант
            srcset = el.get("srcset") or el.get("data-srcset") or ""
            best, best_w = "", 0
            for part in srcset.split(","):
                bits = part.strip().split()
                if bits:
                    w = int(re.sub(r"\D", "", bits[-1]) or 0)
                    if w >= best_w:
                        best, best_w = bits[0], w
            src = best or ""
        if not src:
            continue
        url = urljoin(base_url, src.strip())
        alt = el.get("alt") or ""
        w, h = _parse_size(el, url)
        if _looks_like_junk(url, alt):
            continue
        cand = ImageCandidate(url=url, width=w, height=h, alt=alt,
                              source="article",
                              score=_score_image(url, alt, w, h, pos))
        found[url] = cand
    return sorted(found.values(), key=lambda c: -c.score)


def _dedupe(cands: list[ImageCandidate]) -> list[ImageCandidate]:
    """Убирает дубли по URL (og и <img> часто ссылаются на одну картинку)."""
    seen: dict[str, ImageCandidate] = {}
    for c in cands:
        key = c.url.split("?")[0].lower()
        if key in seen:
            # оставляем вариант с более высоким score и заполняем размеры
            existing = seen[key]
            if c.score > existing.score:
                c.width = c.width or existing.width
                c.height = c.height or existing.height
                seen[key] = c
            else:
                existing.width = existing.width or c.width
                existing.height = existing.height or c.height
        else:
            seen[key] = c
    return list(seen.values())


def _fill_sizes(cands: list[ImageCandidate], limit: int = 5) -> None:
    """Докачивает размеры картинок без известных width/height (Range-запрос первых байт)."""
    for c in cands:
        if c.width and c.height:
            continue
        limit -= 1
        if limit < 0:
            break
        try:
            resp = requests.get(c.url, headers={**HEADERS, "Range": "bytes=0-65535"},
                                timeout=6, stream=True)
            if not resp.ok or "image" not in resp.headers.get("Content-Type", "image/"):
                continue
            with Image.open(io.BytesIO(resp.content)) as img:
                c.width, c.height = img.size
        except (requests.RequestException, OSError, ValueError):
            continue


_MONTHS_RU = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6,
    "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
}


def _parse_date_text(text: str) -> str:
    """Дата из строки («17 декабря 2026», «15.12.2026», «2026-12-15T…») -> ISO."""
    if not text:
        return ""
    text = " ".join(str(text).split())
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b", text)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    m = re.search(r"(\d{1,2})\s+([а-яё]+)[а-яё]*\s+(\d{4})", text, re.I)
    if m:
        word = m.group(2).lower()
        month = (_MONTHS_RU.get(word[:7]) or _MONTHS_RU.get(word[:6])
                 or _MONTHS_RU.get(word[:3]))
        if word.startswith("март"):
            month = 3
        elif word.startswith("ма"):
            month = 5
        if month and 1 <= int(m.group(1)) <= 31:
            return f"{int(m.group(3)):04d}-{month:02d}-{int(m.group(1)):02d}"
    return ""


def _visible_page_date(doc) -> str:
    """Дата из видимого текста страницы: среди первых 200 узлов-абзацев ищем
    строку с полной датой («15 декабря 2026», «15.12.2026»)."""
    checked = 0
    for el in doc.iter():
        if not isinstance(el.tag, str) or el.tag.lower() not in (
                "p", "div", "span", "time", "h1", "h2", "h3", "td", "li"):
            continue
        if len(el) > 12:
            continue
        node_text = " ".join(el.text_content().split())
        if not (6 <= len(node_text) <= 80) or not re.search(r"\d{4}", node_text):
            continue
        checked += 1
        if checked > 200:
            break
        value = _parse_date_text(node_text)
        if value:
            return value
    return ""


def extract_published_date(raw_html: str, text: str = "") -> str:
    """Дата публикации страницы (ISO-строка «ГГГГ-ММ-ДД» или '').

    Порядок: <meta> с датой -> JSON-LD -> <time> -> видимый текст страницы ->
    trafilatura -> начало текста статьи.
    """
    if not raw_html:
        return ""
    try:
        doc = lhtml.fromstring(raw_html)
    except Exception:  # noqa: BLE001
        doc = None
    if doc is not None:
        for el in doc.iter("meta"):
            key = (el.get("property") or el.get("name") or el.get("itemprop") or "").lower()
            if not re.search(r"date|time|publish", key) or "modified" in key or "update" in key:
                continue
            value = _parse_date_text(el.get("content") or "")
            if value:
                return value
        for script in doc.xpath("//script[@type='application/ld+json']/text()"):
            m = re.search(r'"(?:datePublished|dateCreated)"\s*:\s*"([^"]+)"', script)
            if m:
                value = _parse_date_text(m.group(1))
                if value:
                    return value
        for el in doc.iter("time"):
            value = _parse_date_text(el.get("datetime") or "")
            if value:
                return value
        for el in doc.iter("time"):
            value = _parse_date_text(" ".join(el.text_content().split()))
            if value:
                return value
        value = _visible_page_date(doc)
        if value:
            return value
    try:
        import trafilatura
        meta = trafilatura.extract_metadata(raw_html)
        value = _parse_date_text(getattr(meta, "date", "") or "")
        if value:
            return value
    except Exception:  # noqa: BLE001
        pass
    for line in (text or "").splitlines()[:6]:
        value = _parse_date_text(line)
        if value:
            return value
    return ""


def _meta_content(doc, prop: str) -> str:
    for el in doc.iter("meta"):
        p = el.get("property") or el.get("name") or ""
        if p.lower() == prop:
            return (el.get("content") or "").strip()
    return ""


def extract_article(url: str) -> ExtractResult:
    """Главная функция: скачивает статью и возвращает текст + картинки."""
    result = ExtractResult(url=url)
    try:
        raw_html = fetch_html(url)
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (403, 401):
            result.error = ("Сайт блокирует автоматические запросы (403). "
                            "Откройте статью в браузере и сохраните вручную.")
        elif status == 404:
            result.error = "Страница не найдена (404)"
        elif status and status >= 500:
            result.error = f"Сайт временно недоступен (ошибка {status})"
        else:
            result.error = f"Сайт недоступен: {exc.__class__.__name__}"
        return result

    doc = lhtml.fromstring(raw_html)
    result.raw_html = raw_html

    # --- Заголовок источника ---
    result.title = (
        _meta_content(doc, "og:title")
        or (doc.find(".//title").text if doc.find(".//title") is not None and doc.find(".//title").text else "")
        or ""
    ).strip()

    # --- Текст: trafilatura, fallback readability ---
    downloaded = trafilatura.extract(raw_html, include_comments=False,
                                     include_tables=False, favor_recall=True)
    if not downloaded:
        log.info("trafilatura пуст для %s — пробуем readability", url)
        try:
            from readability import Document as ReadabilityDoc
            rb_doc = ReadabilityDoc(raw_html)
            rb_html = rb_doc.summary(html_partial=True)
            texts = lhtml.fromstring(rb_html).text_content()
            downloaded = re.sub(r"\n{3,}", "\n\n", texts).strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("readability тоже не справился: %s", exc)
    result.text = (downloaded or "").strip()

    # --- HTML-версия с абзацами и подзаголовками ---
    html_text = trafilatura.extract(
        raw_html, output_format="html", include_comments=False,
        include_tables=False, favor_recall=True,
        include_formatting=True, include_links=True,
    )
    result.text_html = (html_text or "").strip()
    if not result.text_html and result.text:
        # простая разметка абзацами, если trafilatura не отдал HTML
        paras = [p.strip() for p in result.text.split("\n") if p.strip()]
        result.text_html = "\n".join(f"<p>{_escape(p)}</p>" for p in paras)

    if len(result.text) < MIN_GOOD_TEXT:
        result.needs_manual_fix = True

    # --- Картинки ---
    og = _meta_content(doc, "og:image")
    if og:
        og_url = urljoin(url, og)
        if _looks_like_og_junk(og_url):
            log.info("og:image похож на соц-карточку сайта, пропускаю: %s", og_url)
        else:
            result.images.append(ImageCandidate(url=og_url, source="og", score=9.0))
    result.images.extend(_collect_article_images(doc, url))
    result.images = _dedupe(result.images)
    result.images.sort(key=lambda c: -c.score)
    _fill_sizes(result.images)

    # --- дата публикации (для .doc/.docx и meta.json) ---
    result.published_at = extract_published_date(raw_html, result.text)

    return result
