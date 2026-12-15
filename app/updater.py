"""Проверка обновлений на GitHub и скачивание нового exe.

Работает только для собранной программы (PyInstaller): обновляет сам
`newsgrab.exe` рядом с запущенным файлом. Из исходников проверка только
сообщает, какая версия доступна.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import requests

from .config import USER_AGENT

REPO = "skysmoker/NewsGrab"
RELEASES_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
EXE_ASSET = "newsgrab.exe"
TIMEOUT = 15


def parse_version(value: str) -> tuple[int, ...]:
    """«v1.5.0» → (1, 5, 0); мусор после цифр отбрасывается."""
    numbers = re.findall(r"\d+", value or "")
    return tuple(int(n) for n in numbers[:4]) or (0,)


def _trim(version: tuple[int, ...]) -> tuple[int, ...]:
    """(1, 5, 0) → (1, 5): хвостовые нули не считаются разницей версий."""
    version = tuple(version)
    while len(version) > 1 and version[-1] == 0:
        version = version[:-1]
    return version


def is_newer(latest: str, current: str) -> bool:
    """Новая версия только строго выше: 1.5.0 и 1.5 — одна и та же версия."""
    return _trim(parse_version(latest)) > _trim(parse_version(current))


def is_frozen() -> bool:
    """Программа запущена как собранный exe, а не из исходников."""
    return bool(getattr(sys, "frozen", False))


def fetch_latest(version: str, timeout: int = TIMEOUT) -> dict | None:
    """Последний релиз на GitHub: версия, страница, адрес exe (или None)."""
    try:
        response = requests.get(
            RELEASES_URL, timeout=timeout,
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": f"NewsGrab/{version}"})
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError, OSError):
        return None

    tag = str(data.get("tag_name") or "")
    if not tag:
        return None
    assets = [(str(a.get("name") or ""), str(a.get("browser_download_url") or ""))
              for a in data.get("assets") or []]
    exe_url = dict(assets).get(EXE_ASSET, "")
    return {
        "version": tag.lstrip("vV"),
        "tag": tag,
        "page": data.get("html_url") or "",
        "exe_url": exe_url,
        "assets": assets,
        "notes": (data.get("body") or "").strip(),
    }


def download_exe(url: str, target: str, timeout: int = 180,
                 on_progress=None) -> str:
    """Скачивает новый exe во временный файл рядом с программой."""
    temp = target + ".new"
    try:
        with requests.get(url, stream=True, timeout=timeout,
                          headers={"User-Agent": USER_AGENT}) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            with open(temp, "wb") as fh:
                for chunk in response.iter_content(1024 * 256):
                    fh.write(chunk)
                    done += len(chunk)
                    if on_progress and total:
                        on_progress(done, total)
        if os.path.getsize(temp) < 1024 * 1024:
            raise OSError("скачанный файл слишком мал — похоже, это не программа")
    except (requests.RequestException, OSError) as exc:
        if os.path.exists(temp):
            try:
                os.remove(temp)
            except OSError:
                pass
        raise OSError(f"Не удалось скачать обновление: {exc}") from exc
    return temp


def current_exe() -> str:
    return os.path.abspath(sys.executable if is_frozen() else sys.argv[0])


def apply_update(new_file: str, target: str | None = None) -> None:
    """Подменяет запущенный exe после выхода программы и перезапускает её.

    Запущенный exe нельзя перезаписать, поэтому создаётся bat-скрипт,
    который ждёт завершения программы, заменяет файл и запускает новый.

    Важно: старый процесс запускает новый **из своей папки программы**
    (а не из %TEMP%). Иначе PyInstaller, убирая свою временную папку
    `_MEI…` при выходе, удаляет `python312.dll` под работающим новым exe,
    и тот падает с «Failed to load Python DLL». Папка программы при этом
    остаётся, а временная раскладка создаётся заново.
    """
    target = target or current_exe()
    workdir = os.path.dirname(target)
    bat_path = os.path.join(os.environ.get("TEMP", workdir),
                            "newsgrab_update.bat")
    # Ждём, пока завершится ИМЕННО этот процесс (по PID), а не по таймеру:
    # bat может стартовать с задержкой, и по таймеру окно нового exe успело бы
    # подняться при ещё живом старом процессе. Пока старый процесс не вышел,
    # новый exe не запускаем — так у нового процесса своя временная папка _MEI.
    # Если процесс уже недоступен (редкий случай), ждём таймер 2 с.
    script = (
        "@echo off\r\n"
        "setlocal enabledelayedexpansion\r\n"
        f"set PID={os.getpid()}\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq %PID%" /NH | findstr /C:"%PID%" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  ping 127.0.0.1 -n 2 >nul\r\n"
        "  goto wait\r\n"
        ")\r\n"
        f'copy /Y "{new_file}" "{target}" >nul\r\n'
        f'del "{new_file}" >nul 2>nul\r\n'
        f'start "" /D "{workdir}" "{target}"\r\n'
        'del "%~f0" >nul 2>nul\r\n'
    )
    with open(bat_path, "w", encoding="ascii", errors="ignore") as fh:
        fh.write(script)
    subprocess.Popen(["cmd", "/c", bat_path],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
