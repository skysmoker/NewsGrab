"""Конфигурация локального приложения. Читает .env (необязательно)."""
import os
import sys

from dotenv import load_dotenv


def _base_dir() -> str:
    """Корень приложения: папка с exe (если собран) или корень проекта."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()
load_dotenv(os.path.join(BASE_DIR, ".env"))

# Куда складывать результат: BASE_DIR/output/<дата>/
OUTPUT_DIR = os.path.join(BASE_DIR, os.getenv("OUTPUT_DIR", "output"))

# Таймауты сети (секунды)
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "20"))
IMAGE_TIMEOUT = int(os.getenv("IMAGE_TIMEOUT", "20"))

# Сколько картинок статьи скачивать максимум на одну статью
MAX_IMAGES_PER_ARTICLE = int(os.getenv("MAX_IMAGES_PER_ARTICLE", "8"))

# Минимальные размеры картинки, чтобы считать её содержательной
MIN_IMAGE_WIDTH = int(os.getenv("MIN_IMAGE_WIDTH", "300"))
MIN_IMAGE_HEIGHT = int(os.getenv("MIN_IMAGE_HEIGHT", "200"))

# Максимальный размер скачиваемой картинки
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(15 * 1024 * 1024)))

# Ключи API поиска картинок (необязательно)
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")

# Минимум символов, при котором текст считается полноценным
MIN_GOOD_TEXT = int(os.getenv("MIN_GOOD_TEXT", "400"))

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
