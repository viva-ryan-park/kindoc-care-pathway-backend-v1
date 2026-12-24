from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response, status

from app.core.config import Settings, get_settings
from app.core.responses import ApiResponse, ok
from app.examinee_reports.dependencies import get_examinee_report_service
from app.examinee_reports.schemas import (
    ExamineeReportEntranceResponse,
    IdentityVerificationRequest,
    IdentityVerificationResponse,
)
from app.examinee_reports.service import ExamineeReportService

# 계정 로그인 없이 부르는 수검자 전용 API. 관리자·병원 담당자의 토큰은 보지 않는다.
router = APIRouter(prefix="/examinee-reports", tags=["수검자 보고서"])

# 본인인증을 마친 상태. 화면 스크립트가 읽을 수 없고(HttpOnly), 인증한 보고서 경로에만 실린다.
EXAMINEE_COOKIE_NAME = "pathway_examinee_token"
_COOKIE_PATH = "/api/v1/examinee-reports"

_ReportKey = Path(alias="reportKey", max_length=36, description="알림톡 링크에 든 보고서 키")


@router.get(
    "/{reportKey}",
    response_model=ApiResponse[ExamineeReportEntranceResponse],
    status_code=status.HTTP_200_OK,
    summary="본인인증 화면 정보",
)
async def get_examinee_report_entrance(
    report_key: Annotated[str, _ReportKey],
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
) -> ApiResponse[ExamineeReportEntranceResponse]:
    """본인인증하기 전에 부른다. 로그인도 본인인증도 필요 없다.

    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 발송성공한 적 없음, 등록하고 2년이 지남
    """
    return ok(await service.get_entrance(report_key))


@router.post(
    "/{reportKey}/identity-verifications",
    response_model=ApiResponse[IdentityVerificationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="수검자 본인인증",
)
async def verify_examinee_identity(
    report_key: Annotated[str, _ReportKey],
    request: IdentityVerificationRequest,
    response: Response,
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[IdentityVerificationResponse]:
    """포트원에서 인증한 사람의 이름·생년월일·성별·연락처가 수검자와 모두 같은지 확인한다.

    같으면 30분 동안 이 보고서만 볼 수 있는 토큰을 Set-Cookie 로 준다. 연장되지 않는다.

    - 403 EXAMINEE_IDENTITY_MISMATCH: 수검자와 다르다. 어떤 값이 다른지는 알려 주지 않는다
    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 발송성공한 적 없음, 등록하고 2년이 지남
    - 502 IDENTITY_VERIFICATION_FAILED: 포트원에서 결과를 받지 못했다. 다시 인증한다
    """
    session = await service.verify_identity(report_key, request.verification_id)
    response.set_cookie(
        EXAMINEE_COOKIE_NAME,
        session.token,
        max_age=session.max_age_seconds,
        path=f"{_COOKIE_PATH}/{session.report_key}",
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return ok(IdentityVerificationResponse(expires_at=session.expires_at))
