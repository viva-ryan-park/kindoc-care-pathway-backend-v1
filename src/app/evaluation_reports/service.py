from collections import Counter
from datetime import date

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.models import (
    BodyPart,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    LargeCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.access_logs import AccessAction
from app.enums.checkup_results import EvaluationState
from app.evaluation_reports.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    EvaluationReportNotAvailableError,
)
from app.evaluation_reports.repository import EvaluationReportRepository
from app.evaluation_reports.schemas import (
    EvaluationReportBodyPart,
    EvaluationReportCenter,
    EvaluationReportEvaluation,
    EvaluationReportResponse,
    EvaluationReportResult,
    EvaluationReportTarget,
)
from app.lib.timezones import to_kst

# 보고서를 볼 수 있는 유소견 상태. 의료진이 확정한 판정만 보고서에 나온다.
VIEWABLE_EVALUATION_STATES = frozenset(
    {EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT}
)

_MALE = 1
# 해석 기준의 결과 표시 유형 가운데 텍스트. 등록할 때 주의를 계산하지 않는다.
_TEXT_GRAPH_TYPE = 0


class EvaluationReportService:
    """유소견 보고서. 관리자·병원 담당자가 검진 결과 한 건을 미리 본다."""

    def __init__(
        self,
        repository: EvaluationReportRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def get_evaluation_report(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationReportResponse:
        """유소견 보고서 한 벌. 지금 저장된 값으로 만든다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 소견확정 전: EvaluationReportNotAvailableError (409)

        열람 기록에 VIEW 를 남긴다. 관리자는 열람 사유가 없으면 여기서 막힌다.
        """
        dispatch = await self._find_viewable_dispatch(checkup_result_id, account)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        return await self._build_report(dispatch)

    async def _find_viewable_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        if dispatch.evaluation_state not in VIEWABLE_EVALUATION_STATES:
            raise EvaluationReportNotAvailableError(
                details=[{"evaluationState": dispatch.evaluation_state}]
            )
        return dispatch

    async def _build_report(self, dispatch: CheckupResultDispatch) -> EvaluationReportResponse:
        checkup_result = dispatch.checkup_result
        center = checkup_result.center
        checkup_date = to_kst(checkup_result.checkup_date).date()
        birthday = checkup_result.target_birthday
        hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
        evaluations = await self.repository.find_judged_evaluations(dispatch.id)
        graph_types = await self.repository.find_active_basic_graph_types(
            [evaluation.small_checkup_id for evaluation in evaluations]
        )
        details = await self.repository.find_details(checkup_result.id)
        # 소분류가 지워진 줄은 무슨 검사인지 알 수 없어 뺀다
        items = [
            (detail, detail.small_checkup) for detail in details if detail.small_checkup is not None
        ]
        items.sort(key=lambda item: _large_checkup_order(item[1].large_checkup))
        results = [
            _to_result(detail, small_checkup, checkup_result.target_gender)
            for detail, small_checkup in items
        ]
        body_parts = await self.repository.find_body_parts()
        return EvaluationReportResponse(
            id=checkup_result.id,
            target=EvaluationReportTarget(
                name=checkup_result.target_name,
                gender=checkup_result.target_gender,
                age=None if birthday is None else _age_on(birthday, checkup_date),
            ),
            checkup_date=checkup_date,
            center=EvaluationReportCenter(
                name=center.name_kor, address=center.address_full, tel=center.tel or None
            ),
            # 빈 글은 병원 종합소견을 지운 것이다
            hospital_summary=(hospital_summary.summary or None) if hospital_summary else None,
            evaluations=[
                _to_evaluation(evaluation, graph_types.get(evaluation.small_checkup_id))
                for evaluation in sorted(
                    evaluations,
                    key=lambda evaluation: _large_checkup_order(
                        evaluation.small_checkup.large_checkup
                    ),
                )
            ],
            total_count=len(results),
            caution_count=sum(1 for result in results if result.is_caution),
            body_parts=_count_by_body_part(body_parts, results),
            results=results,
        )


def _to_evaluation(
    evaluation: CheckupResultEvaluation, basic_graph_type: int | None
) -> EvaluationReportEvaluation:
    small_checkup = evaluation.small_checkup
    return EvaluationReportEvaluation(
        small_checkup_code=small_checkup.code,
        small_checkup_name=small_checkup.name,
        level=evaluation.level,
        origin_value=evaluation.origin_value,
        unit=small_checkup.unit,
        basic_graph_type=basic_graph_type,
    )


def _to_result(
    detail: CheckupResultDetail, small_checkup: SmallCheckup, gender: int | None
) -> EvaluationReportResult:
    criteria = detail.small_checkup_criteria
    normal_min, normal_max = _normal_range(criteria, gender)
    return EvaluationReportResult(
        small_checkup_code=small_checkup.code,
        small_checkup_name=small_checkup.name,
        body_part_code=None if small_checkup.body_part is None else small_checkup.body_part.code,
        large_checkup_code=small_checkup.large_checkup.code,
        large_checkup_name=small_checkup.large_checkup.name,
        value=detail.value,
        unit=detail.unit,
        normal_min=normal_min,
        normal_max=normal_max,
        reference=small_checkup.reference,
        basic_graph_type=None if criteria is None else criteria.basic_graph_type,
        is_caution=(
            None
            if criteria is None or criteria.basic_graph_type == _TEXT_GRAPH_TYPE
            else detail.is_warning
        ),
    )


def _normal_range(
    criteria: SmallCheckupCriteria | None, gender: int | None
) -> tuple[float | None, float | None]:
    """수검자 성별의 정상 범위 (하한, 상한).

    등록할 때 주의를 계산하는 규칙과 같다. 남성이 아니면 여성 기준을 쓰고, 0 은 기준 없음이다.
    """
    if criteria is None:
        return None, None
    if gender == _MALE:
        return criteria.male_min or None, criteria.male_max or None
    return criteria.female_min or None, criteria.female_max or None


def _count_by_body_part(
    body_parts: list[BodyPart], results: list[EvaluationReportResult]
) -> list[EvaluationReportBodyPart]:
    totals = Counter(result.body_part_code for result in results)
    cautions = Counter(result.body_part_code for result in results if result.is_caution)
    return [
        EvaluationReportBodyPart(
            code=body_part.code,
            name=body_part.name,
            total_count=totals[body_part.code],
            caution_count=cautions[body_part.code],
        )
        for body_part in body_parts
    ]


def _large_checkup_order(large_checkup: LargeCheckup) -> int:
    """대분류 코드(CA 뒤에 숫자)의 숫자. 글자로 비교하면 CA10 이 CA2 보다 앞이 된다."""
    return int(large_checkup.code.removeprefix("CA"))


def _age_on(birthday: date, day: date) -> int:
    """그날의 만 나이."""
    is_before_birthday = (day.month, day.day) < (birthday.month, birthday.day)
    return day.year - birthday.year - int(is_before_birthday)
