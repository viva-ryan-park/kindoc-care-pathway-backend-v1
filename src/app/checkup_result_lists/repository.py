from fastapi_pagination import Page
from tortoise.expressions import Case, Q, RawSQL, When
from tortoise.functions import Count
from tortoise.queryset import QuerySet

from app.checkup_result_lists.schemas import CheckupResultListFilter
from app.core.pagination import PageQuery, paginate
from app.db.models import CheckupResultDispatch
from app.enums.checkup_results import CheckupResultDateType, SummaryState

# 목록 정렬 순서 (기존 화면의 상태 순서와 같음)
_SUMMARY_STATE_ORDER = (
    SummaryState.REGISTERED,
    SummaryState.AI_SUMMARY_PROCESSING,
    SummaryState.AI_SUMMARY_SUCCESS,
    SummaryState.SUMMARY_CONFIRM,
    SummaryState.AI_SUMMARY_FAIL,
)


class CheckupResultListRepository:
    async def find_dispatches_paged(
        self,
        list_filter: CheckupResultListFilter,
        summary_state: SummaryState | None,
        page_query: PageQuery,
    ) -> Page[CheckupResultDispatch]:
        """종합소견 목록 한 페이지. 상태 순 → 등록(수정)일시 최근 순 → 번호 순 (기존과 같음).

        각 줄에 edited_at(등록(수정)일시)을 붙이고 결과·센터·작성자를 함께 가져온다.
        """
        queryset = _filtered_dispatches(list_filter)
        if summary_state is not None:
            queryset = queryset.filter(summary_state=summary_state)
        queryset = (
            queryset.annotate(
                # Tortoise 의 Case 는 글자 값만 받는다. 한 자리 숫자라 글자 순서도 같다.
                state_order=Case(
                    *(
                        When(summary_state=state, then=str(order))
                        for order, state in enumerate(_SUMMARY_STATE_ORDER)
                    ),
                    default=str(len(_SUMMARY_STATE_ORDER)),
                )
            )
            .select_related("checkup_result__center", "account")
            .order_by("state_order", "-edited_at", "id")
        )
        return await paginate(queryset, page_query)

    async def count_summary_states(
        self, list_filter: CheckupResultListFilter
    ) -> dict[SummaryState, int]:
        """종합소견 상태별 건수. 없는 상태는 빠진다."""
        rows = (
            await _filtered_dispatches(list_filter)
            .annotate(count=Count("id"))
            .group_by("summary_state")
            .values("summary_state", "count")
        )
        return {SummaryState(row["summary_state"]): row["count"] for row in rows}


def _filtered_dispatches(list_filter: CheckupResultListFilter) -> QuerySet[CheckupResultDispatch]:
    """목록과 건수가 함께 쓰는 조건. 종합소견 상태는 넣지 않는다."""
    # 조인한 테이블에도 created_at 이 있어 테이블 이름을 붙인다.
    # 이름은 모델에서 오고 요청 값은 SQL 에 들어가지 않는다.
    table = CheckupResultDispatch._meta.db_table
    queryset = CheckupResultDispatch.annotate(
        edited_at=RawSQL(f"COALESCE(`{table}`.`summary_edited_at`, `{table}`.`created_at`)")
    )
    if list_filter.date_type == CheckupResultDateType.CREATED:
        queryset = queryset.filter(
            edited_at__gte=list_filter.start_at, edited_at__lt=list_filter.end_at
        )
    else:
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
    if list_filter.checkup_type is not None:
        queryset = queryset.filter(checkup_result__checkup_type=list_filter.checkup_type)
    if list_filter.resv_type is not None:
        queryset = queryset.filter(resv_type=list_filter.resv_type)
    return queryset
