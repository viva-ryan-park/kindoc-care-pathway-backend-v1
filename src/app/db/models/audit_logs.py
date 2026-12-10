from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.audit_logs import AuditEvent, AuditReason


class AuditLog(Model, BaseMixin):
    """감사 기록 한 건 (보안 준수 기준 AU-01~03). 추가만 하고 고치거나 지우지 않는다.

    비밀번호·토큰·2차 인증 번호는 남기지 않는다 (AU-02).
    """

    event = fields.CharEnumField(AuditEvent, max_length=40, description="사건")
    reason = fields.CharEnumField(AuditReason, max_length=30, null=True, description="사건의 이유")
    actor_account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="audit_logs_as_actor",
        null=True,
        on_delete=fields.RESTRICT,
        description="한 사람의 계정. 로그인 전 사건이나 서버 명령이면 비어 있다",
    )
    actor_account_id: int | None
    target_account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="audit_logs_as_target",
        null=True,
        on_delete=fields.RESTRICT,
        description="사건의 대상 계정. 없는 아이디로 로그인했으면 비어 있다",
    )
    target_account_id: int | None
    login_email = fields.CharField(
        max_length=255,
        null=True,
        description="로그인 사건에서 입력한 아이디 (소문자로 바꾼 이메일)",
    )
    ip_address = fields.CharField(max_length=45, null=True, description="요청한 IP")
    user_agent = fields.CharField(max_length=255, null=True, description="요청한 브라우저 정보")
    request_id = fields.CharField(
        max_length=64, null=True, description="요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다"
    )
    occurred_at = fields.DatetimeField(description="사건 시각")

    class Meta:
        table = "audit_logs"
        indexes = (("login_email", "occurred_at"),)
