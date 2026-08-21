from __future__ import annotations

import logging
import re
import secrets

from aiogram import F, Router
from aiogram.enums import MessageEntityType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    MessageEntity,
    WebAppInfo,
)

from src.config import OWNER_USER_ID
from src.domain import (
    AccessDeniedError,
    InvalidTelegramUserIdError,
    InvalidUrlError,
    OwnerOnlyError,
    ServiceError,
)
from src.services.allowlist import AllowlistService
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


def parse_allow_target(text: str | None, replied_user_id: int | None) -> int:
    parts = (text or "").split(maxsplit=1)
    raw_user_id = parts[1].strip() if len(parts) == 2 else ""
    if raw_user_id:
        try:
            user_id = int(raw_user_id)
        except ValueError as exc:
            raise InvalidTelegramUserIdError from exc
    elif replied_user_id is not None:
        user_id = replied_user_id
    else:
        raise InvalidTelegramUserIdError
    if user_id <= 0:
        raise InvalidTelegramUserIdError
    return user_id


def build_router(
    validator: UrlValidator,
    jobs: JobService,
    allowlist: AllowlistService,
    webui_public_url: str | None = None,
    webui_enabled: bool = False,
    webui_port: int = 8080,
) -> Router:
    router = Router(name=__name__)

    def ensure_allowed(message: Message) -> None:
        if message.from_user is None or not allowlist.is_allowed(message.from_user.id):
            raise AccessDeniedError

    def ensure_owner(message: Message) -> int:
        if message.from_user is None or message.from_user.id != OWNER_USER_ID:
            raise OwnerOnlyError
        return message.from_user.id

    async def process_url(message: Message, raw_url: str) -> None:
        job_id = secrets.token_hex(6)
        try:
            url = await validator.resolve(raw_url)
        except ServiceError as exc:
            await message.answer(exc.user_message)
            return

        status = await message.answer("Загружаю публикацию…")
        try:
            await jobs.process(message, url, job_id, validator.platform_for_url(url))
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
        markup = None
        if message.from_user and message.from_user.id == OWNER_USER_ID and webui_public_url:
            markup = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="📊 Открыть статистику",
                            web_app=WebAppInfo(url=webui_public_url),
                        )
                    ]
                ]
            )
        await message.answer(
            "Пришлите ссылку Instagram (пост, reels, сторис), TikTok, YouTube Shorts или Facebook.",
            reply_markup=markup,
        )

    @router.message(Command("admin"))
    async def admin(message: Message) -> None:
        try:
            ensure_owner(message)
        except OwnerOnlyError as exc:
            await message.answer(exc.user_message)
            return
        if not webui_public_url:
            if webui_enabled:
                await message.answer(
                    f"WebUI работает локально: http://localhost:{webui_port}\n"
                    "Откройте этот адрес в браузере на машине с ботом."
                )
            else:
                await message.answer("WebUI выключен. Задайте WEBUI_ENABLED=true в .env.")
            return
        markup = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="📊 Открыть WebUI",
                        web_app=WebAppInfo(url=webui_public_url),
                    )
                ]
            ]
        )
        await message.answer("Панель владельца:", reply_markup=markup)

    @router.message(Command("allow"))
    async def allow_user(message: Message) -> None:
        try:
            actor_id = ensure_owner(message)
            replied_user = message.reply_to_message.from_user if message.reply_to_message else None
            if replied_user is not None and replied_user.is_bot:
                raise InvalidTelegramUserIdError
            target_id = parse_allow_target(
                message.text, replied_user.id if replied_user is not None else None
            )
            added = await allowlist.add(actor_id, target_id)
        except ServiceError as exc:
            await message.answer(exc.user_message)
            return
        if added:
            await message.answer(f"Пользователь {target_id} добавлен в белый список.")
        else:
            await message.answer(f"Пользователь {target_id} уже есть в белом списке.")

    @router.message(Command("allowlist"))
    async def show_allowlist(message: Message) -> None:
        try:
            ensure_owner(message)
        except OwnerOnlyError as exc:
            await message.answer(exc.user_message)
            return
        user_ids = "\n".join(str(user_id) for user_id in allowlist.list_user_ids())
        await message.answer(f"Белый список:\n{user_ids}")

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
