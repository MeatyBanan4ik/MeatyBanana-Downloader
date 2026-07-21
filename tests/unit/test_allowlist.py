from pathlib import Path

import pytest

from src.config import OWNER_USER_ID, ConfigError
from src.domain import OwnerOnlyError
from src.services.allowlist import AllowlistService


def test_owner_can_add_user_and_value_survives_restart(tmp_path: Path) -> None:
    storage = tmp_path / "bot.sqlite3"
    service = AllowlistService(frozenset(), storage)

    assert __import__("asyncio").run(service.add(OWNER_USER_ID, 42)) is True
    assert __import__("asyncio").run(service.add(OWNER_USER_ID, 42)) is False

    restored = AllowlistService(frozenset(), storage)
    assert restored.is_allowed(OWNER_USER_ID)
    assert restored.is_allowed(42)


def test_non_owner_cannot_add_user(tmp_path: Path) -> None:
    service = AllowlistService(frozenset({42}), tmp_path / "bot.sqlite3")

    with pytest.raises(OwnerOnlyError):
        __import__("asyncio").run(service.add(42, 43))


def test_corrupted_storage_fails_closed(tmp_path: Path) -> None:
    database = tmp_path / "bot.sqlite3"
    storage = tmp_path / "allowlist.json"
    storage.write_text('{"unexpected": true}', encoding="utf-8")

    with pytest.raises(ConfigError):
        AllowlistService(frozenset(), database, storage)


def test_legacy_json_is_imported_into_database(tmp_path: Path) -> None:
    database = tmp_path / "bot.sqlite3"
    legacy = tmp_path / "allowlist.json"
    legacy.write_text("[42]", encoding="utf-8")

    service = AllowlistService(frozenset(), database, legacy)

    assert service.is_allowed(42)
    legacy.unlink()
    assert AllowlistService(frozenset(), database).is_allowed(42)
