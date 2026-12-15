# Тесты сборки Word-документа (.docx/.doc) из статей раздела.
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from docx import Document

from app import docx_builder
from app.extractor import _parse_date_text, extract_published_date


def _make_article(out_dir, index, title, markup, url="https://a.ru/1",
                  section="Аналитика", folder=None, date=None, source=None):
    base = folder or os.path.join(out_dir, section, f"{index:02d}_site.ru")
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, "content.html"), "w", encoding="utf-8") as fh:
        fh.write(markup)
    meta = {"title": title, "url": url, "site": "site.ru"}
    if date:
        meta["published_at"] = date
    with open(os.path.join(base, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    if source is not None:
        with open(os.path.join(base, "source.html"), "w", encoding="utf-8") as fh:
            fh.write(source)
    return base


def _xml(path):
    return zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")


# ---------- дата публикации ----------
def test_parse_dates():
    assert _parse_date_text("17 декабря 2026") == "2026-12-17"
    assert _parse_date_text("15.12.2026") == "2026-12-15"
    assert _parse_date_text("15/12/2026") == "2026-12-15"
    assert _parse_date_text("2026-12-15T10:35:00+03:00") == "2026-12-15"
    assert _parse_date_text("15 мая 2026 года") == "2026-05-15"
    assert _parse_date_text("нет даты") == ""


def test_extract_date_from_meta():
    raw = ('<html><head><meta property="article:published_time" '
           'content="2026-12-14T09:00:00+03:00"><meta property="article:modified_time" '
           'content="2026-12-20T09:00:00+03:00"></head><body><p>Текст</p></body></html>')
    assert extract_published_date(raw) == "2026-12-14"


def test_extract_date_from_jsonld():
    raw = ('<html><head><script type="application/ld+json">'
           '{"@type": "NewsArticle", "datePublished": "2026-12-10T12:00:00Z"}</script>'
           '</head><body><p>Текст</p></body></html>')
    assert extract_published_date(raw) == "2026-12-10"


def test_extract_date_from_time_and_visible():
    raw = '<html><body><time datetime="2026-12-11">11 декабря 2026</time><p>Текст</p></body></html>'
    assert extract_published_date(raw) == "2026-12-11"
    raw2 = ('<html><body><div class="news-date">15 декабря 2026 года</div>'
            '<p>Текст статьи.</p></body></html>')
    assert extract_published_date(raw2) == "2026-12-15"


def test_extract_date_empty():
    assert extract_published_date("") == ""
    assert extract_published_date("<html><body><p>Без даты.</p></body></html>") == ""


# ---------- .docx ----------
def test_docx_has_title_link_date_text(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Первая новость",
                  '<p>Текст статьи с <b>жирным</b>.</p>',
                  url="https://a.ru/news/1", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    assert res and res["count"] == 1 and res["missing_dates"] == 0
    doc = Document(res["docx"])
    texts = [p.text for p in doc.paragraphs]
    assert texts[0] == "1. Первая новость"
    assert texts[1] == "Ссылка: https://a.ru/news/1"
    assert texts[2] == "Дата публикации: 15.12.2026"
    assert any("Текст статьи с жирным." in t for t in texts[3:])
    xml = _xml(res["docx"])
    assert "<w:hyperlink" in xml
    assert "https://a.ru/news/1" in xml
    # кликабельная ссылка — внешняя связь в rels
    rels = zipfile.ZipFile(res["docx"]).read("word/_rels/document.xml.rels").decode()
    assert 'Target="https://a.ru/news/1"' in rels


def test_docx_keeps_formatting(tmp_path):
    out = str(tmp_path)
    markup = (
        '<p>Обычный <b>полужирный</b> и <i>курсив</i>, <u>подчёркивание</u> и '
        '<a href="https://example.com/x">ссылка</a>.</p>'
        "<h3>Подзаголовок</h3>"
        "<ul><li>пункт раз</li><li>пункт два</li></ul>"
        "<blockquote><p>Цитата.</p></blockquote>"
        "<p>Формула x<sup>2</sup>.</p>"
    )
    _make_article(out, 1, "Статья", markup, date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    doc = Document(res["docx"])
    xml = _xml(res["docx"])
    assert "<w:b/>" in xml and "<w:i/>" in xml and "<w:u " in xml
    assert "<w:hyperlink" in xml
    assert "<w:vertAlign" in xml
    styles = [p.style.name for p in doc.paragraphs]
    assert "Heading 3" in styles
    assert styles.count("List Bullet") == 2
    assert any(s == "Quote" for s in styles)
    texts = [p.text for p in doc.paragraphs]
    assert "Подзаголовок" in texts and "Цитата." in texts
    assert "пункт раз" in texts and "пункт два" in texts


def test_docx_has_no_images(tmp_path):
    out = str(tmp_path)
    folder = _make_article(out, 1, "С картинкой",
                           '<p>Текст</p><figure><img src="images/a.jpg" alt="фото">'
                           '<figcaption>Подпись</figcaption></figure>', date="2026-12-15")
    os.makedirs(os.path.join(folder, "images"), exist_ok=True)
    with open(os.path.join(folder, "images", "a.jpg"), "wb") as fh:
        fh.write(b"\xff\xd8\xff\xe0fake")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    names = zipfile.ZipFile(res["docx"]).namelist()
    assert not [n for n in names if "media" in n]
    xml = _xml(res["docx"])
    assert "<w:drawing" not in xml and "<w:pict" not in xml
    assert "Подпись" in " ".join(p.text for p in Document(res["docx"]).paragraphs)


def test_docx_page_break_between_articles(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Первая", "<p>1</p>", url="https://a.ru/1", date="2026-12-15")
    _make_article(out, 2, "Вторая", "<p>2</p>", url="https://a.ru/2", date="2026-12-15")
    _make_article(out, 3, "Третья", "<p>3</p>", url="https://a.ru/3", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    doc = Document(res["docx"])
    breaks = [p.text for p in doc.paragraphs if p.paragraph_format.page_break_before]
    assert breaks == ["2. Вторая", "3. Третья"]
    first = [p for p in doc.paragraphs if p.text == "1. Первая"][0]
    assert not first.paragraph_format.page_break_before


def test_docx_article_order_by_folder_number(tmp_path):
    out = str(tmp_path)
    _make_article(out, 2, "Вторая", "<p>2</p>")
    _make_article(out, 1, "Первая", "<p>1</p>")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    heads = [p.text for p in Document(res["docx"]).paragraphs if p.style.name == "Heading 1"]
    assert heads == ["1. Первая", "2. Вторая"]


def test_docx_multiple_sections_order(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Аналитика-1", "<p>a</p>", section="Аналитика", url="https://a.ru/1", date="2026-12-15")
    _make_article(out, 2, "Наука-1", "<p>b</p>", section="Наука", url="https://a.ru/2", date="2026-12-15")
    _make_article(out, 3, "Интеграции-1", "<p>c</p>", section="Интеграции", url="https://a.ru/3", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    doc = Document(res["docx"])
    heads = [(p.style.name, p.text, bool(p.paragraph_format.page_break_before))
             for p in doc.paragraphs if p.style.name == "Heading 1"]
    assert ("Heading 1", "Аналитика", False) in heads
    assert ("Heading 1", "Наука", True) in heads
    assert ("Heading 1", "Интеграции", True) in heads
    assert res["sections"] == ["Аналитика", "Интеграции", "Наука"]


def test_docx_missing_date_placeholder(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Без даты", "<p>Текст</p>")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    assert res["missing_dates"] == 1
    texts = [p.text for p in Document(res["docx"]).paragraphs]
    assert "Дата публикации: Дата публикации не указана" in texts


def test_docx_date_from_saved_source(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "С датой в странице", "<p>Текст</p>",
                  source='<html><body><time datetime="2026-12-12">12 декабря 2026</time><p>Текст</p></body></html>')
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    assert res["missing_dates"] == 0
    texts = [p.text for p in Document(res["docx"]).paragraphs]
    assert "Дата публикации: 12.12.2026" in texts
    # дата досчитана и сохранена в meta.json
    meta = json.load(open(os.path.join(tmp_path, "Аналитика", "01_site.ru", "meta.json"), encoding="utf-8"))
    assert meta["published_at"] == "2026-12-12"


def test_docx_no_articles_returns_none(tmp_path):
    assert docx_builder.build_docx(str(tmp_path)) is None
    assert docx_builder.build_doc(str(tmp_path)) is None
    assert docx_builder.build_all(str(tmp_path)) == []


def test_docx_scripts_and_ads_removed(tmp_path):
    out = str(tmp_path)
    markup = ('<p>Текст</p><script>alert(1)</script>'
              '<div class="share-buttons">Поделиться</div>')
    _make_article(out, 1, "Статья", markup, date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    joined = " ".join(p.text for p in Document(res["docx"]).paragraphs)
    assert "alert(1)" not in joined and "Поделиться" not in joined and "Текст" in joined


def test_docx_duplicate_title_removed(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Заголовок", "<h1>Заголовок</h1><p>Текст.</p>", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    texts = [p.text for p in Document(res["docx"]).paragraphs]
    assert texts.count("Заголовок") == 0
    assert "1. Заголовок" in texts
    assert "Текст." in texts


def test_docx_article_without_text_keeps_placeholder(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Пустая", "", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    texts = [p.text for p in Document(res["docx"]).paragraphs]
    assert "1. Пустая" in texts and "Текст статьи не извлечён." in texts


def test_docx_br_kept_single(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Перенос", "<p>начало<br>строка два.</p>", date="2026-12-15")
    res = docx_builder.build_docx(out, path=str(tmp_path / "out.docx"))
    texts = [p.text for p in Document(res["docx"]).paragraphs]
    assert "начало\nстрока два." in texts


# ---------- .doc (RTF) и build_all ----------
def test_doc_rtf_structure(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Новость №1", '<p>Текст <b>жирным</b> и <a href="https://e.ru">ссылка</a></p>',
                  url="https://e.ru/1", date="2026-12-15")
    _make_article(out, 2, "Новость №2", "<p>Второй текст</p>", url="https://e.ru/2", date="2026-12-16")
    res = docx_builder.build_doc(out, path=str(tmp_path / "out.doc"))
    assert res["count"] == 2 and res["missing_dates"] == 0
    raw = open(res["doc"], "rb").read()
    assert raw.startswith(b"{\\rtf1")
    text = raw.decode("ascii", errors="ignore")
    assert text.count("\\page ") == 1  # вторая новость — с новой страницы
    assert "HYPERLINK" in text
    assert "\\fldinst HYPERLINK \"https://e.ru/1\"" in text
    assert "\\u" in text  # кириллица в \\uN? последовательностях
    assert "<w:" not in text and "<img" not in text
    assert text.rstrip().endswith("}")


def test_build_all_creates_combined_and_sections(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "А1", "<p>a</p>", section="Аналитика", url="https://a.ru/1", date="2026-12-15")
    _make_article(out, 2, "А2", "<p>b</p>", section="Аналитика", url="https://a.ru/2", date="2026-12-15")
    _make_article(out, 3, "Н1", "<p>c</p>", section="Наука", url="https://n.ru/3", date="2026-12-15")
    res = docx_builder.build_all(out, target_dir=out)
    kinds = {(r["kind"], os.path.relpath(r.get("docx") or r["doc"], out)) for r in res}
    assert ("combined", "Документ.docx") in kinds
    assert ("combined_doc", "Документ.doc") in kinds
    assert ("docx", os.path.join("merged", "Аналитика.docx")) in kinds
    assert ("doc", os.path.join("merged", "Аналитика.doc")) in kinds
    assert ("docx", os.path.join("merged", "Наука.docx")) in kinds
    for rel in ("Документ.docx", "Документ.doc", "merged/Аналитика.docx",
                "merged/Аналитика.doc", "merged/Наука.docx", "merged/Наука.doc"):
        assert os.path.isfile(os.path.join(out, *rel.split("/"))), rel
    combined = docx_builder._collect_or_none(out, None)
    assert [s for s, _ in combined] == ["Аналитика", "Наука"]


def test_build_all_with_sections_filter(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "А1", "<p>a</p>", section="Аналитика", url="https://a.ru/1", date="2026-12-15")
    _make_article(out, 2, "Н1", "<p>c</p>", section="Наука", url="https://n.ru/3", date="2026-12-15")
    res = docx_builder.build_all(out, sections=["Наука"], target_dir=out)
    combined = [r for r in res if r["kind"] == "combined"][0]
    assert combined["count"] == 1 and combined["sections"] == ["Наука"]
    assert not os.path.exists(os.path.join(out, "merged", "Аналитика.docx"))


def test_docx_locked_target_saves_copy(tmp_path, monkeypatch):
    out = str(tmp_path)
    _make_article(out, 1, "Статья", "<p>Текст</p>", date="2026-12-15")
    target = tmp_path / "locked.docx"

    import docx.document as docx_doc
    real_save = docx_doc.Document.save

    def fake_save(self, path):
        if os.path.basename(str(path)) == "locked.docx":
            raise PermissionError("файл открыт в Word")
        return real_save(self, path)

    monkeypatch.setattr(docx_doc.Document, "save", fake_save)
    res = docx_builder.build_docx(out, path=str(target))
    assert res["docx"].endswith("locked_новый.docx")
    assert os.path.isfile(res["docx"])


def test_docx_gui_button(tmp_path, monkeypatch):
    """Кнопка «Собрать .doc-файл» есть в окне и создаёт документ."""
    import tkinter as tk
    import gui
    from app import config
    try:
        root = tk.Tk()
    except tk.TclError:
        return
    root.withdraw()
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path / "cfg"))
    shown = []
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda *a, **k: shown.append(a))
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: shown.append(a))
    app = gui.App(root)
    root.update()
    buttons = []

    def walk(w):
        for c in w.winfo_children():
            try:
                if c.cget("text") == "Собрать .doc-файл":
                    buttons.append(c)
            except Exception:
                pass
            walk(c)

    walk(root)
    assert buttons, "кнопка «Собрать .doc-файл» не найдена"
    day = tmp_path / "2026-12-15"
    _make_article(str(day), 1, "Новость", "<p>Текст статьи</p>", date="2026-12-15")
    app.last_out_dir = str(day)
    app._build_doc()
    assert os.path.isfile(day / "Документ.docx")
    assert os.path.isfile(day / "Документ.doc")
    assert os.path.isfile(day / "merged" / "Аналитика.docx")
    assert shown and "Документ.docx" in shown[-1][1]
    # пустой день — сообщение «собирать нечего», без падений
    empty = tmp_path / "2026-12-16"
    empty.mkdir()
    app.last_out_dir = str(empty)
    app._build_doc()
    assert "нет статей" in shown[-1][1]
    root.destroy()
    gui.tk._default_root = None
