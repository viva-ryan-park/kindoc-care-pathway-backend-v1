from datetime import datetime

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
    # 미사용 차단 (보안 준수 기준 AC-05). 차단 여부는 저장하지 않고 로그인할 때 계산한다.
    inactivity_released_at = fields.DatetimeField(
        null=True, description="관리자가 미사용 차단을 푼 시각. 차단 기간은 이 시각부터 다시 센다"
    )
    # 2차 인증 (보안 준수 기준 LG-03·LG-04). 비밀값은 암호화해 넣고 응답·로그에 내보내지 않는다.
    totp_secret_encrypted = fields.CharField(
        max_length=255,
        null=True,
        description="2차 인증 비밀값 (암호화). 등록하지 않았으면 비어 있다",
    )
    totp_registered_at = fields.DatetimeField(null=True, description="2차 인증을 등록한 시각")
    totp_last_used_step = fields.BigIntField(
        null=True,
        description="마지막으로 쓴 2차 인증 번호의 시간 구간. 같은 번호를 다시 쓰지 못하게 한다",
    )

    class Meta:
        table = "accounts"

    @property
    def is_totp_registered(self) -> bool:
        return self.totp_registered_at is not None

    @property
    def last_active_at(self) -> datetime:
        """미사용 기간을 세는 기준 시각.

        마지막 로그인, 계정을 만든 시각, 차단을 푼 시각 중 가장 늦은 것.
        """
        times = [self.created_at, self.last_login_at, self.inactivity_released_at]
        return max(time for time in times if time is not None)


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
