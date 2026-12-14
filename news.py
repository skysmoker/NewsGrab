"""Запуск из командной строки: python news.py links.txt

Принимает .txt / .csv / .xlsx. Раздел можно указать в строке: "URL ; Аналитика"
или колонкой «раздел» в таблице. Без раздела — папка "_Без раздела".
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import warnings
from datetime import datetime

warnings.filterwarnings("ignore", message=".*doesn't match a supported version.*")

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from app import saver
from app.config import MIN_GOOD_TEXT
from app.pipeline import process_items
from app.sections import all_sections, normalize_section
from app.sources import URL_RE, LinkItem, read_links
from app.version import __version__


def collect_items(inputs: list[str], default_section: str | None) -> list[LinkItem]:
    items: list[LinkItem] = []
    for arg in inputs:
        if URL_RE.fullmatch(arg.strip()):
            items.append(LinkItem(url=arg.strip(), section=default_section))
            continue
        try:
            items.extend(read_links(arg, default_section))
        except (OSError, ValueError) as exc:
            print(f"Не удалось прочитать {arg}: {exc}", file=sys.stderr)
    # убираем дубликаты по (url, раздел), сохраняя порядок
    seen: set[tuple[str, str | None]] = set()
    unique: list[LinkItem] = []
    for item in items:
        key = (item.url, item.section)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Скачать тексты и картинки статей в папку с датой и разделами.")
    parser.add_argument("inputs", nargs="+", help="ссылки или файлы .txt/.csv/.xlsx")
    parser.add_argument("--section", "-s", help="раздел по умолчанию для всех ссылок")
    parser.add_argument("--out", "-o", help="папка вывода (по умолчанию output/<дата>)")
    parser.add_argument("--no-skip", action="store_true",
                        help="скачивать заново даже уже скачанные ссылки")
    parser.add_argument("--no-merge", action="store_true",
                        help="не объединять статьи разделов в единый документ")
    parser.add_argument("-v", "--verbose", action="store_true", help="подробный лог")
    parser.add_argument("--version", action="version",
                        version=f"NewsGrab {__version__}")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    default_section = None
    if args.section:
        default_section = normalize_section(args.section)
        if not default_section:
            print(f"Неизвестный раздел: {args.section}. Допустимо: "
                  f"{', '.join(all_sections())}", file=sys.stderr)
            return 2

    items = collect_items(args.inputs, default_section)
    if not items:
        print("Не найдено ни одной ссылки.", file=sys.stderr)
        return 2

    out_dir = args.out or saver.build_output_dir(datetime.now())
    print(f"Папка результата: {out_dir}")
    print(f"Ссылок: {len(items)}\n")

    def on_progress(index: int, total: int, item: LinkItem) -> None:
        print(f"[{index}/{total}] {item.url}")

    def on_result(summary: dict) -> None:
        if summary.get("skipped"):
            print("    пропущено (уже скачано ранее)")
        elif summary["error"]:
            print(f"    ОШИБКА: {summary['error']}")
        elif summary["needs_manual_fix"]:
            print(f"    мало текста ({summary['chars']} симв., нужно >={MIN_GOOD_TEXT}),"
                  f" картинок: {summary['images']}")
        else:
            print(f"    ок ({summary['chars']} симв.), картинок: {summary['images']}")
        if not summary.get("skipped"):
            print(f"    -> {summary['relative']}")

    result = process_items(items, out_dir, on_progress, on_result,
                           skip_downloaded=not args.no_skip,
                           merge_sections=not args.no_merge)

    print(f"\nИтого: ок {result.ok}, мало текста {result.short}, ошибок {result.failed}.")
    for item in result.merged:
        print(f"Объединено — {item['section']}: {item['count']} статей -> "
              f"{os.path.relpath(item['html'], out_dir)}")
    print(f"Сводка: {result.index_path}")
    return 0 if result.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
