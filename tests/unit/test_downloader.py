import asyncio
from pathlib import Path

import pytest

from src.domain import PostRestrictedError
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


def test_instagram_uses_browser_impersonation() -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(
        "https://www.instagram.com/reel/ABC/", Path("tmp"), metadata_only=True
    )

    assert arguments[arguments.index("--impersonate") + 1] == "chrome"


def test_audience_restriction_has_specific_error() -> None:
    with pytest.raises(PostRestrictedError):
        Downloader._raise_for_failure(
            "ERROR: This content isn't available to everyone: "
            "It can't be seen by certain audiences."
        )


@pytest.mark.asyncio
async def test_copies_read_only_cookie_source_into_job_directory(tmp_path: Path) -> None:
    cookie_source = tmp_path / "instagram.txt"
    cookie_source.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
    cookie_arguments: list[Path] = []

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        workdir = Path(arguments[arguments.index("--paths") + 1])
        cookie_path = Path(arguments[arguments.index("--cookies") + 1])
        cookie_arguments.append(cookie_path)
        assert cookie_path.parent == workdir
        if "--skip-download" in arguments:
            (workdir / "000-id.mp4").write_bytes(b"video")
            (workdir / "000-id.info.json").write_text("{}", encoding="utf-8")
        return ProcessResult(0, "", "")

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        cookies_file=cookie_source,
        runner=runner,
    )

    async with downloader.fetch("https://example.invalid", "job"):
        pass

    assert len(cookie_arguments) == 2
    assert all(not path.exists() for path in cookie_arguments)
