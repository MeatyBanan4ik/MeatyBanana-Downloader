from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

from src.config import OWNER_USER_ID, ConfigError
from src.domain import (
    AllowlistPersistenceError,
    InvalidTelegramUserIdError,
    OwnerNotRemovableError,
    OwnerOnlyError,
)


class AllowlistService:
    def __init__(
        self,
        initial_user_ids: frozenset[int],
        database_path: Path,
        legacy_storage_path: Path | None = None,
    ) -> None:
        self._database_path = database_path
        self._lock = asyncio.Lock()
        self._user_ids = self._initialize(initial_user_ids, legacy_storage_path)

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
            try:
                await asyncio.to_thread(self._persist, user_id)
            except (OSError, sqlite3.Error) as exc:
                raise AllowlistPersistenceError from exc
            self._user_ids = frozenset({*self._user_ids, user_id})
            return True

    async def remove(self, actor_id: int, user_id: int) -> bool:
        if actor_id != OWNER_USER_ID:
            raise OwnerOnlyError
        if user_id == OWNER_USER_ID:
            raise OwnerNotRemovableError

        async with self._lock:
            if user_id not in self._user_ids:
                return False
            try:
                await asyncio.to_thread(self._delete, user_id)
            except (OSError, sqlite3.Error) as exc:
                raise AllowlistPersistenceError from exc
            self._user_ids = self._user_ids - {user_id}
            return True

    def _connect(self) -> sqlite3.Connection:
        database = sqlite3.connect(self._database_path, timeout=10)
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA busy_timeout=10000")
        return database

    def _initialize(
        self, initial_user_ids: frozenset[int], legacy_storage_path: Path | None
    ) -> frozenset[int]:
        legacy_user_ids = self._load_legacy(legacy_storage_path)
        user_ids = {OWNER_USER_ID, *initial_user_ids, *legacy_user_ids}
        try:
            self._database_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as database:
                database.execute(
                    """CREATE TABLE IF NOT EXISTS allowlist (
                        user_id INTEGER PRIMARY KEY,
                        added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )"""
                )
                database.executemany(
                    "INSERT OR IGNORE INTO allowlist(user_id) VALUES (?)",
                    ((user_id,) for user_id in user_ids),
                )
                stored = {row[0] for row in database.execute("SELECT user_id FROM allowlist")}
        except (OSError, sqlite3.Error) as exc:
            raise ConfigError("DATABASE_FILE недоступен или повреждён") from exc
        return frozenset(stored)

    @staticmethod
    def _load_legacy(storage_path: Path | None) -> set[int]:
        if storage_path is None or not storage_path.exists():
            return set()
        try:
            raw = json.loads(storage_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError("ALLOWLIST_FILE повреждён или недоступен") from exc
        if not isinstance(raw, list) or any(
            not isinstance(value, int) or value <= 0 for value in raw
        ):
            raise ConfigError("ALLOWLIST_FILE должен содержать JSON-массив положительных ID")
        return set(raw)

    def _persist(self, user_id: int) -> None:
        with self._connect() as database:
            database.execute("INSERT OR IGNORE INTO allowlist(user_id) VALUES (?)", (user_id,))

    def _delete(self, user_id: int) -> None:
        with self._connect() as database:
            database.execute("DELETE FROM allowlist WHERE user_id = ?", (user_id,))
