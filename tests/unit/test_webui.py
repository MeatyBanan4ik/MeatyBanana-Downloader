import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from src.config import OWNER_USER_ID
from src.services.webui import validate_telegram_init_data

BOT_TOKEN = "123456:testing-token"


def _signed_init_data(
    user_id: int, auth_date: int | None = None, signature: str | None = None
) -> str:
    values = {
        "auth_date": str(auth_date or int(time.time())),
        "query_id": "query",
        "user": json.dumps({"id": user_id}, separators=(",", ":")),
    }
    if signature is not None:
        values["signature"] = signature
    check_string = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


def test_validates_owner_telegram_mini_app_data() -> None:
    assert validate_telegram_init_data(_signed_init_data(OWNER_USER_ID), BOT_TOKEN) == (
        OWNER_USER_ID
    )


def test_signature_field_participates_in_hash() -> None:
    value = _signed_init_data(OWNER_USER_ID, signature="telegram-signature")

    assert validate_telegram_init_data(value, BOT_TOKEN) == OWNER_USER_ID


def test_rejects_tampered_or_expired_mini_app_data() -> None:
    tampered = _signed_init_data(OWNER_USER_ID).replace("query", "other")
    expired = _signed_init_data(OWNER_USER_ID, int(time.time()) - 7200)

    assert validate_telegram_init_data(tampered, BOT_TOKEN) is None
    assert validate_telegram_init_data(expired, BOT_TOKEN) is None
