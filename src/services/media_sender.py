from __future__ import annotations

from collections.abc import Iterable

from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import FSInputFile, Message
from aiogram.utils.media_group import MediaGroupBuilder

from src.domain import DownloadResult, MediaFile, MediaKind, SendFailedError

CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096
ALBUM_LIMIT = 10


def _chunks(value: str, limit: int) -> Iterable[str]:
    remaining = value
    while remaining:
        if len(remaining) <= limit:
            yield remaining
            return
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        yield remaining[:split_at]
        remaining = remaining[split_at:].lstrip("\n")


class MediaSender:
    async def send(self, message: Message, result: DownloadResult) -> None:
        description = result.description or ""
        caption = description[:CAPTION_LIMIT] or None
        remainder = description[CAPTION_LIMIT:]
        try:
            for start in range(0, len(result.media), ALBUM_LIMIT):
                batch = result.media[start : start + ALBUM_LIMIT]
                batch_caption = caption if start == 0 else None
                if len(batch) == 1:
                    await self._send_single(message, batch[0], batch_caption)
                else:
                    await self._send_album(message, batch, batch_caption)
            for text in _chunks(remainder, MESSAGE_LIMIT):
                await message.answer(text)
        except (TelegramBadRequest, TelegramNetworkError, OSError) as exc:
            raise SendFailedError from exc

    @staticmethod
    async def _send_single(message: Message, media: MediaFile, caption: str | None) -> None:
        source = FSInputFile(media.path)
        if media.kind is MediaKind.PHOTO:
            await message.answer_photo(source, caption=caption)
        else:
            await message.answer_video(
                source,
                caption=caption,
                width=media.width,
                height=media.height,
                supports_streaming=True,
            )

    @staticmethod
    async def _send_album(
        message: Message, media: tuple[MediaFile, ...], caption: str | None
    ) -> None:
        group = MediaGroupBuilder(caption=caption)
        for item in media:
            source = FSInputFile(item.path)
            if item.kind is MediaKind.PHOTO:
                group.add_photo(media=source)
            else:
                group.add_video(
                    media=source,
                    width=item.width,
                    height=item.height,
                    supports_streaming=True,
                )
        await message.answer_media_group(media=group.build())
