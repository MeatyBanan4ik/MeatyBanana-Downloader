from __future__ import annotations

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import FSInputFile, InputMediaPhoto, InputMediaVideo, Message

from src.domain import MediaKind, SendFailedError
from src.services.job_service import JobService

CAPTION_LIMIT = 1024


class InlineMediaService:
    def __init__(self, jobs: JobService, cache_chat_id: int | str) -> None:
        self._jobs = jobs
        self._cache_chat_id = cache_chat_id

    async def process(
        self,
        bot: Bot,
        inline_message_id: str,
        url: str,
        job_id: str,
        user_id: int,
        platform: str,
    ) -> None:
        cached_message: Message | None = None
        try:
            async with self._jobs.fetch(url, job_id, user_id, platform, "inline") as result:
                item = result.media[0]
                caption = (result.description or "")[:CAPTION_LIMIT] or None
                if len(result.media) > 1:
                    note = "\n\nВ inline-режиме отправлен первый элемент альбома."
                    caption = ((caption or "")[: CAPTION_LIMIT - len(note)] + note).lstrip()

                if item.kind is MediaKind.VIDEO:
                    cached_message = await bot.send_video(
                        self._cache_chat_id,
                        FSInputFile(item.path),
                        disable_notification=True,
                        width=item.width,
                        height=item.height,
                        supports_streaming=True,
                    )
                    if cached_message.video is None:
                        raise SendFailedError
                    media = InputMediaVideo(
                        media=cached_message.video.file_id,
                        caption=caption,
                        width=item.width,
                        height=item.height,
                        supports_streaming=True,
                    )
                else:
                    cached_message = await bot.send_photo(
                        self._cache_chat_id,
                        FSInputFile(item.path),
                        disable_notification=True,
                    )
                    if not cached_message.photo:
                        raise SendFailedError
                    media = InputMediaPhoto(media=cached_message.photo[-1].file_id, caption=caption)

                await bot.edit_message_media(inline_message_id=inline_message_id, media=media)
        except (TelegramBadRequest, TelegramNetworkError, OSError) as exc:
            raise SendFailedError from exc
        finally:
            if cached_message is not None:
                try:
                    await cached_message.delete()
                except (TelegramBadRequest, TelegramNetworkError):
                    pass
