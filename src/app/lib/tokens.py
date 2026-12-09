"""액세스 토큰(JWT)과 리프레시 토큰 (보안 준수 기준 SS-03, SS-06~08).

- 액세스 토큰: HMAC-SHA256 서명 JWT.
  계정 번호·세션 번호·계정 유형·소속 센터·발급·만료 시각만 넣는다.
- 리프레시 토큰: 안전한 난수(CSPRNG). DB 에는 SHA-256 해시만 저장한다.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime

import jwt

_ALGORITHM = "HS256"
_ACCESS_TYPE = "access"
_REQUIRED_CLAIMS = ["exp", "iat", "sub", "sid", "typ"]
# 32 바이트 = 256 비트. URL 에 안전한 문자로 43자가 된다.
_REFRESH_TOKEN_BYTES = 32


class InvalidTokenError(Exception):
    """서명이 틀렸거나, 만료됐거나, 필요한 값이 없는 토큰."""


@dataclass(frozen=True)
class AccessTokenClaims:
    account_id: int
    session_id: int
    account_type: str
    center_id: int | None
    issued_at: datetime
    expires_at: datetime


def encode_access_token(claims: AccessTokenClaims, secret: str) -> str:
    payload = {
        "sub": str(claims.account_id),
        "sid": claims.session_id,
        "typ": _ACCESS_TYPE,
        "account_type": claims.account_type,
        "center_id": claims.center_id,
        "iat": claims.issued_at,
        "exp": claims.expires_at,
    }
    return jwt.encode(payload, secret, algorithm=_ALGORITHM)


def decode_access_token(token: str, secret: str) -> AccessTokenClaims:
    """서명·만료·필수 값을 확인한다. 하나라도 맞지 않으면 InvalidTokenError."""
    try:
        # 알고리즘을 고정한다. 토큰 머리에 적힌 알고리즘(예: none)을 믿지 않는다.
        payload = jwt.decode(
            token, secret, algorithms=[_ALGORITHM], options={"require": _REQUIRED_CLAIMS}
        )
        if payload["typ"] != _ACCESS_TYPE:
            raise InvalidTokenError()
        return AccessTokenClaims(
            account_id=int(payload["sub"]),
            session_id=int(payload["sid"]),
            account_type=str(payload["account_type"]),
            center_id=payload["center_id"],
            issued_at=datetime.fromtimestamp(payload["iat"], UTC),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as error:
        raise InvalidTokenError() from error


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(_REFRESH_TOKEN_BYTES)


def hash_token(token: str) -> str:
    """토큰을 DB 에 저장하고 찾을 때 쓰는 SHA-256 해시 (16진수 64자)."""
    return hashlib.sha256(token.encode()).hexdigest()
