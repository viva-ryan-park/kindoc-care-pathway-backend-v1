"""미리보기 토큰. 이너핑크가 받는 것이라 기존과 같은 내용인지 본다."""

from typing import Any

import jwt
import pytest

from app.integrations.innerpink.preview_tokens import PreviewTokenIssuer, PreviewUserType
from tests.rsa_test_keys import TEST_PREVIEW_PRIVATE_KEY, TEST_PREVIEW_PUBLIC_KEY

_USER_KEY = "8c1f2e3d-4b5a-6978-8a9b-0c1d2e3f4a5b"


def _decode(token: str) -> dict[str, Any]:
    claims: dict[str, Any] = jwt.decode(token, TEST_PREVIEW_PUBLIC_KEY, algorithms=["RS256"])
    return claims


@pytest.mark.parametrize("user_type", ["ADMIN", "HOSPITAL"])
def test_issue_signs_legacy_claims_with_rs256(user_type: PreviewUserType) -> None:
    issuer = PreviewTokenIssuer(TEST_PREVIEW_PRIVATE_KEY, expires_in_seconds=10)

    token = issuer.issue(_USER_KEY, user_type)

    assert jwt.get_unverified_header(token)["alg"] == "RS256"
    claims = _decode(token)
    # 기존 create_ai_iframe_jwt 와 같은 7개 항목
    assert set(claims) == {"iss", "sub", "jti", "iat", "exp", "platform_id", "user_type"}
    assert (claims["iss"], claims["sub"], claims["platform_id"], claims["user_type"]) == (
        "ADMIN",
        _USER_KEY,
        None,
        user_type,
    )


def test_issue_expires_after_given_seconds() -> None:
    issuer = PreviewTokenIssuer(TEST_PREVIEW_PRIVATE_KEY, expires_in_seconds=10)

    claims = _decode(issuer.issue(_USER_KEY, "ADMIN"))

    assert claims["exp"] == pytest.approx(claims["iat"] + 10)


def test_issue_expired_token_is_rejected() -> None:
    issuer = PreviewTokenIssuer(TEST_PREVIEW_PRIVATE_KEY, expires_in_seconds=-1)

    with pytest.raises(jwt.ExpiredSignatureError):
        _decode(issuer.issue(_USER_KEY, "ADMIN"))


def test_issue_makes_new_jti_each_time() -> None:
    issuer = PreviewTokenIssuer(TEST_PREVIEW_PRIVATE_KEY, expires_in_seconds=10)

    first = _decode(issuer.issue(_USER_KEY, "ADMIN"))
    second = _decode(issuer.issue(_USER_KEY, "ADMIN"))

    assert first["jti"] != second["jti"]
