from __future__ import annotations

import logging
import secrets

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import Message

from src.config import Settings
from src.domain import AccessDeniedError, ServiceError
from src.services.job_service import JobService
from src.services.url_validator import UrlValidator

logger = logging.getLogger(__name__)


def build_router(settings: Settings, validator: UrlValidator, jobs: JobService) -> Router:
    router = Router(name=__name__)

    def ensure_allowed(message: Message) -> None:
        if message.from_user is None or message.from_user.id not in settings.allowed_user_ids:
            raise AccessDeniedError

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return
        await message.answer(
            "Отправьте одну ссылку на публичный Instagram post/reel или TikTok video/slideshow."
        )

    @router.message(F.text)
    async def handle_link(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return

        job_id = secrets.token_hex(6)
        try:
            url = await validator.resolve(message.text or "")
        except ServiceError as exc:
            await message.answer(exc.user_message)
            return

        status = await message.answer("Загружаю публикацию…")
        try:
            await jobs.process(message, url, job_id)
        except ServiceError as exc:
            logger.info("job=%s failed: %s", job_id, type(exc).__name__)
            await status.edit_text(exc.user_message)
        except Exception:
            logger.exception("job=%s failed unexpectedly", job_id)
            await status.edit_text(ServiceError.user_message)
        else:
            try:
                await status.delete()
            except TelegramBadRequest:
                pass

    @router.message()
    async def unsupported_message(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return
        await message.answer("Отправьте ссылку обычным текстовым сообщением.")

    return router
