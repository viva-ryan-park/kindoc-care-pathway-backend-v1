from dataclasses import dataclass

from pydantic import EmailStr, Field

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccountType

# 계정 테이블의 이메일 칸 길이와 같다.
_EMAIL_MAX_LENGTH = 255


class LoginRequest(RequestSchema):
    # EmailStr 는 앞뒤 공백을 지우고 @ 뒤 도메인을 소문자로 바꾼다. @ 앞은 입력한 그대로 둔다.
    email: EmailStr = Field(max_length=_EMAIL_MAX_LENGTH, description="로그인 아이디 (이메일)")
    password: str = Field(description="비밀번호")


class LoginResponse(Schema):
    """리프레시 토큰은 본문에 넣지 않고 HttpOnly 쿠키로만 보낸다."""

    access_token: str = Field(description="액세스 토큰. Authorization: Bearer 헤더로 보낸다")
    access_token_expires_at: KstDatetime = Field(description="액세스 토큰이 끝나는 시각")
    refresh_token_expires_at: KstDatetime = Field(
        description="리프레시 토큰이 끝나는 시각. 이 시각이 지나면 다시 로그인해야 한다"
    )
    name: str = Field(description="이름")
    account_type: AccountType = Field(description="계정 유형")


@dataclass(frozen=True)
class ClientInfo:
    """router → service 전달용. 요청을 보낸 곳."""

    ip_address: str | None
    user_agent: str | None


@dataclass(frozen=True)
class LoginResult:
    """service → router 전달용. 리프레시 토큰 원문은 쿠키에 넣을 때만 쓴다."""

    response: LoginResponse
    refresh_token: str
    # 쿠키가 브라우저에 남는 시간(초). 리프레시 토큰이 끝나는 시각까지.
    refresh_cookie_max_age: int
