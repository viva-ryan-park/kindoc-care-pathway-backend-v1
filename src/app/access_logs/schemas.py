from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Protocol, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.schemas import RequestSchema
from app.enums.access_logs import AccessAction, AccessReason
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType


class AccessAccount(Protocol):
    """본 계정의 모양.

    다른 도메인의 스키마(auth 의 CurrentAccount)를 import 하지 않으려고 모양만 정한다.
    """

    @property
    def id(self) -> int: ...
    @property
    def account_role(self) -> AccountRole: ...
    @property
    def center_id(self) -> int | None: ...


@dataclass(frozen=True)
class AccessEntry:
    """남길 열람 하나. 다른 도메인의 service 가 만들어 record 에 넘긴다."""

    action: AccessAction
    account: AccessAccount
    checkup_result_id: int | None = None
    detail: dict[str, Any] | None = None
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class AccessReasonData:
    """열람 사유. 등록한 사유를 찾아 열람 기록에 옮길 때 쓴다."""

    reason_code: AccessReason
    reason_detail: str | None


@dataclass(frozen=True)
class AccessLogCreateData:
    """service → repository 전달용."""

    entry: AccessEntry
    actor_type: AuditActorType
    center_id: int | None
    request_id: str | None
    reason: AccessReasonData | None


@dataclass(frozen=True)
class AccessReasonCreateData:
    """service → repository 전달용."""

    account_id: int
    checkup_result_id: int
    logged_in_at: datetime
    reason: AccessReasonData


_REASON_DETAIL_MAX_LENGTH = 255


class AccessReasonCreateRequest(RequestSchema):
    reason_code: AccessReason = Field(
        description="열람 사유. CUSTOMER_INQUIRY 고객 문의 대응, ERROR_CHECK 오류 확인, "
        "CORRECTION_REQUEST 데이터 정정 요청 처리, ETC 기타"
    )
    reason_detail: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, max_length=_REASON_DETAIL_MAX_LENGTH)
        ]
        | None
    ) = Field(
        default=None,
        description="상세 사유 (255자까지). 사유가 ETC 면 반드시 적는다. 앞뒤 공백은 지운다",
    )

    @model_validator(mode="after")
    def _check_detail(self) -> Self:
        if self.reason_detail == "":
            self.reason_detail = None
        if self.reason_code == AccessReason.ETC and self.reason_detail is None:
            raise ValueError("기타를 고르면 상세 사유를 적어 주세요.")
        return self
