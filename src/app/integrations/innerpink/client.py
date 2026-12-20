"""AI 서버(이너핑크) 클라이언트. 큐 등록·재등록·종합소견 재생성·유소견 재판정을 보낸다.

주소·메서드·헤더는 기존 adoc-backend 와 같다. 인증은 `Authorization: <키>` (Bearer 없음).
"""

import asyncio
import time
from collections.abc import Mapping
from typing import Any

import httpx
from loguru import logger

from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueRequest

ENQUEUE = "enqueue"
RE_ENQUEUE = "re_enqueue"
CHANGE_STATE = "change_state"
REGENERATE_EVALUATION = "regenerate_evaluation"

_PATHS = {
    ENQUEUE: "/queue/enqueue",
    RE_ENQUEUE: "/queue/re-enqueue",
    CHANGE_STATE: "/queue/change-state",
    REGENERATE_EVALUATION: "/finding-classification/regenerate",
}
# 받기 전에 끊긴 것이 확실한 응답만 다시 보낸다. 응답 지연은 AI 서버가 이미 받았을 수 있어
# 다시 보내지 않는다 (같은 요청이 겹쳐 들어가지 않게, 2026-12-18 결정).
_RETRY_STATUS_CODES = frozenset({502, 503, 504})
_RETRY_BACKOFF_SECONDS = 0.5


class InnerpinkClient:
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        connect_timeout_seconds: float,
        read_timeout_seconds: float,
        retry_count: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = httpx.Timeout(read_timeout_seconds, connect=connect_timeout_seconds)
        self._retry_count = retry_count
        # 테스트는 httpx.MockTransport 를 넣는다
        self._transport = transport

    async def enqueue(self, request: QueueRequest) -> None:
        """큐 등록. 실패하면 InnerpinkRequestError."""
        await self._put(
            ENQUEUE,
            request.examinee_id,
            request.transaction_id,
            json=request.model_dump(mode="json"),
        )

    async def re_enqueue(self, request: QueueRequest) -> None:
        """큐 재등록. AI 서버에 없으면 InnerpinkNotFoundError, 그 밖은 InnerpinkRequestError."""
        await self._put(
            RE_ENQUEUE,
            request.examinee_id,
            request.transaction_id,
            json=request.model_dump(mode="json"),
        )

    async def change_state(self, examinee_id: str, transaction_id: str) -> None:
        """종합소견 재생성. AI 서버에 없으면 InnerpinkNotFoundError."""
        await self._put(
            CHANGE_STATE,
            examinee_id,
            transaction_id,
            params={"examinee_id": examinee_id, "transaction_id": transaction_id},
        )

    async def regenerate_evaluation(self, examinee_id: str, transaction_id: str) -> None:
        """유소견 재판정. 200 이고 본문 success 가 참이어야 받은 것이다 (기존과 같음).

        AI 서버에 없으면 InnerpinkNotFoundError, 그 밖은 InnerpinkRequestError.
        """
        response = await self._put(
            REGENERATE_EVALUATION,
            examinee_id,
            transaction_id,
            params={"examinee_id": examinee_id, "transaction_id": transaction_id},
        )
        if not _is_success_body(response):
            logger.warning(
                "innerpink_request_rejected",
                kind=REGENERATE_EVALUATION,
                result_key=examinee_id,
                transaction_id=transaction_id,
            )
            raise InnerpinkRequestError(REGENERATE_EVALUATION, response.status_code)

    async def _put(
        self,
        kind: str,
        examinee_id: str,
        transaction_id: str,
        *,
        json: Any = None,
        params: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        started = time.monotonic()
        status_code: int | None = None
        attempt = 0
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
                headers={"Authorization": self._api_key},
            ) as client:
                while True:
                    attempt += 1
                    status_code = None
                    try:
                        response = await client.put(_PATHS[kind], json=json, params=params)
                    except httpx.ConnectError, httpx.ConnectTimeout:
                        if attempt > self._retry_count:
                            raise
                    else:
                        status_code = response.status_code
                        if status_code not in _RETRY_STATUS_CODES or attempt > self._retry_count:
                            break
                    await asyncio.sleep(_RETRY_BACKOFF_SECONDS * attempt)
        except httpx.HTTPError as error:
            _log(kind, examinee_id, transaction_id, status_code, attempt, started, is_failed=True)
            raise InnerpinkRequestError(kind, status_code) from error

        is_failed = not 200 <= status_code < 300
        _log(kind, examinee_id, transaction_id, status_code, attempt, started, is_failed=is_failed)
        if status_code == httpx.codes.NOT_FOUND:
            raise InnerpinkNotFoundError(kind, status_code)
        if is_failed:
            raise InnerpinkRequestError(kind, status_code)
        return response


def _is_success_body(response: httpx.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("success") is True


def _log(
    kind: str,
    examinee_id: str,
    transaction_id: str,
    status_code: int | None,
    attempt: int,
    started: float,
    *,
    is_failed: bool,
) -> None:
    """요청마다 한 줄. 본문·키·소견은 남기지 않는다 (2026-12-18 결정)."""
    fields = {
        "kind": kind,
        "result_key": examinee_id,
        "transaction_id": transaction_id,
        "status": status_code,
        "attempt_count": attempt,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
    if is_failed:
        logger.warning("innerpink_request_failed", **fields)
    else:
        logger.info("innerpink_request_sent", **fields)
