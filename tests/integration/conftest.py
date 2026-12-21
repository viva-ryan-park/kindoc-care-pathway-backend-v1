import json
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pytest_mock import MockerFixture
from tortoise.contrib.test import truncate_all_models

from app.checkup_results.repository import CheckupResultRepository
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.dependencies import get_innerpink_client


@pytest.fixture(autouse=True)
async def _clean_database(app: FastAPI) -> AsyncIterator[None]:
    """테스트가 끝날 때마다 모든 테이블을 비운다.

    다음 테스트가 앞 테스트의 데이터를 보지 않게 한다.
    """
    yield
    await truncate_all_models()


@dataclass
class FakeInnerpink:
    """AI 서버 대신 받는다. 받은 요청을 남기고, 주소별로 정한 상태 코드를 돌려준다(기본 200)."""

    status_codes: dict[str, int] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    # 주소별 응답 본문. 유소견 재판정은 본문 success 가 참이어야 받은 것이다 (기존과 같음)
    bodies: dict[str, Any] = field(
        default_factory=lambda: {"/finding-classification/regenerate": {"success": True}}
    )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(
            self.status_codes.get(request.url.path, 200),
            json=self.bodies.get(request.url.path),
        )

    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]

    def body(self, index: int = -1) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.requests[index].content)
        return body


@pytest.fixture(autouse=True)
def innerpink(app: FastAPI) -> Iterator[FakeInnerpink]:
    """통합 시험은 실제 AI 서버로 보내지 않는다. 다시 보내기는 끈다(기다리지 않게)."""
    fake = FakeInnerpink()
    app.dependency_overrides[get_innerpink_client] = lambda: InnerpinkClient(
        base_url="http://innerpink.invalid",
        api_key="integration-test-only-innerpink-key",  # pragma: allowlist secret
        connect_timeout_seconds=1,
        read_timeout_seconds=1,
        retry_count=0,
        transport=httpx.MockTransport(fake.handle),
    )
    yield fake
    app.dependency_overrides.pop(get_innerpink_client, None)


def miss_duplicate_lookup_once(mocker: MockerFixture) -> None:
    """같은 결과 조회가 처음 한 번만 못 찾게 한다.

    거의 동시에 온 두 등록이 모두 조회를 통과한 상황을 만들어, 고유 제약에서 걸리는 길을 본다.
    """
    lookup = CheckupResultRepository.find_duplicate_checkup_result_id
    calls = 0

    async def missed_once(self: CheckupResultRepository, **kwargs: Any) -> int | None:
        nonlocal calls
        calls += 1
        return None if calls == 1 else await lookup(self, **kwargs)

    mocker.patch.object(CheckupResultRepository, "find_duplicate_checkup_result_id", missed_once)
