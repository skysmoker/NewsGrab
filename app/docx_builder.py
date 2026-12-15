"""Сборка одного Word-документа (.docx) со всеми статьями.

Формат каждой новости:
  * заголовок новости;
  * ссылка на новость (кликабельная гиперссылка);
  * дата публикации;
  * текст новости с разметкой (полужирный, курсив, подчёркивание,
    подзаголовки, списки, цитаты, таблицы, ссылки), НО без изображений;
  * разрыв страницы — следующая новость начинается с новой страницы.

Источник — папки статей `output/<дата>/<Раздел>/NN_сайт/` (content.html,
source.html, meta.json), очищенные теми же правилами, что и «Объединить
разделы» (merger._article_markup).
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime

from lxml import etree, html as lhtml

from . import merger
from .extractor import extract_published_date
from .saver import MERGED_FILE, UNSORTED, _safe_name
from .sections import all_sections

log = logging.getLogger(__name__)

NO_DATE = "Дата публикации не указана"
DOCX_NAME = "Документ"


# ---------- дата публикации ----------
def _visible_date(raw_html: str) -> str:
    """Дата из видимого текста страницы: узлы с датой («15 декабря 2026»,
    «15.12.2026»), встречающиеся среди первых 200 абзацев/строчных узлов."""
    try:
        doc = lhtml.fromstring(raw_html)
    except (etree.ParserError, ValueError):
        return ""
    from .extractor import _visible_page_date
    return _visible_page_date(doc)


def extract_date(raw_html: str, text: str = "") -> str:
    """Дата публикации из сохранённой страницы. Возвращает ISO-дату или ''."""
    raw_html = raw_html or ""
    if not raw_html:
        return ""
    value = extract_published_date(raw_html, text)
    if not value:
        return ""
    # метаданные сайта бывают «зашиты» на год-другой в прошлое —
    # сверяем с видимой датой страницы и текстом статьи
    visible = _visible_date(raw_html)
    if visible and value[:4] < "2026" and visible[:4] >= "2026":
        return visible
    return value


def format_date(value: str) -> str:
    """ISO-дату «2026-12-15» показывает как «15.12.2026»."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", (value or "").strip())
    if m:
        return f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
    return (value or "").strip() or NO_DATE


def article_date(folder: str) -> str:
    """Дата публикации статьи: из meta.json, иначе — из сохранённой страницы."""
    meta = merger._meta(folder)
    stored = meta.get("published_at") or ""
    if stored:
        return stored
    raw = merger._saved_source(folder, meta)
    if raw:
        return extract_date(raw)
    return ""


def _with_date(folder: str) -> dict:
    """meta.json статьи с датой: досчитывает её при нехватке и сохраняет,
    чтобы не искать заново."""
    meta = merger._meta(folder)
    if meta.get("published_at"):
        return meta
    raw = merger._saved_source(folder, meta)
    text = ""
    if not raw:
        try:
            with open(os.path.join(folder, "text.txt"), encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            text = ""
    found = extract_date(raw, text)
    if found:
        meta["published_at"] = found
        try:
            with open(os.path.join(folder, "meta.json"), "w", encoding="utf-8") as fh:
                json.dump(meta, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass
    return meta


# ---------- разбор очищенной разметки ----------
class _Block:
    """Блок документа: kind = h1..h6 | p | quote | bullet | number | hr |

    inline — список фрагментов (text, bold, italic, underline, sup, sub, href).
    """

    __slots__ = ("kind", "inline", "level")

    def __init__(self, kind: str, inline: list[dict] | None = None, level: int = 0):
        self.kind = kind
        self.inline = inline or []
        self.level = level


_INLINE_TAGS = {"b", "strong", "i", "em", "u", "a", "sup", "sub", "span", "br",
                "code", "s", "strike", "del"}
_RUN_KEYS = ("bold", "italic", "underline", "strike", "sup", "sub", "href")


def _push_run(out: list[dict], run: dict) -> None:
    prev = out[-1] if out else None
    if prev and all(prev.get(k) == run.get(k) for k in _RUN_KEYS):
        prev["text"] += run["text"]
    else:
        out.append(run)


def _inline_runs(node, style: dict, out: list[dict]) -> None:
    """Собирает фрагменты текста узла с накопленными стилями (без картинок)."""
    tag = node.tag.lower() if isinstance(node.tag, str) else ""
    if tag in ("img", "script", "style", "noscript"):
        return
    local = dict(style)
    if tag in ("b", "strong"):
        local["bold"] = True
    elif tag in ("i", "em"):
        local["italic"] = True
    elif tag == "u":
        local["underline"] = True
    elif tag in ("s", "strike", "del"):
        local["strike"] = True
    elif tag == "sup":
        local["sup"] = True
    elif tag == "sub":
        local["sub"] = True
    elif tag == "a":
        href = (node.get("href") or "").strip()
        if href:
            local["href"] = href

    def add_text(text: str | None) -> None:
        if not text:
            return
        text = re.sub(r"\s+", " ", text)
        if not text:
            return
        run = {"text": text}
        for key in _RUN_KEYS:
            if local.get(key):
                run[key] = local[key]
        _push_run(out, run)

    if tag == "br":
        # перенос строки; текст после <br> добавит родитель (tail),
        # поэтому здесь его не трогаем
        _push_run(out, {"text": "\n"})
        return
    if tag not in _INLINE_TAGS:
        # блочный элемент внутри абзаца: берём только текст
        add_text(node.text)
        for child in node:
            if isinstance(child.tag, str):
                _inline_runs(child, local, out)
            add_text(getattr(child, "tail", None))
        return
    add_text(node.text)
    for child in node:
        if isinstance(child.tag, str):
            _inline_runs(child, local, out)
        # хвост после <br> добавляется здесь как обычный текст с пробелом —
        # внутри _inline_runs его не трогаем (иначе дублировался)
        add_text(getattr(child, "tail", None))


def _paragraph_runs(el) -> list[dict]:
    runs: list[dict] = []
    _inline_runs(el, {}, runs)
    merged_runs: list[dict] = []
    for run in runs:
        text = run.get("text", "")
        if not text:
            continue
        if "\n" not in text:
            text = re.sub(r" +", " ", text)
            if not text.strip():
                continue
        run = dict(run)
        run["text"] = text
        _push_run(merged_runs, run)
    # trim пробелов у краёв абзаца (переносы строк не трогаем)
    def _ltrim(runs_):
        if runs_:
            runs_[0]["text"] = runs_[0]["text"].lstrip(" ")

    def _rtrim(runs_):
        if runs_:
            runs_[-1]["text"] = runs_[-1]["text"].rstrip(" ")
    _ltrim(merged_runs)
    _rtrim(merged_runs)
    return [r for r in merged_runs if r.get("text")]


def _blocks_from_markup(markup: str) -> list[_Block]:
    """Очищенный HTML статьи -> блоки (абзацы, заголовки, списки, цитаты, HR)."""
    if not markup or not markup.strip():
        return []
    try:
        wrapper = lhtml.fragment_fromstring(markup, create_parent="div")
    except (etree.ParserError, ValueError):
        return [_Block("p", [{"text": " ".join(markup.split())}])]
    blocks: list[_Block] = []

    def add_paragraph(el, kind: str = "p") -> None:
        runs = _paragraph_runs(el)
        if runs and any(r.get("text", "").strip() for r in runs):
            blocks.append(_Block(kind, runs))

    def walk(el) -> None:
        for child in el:
            if not isinstance(child.tag, str):
                continue
            tag = child.tag.lower()
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                # подзаголовок статьи на уровень ниже заголовка новости
                level = max(1, min(3, int(tag[1]) - 1)) + 1
                add_paragraph(child, f"h{level}")
                level = level
            elif tag == "p":
                add_paragraph(child, "p")
            elif tag == "blockquote":
                paras = list(child.iter("p"))
                if paras:
                    for p in paras:
                        runs = _paragraph_runs(p)
                        if runs:
                            blocks.append(_Block("quote", runs))
                else:
                    add_paragraph(child, "quote")
            elif tag in ("ul", "ol"):
                kind = "bullet" if tag == "ul" else "number"
                for li in child.findall("li"):
                    runs = _paragraph_runs(li)
                    if runs:
                        blocks.append(_Block(kind, runs))
                    for sub in li.findall("p"):
                        sub_runs = _paragraph_runs(sub)
                        if sub_runs:
                            blocks.append(_Block(kind, sub_runs, 1))
            elif tag == "table":
                for row in child.iter("tr"):
                    cells = []
                    for cell in row:
                        if isinstance(cell.tag, str) and cell.tag.lower() in ("td", "th"):
                            cells.append(" ".join(cell.text_content().split()))
                    if any(cells):
                        blocks.append(_Block("table_row", [{"text": " | ".join(cells)}]))
            elif tag == "hr":
                blocks.append(_Block("hr"))
            elif tag == "figure":
                # картинки не включаем; подпись figure оставляем курсивом
                for cap in child.iter("figcaption"):
                    add_paragraph(cap, "figcaption")
            elif tag == "figcaption":
                pass  # уже взяли из figure выше
            elif tag == "pre":
                text = child.text_content().rstrip()
                if text.strip():
                    blocks.append(_Block("p", [{"text": text}]))
            elif tag in ("div", "section", "article", "main", "header", "footer", "aside"):
                walk(child)
            elif tag in _INLINE_TAGS:
                runs = _paragraph_runs(child)
                if runs:
                    blocks.append(_Block("p", runs))
            else:
                walk(child)
            if (tag not in _INLINE_TAGS and tag not in ("br", "hr")
                    and child.tail and child.tail.strip()):
                blocks.append(_Block("p", [{"text": " ".join(child.tail.split())}]))

    walk(wrapper)
    return blocks


# ---------- запись .docx ----------
def _set_style(doc, name: str):
    try:
        return doc.styles[name]
    except KeyError:
        return None


def _rgb(r: int, g: int, b: int):
    from docx.shared import RGBColor
    return RGBColor(r, g, b)


def _pt(size: float):
    from docx.shared import Pt
    return Pt(size)


def _setup_styles(doc) -> None:
    """Оформление документа: Times New Roman, заголовки, чёрный текст."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    normal = _set_style(doc, "Normal")
    if normal is not None:
        normal.font.name = "Times New Roman"
        normal.font.size = Pt(12)
        rpr = normal.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), "Times New Roman")
        pf = normal.paragraph_format
        pf.space_after = Pt(6)
        pf.space_before = Pt(0)
        pf.line_spacing = 1.15

    for level, size in {1: 16, 2: 14, 3: 12.5}.items():
        style = _set_style(doc, f"Heading {level}")
        if style is None:
            continue
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = _rgb(0, 0, 0)
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.append(rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), "Times New Roman")
        light = rpr.find(qn("w:color"))
        if light is not None:
            light.set(qn("w:val"), "000000")
        style.paragraph_format.space_before = Pt(10)
        style.paragraph_format.space_after = Pt(4)
        style.paragraph_format.keep_with_next = True

    quote = _set_style(doc, "Quote")
    if quote is not None:
        quote.font.italic = True
        quote.font.color.rgb = _rgb(0, 0, 0)
    for name in ("List Bullet", "List Number", "List Bullet 2", "List Number 2"):
        style = _set_style(doc, name)
        if style is not None:
            style.font.color.rgb = _rgb(0, 0, 0)


def _ensure_hyperlink_style(doc) -> None:
    """Создаёт стиль «Hyperlink», если его нет в шаблоне python-docx."""
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import RGBColor

    try:
        style = doc.styles["Hyperlink"]
    except KeyError:
        style = doc.styles.add_style("Hyperlink", WD_STYLE_TYPE.CHARACTER)
    style.font.color.rgb = RGBColor(0x05, 0x63, 0xC1)
    style.font.underline = True
    rpr = style.element.get_or_add_rPr()
    if rpr.find(qn("w:u")) is None:
        u = OxmlElement("w:u")
        u.set(qn("w:val"), "single")
        rpr.append(u)


def _add_hyperlink(paragraph, url: str, text: str):
    """Добавляет настоящую гиперссылку (w:hyperlink) в абзац."""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    part = paragraph.part
    try:
        r_id = part.relate_to(url, RT.HYPERLINK, is_external=True)
    except Exception:  # noqa: BLE001 — некорректный адрес
        r_id = ""
    if not r_id:
        run = paragraph.add_run(text)
        run.underline = True
        return run
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    hyperlink.set(qn("w:history"), "1")
    run = paragraph.add_run(text)
    rpr = run._r.get_or_add_rPr()
    rstyle = OxmlElement("w:rStyle")
    rstyle.set(qn("w:val"), "Hyperlink")
    rpr.insert(0, rstyle)
    run.underline = True
    hyperlink.append(run._r)
    paragraph._p.append(hyperlink)
    return run


def _add_runs(paragraph, runs: list[dict]) -> None:
    """Добавляет фрагменты текста с разметкой (жирный, курсив, ссылки, br)."""
    for item in runs:
        text = item.get("text", "")
        if not text:
            continue
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i:
                paragraph.add_run().add_break()
            if not part:
                continue
            if item.get("href"):
                run = _add_hyperlink(paragraph, item["href"], part)
            else:
                run = paragraph.add_run(part)
            if item.get("bold"):
                run.bold = True
            if item.get("italic"):
                run.italic = True
            if item.get("underline"):
                run.underline = True
            if item.get("strike"):
                run.font.strike = True
            if item.get("sup"):
                run.font.superscript = True
            if item.get("sub"):
                run.font.subscript = True
            try:
                run.font.color.rgb = _rgb(0, 0, 0)
            except Exception:  # noqa: BLE001
                pass


def _add_bottom_border(paragraph) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "999999")
    pbdr.append(bottom)
    ppr.append(pbdr)


def _write_blocks(doc, blocks: list[_Block], placeholder: str = "") -> None:
    """Пишет блоки статьи в документ (без картинок)."""
    if not blocks:
        if placeholder:
            doc.add_paragraph(placeholder)
        return
    for block in blocks:
        kind = block.kind
        if kind.startswith("h") and kind[1:].isdigit():
            level = max(1, min(3, int(kind[1:])))
            para = doc.add_paragraph(style=_set_style(doc, f"Heading {level}"))
            _add_runs(para, block.inline)
        elif kind == "quote":
            para = doc.add_paragraph(style=_set_style(doc, "Quote"))
            _add_runs(para, block.inline)
        elif kind in ("bullet", "number"):
            base = "List Bullet" if kind == "bullet" else "List Number"
            name = base if not block.level else f"{base} 2"
            para = doc.add_paragraph(style=_set_style(doc, name))
            _add_runs(para, block.inline)
        elif kind == "hr":
            _add_bottom_border(doc.add_paragraph())
        elif kind == "figcaption":
            para = doc.add_paragraph()
            run = para.add_run(" ".join(r.get("text", "") for r in block.inline))
            run.italic = True
            run.font.size = _pt(10)
            run.font.color.rgb = _rgb(0, 0, 0)
        elif kind == "table_row":
            _add_runs(doc.add_paragraph(), block.inline)
        else:
            _add_runs(doc.add_paragraph(), block.inline)


_DASH_RE = re.compile(r"^\s*[-–—•·*]\s+")


def _strip_duplicate_title(blocks: list[_Block], title: str) -> list[_Block]:
    """Убирает первый абзац, если он повторяет заголовок новости."""
    if not blocks or not title:
        return blocks
    norm = lambda s: re.sub(r"\s+", " ", (s or "").replace("ё", "е")).strip().lower()
    head = blocks[0]
    if head.kind.startswith("h"):
        text = "".join(r.get("text", "") for r in head.inline)
        if norm(text) == norm(title):
            return blocks[1:]
    return blocks


def _article_blocks(folder: str) -> list[_Block]:
    """Блоки статьи без картинок: очищенная разметка, как у HTML-объединения."""
    out_dir = os.path.dirname(os.path.dirname(folder))
    markup = merger._article_markup(folder, out_dir)
    blocks = _blocks_from_markup(markup)
    if not blocks:
        plain = merger._plain_text(markup)
        for line in plain.splitlines():
            line = line.strip()
            if line and not _DASH_RE.match(line):
                blocks.append(_Block("p", [{"text": line}]))
    meta = merger._meta(folder)
    title = meta.get("title") or meta.get("source_title") or ""
    return _strip_duplicate_title(blocks, title)


def _add_article(doc, folder: str, number: int, page_break: bool = False) -> str:
    """Добавляет одну новость. page_break — начать с новой страницы.

    Возвращает дату публикации (ISO) или ''.
    """
    meta = _with_date(folder)
    title = meta.get("title") or meta.get("source_title") or os.path.basename(folder)
    url = (meta.get("url") or "").strip()
    date = meta.get("published_at") or ""

    # заголовок новости
    heading = doc.add_paragraph(style=_set_style(doc, "Heading 1"))
    heading.paragraph_format.page_break_before = bool(page_break)
    heading.paragraph_format.keep_with_next = True
    run = heading.add_run(f"{number}. {title}")
    run.font.color.rgb = _rgb(0, 0, 0)

    # ссылка на новость
    link_para = doc.add_paragraph()
    link_para.paragraph_format.space_after = _pt(2)
    link_para.paragraph_format.keep_with_next = True
    label = link_para.add_run("Ссылка: ")
    label.bold = True
    label.font.color.rgb = _rgb(0, 0, 0)
    if url:
        _add_hyperlink(link_para, url, url)
    else:
        link_para.add_run("не указана")

    # дата публикации
    date_para = doc.add_paragraph()
    date_para.paragraph_format.space_after = _pt(10)
    date_para.paragraph_format.keep_with_next = True
    d_label = date_para.add_run("Дата публикации: ")
    d_label.bold = True
    d_label.font.color.rgb = _rgb(0, 0, 0)
    d_value = date_para.add_run(format_date(date))
    d_value.font.color.rgb = _rgb(0, 0, 0)

    # текст новости с разметкой, без изображений
    blocks = _article_blocks(folder)
    placeholder = "" if meta.get("error") else "Текст статьи не извлечён."
    _write_blocks(doc, blocks, placeholder)
    return date


def sections_with_articles(out_dir: str) -> list[tuple[str, list[str]]]:
    """Разделы дня с их статьями (папки в порядке номеров)."""
    result: list[tuple[str, list[str]]] = []
    for section in all_sections() + [UNSORTED]:
        folders = merger._section_articles(out_dir, section)
        if folders:
            result.append((section, folders))
    return result


def _collect_or_none(out_dir: str, sections: list[str] | None):
    if sections:
        out = []
        for section in sections:
            folders = merger._section_articles(out_dir, section)
            if folders:
                out.append((section, folders))
        return out
    return sections_with_articles(out_dir)


def _core_meta(doc, title: str) -> None:
    """Заполняет свойства документа и убирает шаблонные значения python-docx."""
    now = datetime.now()
    cp = doc.core_properties
    cp.title = title
    cp.author = "NewsGrab"
    cp.last_modified_by = "NewsGrab"
    cp.comments = ""
    cp.subject = ""
    cp.keywords = ""
    cp.category = ""
    cp.revision = 1
    cp.created = now
    cp.modified = now
    cp.last_printed = now


def _doc_title(groups: list[tuple[str, list[str]]], out_dir: str) -> str:
    day = os.path.basename(os.path.normpath(out_dir))
    if len(groups) == 1:
        return f"{groups[0][0]} — NewsGrab"
    return f"Новости за {day} — NewsGrab"


def _add_section_heading(doc, section: str, page_break: bool) -> None:
    heading = doc.add_paragraph(style=_set_style(doc, "Heading 1"))
    heading.paragraph_format.page_break_before = bool(page_break)
    heading.paragraph_format.keep_with_next = True
    run = heading.add_run(section)
    run.font.color.rgb = _rgb(0, 0, 0)


def _save_doc(doc, target: str) -> str:
    """Сохраняет документ; если файл открыт в Word — пишет рядом «_новый»."""
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    try:
        doc.save(target)
        return target
    except PermissionError:
        root, ext = os.path.splitext(target)
        alt = f"{root}_новый{ext}"
        doc.save(alt)
        return alt


def build_docx(out_dir: str, sections: list[str] | None = None,
               path: str | None = None, title: str | None = None,
               target_dir: str | None = None) -> dict | None:
    """Создаёт один .docx со всеми статьями.

    Один раздел: первая новость сразу на первой странице, каждая следующая —
    с новой страницы. Несколько разделов: раздел начинается с новой страницы
    (первая новость раздела — сразу за его заголовком), каждая следующая
    новость — с новой страницы. Возвращает сводку или None, если статей нет.
    """
    from docx import Document

    groups = _collect_or_none(out_dir, sections)
    if not groups:
        return None

    total = sum(len(folders) for _, folders in groups)
    if title is None:
        title = _doc_title(groups, out_dir)
    multi = len(groups) > 1
    default_dir = os.path.join(out_dir, MERGED_FILE)
    doc = Document()
    _setup_styles(doc)
    _ensure_hyperlink_style(doc)
    _core_meta(doc, title)

    number = 0
    missing_dates = 0
    for group_index, (section, folders) in enumerate(groups):
        if multi:
            _add_section_heading(doc, section, page_break=group_index > 0)
        for folder_index, folder in enumerate(folders):
            number += 1
            page_break = folder_index > 0
            date = _add_article(doc, folder, number, page_break=page_break)
            if not date:
                missing_dates += 1

    if path is None:
        target = os.path.join(target_dir if target_dir is not None else default_dir, f"{DOCX_NAME}.docx")
    else:
        target = path
    saved = _save_doc(doc, target)
    log.info("docx собран: %s (%d статей)", saved, total)
    return {"section": "Все разделы", "docx": saved, "count": total,
            "sections": [name for name, _ in groups],
            "missing_dates": missing_dates}


def build_for_sections(out_dir: str, sections: list[str] | None = None) -> list[dict]:
    """Собирает .docx по каждому разделу: merged/<Раздел>.docx."""
    results: list[dict] = []
    groups = _collect_or_none(out_dir, sections)
    if not groups:
        return results
    merged_dir = os.path.join(out_dir, MERGED_FILE)
    for section, folders in groups:
        res = build_docx(out_dir, [section],
                         path=os.path.join(merged_dir, f"{_safe_name(section)}.docx"))
        if res:
            results.append(res)
    return results


# ---------- .doc (RTF-документ Word 97-2003) ----------
def _rtf_escape(text: str) -> str:
    """Экранирует текст для RTF: кириллица — \\uN?, спецсимволы — \\\\ \\{ \\}."""
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == "{":
            out.append("\\{")
        elif ch == "}":
            out.append("\\}")
        elif ch == "\n":
            out.append("\\line ")
        elif ch == "\t":
            out.append("\\tab ")
        elif code < 128:
            out.append(ch)
        else:
            # -32768..32767 для \\uN (UTF-16 code unit)
            if code > 0xFFFF:
                # суррогатная пара
                code -= 0x10000
                hi = 0xD800 + (code >> 10)
                lo = 0xDC00 + (code & 0x3FF)
                out.append(f"\\u{hi - 65536}?\\u{lo - 65536}?")
            else:
                out.append(f"\\u{code - 65536 if code > 32767 else code}?")
    return "".join(out)


def _rtf_runs(runs: list[dict]) -> str:
    parts: list[str] = []
    for item in runs:
        text = item.get("text", "")
        if not text:
            continue
        chunks = text.split("\n")
        for i, chunk in enumerate(chunks):
            if i:
                parts.append("\\line ")
            if not chunk:
                continue
            code = _rtf_escape(chunk)
            if item.get("href"):
                code = ("{\\field{\\*\\fldinst HYPERLINK \"" +
                        _rtf_escape(item["href"]) + "\"}{\\fldrslt{\\ul\\cf2 " + code + "}}}")
            if item.get("bold"):
                code = "{\\b " + code + "}"
            if item.get("italic"):
                code = "{\\i " + code + "}"
            if item.get("underline") and not item.get("href"):
                code = "{\\ul " + code + "}"
            if item.get("strike"):
                code = "{\\strike " + code + "}"
            if item.get("sup"):
                code = "{\\super " + code + "}"
            if item.get("sub"):
                code = "{\\sub " + code + "}"
            parts.append(code)
    return "".join(parts)


_RTF_HEADER = (
    "{\\rtf1\\ansi\\ansicpg1251\\deff0\\deflang1049"
    "{\\fonttbl{\\f0\\froman\\fcharset204 Times New Roman;}}"
    "{\\colortbl;\\red0\\green0\\blue0;\\red5\\green99\\blue193;}"
    "\\paperw11906\\paperh16838\\margl1134\\margr1134\\margt1134\\margb1134"
)


def _rtf_block(block: _Block, page_break: bool) -> str:
    """Блок -> RTF-абзац (\\par). page_break — начать с новой страницы."""
    kind = block.kind
    prefix = "\\page " if page_break else ""
    if kind.startswith("h") and kind[1:].isdigit():
        level = max(1, min(3, int(kind[1:])))
        size = {1: 32, 2: 28, 3: 25}.get(level, 24)  # в полупунктах
        text = _rtf_runs(block.inline)
        return (f"{prefix}\\pard\\sa120\\sb200\\keepn\\outlinelevel{level - 1}\\fs{size}\\b "
                f"{text}\\b0\\fs24\\par\n")
    if kind == "quote":
        text = _rtf_runs(block.inline)
        return f"{prefix}\\pard\\li720\\ri360\\i {text}\\i0\\par\n"
    if kind == "bullet":
        text = _rtf_runs(block.inline)
        indent = 720 if not block.level else 1080
        return f"{prefix}\\pard\\li{indent}\\fi-360\\sa60 \\bullet\\tab {text}\\par\n"
    if kind == "number":
        text = _rtf_runs(block.inline)
        return f"{prefix}\\pard\\li720\\fi-360\\sa60 {text}\\par\n"
    if kind == "hr":
        return f"{prefix}\\pard\\brdrb\\brdrs\\brdrw10\\brsp20 \\par\n"
    if kind == "figcaption":
        text = _rtf_runs(block.inline)
        return f"{prefix}\\pard\\i\\fs20 {text}\\i0\\fs24\\par\n"
    text = _rtf_runs(block.inline)
    return f"{prefix}\\pard\\sa120\\fs24\\cf1 {text}\\par\n"


def build_doc(out_dir: str, sections: list[str] | None = None,
              path: str | None = None, title: str | None = None,
              target_dir: str | None = None) -> dict | None:
    """Создаёт .doc-файл (RTF, совместимый Word 97-2003): те же статьи и
    разметка, что у .docx, без изображений. Возвращает сводку или None."""
    groups = _collect_or_none(out_dir, sections)
    if not groups:
        return None
    total = sum(len(folders) for _, folders in groups)
    if title is None:
        title = _doc_title(groups, out_dir)
    multi = len(groups) > 1
    default_dir = os.path.join(out_dir, MERGED_FILE)

    parts: list[str] = [_RTF_HEADER, "\n"]
    # свойства документа: заголовок и автор
    parts.append("{\\info{\\title " + _rtf_escape(title) + "}{\\author NewsGrab}}\n")

    number = 0
    missing_dates = 0
    first_block = True
    for group_index, (section, folders) in enumerate(groups):
        if multi:
            page = "" if group_index == 0 else "\\page "
            parts.append(f"{page}\\pard\\sa160\\sb240\\keepn\\outlinelevel0\\fs32\\b "
                          f"{_rtf_escape(section)}\\b0\\fs24\\par\n")
            first_block = False
        for folder_index, folder in enumerate(folders):
            number += 1
            page = folder_index > 0 and not first_block
            meta = _with_date(folder)
            art_title = meta.get("title") or meta.get("source_title") or os.path.basename(folder)
            url = (meta.get("url") or "").strip()
            date = meta.get("published_at") or ""
            if not date:
                missing_dates += 1

            # заголовок новости
            parts.append((f"\\page " if page else "") +
                         f"\\pard\\sa120\\sb240\\keepn\\outlinelevel0\\fs32\\b "
                         f"{_rtf_escape(f'{number}. {art_title}')}\\b0\\fs24\\par\n")
            # ссылка на новость (кликабельное поле HYPERLINK)
            if url:
                link_field = ("{\\field{\\*\\fldinst HYPERLINK \"" + _rtf_escape(url) +
                              "\"}{\\fldrslt{\\ul\\cf2 " + _rtf_escape(url) + "}}}")
            else:
                link_field = _rtf_escape("не указана")
            parts.append("\\pard\\sa40\\keepn {\\b " + _rtf_escape("Ссылка: ") + "}" +
                         link_field + "\\par\n")
            # дата публикации
            parts.append("\\pard\\sa200\\keepn {\\b " + _rtf_escape("Дата публикации: ") + "}{\\cf1 " +
                         _rtf_escape(format_date(date)) + "}\\par\n")
            # текст новости со снятием разметки
            blocks = _article_blocks(folder)
            if blocks:
                for block in blocks:
                    parts.append(_rtf_block(block, False))
            elif not meta.get("error"):
                parts.append("\\pard\\sa120\\fs24 " + _rtf_escape("Текст статьи не извлечён.") + "\\par\n")
            first_block = False

    parts.append("}\n")
    if path is None:
        target = os.path.join(target_dir if target_dir is not None else default_dir,
                              f"{DOCX_NAME}.doc")
    else:
        target = path
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    saved = target
    try:
        with open(target, "w", encoding="ascii", errors="ignore", newline="\r\n") as fh:
            fh.write("".join(parts))
    except PermissionError:
        root, ext = os.path.splitext(target)
        saved = f"{root}_новый{ext}"
        with open(saved, "w", encoding="ascii", errors="ignore", newline="\r\n") as fh:
            fh.write("".join(parts))
    log.info("doc собран: %s (%d статей)", saved, total)
    return {"section": "Все разделы", "doc": saved, "count": total,
            "sections": [name for name, _ in groups], "missing_dates": missing_dates}


def build_all(out_dir: str, sections: list[str] | None = None,
              target_dir: str | None = None) -> list[dict]:
    """Собирает все Word-документы дня:

    * общий файл: если в дне больше одного раздела — «Документ.docx» в
      target_dir (по умолчанию merged/), иначе — «Документ.docx» в merged/;
    * на каждый раздел — «<Раздел>.docx» в merged/;
    * копия общего файла в формате RTF с расширением .doc — «Документ.doc».
    """
    results: list[dict] = []
    groups = _collect_or_none(out_dir, sections)
    if not groups:
        return results
    merged_dir = os.path.join(out_dir, MERGED_FILE)
    combined_dir = target_dir if target_dir is not None else merged_dir
    res = build_docx(out_dir, sections, path=os.path.join(combined_dir, f"{DOCX_NAME}.docx"))
    if res:
        res["kind"] = "combined"
        results.append(res)
    res = build_doc(out_dir, sections, path=os.path.join(combined_dir, f"{DOCX_NAME}.doc"))
    if res:
        res["kind"] = "combined_doc"
        results.append(res)
    for section, _ in groups:
        safe = _safe_name(section)
        res = build_docx(out_dir, [section], path=os.path.join(merged_dir, f"{safe}.docx"))
        if res:
            res["kind"] = "docx"
            results.append(res)
        res = build_doc(out_dir, [section], path=os.path.join(merged_dir, f"{safe}.doc"))
        if res:
            res["kind"] = "doc"
            results.append(res)
    return results


def build_doc_for_sections(out_dir: str, sections: list[str] | None = None) -> list[dict]:
    """Собирает .doc по каждому разделу: merged/<Раздел>.doc."""
    results: list[dict] = []
    groups = _collect_or_none(out_dir, sections)
    if not groups:
        return results
    merged_dir = os.path.join(out_dir, MERGED_FILE)
    for section, folders in groups:
        res = build_doc(out_dir, [section],
                        path=os.path.join(merged_dir, f"{_safe_name(section)}.doc"))
        if res:
            results.append(res)
    return results
