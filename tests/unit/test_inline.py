from src.handlers.inline import RESULT_PREFIX, build_inline_result


def test_inline_result_contains_status_message_and_callback() -> None:
    result = build_inline_result("https://www.tiktok.com/@author/video/123")

    assert result.id.startswith(RESULT_PREFIX)
    assert result.input_message_content.message_text == "⏳ Загружаю публикацию…"
    assert result.reply_markup is not None
    assert result.reply_markup.inline_keyboard[0][0].callback_data == "inline_processing"


def test_inline_result_id_is_stable_for_same_url() -> None:
    url = "https://www.instagram.com/reel/ABC/"

    assert build_inline_result(url).id == build_inline_result(url).id
