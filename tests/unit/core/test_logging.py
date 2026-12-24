"""loguru 설정 — JSON 출력 모양과 표준 logging 연결 (ADR 0009)."""

import json
import logging
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from loguru import logger
from pydantic import SecretStr

from app.core.config import Settings
from app.core.logging import configure_logging
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_DATABASE_URL = "mysql://unit:unit@127.0.0.1:1/unit"
_JWT_SECRET = (
    "unit-test-only-jwt-secret-0123456789abcdef-0123456789abcdefghijkl"  # pragma: allowlist secret
)


def _settings(*, log_json: bool) -> Settings:
    # .env 를 읽지 않고 필요한 값만 넣는다.
    return Settings(
        _env_file=None,
        database_url=_DATABASE_URL,
        jwt_secret=SecretStr(_JWT_SECRET),
        innerpink_base_url="http://innerpink.invalid",
        innerpink_api_key=SecretStr("unit-test-only-innerpink-key"),  # pragma: allowlist secret
        ai_callback_api_key=SecretStr(
            "unit-test-only-ai-callback-key-" + "0" * 40
        ),  # pragma: allowlist secret
        ai_user_key_secret=SecretStr(
            "unit-test-only-ai-user-key-secret-" + "0" * 40
        ),  # pragma: allowlist secret
        innerpink_preview_jwt_private_key=SecretStr(TEST_PREVIEW_PRIVATE_KEY),
        totp_encryption_key=SecretStr(TEST_TOTP_ENCRYPTION_KEY),
        log_json=log_json,
        log_level="INFO",
    )


@pytest.fixture
def json_logging() -> Iterator[None]:
    configure_logging(_settings(log_json=True))
    yield
    configure_logging(_settings(log_json=False))


def _json_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, Any]]:
    return [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]


@pytest.mark.usefixtures("json_logging")
def test_json_log_puts_keyword_arguments_at_top_level(capsys: pytest.CaptureFixture[str]) -> None:
    logger.info("item_created", item_id=3)

    [line] = _json_lines(capsys)
    assert line["event"] == "item_created"
    assert line["level"] == "INFO"
    assert line["item_id"] == 3
    assert line["timestamp"].endswith("+00:00")  # 로그 시각은 UTC


@pytest.mark.usefixtures("json_logging")
def test_json_log_includes_traceback_for_exception(capsys: pytest.CaptureFixture[str]) -> None:
    try:
        raise ValueError("boom")
    except ValueError as error:
        logger.opt(exception=error).error("payment_failed")

    [line] = _json_lines(capsys)
    assert "ValueError: boom" in line["exception"]


@pytest.mark.usefixtures("json_logging")
def test_stdlib_log_keeps_original_logger_name(capsys: pytest.CaptureFixture[str]) -> None:
    logging.getLogger("tortoise").info("connected")

    [line] = _json_lines(capsys)
    assert (line["logger"], line["event"]) == ("tortoise", "connected")


@pytest.mark.usefixtures("json_logging")
def test_stdlib_debug_below_log_level_is_dropped(capsys: pytest.CaptureFixture[str]) -> None:
    # LOG_LEVEL=INFO 면 Tortoise 의 SQL 로그(DEBUG)는 나가지 않는다.
    logging.getLogger("tortoise.db_client").debug("SELECT 1")

    assert _json_lines(capsys) == []


@pytest.mark.usefixtures("json_logging")
async def test_httpx_log_hides_only_portone_url(capsys: pytest.CaptureFixture[str]) -> None:
    # 실제 httpx 로 보내 httpx 가 로그 문구를 바꿔도 알아챈다
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    async with httpx.AsyncClient(transport=transport) as client:
        await client.get("https://api.iamport.kr/certifications/imp_123456789012")
        await client.get("https://innerpink.test/queue")

    [line] = _json_lines(capsys)
    assert line["logger"] == "httpx"
    assert "https://innerpink.test/queue" in line["event"]
