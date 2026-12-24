from dataclasses import dataclass
from datetime import datetime

from pydantic import Field

from app.core.schemas import KstDatetime, RequestSchema, Schema


class ExamineeReportEntranceResponse(Schema):
    """본인인증하기 전에 보이는 정보. 수검자를 알 수 있는 값은 넣지 않는다."""

    center_name: str = Field(description="병원명")


class IdentityVerificationRequest(RequestSchema):
    verification_id: str = Field(
        min_length=1,
        max_length=100,
        description="포트원 인증창이 준 인증 번호 (imp_uid). "
        "로컬 통과를 켠 로컬에서는 local-match 또는 local-mismatch",
    )


class IdentityVerificationResponse(Schema):
    expires_at: KstDatetime = Field(
        description="이 시각까지 보고서를 볼 수 있다 (KST). 지나면 다시 본인인증한다"
    )


@dataclass(frozen=True)
class ExamineeSession:
    """본인인증을 마친 상태. 토큰은 쿠키로만 내보낸다."""

    report_key: str
    token: str
    expires_at: datetime
    max_age_seconds: int
