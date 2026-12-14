"""Обработка пакета ссылок: извлечение, сохранение, сводка, index.html."""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from . import extractor, history, merger, saver
from .extractor import ExtractResult
from .sources import LinkItem

log = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, LinkItem], None]
ResultCallback = Callable[[dict], None]


@dataclass
class BatchResult:
    out_dir: str
    summaries: list[dict] = field(default_factory=list)
    index_path: str = ""
    skipped: list[str] = field(default_factory=list)
    merged: list[dict] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for s in self.summaries
                   if not s["error"] and not s["needs_manual_fix"])

    @property
    def short(self) -> int:
        return sum(1 for s in self.summaries if not s["error"] and s["needs_manual_fix"])

    @property
    def failed(self) -> int:
        return sum(1 for s in self.summaries if s["error"])


def process_items(items: list[LinkItem], out_dir: str,
                  on_progress: ProgressCallback | None = None,
                  on_result: ResultCallback | None = None,
                  skip_downloaded: bool = False,
                  merge_sections: bool = True) -> BatchResult:
    """Обрабатывает список ссылок, сохраняет статьи и index.html.

    skip_downloaded=True — пропускать ссылки, которые уже успешно скачаны ранее.
    merge_sections=True — пересобрать объединённые документы разделов.
    """
    result = BatchResult(out_dir=out_dir)
    total = len(items)
    touched_sections: set[str] = set()

    for index, item in enumerate(items, 1):
        if on_progress:
            on_progress(index, total, item)

        if skip_downloaded and history.already_downloaded(item.url):
            result.skipped.append(item.url)
            if on_result:
                on_result({"url": item.url, "section": item.section or "",
                           "skipped": True})
            continue

        try:
            extracted = extractor.extract_article(item.url)
        except Exception as exc:  # noqa: BLE001 — одна ссылка не роняет пакет
            extracted = ExtractResult(url=item.url, error=f"Исключение: {exc}")

        summary = saver.save_article(
            extracted, index, out_dir,
            section=item.section, title_override=item.title,
        )
        summary["skipped"] = False
        result.summaries.append(summary)
        touched_sections.add(summary["section"])

        # запоминаем только успешные (без ошибок) — чтобы не пропустить при повторе
        if not extracted.error:
            history.remember(item.url, summary["folder"])

        if on_result:
            on_result(summary)

    if merge_sections and touched_sections:
        try:
            result.merged = merger.merge_all(out_dir, sorted(touched_sections))
        except Exception as exc:  # noqa: BLE001 — объединение не должно ронять пакет
            log.warning("не удалось объединить разделы: %s", exc)

    result.index_path = saver.write_index(result.summaries, out_dir)

    if merge_sections and result.merged:
        # index.html должен ссылаться на уже созданные объединённые документы
        result.index_path = saver.write_index(result.summaries, out_dir)
    return result
