from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import EmailStr, Field, StringConstraints, field_validator, model_validator

from app.core.constants import MAX_PAGE_SIZE
from app.core.pagination import PageQuery
from app.core.schemas import KstDatetime, RequestSchema, Schema
from app.enums.accounts import AccessService, AccountRole
from app.lib.passwords import RULE_DESCRIPTION, is_valid_password

# DB 칸 길이와 같게 둔다. 더 길면 저장할 때 DB 오류가 난다.
_EMAIL_MAX_LENGTH = 255
_NAME_MAX_LENGTH = 30
_PHONE_NUMBER_MAX_LENGTH = 100
# 센터 병원코드 칸 길이와 같다.
_CENTER_CODE_MAX_LENGTH = 50
# 이름(30자)·병원명(100자) 칸 가운데 긴 쪽에 맞춘다.
_SEARCH_MAX_LENGTH = 100
# 기존 계정 목록과 같은 한 페이지 항목 수. 공통 기본값(20)과 다르다.
_ACCOUNT_LIST_PAGE_SIZE = 50


# 소속 센터 병원코드: 앞뒤 공백을 지우고, 지운 뒤 비어 있으면 거절한다.
# 대소문자는 service 가 맞춘다.
_CenterCode = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_CENTER_CODE_MAX_LENGTH)
]


class AccountCreateRequest(RequestSchema):
    # EmailStr 는 앞뒤 공백을 지우고 @ 뒤 도메인을 소문자로 바꾼다. @ 앞은 입력한 그대로 둔다.
    email: EmailStr = Field(max_length=_EMAIL_MAX_LENGTH, description="로그인 아이디 (이메일)")
    password: str = Field(description="비밀번호. 8~64자, 영문·숫자·특수문자 각 하나 이상")
    name: str = Field(max_length=_NAME_MAX_LENGTH, description="이름")
    phone_number: str = Field(
        default="", max_length=_PHONE_NUMBER_MAX_LENGTH, description="전화번호"
    )
    account_role: AccountRole = Field(description="계정 롤")
    center_code: _CenterCode | None = Field(
        default=None,
        description="소속 센터 병원코드 (대소문자 상관없음). "
        "병원 담당자는 꼭 넣고, 관리자는 넣지 않는다",
    )
    is_account_manager: bool = Field(
        default=False, description="계정 관리 권한. 관리자만 참으로 할 수 있다"
    )
    is_active: bool = Field(default=True, description="사용 여부")

    @field_validator("password")
    @classmethod
    def _check_password_rule(cls, value: str) -> str:
        if not is_valid_password(value):
            raise ValueError(RULE_DESCRIPTION)
        return value

    @model_validator(mode="after")
    def _check_role_fields(self) -> Self:
        _check_role_fields(self.account_role, self.center_code, self.is_account_manager)
        return self


class AccountUpdateRequest(RequestSchema):
    """계정 고치기. 모든 칸을 보낸다. 이메일·비밀번호는 여기서 바꾸지 않는다."""

    name: str = Field(max_length=_NAME_MAX_LENGTH, description="이름")
    phone_number: str = Field(
        max_length=_PHONE_NUMBER_MAX_LENGTH, description="전화번호. 없으면 빈 문자열"
    )
    account_role: AccountRole = Field(description="계정 롤")
    center_code: _CenterCode | None = Field(
        description="소속 센터 병원코드 (대소문자 상관없음). 병원 담당자는 꼭 넣고, 관리자는 null"
    )
    is_account_manager: bool = Field(description="계정 관리 권한. 관리자만 참으로 할 수 있다")
    is_active: bool = Field(description="사용 여부")

    @model_validator(mode="after")
    def _check_role_fields(self) -> Self:
        _check_role_fields(self.account_role, self.center_code, self.is_account_manager)
        return self


class AccountStatusUpdateRequest(RequestSchema):
    is_active: bool = Field(description="사용 여부")


class AccountPasswordResetRequest(RequestSchema):
    password: str = Field(
        description="초기화할 비밀번호. 8~64자, 영문·숫자·특수문자 각 하나 이상. "
        "화면이 무작위로 만든다"
    )

    @field_validator("password")
    @classmethod
    def _check_password_rule(cls, value: str) -> str:
        if not is_valid_password(value):
            raise ValueError(RULE_DESCRIPTION)
        return value


def _check_role_fields(
    account_role: AccountRole, center_code: str | None, is_account_manager: bool
) -> None:
    """롤에 맞지 않는 소속 센터·계정 관리 권한이면 ValueError (400)."""
    if account_role == AccountRole.USER and center_code is None:
        raise ValueError("병원 담당자는 소속 센터가 있어야 합니다.")
    if account_role == AccountRole.ADMIN and center_code is not None:
        raise ValueError("관리자는 소속 센터를 넣을 수 없습니다.")
    if account_role == AccountRole.USER and is_account_manager:
        raise ValueError("병원 담당자에게는 계정 관리 권한을 줄 수 없습니다.")


class AccountCenter(Schema):
    """계정의 소속 센터. 기존 내 정보(MeDTO.center)와 같은 칸."""

    id: int = Field(description="센터 번호")
    name: str = Field(description="병원명")
    code: str = Field(description="병원코드")


class AccountResponse(Schema):
    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    email: str = Field(description="로그인 아이디 (이메일)")
    name: str = Field(description="이름")
    account_role: AccountRole = Field(description="계정 롤")
    access_service: AccessService = Field(description="접속할 수 있는 서비스")
    center: AccountCenter | None = Field(
        description="소속 센터 (병원 담당자). 관리자처럼 소속이 없으면 null"
    )
    is_active: bool = Field(description="사용 여부")
    is_account_manager: bool = Field(
        description=(
            "계정 관리 권한. 참이면 계정 만들기·고치기·중지·비밀번호 초기화·잠금 풀기를 할 수 있다"
        )
    )
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다"
    )
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    is_totp_setup_required: bool = Field(
        description="2차 인증 등록 필요 여부. 관리자가 등록하지 않았으면 참이고, "
        "등록하기 전까지 2차 인증 등록·비밀번호 변경·로그아웃·내 정보 말고는 "
        "403 TOTP_SETUP_REQUIRED 를 받는다"
    )
    last_visit_at: KstDatetime | None = Field(description="마지막 접속 시각")


class AccountListQuery(PageQuery):
    """계정 목록 검색 조건과 페이지 (쿼리 파라미터). 모두 선택."""

    size: int = Field(
        default=_ACCOUNT_LIST_PAGE_SIZE,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"한 페이지 항목 수 (기본 {_ACCOUNT_LIST_PAGE_SIZE}, 최대 {MAX_PAGE_SIZE})",
    )
    search: str | None = Field(
        default=None,
        max_length=_SEARCH_MAX_LENGTH,
        description="이름 또는 소속 센터 병원명에 이 글자가 들어간 계정만",
    )
    center_id: int | None = Field(default=None, description="이 센터 소속 계정만")
    account_role: AccountRole | None = Field(default=None, description="이 계정 롤만")
    access_service: AccessService | None = Field(
        default=None, description="이 서비스에 접속하는 계정만"
    )
    is_active: bool | None = Field(default=None, description="이 사용 여부의 계정만")
    is_account_manager: bool | None = Field(
        default=None, description="참이면 계정 관리 권한이 있는 계정만, 거짓이면 없는 계정만"
    )
    is_login_blocked: bool | None = Field(
        default=None,
        description="참이면 로그인이 막힌 계정만(로그인 잠금 isLocked 또는 "
        "미사용 차단 isInactive), 거짓이면 막히지 않은 계정만",
    )


class AccountListItem(Schema):
    """계정 목록의 한 줄."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    account_role: AccountRole = Field(description="계정 롤")
    access_service: AccessService = Field(description="접속할 수 있는 서비스")
    center: AccountCenter | None = Field(
        description="소속 센터 (병원 담당자). 관리자처럼 소속이 없으면 null"
    )
    name: str = Field(description="이름")
    email: str = Field(description="로그인 아이디 (이메일)")
    last_visit_at: KstDatetime | None = Field(description="마지막 접속 시각. 접속한 적 없으면 null")
    is_active: bool = Field(description="사용 여부")
    is_account_manager: bool = Field(description="계정 관리 권한")
    is_locked: bool = Field(
        description="로그인 실패가 쌓여 지금 잠겼는지. 관리자가 풀 때까지 가는 잠금과 "
        "아직 끝나지 않은 시간 잠금(계정 잠금, 한 IP 만 막는 IP별 잠금)을 모두 본다"
    )
    is_inactive: bool = Field(
        description="오래 접속하지 않아 로그인이 막혔는지 (보안 점검표 AC-05)"
    )
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")


class AccountDetailResponse(Schema):
    """계정 상세. 비밀번호·토큰 같은 숨길 값만 빼고 모두 보여 준다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    account_role: AccountRole = Field(description="계정 롤")
    access_service: AccessService = Field(description="접속할 수 있는 서비스")
    center: AccountCenter | None = Field(
        description="소속 센터 (병원 담당자). 관리자처럼 소속이 없으면 null"
    )
    name: str = Field(description="이름")
    email: str = Field(description="로그인 아이디 (이메일)")
    phone_number: str = Field(description="전화번호. 없으면 빈 문자열")
    is_active: bool = Field(description="사용 여부")
    is_account_manager: bool = Field(description="계정 관리 권한")
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 처음 비밀번호를 아직 바꾸지 않았다"
    )
    is_locked: bool = Field(
        description="로그인 실패가 쌓여 지금 잠겼는지. 관리자가 풀 때까지 가는 잠금과 "
        "아직 끝나지 않은 시간 잠금(계정 잠금, 한 IP 만 막는 IP별 잠금)을 모두 본다"
    )
    is_inactive: bool = Field(
        description="오래 접속하지 않아 로그인이 막혔는지 (보안 점검표 AC-05)"
    )
    is_totp_registered: bool = Field(
        description="2차 인증을 등록했는지. 참이면 계정 관리자가 재설정할 수 있다"
    )
    last_visit_at: KstDatetime | None = Field(description="마지막 접속 시각. 접속한 적 없으면 null")
    last_visit_ip_address: str | None = Field(description="마지막 접속 IP")
    last_visit_user_agent: str | None = Field(description="마지막 접속 브라우저 정보")
    created_at: KstDatetime = Field(description="계정을 만든 시각")
    updated_at: KstDatetime = Field(description="계정 정보를 마지막으로 고친 시각")


@dataclass(frozen=True)
class AccountLoginBlockFilter:
    """계정 목록의 로그인 막힘 조건. service → repository 전달용.

    locked_emails: 실패 잠금이 걸린 이메일 (소문자).
    inactive_before: 이 시각 전부터 접속이 없으면 미사용이다.
    """

    is_blocked: bool
    locked_emails: list[str]
    inactive_before: datetime


@dataclass(frozen=True)
class AccountCreateData:
    """service → repository 전달용."""

    user_key: str
    email: str
    password_hash: str
    name: str
    phone_number: str
    account_role: AccountRole
    access_service: AccessService
    center_id: int | None
    is_active: bool
    is_account_manager: bool
    is_password_change_required: bool


class LoginAccount(Schema):
    """로그인 확인을 통과한 계정. 토큰 발급과 로그인 응답에 쓴다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    name: str = Field(description="이름")
    account_role: AccountRole = Field(description="계정 롤")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다"
    )
    has_active_session: bool = Field(
        description="이미 로그인된 곳이 있는지. 리프레시 토큰이 아직 끝나지 않았으면 참"
    )
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    is_totp_setup_required: bool = Field(
        description="2차 인증 등록 필요 여부. 관리자가 등록하지 않았으면 참이고, "
        "등록하기 전까지 2차 인증 등록·비밀번호 변경·로그아웃·내 정보 말고는 "
        "403 TOTP_SETUP_REQUIRED 를 받는다"
    )


class SessionAccount(Schema):
    """토큰의 user_key 로 찾은 계정. 토큰 확인·갱신 때 저장된 리프레시 토큰 해시와 맞춰 본다."""

    id: int = Field(description="계정 번호")
    user_key: str = Field(description="계정 키 (UUID)")
    name: str = Field(description="이름")
    account_role: AccountRole = Field(description="계정 롤")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자)")
    is_active: bool = Field(description="사용 여부")
    is_account_manager: bool = Field(description="계정 관리 권한")
    is_password_change_required: bool = Field(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다"
    )
    refresh_token_hash: str = Field(description="리프레시 토큰 해시. 비어 있으면 로그아웃한 상태")
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    is_totp_setup_required: bool = Field(
        description="2차 인증 등록 필요 여부. 관리자가 등록하지 않았으면 참이고, "
        "등록하기 전까지 2차 인증 등록·비밀번호 변경·로그아웃·내 정보 말고는 "
        "403 TOTP_SETUP_REQUIRED 를 받는다"
    )
    is_inactive: bool = Field(
        description="오래 접속하지 않아 로그인·토큰 갱신이 막혔는지 (보안 점검표 AC-05)"
    )


@dataclass(frozen=True)
class TotpCredential:
    """로그인 때 2차 인증 번호를 확인하려고 읽는 값. 응답으로 내보내지 않는다 (LG-04)."""

    totp_secret_encrypted: str
    last_used_step: int | None


@dataclass(frozen=True)
class TotpRegistrationData:
    """2차 인증을 등록할 때 계정에 넣는 값. service → repository 전달용.

    used_step: 등록 확인에 쓴 번호의 시간 구간. 같은 번호로 바로 로그인하지 못하게 남긴다.
    """

    account_id: int
    totp_secret_encrypted: str
    registered_at: datetime
    used_step: int


@dataclass(frozen=True)
class AccountLoginRecord:
    """로그인에 성공했을 때 계정에 남기는 값. service → repository 전달용."""

    refresh_token_hash: str
    refresh_token_expires_at: datetime
    visited_at: datetime
    ip_address: str | None
    user_agent: str | None


class LoginCheckOutcome(StrEnum):
    """로그인 확인 결과. 이메일 → 비밀번호 → 사용 여부 → 미사용 순서로 보고 처음 걸린 것을 준다."""

    PASSED = "PASSED"
    UNKNOWN_EMAIL = "UNKNOWN_EMAIL"
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    WRONG_CREDENTIAL = "WRONG_CREDENTIAL"
    STOPPED = "STOPPED"
    # 오래 접속하지 않아 막혔다 (보안 점검표 AC-05).
    INACTIVE = "INACTIVE"


@dataclass(frozen=True)
class LoginCheck:
    """로그인 확인 결과와 찾은 계정. 오류를 내고 기록하는 일은 부르는 쪽이 한다.

    account_id: 이메일로 계정을 찾았으면 그 번호 (없는 이메일이면 None)
    account: 확인을 모두 통과했을 때만 있다
    """

    outcome: LoginCheckOutcome
    account_id: int | None = None
    account: LoginAccount | None = None


class PasswordChangeOutcome(StrEnum):
    """비밀번호 변경 확인 결과. 현재 → 최근 비밀번호 순서로 보고 처음 걸린 것을 돌려준다."""

    PASSED = "PASSED"
    # 현재 비밀번호가 틀렸다.
    # 이름에 password 를 넣지 않는다 (Ruff S105 가 비밀값으로 오인).
    WRONG_CREDENTIAL = "WRONG_CREDENTIAL"
    # 새 비밀번호가 현재 또는 최근 비밀번호와 같다.
    CREDENTIAL_REUSED = "CREDENTIAL_REUSED"


@dataclass(frozen=True)
class PasswordChangeCheck:
    """비밀번호 변경 확인 결과. 오류를 내고 기록하는 일은 부르는 쪽이 한다.

    was_change_required: 확인할 때 비밀번호 변경이 필요한 계정이었는지
    """

    outcome: PasswordChangeOutcome
    was_change_required: bool


@dataclass(frozen=True)
class PasswordUpdateData:
    """비밀번호를 바꿀 때 계정에 넣는 값. service → repository 전달용.

    비밀번호가 바뀌면 이전 로그인을 끝내므로 새 리프레시 토큰을 함께 넣는다.
    """

    password_hash: str
    refresh_token_hash: str
    refresh_token_expires_at: datetime
