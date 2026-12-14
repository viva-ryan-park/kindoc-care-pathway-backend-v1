"""감사 기록 스키마 — 계정을 한 사람으로 바꾸기."""

from app.audit_logs.schemas import AuditActor, account_actor
from app.auth.schemas import CurrentAccount
from app.enums.accounts import AccountType
from app.enums.audit_logs import AuditActorType


def _account(account_type: AccountType, center_id: int | None) -> CurrentAccount:
    return CurrentAccount(
        id=5,
        user_key="key-5",
        name="김담당",
        account_type=account_type,
        center_id=center_id,
        is_password_change_required=False,
    )


def test_account_actor_user_account_returns_user_actor_with_center() -> None:
    account = _account(AccountType.USER, 7)

    actor = account_actor(account)

    assert actor == AuditActor(
        account_id=5, name="김담당", actor_type=AuditActorType.USER, center_id=7
    )


def test_account_actor_admin_account_returns_admin_actor() -> None:
    account = _account(AccountType.ADMIN, None)

    actor = account_actor(account)

    assert actor == AuditActor(
        account_id=5, name="김담당", actor_type=AuditActorType.ADMIN, center_id=None
    )
