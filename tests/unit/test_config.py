import pytest

from src.config import OWNER_USER_ID, ConfigError, Settings


def test_owner_is_allowed_by_default() -> None:
    settings = Settings.from_env({"BOT_TOKEN": "token"})

    assert settings.allowed_user_ids == frozenset({OWNER_USER_ID})


def test_owner_remains_allowed_with_custom_allowlist() -> None:
    settings = Settings.from_env({"BOT_TOKEN": "token", "ALLOWED_USER_IDS": "42, 43"})

    assert settings.allowed_user_ids == frozenset({OWNER_USER_ID, 42, 43})


def test_token_is_required() -> None:
    with pytest.raises(ConfigError):
        Settings.from_env({})
