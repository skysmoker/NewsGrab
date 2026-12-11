"""Графическое окно NewsGrab: четыре вкладки-раздела для ссылок."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import warnings
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

warnings.filterwarnings("ignore", message=".*doesn't match a supported version.*")

from app import saver
from app.pipeline import process_items
from app.sections import SECTIONS
from app.sources import LinkItem, read_links

TITLE = "NewsGrab — сбор новостей"
PAD = 10


class App:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(TITLE)
        self.root.geometry("980x720")
        self.root.minsize(760, 560)

        self.texts: dict[str, tk.Text] = {}
        self.log_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.last_out_dir = ""

        self._build_ui()
        self.root.after(100, self._drain_log)

    # ---------- интерфейс ----------
    def _build_ui(self) -> None:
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
            text.bind("<KeyRelease>", lambda _e: self._update_counters())
            self.texts[section] = text

        actions = ttk.Frame(self.root, padding=(PAD, 0, PAD, 4))
        actions.pack(fill="x")
        self.run_btn = ttk.Button(actions, text="Обработать все вкладки",
                                  command=self._run)
        self.run_btn.pack(side="left")
        ttk.Button(actions, text="Открыть папку результатов",
                   command=self._open_output).pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=(12, 0))

        log_frame = ttk.LabelFrame(self.root, text="Журнал", padding=6)
        log_frame.pack(fill="both", expand=False, padx=PAD, pady=(0, PAD))
        self.log = tk.Text(log_frame, height=12, wrap="word", state="disabled",
                           font=("Consolas", 9), background="#fbfbfc")
        log_scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        log_scroll.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("ok", foreground="#146c43")
        self.log.tag_configure("warn", foreground="#8a5b00")
        self.log.tag_configure("error", foreground="#b42318")
        self.log.tag_configure("info", foreground="#4a5263")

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
        self._update_counters()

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
        for section, text in self.texts.items():
            for line in text.get("1.0", "end").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                from app.sources import URL_RE
                match = URL_RE.search(line)
                if match:
                    items.append(LinkItem(url=match.group(0).rstrip(",;"), section=section))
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

        self.worker = threading.Thread(target=self._work, args=(items, out_dir), daemon=True)
        self.worker.start()

    def _work(self, items: list[LinkItem], out_dir: str) -> None:
        def on_progress(index: int, total: int, item: LinkItem) -> None:
            self._log(f"[{index}/{total}] {item.section} · {item.url}", "info")
            self.root.after(0, lambda: self.progress.configure(value=index - 1))

        def on_result(summary: dict) -> None:
            if summary["error"]:
                self._log(f"    ошибка: {summary['error']}", "error")
            elif summary["needs_manual_fix"]:
                self._log(f"    мало текста ({summary['chars']}), "
                          f"картинок: {summary['images']}", "warn")
            else:
                self._log(f"    ок ({summary['chars']} симв.), картинок: {summary['images']}",
                          "ok")

        try:
            result = process_items(items, out_dir, on_progress, on_result)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Сбой обработки: {exc}", "error")
            self.root.after(0, self._finish_error)
            return

        self.root.after(0, lambda: self._finish_ok(result))

    def _finish_ok(self, result) -> None:
        self.progress.configure(value=self.progress["maximum"])
        self.run_btn.configure(state="normal")
        self._log("", "info")
        self._log(f"Готово: ок {result.ok}, мало текста {result.short}, "
                  f"ошибок {result.failed}", "ok")
        self._log(f"Сводка: {result.index_path}", "info")
        messagebox.showinfo(
            "Готово",
            f"Обработано статей: {len(result.summaries)}\n"
            f"Ок: {result.ok}, мало текста: {result.short}, ошибок: {result.failed}\n\n"
            f"Сводка: {result.index_path}",
        )
        self._update_counters()

    def _finish_error(self) -> None:
        self.run_btn.configure(state="normal")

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
