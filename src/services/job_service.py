from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram.types import Message

from src.domain import DownloadResult
from src.services.downloader import Downloader
from src.services.media_sender import MediaSender
from src.services.statistics import StatisticsService


class JobService:
    def __init__(
        self,
        downloader: Downloader,
        sender: MediaSender,
        statistics: StatisticsService,
        *,
        max_concurrent_jobs: int,
    ) -> None:
        self._downloader = downloader
        self._sender = sender
        self._statistics = statistics
        self._semaphore = asyncio.Semaphore(max_concurrent_jobs)

    async def process(self, message: Message, url: str, job_id: str, platform: str) -> None:
        user_id = message.from_user.id if message.from_user is not None else 0
        async with self.fetch(url, job_id, user_id, platform, "chat") as result:
            await self._sender.send(message, result)

    @asynccontextmanager
    async def fetch(
        self, url: str, job_id: str, user_id: int, platform: str, source: str
    ) -> AsyncIterator[DownloadResult]:
        await self._statistics.queued(job_id, user_id, platform, source)
        try:
            async with self._semaphore:
                await self._statistics.active(job_id)
                async with self._downloader.fetch(url, job_id) as result:
                    yield result
            await self._statistics.success(job_id)
        except BaseException as exc:
            await self._statistics.error(job_id, type(exc).__name__)
            raise
