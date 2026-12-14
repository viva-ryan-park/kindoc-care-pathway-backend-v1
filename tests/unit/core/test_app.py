"""앱 조립 (main.create_app) — 환경별 API 문서, CORS, 헬스 체크."""

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import ValidationError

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


async def test_api_docs_show_camel_case_names(make_app: MakeApp, make_client: AppClient) -> None:
    client = make_client(make_app(ENVIRONMENT="dev"))

    document = (await client.get("/openapi.json")).json()

    list_parameters = document["paths"]["/api/v1/checkup-centers"]["get"]["parameters"]
    assert {parameter["name"] for parameter in list_parameters} >= {"isOperation", "groupId"}
    assert "/api/v1/checkup-centers/{centerId}" in document["paths"]
    meta_properties = document["components"]["schemas"]["Meta"]["properties"]
    assert list(meta_properties) == ["requestId"]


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


def test_create_app_short_jwt_secret_fails_at_startup(make_app: MakeApp) -> None:
    # 서명 키가 64자보다 짧으면 앱이 뜨지 않는다.
    with pytest.raises(ValidationError):
        make_app(JWT_SECRET="x" * 63)
