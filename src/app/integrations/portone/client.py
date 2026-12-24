"""포트원(V1) 휴대폰 본인인증 결과 조회.

웹이 포트원 인증창에서 받은 인증 번호(imp_uid)로 인증한 사람의 이름·생년월일·성별·휴대폰 번호를
받는다. 로그에는 상태 코드와 걸린 시간만 남긴다. 인증 번호·개인정보·키·토큰은 남기지 않는다.
"""

import re
import time
from typing import Any

import httpx
from loguru import logger

from app.integrations.portone.exceptions import PortoneRequestError
from app.integrations.portone.schemas import (
    Certification,
    CertificationResponse,
    PortoneTokenResponse,
)

_BASE_URL = "https://api.iamport.kr"
# 인증 번호를 주소에 넣으므로 다른 주소를 부르게 하는 글자(/, ?, .)를 받지 않는다.
_CERTIFICATION_ID = re.compile(r"[A-Za-z0-9_-]{1,100}")


class PortoneClient:
    def __init__(
        self,
        *,
        api_key: str | None,
        api_secret: str | None,
        connect_timeout_seconds: float,
        read_timeout_seconds: float,
        delete_after_read: bool,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._api_secret = api_secret
        self._timeout = httpx.Timeout(read_timeout_seconds, connect=connect_timeout_seconds)
        self._delete_after_read = delete_after_read
        # 테스트는 httpx.MockTransport 를 넣는다
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self._api_key and self._api_secret)

    async def get_certification(self, certification_id: str) -> Certification:
        """본인인증한 사람을 받는다. 받지 못하면 PortoneRequestError.

        운영에서는 받은 뒤 포트원에서 지운다. 같은 인증 번호를 다시 쓰지 못한다.
        지우지 못해도 PortoneRequestError 다. 다시 보내지 않는다.
        """
        if not self.enabled or _CERTIFICATION_ID.fullmatch(certification_id) is None:
            logger.warning("portone_request_rejected", is_enabled=self.enabled)
            raise PortoneRequestError(None)
        started = time.monotonic()
        response: httpx.Response | None = None
        path = f"/certifications/{certification_id}"
        try:
            async with httpx.AsyncClient(
                base_url=_BASE_URL, timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.post(
                    "/users/getToken",
                    json={"imp_key": self._api_key, "imp_secret": self._api_secret},
                )
                response.raise_for_status()
                token = PortoneTokenResponse.model_validate(response.json()).response.access_token
                headers = {"Authorization": token}
                response = await client.get(path, headers=headers)
                response.raise_for_status()
                certification = CertificationResponse.model_validate(response.json()).response
                if self._delete_after_read:
                    response = await client.delete(path, headers=headers)
                    response.raise_for_status()
        except (httpx.HTTPError, ValueError) as error:
            # 응답 본문이 JSON 이 아니거나 모양이 다르면 ValueError 다
            status_code = None if response is None else response.status_code
            logger.warning(
                "portone_request_failed",
                error=type(error).__name__,
                **_log_fields(status_code, started),
            )
            # 원래 오류에는 받은 개인정보나 인증 번호가 든 주소가 있어 이어 붙이지 않는다
            raise PortoneRequestError(status_code) from None
        logger.info("portone_certification_read", **_log_fields(response.status_code, started))
        return certification


def _log_fields(status_code: int | None, started: float) -> dict[str, Any]:
    return {
        "status": status_code,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }
