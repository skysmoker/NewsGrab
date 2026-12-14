"""Тесты объединения статей раздела (txt + html с разметкой)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import merger, saver
from app.extractor import ExtractResult
from app.sections import SECTIONS


def _make_article(out_dir, index, title, markup, url="https://a.ru/1",
                  section="Аналитика", image=None):
    result = ExtractResult(url=url, title=title, text="Текст статьи.",
                           text_html=markup)
    summary = saver.save_article(result, index, out_dir, section=section)
    folder = summary["folder"]
    if image:
        os.makedirs(os.path.join(folder, "images"), exist_ok=True)
        with open(os.path.join(folder, "images", image), "wb") as fh:
            fh.write(b"fake")
        with open(os.path.join(folder, "content.html"), "w", encoding="utf-8") as fh:
            fh.write(f'<p>Текст</p><p><img src="images/{image}" alt="фото"></p>')
    return folder


def test_merge_creates_txt_and_html(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Первая", "<p>Абзац <b>жирный</b></p>")
    _make_article(out, 2, "Вторая", "<p>Второй текст</p>", url="https://b.ru/2")
    res = merger.merge_all(out)
    assert len(res) == 1
    assert res[0]["section"] == "Аналитика"
    assert res[0]["count"] == 2
    assert os.path.isfile(os.path.join(out, "merged", "Аналитика.html"))
    assert os.path.isfile(os.path.join(out, "merged", "Аналитика.txt"))


def test_merge_keeps_formatting(tmp_path):
    out = str(tmp_path)
    markup = (
        '<p>Обычный <b>полужирный</b> и <i>курсив</i>, '
        '<a href="https://example.com">ссылка</a>.</p>'
        "<h2>Подзаголовок</h2>"
        "<p>Ещё <strong>важное</strong> и <em>акцент</em>.</p>"
    )
    _make_article(out, 1, "Статья", markup)
    res = merger.merge_all(out)
    html = open(res[0]["html"], encoding="utf-8").read()
    for needle in ("<b>полужирный</b>", "<i>курсив</i>", "<h2>Подзаголовок</h2>",
                   "<strong>важное</strong>", "<em>акцент</em>",
                   'href="https://example.com"'):
        assert needle in html, f"нет {needle}"


def test_merge_order_by_folder_number(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Первая", "<p>1</p>")
    _make_article(out, 2, "Вторая", "<p>2</p>")
    _make_article(out, 3, "Третья", "<p>3</p>")
    res = merger.merge_all(out)
    txt = open(res[0]["txt"], encoding="utf-8").read()
    assert txt.index("1. Первая") < txt.index("2. Вторая") < txt.index("3. Третья")


def test_merge_txt_has_no_tags(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Статья", "<p>Текст <b>жирный</b></p><h2>Заголовок</h2>")
    res = merger.merge_all(out)
    txt = open(res[0]["txt"], encoding="utf-8").read()
    assert "<" not in txt
    assert "жирный" in txt and "Заголовок" in txt


def test_merge_rewrites_image_paths(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "С фото", "<p>x</p>", image="img_01.jpg")
    res = merger.merge_all(out)
    html = open(res[0]["html"], encoding="utf-8").read()
    assert 'alt="фото"' in html
    # картинка перенесена в общую папку, а не ссылается на папку статьи
    copied = os.path.join(out, "merged", "images", "01_a.ru__img_01.jpg")
    assert os.path.isfile(copied)
    assert 'src="images/01_a.ru__img_01.jpg"' in html


def test_merge_removes_scripts_and_ads(tmp_path):
    out = str(tmp_path)
    markup = ("<p>Текст</p><script>alert(1)</script>"
              '<div class="share-buttons">Поделиться</div>')
    _make_article(out, 1, "Статья", markup)
    res = merger.merge_all(out)
    html = open(res[0]["html"], encoding="utf-8").read()
    assert "alert(1)" not in html
    assert "Поделиться" not in html
    assert "Текст" in html


def test_merge_empty_section_returns_none(tmp_path):
    assert merger.merge_section(str(tmp_path), "Наука") is None
    assert merger.merge_all(str(tmp_path)) == []


def test_source_keeps_only_downloaded_images(tmp_path):
    """В source.html остаются только картинки, скачанные в папку статьи."""
    raw = ("<html><body><h1>Заголовок</h1>"
           "<img class='lazyload' data-src='https://ads.example/banner.svg'>"
           "<figure><img class='lazyload' data-src='https://news.ru/photo.jpg'>"
           "<figcaption>Подпись</figcaption></figure>"
           "<p>Текст статьи.</p></body></html>")
    result = ExtractResult(url="https://news.ru/1", title="Заголовок",
                           text="Текст статьи.", text_html="<p>Текст статьи.</p>")
    result.raw_html = raw
    folder = saver.save_article(result, 1, str(tmp_path),
                                section="Аналитика")["folder"]
    # имитируем скачанные картинки (первая — превью og:image, вторая — из статьи)
    os.makedirs(os.path.join(folder, "images"), exist_ok=True)
    for name in ("img_01.jpg", "img_02.jpg"):
        with open(os.path.join(folder, "images", name), "wb") as fh:
            fh.write(b"fake")
    meta_path = os.path.join(folder, "meta.json")
    with open(meta_path, encoding="utf-8") as fh:
        meta = json.load(fh)
    meta["images"] = [{"file": "img_01.jpg"}, {"file": "img_02.jpg"}]
    with open(meta_path, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    saver._save_source(folder, result)
    source = open(os.path.join(folder, "source.html"), encoding="utf-8").read()
    assert 'src="images/img_01.jpg"' in source
    assert 'src="images/img_02.jpg"' in source
    assert "banner.svg" not in source

    res = merger.merge_all(str(tmp_path))
    html = open(res[0]["html"], encoding="utf-8").read()
    assert 'src="images/01_news.ru__img_01.jpg"' in html
    assert 'src="images/01_news.ru__img_02.jpg"' in html
    assert os.path.isfile(os.path.join(str(tmp_path), "merged", "images",
                                       "01_news.ru__img_02.jpg"))


def test_merge_all_sections(tmp_path):
    out = str(tmp_path)
    for i, section in enumerate(SECTIONS, 1):
        _make_article(out, i, f"Статья {section}", f"<p>{section}</p>",
                      url=f"https://{i}.ru/x", section=section)
    res = merger.merge_all(out)
    assert len(res) == len(SECTIONS)
    names = {os.path.basename(r["html"]) for r in res}
    assert names == {saver._safe_name(s) + ".html" for s in SECTIONS}


def test_merge_fallback_to_text_html(tmp_path):
    """Старые статьи без content.html объединяются из text.html."""
    out = str(tmp_path)
    folder = _make_article(out, 1, "Старая", "<p>Разметка</p>")
    os.remove(os.path.join(folder, "content.html"))
    res = merger.merge_all(out)
    html = open(res[0]["html"], encoding="utf-8").read()
    assert "Разметка" in html
    # служебная строка «Источник» из text.html не должна задваиваться
    assert html.count("Источник:") <= 1


def test_merge_survives_broken_meta(tmp_path):
    out = str(tmp_path)
    folder = _make_article(out, 1, "Статья", "<p>Текст</p>")
    with open(os.path.join(folder, "meta.json"), "w", encoding="utf-8") as fh:
        fh.write("не json")
    res = merger.merge_all(out)
    assert res and res[0]["count"] == 1


def test_fix_glued_split_by_dictionary():
    """Слипшиеся слова разделяются по словарю, аббревиатуры не ломаются."""
    fix = merger._fix_glued_run
    assert fix("В Молдавиипроисходит вот что") == "В Молдавии происходит вот что"
    assert fix("Кишиневапросто некогда") == "Кишинева просто некогда"
    assert fix("Захарова: ЕАБР прогнозирует рост") == "Захарова: ЕАБР прогнозирует рост"
    assert fix("Властям Молдавии некогда думать") == "Властям Молдавии некогда думать"
    assert fix("") == ""


def test_clean_markup_splits_glued_text():
    """В готовой разметке объединения слипшихся слов не остаётся."""
    markup = merger._clean_markup(
        '<div><p>"В Молдавиипроисходит вот что.</p>'
        "<p>представителям официальногоКишиневапросто некогда.</p></div>",
        "", "")
    assert "Молдавии происходит" in markup
    assert "Кишинева просто" in markup
    assert "официальногоКишинева" not in markup


def test_index_links_merged_docs(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "Статья", "<p>Текст</p>")
    merger.merge_all(out)
    summaries = [{
        "folder": os.path.join(out, "Аналитика", "01_a.ru"),
        "relative": "Аналитика/01_a.ru", "url": "https://a.ru/1",
        "section": "Аналитика", "site": "a.ru", "title": "Статья",
        "chars": 10, "images": 0, "needs_manual_fix": False, "error": "",
    }]
    index = saver.write_index(summaries, out)
    html = open(index, encoding="utf-8").read()
    # ссылки строятся от реального имени файла раздела (пробелы -> _)
    safe = saver._safe_name("Аналитика")
    assert f"merged/{safe}.html" in html
    assert f"merged/{safe}.txt" in html


def test_merge_removes_loose_junk_text(tmp_path):
    """Текст из удалённой обёртки не должен оставаться «сиротой» в документе."""
    out = str(tmp_path)
    markup = '<p>Текст</p><div class="share-buttons">Поделиться</div>'
    _make_article(out, 1, "Статья", markup)
    res = merger.merge_all(out)
    html = open(res[0]["html"], encoding="utf-8").read()
    body = html.split("<article", 1)[1]
    assert "Поделиться" not in body
    # обычный текст, который был вне <p>, сохраняется внутри абзаца
    markup2 = "<div><p>Абзац</p>Хвост вне абзаца</div>"
    _make_article(out, 2, "Вторая", markup2)
    res2 = merger.merge_all(out)
    html2 = open(res2[0]["html"], encoding="utf-8").read()
    assert "Хвост вне абзаца" in html2
    # хвост должен быть внутри абзаца, а не голым текстом
    body2 = html2.split('id="article-2"', 1)[1]
    assert "<p>Хвост вне абзаца</p>" in body2


def test_merge_section_names_sanitized(tmp_path):
    out = str(tmp_path)
    _make_article(out, 1, "СНГ", "<p>x</p>", section="Страны СНГ")
    res = merger.merge_all(out)
    assert os.path.basename(res[0]["html"]) == "Страны_СНГ.html"


def test_article_order():
    assert merger.article_order(r"C:\out\Аналитика\01_ria.ru") == 1
    assert merger.article_order(r"C:\out\Аналитика\12_belta.by") == 12
