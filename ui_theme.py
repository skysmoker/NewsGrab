"""Мягкая тема NewsGrab: скруглённые кнопки, карточки и поля.

Tk рисует только прямоугольные рамки, поэтому кнопки и карточки рисуются
на `tk.Canvas` со скруглёнными углами. У кнопок сохраняется привычный
API ttk-кнопки: `configure(text=…, state=…)`, `invoke()`.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font  # noqa: F401 — регистрирует tk.font
from tkinter import ttk

# ---------- палитра ----------
BG = "#f4f6fa"
CARD = "#ffffff"
BORDER = "#dbe1ea"
BORDER_SOFT = "#e4e9f1"
TEXT = "#111827"
MUTED = "#5b6472"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
ACCENT_PRESSED = "#1e40af"
ACCENT_SOFT = "#e8efff"
DANGER = "#b42318"
DANGER_HOVER = "#fdecea"
OK = "#146c43"
WARN = "#8a5b00"

FONT_UI = ("Segoe UI", 11)
FONT_SMALL = ("Segoe UI", 10)
FONT_TITLE = ("Segoe UI", 20, "bold")
FONT_TEXT = ("Consolas", 11)
FONT_LOG = ("Consolas", 10)
FONT_FOOTER = ("Segoe UI", 10)
FONT_TAB = ("Segoe UI", 11, "bold")

RADIUS = 14          # радиус скругления кнопок и полей
RADIUS_SMALL = 10    # счётчики, вкладки
TAB_HEIGHT = 34      # высота вкладок — одинаковая у всех


def round_rect(canvas: tk.Canvas, x1: int, y1: int, x2: int, y2: int,
               radius: int, **kwargs) -> int:
    """Рисует прямоугольник со скруглёнными углами и возвращает его id."""
    radius = max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1,
        x2, y1 + radius, x2, y2 - radius, x2, y2,
        x2 - radius, y2, x1 + radius, y2, x1, y2,
        x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


class RoundButton(tk.Canvas):
    """Кнопка со скруглёнными углами.

    Виды: `accent` (главная), `normal` (обычная), `danger` (удаляющая).
    """

    PADDING_X = 18
    PADDING_Y = 9
    RADIUS = RADIUS

    def __init__(self, parent, text: str = "", command=None, kind: str = "normal",
                 font=FONT_UI, bg: str = BG, **kwargs) -> None:
        self._kind = kind
        self._font = font
        self._bg = bg
        self._text = text
        self._command = command
        self._state = "normal"
        self._hover = False
        self._pressed = False

        palette = {
            "accent": (ACCENT, "#ffffff", ACCENT_HOVER, ACCENT_PRESSED, "#eef2ff"),
            "danger": (CARD, DANGER, DANGER_HOVER, "#fbd9d6", "#c9ced8"),
            "normal": (CARD, TEXT, "#e8eefc", "#dbe5fb", "#c9ced8"),
        }[kind]
        self._fill, self._fg, self._hover_fill, self._press_fill, self._border = palette

        width = self._text_width(text) + self.PADDING_X * 2
        height = self._font_height() + self.PADDING_Y * 2
        super().__init__(parent, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2",
                         takefocus=True, **kwargs)
        self._draw()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Key-space>", lambda _e: self.invoke())
        self.bind("<Return>", lambda _e: self.invoke())

    # ---------- отрисовка ----------
    def _text_width(self, text: str) -> int:
        try:
            return tk.font.Font(font=self._font).measure(text)
        except (tk.TclError, AttributeError):
            return max(80, len(text) * 9)

    def _font_height(self) -> int:
        try:
            return tk.font.Font(font=self._font).metrics("linespace")
        except (tk.TclError, AttributeError):
            return 20

    def _draw(self) -> None:
        self.delete("all")
        width = int(self.cget("width"))
        height = int(self.cget("height"))
        disabled = self._state != "normal"
        fill = self._fill
        if not disabled:
            if self._pressed:
                fill = self._press_fill
            elif self._hover:
                fill = self._hover_fill
        border = self._border
        if self._kind == "accent" and not disabled:
            border = fill
        if disabled:
            fill = "#eef1f5" if self._kind != "accent" else "#b9c9f2"
            border = fill
        self.create_rectangle(0, 0, width, height, fill=self._bg, outline=self._bg)
        round_rect(self, 2, 2, width - 2, height - 2, self.RADIUS,
                   fill=fill, outline=border, width=2)
        color = self._fg if not disabled else "#8a93a6"
        self.create_text(width // 2, height // 2, text=self._text, fill=color,
                         font=self._font)
        self.configure(cursor="hand2" if not disabled else "arrow")

    # ---------- события ----------
    def _on_enter(self, _event=None) -> None:
        self._hover = True
        self._draw()

    def _on_leave(self, _event=None) -> None:
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None) -> None:
        if self._state != "normal":
            return
        self._pressed = True
        self.focus_set()
        self._draw()

    def _on_release(self, event=None) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._state == "normal":
            inside = (event is None or
                      0 <= event.x <= int(self.cget("width")) and
                      0 <= event.y <= int(self.cget("height")))
            if inside:
                self.invoke()

    # ---------- совместимость с ttk.Button ----------
    def invoke(self) -> None:
        if self._state == "normal" and self._command is not None:
            self._command()

    def configure(self, cnf=None, **kwargs) -> None:  # type: ignore[override]
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        command = kwargs.pop("command", None)
        if command is not None:
            self._command = command
        if text is not None:
            self._text = text
            super().configure(width=self._text_width(text) + self.PADDING_X * 2)
        if state is not None:
            self._state = state
        if text is not None or state is not None:
            self._draw()
        if kwargs or cnf:
            super().configure(cnf, **kwargs)

    config = configure  # type: ignore[assignment]

    def cget(self, key: str):
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)

    def __getitem__(self, key: str):
        return self.cget(key)


class RoundFrame(tk.Canvas):
    """Карточка со скруглёнными углами, внутри которой размещаются виджеты.

    Внутренние виджеты должны быть без собственной рамки (relief flat,
    highlightthickness=0), иначе их прямоугольник закрывает скругления.
    """

    def __init__(self, parent, radius: int = 12, fill: str = CARD,
                 border: str = BORDER_SOFT, padding: int = 12, **kwargs) -> None:
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0, **kwargs)
        self._radius = radius
        self._fill = fill
        self._border = border
        self._padding = padding
        self.body = tk.Frame(self, bg=fill, bd=0, highlightthickness=0)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event=None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 8 or height < 8:
            return
        self.delete("card")
        round_rect(self, 1, 1, width - 1, height - 1, self._radius,
                   fill=self._fill, outline=self._border, width=1, tags="card")
        self.tag_lower("card")
        # тело карточки отступает от края на радиус, чтобы углы были видны
        inset = max(self._padding, self._radius // 2 + 4)
        self.body.place(x=inset, y=self._padding,
                        width=max(1, width - inset - self._padding),
                        height=max(1, height - 2 * self._padding))


class TabStrip(tk.Canvas):
    """Ряд вкладок-разделов, нарисованных плашками со скруглением.

    В отличие от `ttk.Notebook`, активная вкладка не «провисает»:
    у всех плашек одинаковая высота, выбранная выделяется светлой
    заливкой и тонкой рамкой.
    """

    RADIUS = 9
    GAP = 6
    PAD_X = 18
    PAD_Y = 7

    def __init__(self, parent, command=None, **kwargs) -> None:
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0,
                         height=TAB_HEIGHT + 8, **kwargs)
        self._items: list[str] = []
        self._selected: str | None = None
        self._hover: str | None = None
        self._command = command
        self._boxes: list[tuple[str, int, int, int, int]] = []
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_click)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

    # ---------- данные ----------
    def set_items(self, items: list[str], selected: str | None = None) -> None:
        self._items = list(items)
        if selected in self._items:
            self._selected = selected
        elif self._selected not in self._items:
            self._selected = self._items[0] if self._items else None
        self._redraw()

    def select(self, item: str) -> None:
        """Выбирает вкладку. Принимает имя с счётчиком или без него."""
        if item in self._items:
            self._selected = item
            self._redraw()
            return
        for name in self._items:
            if name == item or name.startswith(item + " ("):
                self._selected = name
                self._redraw()
                return

    def selection(self) -> str | None:
        """Имя выбранного раздела без счётчика ссылок в скобках."""
        if self._selected is None:
            return None
        return self._strip_counter(self._selected)

    @staticmethod
    def _strip_counter(name: str | None) -> str | None:
        """Снимает суффикс « (n)» со счётчиком: «Интеграции (6)» -> «Интеграции»."""
        if name is None:
            return None
        if name.endswith(")") and " (" in name:
            return name.rsplit(" (", 1)[0]
        return name

    # ---------- отрисовка ----------
    def _redraw(self) -> None:
        self.delete("all")
        self._boxes = []
        x = 2
        font = tk.font.Font(font=FONT_TAB)
        top = 4
        bottom = TAB_HEIGHT
        for name in self._items:
            width = font.measure(name) + self.PAD_X * 2
            box = (x, top, x + width, bottom)
            selected = name == self._selected
            hover = name == self._hover and not selected
            if selected:
                fill, border, color = CARD, "#c7d3ea", ACCENT
            elif hover:
                fill, border, color = "#eef2f9", "#dde4ef", TEXT
            else:
                fill, border, color = "#e9eef6", "#e9eef6", MUTED
            round_rect(self, x, top, x + width, bottom, self.RADIUS,
                       fill=fill, outline=border, width=1)
            self.create_text(x + width // 2, (top + bottom) // 2, text=name,
                             fill=color, font=FONT_TAB)
            self._boxes.append((name, *box))
            x += width + self.GAP
        self.configure(height=bottom + 4, scrollregion=(0, 0, x, bottom + 4))

    def _hit(self, event) -> str | None:
        for name, x1, y1, x2, y2 in self._boxes:
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                return name
        return None

    def _on_click(self, event) -> None:
        name = self._hit(event)
        if name is None:
            return
        if name == self._selected:
            # клик по уже выбранной вкладке тоже повторяет выбор: если её поле
            # почему-то скрыто, оно вернётся на место
            if self._command is not None:
                self._command(self._strip_counter(name))
            return
        self._selected = name
        self._redraw()
        if self._command is not None:
            # команде отдаём имя раздела без счётчика: «Интеграции (6)» ->
            # «Интеграции». Иначе при непустых вкладках обработчик не находит
            # раздел, и все вкладки прячутся (регресс 1.5.3).
            self._command(self._strip_counter(name))

    def _on_motion(self, event) -> None:
        name = self._hit(event)
        if name != self._hover:
            self._hover = name
            self._redraw()
        self.configure(cursor="hand2" if name else "arrow")

    def _on_leave(self, _event=None) -> None:
        if self._hover is not None:
            self._hover = None
            self._redraw()


def install_styles(root: tk.Tk) -> ttk.Style:
    """Настраивает ttk: поля, полосы прокрутки, галочки."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    root.configure(background=BG)

    style.configure(".", font=FONT_UI, background=BG, foreground=TEXT)
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT, font=FONT_UI)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=FONT_SMALL)
    style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED,
                    font=FONT_SMALL)
    style.configure("Title.TLabel", background=BG, foreground=TEXT, font=FONT_TITLE)

    # вкладки рисует TabStrip — стандартный Notebook не используется
    style.configure("TCheckbutton", background=BG, foreground=TEXT, font=FONT_UI,
                    padding=(4, 5), indicatorcolor=CARD,
                    indicatorrelief="flat", indicatormargin=(0, 0, 8, 0))
    style.map("TCheckbutton",
              background=[("active", "#e9eef7")],
              indicatorcolor=[("selected", ACCENT), ("active", "#eef2ff")])

    style.configure("TProgressbar", background=ACCENT, troughcolor="#e6ebf3",
                    borderwidth=0, thickness=10)
    style.configure("TSeparator", background=BORDER)

    # поля ввода и прокрутка — без резких рамок
    style.configure("TScrollbar", background="#c9d1de", troughcolor=BG,
                    borderwidth=0, arrowsize=14, gripcount=0)
    style.map("TScrollbar", background=[("active", "#aab4c5")])
    style.configure("Vertical.TScrollbar", background="#c9d1de", troughcolor=BG)
    return style
