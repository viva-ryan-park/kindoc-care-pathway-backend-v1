"""감사 기록 스키마 — 계정을 한 사람으로 바꾸기."""

from app.audit_logs.schemas import AuditActor, account_actor
from app.auth.schemas import CurrentAccount
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditActorType


def _account(account_role: AccountRole, center_id: int | None) -> CurrentAccount:
    return CurrentAccount(
        id=5,
        user_key="key-5",
        name="김담당",
        account_role=account_role,
        center_id=center_id,
        is_account_manager=False,
        is_password_change_required=False,
        is_totp_registered=False,
        is_totp_setup_required=False,
    )


def test_account_actor_user_account_returns_user_actor_with_center() -> None:
    account = _account(AccountRole.USER, 7)

    actor = account_actor(account)

    assert actor == AuditActor(
        account_id=5, name="김담당", actor_type=AuditActorType.USER, center_id=7
    )


def test_account_actor_admin_account_returns_admin_actor() -> None:
    account = _account(AccountRole.ADMIN, None)

    actor = account_actor(account)

    assert actor == AuditActor(
        account_id=5, name="김담당", actor_type=AuditActorType.ADMIN, center_id=None
    )
