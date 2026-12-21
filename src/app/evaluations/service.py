from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import PageData
from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EvaluationLevel, EvaluationSendStatus, EvaluationState
from app.evaluations.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    EvaluationDetailItem,
    EvaluationDetailResponse,
    EvaluationItemSendInfo,
    EvaluationListEvaluation,
    EvaluationListFilter,
    EvaluationListItem,
    EvaluationListQuery,
    EvaluationListResponse,
    EvaluationSendCount,
    EvaluationSendInfo,
    EvaluationStateLogChanger,
    EvaluationStateLogItem,
)
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때 (기존과 같음)
_DEFAULT_LIST_DAYS = 90


class EvaluationService:
    """유소견 현황."""

    def __init__(
        self,
        repository: EvaluationRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service

    async def list_evaluations(
        self, query: EvaluationListQuery, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationListResponse:
        """유소견 현황 목록. 범위·기간·열람 기록은 종합소견·추적관찰 목록과 같다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 조회할 때마다 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        list_filter = EvaluationListFilter(
            date_type=query.date_type,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            center_codes=query.center_codes,
            small_checkup_codes=query.small_checkup_codes,
            center_ids=await self.center_service.find_accessible_center_ids(account),
        )
        page = await self.repository.find_dispatches_paged(
            list_filter, query.evaluation_state, query
        )
        counts = await self.repository.count_evaluation_states(list_filter)
        dispatch_ids = [dispatch.id for dispatch in page.items]
        evaluations = await self.repository.find_judged_evaluations(dispatch_ids)
        schedules = await self.repository.find_send_schedules(dispatch_ids)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.SEARCH,
                account=account,
                detail=query.model_copy(
                    update={"start_date": start_date, "end_date": end_date}
                ).model_dump(mode="json", by_alias=True),
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        evaluations_by_dispatch: dict[int, list[EvaluationListEvaluation]] = {}
        for evaluation in evaluations:
            evaluations_by_dispatch.setdefault(evaluation.dispatch_id, []).append(
                _to_list_evaluation(evaluation)
            )
        schedules_by_dispatch: dict[int, list[CheckupResultEvaluationSendSchedule]] = {}
        for schedule in schedules:
            schedules_by_dispatch.setdefault(schedule.dispatch_id, []).append(schedule)
        return EvaluationListResponse(
            items=[
                _to_list_item(
                    dispatch,
                    evaluations_by_dispatch.get(dispatch.id, []),
                    schedules_by_dispatch.get(dispatch.id, []),
                )
                for dispatch in page.items
            ],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
            evaluation_state_counts={state: counts.get(state, 0) for state in EvaluationState},
        )

    async def get_evaluations(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationDetailResponse:
        """유소견 상세의 판정과 유소견 상태. 볼 때마다 열람 기록에 VIEW 를 남긴다.

        판정은 AI 가 판정한 항목만 넣는다. 항목마다 그 소분류의 가장 나중 예약 줄을 발송 정보로
        붙인다 (기존과 같음). 판정이 없으면 빈 목록이다.

        - 없음: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터: CheckupResultAccessDeniedError (403)
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        evaluations = await self.repository.find_judged_evaluations([dispatch.id])
        latest = latest_send_schedules(await self.repository.find_send_schedules([dispatch.id]))
        last_log = await self.repository.find_latest_evaluation_state_log(dispatch.id)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        return EvaluationDetailResponse(
            items=[
                EvaluationDetailItem(
                    **_to_list_evaluation(evaluation).model_dump(),
                    id=evaluation.id,
                    send_info=_to_item_send_info(latest.get(evaluation.small_checkup_id)),
                )
                for evaluation in evaluations
            ],
            evaluation_state=dispatch.evaluation_state,
            state_last_edited_at=None if last_log is None else last_log.created_at,
        )

    async def list_state_logs(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> list[EvaluationStateLogItem]:
        """유소견 상태 이력. 최신순이고 이력이 없으면 빈 목록이다.

        병원 담당자가 보면 다룰 수 있는 센터의 병원 담당자가 아닌 변경자는 가린다
        (2026-12-21 결정, 추적관찰 상태 이력과 같음. 기존은 같은 센터만).
        수검자 개인정보가 없어 열람 기록은 남기지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch, accessible_center_ids = await self._check_access(checkup_result_id, account)
        logs = await self.repository.find_evaluation_state_logs(dispatch.id)
        return [_to_state_log_item(log, accessible_center_ids) for log in logs]

    async def _find_accessible_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        """없으면 404, 다룰 수 없는 센터면 403."""
        dispatch, _ = await self._check_access(checkup_result_id, account)
        return dispatch

    async def _check_access(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> tuple[CheckupResultDispatch, list[int] | None]:
        """없으면 404, 다룰 수 없는 센터면 403. 다룰 수 있는 센터 번호(관리자는 None)도 준다."""
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch, accessible_center_ids


def latest_send_schedules(
    schedules: Iterable[CheckupResultEvaluationSendSchedule],
) -> dict[int, CheckupResultEvaluationSendSchedule]:
    """검사항목(소분류)별 가장 나중 예약 줄. 그 줄이 항목의 지금 발송 상태다 (기존과 같음).

    먼저 만든 줄부터 받아야 한다. 뒤 줄이 앞 줄을 덮는다.
    """
    return {schedule.small_checkup_id: schedule for schedule in schedules}


def summarize_send_schedules(
    schedules: Iterable[CheckupResultEvaluationSendSchedule], evaluation_count: int
) -> EvaluationSendInfo:
    """한 결과의 발송 현황 (기존과 같음).

    발송예정일은 예약 중인 줄만 본다. 취소·발송된 줄의 날짜는 앞으로 나갈 날이 아니다.
    미지정은 줄이 없는 항목이라 판정 항목 수에서 뺀다.
    """
    latest = latest_send_schedules(schedules)
    counter = Counter(schedule.status for schedule in latest.values())
    reserved_dates = [
        schedule.send_date
        for schedule in latest.values()
        if schedule.status == EvaluationSendStatus.RESERVED
    ]
    return EvaluationSendInfo(
        send_date=min(reserved_dates) if reserved_dates else None,
        send_count=EvaluationSendCount(
            reserved=counter[EvaluationSendStatus.RESERVED],
            success=counter[EvaluationSendStatus.SUCCESS],
            fail=counter[EvaluationSendStatus.FAIL],
            cancel=counter[EvaluationSendStatus.CANCEL],
            unset=max(evaluation_count - len(latest), 0),
        ),
    )


def _to_list_item(
    dispatch: CheckupResultDispatch,
    evaluations: list[EvaluationListEvaluation],
    schedules: list[CheckupResultEvaluationSendSchedule],
) -> EvaluationListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return EvaluationListItem(
        id=checkup_result.id,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        center_code=center.code,
        center_name=center.name_kor,
        target_name=checkup_result.target_name,
        target_birthday=checkup_result.target_birthday,
        target_gender=checkup_result.target_gender,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        is_third_party=dispatch.is_third_party,
        evaluation_state=dispatch.evaluation_state,
        # 저장소가 거르고 정렬한 값과 같다 (유소견 수정 시각, 없으면 처음 만든 시각)
        edited_at=dispatch.evaluation_edited_at or dispatch.created_at,
        account_name=None if dispatch.account is None else dispatch.account.name,
        evaluations=evaluations,
        send_info=summarize_send_schedules(schedules, evaluation_count=len(evaluations)),
    )


def _to_list_evaluation(evaluation: CheckupResultEvaluation) -> EvaluationListEvaluation:
    small_checkup = evaluation.small_checkup
    return EvaluationListEvaluation(
        small_checkup_code=small_checkup.code,
        small_checkup_name=small_checkup.name,
        middle_checkup_code=small_checkup.middle_checkup.code,
        middle_checkup_name=small_checkup.middle_checkup.name,
        large_checkup_code=small_checkup.large_checkup.code,
        large_checkup_name=small_checkup.large_checkup.name,
        # 저장소가 등급 있는 판정만 읽는다
        level=EvaluationLevel(evaluation.level),
        origin_value=evaluation.origin_value,
        ai_ref_value=evaluation.ai_ref_value,
        ai_ref_unit=evaluation.ai_ref_unit,
    )


def _to_item_send_info(
    schedule: CheckupResultEvaluationSendSchedule | None,
) -> EvaluationItemSendInfo | None:
    """가장 나중 예약 줄을 발송 정보로. 줄이 없으면 미지정(null)이다 (기존과 같음)."""
    if schedule is None:
        return None
    return EvaluationItemSendInfo(
        state=schedule.status,
        send_date=schedule.send_date,
        state_changed_at=schedule.updated_at,
    )


def _to_state_log_item(
    log: CheckupResultDispatchStateLog, accessible_center_ids: list[int] | None
) -> EvaluationStateLogItem:
    changer = _visible_changer(log.account, accessible_center_ids)
    return EvaluationStateLogItem(
        id=log.id,
        evaluation_state=EvaluationState(log.state),
        changed_at=log.created_at,
        changer=EvaluationStateLogChanger(id=changer.id, name=changer.name) if changer else None,
    )


def _visible_changer(
    account: Account | None, accessible_center_ids: list[int] | None
) -> Account | None:
    """관리자가 보면 모두, 병원 담당자가 보면 다룰 수 있는 센터의 병원 담당자만 보인다."""
    if account is None or accessible_center_ids is None:
        return account
    if account.account_role == AccountRole.USER and account.center_id in accessible_center_ids:
        return account
    return None
