"""Графическое окно NewsGrab: вкладки-разделы для ссылок."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import warnings
import webbrowser
from datetime import datetime
from tkinter import filedialog, messagebox, simpledialog, ttk

warnings.filterwarnings("ignore", message=".*doesn't match a supported version.*")

import ui_theme
from app import config, docx_builder, history, merger, saver, sections, updater
from app.pipeline import process_items
from app.sections import SECTIONS
from app.sources import LinkItem, read_links
from app.version import __version__

TITLE = "NewsGrab — сбор новостей"
VERSION = __version__
PAD = 14

# ---------- тема: крупные кнопки, крупные шрифты, ясные цвета ----------
FONT_UI = ui_theme.FONT_UI
FONT_SMALL = ui_theme.FONT_SMALL
FONT_TITLE = ui_theme.FONT_TITLE
FONT_TEXT = ui_theme.FONT_TEXT
FONT_LOG = ui_theme.FONT_LOG
FONT_FOOTER = ui_theme.FONT_FOOTER
FONT_TAB = ui_theme.FONT_TAB

BG = ui_theme.BG
CARD = ui_theme.CARD
BORDER = ui_theme.BORDER
TEXT = ui_theme.TEXT
MUTED = ui_theme.MUTED
ACCENT = ui_theme.ACCENT
DANGER = ui_theme.DANGER
OK = ui_theme.OK
WARN = ui_theme.WARN
RoundButton = ui_theme.RoundButton
RoundFrame = ui_theme.RoundFrame


def _screen_height() -> int:
    """Высота рабочего стола без панели задач (px)."""
    try:
        import ctypes
        return ctypes.windll.user32.GetSystemMetrics(1)  # SM_CYFULLSCREEN
    except Exception:  # noqa: BLE001 — не Windows или нет ctypes
        return 900


def _key(name: str) -> str:
    """Ключ сравнения названий разделов без учёта регистра и лишних пробелов."""
    return " ".join((name or "").split()).lower()


def _configure_style(root: tk.Tk) -> tk.ttk.Style:
    """Скруглённые вкладки, поля и прокрутка — из общей темы."""
    return ui_theme.install_styles(root)


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(TITLE)
        # окно не должно быть выше экрана, иначе нижняя панель уходит за край
        width = 1080
        height = max(560, min(780, _screen_height() - 80))
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(820, 520)
        self.style = _configure_style(self.root)
        self._bg_color = BG

        icon_path = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(
            os.path.abspath(__file__))), "icon.ico")
        if os.path.isfile(icon_path):
            try:
                self.root.iconbitmap(default=icon_path)
            except tk.TclError:
                pass

        self.texts: dict[str, tk.Text] = {}
        self.frames: dict[str, ttk.Frame] = {}
        self.counters: dict[str, ttk.Label] = {}
        self.links: list[tuple[str, str, tk.Label]] = []
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.last_out_dir = ""
        # последний обработанный день: после перезапуска (в т.ч. после
        # автообновления) объединение и .doc работают с тем же днём, пока он есть
        saved_day = history.last_day()
        if saved_day:
            candidate = os.path.join(config.OUTPUT_DIR, saved_day)
            if os.path.isdir(candidate):
                self.last_out_dir = candidate
        self._checked_update: str | None = None

        self.state_file = os.path.join(config.BASE_DIR, ".newsgrab_state.json")
        self._save_job: str | None = None

        self._build_ui()
        self._restore_state()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._drain_log)

    # ---------- интерфейс ----------
    def _build_ui(self) -> None:
        # нижняя панель: копирайт со ссылками (создаём ДО остального)
        footer = ttk.Frame(self.root, padding=(PAD, 6, PAD, 6))
        footer.pack(side="bottom", fill="x")
        ttk.Separator(self.root, orient="horizontal").pack(side="bottom", fill="x")

        self._link_label(footer, "© 2026 NewsGrab", None, MUTED)
        self._link_label(footer, " · skysmoker", "https://github.com/skysmoker/",
                         ACCENT, underline=True)
        self._link_label(footer, " · Telegram @SkySmoker", "https://t.me/WeForget",
                         ACCENT, underline=True)
        self._link_label(footer, " · MIT License", None, MUTED)
        self._link_label(footer, f" · версия {VERSION}", None, "#8a93a6")
        RoundButton(footer, text="Проверить обновления",
                   command=self._check_updates).pack(side="right")

        # журнал и панель действий
        self._build_log()

        head = ttk.Frame(self.root, padding=(PAD, PAD, PAD, 6))
        head.pack(fill="x")
        ttk.Label(head, text="NewsGrab", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="   ссылки по одной на строку, в нужной вкладке-разделе",
                  style="Muted.TLabel").pack(side="left")
        # управление вкладками-разделами: новые разделы добавляет пользователь
        self.remove_tab_btn = RoundButton(head, text="Удалить вкладку",
                                         kind="danger",
                                         command=self._remove_current_tab)
        self.remove_tab_btn.pack(side="right")
        RoundButton(head, text="Добавить вкладку",
                   command=self._add_tab_dialog).pack(side="right", padx=(0, 8))

        self.tab_strip = ui_theme.TabStrip(self.root, command=self._on_tab_clicked)
        self.tab_strip.pack(fill="x", padx=PAD, pady=(0, 6))

        # контейнер, в котором показывается поле активного раздела
        self.tab_area = ttk.Frame(self.root)
        self.tab_area.pack(fill="both", expand=True, padx=PAD, pady=(0, 8))

        for section in sections.all_sections():
            self._add_tab(section)

        first = next(iter(self.texts), None)
        if first:
            self._select_tab(first)

        self._build_actions()
        self._update_counters()

    def _build_log(self) -> None:
        # карточка со скруглёнными углами
        log_card = RoundFrame(self.root, height=150)
        log_card.pack(fill="both", expand=False, padx=PAD, pady=(0, 6))
        log_frame = log_card.body

        # кнопки журнала — в строке заголовка карточки, чтобы не занимать высоту
        head = ttk.Frame(log_frame, style="Card.TFrame")
        head.pack(fill="x", pady=(0, 6))
        ttk.Label(head, text="Журнал", style="CardMuted.TLabel").pack(side="left")
        ttk.Label(head, text="  · скачанные статьи остаются в папке результатов",
                  style="CardMuted.TLabel").pack(side="left")
        RoundButton(head, text="Очистить журнал", kind="normal", bg=CARD,
                    command=self._clear_log).pack(side="right")
        RoundButton(head, text="Скопировать журнал", kind="normal", bg=CARD,
                    command=self._copy_log).pack(side="right", padx=(0, 8))

        body = ttk.Frame(log_frame, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        self.log = tk.Text(body, height=3, wrap="word", state="disabled",
                           font=FONT_LOG, background=CARD, foreground=TEXT,
                           relief="flat", padx=8, pady=4, bd=0)
        log_scroll = ttk.Scrollbar(body, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("ok", foreground=OK)
        self.log.tag_configure("warn", foreground=WARN)
        self.log.tag_configure("error", foreground=DANGER)
        self.log.tag_configure("info", foreground=MUTED)

    def _build_actions(self) -> None:
        options = ttk.Frame(self.root, padding=(PAD, 0, PAD, 2))
        options.pack(fill="x")
        self.skip_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="Пропускать уже скачанные ссылки",
                        variable=self.skip_var).pack(side="left")
        # по умолчанию ссылки остаются во вкладках — так надёжнее
        self.clear_after_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text="Очистить вкладки после успешной обработки",
                        variable=self.clear_after_var).pack(side="left", padx=(20, 0))

        actions = ttk.Frame(self.root, padding=(PAD, 6, PAD, 4))
        actions.pack(fill="x")
        self.run_btn = RoundButton(actions, text="Обработать все вкладки",
                                  kind="accent", command=self._run)
        self.run_btn.pack(side="left")
        RoundButton(actions, text="Открыть папку результатов",
                   command=self._open_output).pack(side="left", padx=(10, 0))
        RoundButton(actions, text="Объединить разделы",
                   command=self._merge).pack(side="left", padx=(10, 0))
        RoundButton(actions, text="Собрать .doc-файл",
                    command=self._build_doc).pack(side="left", padx=(10, 0))
        RoundButton(actions, text="Очистить архив", kind="danger",
                   command=self._clear_archive).pack(side="left", padx=(10, 0))
        self.progress = ttk.Progressbar(actions, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(16, 0))

    def _add_tab(self, section: str) -> ttk.Frame:
        """Создаёт вкладку-раздел с полем ссылок и счётчиком."""
        frame = ttk.Frame(self.tab_area)

        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 8))
        RoundButton(bar, text="Загрузить файл…",
                    command=lambda s=section: self._load_file(s)).pack(side="left")
        RoundButton(bar, text="Очистить",
                    command=lambda s=section: self._clear(s)).pack(side="left", padx=(8, 0))
        counter = ttk.Label(bar, text="", style="Muted.TLabel")
        counter.pack(side="right")

        # поле ссылок — карточка со скруглёнными углами
        card = RoundFrame(frame, radius=12, padding=10)
        card.pack(fill="both", expand=True)
        inner = card.body
        text = tk.Text(inner, wrap="none", undo=True, font=FONT_TEXT,
                       height=4, background=CARD, foreground=TEXT, relief="flat",
                       borderwidth=0, highlightthickness=0, padx=8, pady=6,
                       insertwidth=2)
        scroll = ttk.Scrollbar(inner, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.bind("<KeyRelease>", lambda _e: self._on_text_change())
        self._bind_text_shortcuts(text)
        self._enable_drop(text, section)
        self.texts[section] = text
        self.frames[section] = frame
        self.counters[section] = counter
        return frame

    # ---------- переключение вкладок ----------
    def _select_tab(self, section: str) -> None:
        """Показывает поле выбранного раздела."""
        section = ui_theme.TabStrip._strip_counter(section) or section
        if section not in self.frames:
            # имя могло прийти со счётчиком или устаревшим разделом
            section = self._current_section() or next(iter(self.frames), "")
        for name, frame in self.frames.items():
            if name == section:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self.tab_strip.select(section)
        self._update_remove_button()

    def _on_tab_clicked(self, section: str) -> None:
        self._select_tab(section)

    def _remove_tab(self, section: str) -> None:
        frame = self.frames.pop(section, None)
        self.texts.pop(section, None)
        self.counters.pop(section, None)
        if frame is not None:
            frame.destroy()
        remaining = list(self.texts.keys())
        self.tab_strip.set_items(remaining)
        if remaining:
            self._select_tab(self.tab_strip.selection() or remaining[0])

    def _link_label(self, parent, text: str, url: str | None, color: str,
                    underline: bool = False) -> None:
        """Подпись; если задан url — кликабельная гиперссылка в браузере."""
        label = tk.Label(parent, text=text, fg=color, bg=BG, font=FONT_FOOTER,
                         cursor="hand2" if url else "")
        if url:
            label.bind("<Button-1>", lambda _e, u=url: self._open_url(u))
            label.bind("<Enter>", lambda _e, w=label: w.configure(fg="#1d4ed8"))
            label.bind("<Leave>", lambda _e, w=label, c=color: w.configure(fg=c))
        label.pack(side="left")
        if url:
            self.links.append((text, url, label))

    @staticmethod
    def _open_url(url: str) -> None:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 — нет браузера по умолчанию
            pass

    # ---------- вкладки-разделы ----------
    def _current_section(self) -> str | None:
        return self.tab_strip.selection()

    def _add_tab_dialog(self) -> None:
        """Спрашивает название и создаёт новую вкладку-раздел.

        Своё окно вместо simpledialog: он не работает с кириллицей и
        возвращается в цикле, если ввод не удалось прочитать.
        """
        dialog = tk.Toplevel(self.root)
        dialog.title("Новая вкладка-раздел")
        dialog.configure(bg=BG)
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        body = ttk.Frame(dialog, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Название раздела",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(body, text="Так же будет называться папка со статьями.",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

        entry = tk.Entry(body, font=("Segoe UI", 12), width=34,
                         relief="solid", borderwidth=1, bg=CARD)
        entry.pack(fill="x", ipady=6)
        entry.focus_set()
        # вставка из буфера: без горячих клавиш по умолчанию Tk она не работает
        def paste(_event=None) -> str:
            try:
                entry.insert("insert", self.root.clipboard_get())
            except tk.TclError:
                pass
            return "break"

        entry.bind("<Control-v>", paste)
        entry.bind("<Control-V>", paste)
        entry.bind("<Shift-Insert>", paste)

        hint = ttk.Label(body, text="", foreground=DANGER, style="TLabel")
        hint.pack(anchor="w", pady=(6, 0))

        result: dict[str, str | None] = {"name": None}

        def on_ok(_event=None) -> None:
            raw = entry.get()
            cleaned = sections.clean_section_name(raw)
            if not cleaned:
                if not raw.strip():
                    hint.configure(text="Введите название.")
                else:
                    hint.configure(text="Название содержит недопустимые символы.")
                return
            result["name"] = cleaned
            dialog.destroy()

        def on_cancel(_event=None) -> None:
            dialog.destroy()

        buttons = ttk.Frame(body)
        buttons.pack(fill="x", pady=(14, 0))
        RoundButton(buttons, text="Добавить", kind="accent", bg=BG,
                    command=on_ok).pack(side="right")
        RoundButton(buttons, text="Отмена", bg=BG,
                    command=on_cancel).pack(side="right", padx=(0, 8))
        entry.bind("<Return>", on_ok)
        entry.bind("<Escape>", on_cancel)
        dialog.bind("<Escape>", on_cancel)

        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 3
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.wait_window()

        if result["name"]:
            self.add_tab(result["name"])

    def add_tab(self, name: str) -> str | None:
        """Добавляет вкладку; возвращает итоговое название или None."""
        cleaned = sections.clean_section_name(name)
        if not cleaned:
            messagebox.showerror(
                "Новая вкладка",
                "Название пустое или содержит недопустимые символы.\n"
                "Введите название обычными буквами.")
            return None
        existing = sections.normalize_section(cleaned)
        if existing:
            if existing in self.texts:
                # раздел уже есть — просто переходим на его вкладку
                self._select_tab(existing)
                self._log(f"Раздел «{existing}» уже существует", "info")
                return existing
            cleaned = existing
        else:
            cleaned = sections.add_custom(cleaned)
        self._add_tab(cleaned)
        self.tab_strip.set_items(list(self.texts.keys()), cleaned)
        self._select_tab(cleaned)
        self._update_counters()
        self._log(f"Добавлена вкладка «{cleaned}»", "info")
        return cleaned

    def _remove_current_tab(self) -> None:
        section = self._current_section()
        if section:
            self.remove_tab(section)

    def remove_tab(self, section: str) -> bool:
        """Удаляет вкладку-раздел. Скачанные статьи на диске остаются."""
        if _key(section) in {_key(s) for s in SECTIONS}:
            messagebox.showinfo(
                "Удалить вкладку",
                f"«{section}» — стандартный раздел, его удалить нельзя.\n"
                "Можно удалить только вкладки, добавленные вами.")
            return False
        if len(self.texts) <= 1:
            messagebox.showinfo("Удалить вкладку", "Последнюю вкладку удалить нельзя.")
            return False
        content = self.texts.get(section)
        if content is not None and content.get("1.0", "end").strip():
            answer = messagebox.askyesno(
                "Удалить вкладку",
                f"Во вкладке «{section}» есть необработанные ссылки.\n"
                "Удалить вкладку вместе с ними?", icon="warning", default="no")
            if not answer:
                return False
        self._remove_tab(section)
        sections.remove_custom(section)
        self._update_counters()
        self._on_text_change()
        self._log(f"Удалена вкладка «{section}»", "info")
        return True

    def _update_counters(self) -> None:
        total = 0
        labels: list[str] = []
        for section, text in self.texts.items():
            count = sum(1 for line in text.get("1.0", "end").splitlines()
                        if line.strip() and not line.strip().startswith("#"))
            total += count
            suffix = f" ({count})" if count else ""
            labels.append(f"{section}{suffix}")
            counter = self.counters.get(section)
            if counter is not None:
                counter.configure(text=f"Ссылок: {count}" if count else "Ссылок нет")
        self.tab_strip.set_items(labels)
        self.run_btn.configure(
            text=f"Обработать все вкладки ({total})" if total
            else "Обработать все вкладки")
        self._update_remove_button()

    def _update_remove_button(self) -> None:
        section = self._current_section()
        removable = bool(section) and _key(section) not in {_key(s) for s in SECTIONS}
        self.remove_tab_btn.configure(state="normal" if removable else "disabled")

    def _load_file(self, section: str) -> None:
        path = filedialog.askopenfilename(
            title=f"Файл со ссылками для «{section}»",
            filetypes=[("Списки ссылок", "*.txt *.csv *.xlsx"),
                       ("Текст", "*.txt"), ("CSV", "*.csv"), ("Excel", "*.xlsx"),
                       ("Все файлы", "*.*")],
        )
        if not path:
            return
        try:
            items = read_links(path, default_section=section)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Ошибка", str(exc))
            return

        # раздел из файла важнее вкладки, если указан явно
        grouped: dict[str, list[LinkItem]] = {}
        for item in items:
            grouped.setdefault(item.section or section, []).append(item)

        for target_section, group in grouped.items():
            text = self.texts.get(target_section)
            if text is None:
                continue
            existing = text.get("1.0", "end").strip()
            lines = [item.url for item in group]
            text.insert("end", ("\n" if existing else "") + "\n".join(lines))
        self._update_counters()
        self._log(f"Загружено из {os.path.basename(path)}: {len(items)} ссылок", "info")

    def _clear(self, section: str) -> None:
        self.texts[section].delete("1.0", "end")
        self._on_text_change()

    # ---------- буфер обмена: вставка, копирование, контекстное меню ----------
    def _bind_text_shortcuts(self, text: tk.Text) -> None:
        """Явные горячие клавиши — не полагаемся на встроенные биндинги Tk."""
        text.bind("<Control-v>", self._paste)
        text.bind("<Control-V>", self._paste)
        text.bind("<Shift-Insert>", self._paste)
        text.bind("<Control-c>", lambda _e: self._copy(text))
        text.bind("<Control-C>", lambda _e: self._copy(text))
        text.bind("<Control-x>", lambda e: self._on_text_event(e))
        text.bind("<Control-X>", lambda e: self._on_text_event(e))
        text.bind("<Control-a>", lambda e: self._on_text_event(e))
        text.bind("<Control-A>", lambda e: self._on_text_event(e))
        text.bind("<Delete>", lambda _e: self._delete_selection(text))
        text.bind("<BackSpace>", lambda _e: self._delete_selection(text))
        text.bind("<Button-3>", lambda e, t=text: self._show_menu(e, t))
        text.bind("<Key>", self._on_text_key, add="+")
        # реальные клавиатурные события на Windows (есть keycode и state)
        text.bind("<KeyPress>", self._on_text_event, add="+")

    def _paste(self, event=None) -> str:
        """Вставляет текст из буфера обмена (Ctrl+V)."""
        widget = event.widget if event is not None else self.root.focus_get()
        self._paste_text(widget)
        return "break"

    def _paste_text(self, widget: tk.Text) -> None:
        try:
            data = widget.clipboard_get()
        except tk.TclError:
            return
        try:
            widget.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        widget.insert("insert", data)
        widget.see("insert")
        self._on_text_change()

    def _copy(self, text: tk.Text) -> str:
        try:
            data = text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.root.clipboard_clear()
        self.root.clipboard_append(data)
        return "break"

    def _cut(self, text: tk.Text) -> str:
        try:
            data = text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.root.clipboard_clear()
        self.root.clipboard_append(data)
        text.delete("sel.first", "sel.last")
        self._on_text_change()
        return "break"

    def _select_all(self, text: tk.Text) -> str:
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", "1.0", "end-1c")
        text.mark_set("insert", "end-1c")
        text.see("insert")
        return "break"

    def _delete_selection(self, text: tk.Text) -> str:
        try:
            text.delete("sel.first", "sel.last")
            self._on_text_change()
        except tk.TclError:
            pass
        return "break"

    # ---- универсальный обработчик: решает по keysym и state, не по регистру ----
    def _on_text_key(self, event) -> str | None:
        """Ctrl/Shift-комбинации над полем ввода ссылок."""
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        key = (event.keysym or "").lower()
        widget = event.widget

        if ctrl and key in ("v", "insert"):
            self._paste_text(widget)
            return "break"
        if ctrl and key == "c":
            return self._copy(widget)
        if ctrl and key == "x":
            return self._cut(widget)
        if ctrl and key == "a":
            return self._select_all(widget)
        if shift and key == "insert":
            self._paste_text(widget)
            return "break"
        if key in ("delete", "backspace"):
            # если есть выделение — удаляем его, иначе обычное поведение
            try:
                widget.delete("sel.first", "sel.last")
                self._on_text_change()
                return "break"
            except tk.TclError:
                return None
        return None

    def _on_text_event(self, event) -> str | None:
        """Реальный ключ: определяем действие по keysym или по keycode+Ctrl."""
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        key = (event.keysym or "").lower()
        code = getattr(event, "keycode", 0)
        widget = event.widget

        if ctrl and (key in ("v", "insert") or code == 86):
            self._paste_text(widget)
            return "break"
        if ctrl and (key == "c" or code == 67):
            return self._copy(widget)
        if ctrl and (key == "x" or code == 88):
            return self._cut(widget)
        if ctrl and (key == "a" or code == 65):
            return self._select_all(widget)
        if shift and (key == "insert" or code == 45):
            self._paste_text(widget)
            return "break"
        if key in ("delete", "backspace"):
            try:
                widget.delete("sel.first", "sel.last")
                self._on_text_change()
                return "break"
            except tk.TclError:
                return None
        return None

    def _show_menu(self, event, text: tk.Text) -> None:
        """Контекстное меню по правой кнопке."""
        menu = tk.Menu(self.root, tearoff=0, font=FONT_UI)
        has_sel = False
        try:
            text.get("sel.first", "sel.last")
            has_sel = True
        except tk.TclError:
            pass
        menu.add_command(label="Вставить", command=lambda: self._paste_text(text))
        menu.add_command(label="Копировать", state="normal" if has_sel else "disabled",
                         command=lambda: self._copy(text))
        menu.add_command(label="Вырезать", state="normal" if has_sel else "disabled",
                         command=lambda: self._cut(text))
        menu.add_separator()
        menu.add_command(label="Выделить всё", command=lambda: self._select_all(text))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            # не оставляем меню в памяти (иначе накапливаются Tcl-команды)
            self.root.after(100, menu.destroy)

    # ---------- перетаскивание файлов ----------
    def _enable_drop(self, widget: tk.Text, section: str) -> None:
        """Принимает перетащенные .txt/.csv/.xlsx и вставляет ссылки в вкладку."""
        try:
            import windnd  # type: ignore[import-not-found]
        except ImportError:
            return
        windnd.hook_dropfiles(
            widget, func=lambda files, s=section: self._on_drop(files, s))

    def _on_drop(self, files, section: str) -> None:
        for raw in files:
            path = raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else str(raw)
            if not os.path.isfile(path):
                continue
            self._append_from_file(path, section)

    def _append_from_file(self, path: str, section: str) -> None:
        try:
            items = read_links(path, default_section=section)
        except (OSError, ValueError) as exc:
            self._log(f"Не удалось прочитать {os.path.basename(path)}: {exc}", "error")
            return
        grouped: dict[str, list[LinkItem]] = {}
        for item in items:
            grouped.setdefault(item.section or section, []).append(item)
        for target_section, group in grouped.items():
            text = self.texts.get(target_section)
            if text is None:
                continue
            existing = text.get("1.0", "end").strip()
            text.insert("end", ("\n" if existing else "") + "\n".join(i.url for i in group))
        self._on_text_change()
        self._log(f"Добавлено из {os.path.basename(path)}: {len(items)} ссылок", "info")

    # ---------- сохранение состояния ----------
    def _restore_state(self) -> None:
        try:
            with open(self.state_file, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        for section, content in (data.get("tabs") or {}).items():
            text = self.texts.get(section)
            if text is not None and content:
                text.insert("1.0", content)
        self._on_text_change()

    def _save_state(self) -> None:
        data = {"tabs": {s: t.get("1.0", "end").rstrip("\n")
                         for s, t in self.texts.items()}}
        try:
            with open(self.state_file, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
        except OSError:
            pass

    def _on_close(self) -> None:
        self._save_state()
        self.root.destroy()

    def _on_text_change(self) -> None:
        self._update_counters()
        self._schedule_save()

    def _schedule_save(self) -> None:
        """Автосохранение с задержкой, чтобы не писать файл на каждое нажатие."""
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(700, self._save_state_now)

    def _save_state_now(self) -> None:
        self._save_job = None
        self._save_state()

    # ---------- журнал ----------
    def _log(self, message: str, tag: str = "info") -> None:
        self.log_queue.put((message, tag))

    def _drain_log(self) -> None:
        while not self.log_queue.empty():
            message, tag = self.log_queue.get()
            self.log.configure(state="normal")
            self.log.insert("end", message + "\n", tag)
            self.log.see("end")
            self.log.configure(state="disabled")
        self.root.after(100, self._drain_log)

    def _clear_log(self) -> None:
        """Очищает окно журнала (скачанные статьи не затрагиваются)."""
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _copy_log(self) -> None:
        text = self.log.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    # ---------- запуск ----------
    def _collect(self) -> list[LinkItem]:
        items: list[LinkItem] = []
        from app.sources import URL_RE, parse_line
        for section, text in self.texts.items():
            for line in text.get("1.0", "end").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # поддерживаем "URL ; раздел" — раздел из строки важнее вкладки
                item = parse_line(line, default_section=section)
                if item is not None:
                    items.append(item)
                else:
                    match = URL_RE.search(line)
                    if match:
                        items.append(LinkItem(url=match.group(0).rstrip(",;"),
                                              section=section))
        return items

    def _run(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        items = self._collect()
        if not items:
            messagebox.showinfo("Нет ссылок", "Добавьте ссылки хотя бы в одну вкладку.")
            return

        out_dir = saver.build_output_dir(datetime.now())
        self.last_out_dir = out_dir
        self.progress.configure(maximum=len(items), value=0)
        self.run_btn.configure(state="disabled")
        self._log(f"Папка результата: {out_dir}", "info")
        self._log(f"Начинаю обработку: {len(items)} ссылок", "info")

        self.worker = threading.Thread(
            target=self._work,
            args=(items, out_dir, self.skip_var.get()),
            daemon=True,
        )
        self.worker.start()

    def _work(self, items: list[LinkItem], out_dir: str, skip_downloaded: bool) -> None:
        def on_progress(index: int, total: int, item: LinkItem) -> None:
            self._log(f"[{index}/{total}] {item.section} · {item.url}", "info")
            self.root.after(0, lambda: self.progress.configure(value=index - 1))

        def on_result(summary: dict) -> None:
            if summary.get("skipped"):
                self._log("    пропущено (уже скачано ранее)", "info")
            elif summary["error"]:
                self._log(f"    ошибка: {summary['error']}", "error")
            elif summary["needs_manual_fix"]:
                self._log(f"    мало текста ({summary['chars']}), "
                          f"картинок: {summary['images']}", "warn")
            else:
                self._log(f"    ок ({summary['chars']} симв.), картинок: {summary['images']}",
                          "ok")

        try:
            result = process_items(items, out_dir, on_progress, on_result,
                                   skip_downloaded=skip_downloaded)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Сбой обработки: {exc}", "error")
            self.root.after(0, self._finish_error)
            return

        self.root.after(0, lambda: self._finish_ok(result))

    def _finish_ok(self, result) -> None:
        self.progress.configure(value=self.progress["maximum"])
        self.run_btn.configure(state="normal")
        self._log("", "info")
        skipped = len(result.skipped)
        self._log(f"Готово: ок {result.ok}, мало текста {result.short}, "
                  f"ошибок {result.failed}" + (f", пропущено {skipped}" if skipped else ""),
                  "ok")
        for item in getattr(result, "merged", []):
            self._log(f"Объединено — {item['section']}: {item['count']} статей "
                      f"-> merged/{os.path.basename(item['html'])}", "ok")
        # после обработки дня запоминаем его: «Объединить разделы» и
        # «Собрать .doc-файл» после перезапуска (и после автообновления)
        # работают с этим днём, а не с пустой сегодняшней папкой
        self._remember_day(self.last_out_dir)
        # ссылки на Word-документы в index.html появляются, если они уже собраны
        summaries = self._load_summaries(self.last_out_dir)
        if summaries and os.path.isdir(os.path.join(self.last_out_dir, saver.MERGED_FILE)):
            try:
                saver.write_index(summaries, self.last_out_dir)
            except Exception:  # noqa: BLE001 — сводка не должна ломать завершение
                pass
        self._save_state()
        self._log(f"Сводка: {result.index_path}", "info")
        messagebox.showinfo(
            "Готово",
            f"Скачано статей: {len(result.summaries)}\n"
            f"Ок: {result.ok}, мало текста: {result.short}, ошибок: {result.failed}\n"
            + (f"Пропущено (уже были): {skipped}\n" if skipped else "")
            + (f"Объединённых разделов: {len(getattr(result, 'merged', []))}\n"
               if getattr(result, "merged", []) else "")
            + f"\nСводка: {result.index_path}",
        )
        # очищаем вкладки только если всё успешно (нет ошибок) и галочка включена
        if self.clear_after_var.get():
            if result.failed == 0:
                for text in self.texts.values():
                    text.delete("1.0", "end")
                self._log("Вкладки очищены (все ссылки обработаны без ошибок)", "info")
            else:
                self._log(f"Вкладки не очищены: ошибок — {result.failed}. "
                          "Ошибочные ссылки можно исправить и повторить.", "warn")
        self._on_text_change()

    def _finish_error(self) -> None:
        self.run_btn.configure(state="normal")

    # ---------- объединение разделов ----------
    def _merge(self) -> None:
        """Собирает единые txt и html по каждому разделу за сегодня."""
        out_dir = self.last_out_dir or saver.build_output_dir(datetime.now())
        self.last_out_dir = out_dir
        self._remember_day(out_dir)
        try:
            results = merger.merge_all(out_dir)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Не удалось объединить: {exc}", "error")
            messagebox.showerror("Объединение", f"Ошибка: {exc}")
            return

        if not results:
            self._log(f"Объединять нечего: в {out_dir} нет скачанных статей", "warn")
            messagebox.showinfo(
                "Объединение",
                "В папке сегодняшнего дня пока нет статей.\n"
                "Сначала обработайте ссылки, затем нажмите «Объединить разделы».")
            return

        # index.html пересобираем, чтобы в нём были ссылки на объединённые файлы
        summaries = self._load_summaries(out_dir)
        if summaries:
            saver.write_index(summaries, out_dir)

        lines = [f"{r['section']}: {r['count']} статей" for r in results]
        for r in results:
            self._log(f"Объединено — {r['section']}: {r['count']} статей -> "
                      f"{os.path.relpath(r['html'], out_dir)}", "ok")
        messagebox.showinfo(
            "Объединение готово",
            "Созданы документы:\n" + "\n".join(lines)
            + f"\n\nПапка: {os.path.join(out_dir, 'merged')}")

    @staticmethod
    def _remember_day(out_dir: str) -> None:
        """Запоминает день в .newsgrab_history.json: после перезапуска (и после
        автообновления) объединение и .doc работают с тем же днём."""
        try:
            day = os.path.basename(os.path.normpath(out_dir))
            if day:
                history.remember_last_day(day)
        except Exception:  # noqa: BLE001 — не критично
            pass

    # ---------- Word-документ (.docx/.doc) ----------
    def _build_doc(self) -> None:
        """Собирает один Word-документ со всеми статьями дня (без картинок)."""
        out_dir = self.last_out_dir or saver.build_output_dir(datetime.now())
        self.last_out_dir = out_dir
        self._remember_day(out_dir)
        try:
            results = docx_builder.build_all(out_dir, target_dir=out_dir)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Не удалось собрать .doc-файл: {exc}", "error")
            messagebox.showerror("Собрать .doc-файл", f"Ошибка: {exc}")
            return

        if not results:
            self._log(f"Собирать нечего: в {out_dir} нет скачанных статей", "warn")
            messagebox.showinfo(
                "Собрать .doc-файл",
                "В папке сегодняшнего дня пока нет статей.\n"
                "Сначала обработайте ссылки, затем нажмите «Собрать .doc-файл».")
            return

        combined = next((r for r in results if r.get("kind") == "combined"), None)
        combined_doc = next((r for r in results if r.get("kind") == "combined_doc"), None)
        per_section = [r for r in results if r.get("kind") == "docx"]
        for r in results:
            kind = r.get("kind")
            if kind in ("combined", "combined_doc"):
                self._log(f"Word-документ: {r['count']} статей -> "
                          f"{os.path.relpath(r.get('docx') or r['doc'], out_dir)}", "ok")
            elif kind == "docx":
                self._log(f"Word-документ раздела «{r['section']}»: {r['count']} статей -> "
                          f"{os.path.relpath(r['docx'], out_dir)}", "ok")
            else:
                self._log(f"Копия для Word 97-2003 раздела «{r['section']}»: {r['count']} статей -> "
                          f"{os.path.relpath(r['doc'], out_dir)}", "ok")
        missing = combined.get("missing_dates", 0) if combined else 0
        lines = []
        if combined:
            lines.append(f"{os.path.basename(combined['docx'])} — {combined['count']} статей (Word)")
        if combined_doc:
            lines.append(f"{os.path.basename(combined_doc['doc'])} — копия в формате Word 97-2003 (RTF)")
        if per_section:
            lines.append("По разделам: " + ", ".join(
                os.path.basename(r["docx"]) + f" ({r['count']})" for r in per_section))
        if missing:
            lines.append(f"Без даты публикации: {missing} (в тексте — «Дата публикации не указана»)")
        # index.html — чтобы в сводке появились ссылки на Word-документы
        summaries = self._load_summaries(out_dir)
        if summaries:
            try:
                saver.write_index(summaries, out_dir)
            except Exception as exc:  # noqa: BLE001 — сводка не критична
                self._log(f"Не удалось обновить index.html: {exc}", "warn")
        messagebox.showinfo(
            "Готово — Word-документ",
            "Создан документ для Word (без изображений):\n" + "\n".join(lines)
            + f"\n\nПапка: {out_dir}")

    # ---------- очистка архива ----------
    def _clear_archive(self) -> None:
        """Удаляет архив скачанных статей (папку output) после подтверждения."""
        info = saver.archive_summary()
        if not info["days"]:
            self._log(f"Архив пуст: {info['path']}", "info")
            messagebox.showinfo("Очистить архив", "Архив уже пуст — удалять нечего.")
            return
        answer = messagebox.askyesno(
            "Очистить архив",
            "Удалить все сохранённые статьи?\n\n"
            f"Папка: {info['path']}\n"
            f"Дней: {info['days']}, статей: {info['articles']}\n\n"
            "Действие необратимо: тексты, картинки и объединённые "
            "документы будут удалены с компьютера.",
            icon="warning", default="no")
        if not answer:
            self._log("Очистка архива отменена", "info")
            return
        try:
            removed = saver.clear_archive()
        except OSError as exc:
            self._log(f"Не удалось очистить архив: {exc}", "error")
            messagebox.showerror("Очистить архив", f"Ошибка: {exc}")
            return
        self.last_out_dir = ""
        self._log(f"Архив очищен: удалено дней — {removed['days']}, "
                  f"статей — {removed['articles']}", "ok")
        messagebox.showinfo(
            "Очистить архив",
            f"Архив очищен.\nУдалено дней: {removed['days']}, "
            f"статей: {removed['articles']}.")

    # ---------- проверка обновлений ----------
    def _check_updates(self, silent: bool = False) -> None:
        """Ищет новую версию на GitHub в фоне (не блокирует окно)."""
        if self._checked_update == "running":
            return
        self._checked_update = "running"
        if not silent:
            self._log("Проверяю обновления на GitHub…", "info")
        threading.Thread(target=self._check_updates_work,
                         args=(silent,), daemon=True).start()

    def _check_updates_work(self, silent: bool) -> None:
        info = updater.fetch_latest(VERSION)
        self.root.after(0, lambda: self._updates_ready(info, silent))

    def _updates_ready(self, info: dict | None, silent: bool) -> None:
        self._checked_update = "done"
        if info is None:
            self._log("Не удалось проверить обновления (нет связи с GitHub)", "warn")
            if not silent:
                messagebox.showinfo(
                    "Обновления",
                    "Не удалось проверить обновления: нет связи с GitHub.\n"
                    "Проверьте интернет и попробуйте ещё раз.")
            return
        if not updater.is_newer(info["version"], VERSION):
            self._log(f"Обновлений нет: у вас последняя версия {VERSION}", "ok")
            if not silent:
                messagebox.showinfo(
                    "Обновления",
                    f"У вас последняя версия NewsGrab {VERSION}.")
            return

        self._log(f"Доступна новая версия {info['version']} (у вас {VERSION})", "warn")
        if not updater.is_frozen() or not info.get("exe_url"):
            messagebox.showinfo(
                "Доступно обновление",
                f"Вышла новая версия NewsGrab {info['version']}.\n"
                f"У вас: {VERSION}.\n\nОткрываю страницу загрузки.")
            if info.get("page"):
                self._open_url(info["page"])
            return

        answer = messagebox.askyesno(
            "Доступно обновление",
            f"Вышла новая версия NewsGrab {info['version']}.\n"
            f"У вас: {VERSION}.\n\n"
            "Скачать и установить сейчас? Программа перезапустится.",
            icon="info", default="yes")
        if not answer:
            self._log("Обновление отложено", "info")
            return
        self._log(f"Скачиваю обновление {info['version']}…", "info")
        threading.Thread(target=self._download_update,
                         args=(info,), daemon=True).start()

    def _download_update(self, info: dict) -> None:
        try:
            target = updater.current_exe()
            new_file = updater.download_exe(info["exe_url"], target)
        except OSError as exc:
            self.root.after(0, lambda: self._update_failed(str(exc)))
            return
        self.root.after(0, lambda: self._install_update(new_file))

    def _update_failed(self, message: str) -> None:
        self._log(message, "error")
        messagebox.showerror("Обновление", message)

    def _install_update(self, new_file: str) -> None:
        self._log("Обновление скачано — программа перезапустится", "ok")
        try:
            self._save_state()
            updater.apply_update(new_file)
        except OSError as exc:
            self._log(f"Не удалось установить обновление: {exc}", "error")
            messagebox.showerror(
                "Обновление",
                f"Не удалось установить обновление: {exc}\n"
                "Скачайте новую версию со страницы релизов.")
            return
        self.root.destroy()

    @staticmethod
    def _load_summaries(out_dir: str) -> list[dict]:
        """Сводки по уже сохранённым статьям — из meta.json в папках разделов."""
        summaries: list[dict] = []
        for section in sections.all_sections() + [saver.UNSORTED]:
            section_dir = os.path.join(out_dir, section)
            if not os.path.isdir(section_dir):
                continue
            folders = sorted(
                (os.path.join(section_dir, n) for n in os.listdir(section_dir)
                 if os.path.isdir(os.path.join(section_dir, n)) and n[:1].isdigit()),
                key=lambda p: int(os.path.basename(p).split("_")[0] or 0),
            )
            for folder in folders:
                try:
                    with open(os.path.join(folder, "meta.json"), encoding="utf-8") as fh:
                        meta = json.load(fh)
                except (OSError, ValueError):
                    continue
                summaries.append({
                    "folder": folder,
                    "relative": os.path.relpath(folder, out_dir).replace("\\", "/"),
                    "url": meta.get("url", ""),
                    "section": section,
                    "site": meta.get("site", ""),
                    "title": meta.get("title") or meta.get("source_title", ""),
                    "chars": meta.get("text_length", 0),
                    "images": len(meta.get("images") or []),
                    "needs_manual_fix": bool(meta.get("needs_manual_fix")),
                    "error": meta.get("error", ""),
                })
        return summaries

    def _open_output(self) -> None:
        folder = self.last_out_dir or saver.build_output_dir(datetime.now())
        os.makedirs(folder, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", folder])  # noqa: S603, S607


def main() -> None:
    root = tk.Tk()
    # масштаб берём из системы: принудительный 1.25 на 100 % растягивал окно
    app = App(root)
    # тихая проверка обновлений при запуске (не мешает работе)
    root.after(2500, lambda: app._check_updates(silent=True))
    root.mainloop()


if __name__ == "__main__":
    main()
