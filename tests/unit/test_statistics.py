from pathlib import Path

import pytest

from src.services.statistics import StatisticsService


@pytest.mark.asyncio
async def test_statistics_tracks_queue_success_and_errors(tmp_path: Path) -> None:
    statistics = StatisticsService(tmp_path / "stats.sqlite3")

    await statistics.queued("one", 42, "youtube", "inline")
    await statistics.active("one")
    await statistics.success("one")
    await statistics.queued("two", 42, "facebook", "chat")
    await statistics.error("two", "DownloadError")

    snapshot = await statistics.snapshot()

    assert snapshot["summary"] == {
        "total": 2,
        "success": 1,
        "errors": 1,
        "queued": 0,
        "active": 0,
    }
    assert {row["platform"] for row in snapshot["users"]} == {"youtube", "facebook"}
    assert all("url" not in row for row in snapshot["recent"])


def test_restart_marks_incomplete_jobs_as_errors(tmp_path: Path) -> None:
    import asyncio

    database = tmp_path / "stats.sqlite3"
    first = StatisticsService(database)
    asyncio.run(first.queued("job", 42, "instagram", "chat"))

    restarted = StatisticsService(database)
    snapshot = asyncio.run(restarted.snapshot())

    assert snapshot["summary"]["errors"] == 1
    assert snapshot["recent"][0]["error_type"] == "InterruptedByRestart"
