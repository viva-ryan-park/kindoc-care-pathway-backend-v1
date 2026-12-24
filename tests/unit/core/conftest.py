"""공통 코드 테스트용 앱. DB 없이 만든다.

httpx 의 ASGITransport 는 lifespan 을 실행하지 않아 DB 연결 풀을 열지 않는다. 그래도 요청은
미들웨어 → 예외 핸들러 → 라우터의 실제 경로를 그대로 지난다.
"""

from collections.abc import AsyncIterator, Callable, Iterator
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from loguru import logger

from app.core.config import get_settings
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

if TYPE_CHECKING:
    from loguru import Record

MakeApp = Callable[..., FastAPI]

_BASE_ENV = {
    "DATABASE_URL": "mysql://unit:unit@127.0.0.1:1/unit",  # 연결하지 않는다
    "ENVIRONMENT": "test",
    "LOG_JSON": "false",
    "LOG_LEVEL": "INFO",
    "CORS_ORIGINS": "[]",
    "JWT_SECRET": "unit-test-only-jwt-secret-" + "0" * 40,  # pragma: allowlist secret
    "INNERPINK_BASE_URL": "https://innerpink.invalid",
    "INNERPINK_RESULT_PAGE_BASE_URL": "https://innerpink-result.invalid",
    "INNERPINK_API_KEY": "unit-test-only-innerpink-key",  # pragma: allowlist secret
    "AI_USER_KEY_SECRET": "unit-test-only-user-key-secret-" + "0" * 40,  # pragma: allowlist secret
    "AI_CALLBACK_API_KEY": "unit-test-only-ai-callback-key-" + "0" * 40,  # pragma: allowlist secret
    "INNERPINK_PREVIEW_JWT_PRIVATE_KEY": TEST_PREVIEW_PRIVATE_KEY,
    "TOTP_ENCRYPTION_KEY": TEST_TOTP_ENCRYPTION_KEY,
    # 개발·운영으로 앱을 만들 때 필수 값. 연결하지 않는다
    "MSGHUB_DATABASE_URL": "mysql://unit:unit@127.0.0.1:2/msg_hub",  # pragma: allowlist secret
    "ADOC_WEB_URL": "https://checkup.invalid",
    "PORTONE_API_KEY": "unit-test-only-portone-key",  # pragma: allowlist secret
    "PORTONE_API_SECRET": "unit-test-only-portone-secret",  # pragma: allowlist secret
    # 로컬 .env 에 켜 두었어도 개발·운영으로 앱을 만드는 시험이 막히지 않게 한다
    "EXAMINEE_LOCAL_VERIFICATION_ENABLED": "false",
}


@pytest.fixture
def make_app(monkeypatch: pytest.MonkeyPatch) -> Iterator[MakeApp]:
    """환경 변수를 바꿔 앱을 만든다: make_app(ENVIRONMENT="prod")."""

    def _make(**env: str) -> FastAPI:
        for name, value in (_BASE_ENV | env).items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        # 환경 변수를 바꾼 뒤에 import 한다. app.main 은 import 될 때 설정을 읽어 앱을 만든다.
        from app.main import create_app

        return create_app()

    yield _make
    # 다음 테스트가 바뀐 설정을 보지 않게 비운다. 환경 변수는 monkeypatch 가 되돌린다.
    get_settings.cache_clear()


@pytest.fixture
async def make_client() -> AsyncIterator[Callable[[FastAPI], AsyncClient]]:
    clients: list[AsyncClient] = []

    def _make(app: FastAPI) -> AsyncClient:
        client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
        clients.append(client)
        return client

    yield _make
    for client in clients:
        await client.aclose()


@pytest.fixture
def capture_logs() -> Iterator[Callable[[], list[Record]]]:
    """앱을 만든 뒤 호출해서 로그 기록을 모은다.

    create_app() 이 로깅 설정을 처음부터 다시 하므로(이전 출력 대상을 지운다),
    앱을 만든 다음에 붙여야 한다.
    """
    handler_ids: list[int] = []

    def _start() -> list[Record]:
        records: list[Record] = []
        handler_ids.append(logger.add(lambda message: records.append(message.record)))
        return records

    yield _start
    for handler_id in handler_ids:
        logger.remove(handler_id)
