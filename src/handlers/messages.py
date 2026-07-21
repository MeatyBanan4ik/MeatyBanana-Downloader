from __future__ import annotations

import logging
import re
import secrets

from aiogram import F, Router
from aiogram.enums import MessageEntityType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import Message, MessageEntity

from src.config import Settings
from src.domain import AccessDeniedError, InvalidUrlError, ServiceError
from src.services.job_service import JobService
from src.services.url_validator import UrlValidator

logger = logging.getLogger(__name__)
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
TRAILING_PUNCTUATION = ".,;:!?)]}»"


def extract_single_url(text: str | None, entities: list[MessageEntity] | None) -> str:
    if not text:
        raise InvalidUrlError

    urls: list[str] = []
    for entity in entities or []:
        if entity.type == MessageEntityType.TEXT_LINK and entity.url:
            urls.append(entity.url)
        elif entity.type == MessageEntityType.URL:
            urls.append(entity.extract_from(text))

    if not urls:
        urls = [match.group(0).rstrip(TRAILING_PUNCTUATION) for match in URL_PATTERN.finditer(text)]
    if len(urls) != 1:
        raise InvalidUrlError
    return urls[0]


def build_router(settings: Settings, validator: UrlValidator, jobs: JobService) -> Router:
    router = Router(name=__name__)

    def ensure_allowed(message: Message) -> None:
        if message.from_user is None or message.from_user.id not in settings.allowed_user_ids:
            raise AccessDeniedError

    async def process_url(message: Message, raw_url: str) -> None:
        job_id = secrets.token_hex(6)
        try:
            url = await validator.resolve(raw_url)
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

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return
        await message.answer(
            "Пришлите одну ссылку или ответьте командой /download на сообщение со ссылкой."
        )

    @router.message(Command("download", "d"))
    async def download_replied_link(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return

        replied = message.reply_to_message
        if replied is None:
            await message.answer("Ответьте командой /download на сообщение с одной ссылкой.")
            return
        text = replied.text if replied.text is not None else replied.caption
        entities = replied.entities if replied.text is not None else replied.caption_entities
        try:
            raw_url = extract_single_url(text, entities)
        except InvalidUrlError as exc:
            await message.answer(exc.user_message)
            return
        await process_url(message, raw_url)

    @router.message(F.text)
    async def handle_link(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return
        await process_url(message, message.text or "")

    @router.message()
    async def unsupported_message(message: Message) -> None:
        try:
            ensure_allowed(message)
        except AccessDeniedError as exc:
            await message.answer(exc.user_message)
            return
        await message.answer("Отправьте ссылку текстом или используйте reply-команду /download.")

    return router
