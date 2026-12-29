from tortoise.expressions import Q, RawSQL
from tortoise.functions import Max
from tortoise.queryset import QuerySet

from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationState,
)
from app.enums.checkup_results import EvaluationEventType, EvaluationListDateType
from app.evaluation_lists.schemas import (
    EvaluationListFilter,
    EvaluationListJudgment,
    EvaluationListRow,
)

# 사람이 하는 일로 남는 이벤트
_STAFF_EVENT_TYPES = [
    EvaluationEventType.REVIEWED,
    EvaluationEventType.JUDGMENT_CHANGED,
    EvaluationEventType.SCHEDULED,
    EvaluationEventType.RESCHEDULED,
    EvaluationEventType.CANCELED,
]


class EvaluationListRepository:
    """유소견 현황 목록에 쓰는 값을 읽는다. 쓰지 않는다."""

    async def find_rows(self, list_filter: EvaluationListFilter) -> list[EvaluationListRow]:
        """조건에 맞는 수검자 전부. 순서는 정하지 않는다."""
        rows = await _filtered_dispatches(list_filter).values_list(
            "id",
            "checkup_result_id",
            "evaluation_state",
            "evaluation_edited_at",
            "created_at",
            "checkup_result__checkup_date",
        )
        return [EvaluationListRow(*row) for row in rows]

    async def find_judgments(self, dispatch_ids: list[int]) -> list[EvaluationListJudgment]:
        """판정 대상 검사의 판정과 상태. 판정하지 못한 검사도 준다."""
        if not dispatch_ids:
            return []
        states = {
            (dispatch_id, small_checkup_id): status
            for dispatch_id, small_checkup_id, *status in await CheckupResultEvaluationState.filter(
                dispatch_id__in=dispatch_ids
            ).values_list(
                "dispatch_id", "small_checkup_id", "review_status", "send_status", "send_round"
            )
        }
        evaluations = await CheckupResultEvaluation.filter(
            dispatch_id__in=dispatch_ids, small_checkup__is_evaluation_use=True
        ).values_list("dispatch_id", "small_checkup_id", "level", "small_checkup__evaluation_group")
        return [
            EvaluationListJudgment(
                dispatch_id,
                level,
                category,
                *states.get((dispatch_id, small_checkup_id), (None, None, 0)),
            )
            for dispatch_id, small_checkup_id, level, category in evaluations
        ]

    async def find_result_ids_with_targets(self, checkup_result_ids: list[int]) -> set[int]:
        """유소견 판정 대상 검사가 있는 검진 결과."""
        if not checkup_result_ids:
            return set()
        rows = (
            await CheckupResultDetail.filter(
                checkup_result_id__in=checkup_result_ids, small_checkup__is_evaluation_use=True
            )
            .distinct()
            .values_list("checkup_result_id")
        )
        return {checkup_result_id for (checkup_result_id,) in rows}

    async def find_dispatches(self, dispatch_ids: list[int]) -> dict[int, CheckupResultDispatch]:
        """번호 → 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        dispatches = await CheckupResultDispatch.filter(id__in=dispatch_ids).select_related(
            "checkup_result__center"
        )
        return {dispatch.id: dispatch for dispatch in dispatches}

    async def find_findings(self, dispatch_ids: list[int]) -> list[CheckupResultEvaluation]:
        """판정이 있는 판정 대상 검사. 소분류를 함께 읽는다."""
        return await CheckupResultEvaluation.filter(
            dispatch_id__in=dispatch_ids,
            level__isnull=False,
            small_checkup__is_evaluation_use=True,
        ).select_related("small_checkup")

    async def find_latest_staff_events(
        self, dispatch_ids: list[int]
    ) -> dict[int, CheckupResultEvaluationEvent]:
        """진행 상태 번호 → 사람이 만든 가장 나중 이벤트. 시스템이 만든 것은 보지 않는다."""
        rows = (
            await CheckupResultEvaluationEvent.filter(
                dispatch_id__in=dispatch_ids,
                account_id__isnull=False,
                event_type__in=_STAFF_EVENT_TYPES,
            )
            .annotate(latest_id=Max("id"))
            .group_by("dispatch_id")
            .values_list("latest_id", "dispatch_id")
        )
        events = await CheckupResultEvaluationEvent.filter(
            id__in=[latest_id for latest_id, _ in rows]
        ).select_related("account")
        return {event.dispatch_id: event for event in events}


def _filtered_dispatches(list_filter: EvaluationListFilter) -> QuerySet[CheckupResultDispatch]:
    match list_filter.date_type:
        case EvaluationListDateType.CREATED:
            # 조인한 테이블에도 created_at 이 있어 테이블 이름을 붙인다.
            # 이름은 모델에서 오고 요청 값은 SQL 에 들어가지 않는다.
            table = CheckupResultDispatch._meta.db_table
            queryset = CheckupResultDispatch.annotate(
                edited_at=RawSQL(
                    f"COALESCE(`{table}`.`evaluation_edited_at`, `{table}`.`created_at`)"
                )
            ).filter(edited_at__gte=list_filter.start_at, edited_at__lt=list_filter.end_at)
        case EvaluationListDateType.DONE_AT:
            queryset = CheckupResultDispatch.filter(
                checkup_result__checkup_date__gte=list_filter.start_at,
                checkup_result__checkup_date__lt=list_filter.end_at,
            )
    if list_filter.center_ids is not None:
        queryset = queryset.filter(checkup_result__center_id__in=list_filter.center_ids)
    if list_filter.center_codes:
        queryset = queryset.filter(checkup_result__center__code__in=list_filter.center_codes)
    if list_filter.search:
        queryset = queryset.filter(
            Q(checkup_result__target_name__icontains=list_filter.search)
            | Q(checkup_result__target_birthday__icontains=list_filter.search)
        )
    return queryset
