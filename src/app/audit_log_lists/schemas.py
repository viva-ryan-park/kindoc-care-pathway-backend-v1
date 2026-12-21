from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Self

from pydantic import Field, StringConstraints, model_validator

from app.core.pagination import PageQuery
from app.core.schemas import KstDatetime, Schema
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType

# DB 칸 길이와 같다 (audit_logs.target_id).
_TARGET_ID_MAX_LENGTH = 64

_TargetId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=_TARGET_ID_MAX_LENGTH)
]


class AuditLogListQuery(PageQuery):
    """변경 기록 검색 조건과 페이지 (쿼리 파라미터). 모두 선택."""

    start_date: date | None = Field(default=None, description="기간 시작일. 없으면 종료일 90일 전")
    end_date: date | None = Field(default=None, description="기간 종료일 (그날 포함). 없으면 오늘")
    center_id: int | None = Field(default=None, ge=1, description="한 사람의 소속 센터 번호")
    account_id: int | None = Field(default=None, ge=1, description="한 사람의 계정 번호")
    action: AuditAction | None = Field(default=None, description="이 행위만")
    target_type: AuditTargetType | None = Field(default=None, description="이 대상 종류만")
    target_id: _TargetId | None = Field(default=None, description="이 대상 번호만")

    @model_validator(mode="after")
    def _check_period(self) -> Self:
        if self.start_date and self.end_date and self.start_date > self.end_date:
            raise ValueError("시작일은 종료일보다 늦을 수 없습니다.")
        return self


class AuditLogListItem(Schema):
    """변경 기록 한 줄. 테이블의 칸을 모두 싣고 병원 이름을 더한다 (2026-12-21 결정)."""

    id: int = Field(description="기록 번호")
    created_at: KstDatetime = Field(description="일시")
    account_id: int | None = Field(description="한 사람의 계정 번호. 로그인 전 사건이면 null")
    actor_name: str | None = Field(description="한 사람의 당시 이름")
    actor_type: AuditActorType = Field(description="한 사람의 유형")
    center_id: int | None = Field(description="한 사람의 소속 센터 번호")
    center_name: str | None = Field(description="병원명. 소속 센터가 없거나 지워졌으면 null")
    action: AuditAction = Field(description="행위")
    target_type: AuditTargetType = Field(description="대상 종류")
    target_id: str | None = Field(description="대상 번호")
    before_value: dict[str, Any] | None = Field(description="바뀌기 전 값")
    after_value: dict[str, Any] | None = Field(description="바뀐 뒤 값")
    reason: str | None = Field(description="사유. 사람이 쓴 사유나 시스템 이유 코드")
    login_email: str | None = Field(description="로그인 사건에서 입력한 아이디")
    ip_address: str | None = Field(description="요청한 IP")
    user_agent: str | None = Field(description="요청한 브라우저 정보")
    request_id: str | None = Field(description="요청 ID")


@dataclass(frozen=True)
class AuditLogListFilter:
    """service → repository 전달용."""

    # UTC [시작, 끝)
    start_at: datetime
    end_at: datetime
    center_id: int | None
    account_id: int | None
    action: AuditAction | None
    target_type: AuditTargetType | None
    target_id: str | None
