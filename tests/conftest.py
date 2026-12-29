"""테스트 공통 설정 (ADR 0018).

- DB 가 필요한 테스트(app, client fixture 를 쓰는 테스트)가 처음 실행될 때 testcontainers 로
  MySQL 9.7 을 띄우고 실제 마이그레이션 파일을 적용한다. 세션이 끝나면 컨테이너를 지운다.
- 앱은 세션에 하나만 띄운다 (lifespan 으로 DB 연결 풀까지 연다).
- 단위 테스트는 이 fixture 를 쓰지 않으므로 컨테이너 없이 돈다.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from testcontainers.community.mysql import MySqlContainer
from tortoise import Tortoise
from tortoise.contrib.test import truncate_all_models
from tortoise.migrations.api.migrate import migrate
from tortoise.transactions import in_transaction
from tortoise.utils import generate_schema_for_client

from app.core.config import get_settings
from app.db.config import DEFAULT_CONNECTION, MSGHUB_CONNECTION, build_tortoise_config
from tests.totp_test_keys import TEST_TOTP_ENCRYPTION_KEY

_MYSQL_IMAGE = "mysql:9.7.4"
TEST_JWT_SECRET = (
    "integration-test-only-jwt-secret-0123456789-0123456789abcdefghij"  # pragma: allowlist secret
)
TEST_INNERPINK_API_KEY = "integration-test-only-innerpink-key"  # pragma: allowlist secret
TEST_AI_CALLBACK_API_KEY = (
    "integration-test-only-ai-callback-key-0123456789-0123456789abcdef"  # pragma: allowlist secret
)
TEST_AI_USER_KEY_SECRET = (
    "integration-test-only-ai-user-key-secret-0123456789-0123456789abc"  # pragma: allowlist secret
)
_MYSQL_PORT = 3306


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    with MySqlContainer(_MYSQL_IMAGE, username="test", password="test", dbname="test") as mysql:
        host = mysql.get_container_host_ip()
        port = mysql.get_exposed_port(_MYSQL_PORT)
        yield f"mysql://test:test@{host}:{port}/test"


@pytest.fixture(scope="session")
async def app(database_url: str) -> AsyncIterator[FastAPI]:
    # 설정은 get_settings() 한 곳에서만 읽는다.
    # 환경 변수를 바꾸고 캐시를 비워 테스트 DB 를 보게 한다.
    os.environ["DATABASE_URL"] = database_url
    os.environ["ENVIRONMENT"] = "test"
    os.environ["JWT_SECRET"] = TEST_JWT_SECRET
    # AI 서버에는 실제로 보내지 않는다. 보내는 시험은 클라이언트를 바꿔 끼운다.
    os.environ["INNERPINK_BASE_URL"] = "http://innerpink.invalid"
    # 로컬 .env 에 주소가 있어도 시험에서는 건강나이를 받지 않는다. 받는 시험은 바꿔 끼운다.
    os.environ["INNERPINK_RESULT_PAGE_BASE_URL"] = ""
    # 로컬 .env 에 포트원 키나 로컬 통과가 있어도 시험에서는 쓰지 않는다
    os.environ["PORTONE_API_KEY"] = ""
    os.environ["PORTONE_API_SECRET"] = ""
    os.environ["EXAMINEE_LOCAL_VERIFICATION_ENABLED"] = "false"
    os.environ["INNERPINK_API_KEY"] = TEST_INNERPINK_API_KEY
    os.environ["AI_CALLBACK_API_KEY"] = TEST_AI_CALLBACK_API_KEY
    os.environ["AI_USER_KEY_SECRET"] = TEST_AI_USER_KEY_SECRET
    os.environ["TOTP_ENCRYPTION_KEY"] = TEST_TOTP_ENCRYPTION_KEY
    # 로컬 .env 는 Secure 를 끄므로, 운영과 같은 값으로 고정한다.
    os.environ["REFRESH_COOKIE_SECURE"] = "true"
    get_settings.cache_clear()

    # 메시지허브는 같은 테스트 DB 를 쓴다. 우리 테이블이 아니라 마이그레이션이 없어,
    # UMS_MSG 만 모델에서 바로 만든다 (실제 msg_hub DB 에는 붙지 않는다).
    os.environ["MSGHUB_DATABASE_URL"] = database_url
    os.environ["ADOC_WEB_URL"] = "https://adoc.test"
    get_settings.cache_clear()
    await migrate(config=build_tortoise_config(database_url))
    await Tortoise.close_connections()
    await Tortoise.init(config=build_tortoise_config(database_url, database_url))
    await generate_schema_for_client(Tortoise.get_connection(MSGHUB_CONNECTION), safe=True)
    # 마이그레이션이 넣은 데이터(신체 부위)를 비워 첫 테스트도 빈 DB 에서 시작한다
    async with in_transaction(DEFAULT_CONNECTION):
        await truncate_all_models()
    await Tortoise.close_connections()

    # 환경 변수를 바꾼 뒤에 import 한다. app.main 은 import 될 때 설정을 읽어 앱을 만든다.
    from app.main import create_app

    test_app = create_app()
    with pytest.MonkeyPatch.context() as patch:
        # 발송 작업이 실제 시계로 돌면 테스트가 넣은 예약을 건드린다. 규칙은 직접 불러 확인한다
        patch.setattr("app.worker.run_send_worker", _wait_forever)
        async with test_app.router.lifespan_context(test_app):
            yield test_app


async def _wait_forever(_name: str, _service: object) -> None:
    await asyncio.Event().wait()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
