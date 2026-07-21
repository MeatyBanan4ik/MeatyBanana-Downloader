from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

OWNER_USER_ID = 214580153


class ConfigError(ValueError):
    """Raised when environment configuration is invalid."""


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} должен быть целым числом") from exc
    if value <= 0:
        raise ConfigError(f"{name} должен быть больше нуля")
    return value


def _allowed_users(raw: str | None) -> frozenset[int]:
    users = {OWNER_USER_ID}
    if not raw or not raw.strip():
        return frozenset(users)
    for part in raw.split(","):
        try:
            user_id = int(part.strip())
        except ValueError as exc:
            raise ConfigError(
                "ALLOWED_USER_IDS должен содержать числовые ID через запятую"
            ) from exc
        if user_id <= 0:
            raise ConfigError("Telegram user ID должен быть положительным")
        users.add(user_id)
    return frozenset(users)


def _cache_chat_id(raw: str | None) -> int | str:
    value = (raw or str(OWNER_USER_ID)).strip()
    if value.startswith("@") and len(value) > 1:
        return value
    try:
        chat_id = int(value)
    except ValueError as exc:
        raise ConfigError("INLINE_CACHE_CHAT_ID должен быть числом или @username канала") from exc
    if chat_id == 0:
        raise ConfigError("INLINE_CACHE_CHAT_ID не может быть равен нулю")
    return chat_id


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    allowed_user_ids: frozenset[int]
    max_download_mb: int
    max_concurrent_jobs: int
    download_timeout_seconds: int
    cookies_file: Path | None
    allowlist_file: Path
    inline_cache_chat_id: int | str
    log_level: str

    @property
    def max_download_bytes(self) -> int:
        return self.max_download_mb * 1024 * 1024

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        values = os.environ if env is None else env
        token = values.get("BOT_TOKEN", "").strip()
        if not token:
            raise ConfigError("Не задан обязательный BOT_TOKEN")

        log_level = values.get("LOG_LEVEL", "INFO").strip().upper()
        if log_level not in logging.getLevelNamesMapping():
            raise ConfigError("LOG_LEVEL содержит неизвестный уровень")

        cookies_raw = values.get("COOKIES_FILE", "").strip()
        return cls(
            bot_token=token,
            allowed_user_ids=_allowed_users(values.get("ALLOWED_USER_IDS")),
            max_download_mb=_positive_int(values, "MAX_DOWNLOAD_MB", 50),
            max_concurrent_jobs=_positive_int(values, "MAX_CONCURRENT_JOBS", 2),
            download_timeout_seconds=_positive_int(values, "DOWNLOAD_TIMEOUT_SECONDS", 120),
            cookies_file=Path(cookies_raw) if cookies_raw else None,
            allowlist_file=Path(values.get("ALLOWLIST_FILE", "data/allowlist.json")),
            inline_cache_chat_id=_cache_chat_id(values.get("INLINE_CACHE_CHAT_ID")),
            log_level=log_level,
        )
