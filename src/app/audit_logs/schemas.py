from dataclasses import dataclass
from typing import Any, Protocol

from app.enums.accounts import AccountType
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType


@dataclass(frozen=True)
class AuditActor:
    """사건을 일으킨 사람. 로그인 전 요청은 ANONYMOUS_ACTOR, 서버 명령은 SYSTEM_ACTOR 를 쓴다."""

    account_id: int | None
    name: str | None
    actor_type: AuditActorType
    center_id: int | None


ANONYMOUS_ACTOR = AuditActor(
    account_id=None, name=None, actor_type=AuditActorType.ANONYMOUS, center_id=None
)
SYSTEM_ACTOR = AuditActor(
    account_id=None, name=None, actor_type=AuditActorType.SYSTEM, center_id=None
)


class AuditableAccount(Protocol):
    """한 사람으로 남길 수 있는 계정의 모양. 이 값들을 가진 스키마면 그대로 넘긴다.

    다른 도메인의 스키마(auth 의 CurrentAccount, accounts 의 LoginAccount)를
    import 하지 않으려고 모양만 정한다.
    """

    @property
    def id(self) -> int: ...
    @property
    def name(self) -> str: ...
    @property
    def account_type(self) -> AccountType: ...
    @property
    def center_id(self) -> int | None: ...


def account_actor(account: AuditableAccount) -> AuditActor:
    """본인 확인이 끝난 계정이 한 사람일 때. 관리자면 ADMIN, 병원 담당자면 USER 다."""
    actor_type = (
        AuditActorType.ADMIN if account.account_type == AccountType.ADMIN else AuditActorType.USER
    )
    return AuditActor(
        account_id=account.id, name=account.name, actor_type=actor_type, center_id=account.center_id
    )


@dataclass(frozen=True)
class AuditEntry:
    """남길 사건 하나. 다른 도메인의 service 가 만들어 record 에 넘긴다.

    비밀번호·토큰은 어느 값에도 넣지 않는다.
    """

    action: AuditAction
    actor: AuditActor
    target_type: AuditTargetType
    target_id: str | None
    reason: str | None = None
    login_email: str | None = None
    before_value: dict[str, Any] | None = None
    after_value: dict[str, Any] | None = None
    ip_address: str | None = None
    user_agent: str | None = None


@dataclass(frozen=True)
class AuditLogCreateData:
    """service → repository 전달용."""

    entry: AuditEntry
    request_id: str | None
