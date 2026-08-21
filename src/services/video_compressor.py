from __future__ import annotations

import asyncio
import math
import os
from pathlib import Path

from src.domain import DownloadLimitError, ServiceError, TimeoutServiceError

TELEGRAM_BOT_UPLOAD_LIMIT_BYTES = 50_000_000
TELEGRAM_VIDEO_TARGET_BYTES = 49_000_000
DEFAULT_AUDIO_BITRATE = 128_000
MIN_AUDIO_BITRATE = 32_000
MIN_VIDEO_BITRATE = 100_000
MUXING_PAYLOAD_RATIO = 0.98


class _OutputTooLargeError(Exception):
    pass


def _file_size(path: Path) -> int | None:
    try:
        return path.stat().st_size if path.is_file() else None
    except OSError:
        return None


def _video_arguments(source: Path) -> list[str]:
    return [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-vf",
        ("scale=trunc(iw*sar/2)*2:trunc(ih/2)*2,setsar=1,format=yuv420p"),
    ]


def _transcode_arguments(source: Path, destination: Path) -> list[str]:
    return [
        *_video_arguments(source),
        "-crf",
        "18",
        "-map",
        "0:a:0?",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(destination),
    ]


def _probe_arguments(source: Path) -> list[str]:
    return [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(source),
    ]


def _target_bitrates(duration_seconds: float, target_bytes: int) -> tuple[int, int]:
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ServiceError("ffprobe returned an invalid video duration")
    payload_bitrate = int(target_bytes * 8 * MUXING_PAYLOAD_RATIO / duration_seconds)
    audio_bitrate = min(
        DEFAULT_AUDIO_BITRATE,
        max(MIN_AUDIO_BITRATE, payload_bitrate // 10),
    )
    video_bitrate = payload_bitrate - audio_bitrate
    if video_bitrate < MIN_VIDEO_BITRATE:
        raise DownloadLimitError
    return video_bitrate, audio_bitrate


def _two_pass_arguments(
    source: Path,
    destination: Path,
    passlog: Path,
    video_bitrate: int,
    audio_bitrate: int,
    pass_number: int,
) -> list[str]:
    arguments = [
        *_video_arguments(source),
        "-b:v",
        str(video_bitrate),
        "-pass",
        str(pass_number),
        "-passlogfile",
        str(passlog),
    ]
    if pass_number == 1:
        return [*arguments, "-an", "-f", "null", os.devnull]
    return [
        *arguments,
        "-map",
        "0:a:0?",
        "-c:a",
        "aac",
        "-b:a",
        str(audio_bitrate),
        "-movflags",
        "+faststart",
        str(destination),
    ]


async def _run_ffmpeg(
    arguments: list[str],
    output_path: Path | None = None,
    max_output_bytes: int | None = None,
) -> None:
    try:
        process = await asyncio.create_subprocess_exec(
            *arguments,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ServiceError from exc

    communicate = asyncio.create_task(process.communicate())
    try:
        while not communicate.done():
            if output_path is not None and max_output_bytes is not None:
                output_size = await asyncio.to_thread(_file_size, output_path)
                if output_size is not None and output_size > max_output_bytes:
                    process.kill()
                    await communicate
                    raise _OutputTooLargeError
            try:
                await asyncio.wait_for(asyncio.shield(communicate), timeout=0.2)
            except TimeoutError:
                continue
        _, stderr = await communicate
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await communicate
        raise

    if process.returncode != 0:
        raise ServiceError(stderr.decode("utf-8", errors="replace")[-16_000:])
    if output_path is not None:
        output_size = await asyncio.to_thread(_file_size, output_path)
        if output_size is None:
            raise ServiceError("ffmpeg did not create an output file")
        if max_output_bytes is not None and output_size > max_output_bytes:
            raise _OutputTooLargeError


async def _probe_duration(source: Path) -> float:
    try:
        process = await asyncio.create_subprocess_exec(
            *_probe_arguments(source),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise ServiceError from exc
    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    if process.returncode != 0:
        raise ServiceError(stderr.decode("utf-8", errors="replace")[-16_000:])
    try:
        return float(stdout.decode("ascii").strip())
    except (UnicodeDecodeError, ValueError) as exc:
        raise ServiceError("ffprobe did not return the video duration") from exc


async def _capture_ffprobe(arguments: list[str]) -> str | None:
    """Return ffprobe output, or None when the file cannot be inspected."""
    try:
        process = await asyncio.create_subprocess_exec(
            *arguments,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError:
        return None
    try:
        stdout, _stderr = await process.communicate()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    if process.returncode != 0:
        return None
    try:
        return stdout.decode("ascii").strip()
    except UnicodeDecodeError:
        return None


async def probe_dimensions(source: Path) -> tuple[int | None, int | None]:
    """Read the pixel size of a video, or (None, None) when ffprobe cannot tell."""
    output = await _capture_ffprobe(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0:s=x",
            str(source),
        ]
    )
    if output is None:
        return None, None
    try:
        width, height = (int(value) for value in output.split("x"))
    except ValueError:
        return None, None
    if width <= 0 or height <= 0:
        return None, None
    return width, height


async def probe_has_audio(source: Path) -> bool | None:
    """Tell whether a video carries an audio track, or None when ffprobe cannot tell."""
    output = await _capture_ffprobe(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(source),
        ]
    )
    if output is None:
        return None
    return bool(output)


def _remove_passlogs(passlog: Path) -> None:
    for path in passlog.parent.glob(f"{passlog.name}*"):
        path.unlink(missing_ok=True)


async def transcode_for_telegram(
    source: Path,
    destination: Path,
    timeout_seconds: int,
    max_bytes: int,
) -> None:
    hard_limit = min(max_bytes, TELEGRAM_BOT_UPLOAD_LIMIT_BYTES)
    target_bytes = min(TELEGRAM_VIDEO_TARGET_BYTES, int(hard_limit * 0.98))
    if target_bytes <= 0:
        raise DownloadLimitError

    passlog = destination.with_suffix(".passlog")
    try:
        async with asyncio.timeout(timeout_seconds):
            try:
                source_size = await asyncio.to_thread(lambda: source.stat().st_size)
            except OSError as exc:
                raise ServiceError from exc

            if source_size <= target_bytes:
                try:
                    await _run_ffmpeg(
                        _transcode_arguments(source, destination),
                        destination,
                        target_bytes,
                    )
                    return
                except _OutputTooLargeError:
                    await asyncio.to_thread(destination.unlink, missing_ok=True)

            duration = await _probe_duration(source)
            video_bitrate, audio_bitrate = _target_bitrates(duration, target_bytes)
            await _run_ffmpeg(
                _two_pass_arguments(
                    source,
                    destination,
                    passlog,
                    video_bitrate,
                    audio_bitrate,
                    1,
                )
            )
            await _run_ffmpeg(
                _two_pass_arguments(
                    source,
                    destination,
                    passlog,
                    video_bitrate,
                    audio_bitrate,
                    2,
                ),
                destination,
                hard_limit,
            )
    except TimeoutError as exc:
        raise TimeoutServiceError from exc
    except _OutputTooLargeError as exc:
        raise DownloadLimitError from exc
    finally:
        await asyncio.to_thread(_remove_passlogs, passlog)

    output_size = await asyncio.to_thread(_file_size, destination)
    if output_size is None or output_size > hard_limit:
        raise DownloadLimitError
