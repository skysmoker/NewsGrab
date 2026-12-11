"""Точка входа NewsGrab (GUI). Для командного режима используйте news.py."""
import sys


def main() -> int:
    # Если запустили с аргументами из консоли — сообщаем про CLI-версию
    if len(sys.argv) > 1:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(
            "NewsGrab",
            "Для работы со ссылками из командной строки используйте "
            "newsgrab-cli.exe:\n\nnewsgrab-cli.exe links.txt\n\n"
            "Либо запустите newsgrab.exe без аргументов — откроется окно.",
        )
        root.destroy()
        return 0
    from gui import main as gui_main
    gui_main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
