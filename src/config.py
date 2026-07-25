from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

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


def _boolean(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name, str(default)).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} должен быть true или false")


def _public_webui_url(raw: str | None) -> str | None:
    value = (raw or "").strip().rstrip("/")
    if not value:
        return None
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigError("WEBUI_PUBLIC_URL должен быть корневым публичным HTTPS-адресом")
    return value


def _required_path(raw: str | None, default: str, name: str) -> Path:
    value = (raw if raw is not None else default).strip()
    if not value:
        raise ConfigError(f"{name} не может быть пустым")
    return Path(value)


def _optional_path(raw: str | None, default: str) -> Path | None:
    value = (raw if raw is not None else default).strip()
    return Path(value) if value else None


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
    database_file: Path
    legacy_allowlist_file: Path | None
    inline_cache_chat_id: int | str
    webui_enabled: bool
    webui_host: str
    webui_port: int
    webui_public_url: str | None
    log_level: str
    log_file: Path | None
    log_max_mb: int
    auto_update_enabled: bool
    auto_update_interval_seconds: int

    @property
    def max_download_bytes(self) -> int:
        return self.max_download_mb * 1024 * 1024

    @property
    def log_max_bytes(self) -> int:
        return self.log_max_mb * 1024 * 1024

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        values = os.environ if env is None else env
        token = values.get("BOT_TOKEN", "").strip()
        if not token:
            raise ConfigError("Не задан обязательный BOT_TOKEN")

        log_level = values.get("LOG_LEVEL", "INFO").strip().upper()
        if log_level not in logging.getLevelNamesMapping():
            raise ConfigError("LOG_LEVEL содержит неизвестный уровень")

        log_file_raw = values.get("LOG_FILE", "").strip()
        cookies_raw = values.get("COOKIES_FILE", "").strip()
        webui_public_url = _public_webui_url(values.get("WEBUI_PUBLIC_URL"))
        return cls(
            bot_token=token,
            allowed_user_ids=_allowed_users(values.get("ALLOWED_USER_IDS")),
            max_download_mb=_positive_int(values, "MAX_DOWNLOAD_MB", 200),
            max_concurrent_jobs=_positive_int(values, "MAX_CONCURRENT_JOBS", 2),
            download_timeout_seconds=_positive_int(values, "DOWNLOAD_TIMEOUT_SECONDS", 120),
            cookies_file=Path(cookies_raw) if cookies_raw else None,
            database_file=_required_path(
                values.get("DATABASE_FILE"), "data/bot.sqlite3", "DATABASE_FILE"
            ),
            legacy_allowlist_file=_optional_path(
                values.get("ALLOWLIST_FILE"), "data/allowlist.json"
            ),
            inline_cache_chat_id=_cache_chat_id(values.get("INLINE_CACHE_CHAT_ID")),
            webui_enabled=_boolean(values, "WEBUI_ENABLED", False) or webui_public_url is not None,
            webui_host=values.get("WEBUI_HOST", "127.0.0.1").strip() or "127.0.0.1",
            webui_port=_positive_int(values, "WEBUI_PORT", 8080),
            webui_public_url=webui_public_url,
            log_level=log_level,
            log_file=Path(log_file_raw) if log_file_raw else None,
            log_max_mb=_positive_int(values, "LOG_MAX_MB", 1),
            auto_update_enabled=_boolean(values, "AUTO_UPDATE_ENABLED", False),
            auto_update_interval_seconds=_positive_int(values, "AUTO_UPDATE_INTERVAL_SECONDS", 120),
        )
