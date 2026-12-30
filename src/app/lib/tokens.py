"""액세스 토큰, 리프레시 토큰, 수검자 토큰 (JWT).

- 액세스 토큰: 계정 키(user_key), 리프레시 토큰 해시, 만료 시각. HS384 로 서명한다.
  리프레시 토큰 해시는 요청마다 계정에 저장된 해시와 비교한다. 다른 곳에서 새로 로그인하면
  해시가 바뀌어 이전 액세스 토큰이 막힌다. JWT 내용은 누구나 읽을 수 있으므로 원문은 넣지 않는다.
- 리프레시 토큰: 계정 키(user_key), 만료 시각, 무작위 값(jti). HS512 로 서명한다.
  DB 에는 해시만 저장한다. jti 가 없으면 같은 초에 만든 토큰이 똑같아져, 그 사이에 다시
  로그인하거나 비밀번호를 바꿔도 이전 토큰이 계속 통한다.

- 수검자 토큰: 본인인증한 보고서의 종류(report_type)와 키(report_key), 만료 시각. HS256 으로
  서명한다. 계정과 관계없고 그 보고서를 볼 때만 쓴다. 두 보고서는 키가 같고 본인인증에서
  대조하는 값이 달라, 종류가 없으면 한쪽의 토큰으로 다른 쪽이 열린다.

세 토큰은 서명 알고리즘이 달라 서로 바꿔 넣으면 거절된다.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jwt

_ACCESS_ALGORITHM = "HS384"
_REFRESH_ALGORITHM = "HS512"
_EXAMINEE_ALGORITHM = "HS256"
_ACCESS_REQUIRED_CLAIMS = ["user_key", "refresh_token_hash", "exp"]
# jti 는 확인하지 않는다. 토큰마다 다르게 만드는 데만 쓴다.
_REFRESH_REQUIRED_CLAIMS = ["user_key", "exp"]
_EXAMINEE_REQUIRED_CLAIMS = ["report_type", "report_key", "exp"]
# jti 무작위 바이트 수. 128비트면 겹칠 확률을 무시할 수 있다.
_JTI_BYTES = 16


class TokenExpiredError(Exception):
    """만료 시각이 지난 토큰."""


class InvalidTokenError(Exception):
    """서명이 틀렸거나, 알고리즘이 다르거나, 필요한 값이 없는 토큰."""


@dataclass(frozen=True)
class AccessTokenClaims:
    user_key: str
    refresh_token_hash: str
    expires_at: datetime


@dataclass(frozen=True)
class RefreshTokenClaims:
    user_key: str
    expires_at: datetime


@dataclass(frozen=True)
class ExamineeTokenClaims:
    report_type: str
    report_key: str
    expires_at: datetime


def encode_access_token(
    *, user_key: str, refresh_token_hash: str, expires_at: datetime, secret: str
) -> str:
    payload = {"user_key": user_key, "refresh_token_hash": refresh_token_hash, "exp": expires_at}
    return jwt.encode(payload, secret, algorithm=_ACCESS_ALGORITHM)


def decode_access_token(token: str, secret: str) -> AccessTokenClaims:
    """서명·만료·필수 값을 확인한다. 만료면 TokenExpiredError, 그 밖은 InvalidTokenError."""
    payload = _decode(token, secret, _ACCESS_ALGORITHM, _ACCESS_REQUIRED_CLAIMS)
    try:
        return AccessTokenClaims(
            user_key=_text(payload["user_key"]),
            refresh_token_hash=_text(payload["refresh_token_hash"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidTokenError() from error


def encode_refresh_token(*, user_key: str, expires_at: datetime, secret: str) -> str:
    payload = {"user_key": user_key, "exp": expires_at, "jti": secrets.token_urlsafe(_JTI_BYTES)}
    return jwt.encode(payload, secret, algorithm=_REFRESH_ALGORITHM)


def decode_refresh_token(token: str, secret: str) -> RefreshTokenClaims:
    """서명·만료·필수 값을 확인한다. 만료면 TokenExpiredError, 그 밖은 InvalidTokenError."""
    payload = _decode(token, secret, _REFRESH_ALGORITHM, _REFRESH_REQUIRED_CLAIMS)
    try:
        return RefreshTokenClaims(
            user_key=_text(payload["user_key"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidTokenError() from error


def encode_examinee_token(
    *, report_type: str, report_key: str, expires_at: datetime, secret: str
) -> str:
    payload = {"report_type": report_type, "report_key": report_key, "exp": expires_at}
    return jwt.encode(payload, secret, algorithm=_EXAMINEE_ALGORITHM)


def decode_examinee_token(token: str, secret: str) -> ExamineeTokenClaims:
    """서명·만료·필수 값을 확인한다. 만료면 TokenExpiredError, 그 밖은 InvalidTokenError."""
    payload = _decode(token, secret, _EXAMINEE_ALGORITHM, _EXAMINEE_REQUIRED_CLAIMS)
    try:
        return ExamineeTokenClaims(
            report_type=_text(payload["report_type"]),
            report_key=_text(payload["report_key"]),
            expires_at=datetime.fromtimestamp(payload["exp"], UTC),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise InvalidTokenError() from error


def hash_token(token: str) -> str:
    """토큰을 DB 에 저장하고 비교할 때 쓰는 SHA-256 해시 (16진수 64자)."""
    return hashlib.sha256(token.encode()).hexdigest()


def _decode(token: str, secret: str, algorithm: str, required: list[str]) -> dict[str, Any]:
    try:
        # 알고리즘을 고정한다. 토큰 머리에 적힌 알고리즘(예: none)을 믿지 않는다.
        payload: dict[str, Any] = jwt.decode(
            token, secret, algorithms=[algorithm], options={"require": required}
        )
    except jwt.ExpiredSignatureError as error:
        raise TokenExpiredError() from error
    except jwt.PyJWTError as error:
        raise InvalidTokenError() from error
    return payload


def _text(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    return value
