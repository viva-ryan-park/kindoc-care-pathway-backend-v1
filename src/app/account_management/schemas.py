from pydantic import Field

from app.core.schemas import KstDatetime, Schema
from app.enums.accounts import AccountStatus, AccountType


class AccountListQuery(Schema):
    """계정 목록 검색 조건 (쿼리 파라미터). 모두 선택."""

    keyword: str | None = Field(
        default=None,
        min_length=2,
        max_length=50,
        description="이름이나 아이디에 이 단어가 들어간 계정만",
    )
    center_id: int | None = Field(default=None, ge=1, description="이 소속 센터의 계정만")
    status: AccountStatus | None = Field(default=None, description="이 상태의 계정만")


class ManagedAccountResponse(Schema):
    """관리자가 보는 계정. 풀어야 할 잠금·차단이 있는지 함께 보여 준다."""

    id: int = Field(description="계정 번호")
    email: str = Field(description="로그인 아이디 (이메일)")
    name: str = Field(description="이름")
    account_type: AccountType = Field(description="계정 유형")
    center_id: int | None = Field(description="소속 센터 번호 (병원 담당자만)")
    status: AccountStatus = Field(description="계정 상태")
    last_login_at: KstDatetime | None = Field(description="마지막 로그인 시각. 한 번도 없으면 null")
    last_active_at: KstDatetime = Field(
        description="미사용 차단 기간을 세는 기준 시각. 마지막 로그인, 계정을 만든 시각, "
        "차단을 푼 시각 중 가장 늦은 것"
    )
    is_inactive: bool = Field(description="오래 로그인하지 않아 로그인이 막혔는지 (AC-05)")
    is_locked: bool = Field(description="로그인 실패로 지금 잠겼는지 (LG-02)")
    is_totp_registered: bool = Field(description="2차 인증을 등록했는지")
    created_at: KstDatetime = Field(description="만든 시각")
