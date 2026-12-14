"""Графическое окно NewsGrab: четыре вкладки-раздела для ссылок."""
from __future__ import annotations

import os
import json
import queue
import subprocess
import sys
import threading
import tkinter as tk
import warnings
import webbrowser
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

warnings.filterwarnings("ignore", message=".*doesn't match a supported version.*")

from app import config, saver
from app import merger
from app.pipeline import process_items
from app.sections import SECTIONS
from app.sources import LinkItem, read_links

TITLE = "NewsGrab — сбор новостей"
VERSION = "1.4"
PAD = 10


def _screen_height() -> int:
    """Высота рабочего стола без панели задач (px)."""
    try:
        import ctypes
        return ctypes.windll.user32.GetSystemMetrics(1)  # SM_CYFULLSCREEN
    except Exception:  # noqa: BLE001 — не Windows или нет ctypes
        return 900


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(TITLE)
        # окно не должно быть выше экрана, иначе нижняя панель уходит за край
        width = 980
        height = max(520, min(700, _screen_height() - 90))
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 3)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
        self.root.minsize(760, 480)
        self._bg_color = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"

        # иконка окна (в exe берётся из ресурса, в исходниках — из файла)
        icon_path = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(
            os.path.abspath(__file__))), "icon.ico")
        if os.path.isfile(icon_path):
            try:
                self.root.iconbitmap(default=icon_path)
            except tk.TclError:
                pass

        self.texts: dict[str, tk.Text] = {}
        self.links: list[tuple[str, str, tk.Label]] = []
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.last_out_dir = ""

        # сохранение вставленных ссылок между запусками (№5)
        self.state_file = os.path.join(config.BASE_DIR, ".newsgrab_state.json")
        self._save_job: str | None = None

        self._build_ui()
        self._restore_state()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._drain_log)

    # ---------- интерфейс ----------
    def _build_ui(self) -> None:
        # ---- нижняя панель: копирайт со ссылками (создаём ДО остального) ----
        footer = ttk.Frame(self.root, padding=(PAD, 4, PAD, 4))
        footer.pack(side="bottom", fill="x")
        ttk.Separator(self.root, orient="horizontal").pack(side="bottom", fill="x")

        self._link_label(footer, "© 2026 NewsGrab", None, "#6b7486")
        self._link_label(footer, " · skysmoker", "https://github.com/skysmoker/",
                         "#2563eb", underline=True)
        self._link_label(footer, " · Telegram @SkySmoker", "https://t.me/WeForget",
                         "#2563eb", underline=True)
        self._link_label(footer, " · MIT License", None, "#6b7486")
        self._link_label(footer, f" · версия {VERSION}", None, "#8a93a6")

        top = ttk.Frame(self.root, padding=(PAD, PAD, PAD, 0))
        top.pack(fill="x")
        ttk.Label(top, text="NewsGrab", font=("Segoe UI", 15, "bold")).pack(side="left")
        ttk.Label(top, text="  ссылки по одной на строку, в нужной вкладке-разделе",
                  foreground="#6b7486").pack(side="left")

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=PAD, pady=PAD)

        for section in SECTIONS:
            frame = ttk.Frame(self.notebook, padding=6)
            self.notebook.add(frame, text=f"  {section}  ")

            bar = ttk.Frame(frame)
            bar.pack(fill="x", pady=(0, 6))
            ttk.Button(bar, text="Загрузить файл…",
                       command=lambda s=section: self._load_file(s)).pack(side="left")
            ttk.Button(bar, text="Очистить",
                       command=lambda s=section: self._clear(s)).pack(side="left", padx=(6, 0))
            self._counter_label = ttk.Label(bar, text="", foreground="#6b7486")
            self._counter_label.pack(side="right")

            text = tk.Text(frame, wrap="none", undo=True, font=("Consolas", 10))
            scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=scroll.set)
            scroll.pack(side="right", fill="y")
            text.pack(side="left", fill="both", expand=True)
            text.bind("<KeyRelease>", lambda _e: self._on_text_change())
            self._bind_text_shortcuts(text)
            # перетаскивание файлов в поле (№3)
            self._enable_drop(text, section)
            self.texts[section] = text

        actions = ttk.Frame(self.root, padding=(PAD, 0, PAD, 4))
        actions.pack(fill="x")
        self.run_btn = ttk.Button(actions, text="Обработать все вкладки",
                                  command=self._run)
        self.run_btn.pack(side="left")
        ttk.Button(actions, text="Открыть папку результатов",
                   command=self._open_output).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Объединить разделы",
                   command=self._merge).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Очистить архив",
                   command=self._clear_archive).pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0))

        options = ttk.Frame(self.root, padding=(PAD, 0, PAD, 4))
        options.pack(fill="x")
        self.skip_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="Пропускать уже скачанные ссылки",
                        variable=self.skip_var).pack(side="left")
        self.clear_after_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="Очистить вкладки после успешной обработки",
                        variable=self.clear_after_var).pack(side="left", padx=(18, 0))

        # ---- нижняя панель: копирайт со ссылками (создаём ДО лога) ----
        log_frame = ttk.LabelFrame(self.root, text="Журнал", padding=6)
        log_frame.pack(fill="both", expand=False, padx=PAD, pady=(0, PAD))
        self.log = tk.Text(log_frame, height=9, wrap="word", state="disabled",
                           font=("Consolas", 9), background="#fbfbfc")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("ok", foreground="#146c43")
        self.log.tag_configure("warn", foreground="#8a5b00")
        self.log.tag_configure("error", foreground="#b42318")
        self.log.tag_configure("info", foreground="#4a5263")

    def _link_label(self, parent, text: str, url: str | None, color: str,
                    underline: bool = False) -> None:
        """Подпись; если задан url — кликабельная гиперссылка в браузере."""
        label = tk.Label(parent, text=text, fg=color, bg=self._bg_color,
                         font=("Segoe UI", 9, "underline" if underline else "normal"),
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

    def _update_counters(self) -> None:
        total = 0
        for section, text in self.texts.items():
            count = sum(1 for line in text.get("1.0", "end").splitlines()
                        if line.strip() and not line.strip().startswith("#"))
            total += count
            tab_id = self.notebook.tabs()[SECTIONS.index(section)]
            suffix = f" ({count})" if count else ""
            self.notebook.tab(tab_id, text=f"  {section}{suffix}  ")
        self.run_btn.configure(
            text=f"Обработать все вкладки ({total})" if total else "Обработать все вкладки")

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
        menu = tk.Menu(self.root, tearoff=0)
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

    # ---------- перетаскивание файлов (№3) ----------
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

    # ---------- сохранение состояния (№5) ----------
    def _restore_state(self) -> None:
        import json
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
        import json
        data = {"tabs": {s: t.get("1.0", "end").rstrip("\n") for s, t in self.texts.items()}}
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
        # №2 — очищаем вкладки только если всё успешно (нет ошибок)
        if self.clear_after_var.get() and result.failed == 0:
            for text in self.texts.values():
                text.delete("1.0", "end")
            self._log("Вкладки очищены (все ссылки обработаны без ошибок)", "info")
        self._on_text_change()

    def _finish_error(self) -> None:
        self.run_btn.configure(state="normal")

    # ---------- объединение разделов ----------
    def _merge(self) -> None:
        """Собирает единые txt и html по каждому разделу за сегодня."""
        out_dir = self.last_out_dir or saver.build_output_dir(datetime.now())
        self.last_out_dir = out_dir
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

    @staticmethod
    def _load_summaries(out_dir: str) -> list[dict]:
        """Сводки по уже сохранённым статьям — из meta.json в папках разделов."""
        summaries: list[dict] = []
        for section in SECTIONS + [saver.UNSORTED]:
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
    try:
        root.tk.call("tk", "scaling", 1.25)
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
