from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher

from src.config import ConfigError, Settings
from src.handlers import build_router
from src.middleware.deduplication import DeduplicationMiddleware
from src.services.downloader import Downloader
from src.services.job_service import JobService
from src.services.media_sender import MediaSender
from src.services.url_validator import UrlValidator


async def main() -> None:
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
    jobs = JobService(
        downloader,
        MediaSender(),
        max_concurrent_jobs=settings.max_concurrent_jobs,
    )
    dispatcher = Dispatcher()
    dispatcher.update.outer_middleware(DeduplicationMiddleware())
    dispatcher.include_router(build_router(settings, UrlValidator(), jobs))

    bot = Bot(token=settings.bot_token)
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ConfigError as error:
        raise SystemExit(f"Ошибка конфигурации: {error}") from error
