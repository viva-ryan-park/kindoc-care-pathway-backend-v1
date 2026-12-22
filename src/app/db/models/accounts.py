from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.db.models.checkup_centers import CheckupCenter
from app.enums.accounts import AccessService, AccountRole


class Account(Model, BaseMixin):
    """Pathway 로그인 계정 (관리자, 병원 담당자)."""

    # 토큰과 API 에서 계정을 가리키는 값. 계정을 만들 때 UUID 를 넣는다.
    user_key = fields.CharField(max_length=100, unique=True, description="계정 키 (UUID)")
    # @ 앞은 입력한 그대로, @ 뒤 도메인은 소문자로 저장된다 (요청 스키마의 EmailStr).
    # DB 정렬 규칙이 대소문자를 구분하지 않아 대소문자만 다른 주소는 고유 제약에 걸린다.
    email = fields.CharField(max_length=255, unique=True, description="로그인 아이디 (이메일)")
    password_hash = fields.TextField(description="비밀번호 해시")
    # 비어 있으면 로그인한 세션이 없다. 원문이 아니라 해시를 넣는다 (보안 점검표 IA-04).
    refresh_token_hash = fields.TextField(default="", description="리프레시 토큰 해시")
    # 해시는 토큰을 되살릴 수 없어 만료 시각을 따로 둔다. 해시와 함께 넣고 함께 비운다.
    refresh_token_expires_at = fields.DatetimeField(
        null=True, description="리프레시 토큰이 끝나는 시각"
    )
    name = fields.CharField(max_length=30, description="이름")
    phone_number = fields.CharField(max_length=100, default="", description="전화번호")
    account_role = fields.CharEnumField(AccountRole, max_length=20, description="계정 롤")
    # 기본값을 두지 않는다. 계정을 만드는 코드가 반드시 값을 넣는다.
    access_service = fields.CharEnumField(
        AccessService, max_length=20, description="접속할 수 있는 서비스"
    )
    # 관리자는 소속 센터가 없다. 담당자가 있는 센터는 지울 수 없다.
    center: fields.ForeignKeyNullableRelation[CheckupCenter] = fields.ForeignKeyField(
        "models.CheckupCenter",
        related_name="accounts",
        null=True,
        on_delete=fields.RESTRICT,
        description="소속 센터 (병원 담당자)",
    )
    center_id: int | None
    # 기본값을 두지 않는다. 계정을 만드는 코드가 반드시 값을 넣는다.
    is_active = fields.BooleanField(description="사용 여부. 거짓이면 로그인할 수 없다")
    # 기존 admin_user_permissions.is_admin_approve 를 계정 칸으로 옮겼다.
    # 병원 담당자는 언제나 거짓이다.
    is_account_manager = fields.BooleanField(
        default=False,
        description=(
            "계정 관리 권한. 참이면 계정 만들기·고치기·중지·비밀번호 초기화·잠금 풀기를 할 수 있다"
        ),
    )
    # 기본값을 두지 않는다. 계정을 만드는 코드가 반드시 값을 넣는다. 비밀번호를 바꾸면 거짓이 된다.
    is_password_change_required = fields.BooleanField(
        description="비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다"
    )
    # 자동 갱신하지 않는다. 로그인, 로그인 뒤 요청 때만 넣는다.
    # 계정을 고치기만 해도 바뀌면 미사용 기간을 셀 수 없다.
    last_visit_at = fields.DatetimeField(null=True, description="마지막 접속 시각")
    last_visit_ip_address = fields.CharField(max_length=45, null=True, description="마지막 접속 IP")
    last_visit_user_agent = fields.TextField(null=True, description="마지막 접속 브라우저 정보")
    # 미사용 차단(보안 점검표 AC-05)은 저장하지 않고 요청 때 계산한다. 마지막 접속, 만든 시각,
    # 이 시각 가운데 가장 늦은 것부터 기간(설정 account_inactive_days)을 센다.
    inactivity_released_at = fields.DatetimeField(
        null=True, description="관리자가 미사용 차단을 푼 시각"
    )
    # 토큰 갱신·비밀번호 변경으로는 바뀌지 않는다. 관리자의 열람 사유가 이 로그인 동안만 통한다.
    logged_in_at = fields.DatetimeField(
        null=True, description="이번 로그인을 한 시각. 로그인한 적 없으면 비어 있다"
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


class PasswordHistory(Model, BaseMixin):
    """계정의 이전 비밀번호 해시 (보안 점검표 PW-03).

    최근에 쓴 비밀번호를 다시 쓰지 못하게 할 때 본다.

    현재 비밀번호는 accounts.password_hash 에 있고, 여기에는 바뀌기 전 비밀번호만 넣는다.
    비밀번호를 바꿀 때 오래된 행을 함께 지워 확인에 필요한 개수만 남긴다.
    """

    # 이력이 있는 계정은 지울 수 없다. 계정을 지우는 기능을 만들 때 이력 처리도 함께 정한다.
    account: fields.ForeignKeyRelation[Account] = fields.ForeignKeyField(
        "models.Account",
        related_name="password_histories",
        on_delete=fields.RESTRICT,
        description="계정",
    )
    password_hash = fields.TextField(description="이전 비밀번호 해시")

    class Meta:
        table = "password_histories"
