from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update


class DeduplicationMiddleware(BaseMiddleware):
    def __init__(self, *, ttl_seconds: int = 600, max_entries: int = 10_000) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._seen: OrderedDict[int, float] = OrderedDict()
        self._lock = asyncio.Lock()

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not isinstance(event, Update):
            return await handler(event, data)
        now = time.monotonic()
        async with self._lock:
            cutoff = now - self._ttl_seconds
            while self._seen and next(iter(self._seen.values())) < cutoff:
                self._seen.popitem(last=False)
            if event.update_id in self._seen:
                return None
            self._seen[event.update_id] = now
            while len(self._seen) > self._max_entries:
                self._seen.popitem(last=False)
        return await handler(event, data)
