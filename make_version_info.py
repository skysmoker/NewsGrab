"""Создаёт файл версии для PyInstaller (ресурс Windows) из app/version.py."""
import os
import sys

sys.path.insert(0, "newsgrab")
from app.version import __version__

parts = [int(p) for p in __version__.split(".")][:4]
while len(parts) < 4:
    parts.append(0)

content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({parts[0]}, {parts[1]}, {parts[2]}, {parts[3]}),
    prodvers=({parts[0]}, {parts[1]}, {parts[2]}, {parts[3]}),
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '041904b0',
        [StringStruct('CompanyName', 'skysmoker'),
         StringStruct('FileDescription', 'NewsGrab - сохранение статей по ссылкам'),
         StringStruct('FileVersion', '{__version__}'),
         StringStruct('InternalName', 'newsgrab'),
         StringStruct('LegalCopyright', '© 2026 NewsGrab, MIT License'),
         StringStruct('OriginalFilename', 'newsgrab.exe'),
         StringStruct('ProductName', 'NewsGrab'),
         StringStruct('ProductVersion', '{__version__}')])
    ]),
    VarFileInfo([VarStruct('Translation', [1049, 1200])])
  ]
)
"""

path = os.path.join("newsgrab", "version_info.txt")
with open(path, "w", encoding="utf-8") as fh:
    fh.write(content)
print(f"version_info.txt: {__version__} -> {parts}")
