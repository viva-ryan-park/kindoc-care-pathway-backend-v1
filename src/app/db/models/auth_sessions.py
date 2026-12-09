from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.auth_sessions import LoginLockScope, SessionRevokeReason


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


class LoginFailure(Model, BaseMixin):
    """로그인 실패 한 번 (보안 준수 기준 LG-02). 잠글지 셀 때 쓴다.

    계정이 아니라 입력한 아이디로 센다. 없는 아이디도 똑같이 세야 잠금 응답으로 계정이 있는지
    알 수 없다 (LG-01). 그 아이디로 로그인에 성공하면 지운다.
    """

    email = fields.CharField(max_length=255, description="입력한 아이디 (소문자로 바꾼 이메일)")
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="login_failures",
        null=True,
        on_delete=fields.RESTRICT,
        description="아이디에 해당하는 계정. 없는 아이디면 비어 있다",
    )
    account_id: int | None
    ip_address = fields.CharField(max_length=45, null=True, description="로그인을 시도한 IP")
    failed_at = fields.DatetimeField(description="실패한 시각")

    class Meta:
        table = "login_failures"
        indexes = (("email", "failed_at"),)


class LoginLock(Model, BaseMixin):
    """로그인 잠금 한 번 (보안 준수 기준 LG-02). 풀리는 시각까지 맞는 비밀번호도 거절한다."""

    email = fields.CharField(max_length=255, description="잠근 아이디 (소문자로 바꾼 이메일)")
    scope = fields.CharEnumField(LoginLockScope, max_length=20, description="잠금 범위")
    ip_address = fields.CharField(
        max_length=45, null=True, description="잠근 IP. 범위가 EMAIL 이면 비어 있다"
    )
    locked_until = fields.DatetimeField(description="잠금이 풀리는 시각")

    class Meta:
        table = "login_locks"
        indexes = (("email", "locked_until"),)
