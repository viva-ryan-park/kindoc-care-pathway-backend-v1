from typing import Any

from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType


class AuditLog(Model, BaseMixin):
    """감사 기록 한 건 (SFR-022). 추가만 하고 고치거나 지우지 않는다.

    created_at 이 사건 시각이다. 비밀번호·토큰은 어느 칸에도 넣지 않는다.
    """

    # 계정을 지우지 못하게 막는다. 기록이 가리키는 계정이 사라지면 안 된다.
    actor_account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="audit_logs",
        null=True,
        on_delete=fields.RESTRICT,
        description="한 사람의 계정. 로그인 전 사건이나 서버 명령이면 비어 있다",
    )
    actor_account_id: int | None
    # 이름이 나중에 바뀌어도 그때의 이름을 남긴다.
    actor_name = fields.CharField(max_length=30, null=True, description="한 사람의 당시 이름")
    actor_type = fields.CharEnumField(AuditActorType, max_length=20, description="한 사람의 유형")
    # 외래키를 걸지 않는다. 그때의 센터 번호를 사본으로 남긴다 (actor_name 과 같다).
    # 센터를 지워도 번호는 기록에 남고, 기록이 센터 삭제를 막지 않는다.
    center_id = fields.BigIntField(null=True, description="한 사람의 소속 센터 번호")
    action = fields.CharEnumField(AuditAction, max_length=50, description="한 일")
    target_type = fields.CharEnumField(AuditTargetType, max_length=30, description="대상 종류")
    # 검진 건처럼 숫자 번호도 문자로 적는다. 없는 아이디로 로그인했으면 비어 있다.
    target_id = fields.CharField(max_length=64, null=True, description="대상 번호")
    before_value: dict[str, Any] | None = fields.JSONField(null=True, description="바뀌기 전 값")
    after_value: dict[str, Any] | None = fields.JSONField(null=True, description="바뀐 뒤 값")
    reason = fields.CharField(
        max_length=255, null=True, description="사유. 사람이 쓴 사유나 시스템 이유 코드"
    )
    # 대상 계정이 없어도 누구의 아이디로 시도했는지 남긴다.
    login_email = fields.CharField(
        max_length=255, null=True, description="로그인 사건에서 입력한 아이디"
    )
    ip_address = fields.CharField(max_length=45, null=True, description="요청한 IP")
    user_agent = fields.CharField(max_length=255, null=True, description="요청한 브라우저 정보")
    # 요청 ID 는 받은 헤더 값을 쓰며 128자까지 받는다 (core/middleware.py).
    request_id = fields.CharField(
        max_length=128, null=True, description="요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다"
    )

    class Meta:
        table = "audit_logs"
