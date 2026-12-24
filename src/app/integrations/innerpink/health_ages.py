"""AI 서버(이너핑크)의 부위별 건강나이 조회. 큐를 받는 서버가 아니라 결과 화면 서버에 있다.

검사값을 보내면 바로 계산해 돌려준다. 저장된 수검자를 읽지 않는다.
주소가 없으면(로컬·테스트) 부르지 않고 건너뛴다.
"""

import time
from datetime import date
from typing import Any

import httpx
from loguru import logger
from pydantic import BaseModel, Field

from app.integrations.innerpink.exceptions import InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueCheckupDetail

HEALTH_AGE = "health_age"

_PATH = "/apis/health-age"


class HealthAgeRequest(BaseModel):
    """요청 본문. 이름·검진 센터·검진 결과 키는 보내지 않는다."""

    birthday: date = Field(description="수검자 생년월일")
    gender: int = Field(description="성별. 1 남, 2 여")
    checkup_date: date = Field(description="검진일 (KST)")
    checkup_details: list[QueueCheckupDetail] = Field(
        description="결과 값. 큐 등록에서 판정 항목 여부와 판정 범위를 뺀 모양"
    )


class HealthAgePrediction(BaseModel):
    scaled_age: float | None = Field(description="건강나이")


class HealthAgeRanking(BaseModel):
    rank: int = Field(description="또래 순위. 상위 몇 %인지")
    best_age: int = Field(description="또래 1위의 건강나이에서 실제 나이를 뺀 값")


class OrganHealthAge(BaseModel):
    prediction: HealthAgePrediction = Field(description="건강나이")
    ranking: HealthAgeRanking | None = Field(description="또래 순위. 순위표가 없으면 null")


class HealthAgeResponse(BaseModel):
    organs: dict[str, OrganHealthAge | None] = Field(
        description="부위별 결과. 계산할 수 없거나 모델이 응답하지 못한 부위는 null"
    )


class HealthAgeClient:
    def __init__(
        self,
        *,
        base_url: str | None,
        api_key: str,
        connect_timeout_seconds: float,
        read_timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # 빈 문자열도 주소가 없는 것으로 본다
        self._base_url = base_url or None
        self._api_key = api_key
        self._timeout = httpx.Timeout(read_timeout_seconds, connect=connect_timeout_seconds)
        # 테스트는 httpx.MockTransport 를 넣는다
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self._base_url is not None

    async def compute(self, request: HealthAgeRequest, *, result_key: str) -> HealthAgeResponse:
        """부위별 건강나이를 계산해 받는다. 실패하면 InnerpinkRequestError.

        다시 보내지 않는다. 비어 있으면 보고서를 열 때 다시 받는다.
        result_key 는 로그에만 쓰고 보내지 않는다.
        """
        if self._base_url is None:
            raise InnerpinkRequestError(HEALTH_AGE, None)
        started = time.monotonic()
        status_code: int | None = None
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
                headers={"Authorization": self._api_key},
            ) as client:
                response = await client.post(_PATH, json=request.model_dump(mode="json"))
            status_code = response.status_code
            response.raise_for_status()
            # 본문이 JSON 이 아니거나 모양이 다르면 ValueError 다
            result = HealthAgeResponse.model_validate(response.json())
        except (httpx.HTTPError, ValueError) as error:
            logger.warning(
                "innerpink_request_failed", **_log_fields(result_key, status_code, started)
            )
            raise InnerpinkRequestError(HEALTH_AGE, status_code) from error
        logger.info("innerpink_request_sent", **_log_fields(result_key, status_code, started))
        return result


def _log_fields(result_key: str, status_code: int | None, started: float) -> dict[str, Any]:
    """본문·키·건강나이는 남기지 않는다."""
    return {
        "kind": HEALTH_AGE,
        "result_key": result_key,
        "status": status_code,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
