"""Скачивание картинок статьи в локальную папку."""
from __future__ import annotations

import logging
import os

import requests
from PIL import Image

from .config import IMAGE_TIMEOUT, MAX_IMAGE_BYTES, USER_AGENT
from .extractor import ImageCandidate

log = logging.getLogger(__name__)

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
EXT_BY_FORMAT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "GIF": ".gif"}

HEADERS = {"User-Agent": USER_AGENT, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}


def download_images(candidates: list[ImageCandidate], dest_dir: str) -> list[dict]:
    """Скачивает кандидатов в dest_dir. Возвращает список успешно сохранённых."""
    os.makedirs(dest_dir, exist_ok=True)
    saved: list[dict] = []
    seen_sizes: set[tuple[int, int]] = set()

    for index, cand in enumerate(candidates, 1):
        try:
            resp = requests.get(cand.url, headers=HEADERS, timeout=IMAGE_TIMEOUT, stream=True)
            resp.raise_for_status()

            content_type = resp.headers.get("Content-Type", "")
            if content_type and not content_type.startswith("image/"):
                log.info("пропуск (не image): %s", cand.url)
                continue

            data = b""
            for chunk in resp.iter_content(64 * 1024):
                data += chunk
                if len(data) > MAX_IMAGE_BYTES:
                    raise ValueError("слишком большая картинка")

            tmp = os.path.join(dest_dir, f".tmp-{index}")
            with open(tmp, "wb") as fh:
                fh.write(data)

            try:
                with Image.open(tmp) as img:
                    fmt = img.format
                    width, height = img.size
                    if fmt not in ALLOWED_FORMATS:
                        raise ValueError(f"формат {fmt} не поддерживается")
                    # почти одинаковые по размеру картинки считаем дублями
                    size_key = (width, height)
                    if size_key in seen_sizes:
                        raise ValueError("дубль по размеру")
                    seen_sizes.add(size_key)
                    ext = EXT_BY_FORMAT[fmt]
                    filename = f"img_{index:02d}{ext}"
                    final = os.path.join(dest_dir, filename)
                    if fmt == "JPEG":
                        img.convert("RGB").save(final, quality=92)
                    else:
                        img.save(final)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)

            saved.append({
                "file": filename,
                "source": cand.source,
                "width": width,
                "height": height,
                "original_url": cand.url,
            })
        except (requests.RequestException, OSError, ValueError) as exc:
            log.info("картинка не скачалась (%s): %s", exc, cand.url)

    return saved
