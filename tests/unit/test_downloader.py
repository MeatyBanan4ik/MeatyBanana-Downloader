import asyncio
from pathlib import Path

import pytest

import src.services.video_compressor as compressor_module
from src.domain import PostRestrictedError, StoryUnavailableError, TemporaryPlatformError
from src.services.downloader import Downloader, ProcessResult
from src.services.video_compressor import (
    TELEGRAM_BOT_UPLOAD_LIMIT_BYTES,
    TELEGRAM_VIDEO_TARGET_BYTES,
    _target_bitrates,
    _transcode_arguments,
    transcode_for_telegram,
)


def copy_file(source: Path, destination: Path) -> None:
    destination.write_bytes(source.read_bytes())


async def copy_transcoder(source: Path, destination: Path, _timeout: int, _max_bytes: int) -> None:
    await asyncio.to_thread(copy_file, source, destination)


def test_transcode_uses_iphone_compatible_mp4_codecs() -> None:
    arguments = _transcode_arguments(Path("source.webm"), Path("output.mp4"))

    assert arguments[arguments.index("-c:v") + 1] == "libx264"
    assert arguments[arguments.index("-c:a") + 1] == "aac"
    video_filter = arguments[arguments.index("-vf") + 1]
    assert "iw*sar" in video_filter
    assert "setsar=1" in video_filter
    assert "format=yuv420p" in video_filter
    assert arguments[arguments.index("-movflags") + 1] == "+faststart"
    assert arguments[-1] == "output.mp4"


def test_target_bitrate_reserves_space_for_the_mp4_container() -> None:
    duration = 60.0

    video_bitrate, audio_bitrate = _target_bitrates(duration, TELEGRAM_VIDEO_TARGET_BYTES)

    estimated_payload = (video_bitrate + audio_bitrate) * duration / 8
    assert estimated_payload <= TELEGRAM_VIDEO_TARGET_BYTES * 0.98
    assert audio_bitrate == 128_000


@pytest.mark.asyncio
async def test_large_video_uses_calculated_two_pass_bitrate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.mp4"
    destination = tmp_path / "output.mp4"
    with source.open("wb") as stream:
        stream.truncate(TELEGRAM_VIDEO_TARGET_BYTES + 1)
    calls: list[list[str]] = []

    async def probe_duration(_source: Path) -> float:
        return 100.0

    async def run_ffmpeg(
        arguments: list[str],
        output_path: Path | None = None,
        max_output_bytes: int | None = None,
    ) -> None:
        calls.append(arguments)
        if output_path is not None:
            await asyncio.to_thread(output_path.write_bytes, b"compressed")
            assert max_output_bytes == TELEGRAM_BOT_UPLOAD_LIMIT_BYTES

    monkeypatch.setattr(compressor_module, "_probe_duration", probe_duration)
    monkeypatch.setattr(compressor_module, "_run_ffmpeg", run_ffmpeg)

    await transcode_for_telegram(
        source,
        destination,
        timeout_seconds=5,
        max_bytes=200_000_000,
    )

    assert len(calls) == 2
    assert calls[0][calls[0].index("-pass") + 1] == "1"
    assert calls[1][calls[1].index("-pass") + 1] == "2"
    expected_video_bitrate, _ = _target_bitrates(100.0, TELEGRAM_VIDEO_TARGET_BYTES)
    assert calls[1][calls[1].index("-b:v") + 1] == str(expected_video_bitrate)


@pytest.mark.asyncio
async def test_small_video_keeps_quality_mode_without_probing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.mp4"
    destination = tmp_path / "output.mp4"
    source.write_bytes(b"small video")
    calls: list[list[str]] = []

    async def run_ffmpeg(
        arguments: list[str],
        output_path: Path | None = None,
        max_output_bytes: int | None = None,
    ) -> None:
        calls.append(arguments)
        assert output_path is destination
        assert max_output_bytes < TELEGRAM_BOT_UPLOAD_LIMIT_BYTES
        await asyncio.to_thread(destination.write_bytes, b"normalized")

    async def unexpected_probe(_source: Path) -> float:
        raise AssertionError("small videos must not be probed for size compression")

    monkeypatch.setattr(compressor_module, "_probe_duration", unexpected_probe)
    monkeypatch.setattr(compressor_module, "_run_ffmpeg", run_ffmpeg)

    await transcode_for_telegram(source, destination, timeout_seconds=5, max_bytes=200_000_000)

    assert len(calls) == 1
    assert calls[0][calls[0].index("-crf") + 1] == "18"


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

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
    )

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

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
    )

    async with downloader.fetch("https://example.invalid", "job") as result:
        assert len(result.media) == 1
        assert result.media[0].kind == "photo"


@pytest.mark.asyncio
async def test_treats_tiktok_photo_extractor_download_as_photo() -> None:
    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "001-photo.jpeg").write_bytes(b"image")
            (directory / "001-photo.info.json").write_text(
                '{"extractor_key":"TikTokPhoto", "formats":[{"url":"https://cdn.example"}]}',
                encoding="utf-8",
            )
        return ProcessResult(0, "", "")

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
    )

    async with downloader.fetch("https://www.tiktok.com/@author/photo/123", "job") as result:
        assert len(result.media) == 1
        assert result.media[0].kind == "photo"


def test_instagram_uses_browser_impersonation() -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(
        "https://www.instagram.com/reel/ABC/", Path("tmp"), metadata_only=True
    )

    assert arguments[arguments.index("--impersonate") + 1] == "chrome"


def test_tiktok_video_download_prefers_variant_with_muxed_audio() -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(
        "https://www.tiktok.com/@author/video/123", Path("tmp"), metadata_only=False
    )

    assert arguments[arguments.index("--format") + 1] == "download/download_addr/best"


def test_tiktok_metadata_probe_does_not_restrict_format() -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(
        "https://www.tiktok.com/@author/video/123", Path("tmp"), metadata_only=True
    )

    assert "--format" not in arguments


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
        transcoder=copy_transcoder,
    )

    async with downloader.fetch("https://example.invalid", "job"):
        pass

    assert len(cookie_arguments) == 2
    assert all(not path.exists() for path in cookie_arguments)


@pytest.mark.asyncio
async def test_normalizes_downloaded_video_to_iphone_compatible_mp4() -> None:
    transcode_calls: list[tuple[Path, Path, int, int]] = []

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(
                '{"formats":[{"width":720,"height":1280}]}',
                encoding="utf-8",
            )
        else:
            (directory / "000-id.webm").write_bytes(b"source-video")
        return ProcessResult(0, "", "")

    async def transcoder(
        source: Path, destination: Path, timeout_seconds: int, max_bytes: int
    ) -> None:
        transcode_calls.append((source, destination, timeout_seconds, max_bytes))
        await asyncio.to_thread(destination.write_bytes, b"iphone-compatible-mp4")

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=7,
        runner=runner,
        transcoder=transcoder,
    )

    async with downloader.fetch("https://example.invalid", "job") as result:
        assert len(result.media) == 1
        assert result.media[0].path.suffix == ".mp4"
        content = await asyncio.to_thread(result.media[0].path.read_bytes)
        source_exists = await asyncio.to_thread(result.media[0].path.with_suffix(".webm").exists)
        assert content == b"iphone-compatible-mp4"
        assert not source_exists
        assert result.media[0].width == 720
        assert result.media[0].height == 1280

    assert len(transcode_calls) == 1
    source, destination, timeout, max_bytes = transcode_calls[0]
    assert source.suffix == ".webm"
    assert destination.name.endswith(".normalized.mp4")
    assert timeout == 7
    assert max_bytes == 100


def test_uses_largest_known_video_dimensions_for_telegram() -> None:
    info = {
        "formats": [
            {"width": 360, "height": 640},
            {"width": None, "height": None},
            {"width": 1080, "height": 1920},
            {"width": 720, "height": 1280},
        ]
    }

    assert Downloader._video_dimensions(info) == (1080, 1920)


def _audio_metadata(acodec: str) -> str:
    return f'{{"acodec": "{acodec}", "formats": [{{"acodec": "{acodec}"}}]}}'


@pytest.mark.asyncio
async def test_youtube_retries_with_a_client_that_keeps_audio() -> None:
    attempts: list[list[str]] = []

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(_audio_metadata("opus"), encoding="utf-8")
            return ProcessResult(0, "", "")
        attempts.append(arguments)
        (directory / "000-id.mp4").write_bytes(b"video")
        return ProcessResult(0, "", "")

    async def audio_prober(_path: Path) -> bool | None:
        return len(attempts) > 2

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
        audio_prober=audio_prober,
    )

    async with downloader.fetch("https://www.youtube.com/shorts/AbC", "job") as result:
        assert len(result.media) == 1

    assert len(attempts) == 3
    assert attempts[0][attempts[0].index("--format") + 1].startswith("bv*[height<=1080]")
    assert (
        attempts[0][attempts[0].index("--extractor-args") + 1]
        == "youtube:player_client=web_embedded"
    )
    assert "--extractor-args" not in attempts[1]
    assert (
        attempts[2][attempts[2].index("--extractor-args") + 1]
        == "youtube:player_client=tv_simply,mweb"
    )


@pytest.mark.asyncio
async def test_silent_post_is_downloaded_only_once() -> None:
    attempts: list[list[str]] = []

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(_audio_metadata("none"), encoding="utf-8")
            return ProcessResult(0, "", "")
        attempts.append(arguments)
        (directory / "000-id.mp4").write_bytes(b"video")
        return ProcessResult(0, "", "")

    async def audio_prober(_path: Path) -> bool | None:
        return False

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
        audio_prober=audio_prober,
    )

    async with downloader.fetch("https://www.instagram.com/reel/ABC/", "job") as result:
        assert len(result.media) == 1

    assert len(attempts) == 1


@pytest.mark.asyncio
async def test_unmerged_download_leftovers_never_reach_telegram() -> None:
    attempts: list[list[str]] = []

    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(_audio_metadata("opus"), encoding="utf-8")
            return ProcessResult(0, "", "")
        attempts.append(arguments)
        if len(attempts) == 1:
            (directory / "000-id.f401.mp4").write_bytes(b"video-only stream")
            return ProcessResult(1, "", "ERROR: unable to download video data: HTTP Error 403")
        (directory / "000-id.mp4").write_bytes(b"video")
        return ProcessResult(0, "", "")

    async def audio_prober(_path: Path) -> bool | None:
        return True

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
        audio_prober=audio_prober,
    )

    async with downloader.fetch("https://www.youtube.com/shorts/AbC", "job") as result:
        assert [item.path.name for item in result.media] == ["000-id.mp4"]

    assert len(attempts) == 2


@pytest.mark.asyncio
async def test_failed_download_reports_the_platform_error() -> None:
    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(_audio_metadata("opus"), encoding="utf-8")
            return ProcessResult(0, "", "")
        return ProcessResult(1, "", "ERROR: unable to download video data: HTTP Error 403")

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
    )

    with pytest.raises(TemporaryPlatformError):
        async with downloader.fetch("https://www.youtube.com/shorts/AbC", "job"):
            pass


@pytest.mark.asyncio
async def test_video_dimensions_come_from_the_normalized_file() -> None:
    async def runner(arguments: list[str], _timeout: int) -> ProcessResult:
        directory = Path(arguments[arguments.index("--paths") + 1])
        if "--skip-download" in arguments:
            (directory / "000-id.info.json").write_text(
                '{"formats": [{"width": 720, "height": 1280, "acodec": "aac"}]}',
                encoding="utf-8",
            )
        else:
            (directory / "000-id.mp4").write_bytes(b"video")
        return ProcessResult(0, "", "")

    async def dimension_prober(_path: Path) -> tuple[int | None, int | None]:
        return 1080, 1920

    async def audio_prober(_path: Path) -> bool | None:
        return True

    downloader = Downloader(
        max_download_bytes=100,
        timeout_seconds=1,
        runner=runner,
        transcoder=copy_transcoder,
        dimension_prober=dimension_prober,
        audio_prober=audio_prober,
    )

    async with downloader.fetch("https://www.instagram.com/reel/ABC/", "job") as result:
        assert (result.media[0].width, result.media[0].height) == (1080, 1920)


def test_single_story_link_downloads_only_that_item() -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(
        "https://www.instagram.com/stories/author/3212345678901234567/",
        Path("tmp"),
        metadata_only=True,
    )

    assert "--no-playlist" in arguments


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/stories/highlights/18090946048123978/",
        "https://www.instagram.com/stories/author/",
    ],
)
def test_story_tray_and_highlight_keep_every_item(url: str) -> None:
    downloader = Downloader(max_download_bytes=100, timeout_seconds=1)

    arguments = downloader._build_arguments(url, Path("tmp"), metadata_only=False)

    assert "--no-playlist" not in arguments


def test_story_without_login_asks_for_fresh_cookies() -> None:
    with pytest.raises(StoryUnavailableError):
        Downloader._raise_for_failure(
            "ERROR: [instagram:story] You need to log in to access this content", story=True
        )
