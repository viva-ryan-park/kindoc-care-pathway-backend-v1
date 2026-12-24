from fastapi_pagination import Page
from tortoise.expressions import Q
from tortoise.queryset import QuerySet

from app.checkup_result_lists.schemas import CheckupResultListFilter
from app.core.pagination import PageQuery, paginate
from app.db.models import CheckupResultDispatch
from app.enums.checkup_results import CheckupResultDateType


class CheckupResultListRepository:
    async def find_dispatches_paged(
        self,
        list_filter: CheckupResultListFilter,
        page_query: PageQuery,
    ) -> Page[CheckupResultDispatch]:
        """검진 결과 목록 한 페이지. 등록(수정)일시 최근 순 → 번호 순.

        결과·센터·작성자를 함께 가져온다.
        """
        queryset = (
            _filtered_dispatches(list_filter)
            .select_related("checkup_result__center", "account")
            .order_by("-last_edited_at", "id")
        )
        return await paginate(queryset, page_query)


def _filtered_dispatches(list_filter: CheckupResultListFilter) -> QuerySet[CheckupResultDispatch]:
    queryset = CheckupResultDispatch.all()
    if list_filter.date_type == CheckupResultDateType.CREATED:
        queryset = queryset.filter(
            last_edited_at__gte=list_filter.start_at, last_edited_at__lt=list_filter.end_at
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
    return queryset
