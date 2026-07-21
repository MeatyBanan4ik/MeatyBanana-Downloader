import pytest
from aiogram.enums import MessageEntityType
from aiogram.types import MessageEntity

from src.domain import InvalidUrlError
from src.handlers.messages import extract_single_url, parse_allow_target


def test_extracts_visible_url_from_reply_text() -> None:
    text = "Посмотри: https://www.instagram.com/reel/ABC123/"

    assert extract_single_url(text, None) == "https://www.instagram.com/reel/ABC123/"


def test_extracts_hidden_text_link() -> None:
    text = "Посмотри публикацию"
    entity = MessageEntity(
        type=MessageEntityType.TEXT_LINK,
        offset=9,
        length=10,
        url="https://www.tiktok.com/@author/video/123",
    )

    assert extract_single_url(text, [entity]) == "https://www.tiktok.com/@author/video/123"


def test_rejects_reply_with_multiple_links() -> None:
    text = "https://instagram.com/p/one https://instagram.com/p/two"

    with pytest.raises(InvalidUrlError):
        extract_single_url(text, None)


def test_allow_target_can_come_from_argument_or_reply() -> None:
    assert parse_allow_target("/allow 123456", None) == 123456
    assert parse_allow_target("/allow", 654321) == 654321
