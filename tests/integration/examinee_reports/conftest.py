"""수검자 보고서 테스트가 함께 쓰는 포트원 흉내."""

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.integrations.portone.client import PortoneClient
from app.integrations.portone.dependencies import get_portone_client


class FakePortone:
    """포트원 대신 인증한 사람을 돌려준다. 기본은 더미 수검자 본인이다."""

    def __init__(self) -> None:
        self.person: dict[str, Any] = {
            "certified": True,
            "name": "홍길동",
            "birthday": "1980-01-02",
            "gender": "male",
            "phone": "01012345678",
        }
        self.status_code = 200
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "response": {"access_token": "token"}})
        return httpx.Response(self.status_code, json={"code": 0, "response": self.person})

    def client(self, api_key: str | None = "unit-test-only-key") -> PortoneClient:
        return PortoneClient(
            api_key=api_key,
            api_secret="unit-test-only-secret",  # pragma: allowlist secret
            connect_timeout_seconds=1,
            read_timeout_seconds=1,
            delete_after_read=False,
            transport=httpx.MockTransport(self.handle),
        )


@pytest.fixture
def portone(app: FastAPI) -> Iterator[FakePortone]:
    fake = FakePortone()
    app.dependency_overrides[get_portone_client] = lambda: fake.client()
    yield fake
    app.dependency_overrides.pop(get_portone_client, None)
