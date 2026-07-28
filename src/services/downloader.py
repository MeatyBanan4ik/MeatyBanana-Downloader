from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from src.domain import (
    CookieConfigurationError,
    DownloadLimitError,
    DownloadResult,
    MediaFile,
    MediaKind,
    PostRestrictedError,
    PostUnavailableError,
    ServiceError,
    TemporaryPlatformError,
    TimeoutServiceError,
    UnsupportedResourceError,
)
from src.services.video_compressor import probe_dimensions, transcode_for_telegram

VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".webm", ".m4v"})
PHOTO_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
TIKTOK_VIDEO_FORMAT = "download/download_addr/best"
Runner = Callable[[list[str], int], Awaitable["ProcessResult"]]
Transcoder = Callable[[Path, Path, int, int], Awaitable[None]]
DimensionProber = Callable[[Path], Awaitable[tuple[int | None, int | None]]]


@dataclass(frozen=True, slots=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str


def _downloaded_size(directory: Path) -> int:
    total = 0
    for path in directory.iterdir():
        if not path.is_file() or path.name.endswith(".info.json"):
            continue
        total += path.stat().st_size
    return total


def _video_paths(directory: Path) -> list[Path]:
    return [
        path
        for path in sorted(directory.iterdir())
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    ]


def _install_transcoded_video(source: Path, temporary: Path, final: Path) -> None:
    if source != final:
        source.unlink()
    temporary.replace(final)


async def run_process(arguments: list[str], timeout_seconds: int) -> ProcessResult:
    process = await asyncio.create_subprocess_exec(
        *arguments,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    communicate = asyncio.create_task(process.communicate())
    workdir = Path(arguments[arguments.index("--paths") + 1])
    max_bytes = int(arguments[arguments.index("--max-filesize") + 1])
    try:
        async with asyncio.timeout(timeout_seconds):
            while not communicate.done():
                if await asyncio.to_thread(_downloaded_size, workdir) > max_bytes:
                    process.kill()
                    await communicate
                    raise DownloadLimitError
                try:
                    await asyncio.wait_for(asyncio.shield(communicate), timeout=0.2)
                except TimeoutError:
                    continue
            stdout, stderr = await communicate
    except TimeoutError as exc:
        if process.returncode is None:
            process.kill()
        await communicate
        raise TimeoutServiceError from exc
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await communicate
        raise
    return ProcessResult(
        returncode=process.returncode or 0,
        stdout=stdout.decode("utf-8", errors="replace")[-16_000:],
        stderr=stderr.decode("utf-8", errors="replace")[-16_000:],
    )


class Downloader:
    def __init__(
        self,
        *,
        max_download_bytes: int,
        timeout_seconds: int,
        cookies_file: Path | None = None,
        max_items: int = 10,
        runner: Runner = run_process,
        transcoder: Transcoder = transcode_for_telegram,
        dimension_prober: DimensionProber = probe_dimensions,
    ) -> None:
        self._max_download_bytes = max_download_bytes
        self._timeout_seconds = timeout_seconds
        self._cookies_file = cookies_file
        self._max_items = max_items
        self._runner = runner
        self._transcoder = transcoder
        self._dimension_prober = dimension_prober

    @asynccontextmanager
    async def fetch(self, url: str, job_id: str) -> AsyncIterator[DownloadResult]:
        workdir = Path(tempfile.mkdtemp(prefix=f"social-bot-{job_id}-"))
        try:
            job_cookies = await self._copy_cookies(workdir)
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    metadata_result = await self._runner(
                        self._build_arguments(
                            url, workdir, metadata_only=True, cookies_file=job_cookies
                        ),
                        self._timeout_seconds,
                    )
                    if metadata_result.returncode != 0:
                        self._raise_for_failure(metadata_result.stderr)
                    await self._runner(
                        self._build_arguments(
                            url, workdir, metadata_only=False, cookies_file=job_cookies
                        ),
                        self._timeout_seconds,
                    )
                    await self._normalize_videos(workdir)
            except TimeoutError as exc:
                raise TimeoutServiceError from exc
            result = await self._fill_missing_dimensions(self._collect_result(workdir))
            yield result
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def _fill_missing_dimensions(self, result: DownloadResult) -> DownloadResult:
        # Mirror-served posts carry no size metadata; without it Telegram guesses the
        # aspect ratio and stretches the video on iPhone.
        media = []
        for item in result.media:
            if item.kind is not MediaKind.VIDEO or (item.width and item.height):
                media.append(item)
                continue
            width, height = await self._dimension_prober(item.path)
            media.append(replace(item, width=width, height=height))
        return replace(result, media=tuple(media))

    async def _normalize_videos(self, workdir: Path) -> None:
        sources = await asyncio.to_thread(_video_paths, workdir)
        for source in sources:
            temporary = source.with_name(f"{source.stem}.normalized.mp4")
            final = source.with_suffix(".mp4")
            try:
                await self._transcoder(
                    source,
                    temporary,
                    self._timeout_seconds,
                    self._max_download_bytes,
                )
                await asyncio.to_thread(_install_transcoded_video, source, temporary, final)
            finally:
                await asyncio.to_thread(temporary.unlink, missing_ok=True)

    async def _copy_cookies(self, workdir: Path) -> Path | None:
        if self._cookies_file is None:
            return None
        destination = workdir / "cookies.txt"
        try:
            await asyncio.to_thread(shutil.copyfile, self._cookies_file, destination)
            await asyncio.to_thread(destination.chmod, 0o600)
        except OSError as exc:
            raise CookieConfigurationError from exc
        return destination

    def _build_arguments(
        self,
        url: str,
        workdir: Path,
        *,
        metadata_only: bool,
        cookies_file: Path | None = None,
    ) -> list[str]:
        arguments = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-config",
            "--quiet",
            "--no-warnings",
            "--no-progress",
            "--no-part",
            "--restrict-filenames",
            "--paths",
            str(workdir),
            "--output",
            "%(playlist_index|0)03d-%(id)s.%(ext)s",
            "--merge-output-format",
            "mp4",
            "--max-filesize",
            str(self._max_download_bytes),
            "--playlist-end",
            str(self._max_items),
            "--socket-timeout",
            str(min(self._timeout_seconds, 30)),
            "--retries",
            "2",
            "--fragment-retries",
            "2",
        ]
        if metadata_only:
            arguments.extend(("--skip-download", "--write-info-json", "--write-thumbnail"))
        else:
            # A carousel may mix videos and photos. Photos have no downloadable video
            # format in yt-dlp, so continue with the remaining video entries.
            arguments.extend(("--ignore-errors", "--no-write-info-json"))
            if "tiktok.com/" in url and "/video/" in url:
                # TikTok sometimes labels high-resolution video-only variants as AAC.
                # Its download variant contains the muxed audio track in those cases.
                arguments.extend(("--format", TIKTOK_VIDEO_FORMAT))
        if any(
            host in url for host in ("instagram.com/", "instagr.am/", "facebook.com/", "fb.watch/")
        ):
            arguments.extend(("--impersonate", "chrome"))
        selected_cookies = cookies_file or self._cookies_file
        if selected_cookies is not None:
            arguments.extend(("--cookies", str(selected_cookies)))
        arguments.append(url)
        return arguments

    def _collect_result(self, workdir: Path) -> DownloadResult:
        media: list[MediaFile] = []
        total_size = 0
        paths = [path for path in sorted(workdir.iterdir()) if path.is_file()]
        video_stems = {path.stem for path in paths if path.suffix.lower() in VIDEO_EXTENSIONS}
        info_by_stem = self._read_info_by_stem(workdir)
        for path in paths:
            suffix = path.suffix.lower()
            if suffix in VIDEO_EXTENSIONS:
                kind = MediaKind.VIDEO
            elif suffix in PHOTO_EXTENSIONS and self._is_downloaded_photo(
                path.stem, video_stems, info_by_stem
            ):
                kind = MediaKind.PHOTO
            else:
                continue
            size = path.stat().st_size
            total_size += size
            width: int | None = None
            height: int | None = None
            if kind is MediaKind.VIDEO:
                width, height = self._video_dimensions(info_by_stem.get(path.stem, {}))
            media.append(
                MediaFile(
                    path=path,
                    kind=kind,
                    size=size,
                    width=width,
                    height=height,
                )
            )

        if not media:
            raise UnsupportedResourceError
        if len(media) > self._max_items or total_size > self._max_download_bytes:
            raise DownloadLimitError
        return DownloadResult(media=tuple(media), description=self._read_description(workdir))

    @staticmethod
    def _read_info_by_stem(workdir: Path) -> dict[str, dict[str, object]]:
        result: dict[str, dict[str, object]] = {}
        for info_path in workdir.glob("*.info.json"):
            try:
                value = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(value, dict):
                result[info_path.name.removesuffix(".info.json")] = value
        return result

    @staticmethod
    def _video_dimensions(info: dict[str, object]) -> tuple[int | None, int | None]:
        def dimensions(value: object) -> tuple[int, int] | None:
            if not isinstance(value, dict):
                return None
            width = value.get("width")
            height = value.get("height")
            if (
                isinstance(width, int)
                and not isinstance(width, bool)
                and width > 0
                and isinstance(height, int)
                and not isinstance(height, bool)
                and height > 0
            ):
                return width, height
            return None

        direct = dimensions(info)
        if direct is not None:
            return direct

        candidates: list[tuple[int, int]] = []
        for key in ("requested_downloads", "requested_formats", "formats"):
            values = info.get(key)
            if not isinstance(values, list):
                continue
            for value in values:
                candidate = dimensions(value)
                if candidate is not None:
                    candidates.append(candidate)

        if not candidates:
            return None, None
        return max(candidates, key=lambda item: item[0] * item[1])

    @staticmethod
    def _is_downloaded_photo(
        stem: str, video_stems: set[str], info_by_stem: dict[str, dict[str, object]]
    ) -> bool:
        if stem in video_stems:
            return False
        info = info_by_stem.get(stem, {})
        extractor = str(info.get("extractor_key", "")).casefold()
        formats = info.get("formats")
        return (
            extractor.startswith("tiktokphoto")
            # The mirror serves photo posts as image entries; anything else it returns is
            # a video whose sibling image file is only a thumbnail.
            or (
                extractor.startswith("tiktokagegate")
                and f".{str(info.get('ext', '')).casefold()}" in PHOTO_EXTENSIONS
            )
            or (extractor.startswith("instagram") and not formats)
        )

    @staticmethod
    def _read_description(workdir: Path) -> str | None:
        for info_path in sorted(workdir.glob("*.info.json")):
            try:
                data = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for key in ("description", "title"):
                value = data.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return None

    @staticmethod
    def _raise_for_failure(stderr: str) -> None:
        message = stderr.casefold()
        if any(
            token in message
            for token in (
                "unable to load cookies",
                "failed to load cookies",
                "does not look like a netscape format",
                "failed to parse cookies",
                "could not open cookie file",
                "permission denied: cookies",
            )
        ):
            raise CookieConfigurationError
        if "max-filesize" in message or "larger than max-filesize" in message:
            raise DownloadLimitError
        if any(
            token in message
            for token in (
                "isn't available to everyone",
                "can't be seen by certain audiences",
                "age-restricted",
                "restricted audience",
            )
        ):
            raise PostRestrictedError
        if any(token in message for token in ("private", "login required", "not available")):
            raise PostUnavailableError
        if any(token in message for token in ("unsupported url", "no suitable extractor")):
            raise UnsupportedResourceError
        if any(token in message for token in ("timed out", "timeout")):
            raise TimeoutServiceError
        if "error:" in message:
            raise TemporaryPlatformError
        raise ServiceError
