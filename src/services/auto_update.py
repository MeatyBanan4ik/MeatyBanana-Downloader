from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

COMMAND_TIMEOUT_SECONDS = 60
INSTALL_TIMEOUT_SECONDS = 300


@dataclass(frozen=True, slots=True)
class ProcessResult:
    returncode: int
    stdout: str


@dataclass(frozen=True, slots=True)
class UpdateResult:
    previous_revision: str
    current_revision: str


Runner = Callable[[list[str], Path, int], Awaitable[ProcessResult]]


async def run_process(arguments: list[str], workdir: Path, timeout_seconds: int) -> ProcessResult:
    process = await asyncio.create_subprocess_exec(
        *arguments,
        cwd=workdir,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    communicate = asyncio.create_task(process.communicate())
    try:
        async with asyncio.timeout(timeout_seconds):
            stdout, _ = await communicate
    except TimeoutError:
        if process.returncode is None:
            process.kill()
        await communicate
        return ProcessResult(1, "")
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await communicate
        raise
    return ProcessResult(
        returncode=process.returncode or 0,
        stdout=stdout.decode("utf-8", errors="replace").strip(),
    )


class AutoUpdater:
    def __init__(
        self,
        repository: Path,
        interval_seconds: int,
        *,
        runner: Runner = run_process,
    ) -> None:
        self._repository = repository
        self._interval_seconds = interval_seconds
        self._runner = runner

    async def run(self) -> UpdateResult | None:
        if not (self._repository / ".git").exists():
            logger.info("Автообновление недоступно: запуск выполнен не из Git-репозитория")
            return None

        running_revision = await self._revision("HEAD")
        if running_revision is None:
            logger.warning("Автообновление отключено: не удалось определить текущую версию")
            return None

        while True:
            await asyncio.sleep(self._interval_seconds)
            try:
                update = await self._check_once(running_revision)
                if update is not None:
                    return update
            except OSError:
                logger.warning("Не удалось запустить проверку автообновления")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Непредвиденная ошибка автообновления")

    async def _check_once(self, running_revision: str) -> UpdateResult | None:
        status = await self._git("status", "--porcelain", "--untracked-files=no")
        if status.returncode != 0:
            logger.warning("Автообновление пропущено: не удалось проверить рабочую копию")
            return None
        if status.stdout:
            logger.warning("Автообновление пропущено: в рабочей копии есть локальные изменения")
            return None

        fetch = await self._git("fetch", "--quiet")
        if fetch.returncode != 0:
            logger.warning("Не удалось проверить наличие новой версии")
            return None

        local_revision = await self._revision("HEAD")
        upstream_revision = await self._revision("@{upstream}")
        if local_revision is None or upstream_revision is None:
            logger.warning("Автообновление пропущено: для ветки не настроен upstream")
            return None
        if local_revision == running_revision and local_revision == upstream_revision:
            return None

        if local_revision != upstream_revision:
            ancestor = await self._git(
                "merge-base", "--is-ancestor", local_revision, upstream_revision
            )
            if ancestor.returncode != 0:
                logger.warning("Автообновление пропущено: требуется ручное объединение веток")
                return None
            merge = await self._git("merge", "--ff-only", "--quiet", "@{upstream}")
            if merge.returncode != 0:
                logger.warning("Не удалось применить найденное обновление")
                return None

        install = await self._runner(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-e",
                ".",
            ],
            self._repository,
            INSTALL_TIMEOUT_SECONDS,
        )
        if install.returncode != 0:
            logger.warning("Новая версия загружена, но зависимости пока не обновлены")
            return None

        logger.info("Новая версия установлена; бот перезапускается")
        return UpdateResult(running_revision, upstream_revision)

    async def _revision(self, reference: str) -> str | None:
        result = await self._git("rev-parse", "--verify", reference)
        return result.stdout if result.returncode == 0 and result.stdout else None

    async def _git(self, *arguments: str) -> ProcessResult:
        return await self._runner(
            ["git", *arguments],
            self._repository,
            COMMAND_TIMEOUT_SECONDS,
        )
