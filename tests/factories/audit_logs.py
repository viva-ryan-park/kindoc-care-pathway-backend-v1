from app.audit_logs.schemas import AuditActor, AuditEntry
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType

ADMIN_ACTOR = AuditActor(
    account_id=None, name="홍길동", actor_type=AuditActorType.ADMIN, center_id=None
)


def build_audit_entry(
    *,
    actor: AuditActor = ADMIN_ACTOR,
    action: AuditAction = AuditAction.LOGOUT,
    target_id: str | None = "5",
    user_agent: str | None = "Mozilla/5.0",
) -> AuditEntry:
    """남길 사건 하나 (저장 안 함)."""
    return AuditEntry(
        action=action,
        actor=actor,
        target_type=AuditTargetType.ACCOUNT,
        target_id=target_id,
        ip_address="203.0.113.7",
        user_agent=user_agent,
    )
