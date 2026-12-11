from dataclasses import dataclass
from datetime import datetime

from pydantic import EmailStr, Field

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccountType

# DB 칸 길이와 같게 둔다. 더 길면 저장할 때 DB 오류가 난다.
_EMAIL_MAX_LENGTH = 255
_NAME_MAX_LENGTH = 30
_PHONE_NUMBER_MAX_LENGTH = 100


class AccountCreateRequest(RequestSchema):
    # EmailStr 는 앞뒤 공백을 지우고 @ 뒤 도메인을 소문자로 바꾼다. @ 앞은 입력한 그대로 둔다.
    email: EmailStr = Field(max_length=_EMAIL_MAX_LENGTH, description="로그인 아이디 (이메일)")
    password: str = Field(description="비밀번호")
    name: str = Field(max_length=_NAME_MAX_LENGTH, description="이름")
    phone_number: str = Field(
        default="", max_length=_PHONE_NUMBER_MAX_LENGTH, description="전화번호"
    )
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(default=None, description="소속 센터 번호 (병원 담당자)")


class AccountResponse(Schema):
    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    email: str = Field(description="로그인 아이디 (이메일)")
    name: str = Field(description="이름")
    phone_number: str = Field(description="전화번호")
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_active: bool = Field(description="사용 여부")
    created_at: KstDatetime = Field(description="만든 시각")


@dataclass(frozen=True)
class AccountCreateData:
    """service → repository 전달용."""

    user_key: str
    email: str
    password_hash: str
    name: str
    phone_number: str
    account_type: AccountType
    center_id: int | None
    is_active: bool


class LoginAccount(Schema):
    """로그인 확인을 통과한 계정. 토큰 발급과 로그인 응답에 쓴다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    name: str = Field(description="이름")
    account_type: AccountType = Field(description="계정 유형")
    has_active_session: bool = Field(
        description="이미 로그인된 곳이 있는지. 리프레시 토큰이 아직 끝나지 않았으면 참"
    )


class SessionAccount(Schema):
    """토큰의 user_key 로 찾은 계정. 토큰 확인·갱신 때 저장된 리프레시 토큰 해시와 맞춰 본다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    name: str = Field(description="이름")
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_active: bool = Field(description="사용 여부")
    refresh_token_hash: str = Field(description="리프레시 토큰 해시. 비어 있으면 로그아웃한 상태")


@dataclass(frozen=True)
class AccountLoginRecord:
    """로그인에 성공했을 때 계정에 남기는 값. service → repository 전달용."""

    refresh_token_hash: str
    refresh_token_expires_at: datetime
    visited_at: datetime
    ip_address: str | None
    user_agent: str | None
