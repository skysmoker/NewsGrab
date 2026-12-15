# -*- mode: python ; coding: utf-8 -*-
"""Сборка двух exe: pyinstaller newsgrab.spec

  dist/newsgrab.exe      — окно с вкладками (без консоли)
  dist/newsgrab-cli.exe  — командный режим (с консолью)
"""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

import sys
sys.path.insert(0, SPECPATH)
from app.version import __version__ as APP_VERSION

ICON = "icon.ico"
VERSION_FILE = "version_info.txt"

hiddenimports = (
    collect_submodules("trafilatura")
    + collect_submodules("lxml")
    + collect_submodules("openpyxl")
    + collect_submodules("pymorphy3")
    + collect_submodules("pymorphy3_dicts_ru")
    + collect_submodules("dawg_python")
    + collect_submodules("docx")
    + ["readability", "PIL", "PIL.Image", "tkinter", "tkinter.ttk",
       "tkinter.filedialog", "tkinter.messagebox", "tkinter.font",
       "windnd", "news", "gui", "ui_theme", "app.version"]
)
datas = (collect_data_files("trafilatura")
         + collect_data_files("pymorphy3_dicts_ru")
         + collect_data_files("docx")
         + [(ICON, ".")])

# ---------- GUI ----------
gui_analysis = Analysis(
    ["launcher.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest"],
    noarchive=False,
)
gui_pyz = PYZ(gui_analysis.pure)

gui_exe = EXE(
    gui_pyz,
    gui_analysis.scripts,
    gui_analysis.binaries,
    gui_analysis.datas,
    [],
    name="newsgrab",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    version=VERSION_FILE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
)

# ---------- CLI ----------
cli_analysis = Analysis(
    ["news.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "tkinter", "gui"],
    noarchive=False,
)
cli_pyz = PYZ(cli_analysis.pure)

cli_exe = EXE(
    cli_pyz,
    cli_analysis.scripts,
    cli_analysis.binaries,
    cli_analysis.datas,
    [],
    name="newsgrab-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    version=VERSION_FILE,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
)

