from typing import Any

from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.access_logs import AccessAction, AccessReason
from app.enums.audit_logs import AuditActorType


class AccessLog(Model, BaseMixin):
    """열람 기록 한 건 (기획 T30, 보안 기준서 4절). 추가만 하고 고치거나 지우지 않는다.

    created_at 이 본 시각이다. 조회에 성공했을 때만 남긴다.
    변경은 감사 기록(audit_logs)에 남는다.
    """

    # 계정을 지우지 못하게 막는다. 기록이 가리키는 계정이 사라지면 안 된다.
    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="access_logs",
        on_delete=fields.RESTRICT,
        description="본 계정",
    )
    account_id: int
    actor_type = fields.CharEnumField(AuditActorType, max_length=20, description="본 계정의 유형")
    # 외래키를 걸지 않는다. 그때의 소속 센터 번호를 사본으로 남긴다 (audit_logs 와 같다).
    center_id = fields.BigIntField(
        null=True, description="본 계정의 소속 센터 번호. 관리자는 비어 있다"
    )
    action = fields.CharEnumField(AccessAction, max_length=20, description="한 일")
    # 외래키를 걸지 않는다. 기록이 검진 결과 삭제를 막지 않는다.
    checkup_result_id = fields.BigIntField(
        null=True, description="본 검진 결과 번호. 검색이면 비어 있다"
    )
    detail: dict[str, Any] | None = fields.JSONField(
        null=True, description="검색 조건. 상세 열람이면 비어 있다"
    )
    reason_code = fields.CharEnumField(
        AccessReason,
        max_length=20,
        null=True,
        description="관리자의 열람 사유. 관리자의 상세 열람(VIEW)이면 반드시 있다",
    )
    reason_detail = fields.CharField(
        max_length=255, null=True, description="관리자가 적은 상세 사유. 사유가 기타면 반드시 있다"
    )
    ip_address = fields.CharField(max_length=45, null=True, description="요청한 IP")
    user_agent = fields.CharField(max_length=255, null=True, description="요청한 브라우저 정보")
    # 요청 ID 는 받은 헤더 값을 쓰며 128자까지 받는다 (core/middleware.py).
    request_id = fields.CharField(
        max_length=128, null=True, description="요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다"
    )

    class Meta:
        table = "access_logs"


class AccessReasonRecord(Model, BaseMixin):
    """관리자가 등록한 열람 사유. 그 검진 결과를 그 로그인 동안 열 수 있다 (보안 기준서 4절).

    추가만 한다. 같은 로그인에서 다시 등록하면 가장 나중 것을 쓴다.
    열람할 때마다 이 사유를 열람 기록(access_logs)에 옮겨 남긴다.
    """

    # 계정을 지우지 못하게 막는다 (access_logs 와 같다).
    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="access_reasons",
        on_delete=fields.RESTRICT,
        description="사유를 등록한 관리자 계정",
    )
    account_id: int
    # 외래키를 걸지 않는다. 사유가 검진 결과 삭제를 막지 않는다 (access_logs 와 같다).
    checkup_result_id = fields.BigIntField(description="열 검진 결과 번호")
    logged_in_at = fields.DatetimeField(
        description="등록할 때 계정의 로그인 시각. 계정의 로그인 시각과 같을 때만 통한다"
    )
    reason_code = fields.CharEnumField(AccessReason, max_length=20, description="열람 사유")
    reason_detail = fields.CharField(
        max_length=255, null=True, description="상세 사유. 사유가 기타면 반드시 있다"
    )

    class Meta:
        table = "access_reasons"
        indexes = (("account_id", "checkup_result_id", "logged_in_at"),)
