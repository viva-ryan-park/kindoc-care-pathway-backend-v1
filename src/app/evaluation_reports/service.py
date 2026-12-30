from collections import Counter
from datetime import date

from loguru import logger
from tortoise.transactions import in_transaction

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    BodyPart,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    LargeCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.access_logs import AccessAction
from app.enums.checkup_results import EvaluationLevel
from app.evaluation_followups.service import (
    EvaluationFollowupService,
    EvaluationStandards,
    select_guide,
)
from app.evaluation_reports.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
)
from app.evaluation_reports.repository import EvaluationReportRepository
from app.evaluation_reports.schemas import (
    EvaluationReportBodyPart,
    EvaluationReportCenter,
    EvaluationReportEvaluation,
    EvaluationReportGuide,
    EvaluationReportResponse,
    EvaluationReportResult,
    EvaluationReportTarget,
)
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.service import is_confirmable
from app.lib.normal_ranges import get_normal_range
from app.lib.timezones import to_kst

# 유소견 카드를 보이는 순서
_LEVEL_ORDER = {EvaluationLevel.HIGH: 0, EvaluationLevel.MEDIUM: 1, EvaluationLevel.LOW: 2}

# 해석 기준의 결과 표시 유형 가운데 텍스트. 등록할 때 주의를 계산하지 않는다.
_TEXT_GRAPH_TYPE = 0


class EvaluationReportService:
    """유소견 보고서. 관리자·병원 담당자의 미리보기와 수검자용이 같은 내용이다."""

    def __init__(
        self,
        repository: EvaluationReportRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        evaluation_state_service: EvaluationStateService,
        followup_service: EvaluationFollowupService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.evaluation_state_service = evaluation_state_service
        self.followup_service = followup_service

    async def get_evaluation_report(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationReportResponse:
        """유소견 보고서 한 벌. 지금 저장된 값으로 만든다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 관리자가 열람 사유를 적지 않음: AccessReasonRequiredError (403)

        볼 때마다 열람 기록에 VIEW 를 남긴다.
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        # 읽는 도중에 다시 분류하거나 안내를 고쳐도 판정·안내·주기가 같은 시점의 값이 되게 한다
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_dispatch(checkup_result_id, accessible_center_ids)
            report = await self._build_report(dispatch)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        return report

    async def build_examinee_report(self, checkup_result_id: int) -> EvaluationReportResponse:
        """본인인증한 수검자에게 보일 보고서 한 벌. 지금 저장된 값으로 만든다.

        계정 권한을 보지 않고 열람 기록도 남기지 않는다. 부르는 쪽이 본인인증을 확인하고
        수검자 열람 기록을 남긴다.

        - 없는 결과: CheckupResultNotFoundError (404)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch(checkup_result_id)
            if dispatch is None:
                raise CheckupResultNotFoundError()
            return await self._build_report(dispatch)

    async def _find_dispatch(
        self, checkup_result_id: int, accessible_center_ids: list[int] | None
    ) -> CheckupResultDispatch:
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch

    async def _build_report(self, dispatch: CheckupResultDispatch) -> EvaluationReportResponse:
        checkup_result = dispatch.checkup_result
        center = checkup_result.center
        checkup_date = to_kst(checkup_result.checkup_date).date()
        birthday = checkup_result.target_birthday
        hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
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
            evaluations=await self._build_evaluations(dispatch),
            total_count=len(results),
            caution_count=sum(1 for result in results if result.is_caution),
            body_parts=_count_by_body_part(body_parts, results),
            results=results,
        )

    async def _build_evaluations(
        self, dispatch: CheckupResultDispatch
    ) -> list[EvaluationReportEvaluation]:
        """의료진이 검토 완료한 판정만. AI 판정은 그대로 쓰지 않는다."""
        # 분류중이면 앞 분류의 검토 완료가 남아 있어, 검토하지 않은 새 판정이 나갈 수 있다
        if not await is_confirmable(self.evaluation_state_service, dispatch):
            return []
        confirmed_ids = await self.evaluation_state_service.find_confirmed_small_checkup_ids(
            dispatch.id
        )
        rows = [
            row
            for row in await self.repository.find_judged_evaluations(dispatch.id)
            if row.small_checkup_id in confirmed_ids
        ]
        if not rows:
            return []
        ids = [row.small_checkup_id for row in rows]
        standards = await self.followup_service.find_standards(
            dispatch.checkup_result.center_id, ids
        )
        guides = await self.followup_service.find_guides(dispatch.id)
        followups = await self.followup_service.find_followups(dispatch.id)
        graph_types = await self.repository.find_active_basic_graph_types(ids)
        evaluations = [
            _to_evaluation(
                row,
                row.level,
                standards,
                guide=guides.get(row.small_checkup_id),
                followup=followups.get(row.small_checkup_id),
                basic_graph_type=graph_types.get(row.small_checkup_id),
            )
            for row in rows
            if row.level is not None
        ]
        missing = [
            evaluation.small_checkup_code
            for evaluation in evaluations
            if evaluation.guide is None or evaluation.cycle_months is None
        ]
        if missing:
            logger.error("evaluation_standard_missing", small_checkup_codes=missing)
        return sorted(evaluations, key=_evaluation_order)


def _evaluation_order(evaluation: EvaluationReportEvaluation) -> tuple[int, bool, int]:
    """질환의심, 경계, 정상 순이고 그 안은 주기가 짧은 순. 주기를 모르면 같은 등급의 맨 뒤다."""
    cycle_months = evaluation.cycle_months
    return _LEVEL_ORDER[evaluation.level], cycle_months is None, cycle_months or 0


def _to_evaluation(
    evaluation: CheckupResultEvaluation,
    level: EvaluationLevel,
    standards: EvaluationStandards,
    *,
    guide: CheckupResultEvaluationGuide | None,
    followup: CheckupResultEvaluationFollowup | None,
    basic_graph_type: int | None,
) -> EvaluationReportEvaluation:
    """저장한 안내와 추적 설정이 없으면 유소견 상세처럼 지금 기준값을 보인다."""
    small_checkup = evaluation.small_checkup
    cycle = followup or standards.cycles.get((small_checkup.id, level))
    return EvaluationReportEvaluation(
        small_checkup_code=small_checkup.code,
        small_checkup_name=small_checkup.name,
        level=level,
        cycle_months=None if cycle is None else cycle.cycle_months,
        guide=_to_guide(small_checkup.id, level, standards, guide),
        origin_value=evaluation.origin_value,
        unit=small_checkup.unit,
        basic_graph_type=basic_graph_type,
    )


def _to_guide(
    small_checkup_id: int,
    level: EvaluationLevel,
    standards: EvaluationStandards,
    guide: CheckupResultEvaluationGuide | None,
) -> EvaluationReportGuide | None:
    if guide is not None:
        return EvaluationReportGuide(
            required_text=guide.required_text, additional_text=guide.additional_text
        )
    default = select_guide(
        small_checkup_id, level, standards.default_texts, standards.center_default_texts
    )
    if default is None:
        return None
    return EvaluationReportGuide(required_text=default.text, additional_text=None)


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
    """수검자 성별의 정상 범위 (하한, 상한). 해석 기준이 없으면 비운다."""
    if criteria is None:
        return None, None
    return get_normal_range(
        gender,
        (criteria.male_min, criteria.male_max),
        (criteria.female_min, criteria.female_max),
    )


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
