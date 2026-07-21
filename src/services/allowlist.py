from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from src.config import OWNER_USER_ID, ConfigError
from src.domain import (
    AllowlistPersistenceError,
    InvalidTelegramUserIdError,
    OwnerOnlyError,
)


class AllowlistService:
    def __init__(self, initial_user_ids: frozenset[int], storage_path: Path) -> None:
        self._storage_path = storage_path
        self._lock = asyncio.Lock()
        self._user_ids = frozenset({OWNER_USER_ID, *initial_user_ids, *self._load()})

    def is_allowed(self, user_id: int) -> bool:
        return user_id in self._user_ids

    def list_user_ids(self) -> tuple[int, ...]:
        return tuple(sorted(self._user_ids))

    async def add(self, actor_id: int, user_id: int) -> bool:
        if actor_id != OWNER_USER_ID:
            raise OwnerOnlyError
        if user_id <= 0:
            raise InvalidTelegramUserIdError

        async with self._lock:
            if user_id in self._user_ids:
                return False
            updated = frozenset({*self._user_ids, user_id})
            try:
                await asyncio.to_thread(self._persist, updated)
            except OSError as exc:
                raise AllowlistPersistenceError from exc
            self._user_ids = updated
            return True

    def _load(self) -> set[int]:
        if not self._storage_path.exists():
            return set()
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError("ALLOWLIST_FILE повреждён или недоступен") from exc
        if not isinstance(raw, list) or any(
            not isinstance(value, int) or value <= 0 for value in raw
        ):
            raise ConfigError("ALLOWLIST_FILE должен содержать JSON-массив положительных ID")
        return set(raw)

    def _persist(self, user_ids: frozenset[int]) -> None:
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self._storage_path.with_suffix(f"{self._storage_path.suffix}.tmp")
        temporary_path.write_text(
            json.dumps(sorted(user_ids), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_path, self._storage_path)
        try:
            self._storage_path.chmod(0o600)
        except OSError:
            pass
