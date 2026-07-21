import asyncio
from pathlib import Path

import pytest

from src.services.downloader import Downloader, ProcessResult


@pytest.mark.asyncio
async def test_collects_media_and_always_cleans_temporary_directory() -> None:
    created_directory: Path | None = None

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        nonlocal created_directory
        created_directory = Path(arguments[arguments.index("--paths") + 1])
        (created_directory / "000-id.mp4").write_bytes(b"video")
        (created_directory / "000-id.info.json").write_text(
            '{"description": "Описание"}', encoding="utf-8"
        )
        return ProcessResult(0, "", "")

    downloader = Downloader(max_download_bytes=100, timeout_seconds=1, runner=runner)

    with pytest.raises(RuntimeError):
        async with downloader.fetch("https://example.invalid", "job") as result:
            assert result.description == "Описание"
            assert len(result.media) == 1
            raise RuntimeError("send failed")

    assert created_directory is not None
    assert not await asyncio.to_thread(created_directory.exists)


@pytest.mark.asyncio
async def test_treats_instagram_thumbnail_without_video_formats_as_photo() -> None:
    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-photo.jpg").write_bytes(b"image")
            (directory / "000-photo.info.json").write_text(
                '{"extractor_key":"Instagram", "formats":[], "description":"Фото"}',
                encoding="utf-8",
            )
        return ProcessResult(0, "", "")

    downloader = Downloader(max_download_bytes=100, timeout_seconds=1, runner=runner)

    async with downloader.fetch("https://example.invalid", "job") as result:
        assert len(result.media) == 1
        assert result.media[0].kind == "photo"
