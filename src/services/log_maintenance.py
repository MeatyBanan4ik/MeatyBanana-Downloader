from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_CHECK_INTERVAL_SECONDS = 60.0


def trim_log_file(path: Path, max_bytes: int) -> bool:
    """Обрезать лог-файл на месте, если он превысил ``max_bytes``.

    Сохраняется последняя половина лимита, чтобы недавние строки уцелели и порог
    не срабатывал сразу же снова. Файл перезаписывается по месту (тот же inode),
    поэтому перенаправление оболочки ``>> файл`` (режим O_APPEND в ``run.sh``)
    продолжает писать в конец без потери дескриптора.

    Возвращает ``True``, если обрезка произошла.
    """
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return False
    if size <= max_bytes:
        return False

    keep = max(max_bytes // 2, 1)
    try:
        with path.open("r+b") as handle:
            handle.seek(-keep, os.SEEK_END)
            tail = handle.read()
            # Отбрасываем возможную неполную первую строку ради корректного начала.
            newline = tail.find(b"\n")
            if 0 <= newline < len(tail) - 1:
                tail = tail[newline + 1 :]
            handle.seek(0)
            handle.write(tail)
            handle.truncate()
    except OSError:
        logger.warning("Не удалось обрезать лог-файл %s", path, exc_info=True)
        return False

    logger.info("Лог-файл %s превысил %d байт и был обрезан", path, max_bytes)
    return True


async def maintain_log_file(
    path: Path,
    max_bytes: int,
    interval_seconds: float = DEFAULT_CHECK_INTERVAL_SECONDS,
) -> None:
    """Периодически обрезать лог-файл, пока задача не будет отменена."""
    while True:
        await asyncio.sleep(interval_seconds)
        trim_log_file(path, max_bytes)
