import csv
import io
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, date, datetime, time, timedelta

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
    SmallCheckup,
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
    EvaluationSendAlreadyProcessingError,
    EvaluationSendDateError,
    EvaluationSendMsgHubFailedError,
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
from app.integrations.msghub.client import SUCCESS_CODE, MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.lib.masking import mask_birthday, mask_name
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때
_DEFAULT_LIST_DAYS = 90

# 검토 확정할 수 있는 상태. 확정한 뒤 다시 확정해도 된다.
CONFIRMABLE_EVALUATION_STATES = frozenset(
    {
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    }
)

# 발송일을 정할 수 있는 상태. 검토 확정 뒤에만 발송 대상이다.
SCHEDULABLE_EVALUATION_STATES = frozenset(
    {EvaluationState.AI_CONFIRM, EvaluationState.SENDING, EvaluationState.ALL_SENT}
)

# 취소할 수 있는 발송 상태
CANCELLABLE_SEND_STATUSES = frozenset(
    {EvaluationSendStatus.RESERVED, EvaluationSendStatus.FAIL_RETRY}
)

# 유소견 안내 알림톡 템플릿 행
ALIMTALK_MSG_TYPE = "EVALUATION_SEND_SCHEDULE"
ALIMTALK_SEND_TYPE = "KAKAO"
# 하루에 메시지허브에 넣는 횟수와 간격. 발송 시각이 14시면 14·15·16시다
_DAILY_SEND_ATTEMPTS = 3
_SEND_ATTEMPT_INTERVAL = timedelta(hours=1)
# 발송일을 포함해 이 날수 동안 넣는다
SEND_RETRY_DAYS = 3
# 발송 작업이 도는 간격
SEND_CYCLE_INTERVAL = timedelta(minutes=10)
# 집은 뒤 이만큼 지나도 넣은 시각이 없으면 들어갔는지 확인한다. 지금 넣는 중인 줄을 건드리지
# 않으면서 다음 바퀴에는 반드시 걸리도록 도는 간격보다 짧게 둔다
_UNCONFIRMED_AFTER = timedelta(minutes=5)
# 상태를 고르지 않고 내려받을 때 넣는 상태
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
# CSV 기본 칸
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
# CSV 에 넣는 이름. 예약방식은 화면 용어(현장 → 병원)다.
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
# 화면의 유소견 상태 이름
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
        msghub_client: MsgHubClient,
        *,
        environment: str,
        allows_same_day_send: bool = False,
        adoc_web_url: str | None = None,
        send_time: time = time(14, 0),
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.msghub_client = msghub_client
        # 알림톡 키에 넣는다. 개발과 운영이 같은 msg_hub 를 써서 번호만으로는 겹친다
        self.environment = environment
        # 운영은 내일부터 발송일을 고른다. 다른 환경은 오늘도 고른다
        self.allows_same_day_send = allows_same_day_send
        self.adoc_web_url = adoc_web_url
        # 고른 날 이 시각(KST)에 보낸다
        self.send_time = send_time

    async def list_evaluations(
        self, query: EvaluationListQuery, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationListResponse:
        """유소견 현황 목록. 범위·기간·열람 기록은 추적관찰 목록과 같다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 검색어를 넣은 조회만 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        """
        list_filter, start_date, end_date = await self._build_filter(query, account)
        page = await self.repository.find_dispatches_paged(
            list_filter, query.evaluation_state, query
        )
        if await self._sync_send_results(page.items):
            # 유소견 상태가 바뀌면 순서·건수도 바뀐다
            page = await self.repository.find_dispatches_paged(
                list_filter, query.evaluation_state, query
            )
        counts = await self.repository.count_evaluation_states(list_filter)
        dispatch_ids = [dispatch.id for dispatch in page.items]
        evaluations = await self.repository.find_judged_evaluations(dispatch_ids)
        schedules = await self.repository.find_send_schedules(dispatch_ids)
        # 개인정보(이름·생년월일)로 찾은 조회만 남긴다. 저장소가 검색어로 거르는 조건과 같다.
        if query.search:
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
                    account,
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
        고르면 그 상태만 넣는다.
        칸은 기본 칸, 판정 그룹마다 한 칸, 기타. 결과가 없으면 칸 제목만 있다.
        상태 이름은 화면과 같다. 내려받을 때마다 열람 기록에 DOWNLOAD 를 남긴다.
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
        붙인다. 판정이 없으면 빈 목록이다.

        - 없음: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터: CheckupResultAccessDeniedError (403)
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        if await self._sync_send_results([dispatch]):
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
        """판정 등급을 고치고 검토 확정한다. 한 트랜잭션이다.

        보낸 항목의 등급만 고친다. 확정한 계정이 작성자가 되고 유소견 수정 시각을 채운다.
        확정할 때마다 검토 확정 이력을 남긴다. 그 뒤 발송 예약을 보고 상태를 다시 정해,
        바뀌면 이력을 한 줄 더 남긴다. 응답은 판정 조회와 같은 모양이다.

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
            evaluation_state = derive_evaluation_state(latest_send_schedules(schedules))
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
        """판정 하나의 발송일을 지정하거나 바꾼다.

        예약 중인 줄이 있으면 취소하고 새 줄을 만든다. 성공·실패·취소로 끝난 뒤에도 다시 지정할 수
        있다. 다시 시도할 실패 줄은 이력으로 두고, 새 줄이 생기면 더는 시도하지 않는다.
        그 뒤 유소견 상태를 다시 정해 바뀌면 이력을 남기고, 유소견 수정 시각을 채운다.
        진행 상태를 잠가 한 항목에 예약 중인 줄이 둘 생기지 않게 한다.

        메시지허브에 "고른 날 + 발송 시각"으로 알림톡을 넣는다. 새 줄을 먼저 넣고
        옛 줄을 지운다. 메시지허브는 다른 DB 라 함께 되돌릴 수 없어, 실패하면 넣은 새 줄을 지운다.
        정보제공동의하지 않은 결과와 접속 정보가 없는 환경은 넣지 않는다.

        - 가장 이른 날보다 앞선 날: EvaluationSendDateError (400)
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 검토 확정 전: EvaluationNotSchedulableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 옛 예약을 이미 집었거나 메시지허브가 가져감: EvaluationSendAlreadyProcessingError (409)
        - 알림톡 템플릿이 없거나 메시지허브에 넣지 못함: EvaluationSendMsgHubFailedError (502)
        """
        earliest = self._earliest_send_date()
        if request.send_date < earliest:
            raise EvaluationSendDateError(details=[{"earliestSendDate": earliest.isoformat()}])
        registered_key: str | None = None
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                dispatch, evaluation = await self._find_schedulable_evaluation(
                    checkup_result_id, evaluation_id, account
                )
                latest = await self.repository.get_latest_send_schedule(
                    dispatch.id, evaluation.small_checkup_id
                )
                previous = (
                    latest
                    if latest is not None and latest.status == EvaluationSendStatus.RESERVED
                    else None
                )
                if previous is not None:
                    await self._cancel_schedule(previous, evaluation_id)
                schedule = await self.repository.create_send_schedule(
                    dispatch.id, evaluation.small_checkup_id, request.send_date, account.id
                )
                await self._sync_send_state(dispatch, account)
                if self._sends_alimtalk(dispatch):
                    template_code = await self._find_template_code(evaluation_id)
                    registered_key = await self._register_alimtalk(
                        dispatch, evaluation, schedule, template_code
                    )
                    if previous is not None:
                        await self._delete_alimtalk(previous, evaluation_id)
        except Exception:
            if registered_key is not None:
                await self._undo_alimtalk(registered_key)
            raise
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
        """판정 하나의 예약 중이거나 다시 시도할 발송을 취소한다.

        줄은 남아 이력이 된다. 그 뒤 유소견 상태를 다시 정하고 유소견 수정 시각을 채운다.
        메시지허브의 알림톡이 아직 ready 일 때만 지우고 취소한다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 검토 확정 전: EvaluationNotSchedulableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 취소할 줄이 없음: EvaluationSendNotReservedError (409)
        - 이미 집었거나 메시지허브가 가져감: EvaluationSendAlreadyProcessingError (409)
        - 메시지허브에서 지우지 못함: EvaluationSendMsgHubFailedError (502)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch, evaluation = await self._find_schedulable_evaluation(
                checkup_result_id, evaluation_id, account
            )
            latest = await self.repository.get_latest_send_schedule(
                dispatch.id, evaluation.small_checkup_id
            )
            if latest is None or latest.status not in CANCELLABLE_SEND_STATUSES:
                raise EvaluationSendNotReservedError(details=[{"evaluationId": evaluation_id}])
            await self._cancel_schedule(latest, evaluation_id)
            # 다시 시도할 실패는 메시지허브에 줄이 없다
            if latest.status == EvaluationSendStatus.RESERVED and self._sends_alimtalk(dispatch):
                await self._delete_alimtalk(latest, evaluation_id)
            await self._sync_send_state(dispatch, account)
        logger.info(
            "evaluation_send_cancelled",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationSendScheduleResponse(
            evaluation_id=evaluation.id,
            send_date=latest.send_date,
            send_state=EvaluationSendStatus.CANCEL,
        )

    async def _cancel_schedule(
        self, schedule: CheckupResultEvaluationSendSchedule, evaluation_id: int
    ) -> None:
        """예약 줄을 취소로 끝낸다. 메시지허브에 넣으려고 이미 집은 예약이면 409."""
        if not await self.repository.cancel_send_schedule(schedule.id):
            raise EvaluationSendAlreadyProcessingError(details=[{"evaluationId": evaluation_id}])

    def _sends_alimtalk(self, dispatch: CheckupResultDispatch) -> bool:
        """메시지허브에 넣는 예약인가. 정보제공동의한 결과만 보낸다."""
        return self.msghub_client.enabled and dispatch.is_third_party

    def _client_key(self, schedule_id: int) -> str:
        """알림톡 키. 예약 줄 하나에 하나다."""
        return alimtalk_client_key(self.environment, schedule_id)

    async def _find_template_code(self, evaluation_id: int) -> str:
        notification = await self.repository.find_notification(
            ALIMTALK_MSG_TYPE, ALIMTALK_SEND_TYPE
        )
        if notification is None or not notification.template_code:
            logger.error("evaluation_alimtalk_template_missing", msg_type=ALIMTALK_MSG_TYPE)
            raise EvaluationSendMsgHubFailedError(details=[{"evaluationId": evaluation_id}])
        return notification.template_code

    async def _register_alimtalk(
        self,
        dispatch: CheckupResultDispatch,
        evaluation: CheckupResultEvaluation,
        schedule: CheckupResultEvaluationSendSchedule,
        template_code: str,
    ) -> str:
        """메시지허브에 알림톡을 넣고 키를 돌려준다."""
        client_key = self._client_key(schedule.id)
        message = MsgHubMessage(
            client_key=client_key,
            template_code=template_code,
            phone=dispatch.target_phone,
            kv=build_alimtalk_kv(dispatch, evaluation.small_checkup, self.adoc_web_url),
            req_date=datetime.combine(schedule.send_date, self.send_time, tzinfo=KST),
        )
        try:
            await self.msghub_client.register(message)
        except MsgHubRequestError as error:
            logger.error("evaluation_alimtalk_register_failed", client_key=client_key)
            raise EvaluationSendMsgHubFailedError(
                details=[{"evaluationId": evaluation.id}]
            ) from error
        return client_key

    async def _delete_alimtalk(
        self, schedule: CheckupResultEvaluationSendSchedule, evaluation_id: int
    ) -> None:
        """예약 줄의 알림톡을 ready 일 때만 지운다. 이미 가져갔으면 409."""
        client_key = self._client_key(schedule.id)
        try:
            deleted = await self.msghub_client.delete_pending([client_key])
        except MsgHubRequestError as error:
            logger.error("evaluation_alimtalk_delete_failed", client_key=client_key)
            raise EvaluationSendMsgHubFailedError(
                details=[{"evaluationId": evaluation_id}]
            ) from error
        if deleted == 0:
            raise EvaluationSendAlreadyProcessingError(details=[{"evaluationId": evaluation_id}])

    async def _undo_alimtalk(self, client_key: str) -> None:
        """예약이 저장되지 않았을 때 방금 넣은 알림톡을 지운다. 실패하면 남겨 알린다."""
        try:
            await self.msghub_client.delete_pending([client_key])
        except MsgHubRequestError:
            logger.error("evaluation_alimtalk_undo_failed", client_key=client_key)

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
        await _change_derived_state(self.repository, dispatch, account.id)
        await self.repository.mark_evaluation_edited(dispatch.id)

    async def _sync_send_results(self, dispatches: Sequence[CheckupResultDispatch]) -> bool:
        """발송 시각이 지난 예약 줄의 메시지허브 결과를 읽어 성공·실패로 끝낸다.

        결과 코드 10000 은 성공, 그 밖은 실패다. 결과가 아직 없으면 예약으로 둔다. 바뀐 결과는
        유소견 상태를 시스템으로 다시 정하고, 유소견 수정 시각은 채우지 않는다.
        메시지허브를 읽지 못하면 남기고 건너뛴다. 무엇이든 바꿨으면 True.
        """
        if not self.msghub_client.enabled:
            return False
        targets = {
            dispatch.id: dispatch
            for dispatch in dispatches
            if dispatch.is_third_party
            and dispatch.evaluation_state in SCHEDULABLE_EVALUATION_STATES
        }
        now = datetime.now(KST)
        due = {
            self._client_key(schedule.id): schedule
            for schedule in await self.repository.find_reserved_send_schedules(list(targets))
            if datetime.combine(schedule.send_date, self.send_time, tzinfo=KST) <= now
        }
        if not due:
            return False
        try:
            results = await self.msghub_client.find_results(
                list(due), _log_months(schedule.send_date for schedule in due.values())
            )
        except MsgHubRequestError:
            logger.warning("evaluation_send_result_read_failed", client_keys=list(due))
            return False
        finished: set[int] = set()
        async with in_transaction(DEFAULT_CONNECTION):
            for client_key, done_code in results.items():
                schedule = due[client_key]
                status = (
                    EvaluationSendStatus.SUCCESS
                    if done_code == SUCCESS_CODE
                    else EvaluationSendStatus.FAIL
                )
                if await self.repository.finish_send_schedule(schedule.id, status):
                    finished.add(schedule.dispatch_id)
            for dispatch_id in finished:
                locked = await self.repository.find_dispatch_for_update(
                    targets[dispatch_id].checkup_result_id
                )
                if locked is not None and locked.evaluation_state in SCHEDULABLE_EVALUATION_STATES:
                    await _change_derived_state(self.repository, locked, None)
        logger.info(
            "evaluation_send_results_synced",
            client_keys=list(results),
            dispatch_ids=sorted(finished),
        )
        return bool(finished)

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
        (추적관찰 상태 이력과 같음).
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

        등록한 사람은 등록 사건에만 넣고, 상태 이력과 같은 규칙으로 가린다.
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
        # 시각이 같으면 먼저 펼친 사건이 앞이다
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


class EvaluationSendService:
    """유소견 안내 알림톡 발송 작업. 사용자 요청이 아니라 서버가 정해진 간격으로 부른다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        msghub_client: MsgHubClient,
        *,
        environment: str,
        adoc_web_url: str | None,
        send_time: time,
    ) -> None:
        self.repository = repository
        self.msghub_client = msghub_client
        self.environment = environment
        self.adoc_web_url = adoc_web_url
        self.send_time = send_time

    async def run_cycle(self, now: datetime) -> None:
        """발송 작업 한 바퀴. 한 단계가 실패해도 다음 단계를 이어서 한다.

        넣지 못한 예약을 가려낸 뒤에 다시 시도할 예약을 만들고, 만든 예약을 같은 바퀴에 넣는다.
        """
        steps: tuple[Callable[[datetime], Awaitable[None]], ...] = (
            self.confirm_claimed_schedules,
            self.read_send_results,
            self.expire_schedules,
            self.retry_failed_schedules,
            self.register_due_schedules,
        )
        for step in steps:
            try:
                await step(now)
            except Exception:
                logger.opt(exception=True).error("evaluation_send_step_failed", step=step.__name__)

    async def register_due_schedules(self, now: datetime) -> None:
        """넣는 시각이면 발송일이 된 예약을 하나씩 메시지허브에 넣는다.

        발송일을 포함해 3일 동안, 하루 세 번 넣는다. 한 건의 실패가 다른 건을 막지 않는다.
        """
        if not self.msghub_client.enabled or find_send_attempt(now, self.send_time) is None:
            return
        today = now.astimezone(KST).date()
        schedules = await self.repository.find_due_send_schedules(
            today - timedelta(days=SEND_RETRY_DAYS - 1), today
        )
        if not schedules:
            return
        notification = await self.repository.find_notification(
            ALIMTALK_MSG_TYPE, ALIMTALK_SEND_TYPE
        )
        template_code = notification.template_code if notification else None
        if not template_code:
            logger.error("evaluation_alimtalk_template_missing", msg_type=ALIMTALK_MSG_TYPE)
        for schedule in schedules:
            try:
                await self._register_schedule(schedule.id, template_code)
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_register_failed", schedule_id=schedule.id
                )

    async def _register_schedule(self, schedule_id: int, template_code: str | None) -> None:
        """예약 하나를 집어 메시지허브에 넣는다. 이름·전화번호는 지금 값을 쓴다.

        - 다른 서버가 먼저 집었거나 그사이 취소됨: 아무것도 하지 않는다
        - 정보제공동의가 아님: 넣지 않고 발송취소
        - 템플릿이 없음: 발송실패(재시도)
        - 넣다가 오류: 들어갔는지 알 수 없어 집은 채로 둔다. 다음 바퀴에 확인한다
        """
        if not await self.repository.claim_send_schedule(schedule_id, datetime.now(UTC)):
            return
        schedule = await self.repository.get_send_schedule(schedule_id)
        dispatch = schedule.dispatch
        if not dispatch.is_third_party:
            await self._finish_schedule(schedule, EvaluationSendStatus.CANCEL)
            return
        if not template_code:
            await self._finish_schedule(schedule, EvaluationSendStatus.FAIL_RETRY)
            return
        client_key = alimtalk_client_key(self.environment, schedule_id)
        registered_at = datetime.now(UTC)
        try:
            await self.msghub_client.register(
                MsgHubMessage(
                    client_key=client_key,
                    template_code=template_code,
                    phone=dispatch.target_phone,
                    kv=build_alimtalk_kv(dispatch, schedule.small_checkup, self.adoc_web_url),
                    req_date=registered_at,
                )
            )
        except MsgHubRequestError:
            logger.warning("evaluation_alimtalk_register_unconfirmed", client_key=client_key)
            return
        await self.repository.mark_send_schedule_registered(schedule_id, registered_at)

    async def confirm_claimed_schedules(self, now: datetime) -> None:
        """집었는데 들어갔는지 모르는 예약을 메시지허브에서 찾아본다.

        있으면 넣은 것으로 남기고 결과를 기다린다. 없으면 발송실패(재시도)다.
        메시지허브를 읽지 못하면 그대로 두고 다음 바퀴에 다시 본다.
        """
        if not self.msghub_client.enabled:
            return
        # 조회와 저장이 시간대를 바꾸지 않아 UTC 로 맞춘다
        now = now.astimezone(UTC)
        schedules = self._by_client_key(
            await self.repository.find_unconfirmed_send_schedules(now - _UNCONFIRMED_AFTER)
        )
        if not schedules:
            return
        try:
            registered = await self.msghub_client.find_registered_client_keys(
                list(schedules), _log_months(schedule.send_date for schedule in schedules.values())
            )
        except MsgHubRequestError:
            logger.warning("evaluation_send_confirm_failed", client_keys=list(schedules))
            return
        for client_key, schedule in schedules.items():
            try:
                if client_key in registered:
                    await self.repository.mark_send_schedule_registered(
                        schedule.id, schedule.claimed_at or now
                    )
                else:
                    await self._finish_schedule(schedule, EvaluationSendStatus.FAIL_RETRY)
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_confirm_failed", client_keys=[client_key]
                )

    async def read_send_results(self, _now: datetime) -> None:
        """메시지허브에 넣은 예약의 결과를 읽어 발송성공·발송실패로 끝낸다.

        결과 코드 10000 은 성공, 그 밖은 실패다. 실패는 다시 시도하지 않는다. 결과가 아직
        없으면 발송예약으로 둔다. 메시지허브를 읽지 못하면 다음 바퀴에 다시 읽는다.
        """
        if not self.msghub_client.enabled:
            return
        schedules = self._by_client_key(await self.repository.find_registered_send_schedules())
        if not schedules:
            return
        try:
            results = await self.msghub_client.find_results(
                list(schedules), _log_months(schedule.send_date for schedule in schedules.values())
            )
        except MsgHubRequestError:
            logger.warning("evaluation_send_result_read_failed", client_keys=list(schedules))
            return
        for client_key, done_code in results.items():
            is_success = done_code == SUCCESS_CODE
            try:
                await self._finish_schedule(
                    schedules[client_key],
                    EvaluationSendStatus.SUCCESS if is_success else EvaluationSendStatus.FAIL,
                )
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_result_failed", client_keys=[client_key]
                )

    async def retry_failed_schedules(self, now: datetime) -> None:
        """넣는 시각이면 발송실패(재시도)마다 새 예약을 만든다. 실패한 줄은 이력으로 남는다.

        같은 시각에 실패한 줄은 다음 시각에 다시 시도한다. 담당자가 그사이 발송일을 다시
        지정했거나 취소했으면 만들지 않는다.
        """
        attempt = find_send_attempt(now, self.send_time)
        if not self.msghub_client.enabled or attempt is None:
            return
        # 조회가 시간대를 바꾸지 않아 UTC 로 맞춘다
        schedules = await self.repository.find_retryable_send_schedules(
            oldest_send_date(now, self.send_time), attempt.astimezone(UTC)
        )
        await self._settle_unsent(schedules, self._replace_schedule)

    async def expire_schedules(self, now: datetime) -> None:
        """발송일을 포함해 3일째 마지막 시각까지 넣지 못한 줄을 발송실패로 끝낸다."""
        if not self.msghub_client.enabled:
            return
        schedules = await self.repository.find_expired_send_schedules(
            oldest_send_date(now, self.send_time)
        )
        await self._settle_unsent(schedules, self._expire_schedule)

    async def _settle_unsent(
        self,
        schedules: list[CheckupResultEvaluationSendSchedule],
        settle: Callable[[CheckupResultEvaluationSendSchedule], Awaitable[None]],
    ) -> None:
        """넣지 못한 줄을 하나씩 정리한다. 진행 상태를 잠그고 아직 항목의 지금 상태인 줄만 한다.

        넣지 못한 줄로 보였어도 뒤늦게 들어갔을 수 있어 메시지허브를 먼저 본다. 들어가 있으면
        넣은 예약으로 되돌려 두 번 보내지 않는다. 읽지 못하면 이번에는 하지 않는다.
        """
        by_key = self._by_client_key(schedules)
        if not by_key:
            return
        try:
            registered = await self.msghub_client.find_registered_client_keys(
                list(by_key), _log_months(schedule.send_date for schedule in schedules)
            )
        except MsgHubRequestError:
            logger.warning("evaluation_send_settle_read_failed", client_keys=list(by_key))
            return
        for client_key, schedule in by_key.items():
            try:
                async with in_transaction(DEFAULT_CONNECTION):
                    await self.repository.find_dispatch_for_update(
                        schedule.dispatch.checkup_result_id
                    )
                    latest = await self.repository.get_latest_send_schedule(
                        schedule.dispatch_id, schedule.small_checkup_id
                    )
                    if latest is None or (latest.id, latest.status) != (
                        schedule.id,
                        schedule.status,
                    ):
                        continue
                    if client_key in registered:
                        await self.repository.restore_send_schedule(
                            schedule.id, schedule.claimed_at or datetime.now(UTC)
                        )
                        logger.info("evaluation_send_restored", schedule_id=schedule.id)
                    else:
                        await settle(schedule)
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_settle_failed", schedule_id=schedule.id
                )

    async def _replace_schedule(self, schedule: CheckupResultEvaluationSendSchedule) -> None:
        """같은 발송일로 새 예약을 만든다. 등록한 계정은 시스템이다."""
        replacement = await self.repository.create_send_schedule(
            schedule.dispatch_id, schedule.small_checkup_id, schedule.send_date, None
        )
        logger.info(
            "evaluation_send_retried",
            schedule_id=replacement.id,
            previous_schedule_id=schedule.id,
        )

    async def _expire_schedule(self, schedule: CheckupResultEvaluationSendSchedule) -> None:
        # 성공이 아닌 상태끼리 바뀌어 유소견 상태는 그대로다
        if await self.repository.expire_send_schedule(schedule.id):
            logger.error("evaluation_send_expired", schedule_id=schedule.id)

    def _by_client_key(
        self, schedules: list[CheckupResultEvaluationSendSchedule]
    ) -> dict[str, CheckupResultEvaluationSendSchedule]:
        return {
            alimtalk_client_key(self.environment, schedule.id): schedule for schedule in schedules
        }

    async def _finish_schedule(
        self, schedule: CheckupResultEvaluationSendSchedule, status: EvaluationSendStatus
    ) -> None:
        """예약 줄을 끝내고 유소견 상태를 시스템으로 다시 정한다. 유소견 수정 시각은 그대로다."""
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_for_update(
                schedule.dispatch.checkup_result_id
            )
            if not await self.repository.finish_send_schedule(schedule.id, status):
                return
            if dispatch is not None and dispatch.evaluation_state in SCHEDULABLE_EVALUATION_STATES:
                await _change_derived_state(self.repository, dispatch, None)
        logger.info("evaluation_send_finished", schedule_id=schedule.id, status=status)


async def _change_derived_state(
    repository: EvaluationRepository, dispatch: CheckupResultDispatch, account_id: int | None
) -> bool:
    """예약 줄로 유소견 상태를 다시 정한다. 바뀌면 이력을 남기고 True. 변경자 None 은 시스템."""
    schedules = await repository.find_send_schedules([dispatch.id])
    evaluation_state = derive_evaluation_state(latest_send_schedules(schedules))
    if evaluation_state == dispatch.evaluation_state:
        return False
    await repository.change_evaluation_state(dispatch.id, evaluation_state, account_id)
    return True


def find_send_attempt(now: datetime, send_time: time) -> datetime | None:
    """지금 도는 바퀴가 메시지허브에 넣는 바퀴면 그 넣는 시각, 아니면 None.

    넣는 시각(발송 시각부터 한 시간 간격 세 번)마다 도는 간격만큼 열어, 10분마다 돌면 시각마다
    한 바퀴만 넣는다.
    """
    for attempt in _send_attempts(now, send_time):
        if timedelta() <= now - attempt < SEND_CYCLE_INTERVAL:
            return attempt
    return None


def oldest_send_date(now: datetime, send_time: time) -> date:
    """아직 넣을 수 있는 가장 이른 발송일. 이보다 앞이면 기한이 지났다.

    발송일을 포함해 3일 동안 넣는다. 오늘의 마지막 넣는 시각이 지나면 하루 당겨진다.
    """
    today = now.astimezone(KST).date()
    last_attempt = _send_attempts(now, send_time)[-1]
    is_today_over = now >= last_attempt + SEND_CYCLE_INTERVAL
    return today - timedelta(days=SEND_RETRY_DAYS - (2 if is_today_over else 1))


def _send_attempts(now: datetime, send_time: time) -> list[datetime]:
    """오늘(KST) 메시지허브에 넣는 시각들."""
    first = datetime.combine(now.astimezone(KST).date(), send_time, tzinfo=KST)
    return [first + _SEND_ATTEMPT_INTERVAL * index for index in range(_DAILY_SEND_ATTEMPTS)]


def alimtalk_client_key(environment: str, schedule_id: int) -> str:
    """알림톡 키. 예약 줄 하나에 하나다. 메시지허브의 PK 라 같은 예약이 두 번 들어가지 않는다."""
    return f"evs-{environment}-{schedule_id}"


def derive_evaluation_state(
    latest: dict[int, CheckupResultEvaluationSendSchedule],
) -> EvaluationState:
    """발송 예약으로 정하는 확정 이후의 유소견 상태.

    - 예약한 적이 없으면 검토 확정
    - 발송일을 지정한 적 있는 항목 모두의 가장 나중 예약 줄이 성공이면 모두 발송.
      등급은 보지 않고, 지정한 적 없는 항목은 세지 않는다
    - 그 밖(예약·실패·취소가 하나라도 있음)은 발송 중
    """
    if not latest:
        return EvaluationState.AI_CONFIRM
    if all(schedule.status == EvaluationSendStatus.SUCCESS for schedule in latest.values()):
        return EvaluationState.ALL_SENT
    return EvaluationState.SENDING


def latest_send_schedules(
    schedules: Iterable[CheckupResultEvaluationSendSchedule],
) -> dict[int, CheckupResultEvaluationSendSchedule]:
    """검사항목(소분류)별 가장 나중 예약 줄. 그 줄이 항목의 지금 발송 상태다.

    먼저 만든 줄부터 받아야 한다. 뒤 줄이 앞 줄을 덮는다.
    """
    return {schedule.small_checkup_id: schedule for schedule in schedules}


def summarize_send_schedules(
    schedules: Iterable[CheckupResultEvaluationSendSchedule], evaluation_count: int
) -> EvaluationSendInfo:
    """한 결과의 발송 현황.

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
            fail_retry=counter[EvaluationSendStatus.FAIL_RETRY],
            cancel=counter[EvaluationSendStatus.CANCEL],
            unset=max(evaluation_count - len(latest), 0),
        ),
    )


def _to_list_item(
    dispatch: CheckupResultDispatch,
    evaluations: list[EvaluationListEvaluation],
    schedules: list[CheckupResultEvaluationSendSchedule],
    account: CurrentAccount,
) -> EvaluationListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return EvaluationListItem(
        id=checkup_result.id,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        center_code=center.code,
        center_name=center.name_kor,
        target_name=_target_name(checkup_result.target_name, account),
        target_birthday=_target_birthday(checkup_result.target_birthday, account),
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
    """가장 나중 예약 줄을 발송 정보로. 줄이 없으면 미지정(null)이다."""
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
    EvaluationSendStatus.FAIL_RETRY: EvaluationSendAction.FAILED_RETRY,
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


def _log_months(send_dates: Iterable[date]) -> list[date]:
    """결과를 찾아볼 로그 테이블의 달. 발송일의 달과 앞뒤 달.

    어느 시각 기준으로 달을 나누는지 매뉴얼에 없어(확인 필요), UTC 로 바뀐 요청 시각이 앞 달로
    넘어가는 경우와 결과가 다음 달에 오는 경우(알림톡 결과 대기 최대 74시간)를 함께 본다.
    """
    months: set[date] = set()
    for send_date in send_dates:
        month = send_date.replace(day=1)
        months |= {
            (month - timedelta(days=1)).replace(day=1),
            month,
            (month + timedelta(days=32)).replace(day=1),
        }
    return sorted(months)


def build_alimtalk_kv(
    dispatch: CheckupResultDispatch,
    small_checkup: SmallCheckup,
    adoc_web_url: str | None,
) -> dict[str, str]:
    """알림톡 치환 값. 키는 템플릿의 #{...} 와 같다.

     링크는 언제나 병원 상세 페이지다.
     템플릿이 https:// 를 직접 붙이고 버튼이 & 로 utm 을 이어 붙여서, 스킴을 빼고 끝에 ? 를 둔다
    .
    """
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    host = (adoc_web_url or "").split("://", 1)[-1].rstrip("/")
    return {
        "name": checkup_result.target_name,
        "confirm_date": to_kst(checkup_result.checkup_date).date().isoformat(),
        "center_name": center.name_kor,
        "center_tel": center.tel,
        "evaluation_checkup": small_checkup.name,
        "hospital_additional_list": f"{host}/hospital/list/{center.code}?",
    }


def write_evaluation_csv(rows: list[dict[str, str]], columns: list[str]) -> bytes:
    """칸 제목과 줄을 CSV 로 쓴다. 엑셀이 한글을 읽도록 BOM 이 붙은 UTF-8 이다."""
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
    """CSV 한 줄. 판정은 그룹 칸에, 그룹이 없는 소분류는 기타 칸에 모은다."""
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
        # 동의한 결과만 등록하므로 늘 O 다
        "정보제공동의": "O",
        "상태": _STATE_LABELS[EvaluationState(dispatch.evaluation_state)],
        **{group: "\n---\n".join(items) for group, items in texts.items()},
    }


def _target_name(name: str, account: CurrentAccount) -> str:
    """관리자에게는 가린다. 병원 담당자는 자기 센터 수검자라 그대로 본다 (보안 기준서 AU-07)."""
    return mask_name(name) if account.account_role == AccountRole.ADMIN else name


def _target_birthday(birthday: date | None, account: CurrentAccount) -> str | None:
    """관리자에게는 연도만 보인다 (보안 기준서 AU-07)."""
    if birthday is None:
        return None
    return (
        mask_birthday(birthday)
        if account.account_role == AccountRole.ADMIN
        else birthday.isoformat()
    )
