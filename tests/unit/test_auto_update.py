from pathlib import Path

import pytest

from src.bot import _update_notification
from src.services.auto_update import AutoUpdater, ProcessResult


class FakeRunner:
    def __init__(self, responses: dict[tuple[str, ...], ProcessResult]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, ...]] = []

    async def __call__(
        self, arguments: list[str], _workdir: Path, _timeout_seconds: int
    ) -> ProcessResult:
        call = tuple(arguments)
        self.calls.append(call)
        if arguments[0] != "git":
            return ProcessResult(0, "")
        return self.responses[tuple(arguments[1:])]


def test_owner_notification_confirms_update_and_restart() -> None:
    message = _update_notification("abc1234", "def5678")

    assert "обновился" in message
    assert "перезапустился" in message
    assert "abc1234 → def5678" in message


@pytest.mark.asyncio
async def test_update_fast_forwards_installs_and_requests_restart(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    runner = FakeRunner(
        {
            ("status", "--porcelain", "--untracked-files=no"): ProcessResult(0, ""),
            ("fetch", "--quiet"): ProcessResult(0, ""),
            ("rev-parse", "--verify", "HEAD"): ProcessResult(0, "old"),
            ("rev-parse", "--verify", "@{upstream}"): ProcessResult(0, "new"),
            ("merge-base", "--is-ancestor", "old", "new"): ProcessResult(0, ""),
            ("merge", "--ff-only", "--quiet", "@{upstream}"): ProcessResult(0, ""),
        }
    )
    updater = AutoUpdater(tmp_path, 120, runner=runner)

    update = await updater._check_once("old")

    assert update is not None
    assert update.previous_revision == "old"
    assert update.current_revision == "new"
    assert any(
        call[0].endswith("python.exe") or call[0].endswith("python") for call in runner.calls
    )


@pytest.mark.asyncio
async def test_dirty_worktree_is_not_updated(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    runner = FakeRunner(
        {
            ("status", "--porcelain", "--untracked-files=no"): ProcessResult(0, " M src/bot.py"),
        }
    )
    updater = AutoUpdater(tmp_path, 120, runner=runner)

    assert await updater._check_once("old") is None
    assert runner.calls == [("git", "status", "--porcelain", "--untracked-files=no")]


@pytest.mark.asyncio
async def test_non_fast_forward_update_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    runner = FakeRunner(
        {
            ("status", "--porcelain", "--untracked-files=no"): ProcessResult(0, ""),
            ("fetch", "--quiet"): ProcessResult(0, ""),
            ("rev-parse", "--verify", "HEAD"): ProcessResult(0, "local"),
            ("rev-parse", "--verify", "@{upstream}"): ProcessResult(0, "remote"),
            ("merge-base", "--is-ancestor", "local", "remote"): ProcessResult(1, ""),
        }
    )
    updater = AutoUpdater(tmp_path, 120, runner=runner)

    assert await updater._check_once("local") is None
    assert not any(call[0].endswith("python.exe") for call in runner.calls)
