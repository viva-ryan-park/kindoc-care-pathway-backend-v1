from dataclasses import dataclass
from datetime import datetime

from pydantic import Field, field_validator

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccountType
from app.enums.auth_sessions import LoginLockScope


class LoginRequest(RequestSchema):
    email: str = Field(min_length=1, max_length=255, description="로그인 아이디 (이메일)")
    password: str = Field(min_length=1, max_length=200, description="비밀번호")
    end_previous_session: bool = Field(
        default=False,
        description="이미 로그인된 곳이 있으면 그 로그인을 끝내고 로그인한다. "
        "처음에는 false 로 보내고, DUPLICATE_SESSION 을 받은 뒤 "
        "사용자가 확인하면 true 로 다시 보낸다",
    )

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class TokenResponse(Schema):
    """리프레시 토큰은 본문에 넣지 않고 HttpOnly 쿠키로만 보낸다 (보안 준수 기준 SS-05)."""

    access_token: str = Field(description="액세스 토큰. Authorization: Bearer 헤더로 보낸다")
    token_type: str = Field(default="Bearer", description="토큰 종류")
    access_token_expires_at: KstDatetime = Field(description="액세스 토큰이 끝나는 시각")
    session_expires_at: KstDatetime = Field(description="로그인 세션이 끝나는 시각")


class CurrentAccount(Schema):
    """요청을 보낸 로그인 사용자. 값은 토큰이 아니라 요청 때 DB 에서 읽은 것이다."""

    account_id: int
    session_id: int
    account_type: AccountType
    center_id: int | None


@dataclass(frozen=True)
class ClientInfo:
    """router → service 전달용. 요청을 보낸 곳."""

    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class IssuedTokens:
    """service → router 전달용. 리프레시 토큰 원문은 쿠키에 넣을 때만 쓴다."""

    response: TokenResponse
    refresh_token: str
    # 쿠키가 브라우저에 남는 시간(초). 세션이 끝나는 시각까지.
    refresh_cookie_max_age: int


@dataclass(frozen=True)
class AuthSessionCreateData:
    """service → repository 전달용."""

    account_id: int
    refresh_token_hash: str
    expires_at: datetime
    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class LoginFailureCreateData:
    """service → repository 전달용."""

    email: str
    account_id: int | None
    ip_address: str | None
    failed_at: datetime


@dataclass(frozen=True)
class LoginLockCreateData:
    """service → repository 전달용."""

    email: str
    scope: LoginLockScope
    ip_address: str | None
    locked_until: datetime
