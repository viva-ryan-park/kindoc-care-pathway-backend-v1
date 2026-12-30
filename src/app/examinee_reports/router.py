from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Path, Response, status

from app.core.config import Settings, get_settings
from app.core.responses import ApiResponse, ok
from app.enums.examinee_reports import ExamineeReportType
from app.examinee_reports.dependencies import get_examinee_report_service
from app.examinee_reports.schemas import (
    ExamineeEvaluationReportResponse,
    ExamineeReportEntranceResponse,
    ExamineeReportResponse,
    ExamineeSession,
    IdentityVerificationRequest,
    IdentityVerificationResponse,
)
from app.examinee_reports.service import ExamineeReportService

# 계정 로그인 없이 부르는 수검자 전용 API. 관리자·병원 담당자의 토큰은 보지 않는다.
# 보고서 종류마다 경로를 나눈다.
router = APIRouter(prefix="/examinee-reports", tags=["수검자 보고서"])

# 본인인증을 마친 상태. 화면 스크립트가 읽을 수 없고(HttpOnly), 인증한 보고서 경로에만 실린다.
EXAMINEE_COOKIE_NAME = "pathway_examinee_token"
_COOKIE_PATH = "/api/v1/examinee-reports"

_ReportKey = Path(alias="reportKey", max_length=36, description="알림톡 링크에 든 보고서 키")


def _set_session_cookie(
    response: Response, report_path: str, session: ExamineeSession, settings: Settings
) -> None:
    """본인인증한 보고서의 경로에만 실리는 쿠키. report_path 는 보고서 종류의 경로다."""
    response.set_cookie(
        EXAMINEE_COOKIE_NAME,
        session.token,
        max_age=session.max_age_seconds,
        path=f"{_COOKIE_PATH}/{report_path}/{session.report_key}",
        secure=settings.refresh_cookie_secure,
        httponly=True,
        samesite="strict",
    )


@router.get(
    "/follow-up/{reportKey}",
    response_model=ApiResponse[ExamineeReportEntranceResponse],
    status_code=status.HTTP_200_OK,
    summary="추적관찰 보고서 본인인증 화면 정보",
)
async def get_examinee_report_entrance(
    report_key: Annotated[str, _ReportKey],
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
) -> ApiResponse[ExamineeReportEntranceResponse]:
    """본인인증하기 전에 부른다. 로그인도 본인인증도 필요 없다.

    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 등록하고 2년이 지남
    """
    return ok(await service.get_entrance(ExamineeReportType.FOLLOW_UP, report_key))


@router.post(
    "/follow-up/{reportKey}/identity-verifications",
    response_model=ApiResponse[IdentityVerificationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="추적관찰 보고서 수검자 본인인증",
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
    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 등록하고 2년이 지남
    - 502 IDENTITY_VERIFICATION_FAILED: 포트원에서 결과를 받지 못했다. 다시 인증한다
    """
    session = await service.verify_identity(
        ExamineeReportType.FOLLOW_UP, report_key, request.verification_id
    )
    _set_session_cookie(response, "follow-up", session, settings)
    return ok(IdentityVerificationResponse(expires_at=session.expires_at))


@router.get(
    "/follow-up/{reportKey}/report",
    response_model=ApiResponse[ExamineeReportResponse],
    status_code=status.HTTP_200_OK,
    summary="수검자 추적관찰 보고서 조회",
)
async def get_examinee_report(
    report_key: Annotated[str, _ReportKey],
    response: Response,
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
    token: Annotated[str | None, Cookie(alias=EXAMINEE_COOKIE_NAME)] = None,
) -> ApiResponse[ExamineeReportResponse]:
    """본인인증을 마친 수검자에게 지금 검진 결과로 만든 보고서를 준다.

    발송 상태는 보지 않는다. 검진 결과를 고치면 다음에 열 때 고친 값이 보인다.
    비어 있는 건강나이는 이때 다시 받는다. 받지 못한 부위는 빠지고 보고서는 열린다.
    열 때마다 수검자 열람 기록(VIEW)을 남긴다. 본인인증 시간은 연장되지 않는다.

    - 401 IDENTITY_VERIFICATION_REQUIRED: 본인인증 안 함, 30분이 지남, 다른 보고서에서 본인인증함
    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 등록하고 2년이 지남
    """
    # 여럿이 쓰는 기기에 건강정보가 남지 않게 브라우저가 저장하지 못하게 한다
    response.headers["Cache-Control"] = "no-store"
    return ok(await service.get_report(report_key, token))


@router.get(
    "/evaluation/{reportKey}",
    response_model=ApiResponse[ExamineeReportEntranceResponse],
    status_code=status.HTTP_200_OK,
    summary="유소견 보고서 본인인증 화면 정보",
)
async def get_examinee_evaluation_report_entrance(
    report_key: Annotated[str, _ReportKey],
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
) -> ApiResponse[ExamineeReportEntranceResponse]:
    """본인인증하기 전에 부른다. 로그인도 본인인증도 필요 없다.

    유소견 알림톡을 아직 보내지 않은 결과인지는 여기서 알려 주지 않는다.

    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크
    """
    return ok(await service.get_entrance(ExamineeReportType.EVALUATION, report_key))


@router.post(
    "/evaluation/{reportKey}/identity-verifications",
    response_model=ApiResponse[IdentityVerificationResponse],
    status_code=status.HTTP_201_CREATED,
    summary="유소견 보고서 수검자 본인인증",
)
async def verify_examinee_identity_for_evaluation_report(
    report_key: Annotated[str, _ReportKey],
    request: IdentityVerificationRequest,
    response: Response,
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> ApiResponse[IdentityVerificationResponse]:
    """포트원에서 인증한 사람의 이름·생년월일·성별이 수검자와 모두 같은지 확인한다.

    같으면 30분 동안 이 보고서만 볼 수 있는 토큰을 Set-Cookie 로 준다. 연장되지 않는다.
    추적관찰 보고서의 본인인증과 서로 바꿔 쓸 수 없다.

    - 403 EXAMINEE_IDENTITY_MISMATCH: 수검자와 다르다. 어떤 값이 다른지는 알려 주지 않는다
    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크
    - 502 IDENTITY_VERIFICATION_FAILED: 포트원에서 결과를 받지 못했다. 다시 인증한다
    """
    session = await service.verify_identity(
        ExamineeReportType.EVALUATION, report_key, request.verification_id
    )
    _set_session_cookie(response, "evaluation", session, settings)
    return ok(IdentityVerificationResponse(expires_at=session.expires_at))


@router.get(
    "/evaluation/{reportKey}/report",
    response_model=ApiResponse[ExamineeEvaluationReportResponse],
    status_code=status.HTTP_200_OK,
    summary="수검자 유소견 보고서 조회",
)
async def get_examinee_evaluation_report(
    report_key: Annotated[str, _ReportKey],
    response: Response,
    service: Annotated[ExamineeReportService, Depends(get_examinee_report_service)],
    token: Annotated[str | None, Cookie(alias=EXAMINEE_COOKIE_NAME)] = None,
) -> ApiResponse[ExamineeEvaluationReportResponse]:
    """본인인증을 마친 수검자에게 유소견 보고서를 준다.

    관리자·병원 담당자가 보는 보고서와 같은 내용이다.
    유소견 알림톡을 메시지허브에 한 번이라도 넣은 결과만 열린다. 발송성공인지는 보지 않는다.
    열 때마다 수검자 열람 기록(VIEW)을 남긴다. 본인인증 시간은 연장되지 않는다.

    - 401 IDENTITY_VERIFICATION_REQUIRED: 본인인증 안 함, 30분이 지남, 다른 보고서에서 본인인증함
    - 404 EXAMINEE_REPORT_NOT_FOUND: 없는 링크, 유소견 알림톡을 보낸 적 없음
    """
    # 여럿이 쓰는 기기에 건강정보가 남지 않게 브라우저가 저장하지 못하게 한다
    response.headers["Cache-Control"] = "no-store"
    return ok(await service.get_evaluation_report(report_key, token))
