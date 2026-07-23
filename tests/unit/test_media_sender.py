from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from aiogram.types import InputMediaVideo

from src.domain import MediaFile, MediaKind
from src.services.media_sender import MediaSender


@pytest.mark.asyncio
async def test_single_video_sends_explicit_dimensions() -> None:
    message = AsyncMock()
    media = MediaFile(
        path=Path("video.mp4"),
        kind=MediaKind.VIDEO,
        size=123,
        width=720,
        height=1280,
    )

    await MediaSender._send_single(message, media, "caption")

    message.answer_video.assert_awaited_once()
    assert message.answer_video.await_args.kwargs["width"] == 720
    assert message.answer_video.await_args.kwargs["height"] == 1280


@pytest.mark.asyncio
async def test_album_video_sends_explicit_dimensions() -> None:
    message = AsyncMock()
    media = (
        MediaFile(
            path=Path("video.mp4"),
            kind=MediaKind.VIDEO,
            size=123,
            width=720,
            height=1280,
        ),
        MediaFile(path=Path("photo.jpg"), kind=MediaKind.PHOTO, size=45),
    )

    await MediaSender._send_album(message, media, "caption")

    message.answer_media_group.assert_awaited_once()
    group = message.answer_media_group.await_args.kwargs["media"]
    video = group[0]
    assert isinstance(video, InputMediaVideo)
    assert video.width == 720
    assert video.height == 1280
