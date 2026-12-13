from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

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
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_active: bool = Field(description="사용 여부")
    last_visit_at: KstDatetime | None = Field(description="마지막 접속 시각")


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
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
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


class LoginCheckOutcome(StrEnum):
    """로그인 확인 결과. 이메일 → 비밀번호 → 사용 여부 순서로 보고 처음 걸린 것을 돌려준다."""

    PASSED = "PASSED"
    UNKNOWN_EMAIL = "UNKNOWN_EMAIL"
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    WRONG_CREDENTIAL = "WRONG_CREDENTIAL"
    STOPPED = "STOPPED"


@dataclass(frozen=True)
class LoginCheck:
    """로그인 확인 결과와 찾은 계정. 오류를 내고 기록하는 일은 부르는 쪽이 한다.

    account_id: 이메일로 계정을 찾았으면 그 번호 (없는 이메일이면 None)
    account: 확인을 모두 통과했을 때만 있다
    """

    outcome: LoginCheckOutcome
    account_id: int | None = None
    account: LoginAccount | None = None
