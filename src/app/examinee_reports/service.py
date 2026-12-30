"""수검자가 알림톡 링크로 여는 추적관찰·유소견 보고서. 계정 없이 휴대폰 본인인증으로 연다."""

from datetime import UTC, datetime, timedelta

from loguru import logger

from app.db.models import CheckupResultDispatch
from app.enums.examinee_reports import ExamineeAccessAction, ExamineeReportType
from app.evaluation_reports.service import EvaluationReportService
from app.examinee_reports.exceptions import (
    ExamineeIdentityMismatchError,
    ExamineeReportNotFoundError,
    IdentityVerificationFailedError,
    IdentityVerificationRequiredError,
)
from app.examinee_reports.repository import ExamineeReportRepository
from app.examinee_reports.schemas import (
    ExamineeEvaluationReportResponse,
    ExamineeReportEntranceResponse,
    ExamineeReportResponse,
    ExamineeSession,
)
from app.follow_up_reports.service import FollowUpReportService
from app.integrations.portone.client import PortoneClient
from app.integrations.portone.exceptions import PortoneRequestError
from app.integrations.portone.schemas import Certification
from app.lib.tokens import (
    InvalidTokenError,
    TokenExpiredError,
    decode_examinee_token,
    encode_examinee_token,
)

# 추적관찰 보고서는 등록하고 이 날수가 지나면 열 수 없다 (2년).
_FOLLOW_UP_VIEWABLE_DAYS = 365 * 2
_GENDERS = {"male": 1, "female": 2}
# 로컬 통과를 켰을 때 포트원 인증 번호 대신 받는 값.
LOCAL_MATCH_ID = "local-match"
LOCAL_MISMATCH_ID = "local-mismatch"


class ExamineeReportService:
    def __init__(
        self,
        repository: ExamineeReportRepository,
        follow_up_report_service: FollowUpReportService,
        evaluation_report_service: EvaluationReportService,
        portone_client: PortoneClient,
        *,
        token_secret: str,
        session_seconds: int,
        is_local_verification_enabled: bool,
    ) -> None:
        self.repository = repository
        self.follow_up_report_service = follow_up_report_service
        self.evaluation_report_service = evaluation_report_service
        self.portone_client = portone_client
        self.token_secret = token_secret
        self.session_seconds = session_seconds
        self.is_local_verification_enabled = is_local_verification_enabled

    async def get_entrance(
        self, report_type: ExamineeReportType, report_key: str
    ) -> ExamineeReportEntranceResponse:
        """본인인증 화면에 보일 정보. 유소견 알림톡을 보냈는지는 본인인증 뒤에 본다.

        - 볼 수 없는 보고서: ExamineeReportNotFoundError (404)
        """
        dispatch = await self._get_viewable_dispatch(report_type, report_key)
        return ExamineeReportEntranceResponse(center_name=dispatch.checkup_result.center.name_kor)

    async def verify_identity(
        self, report_type: ExamineeReportType, report_key: str, verification_id: str
    ) -> ExamineeSession:
        """본인인증한 사람이 수검자인지 확인하고 이 보고서에만 쓰는 세션을 만든다.

        - 볼 수 없는 보고서: ExamineeReportNotFoundError (404)
        - 본인인증 결과를 받지 못함: IdentityVerificationFailedError (502)
        - 수검자와 다름: ExamineeIdentityMismatchError (403). 불일치 기록을 남긴다
        """
        dispatch = await self._get_viewable_dispatch(report_type, report_key)
        checkup_result = dispatch.checkup_result
        if not await self._is_examinee(report_type, dispatch, verification_id):
            await self.repository.create_access_log(
                checkup_result.id, ExamineeAccessAction.IDENTITY_MISMATCH
            )
            logger.warning("examinee_identity_mismatched", checkup_result_id=checkup_result.id)
            raise ExamineeIdentityMismatchError()
        # 토큰의 만료 시각은 초 단위다
        expires_at = datetime.now(UTC).replace(microsecond=0) + timedelta(
            seconds=self.session_seconds
        )
        token = encode_examinee_token(
            report_type=report_type,
            report_key=checkup_result.result_key,
            expires_at=expires_at,
            secret=self.token_secret,
        )
        logger.info("examinee_identity_verified", checkup_result_id=checkup_result.id)
        return ExamineeSession(
            report_key=checkup_result.result_key,
            token=token,
            expires_at=expires_at,
            max_age_seconds=self.session_seconds,
        )

    async def get_report(self, report_key: str, token: str | None) -> ExamineeReportResponse:
        """본인인증한 수검자가 보는 추적관찰 보고서. 지금 저장된 검진 결과로 만든다.

        열 때마다 수검자 열람 기록(VIEW)을 남긴다. 기록하지 못하면 보여 주지 않는다.

        - 본인인증 안 함, 시간 지남, 다른 보고서의 본인인증: IdentityVerificationRequiredError (401)
        - 볼 수 없는 보고서: ExamineeReportNotFoundError (404)
        """
        report_type = ExamineeReportType.FOLLOW_UP
        expires_at = self._check_token(report_type, report_key, token)
        dispatch = await self._get_viewable_dispatch(report_type, report_key)
        follow_up_report = await self.follow_up_report_service.build_examinee_report(
            dispatch.checkup_result_id
        )
        report = ExamineeReportResponse.model_validate(
            {**follow_up_report.model_dump(by_alias=False), "expires_at": expires_at}
        )
        await self.repository.create_access_log(
            dispatch.checkup_result_id, ExamineeAccessAction.VIEW
        )
        return report

    async def get_evaluation_report(
        self, report_key: str, token: str | None
    ) -> ExamineeEvaluationReportResponse:
        """본인인증한 수검자가 보는 유소견 보고서. 지금 저장된 값으로 만든다.

        유소견 알림톡을 메시지허브에 한 번이라도 넣은 뒤부터 열린다. 발송성공은 결과를 읽은 뒤에
        바뀌어, 그것을 기다리면 알림톡을 막 받은 수검자가 열지 못한다.

        열 때마다 수검자 열람 기록(VIEW)을 남긴다. 기록하지 못하면 보여 주지 않는다.

        - 본인인증 안 함, 시간 지남, 다른 보고서의 본인인증: IdentityVerificationRequiredError (401)
        - 볼 수 없는 보고서, 유소견 알림톡을 보낸 적 없음: ExamineeReportNotFoundError (404)
        """
        report_type = ExamineeReportType.EVALUATION
        expires_at = self._check_token(report_type, report_key, token)
        dispatch = await self._get_viewable_dispatch(report_type, report_key)
        if not await self.repository.exists_sent_evaluation_alimtalk(dispatch.id):
            raise ExamineeReportNotFoundError()
        evaluation_report = await self.evaluation_report_service.build_examinee_report(
            dispatch.checkup_result_id
        )
        report = ExamineeEvaluationReportResponse.model_validate(
            {**evaluation_report.model_dump(by_alias=False), "expires_at": expires_at}
        )
        await self.repository.create_access_log(
            dispatch.checkup_result_id, ExamineeAccessAction.VIEW
        )
        return report

    def _check_token(
        self, report_type: ExamineeReportType, report_key: str, token: str | None
    ) -> datetime:
        """이 보고서에서 본인인증한 토큰인지 확인하고 만료 시각을 돌려준다."""
        if token is None:
            raise IdentityVerificationRequiredError()
        try:
            claims = decode_examinee_token(token, self.token_secret)
        except (TokenExpiredError, InvalidTokenError) as error:
            raise IdentityVerificationRequiredError() from error
        if (claims.report_type, claims.report_key) != (report_type, report_key):
            raise IdentityVerificationRequiredError()
        return claims.expires_at

    async def _get_viewable_dispatch(
        self, report_type: ExamineeReportType, report_key: str
    ) -> CheckupResultDispatch:
        """링크의 키가 있는 결과. 추적관찰 보고서는 등록한 지 2년 이내여야 한다."""
        dispatch = await self.repository.get_dispatch(report_key)
        if dispatch is None:
            raise ExamineeReportNotFoundError()
        if (
            report_type == ExamineeReportType.FOLLOW_UP
            and (datetime.now(UTC) - dispatch.checkup_result.created_at).days
            > _FOLLOW_UP_VIEWABLE_DAYS
        ):
            raise ExamineeReportNotFoundError()
        return dispatch

    async def _is_examinee(
        self,
        report_type: ExamineeReportType,
        dispatch: CheckupResultDispatch,
        verification_id: str,
    ) -> bool:
        # 로컬에 포트원 키가 있으면 로컬 통과를 켰어도 실제로 인증한다
        if self.is_local_verification_enabled and not self.portone_client.enabled:
            if verification_id not in (LOCAL_MATCH_ID, LOCAL_MISMATCH_ID):
                raise IdentityVerificationFailedError()
            return verification_id == LOCAL_MATCH_ID
        try:
            certification = await self.portone_client.get_certification(verification_id)
        except PortoneRequestError as error:
            raise IdentityVerificationFailedError() from error
        if not _is_same_person(dispatch, certification):
            return False
        # 유소견 보고서는 연락처를 보지 않는다. 접수한 뒤 번호를 바꿨거나 가족 번호로 접수한
        # 수검자 본인도 막히기 때문이다
        return report_type == ExamineeReportType.EVALUATION or (
            _digits(dispatch.target_phone) == _digits(certification.phone)
        )


def _is_same_person(dispatch: CheckupResultDispatch, certification: Certification) -> bool:
    """이름·생년월일·성별이 모두 같은지. 이름은 영문 대소문자를 가리지 않는다."""
    checkup_result = dispatch.checkup_result
    return (
        checkup_result.target_name.casefold() == certification.name.casefold()
        and checkup_result.target_birthday == certification.birthday
        and checkup_result.target_gender == _GENDERS[certification.gender]
    )


def _digits(phone: str) -> str:
    return "".join(character for character in phone if character.isdigit())
