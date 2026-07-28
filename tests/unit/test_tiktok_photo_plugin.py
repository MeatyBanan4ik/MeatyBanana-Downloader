from typing import Any

import pytest
from yt_dlp.utils import ExtractorError

from yt_dlp_plugins.extractor.tiktok_photo import TikTokPhotoIE


def test_extracts_all_images_from_tiktok_photo_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extractor = TikTokPhotoIE()
    post_data = {
        "desc": "Описание фотопоста",
        "imagePost": {
            "images": [
                {
                    "imageURL": {"urlList": ["https://p16.tiktokcdn.com/first.jpeg"]},
                    "imageWidth": 720,
                    "imageHeight": 1280,
                },
                {
                    "imageURL": {"urlList": ["https://p19.tiktokcdn.com/second.webp"]},
                    "imageWidth": 1080,
                    "imageHeight": 1920,
                },
            ]
        },
    }

    def extract(_url: str, _video_id: str) -> tuple[dict[str, Any], int]:
        return post_data, 0

    monkeypatch.setattr(extractor, "_extract_web_data_and_status", extract)

    result = extractor._real_extract("https://www.tiktok.com/@author/photo/123456789")
    entries = list(result["entries"])

    assert result["_type"] == "playlist"
    assert result["description"] == "Описание фотопоста"
    assert [entry["url"] for entry in entries] == [
        "https://p16.tiktokcdn.com/first.jpeg",
        "https://p19.tiktokcdn.com/second.webp",
    ]
    assert [(entry["width"], entry["height"]) for entry in entries] == [
        (720, 1280),
        (1080, 1920),
    ]


def test_tiktok_photo_extractor_does_not_take_video_urls() -> None:
    assert TikTokPhotoIE.suitable("https://www.tiktok.com/@author/photo/123456789")
    assert not TikTokPhotoIE.suitable("https://www.tiktok.com/@author/video/123456789")


def test_rejects_photo_post_without_images(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = TikTokPhotoIE()
    monkeypatch.setattr(
        extractor,
        "_extract_web_data_and_status",
        lambda _url, _video_id: ({"desc": "Нет фото"}, 0),
    )
    monkeypatch.setattr(extractor, "report_warning", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        extractor, "_download_json", lambda *_args, **_kwargs: {"code": -1, "msg": "not found"}
    )

    with pytest.raises(ExtractorError, match="contains no downloadable images"):
        extractor._real_extract("https://www.tiktok.com/@author/photo/123456789")


def test_unavailable_photo_post_falls_back_to_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = TikTokPhotoIE()
    monkeypatch.setattr(
        extractor,
        "_extract_web_data_and_status",
        lambda _url, _video_id: (None, 10204),
    )
    monkeypatch.setattr(extractor, "report_warning", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        extractor,
        "_download_json",
        lambda *_args, **_kwargs: {
            "code": 0,
            "data": {"title": "Фотопост", "images": ["https://cdn.example/1.jpeg"]},
        },
    )

    result = extractor._real_extract("https://www.tiktok.com/@author/photo/123456789")

    assert [entry["url"] for entry in result["entries"]] == ["https://cdn.example/1.jpeg"]
