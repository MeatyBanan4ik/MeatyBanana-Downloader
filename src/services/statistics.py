from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any


class StatisticsService:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        self._initialize()

    async def queued(self, job_id: str, user_id: int, platform: str, source: str) -> None:
        await asyncio.to_thread(self._queued, job_id, user_id, platform, source)

    async def active(self, job_id: str) -> None:
        await asyncio.to_thread(self._set_status, job_id, "active", None)

    async def success(self, job_id: str) -> None:
        await asyncio.to_thread(self._set_status, job_id, "success", None)

    async def error(self, job_id: str, error_type: str) -> None:
        await asyncio.to_thread(self._set_status, job_id, "error", error_type[:100])

    async def snapshot(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._snapshot)

    def _connect(self) -> sqlite3.Connection:
        database = sqlite3.connect(self._database_path, timeout=10)
        database.row_factory = sqlite3.Row
        database.execute("PRAGMA journal_mode=WAL")
        database.execute("PRAGMA busy_timeout=10000")
        return database

    def _initialize(self) -> None:
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as database:
            database.executescript(
                """
                CREATE TABLE IF NOT EXISTS requests (
                    job_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    platform TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('queued','active','success','error')),
                    error_type TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT,
                    finished_at TEXT
                );
                CREATE INDEX IF NOT EXISTS requests_user_platform
                    ON requests(user_id, platform);
                CREATE INDEX IF NOT EXISTS requests_status ON requests(status);
                """
            )
            database.execute(
                """UPDATE requests SET status='error', error_type='InterruptedByRestart',
                   finished_at=CURRENT_TIMESTAMP WHERE status IN ('queued', 'active')"""
            )

    def _queued(self, job_id: str, user_id: int, platform: str, source: str) -> None:
        with self._connect() as database:
            database.execute(
                """INSERT INTO requests(job_id, user_id, platform, source, status)
                   VALUES (?, ?, ?, ?, 'queued')""",
                (job_id, user_id, platform, source),
            )

    def _set_status(self, job_id: str, status: str, error_type: str | None) -> None:
        timestamp_column = "started_at" if status == "active" else "finished_at"
        with self._connect() as database:
            database.execute(
                f"""UPDATE requests SET status=?, error_type=?,
                    {timestamp_column}=CURRENT_TIMESTAMP WHERE job_id=?""",
                (status, error_type, job_id),
            )

    def _snapshot(self) -> dict[str, Any]:
        with self._connect() as database:
            summary_row = database.execute(
                """SELECT COUNT(*) AS total, SUM(status='success') AS success,
                          SUM(status='error') AS errors, SUM(status='queued') AS queued,
                          SUM(status='active') AS active FROM requests"""
            ).fetchone()
            summary = {key: value or 0 for key, value in dict(summary_row).items()}
            users = [
                dict(row)
                for row in database.execute(
                    """SELECT user_id, platform, COUNT(*) AS requests,
                              SUM(status='success') AS success, SUM(status='error') AS errors
                       FROM requests GROUP BY user_id, platform
                       ORDER BY requests DESC, user_id LIMIT 200"""
                )
            ]
            recent = [
                dict(row)
                for row in database.execute(
                    """SELECT user_id, platform, source, status, error_type, created_at
                       FROM requests ORDER BY created_at DESC LIMIT 50"""
                )
            ]
        return {"summary": summary, "users": users, "recent": recent}
