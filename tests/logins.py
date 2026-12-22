"""통합 테스트의 로그인 요청.

관리자는 2차 인증을 등록해야 API 를 쓸 수 있어, 팩토리가 관리자를 등록한 상태로 만든다
(tests/factories/accounts.py 의 TOTP_SECRET). 로그인을 거쳐 토큰을 받는 테스트는 이 함수로 보낸다.
2차 인증 자체를 확인하는 테스트는 client.post 로 직접 보낸다.
"""

from typing import Any

import pyotp
from httpx import AsyncClient, Response

from app.db.models import Account
from tests.factories.accounts import TOTP_SECRET

LOGIN_URL = "/api/v1/auth/login"


async def post_login(client: AsyncClient, json: dict[str, Any], **kwargs: Any) -> Response:
    """로그인 요청을 보낸다. 2차 인증을 등록한 계정이고 번호가 없으면 지금 번호를 붙인다.

    같은 테스트에서 같은 계정으로 여러 번 로그인할 수 있게, 보내기 전에 마지막으로 쓴 구간을 지운다.
    """
    body = dict(json)
    if "totpCode" not in body:
        registered = Account.filter(email=body.get("email"), totp_registered_at__isnull=False)
        if await registered.exists():
            await registered.update(totp_last_used_step=None)
            body["totpCode"] = pyotp.TOTP(TOTP_SECRET).now()
    return await client.post(LOGIN_URL, json=body, **kwargs)
