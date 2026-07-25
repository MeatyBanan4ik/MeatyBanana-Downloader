from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import suppress
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramAPIError

from src.config import OWNER_USER_ID, ConfigError, Settings
from src.handlers import build_inline_router, build_router
from src.middleware.deduplication import DeduplicationMiddleware
from src.services.allowlist import AllowlistService
from src.services.auto_update import AutoUpdater
from src.services.downloader import Downloader
from src.services.inline_media import InlineMediaService
from src.services.job_service import JobService
from src.services.log_maintenance import maintain_log_file
from src.services.media_sender import MediaSender
from src.services.statistics import StatisticsService
from src.services.url_validator import UrlValidator
from src.services.webui import OwnerWebUI

logger = logging.getLogger(__name__)
AUTO_UPDATED_FROM_ENV = "BOT_AUTO_UPDATED_FROM"
AUTO_UPDATED_TO_ENV = "BOT_AUTO_UPDATED_TO"
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def _update_notification(previous_revision: str, current_revision: str) -> str:
    previous = previous_revision or "неизвестна"
    return (
        "✅ Бот автоматически обновился и успешно перезапустился."
        f"\nВерсия: {previous} → {current_revision}"
    )


async def main() -> None:
    updated_from = os.environ.pop(AUTO_UPDATED_FROM_ENV, "")
    updated_to = os.environ.pop(AUTO_UPDATED_TO_ENV, "")
    settings = Settings.from_env()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    downloader = Downloader(
        max_download_bytes=settings.max_download_bytes,
        timeout_seconds=settings.download_timeout_seconds,
        cookies_file=settings.cookies_file,
    )
    statistics = StatisticsService(settings.database_file)
    jobs = JobService(
        downloader,
        MediaSender(),
        statistics,
        max_concurrent_jobs=settings.max_concurrent_jobs,
    )
    allowlist = AllowlistService(
        settings.allowed_user_ids,
        settings.database_file,
        settings.legacy_allowlist_file,
    )
    dispatcher = Dispatcher()
    dispatcher.update.outer_middleware(DeduplicationMiddleware())
    dispatcher.include_router(
        build_router(
            UrlValidator(),
            jobs,
            allowlist,
            settings.webui_public_url,
            settings.webui_enabled,
            settings.webui_port,
        )
    )
    dispatcher.include_router(
        build_inline_router(
            UrlValidator(),
            allowlist,
            InlineMediaService(jobs, settings.inline_cache_chat_id),
        )
    )

    bot = Bot(token=settings.bot_token)
    webui = (
        OwnerWebUI(
            statistics,
            allowlist,
            settings.bot_token,
            settings.webui_host,
            settings.webui_port,
            require_telegram_auth=settings.webui_public_url is not None,
        )
        if settings.webui_enabled
        else None
    )
    log_maintenance: asyncio.Task[None] | None = None
    if settings.log_file is not None:
        log_maintenance = asyncio.create_task(
            maintain_log_file(settings.log_file, settings.log_max_bytes)
        )
    restart_requested = asyncio.Event()
    auto_update: asyncio.Task[None] | None = None

    async def monitor_updates() -> None:
        update = await AutoUpdater(REPOSITORY_ROOT, settings.auto_update_interval_seconds).run()
        if update is None:
            return
        os.environ[AUTO_UPDATED_FROM_ENV] = update.previous_revision[:7]
        os.environ[AUTO_UPDATED_TO_ENV] = update.current_revision[:7]
        restart_requested.set()
        await dispatcher.stop_polling()

    if settings.auto_update_enabled:
        auto_update = asyncio.create_task(monitor_updates())
    try:
        if webui is not None:
            await webui.start()
        if updated_to:
            try:
                await bot.send_message(
                    OWNER_USER_ID,
                    _update_notification(updated_from, updated_to),
                )
            except TelegramAPIError:
                logger.warning("Не удалось отправить владельцу уведомление об автообновлении")
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        if auto_update is not None:
            auto_update.cancel()
            with suppress(asyncio.CancelledError):
                await auto_update
        if log_maintenance is not None:
            log_maintenance.cancel()
        if webui is not None:
            await webui.stop()
        await bot.session.close()

    if restart_requested.is_set():
        logger.info("Перезапуск процесса после автообновления")
        os.execv(sys.executable, [sys.executable, "-m", "src.bot"])


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConfigError as error:
        raise SystemExit(f"Ошибка конфигурации: {error}") from error
