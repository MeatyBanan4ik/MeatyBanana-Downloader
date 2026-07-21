from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from aiogram.types import Message

from src.domain import DownloadResult
from src.services.downloader import Downloader
from src.services.media_sender import MediaSender


class JobService:
    def __init__(
        self, downloader: Downloader, sender: MediaSender, *, max_concurrent_jobs: int
    ) -> None:
        self._downloader = downloader
        self._sender = sender
        self._semaphore = asyncio.Semaphore(max_concurrent_jobs)

    async def process(self, message: Message, url: str, job_id: str) -> None:
        async with self.fetch(url, job_id) as result:
            await self._sender.send(message, result)

    @asynccontextmanager
    async def fetch(self, url: str, job_id: str) -> AsyncIterator[DownloadResult]:
        async with self._semaphore:
            async with self._downloader.fetch(url, job_id) as result:
                yield result
