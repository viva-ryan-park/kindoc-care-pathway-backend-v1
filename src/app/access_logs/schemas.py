from dataclasses import dataclass
from typing import Any, Protocol

from app.enums.access_logs import AccessAction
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
class AccessLogCreateData:
    """service → repository 전달용."""

    entry: AccessEntry
    actor_type: AuditActorType
    center_id: int | None
    request_id: str | None
