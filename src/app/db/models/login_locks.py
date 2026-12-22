from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.accounts import Account
from app.enums.login_locks import LoginLockScope


class LoginFailure(Model, BaseMixin):
    """로그인 실패 한 번 (없는 아이디, 틀린 비밀번호). 잠금 판정에만 쓴다.

    틀린 2차 인증 번호도 실패로 센다. 비밀번호(2차 인증을 등록했으면 번호까지)가 맞거나
    관리자가 잠금을 풀면 그 이메일의 행을 지운다.
    오래된 행은 실패를 저장할 때 함께 지운다 (login_locks/service.py). 내역은 감사 기록에 남는다.
    """

    # 입력한 이메일을 소문자로 바꿔 넣는다. 없는 아이디도 똑같이 센다.
    email = fields.CharField(max_length=255, description="입력한 아이디 (소문자)")
    # 판정에는 쓰지 않는다. 계정이 지워져도 실패 수는 남아야 하므로 비우기만 한다.
    account: fields.ForeignKeyNullableRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="login_failures",
        null=True,
        on_delete=fields.SET_NULL,
        description="입력한 아이디의 계정. 없는 아이디면 비어 있다",
    )
    account_id: int | None
    ip_address = fields.CharField(max_length=45, description="요청한 IP. 알 수 없으면 unknown")
    failed_at = fields.DatetimeField(db_index=True, description="실패한 시각")

    class Meta:
        table = "login_failures"
        indexes = (("email", "ip_address", "failed_at"), ("email", "failed_at"))


class LoginLock(Model, BaseMixin):
    """로그인 잠금 한 건. 잠긴 동안에는 맞는 비밀번호도 거절한다.

    끝난 잠금은 실패를 저장할 때 함께 지운다. 관리자가 풀 때까지 가는 잠금은 풀 때 지운다.
    """

    email = fields.CharField(max_length=255, db_index=True, description="잠근 아이디 (소문자)")
    scope = fields.CharEnumField(LoginLockScope, max_length=30, description="잠금 범위")
    # EMAIL_AND_IP 잠금에만 넣는다.
    ip_address = fields.CharField(max_length=45, null=True, description="잠근 IP")
    locked_until = fields.DatetimeField(
        null=True, db_index=True, description="풀리는 시각. 비어 있으면 관리자가 풀 때까지"
    )

    class Meta:
        table = "login_locks"
