"""Тесты переключения вкладок и связанных пользовательских сценариев.

Регресс 1.5.3: клик по вкладке со ссылками прятал все вкладки.
Причина: TabStrip передавал в команду имя со счётчиком («Интеграции (6)»),
а App._select_tab сравнивал его с ключами self.frames («Интеграции») —
совпадений не было, и все frame прятались.

Здесь проверяется реальный путь клика (обработчик TabStrip, а не только
_select_tab), нативные размеры/видимость поля и кнопок, а также сценарии
вокруг вкладок: «Очистить», сохранение/восстановление состояния,
добавление и удаление вкладок.
"""
import ctypes
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk

import pytest

import gui
from app import config, sections
from ui_theme import TabStrip


@pytest.fixture(autouse=True)
def isolated_sections(monkeypatch, tmp_path):
    monkeypatch.setattr(sections, "CONFIG_FILE", str(tmp_path / "sections.json"))


@pytest.fixture(autouse=True)
def no_drop_hook(monkeypatch):
    """windnd хранит хук в глобальных переменных модуля и после 199 созданных
    окон падает при импорте — в тестах перетаскивание не проверяем."""
    try:
        import windnd  # type: ignore[import-not-found]
    except ImportError:
        return
    monkeypatch.setattr(windnd, "hook_dropfiles", lambda *a, **k: None)


def _no_dialogs(monkeypatch):
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)


@pytest.fixture
def app(monkeypatch, tmp_path):
    state_file = str(tmp_path / ".newsgrab_state.json")
    original_init = gui.App.__init__
    monkeypatch.setattr(config, "BASE_DIR", str(tmp_path))
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Нет графической среды для Tk")
    root.geometry("1000x700")
    _no_dialogs(monkeypatch)

    def init_with_state(self, master):
        original_init(self, master)
        self.state_file = state_file

    monkeypatch.setattr(gui.App, "__init__", init_with_state)
    a = gui.App(root)
    for text in a.texts.values():
        text.delete("1.0", "end")
    a._update_counters()
    a.state_file = state_file
    root.update()
    yield a, root, state_file
    try:
        children = list(root.children.values())
    except tk.TclError:
        return
    try:
        for child in children:
            child.destroy()
        root.destroy()
    except tk.TclError:
        pass


def _click_tab(app_obj, section: str) -> None:
    """Клик мышью по плашке вкладки — тем же путём, что и у пользователя."""
    boxes = app_obj.tab_strip._boxes
    item = next(b for b in boxes if TabStrip._strip_counter(b[0]) == section)
    _, x1, y1, x2, y2 = item
    app_obj.tab_strip._on_click(type("E", (), {"x": (x1 + x2) // 2,
                                               "y": (y1 + y2) // 2})())


def _native_visible(widget) -> bool:
    """Реально ли окно виджетов видно на уровне Win32 (как видит пользователь)."""
    try:
        user32 = ctypes.windll.user32
        return bool(user32.IsWindowVisible(int(widget.winfo_id())))
    except Exception:  # noqa: BLE001 — не Windows
        return bool(widget.winfo_ismapped())


def _native_size(widget):
    try:
        user32 = ctypes.windll.user32
        from ctypes import wintypes

        r = wintypes.RECT()
        user32.GetWindowRect(int(widget.winfo_id()), ctypes.byref(r))
        return (r.right - r.left, r.bottom - r.top)
    except Exception:  # noqa: BLE001
        return (widget.winfo_width(), widget.winfo_height())


# ---------- 1. главный регресс: клик по вкладке со ссылками ----------
def test_click_tab_with_links_shows_its_field(app):
    a, root, _ = app
    a._select_tab("Аналитика")
    root.update()
    a.texts["Интеграции"].insert("1.0", "https://a.ru/1\nhttps://a.ru/2")
    a._update_counters()
    root.update()
    assert a.tab_strip._items[1] == "Интеграции (2)", a.tab_strip._items

    _click_tab(a, "Интеграции")
    root.update()

    assert a._current_section() == "Интеграции"
    assert a.frames["Интеграции"].winfo_ismapped()
    text = a.texts["Интеграции"]
    assert text.winfo_ismapped()
    assert _native_visible(text)
    assert text.winfo_width() > 100 and text.winfo_height() > 50
    assert text.get("1.0", "end").strip() == "https://a.ru/1\nhttps://a.ru/2"


def test_click_every_tab_with_counters(app):
    a, root, _ = app
    a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1\nhttps://i.ru/2")
    a.texts["Наука"].insert("1.0", "https://n.ru/1\nhttps://n.ru/2\nhttps://n.ru/3")
    root.update()
    for section in ("Интеграции", "Наука", "Аналитика", "Страны СНГ", "Интеграции"):
        _click_tab(a, section)
        root.update()
        assert a._current_section() == section, section
        assert a.frames[section].winfo_ismapped(), section
        assert a.texts[section].winfo_ismapped(), section
        assert _native_visible(a.texts[section]), section
        w, h = _native_size(a.texts[section])
        assert w > 100 and h > 50, (section, w, h)


def test_click_shows_buttons_and_card(app):
    """Кнопки «Загрузить файл…» и «Очистить» в активной вкладке видны."""
    a, root, _ = app
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1")
    root.update()
    _click_tab(a, "Интеграции")
    root.update()
    frame = a.frames["Интеграции"]
    bar = frame.winfo_children()[0]
    buttons = [w for w in bar.winfo_children() if isinstance(w, tk.Canvas)]
    texts = [b.cget("text") for b in buttons]
    assert "Загрузить файл…" in texts
    assert "Очистить" in texts
    for b in buttons:
        assert b.winfo_ismapped()
        assert _native_visible(b)
        assert b.winfo_width() > 50 and b.winfo_height() > 20


def test_click_selected_tab_again_keeps_content(app):
    """Повторный клик по уже выбранной вкладке не прячет её содержимое."""
    a, root, _ = app
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1")
    root.update()
    _click_tab(a, "Интеграции")
    root.update()
    _click_tab(a, "Интеграции")
    root.update()
    assert a.frames["Интеграции"].winfo_ismapped()
    assert _native_visible(a.texts["Интеграции"])
    assert a.texts["Интеграции"].get("1.0", "end").strip() == "https://i.ru/1"


def test_select_tab_accepts_name_with_counter(app):
    """_select_tab понимает и имя со счётчиком (старые вызовы/клики)."""
    a, root, _ = app
    a.texts["Наука"].insert("1.0", "https://n.ru/1")
    root.update()
    a._select_tab("Наука (1)")
    root.update()
    assert a._current_section() == "Наука"
    assert a.frames["Наука"].winfo_ismapped()
    assert _native_visible(a.texts["Наука"])


def test_select_unknown_section_keeps_something_visible(app):
    a, root, _ = app
    _click_tab(a, "Интеграции")
    root.update()
    a._select_tab("Несуществующий раздел")
    root.update()
    assert any(f.winfo_ismapped() for f in a.frames.values())
    assert a.frames[a._current_section()].winfo_ismapped()


# ---------- 2. «Очистить» в активной вкладке ----------
def test_clear_after_click_keeps_tab_visible(app):
    """После «Очистить» активная вкладка остаётся на месте, кнопки видны."""
    a, root, _ = app
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1\nhttps://i.ru/2")
    a._update_counters()
    root.update()
    _click_tab(a, "Интеграции")
    root.update()
    a._clear("Интеграции")
    root.update()
    assert a.texts["Интеграции"].get("1.0", "end").strip() == ""
    assert a.frames["Интеграции"].winfo_ismapped()
    assert _native_visible(a.texts["Интеграции"])
    assert a.tab_strip._items[1] == "Интеграции"


def test_clear_saves_empty_state_after_close(app):
    """«Очистить» + закрытие: в файл состояния пишутся актуальные данные."""
    a, root, state_file = app
    a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1")
    root.update()
    a._select_tab("Аналитика")
    a._clear("Аналитика")
    a._on_close()
    data = json.load(open(state_file, encoding="utf-8"))
    assert data["tabs"]["Аналитика"] == ""
    assert data["tabs"]["Интеграции"] == "https://i.ru/1"


def _new_root(size="1000x700"):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Нет графической среды для Tk")
    root.geometry(size)
    return root


def _destroy_root(root):
    try:
        for child in root.winfo_children():
            child.destroy()
        root.destroy()
    except tk.TclError:
        pass


def _app_with_state(monkeypatch, state_file):
    """App, который читает и пишет состояние в указанный файл (как пользователь)."""
    _no_dialogs(monkeypatch)
    # App хранит путь к состоянию в config.BASE_DIR — подменяем именно её
    monkeypatch.setattr(config, "BASE_DIR", os.path.dirname(state_file))
    return gui.App


def _reset_default_root_after_test():
    """Tk не поддерживает два корня в одном процессе: после теста, где корень
    уже уничтожен вручную, сбрасываем _default_root, чтобы следующий tk.Tk()
    снова заработал."""
    if tk._default_root is not None:
        try:
            if not tk._default_root.winfo_exists():
                tk._default_root = None
        except tk.TclError:
            tk._default_root = None


@pytest.fixture(autouse=True)
def _reset_tk_after_test():
    yield
    _reset_default_root_after_test()


def test_clear_tab_survives_restart(monkeypatch, tmp_path):
    """После перезапуска очищенная вкладка пустая, остальные — на месте."""
    state_file = str(tmp_path / ".newsgrab_state.json")
    app_cls = _app_with_state(monkeypatch, state_file)
    r1 = _new_root()
    try:
        a = app_cls(r1)
        for t in a.texts.values():
            t.delete("1.0", "end")
        a._select_tab("Аналитика")
        a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
        a.texts["Интеграции"].insert("1.0", "https://i.ru/1")
        r1.update()
        a._select_tab("Аналитика")
        a._clear("Аналитика")
        r1.update()
        assert a.texts["Интеграции"].get("1.0", "end").strip() == "https://i.ru/1"
        a._on_close()
        saved = json.load(open(state_file, encoding="utf-8"))
        assert saved["tabs"]["Аналитика"] == "", saved
        assert saved["tabs"]["Интеграции"] == "https://i.ru/1", saved
    finally:
        _destroy_root(r1)

    r2 = _new_root()
    try:
        b = app_cls(r2)
        r2.update()
        assert b.texts["Аналитика"].get("1.0", "end").strip() == ""
        assert b.texts["Интеграции"].get("1.0", "end").strip() == "https://i.ru/1", (
            saved, {s: t.get("1.0", "end").strip() for s, t in b.texts.items()})
        _click_tab(b, "Интеграции")
        r2.update()
        assert b.frames["Интеграции"].winfo_ismapped()
        assert _native_visible(b.texts["Интеграции"])
    finally:
        _destroy_root(r2)


# ---------- 3. добавление/удаление вкладок при непустых ссылках ----------
def test_add_tab_when_others_have_links(app):
    a, root, _ = app
    a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    root.update()
    name = a.add_tab("Спорт")
    root.update()
    assert name == "Спорт"
    assert a._current_section() == "Спорт"
    assert a.frames["Спорт"].winfo_ismapped()
    assert _native_visible(a.texts["Спорт"])
    assert a.tab_strip._items == ["Аналитика (1)", "Интеграции", "Страны СНГ",
                                  "Наука", "Спорт"]


def test_add_tab_with_name_collision(app):
    """Существующий раздел не дублируется — просто открывается его вкладка."""
    a, root, _ = app
    a.texts["Интеграции"].insert("1.0", "https://i.ru/1")
    root.update()
    name = a.add_tab("интеграции")
    root.update()
    assert name == "Интеграции"
    assert list(a.texts).count("Интеграции") == 1
    assert a._current_section() == "Интеграции"
    assert a.frames["Интеграции"].winfo_ismapped()
    assert _native_visible(a.texts["Интеграции"])


def test_add_tab_bad_name_rejected(app, monkeypatch):
    a, root, _ = app
    errors = []
    monkeypatch.setattr(gui.messagebox, "showerror",
                        lambda *args, **k: errors.append(args))
    assert a.add_tab("   ") is None
    assert errors
    assert len(a.texts) == 4


def test_remove_custom_tab_when_selected(app):
    a, root, _ = app
    a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
    a.add_tab("Спорт")
    a.texts["Спорт"].insert("1.0", "https://s.ru/1")
    root.update()
    assert a._current_section() == "Спорт"
    assert a.remove_tab("Спорт") is True
    root.update()
    assert "Спорт" not in a.texts
    remaining = a._current_section()
    assert remaining in a.texts
    assert a.frames[remaining].winfo_ismapped()
    assert _native_visible(a.texts[remaining])
    _click_tab(a, "Интеграции")
    root.update()
    assert a.frames["Интеграции"].winfo_ismapped()


def test_remove_custom_tab_restores_click_switching(app):
    """После удаления пользовательской вкладки клики по остальным работают."""
    a, root, _ = app
    a.texts["Наука"].insert("1.0", "https://n.ru/1")
    a.add_tab("Спорт")
    root.update()
    a.remove_tab("Спорт")
    root.update()
    for section in ("Наука", "Интеграции", "Аналитика"):
        _click_tab(a, section)
        root.update()
        assert a._current_section() == section
        assert a.frames[section].winfo_ismapped()
        assert _native_visible(a.texts[section])


def test_standard_tab_still_not_removable(app):
    a, root, _ = app
    assert a.remove_tab("Наука") is False
    assert "Наука" in a.texts


# ---------- 4. сценарий целиком ----------
def test_full_user_flow_click_clear_restart(monkeypatch, tmp_path):
    """Клик по вкладке → «Очистить» → закрытие → перезапуск → клики."""
    state_file = str(tmp_path / ".newsgrab_state.json")
    app_cls = _app_with_state(monkeypatch, state_file)
    r1 = _new_root()
    try:
        a = app_cls(r1)
        for t in a.texts.values():
            t.delete("1.0", "end")
        a._select_tab("Аналитика")
        a.texts["Аналитика"].insert("1.0", "https://a.ru/1")
        a.texts["Интеграции"].insert("1.0", "https://i.ru/1\nhttps://i.ru/2")
        a._update_counters()
        r1.update()
        _click_tab(a, "Интеграции")
        r1.update()
        assert _native_visible(a.texts["Интеграции"])
        a._clear("Интеграции")
        r1.update()
        assert a.texts["Интеграции"].get("1.0", "end").strip() == ""
        assert _native_visible(a.texts["Интеграции"])
        a._select_tab("Аналитика")
        a._on_close()
    finally:
        _destroy_root(r1)

    r2 = _new_root()
    try:
        b = app_cls(r2)
        r2.update()
        assert b.texts["Интеграции"].get("1.0", "end").strip() == ""
        assert b.texts["Аналитика"].get("1.0", "end").strip() == "https://a.ru/1", (
            state_file,
            open(state_file, encoding="utf-8").read() if os.path.exists(state_file) else "нет файла",
            {s: t.get("1.0", "end").strip() for s, t in b.texts.items()},
        )
        _click_tab(b, "Интеграции")
        r2.update()
        assert _native_visible(b.texts["Интеграции"])
        _click_tab(b, "Аналитика")
        r2.update()
        assert _native_visible(b.texts["Аналитика"])
        b._on_close()
    finally:
        _destroy_root(r2)


# ---------- 5. TabStrip: имена со счётчиком ----------
def test_tab_strip_strips_counter():
    assert TabStrip._strip_counter("Интеграции (6)") == "Интеграции"
    assert TabStrip._strip_counter("Интеграции") == "Интеграции"
    assert TabStrip._strip_counter("Страны СНГ") == "Страны СНГ"
    assert TabStrip._strip_counter("Новый раздел (12)") == "Новый раздел"
    assert TabStrip._strip_counter("Скобка (не счётчик)") == "Скобка"
    assert TabStrip._strip_counter(None) is None


def test_tab_strip_click_gives_clean_name():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Нет графической среды для Tk")
    root.geometry("800x400")
    got = []

    def record(name):
        got.append(name)

    strip = TabStrip(root, command=record)
    try:
        strip.pack(fill="x")
        strip.set_items(["Аналитика (1)", "Интеграции (6)", "Наука"])
        root.update()
        boxes = strip._boxes
        _, x1, y1, x2, y2 = boxes[1]
        strip._on_click(type("E", (), {"x": (x1 + x2) // 2,
                                       "y": (y1 + y2) // 2})())
        assert got == ["Интеграции"]
        assert strip.selection() == "Интеграции"
        # клик по выбранной вкладке тоже даёт чистое имя (содержимое не пропадёт)
        got.clear()
        strip._on_click(type("E", (), {"x": (x1 + x2) // 2,
                                       "y": (y1 + y2) // 2})())
        assert got == ["Интеграции"]
    finally:
        root.destroy()
