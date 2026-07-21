from __future__ import annotations

import hashlib
import logging
import secrets

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import (
    CallbackQuery,
    ChosenInlineResult,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQuery,
    InlineQueryResultArticle,
    InputTextMessageContent,
)

from src.domain import ServiceError
from src.services.allowlist import AllowlistService
from src.services.inline_media import InlineMediaService
from src.services.url_validator import UrlValidator

logger = logging.getLogger(__name__)
INLINE_CALLBACK = "inline_processing"
RESULT_PREFIX = "download:"


def build_inline_result(url: str) -> InlineQueryResultArticle:
    digest = hashlib.sha256(url.encode()).hexdigest()[:32]
    return InlineQueryResultArticle(
        id=f"{RESULT_PREFIX}{digest}",
        title="Скачать и отправить публикацию",
        description=url,
        input_message_content=InputTextMessageContent(message_text="⏳ Загружаю публикацию…"),
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="Обработка…", callback_data=INLINE_CALLBACK)]
            ]
        ),
    )


def build_inline_router(
    validator: UrlValidator,
    allowlist: AllowlistService,
    inline_media: InlineMediaService,
) -> Router:
    router = Router(name=__name__)

    @router.inline_query()
    async def inline_query(query: InlineQuery) -> None:
        if not allowlist.is_allowed(query.from_user.id):
            await query.answer([], cache_time=0, is_personal=True)
            return
        try:
            url = validator.preview(query.query)
        except ServiceError:
            await query.answer([], cache_time=0, is_personal=True)
            return
        await query.answer([build_inline_result(url)], cache_time=0, is_personal=True)

    @router.chosen_inline_result()
    async def chosen_result(result: ChosenInlineResult, bot: Bot) -> None:
        if (
            not result.result_id.startswith(RESULT_PREFIX)
            or not allowlist.is_allowed(result.from_user.id)
            or result.inline_message_id is None
        ):
            return
        job_id = secrets.token_hex(6)
        try:
            url = await validator.resolve(result.query)
            await inline_media.process(
                bot,
                result.inline_message_id,
                url,
                job_id,
                result.from_user.id,
                validator.platform_for_url(url),
            )
        except ServiceError as exc:
            logger.info("inline_job=%s failed: %s", job_id, type(exc).__name__)
            try:
                await bot.edit_message_text(
                    inline_message_id=result.inline_message_id,
                    text=exc.user_message,
                )
            except (TelegramBadRequest, TelegramNetworkError):
                pass
        except Exception:
            logger.exception("inline_job=%s failed unexpectedly", job_id)
            try:
                await bot.edit_message_text(
                    inline_message_id=result.inline_message_id,
                    text=ServiceError.user_message,
                )
            except (TelegramBadRequest, TelegramNetworkError):
                pass

    @router.callback_query(F.data == INLINE_CALLBACK)
    async def inline_status(callback: CallbackQuery) -> None:
        await callback.answer("Публикация загружается…")

    return router
