from fastapi_pagination import Page
from tortoise.expressions import Case, Q, RawSQL, Subquery, When
from tortoise.queryset import QuerySet

from app.core.pagination import PageQuery, paginate
from app.db.models import (
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
)
from app.enums.checkup_results import (
    DispatchStateType,
    EvaluationLevel,
    EvaluationListDateType,
    EvaluationState,
)
from app.evaluations.schemas import EvaluationListFilter

# 목록 정렬 순서. 기존 숫자 상태(1~7) 순서와 같다.
_STATE_ORDER = tuple(EvaluationState)


class EvaluationRepository:
    async def find_dispatches_paged(
        self,
        list_filter: EvaluationListFilter,
        evaluation_state: EvaluationState | None,
        page_query: PageQuery,
    ) -> Page[CheckupResultDispatch]:
        """유소견 현황 목록 한 페이지. 유소견 상태 순 → 등록(수정)일시 최근 순 → 번호 순.

        정렬은 기존과 같다. 각 줄에 edited_at(등록(수정)일시)을 붙이고
        결과·센터·작성자를 함께 가져온다.
        """
        queryset = _filtered_dispatches(list_filter)
        if evaluation_state is not None:
            queryset = queryset.filter(evaluation_state=evaluation_state)
        queryset = (
            queryset.annotate(
                # Tortoise 의 Case 는 글자 값만 받는다. 한 자리 숫자라 글자 순서도 같다.
                state_order=Case(
                    *(
                        When(evaluation_state=state, then=str(order))
                        for order, state in enumerate(_STATE_ORDER)
                    ),
                    default=str(len(_STATE_ORDER)),
                )
            )
            .select_related("checkup_result__center", "account")
            .order_by("state_order", "-edited_at", "id")
        )
        return await paginate(queryset, page_query)

    async def count_evaluation_states(
        self, list_filter: EvaluationListFilter
    ) -> dict[EvaluationState, int]:
        """유소견 상태별 건수. 없는 상태는 빠진다."""
        rows = (
            await _filtered_dispatches(list_filter)
            .group_by("evaluation_state")
            .annotate(count=RawSQL("COUNT(*)"))
            .values_list("evaluation_state", "count")
        )
        return {EvaluationState(state): int(count) for state, count in rows}

    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """검진 결과의 진행 상태. 센터 범위를 볼 수 있게 검진 결과를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result")

    async def find_latest_evaluation_state_log(
        self, dispatch_id: int
    ) -> CheckupResultDispatchStateLog | None:
        """유소견 상태 이력의 가장 나중 줄."""
        return (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
            )
            .order_by("-id")
            .first()
        )

    async def find_evaluation_state_logs(
        self, dispatch_id: int
    ) -> list[CheckupResultDispatchStateLog]:
        """유소견 상태 이력. 최신순이다. 바꾼 사람을 함께 읽는다."""
        return (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.EVALUATION
            )
            .select_related("account")
            .order_by("-id")
        )

    async def find_judged_evaluations(
        self, dispatch_ids: list[int]
    ) -> list[CheckupResultEvaluation]:
        """진행 상태들의 판정 결과 가운데 AI 가 판정한 것. 소분류와 그 분류를 함께 읽는다.

        판정하지 못한 항목(등급 없음)은 AI 응답에 없었던 것처럼 뺀다 (기존과 같음).
        """
        if not dispatch_ids:
            return []
        return (
            await CheckupResultEvaluation.filter(dispatch_id__in=dispatch_ids, level__isnull=False)
            .select_related("small_checkup__middle_checkup", "small_checkup__large_checkup")
            .order_by("id")
        )

    async def find_send_schedules(
        self, dispatch_ids: list[int]
    ) -> list[CheckupResultEvaluationSendSchedule]:
        """진행 상태들의 발송 예약 줄. 먼저 만든 줄부터 (뒤 줄이 검사항목의 지금 상태)."""
        if not dispatch_ids:
            return []
        return await CheckupResultEvaluationSendSchedule.filter(
            dispatch_id__in=dispatch_ids
        ).order_by("id")


def _filtered_dispatches(list_filter: EvaluationListFilter) -> QuerySet[CheckupResultDispatch]:
    """목록과 건수가 함께 쓰는 조건. 유소견 상태는 넣지 않는다."""
    # 조인한 테이블에도 created_at 이 있어 테이블 이름을 붙인다.
    # 이름은 모델에서 오고 요청 값은 SQL 에 들어가지 않는다.
    table = CheckupResultDispatch._meta.db_table
    queryset = CheckupResultDispatch.annotate(
        edited_at=RawSQL(f"COALESCE(`{table}`.`evaluation_edited_at`, `{table}`.`created_at`)")
    )
    match list_filter.date_type:
        case EvaluationListDateType.CREATED:
            queryset = queryset.filter(
                edited_at__gte=list_filter.start_at, edited_at__lt=list_filter.end_at
            )
        case EvaluationListDateType.DONE_AT:
            queryset = queryset.filter(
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
    if list_filter.small_checkup_codes:
        # 판정이 여러 개라 조인하면 줄이 늘어난다. 하위 쿼리로 건다 (기존과 같음).
        queryset = queryset.filter(
            id__in=Subquery(
                CheckupResultEvaluation.filter(
                    small_checkup__code__in=list_filter.small_checkup_codes,
                    level=EvaluationLevel.HIGH,
                ).values("dispatch_id")
            )
        )
    return queryset
