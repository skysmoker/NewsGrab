"""Тесты версии 1.5: цвет текста, вкладки-разделы, журнал, обновления."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk

import pytest

import gui
from app import config, saver, sections, updater
from app.extractor import ExtractResult


# ---------- 1. цвет текста ----------
def test_saved_html_has_black_text(tmp_path):
    r = ExtractResult(url="https://example.com/a", title="Заголовок",
                      text="Текст", text_html='<p style="color:#1d2330">Текст</p>')
    summary = saver.save_article(r, 1, str(tmp_path), section="Наука")
    html = open(os.path.join(summary["folder"], "text.html"), encoding="utf-8").read()
    assert "color:#000" in html
    assert "#1d2330" not in html
    assert 'color:#1d2330' not in html


def test_strip_text_colors():
    doc_markup = '<p style="color:#1d2330;font-weight:bold">Текст</p>'
    cleaned = saver._COLOR_RE.sub("", doc_markup)
    assert "color" not in cleaned
    assert "font-weight:bold" in cleaned


def test_source_has_no_site_styles(tmp_path):
    """CSS сайта не попадает в source.html и не перекрашивает текст."""
    raw = ('<html><head><style>.a{color:#122d46}</style></head>'
           '<body><p style="color: #202124">Текст</p></body></html>')
    r = ExtractResult(url="https://example.com/b", title="T", text="Текст",
                      text_html="<p>Текст</p>", raw_html=raw)
    summary = saver.save_article(r, 1, str(tmp_path), section="Наука")
    source = open(os.path.join(summary["folder"], "source.html"),
                  encoding="utf-8").read()
    assert "<style" not in source
    assert "color" not in source


def test_merged_html_has_black_text(tmp_path):
    from app import merger
    article = tmp_path / "Наука" / "01_example.com"
    article.mkdir(parents=True)
    (article / "content.html").write_text(
        '<p style="color:#1d2330">Текст статьи</p>', encoding="utf-8")
    (article / "meta.json").write_text(
        '{"title": "T", "url": "https://e.com/1", "site": "e.com"}', encoding="utf-8")
    results = merger.merge_all(str(tmp_path))
    assert results
    html = open(results[0]["html"], encoding="utf-8").read()
    assert "#1d2330" not in html
    assert "color:#000" in html


# ---------- 2-3. вкладки-разделы ----------
@pytest.fixture
def sections_file(monkeypatch, tmp_path):
    path = tmp_path / ".newsgrab_sections.json"
    monkeypatch.setattr(sections, "CONFIG_FILE", str(path))
    return path


def test_custom_section_saved_and_loaded(sections_file):
    sections.save_custom(["Спорт", "Культура"])
    assert sections.load_custom() == ["Спорт", "Культура"]
    assert "Спорт" in sections.all_sections()
    assert sections.normalize_section("спорт") == "Спорт"


def test_standard_sections_not_duplicated(sections_file):
    sections.save_custom(["Наука", "Спорт"])
    assert sections.load_custom() == ["Спорт"]


def test_remove_custom_section(sections_file):
    sections.save_custom(["Спорт"])
    assert sections.remove_custom("Спорт") is True
    assert sections.remove_custom("Спорт") is False
    assert sections.load_custom() == []


def test_clean_section_name():
    assert sections.clean_section_name("  Мои   новости ") == "Мои новости"
    assert "/" not in sections.clean_section_name("a/b:c")
    assert sections.clean_section_name("") == ""


def test_broken_names_rejected(sections_file):
    """Испорченное кодировкой название не превращается во вкладку."""
    assert sections.clean_section_name("??????") == ""
    assert sections.clean_section_name("Сп\uFFFDорт") == ""
    sections.save_custom(["??????", "Спорт"])
    assert sections.load_custom() == ["Спорт"]


def test_add_tab_rejects_broken_name(app):
    shown = []
    monkey = gui.messagebox.showerror
    gui.messagebox.showerror = lambda *a, **k: shown.append(a)
    try:
        assert app.add_tab("????") is None
    finally:
        gui.messagebox.showerror = monkey
    assert shown
    assert len(app.texts) == len(sections.SECTIONS)


def test_add_custom_returns_existing(sections_file):
    assert sections.add_custom("Спорт") == "Спорт"
    assert sections.add_custom("спорт") == "Спорт"
    assert sections.add_custom("Наука") == "Наука"


# ---------- 3. GUI ----------
@pytest.fixture(autouse=True)
def isolated_sections(monkeypatch, tmp_path):
    """Тесты не трогают настоящий файл пользовательских разделов."""
    monkeypatch.setattr(sections, "CONFIG_FILE", str(tmp_path / "sections.json"))


@pytest.fixture(scope="module")
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("Нет графической среды для Tk")
    r.geometry("1000x700")
    yield r
    r.destroy()


@pytest.fixture
def app(root, monkeypatch, tmp_path):
    for child in root.winfo_children():
        child.destroy()
    monkeypatch.setattr(sections, "CONFIG_FILE", str(tmp_path / "sections.json"))
    # состояние вкладок — во временную папку, чтобы не трогать рабочую копию
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    a = gui.App(root)
    for text in a.texts.values():
        text.delete("1.0", "end")
    root.update()
    yield a
    root.update()


def test_default_tabs_are_standard(app):
    assert list(app.texts.keys()) == sections.SECTIONS


def test_add_and_remove_tab(app):
    app.add_tab("Спорт")
    assert "Спорт" in app.texts
    assert any(item.startswith("Спорт") for item in app.tab_strip._items)
    assert app._current_section() == "Спорт"
    assert app.remove_tab("Спорт") is True
    assert "Спорт" not in app.texts
    assert "Спорт" not in sections.all_sections()
    assert not any(item.startswith("Спорт") for item in app.tab_strip._items)


def test_tab_switch_shows_one_pane(app):
    app._select_tab("Наука")
    app.root.update()
    assert app._current_section() == "Наука"
    assert app.texts["Наука"].winfo_ismapped()
    assert not app.texts["Аналитика"].winfo_ismapped()
    app._select_tab("Аналитика")
    app.root.update()
    assert app._current_section() == "Аналитика"
    assert app.texts["Аналитика"].winfo_ismapped()


def test_tab_switch_ignores_counter(app):
    """Счётчик ссылок не мешает выбору вкладки."""
    app.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    app._update_counters()
    app._select_tab("Аналитика")
    assert app._current_section() == "Аналитика"
    app.texts["Аналитика"].delete("1.0", "end")
    app._update_counters()


def test_standard_tab_cannot_be_removed(app):
    assert app.remove_tab("Наука") is False
    assert "Наука" in app.texts


def test_remove_tab_with_links_asks(app, monkeypatch):
    app.add_tab("Спорт")
    app.texts["Спорт"].insert("1.0", "https://x.ru/1")
    asked = []
    monkeypatch.setattr(gui.messagebox, "askyesno",
                        lambda *a, **k: asked.append(a) or False)
    assert app.remove_tab("Спорт") is False
    assert asked
    assert "Спорт" in app.texts


def test_counter_shows_links(app):
    app.texts["Аналитика"].insert("1.0", "https://a.ru/1\nhttps://a.ru/2")
    app._update_counters()
    assert "2" in app.counters["Аналитика"].cget("text")


def test_custom_tab_survives_restart(app, root, monkeypatch, tmp_path):
    app.add_tab("Спорт")
    app._save_state_now()
    for child in root.winfo_children():
        child.destroy()
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))
    again = gui.App(root)
    root.update()
    assert "Спорт" in again.texts


# ---------- 4. журнал ----------
def test_clear_log(app):
    app._log("строка журнала", "ok")
    app._drain_log()
    assert "строка журнала" in app.log.get("1.0", "end")
    app._clear_log()
    assert app.log.get("1.0", "end").strip() == ""


def test_copy_log(app, root):
    app._log("скопировать меня", "info")
    app._drain_log()
    app._copy_log()
    assert "скопировать меня" in root.clipboard_get()


# ---------- 5. чекбокс очистки вкладок ----------
class Result:
    summaries = [{}]
    ok = 1
    short = 0
    failed = 0
    skipped = []
    merged = []
    index_path = "index.html"


def test_clear_tabs_off_by_default(app):
    assert app.clear_after_var.get() is False
    app.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    app._finish_ok(Result())
    assert app.texts["Аналитика"].get("1.0", "end").strip() == "https://a.ru/1"


def test_clear_tabs_when_enabled(app):
    app.clear_after_var.set(True)
    app.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    app._finish_ok(Result())
    assert app.texts["Аналитика"].get("1.0", "end").strip() == ""


def test_clear_tabs_kept_on_error(app):
    class Bad(Result):
        failed = 1
        ok = 0

    app.clear_after_var.set(True)
    app.texts["Наука"].insert("1.0", "https://b.ru/1")
    app._finish_ok(Bad())
    assert app.texts["Наука"].get("1.0", "end").strip() == "https://b.ru/1"


# ---------- 6. обновления ----------
def test_version_is_single_source():
    """Окно и CLI берут версию из app/version.py — иначе программа
    предлагает обновиться сама на себя (было: 1.5 против релиза 1.5.2)."""
    import news
    from app.version import __version__

    assert gui.VERSION == __version__
    assert news.__version__ == __version__


def test_no_self_update():
    """Установленная версия не считается старше самой себя."""
    from app.version import __version__

    assert not updater.is_newer(__version__, __version__)


def test_parse_version_and_newer():
    assert updater.parse_version("v1.5.0") == (1, 5, 0)
    assert updater.parse_version("1.10") == (1, 10)
    assert updater.parse_version("") == (0,)
    assert updater.is_newer("1.5.0", "1.4")
    assert not updater.is_newer("1.4.0", "1.5")
    assert not updater.is_newer("1.5", "1.5.0")


def test_fetch_latest_without_network(monkeypatch):
    def boom(*a, **k):
        raise OSError("нет сети")

    monkeypatch.setattr(updater.requests, "get", boom)
    assert updater.fetch_latest("1.5") is None


def test_fetch_latest_parses_release(monkeypatch):
    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"tag_name": "v1.6.0", "html_url": "https://x",
                    "body": "новое", "assets": [
                        {"name": "NewsGrab-1.6.zip", "browser_download_url": "u1"},
                        {"name": "newsgrab.exe", "browser_download_url": "u2"}]}

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: Resp())
    info = updater.fetch_latest("1.5")
    assert info["version"] == "1.6.0"
    assert info["exe_url"] == "u2"


def test_apply_update_writes_script(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen",
                        lambda cmd, **k: started.append(cmd))
    target = str(tmp_path / "newsgrab.exe")
    # bat-файл кладётся во временную папку, как и в программе
    monkeypatch.setenv("TEMP", str(tmp_path))
    updater.apply_update(str(tmp_path / "newsgrab.exe.new"), target)
    bat = tmp_path / "newsgrab_update.bat"
    assert bat.is_file()
    script = bat.read_text(encoding="ascii")
    assert target in script
    assert "copy /Y" in script
    assert started


def test_is_frozen_detects_source_and_exe(monkeypatch):
    """В исходниках (python gui.py) is_frozen() == False, у exe — True."""
    monkeypatch.delattr(updater.sys, "frozen", raising=False)
    assert updater.is_frozen() is False
    monkeypatch.setattr(updater.sys, "frozen", True, raising=False)
    assert updater.is_frozen() is True


def test_download_exe_keeps_target_byte_for_byte(monkeypatch, tmp_path):
    """Автообновление: exe скачивается рядом с программой и не портится."""
    blob = b"MZ" + os.urandom(1024 * 1024 + 17)
    import hashlib

    class Resp:
        headers = {"Content-Length": str(len(blob))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=1024):
            for i in range(0, len(blob), chunk_size):
                yield blob[i:i + chunk_size]

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: Resp())
    program = tmp_path / "Programs" / "NewsGrab"
    program.mkdir(parents=True)
    target = str(program / "newsgrab.exe")
    open(target, "wb").write(b"old exe")
    seen = []
    new_file = updater.download_exe("https://example/newsgrab.exe", target,
                                    on_progress=lambda d, t: seen.append((d, t)))
    assert new_file == target + ".new"
    assert open(new_file, "rb").read() == blob
    assert hashlib.sha256(open(new_file, "rb").read()).hexdigest() == \
        hashlib.sha256(blob).hexdigest()
    assert seen and seen[-1] == (len(blob), len(blob))
    # старый exe до установки не тронут
    assert open(target, "rb").read() == b"old exe"


def test_download_exe_rejects_tiny_file(monkeypatch, tmp_path):
    class Resp:
        headers = {"Content-Length": "10"}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size=1024):
            yield b"x" * 10

    monkeypatch.setattr(updater.requests, "get", lambda *a, **k: Resp())
    target = str(tmp_path / "newsgrab.exe")
    with pytest.raises(OSError):
        updater.download_exe("https://example/newsgrab.exe", target)
    assert not os.path.exists(target + ".new")


def test_apply_update_script_copies_and_removes_new_file(monkeypatch, tmp_path):
    """bat-скрипт обновления: ждёт завершения, копирует, удаляет .new, запускает из папки программы."""
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen",
                        lambda cmd, **k: started.append(cmd))
    monkeypatch.setenv("TEMP", str(tmp_path / "Temp"))
    (tmp_path / "Temp").mkdir()
    program = tmp_path / "Programs" / "NewsGrab"
    program.mkdir(parents=True)
    target = str(program / "newsgrab.exe")
    updater.apply_update(str(program / "newsgrab.exe.new"), target)
    script = (tmp_path / "Temp" / "newsgrab_update.bat").read_text(encoding="ascii")
    assert f'copy /Y "{program / "newsgrab.exe.new"}" "{target}"' in script
    assert f'del "{program / "newsgrab.exe.new"}"' in script
    assert started == [["cmd", "/c", str(tmp_path / "Temp" / "newsgrab_update.bat")]]


def test_update_restarts_exe_from_program_folder(monkeypatch, tmp_path):
    """Новый exe запускается из папки программы, а не из %TEMP%.

    Иначе старый процесс при выходе удалит свою папку `_MEI…` вместе с
    `python312.dll`, и новый exe упадёт с «Failed to load Python DLL».
    """
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **k: None)
    program = tmp_path / "Programs" / "NewsGrab"
    program.mkdir(parents=True)
    temp = tmp_path / "Temp"
    temp.mkdir()
    monkeypatch.setenv("TEMP", str(temp))
    target = str(program / "newsgrab.exe")
    updater.apply_update(str(program / "newsgrab.exe.new"), target)
    script = (temp / "newsgrab_update.bat").read_text(encoding="ascii")
    start_line = next(line for line in script.splitlines()
                      if line.strip().startswith("start"))
    assert f'/D "{program}"' in start_line
    assert str(temp) not in start_line
