"""РњСЏРіРєР°СЏ С‚РµРјР° NewsGrab: СЃРєСЂСѓРіР»С‘РЅРЅС‹Рµ РєРЅРѕРїРєРё, РєР°СЂС‚РѕС‡РєРё Рё РїРѕР»СЏ.

Tk СЂРёСЃСѓРµС‚ С‚РѕР»СЊРєРѕ РїСЂСЏРјРѕСѓРіРѕР»СЊРЅС‹Рµ СЂР°РјРєРё, РїРѕСЌС‚РѕРјСѓ РєРЅРѕРїРєРё Рё РєР°СЂС‚РѕС‡РєРё СЂРёСЃСѓСЋС‚СЃСЏ
РЅР° `tk.Canvas` СЃРѕ СЃРєСЂСѓРіР»С‘РЅРЅС‹РјРё СѓРіР»Р°РјРё. РЈ РєРЅРѕРїРѕРє СЃРѕС…СЂР°РЅСЏРµС‚СЃСЏ РїСЂРёРІС‹С‡РЅС‹Р№
API ttk-РєРЅРѕРїРєРё: `configure(text=вЂ¦, state=вЂ¦)`, `invoke()`.
"""
from __future__ import annotations

import tkinter as tk
import tkinter.font  # noqa: F401 вЂ” СЂРµРіРёСЃС‚СЂРёСЂСѓРµС‚ tk.font
from tkinter import ttk

# ---------- РїР°Р»РёС‚СЂР° ----------
BG = "#f4f6fa"
CARD = "#ffffff"
BORDER = "#dbe1ea"
TEXT = "#111827"
MUTED = "#5b6472"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
ACCENT_PRESSED = "#1e40af"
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

RADIUS = 14          # СЂР°РґРёСѓСЃ СЃРєСЂСѓРіР»РµРЅРёСЏ РєРЅРѕРїРѕРє Рё РїРѕР»РµР№
RADIUS_SMALL = 10    # СЃС‡С‘С‚С‡РёРєРё, РІРєР»Р°РґРєРё


def round_rect(canvas: tk.Canvas, x1: int, y1: int, x2: int, y2: int,
               radius: int, **kwargs) -> int:
    """Р РёСЃСѓРµС‚ РїСЂСЏРјРѕСѓРіРѕР»СЊРЅРёРє СЃРѕ СЃРєСЂСѓРіР»С‘РЅРЅС‹РјРё СѓРіР»Р°РјРё Рё РІРѕР·РІСЂР°С‰Р°РµС‚ РµРіРѕ id."""
    radius = max(0, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    points = [
        x1 + radius, y1, x2 - radius, y1, x2, y1,
        x2, y1 + radius, x2, y2 - radius, x2, y2,
        x2 - radius, y2, x1 + radius, y2, x1, y2,
        x1, y2 - radius, x1, y1 + radius, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


class RoundButton(tk.Canvas):
    """РљРЅРѕРїРєР° СЃРѕ СЃРєСЂСѓРіР»С‘РЅРЅС‹РјРё СѓРіР»Р°РјРё.

    Р’РёРґС‹: `accent` (РіР»Р°РІРЅР°СЏ), `normal` (РѕР±С‹С‡РЅР°СЏ), `danger` (СѓРґР°Р»СЏСЋС‰Р°СЏ).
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

        self._font_obj = tk.font.Font(font=font) if hasattr(tk, "font") else None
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

    # ---------- РѕС‚СЂРёСЃРѕРІРєР° ----------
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

    # ---------- СЃРѕР±С‹С‚РёСЏ ----------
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

    # ---------- СЃРѕРІРјРµСЃС‚РёРјРѕСЃС‚СЊ СЃ ttk.Button ----------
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
            self.configure(width=self._text_width(text) + self.PADDING_X * 2)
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
    """РљР°СЂС‚РѕС‡РєР° СЃ Р·Р°РєСЂСѓРіР»С‘РЅРЅС‹РјРё СѓРіР»Р°РјРё, РІРЅСѓС‚СЂРё РєРѕС‚РѕСЂРѕР№ РјРѕР¶РЅРѕ СЂР°Р·РјРµС‰Р°С‚СЊ РІРёРґР¶РµС‚С‹."""

    def __init__(self, parent, radius: int = 12, fill: str = CARD,
                 border: str = BORDER, padding: int = 10, **kwargs) -> None:
        super().__init__(parent, bg=BG, highlightthickness=0, bd=0, **kwargs)
        self._radius = radius
        self._fill = fill
        self._border = border
        self._padding = padding
        self.body = tk.Frame(self, bg=fill)
        # РґРѕС‡РµСЂРЅРёРµ РІРёРґР¶РµС‚С‹ РЅРµ РѕР±СЂРµР·Р°СЋС‚СЃСЏ РїСЂСЏРјРѕСѓРіРѕР»СЊРЅРёРєРѕРј РєР°РЅРІС‹ вЂ”
        # РёРЅР°С‡Рµ СЃРєСЂСѓРіР»С‘РЅРЅС‹Рµ СѓРіР»С‹ В«СЃСЂРµР·Р°СЋС‚СЃСЏВ» РёС… С„РѕСЂРјРѕР№
        self.configure(bd=0, highlightthickness=0)
        try:
            self.tk.call("tk", "scaling")  # РїСЂРѕРіСЂРµРІ Tcl
        except tk.TclError:
            pass
        self.body.configure(bd=0, highlightthickness=0)
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event=None) -> None:
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 4 or height < 4:
            return
        self.delete("card")
        round_rect(self, 2, 2, width - 2, height - 2, self._radius,
                   fill=self._fill, outline=self._border, width=2, tags="card")
        self.tag_lower("card")
        self.body.place(x=self._padding + 6, y=self._padding + 4,
                        width=max(1, width - 2 * self._padding - 12),
                        height=max(1, height - 2 * self._padding - 8))


def install_styles(root: tk.Tk) -> ttk.Style:
    """РќР°СЃС‚СЂР°РёРІР°РµС‚ ttk: СЃРєСЂСѓРіР»С‘РЅРЅС‹Рµ РІРєР»Р°РґРєРё, РїРѕР»СЏ, РїРѕР»РѕСЃС‹ РїСЂРѕРєСЂСѓС‚РєРё, РіР°Р»РѕС‡РєРё."""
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

    # РІРєР»Р°РґРєРё: РјСЏРіРєРёРµ РїР»Р°С€РєРё; Р°РєС‚РёРІРЅР°СЏ вЂ” СЃРІРµС‚Р»Р°СЏ, Р±РµР· С‚С‘РјРЅРѕР№ СЂР°РјРєРё
    style.configure("TNotebook", background=BG, borderwidth=0,
                    tabmargins=(2, 6, 2, 0))
    style.configure("TNotebook.Tab", font=FONT_TAB, padding=(18, 8),
                    background="#e8edf5", foreground=MUTED, borderwidth=0,
                    relief="flat", lightcolor="#e8edf5", bordercolor="#e8edf5",
                    darkcolor="#e8edf5")
    style.map("TNotebook.Tab",
              background=[("selected", "#ffffff"), ("active", "#eef2f9")],
              foreground=[("selected", TEXT), ("active", TEXT)],
              lightcolor=[("selected", "#ffffff")],
              bordercolor=[("selected", "#dbe1ea")],
              darkcolor=[("selected", "#dbe1ea")])

    # РєР°СЂС‚РѕС‡РєРё-СЂР°Р·РґРµР»С‹ СЃ РјСЏРіРєРѕР№ СЂР°РјРєРѕР№
    style.configure("Card.TLabelframe", background=BG, borderwidth=1,
                    relief="solid", bordercolor=BORDER, padding=10)
    style.configure("Card.TLabelframe.Label", background=BG, foreground=MUTED,
                    font=("Segoe UI", 10, "bold"))

    # РіР°Р»РѕС‡РєРё: РєРІР°РґСЂР°С‚РёРє СЃРѕ СЃРєСЂСѓРіР»С‘РЅРЅС‹Рј РІРёРґРѕРј (РјСЏРіРєР°СЏ Р·Р°Р»РёРІРєР° РІС‹Р±СЂР°РЅРЅРѕРіРѕ)
    style.configure("TCheckbutton", background=BG, foreground=TEXT, font=FONT_UI,
                    padding=(4, 5), indicatorcolor=CARD,
                    indicatorrelief="flat", indicatormargin=(0, 0, 8, 0))
    style.map("TCheckbutton",
              background=[("active", "#e9eef7")],
              indicatorcolor=[("selected", ACCENT), ("active", "#eef2ff")])

    style.configure("TProgressbar", background=ACCENT, troughcolor="#e6ebf3",
                    borderwidth=0, thickness=10)
    style.configure("TSeparator", background=BORDER)

    # РїРѕР»СЏ РІРІРѕРґР° Рё РїСЂРѕРєСЂСѓС‚РєР° вЂ” Р±РµР· СЂРµР·РєРёС… СЂР°РјРѕРє
    style.configure("TScrollbar", background="#c9d1de", troughcolor=BG,
                    borderwidth=0, arrowsize=14, gripcount=0)
    style.map("TScrollbar", background=[("active", "#aab4c5")])
    style.configure("Vertical.TScrollbar", background="#c9d1de", troughcolor=BG)
    return style

