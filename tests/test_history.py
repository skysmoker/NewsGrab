"""Тесты истории (пропуск уже скачанных) и новых опций."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import history


@pytest.fixture(autouse=True)
def tmp_history(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", str(tmp_path / "hist.json"))
    history.reset()
    yield
    history.reset()


def test_not_downloaded_initially():
    assert history.already_downloaded("https://x.ru/1") is False


def test_remember_existing_folder(tmp_path):
    folder = tmp_path / "article"
    folder.mkdir()
    history.remember("https://x.ru/1", str(folder))
    assert history.already_downloaded("https://x.ru/1") is True


def test_remember_missing_folder_counts_as_not_downloaded():
    history.remember("https://x.ru/1", r"C:\nonexistent\folder\zzz")
    assert history.already_downloaded("https://x.ru/1") is False


def test_forget():
    import tempfile
    d = tempfile.mkdtemp()
    history.remember("https://x.ru/1", d)
    history.forget("https://x.ru/1")
    assert history.already_downloaded("https://x.ru/1") is False


def test_history_file_corrupt_does_not_crash(tmp_path, monkeypatch):
    path = tmp_path / "hist.json"
    path.write_text("not json", encoding="utf-8")
    monkeypatch.setattr(history, "HISTORY_FILE", str(path))
    assert history.already_downloaded("https://x.ru/1") is False


def test_last_day_remembered():
    assert history.last_day() == ""
    history.remember_last_day("2026-12-15")
    assert history.last_day() == "2026-12-15"
    # запись прошлых статей не затирает день
    history.remember("https://x.ru/1", r"C:\nonexistent\folder\zzz")
    assert history.last_day() == "2026-12-15"
    # служебный ключ не считается ссылкой
    assert history.already_downloaded(history.LAST_DAY_KEY) is False
