from dataclasses import dataclass
from datetime import datetime

from pydantic import Field, field_validator

from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccountStatus, AccountType

# 이메일 형식은 "아이디@도메인.최상위" 만 본다. 실제 주소인지는 확인하지 않는다.
_EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class AccountCreateRequest(RequestSchema):
    """계정 만들기. 비밀번호 작성 규칙은 service 가 확인한다 (PASSWORD_POLICY_VIOLATION)."""

    email: str = Field(max_length=255, pattern=_EMAIL_PATTERN, description="로그인 아이디 (이메일)")
    name: str = Field(min_length=1, max_length=50, description="이름")
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(
        default=None, ge=1, description="소속 센터 번호. 병원 담당자는 필수, 관리자는 넣지 않는다"
    )
    password: str = Field(min_length=1, max_length=200, description="비밀번호")
    password_change_required: bool = Field(
        default=False, description="다음 로그인에서 비밀번호를 바꿔야 하는지"
    )

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        """형식 검사 전에 앞뒤 공백을 지우고 소문자로 바꾼다."""
        return value.strip().lower() if isinstance(value, str) else value


class AccountResponse(Schema):
    id: int = Field(description="계정 번호")
    email: str = Field(description="로그인 아이디 (이메일)")
    name: str = Field(description="이름")
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자만)")
    status: AccountStatus = Field(description="계정 상태")
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    last_active_at: KstDatetime = Field(
        description="미사용 차단 기간을 세는 기준 시각. 마지막 로그인, 계정을 만든 시각, "
        "차단을 푼 시각 중 가장 늦은 것"
    )
    created_at: KstDatetime = Field(description="만든 시각")


class AccountDetailResponse(AccountResponse):
    """관리자 계정 관리에서 쓰는 계정 정보. 내 계정 정보보다 항목이 많다."""

    last_login_at: KstDatetime | None = Field(description="마지막 로그인 시각. 한 번도 없으면 null")


@dataclass(frozen=True)
class TotpCredential:
    """로그인 때 2차 인증 번호를 확인하려고 읽는 값. 응답으로 내보내지 않는다 (LG-04)."""

    totp_secret_encrypted: str
    last_used_step: int | None


@dataclass(frozen=True)
class TotpRegistrationData:
    """service → repository 전달용. 비밀값은 암호화한 값만 담는다 (LG-04)."""

    account_id: int
    totp_secret_encrypted: str
    registered_at: datetime
    # 등록할 때 확인한 번호의 시간 구간. 그 번호로 바로 로그인하지 못하게 한다.
    used_step: int


@dataclass(frozen=True)
class PasswordUpdateData:
    """service → repository 전달용. 해시만 담는다."""

    account_id: int
    password_hash: str
    changed_at: datetime


@dataclass(frozen=True)
class AccountCreateData:
    """service → repository 전달용."""

    email: str
    name: str
    account_type: AccountType
    center_id: int | None
    password_hash: str
    password_change_required: bool
    password_changed_at: datetime
