"""앱 조립 (main.create_app) — 환경별 API 문서, CORS, Sentry, 헬스 체크."""

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pytest_mock import MockerFixture

from tests.unit.core.conftest import MakeApp

AppClient = Callable[[FastAPI], AsyncClient]


async def test_health_returns_ok_envelope(make_app: MakeApp, make_client: AppClient) -> None:
    client = make_client(make_app())

    response = await client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"] == {"status": "ok"}
    assert body["version"] == "KindocCarePathwayApi/1"


@pytest.mark.parametrize(("environment", "status_code"), [("dev", 200), ("prod", 404)])
async def test_api_docs_are_closed_only_in_prod(
    make_app: MakeApp, make_client: AppClient, environment: str, status_code: int
) -> None:
    client = make_client(make_app(ENVIRONMENT=environment))

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (await client.get(path)).status_code == status_code


async def test_cors_allowed_origin_can_read_request_id(
    make_app: MakeApp, make_client: AppClient
) -> None:
    client = make_client(make_app(CORS_ORIGINS='["http://localhost:3000"]'))

    response = await client.get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    # 브라우저 코드가 응답의 요청 ID 를 읽어 문의·로그 추적에 쓸 수 있어야 한다.
    assert response.headers["access-control-expose-headers"] == "X-Request-ID"
    assert "X-Request-ID" in response.headers


async def test_cors_preflight_response_also_has_request_id(
    make_app: MakeApp, make_client: AppClient
) -> None:
    # 요청 ID 미들웨어가 CORS 보다 바깥에 있어, CORS 가 바로 답하는 preflight 에도 붙는다.
    client = make_client(make_app(CORS_ORIGINS='["http://localhost:3000"]'))

    response = await client.options(
        "/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )

    assert response.status_code == 200
    assert "X-Request-ID" in response.headers


def test_sentry_is_initialized_without_personal_data(
    make_app: MakeApp, mocker: MockerFixture
) -> None:
    init = mocker.patch("app.main.sentry_sdk.init")

    make_app(SENTRY_DSN="http://public@sentry.invalid/1", ENVIRONMENT="qa")

    init.assert_called_once()
    options = init.call_args.kwargs
    assert options["environment"] == "qa"
    # 개인정보·건강정보가 담길 수 있는 요청 본문, 헤더, 지역 변수는 보내지 않는다.
    assert options["send_default_pii"] is False
    assert options["include_local_variables"] is False


def test_sentry_is_not_initialized_without_dsn(make_app: MakeApp, mocker: MockerFixture) -> None:
    init = mocker.patch("app.main.sentry_sdk.init")

    make_app()

    init.assert_not_called()
