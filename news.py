"""Запуск: python news.py links.txt

Скачивает тексты и картинки статей по ссылкам и раскладывает в
output/<дата>/NN_сайт/{text.txt, text.html, meta.json, images/}.
"""
from __future__ import annotations

import argparse
import logging
import sys
import warnings
from datetime import datetime

# requests предупреждает о версии urllib3/chardet — на работу не влияет
warnings.filterwarnings("ignore", message=".*doesn't match a supported version.*")

# В консоли Windows (cp1251) символы вроде "→" ломают вывод — переключаемся на UTF-8
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from app import extractor, saver
from app.config import MIN_GOOD_TEXT

log = logging.getLogger("news")


def collect_urls(inputs: list[str]) -> list[str]:
    urls: list[str] = []
    for arg in inputs:
        if arg.lower().startswith(("http://", "https://")):
            urls.append(arg)
            continue
        try:
            with open(arg, encoding="utf-8-sig") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and \
                            line.lower().startswith(("http://", "https://")):
                        urls.append(line)
        except OSError as exc:
            print(f"Не удалось прочитать {arg}: {exc}", file=sys.stderr)
    # без дубликатов, с сохранением порядка
    return list(dict.fromkeys(urls))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Скачать тексты и картинки статей в папку с сегодняшней датой.")
    parser.add_argument("inputs", nargs="+", help="ссылки или путь к .txt")
    parser.add_argument("--out", help="папка вывода (по умолчанию output/<дата>)")
    parser.add_argument("-v", "--verbose", action="store_true", help="подробный лог")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s: %(message)s",
    )

    urls = collect_urls(args.inputs)
    if not urls:
        print("Не найдено ни одной ссылки. Укажите URL или файл со ссылками.",
              file=sys.stderr)
        return 2

    out_dir = args.out or saver.build_output_dir(datetime.now())
    print(f"Папка результата: {out_dir}")
    print(f"Ссылок: {len(urls)}\n")

    ok = short = failed = 0
    for index, url in enumerate(urls, 1):
        print(f"[{index}/{len(urls)}] {url}")
        try:
            result = extractor.extract_article(url)
        except Exception as exc:  # noqa: BLE001 — не роняем весь пакет
            result = extractor.ExtractResult(url=url, error=f"Исключение: {exc}")

        summary = saver.save_article(result, index, out_dir)

        if result.error:
            failed += 1
            print(f"    ОШИБКА: {result.error}")
            continue
        if result.needs_manual_fix:
            short += 1
            state = f"мало текста ({summary['chars']} симв., нужно >={MIN_GOOD_TEXT})"
        else:
            ok += 1
            state = f"ок ({summary['chars']} симв.)"
        print(f"    {state}, картинок: {summary['images']}")
        print(f"    -> {summary['folder']}")

    print(f"\nИтого: успешно {ok}, мало текста {short}, ошибок {failed}.")
    print(f"Результат: {out_dir}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
