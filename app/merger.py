"""Объединение статей раздела в единый документ с сохранением разметки.

Источник — папки статей `output/<дата>/<Раздел>/NN_сайт/`:
  * `content.html` — разметка, извлечённая экстрактором (главный источник);
  * `source.html` — исходная страница: из неё берётся разметка с жирным,
    курсивом и ссылками и картинки статьи (trafilatura их вырезает);
  * заголовок и метаданные — `meta.json`.

Результат кладётся в папку дня:
  `merged/<Раздел>.txt`   — текст по порядку, без разметки;
  `merged/<Раздел>.html`  — с полужирным, курсивом, подзаголовками, ссылками
                            и картинками;
  `merged/images/`        — копии картинок статей, чтобы HTML был
                            самодостаточным.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
from html import escape
from urllib.parse import urlparse

import trafilatura
from lxml import etree, html as lhtml

from .saver import ALLOWED_TAGS, MERGED_FILE, UNSORTED, _safe_name
from .sections import all_sections

log = logging.getLogger(__name__)

SOURCE_FILE = "source.html"

DROP_WITH_CONTENT = {"script", "style", "noscript", "iframe", "form", "button",
                     "svg", "canvas", "video", "audio", "nav", "footer", "header"}
VOID_TAGS = {"br", "hr", "img"}

# Классы, которые на сайтах обычно обозначают служебные блоки внутри статьи
JUNK_CLASS_RE = re.compile(
    r"(^|[\s_-])(ad|ads|advert|banner|promo|share|social|subscribe|related|"
    r"recommend|comments?|tags|breadcrumbs?|cookie|newsletter|widget)([\s_-]|$)", re.I)

def article_order(folder: str) -> int:
    """Числовой префикс папки статьи: 01_ria.ru -> 1."""
    m = re.match(r"(\d+)", os.path.basename(folder))
    return int(m.group(1)) if m else 10**6


def _read_meta(folder: str) -> dict:
    """Безопасно читает meta.json (файла может не быть или он битый)."""
    try:
        with open(os.path.join(folder, "meta.json"), encoding="utf-8") as fh:
            data = json.load(fh)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _meta(folder: str) -> dict:
    return _read_meta(folder)


_STYLE_COLOR_RE = re.compile(r"(?<![\w-])color\s*:\s*[^;\"'>]+;?", re.I)


def _strip_colors(markup: str, source: str = "") -> str:
    """Убирает цвет шрифта из разметки статьи — текст должен быть чёрным.

    Стили бывают и внутри разметки, и в `<style>` исходной страницы:
    проверяем оба источника, чтобы не оставить цветной текст.
    """
    if "color" not in markup and "color" not in source:
        return markup
    # объявления внутри <style> (CSS сайта) выбрасываем целиком,
    # в инлайн-стилях убираем только цвет — остальное оформление не мешает
    markup = re.sub(r"<style\b[^>]*>.*?</style>", "", markup,
                    flags=re.I | re.S)
    return _STYLE_COLOR_RE.sub("", markup)


def _saved_source(folder: str, meta: dict) -> str:
    """Исходный HTML страницы, сохранённый при скачивании (для повторного разбора)."""
    name = meta.get("source_file") or SOURCE_FILE
    try:
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _raw_markup(folder: str) -> str:
    """Разметка статьи: content.html, иначе тело text.html."""
    path = os.path.join(folder, "content.html")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        pass
    path = os.path.join(folder, "text.html")
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except OSError:
        return ""
    try:
        doc = lhtml.fromstring(raw)
        body = doc.find("body")
        return etree.tostring(body, encoding="unicode", method="html") if body is not None else raw
    except (etree.ParserError, ValueError):
        return raw


def _resolve_image(src: str, folder: str) -> str | None:
    """Переводит src картинки в путь относительно папки дня (или отбрасывает)."""
    if not src:
        return None
    if src.startswith("data:"):
        return None
    if re.match(r"^https?://", src, re.I):
        return src  # внешняя картинка — оставляем ссылку
    local = os.path.normpath(os.path.join(folder, src.split("?")[0]))
    if os.path.isfile(local):
        return local.replace("\\", "/")
    return None


def _local_image(el, folder: str) -> str | None:
    """Абсолютный путь к локальной картинке статьи (внешние не переносим)."""
    src = (el.get("src") or el.get("data-src") or "").strip()
    if not src or src.startswith("data:") or re.match(r"^https?://", src, re.I):
        return None
    # src уже переписан в путь относительно папки дня: Аналитика/01_сайт/images/x.jpg
    parts = src.replace("\\", "/").split("/")
    if "images" in parts:
        name = "/".join(parts[parts.index("images"):])
        candidate = os.path.normpath(os.path.join(folder, *name.split("/")))
        if os.path.isfile(candidate):
            return candidate
    local = os.path.normpath(os.path.join(folder, src.split("?")[0]))
    return local if os.path.isfile(local) else None


def _clean_markup(raw: str, folder: str, out_dir: str) -> str:
    """Чистит извлечённую разметку: оставляет только безопасные теги и атрибуты."""
    if not raw.strip():
        return ""
    try:
        doc = lhtml.fromstring(f"<div>{raw}</div>")
    except (etree.ParserError, ValueError):
        return f"<p>{escape(raw)}</p>"
    root = doc.find("body")
    if root is None:
        root = doc
    # своя обёртка <div>: после удаления div-обёрток корень не исчезает
    wrapper = lhtml.Element("div")
    for child in list(root):
        wrapper.append(child)
    if root.text and root.text.strip():
        p = lhtml.Element("p")
        p.text = root.text
        wrapper.insert(0, p)
    root = wrapper

    def remove(el, drop_tail: bool = False) -> None:
        """Удаляет узел. drop_tail — заодно хвост, который был внутри этого блока."""
        parent = el.getparent()
        if parent is None:
            return
        if drop_tail:
            el.tail = None
        parent.remove(el)

    for el in list(root.iter()):
        if not isinstance(el.tag, str) or el is root:
            continue
        tag = el.tag.lower()
        base_classes = (el.get("class") or "") + " " + (el.get("id") or "")
        if base_classes.strip() and JUNK_CLASS_RE.search(base_classes):
            # содержимое служебного блока (реклама, «поделиться») выбрасываем целиком
            remove(el, drop_tail=True)
            continue
        if tag in DROP_WITH_CONTENT:
            remove(el, drop_tail=True)
            continue
        if tag == "div":
            # обёртка без стилей — только разметочный шум
            if not base_classes.strip():
                el.drop_tag()
                continue
        if tag not in ALLOWED_TAGS:
            el.drop_tag()  # span/font и прочее — только содержимое
            continue

        # оставляем минимум атрибутов
        if tag == "a":
            href = (el.get("href") or "").strip()
            el.attrib.clear()
            if href and not re.match(r"^(https?:|mailto:)", href, re.I):
                # относительная ссылка — внутренняя навигация сайта
                el.drop_tag()
                continue
            if href:
                el.set("href", href)
                el.set("target", "_blank")
                el.set("rel", "noopener")
        elif tag == "img":
            src = _resolve_image(el.get("src") or el.get("data-src") or "", folder)
            alt = el.get("alt") or ""
            el.attrib.clear()
            if src:
                el.set("src", src if src.startswith("http")
                       else os.path.relpath(src, out_dir).replace("\\", "/"))
                el.set("alt", alt)
            else:
                remove(el)
                continue
        else:
            el.attrib.clear()

    parts = []
    for child in root:
        if isinstance(child.tag, str):
            if child.tag.lower() == "p" and child.text:
                child.text = _fix_glued_run(child.text)
            parts.append(etree.tostring(child, encoding="unicode", method="html"))
        elif child.tail and child.tail.strip():
            parts.append(f"<p>{escape(child.tail.strip())}</p>")
    cleaned = "".join(parts)
    cleaned = _wrap_loose_text(cleaned)
    cleaned = re.sub(r"<p>\s*</p>", "", cleaned)
    return cleaned.strip()


def _paragraph_html(element) -> str:
    """Абзац из XML-узла trafilatura: сохраняет <hi>/<b>, <ref>/<a>, <lb/>."""
    for br in list(element.iter("lb")) + list(element.iter("br")):
        br.tag = "br"
        br.text = None

    # <hi rend="bold"> → <b>, <hi rend="italic"> → <i>
    for hi in list(element.iter("hi")):
        rend = (hi.get("rend") or "").lower()
        tag = "b" if "bold" in rend else "i" if "ital" in rend else None
        if tag:
            hi.tag = tag
        else:
            hi.drop_tag()

    # <ref target="url"> → <a href="url">
    for ref in list(element.iter("ref")):
        target = ref.get("target") or ""
        ref.tag = "a"
        ref.attrib.clear()
        if re.match(r"^https?:", target, re.I):
            ref.set("href", target)
            ref.set("target", "_blank")
            ref.set("rel", "noopener")

    # текст-«сирота» в списках и абзацах оборачиваем, чтобы ничего не потерять
    for tag_name in ("p", "li", "blockquote"):
        for block in list(element.iter(tag_name)):
            for child in list(block):
                if isinstance(child.tag, str):
                    continue

    return etree.tostring(element, encoding="unicode", method="html")


def _xml_markup(raw_html: str, folder: str | None = None) -> str:
    """Разметка из нативного XML-экстрактора trafilatura (с <hi>, <ref>).

    Возвращает HTML-строку (список <p>/<h*>/<ul> с <b>, <i>, <a>), либо пусто.
    """
    try:
        xml = trafilatura.extract(
            raw_html, output_format="xml", include_comments=False,
            include_tables=False, favor_recall=True,
            include_formatting=True, include_links=True,
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("trafilatura xml: %s", exc)
        return ""
    if not xml:
        return ""

    try:
        tree = etree.fromstring(xml.encode("utf-8"))
    except (etree.XMLSyntaxError, ValueError):
        return ""
    main = tree.find("main")
    if main is None:
        main = tree

    _flatten_xml(main)

    parts: list[str] = []
    for node in main:
        tag = node.tag.lower() if isinstance(node.tag, str) else ""
        if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"):
            parts.append(_block_html(node))
            # «хвост» абзаца в XML — его продолжение, а не отдельный элемент
            if node.tail and node.tail.strip():
                tail_html = _join_inline(escape(node.tail.strip()))
                parts[-1] = parts[-1].replace("</p>", f" {tail_html}</p>", 1)
        elif tag == "head":
            continue
        elif tag == "list":
            items = []
            for item in node.iter("item"):
                inner = _rich_inner(item)
                if inner:
                    items.append(f"<li>{inner}</li>")
            if items:
                parts.append("<ul>" + "".join(items) + "</ul>")
        elif tag in INLINE_XML:
            continue  # уже приклеены к соседнему абзацу
        else:
            inner = _rich_inner(node)
            if inner:
                parts.append(f"<{tag}>{inner}</{tag}>" if tag in ALLOWED_TAGS
                             else f"<p>{inner}</p>")
    return "\n".join(p for p in parts if p) + _figures_from_source(raw_html, folder)


def _figures_from_source(raw_html: str, folder: str | None) -> str:
    """Картинки статьи из исходной страницы: trafilatura их вырезает.

    В `source.html` остаются только `<img>`, для которых в папке статьи есть
    скачанный файл (`saver._keep_content_images`), — то есть содержательные
    картинки, а не рекламные баннеры.
    """
    if not folder or "<img" not in raw_html:
        return ""
    try:
        doc = lhtml.fromstring(raw_html)
    except (etree.ParserError, ValueError):
        return ""
    out: list[str] = []
    seen: set[str] = set()
    for img in doc.iter("img"):
        if not _local_image(img, folder):
            continue
        src = (img.get("src") or img.get("data-src") or "").strip()
        if not src or src in seen:
            continue
        seen.add(src)
        alt = (img.get("alt") or "").strip()
        attrs = f'src="{escape(src, quote=True)}"'
        if alt:
            attrs += f' alt="{escape(alt, quote=True)}"'
        out.append(f"<p><img {attrs}></p>")
    return ("\n" + "\n".join(out)) if out else ""


INLINE_XML = {"ref", "hi", "b", "strong", "i", "em", "u", "a", "lb", "br"}
BLOCK_XML = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}


def _flatten_xml(main) -> None:
    """Убирает «сиротские» узлы trafilatura: `<ref>`/`<hi>` прямо в `<main>`.

    trafilatura иногда выдаёт `<p>"В </p><ref …>Молдавии</ref>происходит…`
    — инлайновый тег и текст оказываются между абзацами. В итоговом HTML
    они теряются, поэтому переносим текст внутрь соседних абзацев:

    * после предыдущего абзаца — дописываем в его конец;
    * если предыдущего нет — создаём новый абзац.
    """
    for node in [n for n in list(main)
                 if isinstance(n.tag, str) and n.tag.lower() in INLINE_XML]:
        parent = node.getparent()
        if parent is None:
            continue

        def target_block(el):
            prev = el.getprevious()
            if prev is not None and isinstance(prev.tag, str) \
                    and prev.tag.lower() in BLOCK_XML:
                return prev
            return None

        target = target_block(node)
        if target is None:
            p = etree.Element("p")
            node.addprevious(p)
            target = p

        # текст узла и его хвост дописываем в конец абзаца
        piece = (node.text or "") + (node.tail or "")
        if piece.strip():
            if len(target):
                last = target[-1]
                last.tail = (last.tail or "") + piece
            else:
                target.text = (target.text or "") + piece
        node.tail = None
        for child in list(node):
            target.append(child)
        parent.remove(node)


def _unwrap(el) -> None:
    """Убирает тег, оставляя текст и детей (аналог html.drop_tag для XML)."""
    parent = el.getparent()
    if parent is None:
        return
    index = parent.index(el)
    if el.text:
        if index:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + el.text
        else:
            parent.text = (parent.text or "") + el.text
    for child in list(el):
        parent.insert(index, child)
        index += 1
    tail = el.tail
    parent.remove(el)
    if tail:
        if index:
            prev = parent[index - 1]
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail


def _normalize_inline(node) -> None:
    """<hi rend=bold/italic> → <b>/<i>, <ref target=url> → <a>, <lb/> → <br>."""
    for br in list(node.iter("lb")) + list(node.iter("br")):
        br.tag = "br"
        br.text = None
    for hi in list(node.iter("hi")):
        rend = (hi.get("rend") or "").lower()
        bold = "bold" in rend or "#b" in rend
        italic = "ital" in rend or "#i" in rend or rend == "em"
        tag = "b" if bold else "i" if italic else None
        if tag:
            hi.tag = tag
            hi.attrib.clear()
        else:
            _unwrap(hi)
    for ref in list(node.iter("ref")):
        target = ref.get("target") or ""
        ref.tag = "a"
        ref.attrib.clear()
        if re.match(r"^https?:", target, re.I):
            ref.set("href", target)
            ref.set("target", "_blank")
            ref.set("rel", "noopener")
        else:
            # внутренняя ссылка сайта — оставляем только текст, но пробел
            # на её месте сохраняем, иначе слова слипаются
            _unwrap(ref)
            if ref.tail and not ref.tail.startswith((" ", ",", ".", ";", ":", "!", "?")):
                ref.tail = " " + ref.tail
    # текст слипся с абзацем на месте удалённых ссылок:
    # «официального<ref>Кишинева</ref>» → «официального Кишинева»
    if len(node) and node.text and not node.text.endswith((" ", "\n", "\t")):
        first = node[0]
        if (isinstance(first.tag, str) and first.text and first.text.strip()
                and not re.match(r"^[,.;:!?…»”)]", first.text)):
            node.text = node.text + " "


def _block_html(node) -> str:
    """Абзац/заголовок с сохранением полужирного, курсива и ссылок."""
    node = copy.deepcopy(node)
    _normalize_inline(node)
    for el in node.iter():
        if not isinstance(el.tag, str):
            continue
        if el.text:
            el.text = re.sub(r"\s+", " ", el.text)
        if el.tail:
            el.tail = re.sub(r"\s+", " ", el.tail)
    # хвост самого абзаца — часть абзаца, а не документа
    if node.tail:
        if len(node):
            node[-1].tail = (node[-1].tail or "") + node.tail
        else:
            node.text = (node.text or "") + node.tail
        node.tail = None

    # «слово<ref>…</ref>слово»: пробел перед инлайновым тегом и после него
    inline_re = re.compile(r"^(a|b|i|strong|em|u|span)$")

    def fix_spacing(el) -> None:
        children = [c for c in el if isinstance(c.tag, str)]
        for i, child in enumerate(children):
            if not inline_re.match(child.tag.lower()):
                continue
            prev_text = children[i - 1].tail if i else el.text
            # текст из соседней ссылки мог «прилипнуть» к началу этого тега
            if prev_text and prev_text.strip() and not prev_text.endswith(" "):
                if i:
                    children[i - 1].tail = prev_text + " "
                else:
                    el.text = prev_text + " "
            if prev_text and prev_text.strip() and child.text and child.text.strip():
                child.text = " " + child.text.lstrip()
            # …или к концу предыдущего тега: «<a>…</a>просто» → «…</a> просто»
            if (child.tail and child.tail.strip()
                    and not child.tail.startswith((" ", ",", ".", ";", ":", "!", "?", "…"))
                    and not re.match(r"^[а-яё]?[А-ЯЁ]", child.tail)):
                child.tail = " " + child.tail
            if (child.tail and child.tail.strip()
                    and not re.match(r"^[,.;:!?…»”)]", child.tail)):
                child.tail = " " + child.tail.lstrip()

    for el in node.iter():
        if isinstance(el.tag, str):
            fix_spacing(el)
    return _join_inline(etree.tostring(node, encoding="unicode", method="html"))


def _rich_inner(node) -> str:
    """Внутренняя разметка узла (список, таблица) после нормализации тегов."""
    node = copy.deepcopy(node)
    _normalize_inline(node)
    inner = "".join(etree.tostring(c, encoding="unicode", method="html") for c in node)
    inner = re.sub(r"\s+", " ", inner).strip()
    inner = _join_inline(inner)
    return inner.replace("<b></b>", "").replace("<i></i>", "").replace("<a></a>", "")


BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "a", "td", "th",
              "blockquote", "span", "b", "strong", "i", "em", "u", "div",
              "ul", "ol", "figure", "figcaption", "table", "tbody", "tr"}


def _fix_glued_runs(root):
    """Убирает склейки слов по словарю, не трогая разметку.

    В абзаце собираем текст без тегов, ищем слипшиеся слова и вставляем
    пробел в исходной разметке ровно в том месте, где он нужен.
    """
    if _morph() is None:
        return root
    for p in root.iter("p"):
        text = p.text_content()
        fixed = _fix_glued_run(text)
        if fixed == text:
            continue
        # вставляем пробел сразу после символа, за которым он появился
        shift = 0
        for before, after in zip(text, fixed):
            if before != after:
                break
            shift += after == " "
        else:
            continue
        added = fixed.count(" ") - text.count(" ")
        if added:
            _insert_spaces_into(p, shift, added)
    return root


def _insert_spaces_into(el, position: int, count: int) -> None:
    """Вставляет `count` пробелов в плоский текст элемента после `position`."""
    seen = 0
    nodes = [el] + [node for node in el.iter() if node is not el]
    for node in nodes:
        for attr in ("text", "tail"):
            value = getattr(node, attr)
            if not value:
                continue
            if seen + len(value) >= position:
                offset = position - seen
                setattr(node, attr, value[:offset] + " " * count + value[offset:])
                return
            seen += len(value)


def _wrap_loose_text(markup: str) -> str:
    """Оборачивает текст, который после удаления обёрток оказался вне блоков."""
    try:
        doc = lhtml.fromstring(f"<html><body><div>{markup}</div></body></html>")
    except (etree.ParserError, ValueError):
        return markup
    root = doc.find("body")
    if root is None:
        return markup

    containers = {"body", "div", "article", "section", "main"}
    block_tags = BLOCK_TAGS - {"span", "b", "strong", "i", "em", "u", "a"}
    runs: list[str] = []

    def adopt_text(el) -> None:
        """Текст/хвост прямо в контейнере (не в абзаце) → отдельный <p>."""
        if el.text and el.text.strip() and el.tag.lower() not in BLOCK_TAGS:
            p = lhtml.Element("p")
            p.text = el.text
            el.text = None
            el.insert(0, p)
        parent = el.getparent()
        if (el.tail and el.tail.strip() and parent is not None
                and el.tag.lower() in block_tags and parent.tag.lower() in containers):
            p = lhtml.Element("p")
            p.text = el.tail.strip()
            el.tail = None
            el.addnext(p)

    for el in list(root.iter()):
        if isinstance(el.tag, str):
            adopt_text(el)
            if el.text:
                el.text = _fix_glued(el.text)
            if el.tail:
                el.tail = _fix_glued(el.tail)

    # текст, который идёт сразу за инлайн-тегом без пробела
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        children = [c for c in el if isinstance(c.tag, str)]
        for child in children:
            if not re.match(r"^(a|b|strong|i|em|u|span)$", child.tag.lower()):
                continue
            if (child.tail and child.tail.strip()
                    and not child.tail.startswith((" ", "\n", "\t"))
                    and not re.match(r"^[,.;:!?…»”)]", child.tail)):
                child.tail = " " + child.tail
            # текст внутри инлайн-тега слипся с предыдущим словом:
            # «официального<а>Кишинева</а>» → «официального <а>Кишинева</а>»
            if (child.text and el.text and el.text.strip()
                    and not el.text.endswith((" ", "\n", "\t"))
                    and not re.match(r"^[,.;:!?…»”)]", child.text)):
                el.text = el.text + " "

    # склейки, которые не видны по заглавной букве, ищем по словарю
    root = _fix_glued_runs(root)

    return "".join(etree.tostring(c, encoding="unicode", method="html") for c in root)


_GLUED_RE = re.compile(r"([\u0430-\u044f\u0451])([\u0410-\u042f\u0401])")


def _fix_glued(text: str) -> str:
    """Пробел между слипшимися словами: «Молдавиипроисходит» → «Молдавии происходит».

    trafilatura теряет пробел вокруг инлайн-тегов (например, ссылки на
    тег страны). Заглавная буква, идущая сразу после строчной, начинает
    новое слово — ставим перед ней пробел. Аббревиатуры вроде «ЕАБР»
    не страдают: там заглавная идёт после заглавной или пробела.
    """
    return _GLUED_RE.sub(lambda m: m.group(1) + " " + m.group(2), text)


_GLUED_RUN_RE = re.compile(
    r"(?<=[\u0430-\u044f\u0451])(?=[\u0430-\u044f\u0451]{2,})")


def _fix_glued_run(text: str) -> str:
    """Резервный случай: два строчных слова слиплись («Кишиневапросто»).

    Срабатывает только на «хвосте» абзаца, где все слова уже проверены
    по словарю русских словоформ (pymorphy3). Возвращает текст с пробелами
    или исходный текст, если разбить его на слова не удалось.
    """
    morph = _morph()
    if morph is None:
        return text
    words = re.findall(r"[^ \n\t]+", text)
    out: list[str] = []
    for word in words:
        core = re.sub(r"^\W+|\W+$", "", word)
        if not re.match(r"[\u0430-\u044f\u0451\u0410-\u042f\u0401]{6,}", core):
            out.append(word)
            continue
        # форму слова тоже проверяем, чтобы не трогать уже верный текст:
        # «Кишинева» словарь знает, а «Кишиневапросто» — нет
        if morph.word_is_known(core):
            out.append(word)
            continue
        split = _split_known(core, morph)
        if not split:
            # склейка с приставкой: «официальногоКишиневапросто»;
            # голова должна встречаться как слово в словаре («наб» — нет)
            for cut in range(3, len(core) - 3):
                head, tail = core[:cut], core[cut:]
                if not _word_in_dictionary(head, morph) or len(head) < 4:
                    continue
                inner = _split_known(tail, morph)
                if inner:
                    split = f"{head} {inner}"
                    break
        out.append(word.replace(core, split, 1) if split else word)
    return " ".join(out)


_MORPH = None


def _morph():
    global _MORPH
    if _MORPH is None:
        try:
            import pymorphy3
            _MORPH = pymorphy3.MorphAnalyzer()
        except Exception as exc:  # noqa: BLE001
            log.debug("pymorphy3 недоступен: %s", exc)
            _MORPH = False
    return _MORPH or None


def _word_in_dictionary(word: str, morph) -> bool:
    """Есть ли слово в словаре как самостоятельное (без парадигм)."""
    lexeme = morph.word_is_known(word)
    if lexeme:
        return True
    return any(p.is_known and p.normal_form == word.lower()
               for p in morph.parse(word)[:1])


def _split_known(word: str, morph) -> str:
    """Разбивает слипшееся слово на две известные словарные формы."""
    for cut in range(3, len(word) - 2):
        left, right = word[:cut], word[cut:]
        if morph.word_is_known(left) and morph.word_is_known(right):
            return f"{left} {right}"
    return ""


_JOIN_INLINE_RE = re.compile(r"(</(?:a|b|strong|i|em|u|span)>)(?=\S)")


def _join_inline(markup: str) -> str:
    """Пробел после закрывающего инлайнового тега перед следующим словом."""
    return _JOIN_INLINE_RE.sub(r"\1 ", markup)

def _plain_text(markup: str) -> str:
    """Текст из разметки с сохранением абзацев (без дублей вложенных блоков)."""
    # собираем текст с сервера: lxml не всегда создаст <body>
    try:
        doc = lhtml.fromstring(f"<html><body><div>{markup}</div></body></html>")
    except (etree.ParserError, ValueError):
        return re.sub(r"<[^>]+>", "", markup).strip()
    root = doc.find("body")
    if root is None:
        root = doc
    for br in root.iter("br"):
        br.tail = "\n" + (br.tail or "")

    blocks: list[str] = []

    def walk(el) -> None:
        tag = el.tag.lower() if isinstance(el.tag, str) else ""
        if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote"):
            text = " ".join(el.text_content().split())
            if text:
                blocks.append(text)
            return
        if el.text and el.text.strip():
            text = " ".join(el.text.split())
            if text:
                blocks.append(text)
        for child in el:
            if isinstance(child.tag, str):
                walk(child)
            if child.tail and child.tail.strip():
                text = " ".join(child.tail.split())
                if text:
                    blocks.append(text)

    walk(doc)
    return "\n\n".join(blocks)


def _copy_images(markup: str, folder: str, images_dir: str) -> str:
    """Копирует локальные картинки статьи в merged/images/ и переписывает src.

    Так объединённый HTML самодостаточен: папки статей можно удалить,
    а документ с картинками останется. Внешние картинки (http) не трогаем.
    """
    if "<img" not in markup:
        return markup
    try:
        doc = lhtml.fromstring(f"<div>{markup}</div>")
    except (etree.ParserError, ValueError):
        return markup
    os.makedirs(images_dir, exist_ok=True)
    for img in doc.iter("img"):
        local = _local_image(img, folder)
        if not local:
            continue
        name = f"{os.path.basename(folder)}__{os.path.basename(local)}"
        target = os.path.join(images_dir, name)
        try:
            if not os.path.exists(target) or \
                    os.path.getsize(target) != os.path.getsize(local):
                shutil.copyfile(local, target)
        except OSError as exc:
            log.debug("картинка не скопирована: %s (%s)", local, exc)
            continue
        img.set("src", f"images/{name}")
    return "".join(etree.tostring(c, encoding="unicode", method="html") for c in doc)


def _article_markup(folder: str, out_dir: str) -> str:
    """Очищенная разметка статьи (без картинок со страницы, но с <b>/<i>/<a>).

    Общая для HTML-объединения и сборки Word-документа.
    """
    meta = _meta(folder)
    markup = _strip_colors(_clean_markup(_raw_markup(folder), folder, out_dir),
                           _saved_source(folder, meta))
    # если в разметке нет форматирования или картинок — берём XML trafilatura
    # по исходному HTML статьи (source.html рядом с content.html)
    if not re.search(r"<(b|strong|i|em)\b", markup) or "<img" not in markup:
        source_html = _saved_source(folder, meta)
        if source_html:
            rich = _xml_markup(source_html, folder)
            if rich:
                # исходная страница — самый полный источник: и разметка,
                # и картинки; content.html берём, если разбор не дал текста
                cleaned = _strip_colors(_clean_markup(rich, folder, out_dir))
                if cleaned:
                    markup = cleaned
    return markup


def _article_html(folder: str, out_dir: str, number: int,
                  images_dir: str | None = None) -> tuple[str, str]:
    """HTML-фрагмент и текст одной статьи."""
    meta = _meta(folder)
    title = meta.get("title") or meta.get("source_title") or os.path.basename(folder)
    url = meta.get("url") or ""
    site = meta.get("site") or ""
    markup = _article_markup(folder, out_dir)
    if images_dir:
        markup = _copy_images(markup, folder, images_dir)
    plain = _plain_text(markup)

    rel = os.path.relpath(folder, out_dir).replace("\\", "/")
    heading = escape(title)
    link = (f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(url)}</a>'
            if url else "")
    source = " · ".join(x for x in (escape(site), link) if x)

    html = (
        f'<article id="article-{number}">\n'
        f'<h2>{number}. {heading}</h2>\n'
        f'<p class="source">{source} · <a href="{escape(rel)}/text.html">'
        f'папка статьи</a></p>\n'
        f'{markup}\n'
        f'</article>\n'
    )
    text = f"{number}. {title}\n{url}\n\n{plain}\n"
    return html, text


def _section_articles(out_dir: str, section: str) -> list[str]:
    section_dir = os.path.join(out_dir, section)
    if not os.path.isdir(section_dir):
        return []
    folders = []
    for name in os.listdir(section_dir):
        path = os.path.join(section_dir, name)
        if os.path.isdir(path) and re.match(r"\d+_", name):
            folders.append(path)
    return sorted(folders, key=article_order)


HTML_HEAD = (
    "<!DOCTYPE html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
    "<title>{title}</title>\n"
    "<style>\n"
    "body{font:16px/1.65 -apple-system,'Segoe UI',Roboto,Arial,sans-serif;"
    "margin:0;background:#f6f7f9;color:#000}\n"
    "main{max-width:820px;margin:0 auto;padding:28px 20px 60px;background:#fff}\n"
    "h1{font-size:26px;margin:0 0 6px}\n"
    ".summary{color:#6b7486;margin-bottom:26px}\n"
    "article{border-top:3px solid #e2e6ec;padding-top:22px;margin-top:34px}\n"
    "article h2{font-size:22px;margin:0 0 6px;line-height:1.3}\n"
    "article h3{font-size:18px;margin:22px 0 8px}\n"
    ".source{color:#8a93a6;font-size:13px;margin:0 0 16px}\n"
    "img{max-width:100%;height:auto;border-radius:8px;margin:12px 0}\n"
    "a{color:#2563eb;text-decoration:none}\n"
    "a:hover{text-decoration:underline}\n"
    "blockquote{border-left:4px solid #dbe1ea;margin:14px 0;padding:2px 16px;color:#4a5263}\n"
    "figure{margin:14px 0}\nfigcaption{color:#8a93a6;font-size:13px}\n"
    "</style>\n</head>\n<body>\n<main>\n"
)


def merge_section(out_dir: str, section: str) -> dict | None:
    """Собирает объединённые txt и html раздела. Возвращает пути или None."""
    folders = _section_articles(out_dir, section)
    if not folders:
        return None

    merged_dir = os.path.join(out_dir, MERGED_FILE)
    os.makedirs(merged_dir, exist_ok=True)
    images_dir = os.path.join(merged_dir, "images")

    base_name = _safe_name(section)
    title = f"{section} — объединённый документ"
    html_parts = [HTML_HEAD.replace("{title}", escape(title)),
                  f"<h1>{escape(title)}</h1>\n",
                  f"<p class=\"summary\">Статей: {len(folders)} · "
                  f"дата: {escape(os.path.basename(out_dir))}</p>\n"]
    text_parts = [f"{section}\n{'=' * len(section)}\n\n"]

    for number, folder in enumerate(folders, 1):
        html, text = _article_html(folder, out_dir, number, images_dir)
        html_parts.append(html)
        text_parts.append(text)

    html_parts.append("</main>\n</body>\n</html>\n")

    html_path = os.path.join(merged_dir, f"{base_name}.html")
    txt_path = os.path.join(merged_dir, f"{base_name}.txt")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write("".join(html_parts))
    with open(txt_path, "w", encoding="utf-8") as fh:
        fh.write("\n\n".join(text_parts))

    log.info("объединено: %s (%d статей)", section, len(folders))
    return {"section": section, "html": html_path, "txt": txt_path,
            "count": len(folders)}


def merge_all(out_dir: str, sections: list[str] | None = None) -> list[dict]:
    """Объединяет все разделы (или указанные). Возвращает список результатов."""
    targets = list(sections) if sections else all_sections() + [UNSORTED]
    results = []
    for section in targets:
        res = merge_section(out_dir, section)
        if res:
            results.append(res)
    return results


def section_for_url(out_dir: str, url: str) -> str | None:
    """Находит раздел статьи по её адресу (нужно для кнопки в окне)."""
    for section in all_sections() + [UNSORTED]:
        section_dir = os.path.join(out_dir, section)
        if not os.path.isdir(section_dir):
            continue
        for name in os.listdir(section_dir):
            folder = os.path.join(section_dir, name)
            if os.path.isdir(folder) and _meta(folder).get("url") == url:
                return section
    return None


def host_label(url: str) -> str:
    return urlparse(url).netloc
