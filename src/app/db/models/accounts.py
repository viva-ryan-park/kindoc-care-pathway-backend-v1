from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.enums.accounts import AccountStatus, AccountType


class Account(Model, BaseMixin):
    """Pathway 로그인 계정. 사람 한 명에 하나 (보안 준수 기준 AC-01)."""

    # 서비스가 소문자로 바꿔 저장한다. 대소문자만 다른 같은 주소가 두 계정이 되지 않게 한다.
    email = fields.CharField(
        max_length=255, unique=True, description="로그인 아이디 (이메일, 소문자)"
    )
    name = fields.CharField(max_length=50, description="이름")
    account_type = fields.CharEnumField(AccountType, max_length=20, description="계정 유형")
    # 센터 테이블이 생기면 FK 로 바꾼다. 관리자는 소속 센터가 없다.
    center_id = fields.BigIntField(null=True, description="소속 센터 번호 (병원 담당자만)")
    status = fields.CharEnumField(
        AccountStatus, max_length=20, default=AccountStatus.ACTIVE, description="계정 상태"
    )
    password_hash = fields.CharField(max_length=100, description="비밀번호 bcrypt 해시")
    password_change_required = fields.BooleanField(
        default=False, description="다음 로그인에서 비밀번호를 바꿔야 하는지 (초기화된 계정)"
    )
    password_changed_at = fields.DatetimeField(description="비밀번호를 마지막으로 정한 시각")
    last_login_at = fields.DatetimeField(null=True, description="마지막 로그인 시각")

    class Meta:
        table = "accounts"


class PasswordHistory(Model, BaseMixin):
    """계정이 썼던 비밀번호 해시. 최근 비밀번호를 다시 쓰지 못하게 비교한다 (PW-03)."""

    # 계정은 지우지 않고 중지하므로 계정이 지워지는 일은 없다. 지우려 하면 막는다.
    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account", related_name="password_histories", on_delete=fields.RESTRICT
    )
    account_id: int
    password_hash = fields.CharField(max_length=100, description="비밀번호 bcrypt 해시")

    class Meta:
        table = "password_histories"
