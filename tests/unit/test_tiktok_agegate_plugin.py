from typing import Any

import pytest
from yt_dlp.utils import ExtractorError

from yt_dlp_plugins.extractor.tiktok_agegate import TikTokAgeGateIE

AGE_GATE_ERROR = ExtractorError(
    "This post may not be comfortable for some audiences. Log in for access"
)
VIDEO_URL = "https://www.tiktok.com/@author/video/123456789"


def _mirror_response(data: dict[str, Any]) -> dict[str, Any]:
    return {"code": 0, "msg": "success", "data": data}


def _prepare(
    monkeypatch: pytest.MonkeyPatch,
    *,
    error: Exception | None,
    mirror: dict[str, Any] | None = None,
) -> TikTokAgeGateIE:
    extractor = TikTokAgeGateIE()
    monkeypatch.setattr(extractor, "report_warning", lambda *_args, **_kwargs: None)

    def real_extract(_self: Any, _url: str) -> dict[str, Any]:
        if error is not None:
            raise error
        return {"id": "123456789", "title": "Обычное видео"}

    monkeypatch.setattr("yt_dlp.extractor.tiktok.TikTokIE._real_extract", real_extract)
    if mirror is not None:
        monkeypatch.setattr(
            extractor, "_download_json", lambda *_args, **_kwargs: _mirror_response(mirror)
        )
    return extractor


def test_age_restricted_video_falls_back_to_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = _prepare(
        monkeypatch,
        error=AGE_GATE_ERROR,
        mirror={
            "title": "Описание видео",
            "duration": 14,
            "hdplay": "https://cdn.example/hd.mp4",
            "play": "https://cdn.example/sd.mp4",
            "cover": "https://cdn.example/cover.jpg",
        },
    )

    result = extractor._real_extract(VIDEO_URL)

    assert result["url"] == "https://cdn.example/hd.mp4"
    assert result["ext"] == "mp4"
    assert result["duration"] == 14
    assert result["description"] == "Описание видео"


def test_age_restricted_photo_post_falls_back_to_mirror_playlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extractor = _prepare(
        monkeypatch,
        error=AGE_GATE_ERROR,
        mirror={
            "title": "Фотопост",
            "images": ["https://cdn.example/1.jpeg", "https://cdn.example/2.webp"],
        },
    )

    result = extractor._real_extract(VIDEO_URL)
    entries = list(result["entries"])

    assert result["_type"] == "playlist"
    assert [entry["url"] for entry in entries] == [
        "https://cdn.example/1.jpeg",
        "https://cdn.example/2.webp",
    ]


def test_rate_limited_webpage_also_falls_back_to_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = _prepare(
        monkeypatch,
        error=ExtractorError("Unable to download webpage: HTTP Error 403: Forbidden"),
        mirror={"title": "Видео", "play": "https://cdn.example/sd.mp4"},
    )

    assert extractor._real_extract(VIDEO_URL)["url"] == "https://cdn.example/sd.mp4"


def test_original_error_is_reported_when_the_mirror_also_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = ExtractorError("Video not available, status code 10204")
    extractor = _prepare(monkeypatch, error=error)
    monkeypatch.setattr(
        extractor, "_download_json", lambda *_a, **_k: {"code": -1, "msg": "Url parsing is failed"}
    )

    with pytest.raises(ExtractorError, match="status code 10204"):
        extractor._real_extract(VIDEO_URL)


def test_public_video_keeps_the_builtin_result(monkeypatch: pytest.MonkeyPatch) -> None:
    extractor = _prepare(monkeypatch, error=None)

    assert extractor._real_extract(VIDEO_URL)["title"] == "Обычное видео"
