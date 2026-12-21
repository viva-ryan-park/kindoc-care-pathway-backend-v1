from typing import Any

from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin


class Notification(Model, BaseMixin):
    """알림 메시지 (기존 notifications 와 같은 칸, 2026-12-21 결정).

    알림톡 템플릿 코드와 본문을 담는다. 행은 담당자가 넣는다. 유소견 안내 알림톡은
    msg_type EVALUATION_SEND_SCHEDULE, send_type KAKAO 행을 쓴다 (기존과 같음).
    기존의 기업 플랫폼(platform_id) 칸은 Pathway 에 그 테이블이 없어 뺐다 (기존과 다름).
    """

    template_code = fields.CharField(
        max_length=50, default="", description="카카오 심사를 통과한 알림톡 템플릿 코드"
    )
    title = fields.TextField(default="", description="제목")
    body = fields.TextField(description="본문")
    msg_type = fields.CharField(max_length=50, default="", description="메시지 종류")
    send_type = fields.CharField(max_length=50, default="", description="발송 채널 (KAKAO 등)")
    data: Any = fields.JSONField(description="추가 데이터")
    recipient_group = fields.CharField(max_length=20, default="ALL", description="받는 그룹")

    class Meta:
        table = "notifications"

    def __str__(self) -> str:
        return self.template_code
