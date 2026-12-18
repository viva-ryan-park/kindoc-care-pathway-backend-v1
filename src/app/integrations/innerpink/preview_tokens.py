"""추적관찰 보고서 미리보기(이너핑크 결과 페이지) 토큰.

이너핑크가 받는 것이라 기존(adoc-backend common/utils/jwt.py create_ai_iframe_jwt)과 같게 만든다
(ADR 0022, 2026-12-18 결정). RS256 으로 서명하고, 이너핑크는 짝이 되는 공개 키로 서명과 만료를 본다.
웹은 이 토큰을 미리보기 주소 `{주소}/{result_key}?at={토큰}&au={user_key}` 에 싣는다.
"""

import time
import uuid
from typing import Literal

import jwt

type PreviewUserType = Literal["ADMIN", "HOSPITAL"]

_ALGORITHM = "RS256"
# Pathway 계정은 모두 기존의 관리자 계정(AdminUser) 쪽이다 (기존: 앱 회원이면 APP)
_ISSUER = "ADMIN"


class PreviewTokenIssuer:
    """미리보기 토큰을 만든다. 개인 키는 설정에서 PEM 으로 정리해 받는다."""

    def __init__(self, private_key_pem: str, expires_in_seconds: int) -> None:
        self._private_key_pem = private_key_pem
        self._expires_in_seconds = expires_in_seconds

    def issue(self, user_key: str, user_type: PreviewUserType) -> str:
        """계정 하나의 토큰. 내용은 기존과 같은 7개 항목이다 (2026-12-18 결정).

        - platform_id: Pathway 에는 플랫폼이 없어 늘 비운다
        - user_type: 관리자 ADMIN, 병원 담당자 HOSPITAL (기업 담당자 없음)
        """
        now = time.time()
        payload = {
            "iss": _ISSUER,
            "sub": user_key,
            "jti": str(uuid.uuid4()),
            "exp": now + self._expires_in_seconds,
            "iat": now,
            "platform_id": None,
            "user_type": user_type,
        }
        return jwt.encode(payload, self._private_key_pem, algorithm=_ALGORITHM)
