"""Тесты GUI: горячие клавиши, копирайт, вкладки, иконка."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk

import pytest

import gui


@pytest.fixture(scope="module")
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("Нет графической среды для Tk")
    r.geometry("400x300")
    yield r
    r.destroy()


@pytest.fixture
def app(root):
    for child in root.winfo_children():
        child.destroy()
    root.clipboard_clear()
    a = gui.App(root)
    # каждый тест стартует с пустых вкладок (состояние могло сохраниться на диск)
    for text in a.texts.values():
        text.delete("1.0", "end")
        text.mark_set("insert", "1.0")
    root.update()
    yield a
    root.update()


class KeyEvent:
    """Имитация события Windows: keysym + keycode + state + widget."""

    def __init__(self, keysym, keycode, state, widget):
        self.keysym = keysym
        self.keycode = keycode
        self.state = state
        self.widget = widget


CTRL, SHIFT = 0x0004, 0x0001


def test_tabs_created(app):
    assert list(app.texts.keys()) == gui.SECTIONS
    assert len(app.notebook.tabs()) == 4


def test_copyright_in_footer(app):
    texts = []

    def walk(widget):
        if isinstance(widget, tk.ttk.Label):
            texts.append(str(widget.cget("text")))
        for child in widget.winfo_children():
            walk(child)

    walk(app.root)
    assert any("©" in t and "skysmoker" in t and "MIT" in t for t in texts)


def test_paste_ctrl_v(app):
    text = app.texts["Аналитика"]
    app.root.clipboard_clear()
    app.root.clipboard_append("https://a.ru/1\nhttps://a.ru/2")
    app.root.update()
    app._on_text_event(KeyEvent("v", 86, CTRL, text))
    assert text.get("1.0", "end").strip() == "https://a.ru/1\nhttps://a.ru/2"


def test_paste_shift_insert(app):
    text = app.texts["Интеграции"]
    app.root.clipboard_clear()
    app.root.clipboard_append("https://b.ru/1")
    app.root.update()
    app._on_text_event(KeyEvent("Insert", 45, SHIFT, text))
    assert text.get("1.0", "end").strip() == "https://b.ru/1"


def test_paste_overwrites_selection(app):
    text = app.texts["Наука"]
    text.insert("1.0", "old")
    app.root.update()
    app._select_all(text)
    app.root.clipboard_clear()
    app.root.clipboard_append("new")
    app.root.update()
    app._paste_text(text)
    assert text.get("1.0", "end").strip() == "new"


def test_copy_cut_select_all(app):
    text = app.texts["Страны СНГ"]
    text.insert("1.0", "hello")
    app.root.update()
    app._on_text_event(KeyEvent("a", 65, CTRL, text))
    assert len(text.tag_ranges("sel")) // 2 == 1
    app.root.clipboard_clear()
    app._on_text_event(KeyEvent("c", 67, CTRL, text))
    app.root.update()
    assert app.root.clipboard_get() == "hello"
    app._on_text_event(KeyEvent("x", 88, CTRL, text))
    app.root.update()
    assert text.get("1.0", "end").strip() == ""


def test_paste_does_not_crash_without_clipboard(app):
    text = app.texts["Аналитика"]
    app.root.clipboard_clear()
    app.root.update()
    # пустой буфер — не падаем и не вставляем мусор
    try:
        app._paste_text(text)
    except tk.TclError:
        pass
    assert "Error" not in text.get("1.0", "end")


def test_normal_typing_still_works(app):
    text = app.texts["Аналитика"]
    for ch in "https://x.ru":
        text.insert("insert", ch)
    assert text.get("1.0", "end").strip() == "https://x.ru"


def test_delete_selection(app):
    text = app.texts["Аналитика"]
    text.insert("1.0", "abc")
    app.root.update()
    text.tag_add("sel", "1.0", "1.1")
    app._delete_selection(text)
    assert text.get("1.0", "end").strip() == "bc"


def test_icon_file_exists():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "icon.ico")
    assert os.path.isfile(path)
    assert os.path.getsize(path) > 1000


def test_collect_respects_line_section(app):
    """Раздел из строки 'URL ; раздел' важнее вкладки."""
    text = app.texts["Аналитика"]
    text.insert("1.0", "https://a.ru/1 ; Наука\nhttps://a.ru/2")
    items = app._collect()
    assert len(items) == 2
    assert items[0].section == "Наука"
    assert items[1].section == "Аналитика"


def test_state_file_in_temp(monkeypatch, tmp_path, root):
    """Состояние сохраняется в BASE_DIR (в exe — рядом с exe)."""
    from app import config
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))
    for child in root.winfo_children():
        child.destroy()
    a = gui.App(root)
    root.update()
    assert a.state_file.startswith(str(tmp_path))
    a.texts["Аналитика"].insert("1.0", "https://state.ru/1")
    a._save_state_now()
    import json
    data = json.load(open(a.state_file, encoding="utf-8"))
    assert "https://state.ru/1" in data["tabs"]["Аналитика"]
