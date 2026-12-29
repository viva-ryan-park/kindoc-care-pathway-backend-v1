from datetime import UTC, date, datetime

from fastapi_pagination import Page
from tortoise.expressions import Case, Q, When
from tortoise.queryset import QuerySet

from app.core.pagination import PageQuery, paginate
from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultSummary,
    FollowUpReportSendSchedule,
    Notification,
)
from app.enums.checkup_results import (
    DispatchStateType,
    FollowUpReportDateType,
    FollowUpSendState,
    SendState,
    SummaryKind,
)
from app.follow_up_reports.schemas import FollowUpReportListFilter

# 목록 정렬 순서.
_SEND_STATE_ORDER = tuple(FollowUpSendState)


def send_state_condition(send_state: FollowUpSendState) -> Q:
    """발송 상태 하나에 드는 진행 상태 조건."""
    match send_state:
        case FollowUpSendState.AVAILABLE:
            return Q(send_state__isnull=True)
        case _:
            return Q(send_state=SendState(send_state.value))


class FollowUpReportRepository:
    async def find_dispatches_paged(
        self,
        list_filter: FollowUpReportListFilter,
        send_state: FollowUpSendState | None,
        page_query: PageQuery,
    ) -> Page[CheckupResultDispatch]:
        """추적관찰 목록 한 페이지. 발송 상태 순 → 등록(수정)일시 최근 순 → 번호 순.

        결과·센터·변경자를 함께 가져온다.
        """
        queryset = _filtered_dispatches(list_filter)
        if send_state is not None:
            queryset = queryset.filter(send_state_condition(send_state))
        queryset = (
            queryset.annotate(
                # Tortoise 의 Case 는 글자 값만 받는다. 한 자리 숫자라 글자 순서도 같다.
                state_order=Case(
                    *(
                        When(send_state_condition(state), then=str(order))
                        for order, state in enumerate(_SEND_STATE_ORDER)
                    ),
                    default=str(len(_SEND_STATE_ORDER)),
                )
            )
            .select_related("checkup_result__center", "account")
            .order_by("state_order", "-last_edited_at", "id")
        )
        return await paginate(queryset, page_query)

    async def count_send_states(
        self, list_filter: FollowUpReportListFilter
    ) -> dict[FollowUpSendState, int]:
        """발송 상태별 건수. 없는 상태는 빠진다."""
        counts: dict[FollowUpSendState, int] = {}
        for state in FollowUpSendState:
            count = (
                await _filtered_dispatches(list_filter).filter(send_state_condition(state)).count()
            )
            if count:
                counts[state] = count
        return counts

    async def find_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """검진 결과의 진행 상태. 센터 범위를 볼 수 있게 검진 결과를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result")

    async def find_report_dispatch(self, checkup_result_id: int) -> CheckupResultDispatch | None:
        """보고서 한 건의 진행 상태. 검진 결과와 센터를 함께 읽는다."""
        return await CheckupResultDispatch.get_or_none(
            checkup_result_id=checkup_result_id
        ).select_related("checkup_result__center")

    async def find_details(self, checkup_result_id: int) -> list[CheckupResultDetail]:
        """결과 값을 저장한 순서로. 소분류·대분류·중분류·해석 기준을 함께 가져온다."""
        return (
            await CheckupResultDetail.filter(checkup_result_id=checkup_result_id)
            .select_related(
                "small_checkup__large_checkup",
                "small_checkup__middle_checkup",
                "small_checkup_criteria",
            )
            .order_by("id")
        )

    async def find_latest_hospital_summary(self, dispatch_id: int) -> CheckupResultSummary | None:
        """가장 최근의 병원 원래 소견. 지운 것도 빈 글 한 줄로 쌓여 있다."""
        return (
            await CheckupResultSummary.filter(
                dispatch_id=dispatch_id, status=SummaryKind.HUMAN_PRIMARY
            )
            .order_by("-id")
            .first()
        )

    async def find_state_logs(self, dispatch_id: int) -> list[CheckupResultDispatchStateLog]:
        """발송 상태 이력. 최신순이다. 바꾼 사람을 함께 읽는다.

        유소견 이력은 넣지 않는다.
        """
        return (
            await CheckupResultDispatchStateLog.filter(
                dispatch_id=dispatch_id, state_type=DispatchStateType.SEND
            )
            .select_related("account")
            .order_by("-id")
        )

    async def find_dispatches_for_update(
        self, checkup_result_ids: list[int]
    ) -> list[CheckupResultDispatch]:
        """발송 상태를 바꾸기 전에 진행 상태와 검진 결과를 잠그고 읽는다 (트랜잭션 안)."""
        return (
            await CheckupResultDispatch.select_for_update()
            .filter(checkup_result_id__in=checkup_result_ids)
            .select_related("checkup_result")
        )

    async def find_latest_send_schedules_for_update(
        self, dispatch_ids: list[int]
    ) -> dict[int, FollowUpReportSendSchedule]:
        """진행 상태별 가장 나중 예약 줄. 잠그고 읽는다 (트랜잭션 안).

        발송 작업은 진행 상태를 잠그지 않고 예약 줄을 집는다. 줄을 잠가 그사이 집지 못하게 한다.
        """
        schedules = (
            await FollowUpReportSendSchedule.select_for_update()
            .filter(dispatch_id__in=dispatch_ids)
            .order_by("id")
        )
        return {schedule.dispatch_id: schedule for schedule in schedules}

    async def cancel_send_schedules(self, schedule_ids: list[int]) -> None:
        """예약 줄을 취소로 끝낸다. updated_at 이 곧 취소 시각이다. 잠근 줄만 넘긴다."""
        await FollowUpReportSendSchedule.filter(id__in=schedule_ids).update(
            status=SendState.CANCEL, updated_at=datetime.now(UTC)
        )

    async def reserve_send(self, dispatch_ids: list[int], send_date: date, account_id: int) -> None:
        """발송 예약으로 바꾸고 예약 줄과 상태 이력을 남긴다. 바꾼 계정이 작성자가 된다.

        예약 중인 줄이 있으면 먼저 취소하고 부른다.
        """
        await CheckupResultDispatch.filter(id__in=dispatch_ids).update(
            send_state=SendState.WAIT,
            send_date=send_date,
            last_edited_at=datetime.now(UTC),
            account_id=account_id,
        )
        await FollowUpReportSendSchedule.bulk_create(
            [
                FollowUpReportSendSchedule(
                    dispatch_id=dispatch_id, account_id=account_id, send_date=send_date
                )
                for dispatch_id in dispatch_ids
            ]
        )
        await CheckupResultDispatchStateLog.bulk_create(
            [
                CheckupResultDispatchStateLog(
                    dispatch_id=dispatch_id,
                    account_id=account_id,
                    state_type=DispatchStateType.SEND,
                    state=SendState.WAIT,
                    send_date=send_date,
                )
                for dispatch_id in dispatch_ids
            ]
        )

    async def cancel_send(self, dispatch_id: int, account_id: int) -> None:
        """발송취소로 바꾸고 발송일을 비운 뒤 상태 이력을 남긴다. 바꾼 계정이 작성자가 된다."""
        await CheckupResultDispatch.filter(id=dispatch_id).update(
            send_state=SendState.CANCEL,
            send_date=None,
            last_edited_at=datetime.now(UTC),
            account_id=account_id,
        )
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id,
            account_id=account_id,
            state_type=DispatchStateType.SEND,
            state=SendState.CANCEL,
        )

    async def find_notification(self, msg_type: str) -> Notification | None:
        """알림 메시지 한 행. 여럿이면 마지막에 넣은 행.

        템플릿을 바꿔 새 행을 넣으면 그 행을 쓴다.
        """
        return await Notification.filter(msg_type=msg_type).order_by("-id").first()

    async def find_due_send_schedules(
        self, oldest: date, latest: date
    ) -> list[FollowUpReportSendSchedule]:
        """발송일이 이 기간(양끝 포함)이고 아직 집지 않은 예약 줄. 먼저 만든 줄부터."""
        return await FollowUpReportSendSchedule.filter(
            status=SendState.WAIT,
            claimed_at__isnull=True,
            send_date__gte=oldest,
            send_date__lte=latest,
        ).order_by("id")

    async def claim_send_schedule(self, schedule_id: int, claimed_at: datetime) -> bool:
        """예약 줄을 집는다. 다른 서버가 먼저 집었거나 그사이 취소됐으면 False.

        조건을 UPDATE 에 함께 걸어 여러 서버가 함께 돌아도 하나만 집는다.
        """
        updated = await FollowUpReportSendSchedule.filter(
            id=schedule_id, status=SendState.WAIT, claimed_at__isnull=True
        ).update(claimed_at=claimed_at)
        return updated > 0

    async def get_send_schedule(self, schedule_id: int) -> FollowUpReportSendSchedule:
        """예약 줄 하나. 알림톡 값에 쓰는 진행 상태·검진 결과·센터를 함께 읽는다."""
        return await FollowUpReportSendSchedule.get(id=schedule_id).select_related(
            "dispatch__checkup_result__center"
        )

    async def mark_send_schedule_registered(
        self, schedule_id: int, registered_at: datetime
    ) -> None:
        """메시지허브에 넣은 시각을 남긴다. 상태는 발송예약 그대로다."""
        await FollowUpReportSendSchedule.filter(id=schedule_id).update(
            msghub_registered_at=registered_at
        )

    async def find_unconfirmed_send_schedules(
        self, claimed_before: datetime
    ) -> list[FollowUpReportSendSchedule]:
        """이 시각 전에 집었는데 메시지허브에 들어갔는지 모르는 예약 줄."""
        return (
            await FollowUpReportSendSchedule.filter(
                status=SendState.WAIT,
                claimed_at__lt=claimed_before,
                msghub_registered_at__isnull=True,
            )
            .select_related("dispatch")
            .order_by("id")
        )

    async def finish_send_schedule(self, schedule_id: int, status: SendState) -> bool:
        """예약 중인 줄을 끝낸다. 이미 끝난 줄은 건드리지 않는다 (False)."""
        updated = await FollowUpReportSendSchedule.filter(
            id=schedule_id, status=SendState.WAIT
        ).update(status=status, updated_at=datetime.now(UTC))
        return updated > 0

    async def change_send_state_by_system(self, dispatch_id: int, send_state: SendState) -> None:
        """발송 작업이 발송 상태를 바꾸고 상태 이력을 남긴다. 취소면 발송일을 비운다.

        사람이 한 일이 아니라 작성자와 등록(수정)일시는 그대로 둔다.
        """
        dispatches = CheckupResultDispatch.filter(id=dispatch_id)
        if send_state == SendState.CANCEL:
            await dispatches.update(send_state=send_state, send_date=None)
        else:
            await dispatches.update(send_state=send_state)
        await CheckupResultDispatchStateLog.create(
            dispatch_id=dispatch_id, state_type=DispatchStateType.SEND, state=send_state
        )


def _filtered_dispatches(list_filter: FollowUpReportListFilter) -> QuerySet[CheckupResultDispatch]:
    """목록과 건수가 함께 쓰는 조건. 발송 상태는 넣지 않는다."""
    queryset = CheckupResultDispatch.all()
    match list_filter.date_type:
        case FollowUpReportDateType.CREATED:
            queryset = queryset.filter(
                last_edited_at__gte=list_filter.start_at, last_edited_at__lt=list_filter.end_at
            )
        case FollowUpReportDateType.DONE_AT:
            queryset = queryset.filter(
                checkup_result__checkup_date__gte=list_filter.start_at,
                checkup_result__checkup_date__lt=list_filter.end_at,
            )
        case FollowUpReportDateType.SEND_AT:
            queryset = queryset.filter(
                send_date__gte=list_filter.start_date, send_date__lte=list_filter.end_date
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
