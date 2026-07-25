import pytest

from src.config import OWNER_USER_ID, ConfigError, Settings


def test_owner_is_allowed_by_default() -> None:
    settings = Settings.from_env({"BOT_TOKEN": "token"})

    assert settings.allowed_user_ids == frozenset({OWNER_USER_ID})
    assert settings.max_download_mb == 200


def test_owner_remains_allowed_with_custom_allowlist() -> None:
    settings = Settings.from_env({"BOT_TOKEN": "token", "ALLOWED_USER_IDS": "42, 43"})

    assert settings.allowed_user_ids == frozenset({OWNER_USER_ID, 42, 43})


def test_token_is_required() -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({})


def test_inline_cache_defaults_to_owner_and_accepts_channel() -> None:
    default = Settings.from_env({"BOT_TOKEN": "token"})
    channel = Settings.from_env({"BOT_TOKEN": "token", "INLINE_CACHE_CHAT_ID": "-1001234567890"})

    assert default.inline_cache_chat_id == OWNER_USER_ID
    assert channel.inline_cache_chat_id == -1001234567890


def test_auto_update_defaults_and_overrides() -> None:
    default = Settings.from_env({"BOT_TOKEN": "token"})
    custom = Settings.from_env(
        {
            "BOT_TOKEN": "token",
            "AUTO_UPDATE_ENABLED": "true",
            "AUTO_UPDATE_INTERVAL_SECONDS": "300",
        }
    )

    assert default.auto_update_enabled is False
    assert default.auto_update_interval_seconds == 120
    assert custom.auto_update_enabled is True
    assert custom.auto_update_interval_seconds == 300


def test_webui_requires_https_public_url() -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({"BOT_TOKEN": "token", "WEBUI_PUBLIC_URL": "http://example.com"})

    settings = Settings.from_env(
        {"BOT_TOKEN": "token", "WEBUI_PUBLIC_URL": "https://bot.example.com/"}
    )
    assert settings.webui_public_url == "https://bot.example.com"
    assert settings.webui_enabled is True

    with pytest.raises(ConfigError):
        Settings.from_env(
            {"BOT_TOKEN": "token", "WEBUI_PUBLIC_URL": "https://bot.example.com/admin"}
        )


def test_webui_is_optional_and_can_be_enabled_locally() -> None:
    disabled = Settings.from_env({"BOT_TOKEN": "token"})
    enabled = Settings.from_env({"BOT_TOKEN": "token", "WEBUI_ENABLED": "true"})

    assert disabled.webui_enabled is False
    assert enabled.webui_enabled is True
    assert enabled.webui_public_url is None
