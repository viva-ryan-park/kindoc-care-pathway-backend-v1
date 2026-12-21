import csv
import io
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from loguru import logger
from tortoise.transactions import in_transaction

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.responses import PageData
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationSendAction,
    EvaluationSendStatus,
    EvaluationState,
    ReservationType,
)
from app.evaluations.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    EvaluationItemNotFoundError,
    EvaluationNotConfirmableError,
    EvaluationNotFoundError,
    EvaluationNotSchedulableError,
    EvaluationSendDateError,
    EvaluationSendNotReservedError,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    EvaluationConfirmRequest,
    EvaluationCsv,
    EvaluationDetailItem,
    EvaluationDetailResponse,
    EvaluationFilterQuery,
    EvaluationItemSendInfo,
    EvaluationListEvaluation,
    EvaluationListFilter,
    EvaluationListItem,
    EvaluationListQuery,
    EvaluationListResponse,
    EvaluationSendCount,
    EvaluationSendInfo,
    EvaluationSendScheduleLogItem,
    EvaluationSendScheduleRequest,
    EvaluationSendScheduleResponse,
    EvaluationStateLogChanger,
    EvaluationStateLogItem,
)
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때 (기존과 같음)
_DEFAULT_LIST_DAYS = 90

# 검토 확정할 수 있는 상태. 확정한 뒤 다시 확정해도 된다 (기존과 같음).
CONFIRMABLE_EVALUATION_STATES = frozenset(
    {
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    }
)

# 발송일을 정할 수 있는 상태. 검토 확정 뒤에만 발송 대상이다 (기존과 같음).
SCHEDULABLE_EVALUATION_STATES = frozenset(
    {EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT}
)

# 상태를 고르지 않고 내려받을 때 넣는 상태 (2026-12-21 결정)
DOWNLOAD_EVALUATION_STATES = (
    EvaluationState.AI_SUCCESS,
    EvaluationState.AI_CONFIRM,
    EvaluationState.SENDING,
    EvaluationState.ALL_SENT,
)
# 판정 그룹이 없는 소분류를 모으는 칸
_OTHER_GROUP = "기타"
# 판정을 한 번에 읽을 진행 상태 수
_DOWNLOAD_CHUNK_SIZE = 1000
# CSV 기본 칸 (기존과 같은 이름·순서)
CSV_BASE_COLUMNS = (
    "예약방식",
    "검진타입",
    "병원명",
    "이름",
    "생년월일",
    "성별",
    "연락처",
    "검진완료일",
    "정보제공동의",
    "상태",
)
# 기존 CSV 값과 같은 이름. 예약방식은 화면 용어(현장 → 병원)다.
_RESERVATION_TYPE_LABELS = {
    ReservationType.ADOC: "착한의사",
    ReservationType.WALK_IN: "병원",
    ReservationType.PLATFORM: "기업",
}
_CHECKUP_TYPE_LABELS = {
    CheckupType.TOTAL: "종합",
    CheckupType.NATIONAL: "국가",
    CheckupType.RECRUIT: "채용",
    CheckupType.SPECIAL: "특수",
    CheckupType.ADDITIONAL: "추가",
    CheckupType.OPHTHALMOLOGY: "안과",
}
_GENDER_LABELS = {1: "남성", 2: "여성"}
_LEVEL_LABELS = {
    EvaluationLevel.LOW: "정상",
    EvaluationLevel.MEDIUM: "경계",
    EvaluationLevel.HIGH: "질환의심",
}
# 화면의 유소견 상태 이름 (2026-12-21 결정, 기존 CSV 는 1~5만 있고 이름이 달랐다)
_STATE_LABELS = {
    EvaluationState.REGISTERED: "등록완료",
    EvaluationState.AI_PROCESSING: "소견분류중",
    EvaluationState.AI_SUCCESS: "소견분류",
    EvaluationState.AI_FAILURE: "분류실패",
    EvaluationState.AI_CONFIRM: "소견확정",
    EvaluationState.SENDING: "발송관리중",
    EvaluationState.ALL_SENT: "발송완료",
}


class EvaluationService:
    """유소견 현황."""

    def __init__(
        self,
        repository: EvaluationRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        *,
        allows_same_day_send: bool = False,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        # 운영은 내일부터 발송일을 고른다. 다른 환경은 오늘도 고른다 (기존과 같음)
        self.allows_same_day_send = allows_same_day_send

    async def list_evaluations(
        self, query: EvaluationListQuery, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationListResponse:
        """유소견 현황 목록. 범위·기간·열람 기록은 종합소견·추적관찰 목록과 같다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 조회할 때마다 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        """
        list_filter, start_date, end_date = await self._build_filter(query, account)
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

    async def download_evaluations(
        self, query: EvaluationFilterQuery, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationCsv:
        """유소견 현황을 CSV 로 만든다. 조건·순서·범위는 목록과 같다.

        유소견 상태를 고르지 않으면 분류 성공·검토 확정·발송 중·모두 발송을 넣고,
        고르면 그 상태만 넣는다 (2026-12-21 결정, 기존은 분류 성공만).
        칸은 기존과 같다: 기본 칸, 판정 그룹마다 한 칸, 기타. 결과가 없으면 칸 제목만 있다.
        상태 이름은 화면과 같다 (2026-12-21 결정). 내려받을 때마다 열람 기록에 DOWNLOAD 를 남긴다.
        """
        list_filter, start_date, end_date = await self._build_filter(query, account)
        states = (
            [query.evaluation_state] if query.evaluation_state else list(DOWNLOAD_EVALUATION_STATES)
        )
        dispatches = await self.repository.find_dispatches_for_download(list_filter, states)
        groups = await self.repository.find_evaluation_groups()
        evaluations: list[CheckupResultEvaluation] = []
        for start in range(0, len(dispatches), _DOWNLOAD_CHUNK_SIZE):
            chunk = dispatches[start : start + _DOWNLOAD_CHUNK_SIZE]
            evaluations += await self.repository.find_judged_evaluations([d.id for d in chunk])
        evaluations_by_dispatch: dict[int, list[CheckupResultEvaluation]] = {}
        for evaluation in evaluations:
            evaluations_by_dispatch.setdefault(evaluation.dispatch_id, []).append(evaluation)
        content = write_evaluation_csv(
            [
                _to_csv_row(dispatch, evaluations_by_dispatch.get(dispatch.id, []), groups)
                for dispatch in dispatches
            ],
            [*CSV_BASE_COLUMNS, *groups, _OTHER_GROUP],
        )
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.DOWNLOAD,
                account=account,
                detail={
                    **query.model_copy(
                        update={"start_date": start_date, "end_date": end_date}
                    ).model_dump(mode="json", by_alias=True),
                    "rowCount": len(dispatches),
                },
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        logger.info("evaluations_downloaded", account_id=account.id, row_count=len(dispatches))
        today = datetime.now(KST).strftime("%Y%m%d")
        return EvaluationCsv(file_name=f"유소견현황_{today}.csv", content=content)

    async def _build_filter(
        self, query: EvaluationFilterQuery, account: CurrentAccount
    ) -> tuple[EvaluationListFilter, date, date]:
        """검색 조건과 계정 범위로 저장소 조건을 만든다. 기간이 없으면 최근 90일이다."""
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
        return list_filter, start_date, end_date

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
        response = await self._detail_response(dispatch.id, dispatch.evaluation_state)
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        return response

    async def confirm_evaluation(
        self, checkup_result_id: int, request: EvaluationConfirmRequest, account: CurrentAccount
    ) -> EvaluationDetailResponse:
        """판정 등급을 고치고 검토 확정한다. 한 트랜잭션이다 (기존과 같음).

        보낸 항목의 등급만 고친다. 확정한 계정이 작성자가 되고 유소견 수정 시각을 채운다.
        확정할 때마다 검토 확정 이력을 남긴다. 그 뒤 발송 예약을 보고 상태를 다시 정해,
        바뀌면 이력을 한 줄 더 남긴다 (기존과 같음). 응답은 판정 조회와 같은 모양이다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 확정할 수 없는 상태: EvaluationNotConfirmableError (409). 잠근 뒤 보므로
          그 사이 재분류로 바뀐 상태도 여기서 막는다.
        - 판정 항목에 없는 소분류 코드: EvaluationItemNotFoundError (400)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_for_update(checkup_result_id)
            dispatch, _ = await self._check_access_of(dispatch, account)
            if dispatch.evaluation_state not in CONFIRMABLE_EVALUATION_STATES:
                raise EvaluationNotConfirmableError(
                    details=[{"evaluationState": dispatch.evaluation_state}]
                )
            evaluations = await self.repository.find_judged_evaluations([dispatch.id])
            by_code = {evaluation.small_checkup.code: evaluation for evaluation in evaluations}
            unknown = [
                {"smallCheckupCode": value.small_checkup_code}
                for value in request.edit_values
                if value.small_checkup_code not in by_code
            ]
            if unknown:
                raise EvaluationItemNotFoundError(details=unknown)
            for value in request.edit_values:
                await self.repository.update_evaluation_level(
                    by_code[value.small_checkup_code].id, value.level
                )
            await self.repository.confirm_evaluation(dispatch.id, account.id)
            schedules = await self.repository.find_send_schedules([dispatch.id])
            evaluation_state = derive_evaluation_state(
                latest_send_schedules(schedules),
                {evaluation.small_checkup_id for evaluation in evaluations},
            )
            if evaluation_state != EvaluationState.AI_CONFIRM:
                await self.repository.change_evaluation_state(
                    dispatch.id, evaluation_state, account.id
                )
        logger.info(
            "evaluation_confirmed",
            checkup_result_id=checkup_result_id,
            account_id=account.id,
            evaluation_state=evaluation_state,
        )
        return await self._detail_response(dispatch.id, evaluation_state)

    async def set_send_schedule(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        request: EvaluationSendScheduleRequest,
        account: CurrentAccount,
    ) -> EvaluationSendScheduleResponse:
        """판정 하나의 발송일을 지정하거나 바꾼다 (기존과 같음).

        예약 중인 줄이 있으면 취소하고 새 줄을 만든다. 성공한 뒤에도 다시 지정할 수 있다.
        그 뒤 유소견 상태를 다시 정해 바뀌면 이력을 남기고, 유소견 수정 시각을 채운다.
        진행 상태를 잠가 한 항목에 예약 중인 줄이 둘 생기지 않게 한다.

        - 가장 이른 날보다 앞선 날: EvaluationSendDateError (400)
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 검토 확정 전: EvaluationNotSchedulableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        """
        earliest = self._earliest_send_date()
        if request.send_date < earliest:
            raise EvaluationSendDateError(details=[{"earliestSendDate": earliest.isoformat()}])
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch, evaluation = await self._find_schedulable_evaluation(
                checkup_result_id, evaluation_id, account
            )
            schedule = await self.repository.reserve_send_schedule(
                dispatch.id, evaluation.small_checkup_id, request.send_date, account.id
            )
            await self._sync_send_state(dispatch, account)
        logger.info(
            "evaluation_send_scheduled",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationSendScheduleResponse(
            evaluation_id=evaluation.id, send_date=schedule.send_date, send_state=schedule.status
        )

    async def cancel_send_schedule(
        self, checkup_result_id: int, evaluation_id: int, account: CurrentAccount
    ) -> EvaluationSendScheduleResponse:
        """판정 하나의 예약 중인 발송을 취소한다 (기존과 같음).

        줄은 남아 이력이 된다. 그 뒤 유소견 상태를 다시 정하고 유소견 수정 시각을 채운다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 검토 확정 전: EvaluationNotSchedulableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 예약 중인 줄이 없음: EvaluationSendNotReservedError (409)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch, evaluation = await self._find_schedulable_evaluation(
                checkup_result_id, evaluation_id, account
            )
            reserved = await self.repository.find_reserved_send_schedule(
                dispatch.id, evaluation.small_checkup_id
            )
            if reserved is None:
                raise EvaluationSendNotReservedError(details=[{"evaluationId": evaluation_id}])
            await self.repository.cancel_send_schedules(dispatch.id, evaluation.small_checkup_id)
            await self._sync_send_state(dispatch, account)
        logger.info(
            "evaluation_send_cancelled",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationSendScheduleResponse(
            evaluation_id=evaluation.id,
            send_date=reserved.send_date,
            send_state=EvaluationSendStatus.CANCEL,
        )

    def _earliest_send_date(self) -> date:
        today = datetime.now(KST).date()
        return today if self.allows_same_day_send else today + timedelta(days=1)

    async def _find_schedulable_evaluation(
        self, checkup_result_id: int, evaluation_id: int, account: CurrentAccount
    ) -> tuple[CheckupResultDispatch, CheckupResultEvaluation]:
        """잠근 진행 상태와 판정. 트랜잭션 안에서 부른다."""
        dispatch, _ = await self._check_access_of(
            await self.repository.find_dispatch_for_update(checkup_result_id), account
        )
        if dispatch.evaluation_state not in SCHEDULABLE_EVALUATION_STATES:
            raise EvaluationNotSchedulableError(
                details=[{"evaluationState": dispatch.evaluation_state}]
            )
        evaluation = await self.repository.find_judged_evaluation(dispatch.id, evaluation_id)
        if evaluation is None:
            raise EvaluationNotFoundError(details=[{"evaluationId": evaluation_id}])
        return dispatch, evaluation

    async def _sync_send_state(
        self, dispatch: CheckupResultDispatch, account: CurrentAccount
    ) -> None:
        """예약을 바꾼 뒤 유소견 상태를 다시 정하고 유소견 수정 시각을 채운다."""
        evaluations = await self.repository.find_judged_evaluations([dispatch.id])
        schedules = await self.repository.find_send_schedules([dispatch.id])
        evaluation_state = derive_evaluation_state(
            latest_send_schedules(schedules),
            {evaluation.small_checkup_id for evaluation in evaluations},
        )
        if evaluation_state != dispatch.evaluation_state:
            await self.repository.change_evaluation_state(dispatch.id, evaluation_state, account.id)
        await self.repository.mark_evaluation_edited(dispatch.id)

    async def _detail_response(
        self, dispatch_id: int, evaluation_state: EvaluationState
    ) -> EvaluationDetailResponse:
        evaluations = await self.repository.find_judged_evaluations([dispatch_id])
        latest = latest_send_schedules(await self.repository.find_send_schedules([dispatch_id]))
        last_log = await self.repository.find_latest_evaluation_state_log(dispatch_id)
        return EvaluationDetailResponse(
            items=[
                EvaluationDetailItem(
                    **_to_list_evaluation(evaluation).model_dump(),
                    id=evaluation.id,
                    send_info=_to_item_send_info(latest.get(evaluation.small_checkup_id)),
                )
                for evaluation in evaluations
            ],
            evaluation_state=evaluation_state,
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

    async def list_send_schedule_logs(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> list[EvaluationSendScheduleLogItem]:
        """발송 예약 이력. 예약 줄 하나를 등록 사건과 끝난 사건으로 펼쳐 최신순으로 준다.

        등록한 사람은 등록 사건에만 넣고, 상태 이력과 같은 규칙으로 가린다 (기존과 같음).
        수검자 개인정보가 없어 열람 기록은 남기지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch, accessible_center_ids = await self._check_access(checkup_result_id, account)
        schedules = await self.repository.find_send_schedules_with_registrant(dispatch.id)
        events = [
            event
            for schedule in schedules
            for event in _expand_send_schedule_events(
                schedule, _visible_changer(schedule.account, accessible_center_ids)
            )
        ]
        # 시각이 같으면 먼저 펼친 사건이 앞이다 (기존과 같음)
        return sorted(events, key=lambda event: event.occurred_at, reverse=True)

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
        return await self._check_access_of(
            await self.repository.find_dispatch(checkup_result_id), account
        )

    async def _check_access_of(
        self, dispatch: CheckupResultDispatch | None, account: CurrentAccount
    ) -> tuple[CheckupResultDispatch, list[int] | None]:
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch, accessible_center_ids


def derive_evaluation_state(
    latest: dict[int, CheckupResultEvaluationSendSchedule], judged_small_checkup_ids: set[int]
) -> EvaluationState:
    """발송 예약으로 정하는 확정 이후의 유소견 상태 (2026-12-21 결정).

    - 예약한 적이 없으면 검토 확정
    - 판정한 항목 모두의 가장 나중 예약 줄이 성공이면 모두 발송
    - 그 밖(미지정 항목이 하나라도 있음, 예약·실패·취소)은 발송 중
    기존과 다름: 기존은 예약 줄이 있는 항목만 보고 모두 발송을 정했다.
    """
    if not latest:
        return EvaluationState.AI_CONFIRM
    if all(
        small_checkup_id in latest
        and latest[small_checkup_id].status == EvaluationSendStatus.SUCCESS
        for small_checkup_id in judged_small_checkup_ids
    ):
        return EvaluationState.ALL_SENT
    return EvaluationState.SENDING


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


# 끝난 예약 줄의 사건. 예약 중인 줄은 등록 사건만 있다.
_CLOSING_ACTIONS = {
    EvaluationSendStatus.SUCCESS: EvaluationSendAction.SENT,
    EvaluationSendStatus.FAIL: EvaluationSendAction.FAILED,
    EvaluationSendStatus.CANCEL: EvaluationSendAction.CANCELLED,
}


def _expand_send_schedule_events(
    schedule: CheckupResultEvaluationSendSchedule, registrant: Account | None
) -> list[EvaluationSendScheduleLogItem]:
    """예약 줄 하나를 사건으로 펼친다. created_at 이 등록 시각, updated_at 이 끝난 시각이다."""
    small_checkup = schedule.small_checkup
    events = [
        EvaluationSendScheduleLogItem(
            small_checkup_code=small_checkup.code,
            small_checkup_name=small_checkup.name,
            action=EvaluationSendAction.REGISTERED,
            send_date=schedule.send_date,
            occurred_at=schedule.created_at,
            registrant=(
                EvaluationStateLogChanger(id=registrant.id, name=registrant.name)
                if registrant
                else None
            ),
        )
    ]
    closing_action = _CLOSING_ACTIONS.get(EvaluationSendStatus(schedule.status))
    if closing_action is not None:
        events.append(
            EvaluationSendScheduleLogItem(
                small_checkup_code=small_checkup.code,
                small_checkup_name=small_checkup.name,
                action=closing_action,
                send_date=schedule.send_date,
                occurred_at=schedule.updated_at,
                registrant=None,
            )
        )
    return events


def write_evaluation_csv(rows: list[dict[str, str]], columns: list[str]) -> bytes:
    """칸 제목과 줄을 CSV 로 쓴다. 엑셀이 한글을 읽도록 BOM 이 붙은 UTF-8 이다 (기존과 같음)."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=list(dict.fromkeys(columns)), restval="")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def _to_csv_row(
    dispatch: CheckupResultDispatch,
    evaluations: list[CheckupResultEvaluation],
    groups: list[str],
) -> dict[str, str]:
    """CSV 한 줄. 판정은 그룹 칸에, 그룹이 없는 소분류는 기타 칸에 모은다 (기존과 같음)."""
    checkup_result = dispatch.checkup_result
    texts: dict[str, list[str]] = {group: [] for group in [*groups, _OTHER_GROUP]}
    for evaluation in evaluations:
        small_checkup = evaluation.small_checkup
        group = small_checkup.evaluation_group or _OTHER_GROUP
        texts.setdefault(group, []).append(
            f"검사: {small_checkup.name}\n"
            f"판정: {_LEVEL_LABELS.get(EvaluationLevel(evaluation.level), '기타')}\n"
            f"검진결과: {evaluation.origin_value}\n"
            f"판정참고치: {evaluation.ai_ref_value}"
        )
    return {
        "예약방식": _RESERVATION_TYPE_LABELS[ReservationType(dispatch.resv_type)],
        "검진타입": _CHECKUP_TYPE_LABELS.get(CheckupType(checkup_result.checkup_type), "기타"),
        "병원명": checkup_result.center.name_kor,
        "이름": checkup_result.target_name,
        "생년월일": (
            checkup_result.target_birthday.isoformat() if checkup_result.target_birthday else ""
        ),
        "성별": _GENDER_LABELS.get(checkup_result.target_gender, "기타"),
        "연락처": dispatch.target_phone,
        "검진완료일": to_kst(checkup_result.checkup_date).date().isoformat(),
        # 동의한 결과만 등록하므로 늘 O 다 (기존과 같음)
        "정보제공동의": "O",
        "상태": _STATE_LABELS[EvaluationState(dispatch.evaluation_state)],
        **{group: "\n---\n".join(items) for group, items in texts.items()},
    }
