"""Тесты локального приложения. Запуск: pytest -q"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from app import config, extractor, saver
from app.downloader import download_images
from app.extractor import ExtractResult, ImageCandidate


# ---------- extractor: вспомогательные функции ----------
def test_junk_detection():
    assert extractor._looks_like_junk("https://x/logo.png", "")
    assert extractor._looks_like_junk("https://x/a.png", "site logo")
    assert not extractor._looks_like_junk("https://x/photo/2024/report.jpg", "Отчёт")
    assert not extractor._looks_like_junk(
        "https://sharing.vedomosti.ru/1796976517/vedomosti.ru/finance/news/1.jpg", "")


def test_og_junk_heuristics():
    assert extractor._looks_like_og_junk("https://icdn.lenta.ru/assets/webpack/images/lenta_og.1.png")
    assert extractor._looks_like_og_junk("https://x.com/logo.png")
    assert not extractor._looks_like_og_junk(
        "https://habrastorage.org/extt/b1/68/e4/b168e40f392c8a992751ba932b6f637b.jpg")


def test_decode_response_utf8_and_cp1251():
    class FakeResp:
        def __init__(self, raw, ct):
            self.content = raw
            self.headers = {"Content-Type": ct}

    cyrillic = "Привет, мир"
    assert extractor._decode_response(FakeResp(cyrillic.encode("utf-8"), "text/html")) == cyrillic
    html = b'<meta charset="windows-1251">' + cyrillic.encode("cp1251")
    assert extractor._decode_response(FakeResp(html, "text/html")) == html.decode("cp1251")


def test_no_accept_encoding_header():
    assert "Accept-Encoding" not in extractor.HEADERS


def test_dedupe_merges_og_and_article():
    cands = [
        ImageCandidate(url="https://x/a.jpg", source="og", score=9.0),
        ImageCandidate(url="https://x/a.jpg?w=800", source="article", width=800, height=600),
        ImageCandidate(url="https://x/b.jpg", source="article"),
    ]
    result = extractor._dedupe(cands)
    assert len(result) == 2
    a = next(c for c in result if "a.jpg" in c.url)
    assert (a.width, a.height) == (800, 600)


def test_extract_network_error():
    result = extractor.extract_article("http://127.0.0.1:9/nope")
    assert result.error
    assert result.text == ""


# ---------- saver ----------
def test_site_name():
    assert saver._site_name("https://www.soyuz.by/a/b") == "soyuz.by"
    assert saver._site_name("https://ria.ru/x") == "ria.ru"


def test_safe_name():
    assert saver._safe_name("www.ria.ru") == "www.ria.ru"
    assert saver._safe_name("a/b c:d") == "a_b_c_d"


def test_save_article_structure(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUT_DIR", str(tmp_path))
    result = ExtractResult(
        url="https://example.com/news/1", title="Заголовок",
        text="Текст статьи.", text_html="<p>Текст статьи.</p>",
    )
    summary = saver.save_article(result, 1, str(tmp_path), section="Наука")
    folder = summary["folder"]
    assert os.path.basename(folder) == "01_example.com"
    assert os.path.basename(os.path.dirname(folder)) == "Наука"
    for name in ("text.txt", "text.html", "meta.json"):
        assert os.path.isfile(os.path.join(folder, name))
    assert os.path.isdir(os.path.join(folder, "images"))

    import json
    meta = json.load(open(os.path.join(folder, "meta.json"), encoding="utf-8"))
    assert meta["source_title"] == "Заголовок"
    assert meta["url"] == "https://example.com/news/1"
    assert open(os.path.join(folder, "text.txt"), encoding="utf-8").read() == "Текст статьи."


def test_save_article_duplicate_folder_gets_suffix(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUT_DIR", str(tmp_path))
    r = ExtractResult(url="https://example.com/x", title="t", text="txt")
    first = saver.save_article(r, 1, str(tmp_path))["folder"]
    second = saver.save_article(r, 1, str(tmp_path))["folder"]
    assert first != second
    assert second.endswith("_2")


def test_build_output_dir_has_date(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OUTPUT_DIR", str(tmp_path))
    from datetime import datetime
    out = saver.build_output_dir(datetime(2026, 12, 11))
    assert out.endswith("2026-12-11")
    assert os.path.isdir(out)


# ---------- downloader ----------
def test_download_images_bad_url_returns_empty(tmp_path):
    saved = download_images([ImageCandidate(url="http://127.0.0.1:9/x.jpg")], str(tmp_path))
    assert saved == []
