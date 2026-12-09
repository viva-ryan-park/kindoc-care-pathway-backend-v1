from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.auth_sessions import SessionRevokeReason


class AuthSession(Model, BaseMixin):
    """로그인 세션. 로그인 한 번에 하나 (보안 준수 기준 SS-01~04, SS-08)."""

    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account", related_name="auth_sessions", on_delete=fields.RESTRICT
    )
    account_id: int
    # 토큰 원문은 저장하지 않는다. DB 가 새어도 토큰을 쓸 수 없게 한다 (SS-08).
    refresh_token_hash = fields.CharField(
        max_length=64, unique=True, description="현재 리프레시 토큰의 SHA-256 해시"
    )
    previous_refresh_token_hash = fields.CharField(
        max_length=64,
        null=True,
        db_index=True,
        description="바로 전 리프레시 토큰의 SHA-256 해시. 다시 들어오면 탈취로 보고 세션을 끝낸다",
    )
    expires_at = fields.DatetimeField(description="세션이 끝나는 시각")
    revoked_at = fields.DatetimeField(null=True, description="세션을 끝낸 시각")
    revoked_reason = fields.CharEnumField(
        SessionRevokeReason, max_length=30, null=True, description="세션을 끝낸 이유"
    )
    ip_address = fields.CharField(max_length=45, null=True, description="로그인한 IP")
    user_agent = fields.CharField(max_length=255, null=True, description="로그인한 브라우저 정보")

    class Meta:
        table = "auth_sessions"
