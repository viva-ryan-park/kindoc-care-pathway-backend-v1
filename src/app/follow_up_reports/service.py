from collections.abc import Awaitable, Callable, Set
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
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultHealthAge,
    CheckupResultSummary,
    FollowUpReportSendSchedule,
)
from app.enums.access_logs import AccessAction
from app.enums.accounts import AccountRole
from app.enums.checkup_results import EndoscopyType, FollowUpSendState, SendState
from app.follow_up_reports.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    FollowUpSendAlreadyProcessingError,
    FollowUpSendNotReservedError,
)
from app.follow_up_reports.repository import FollowUpReportRepository
from app.follow_up_reports.schemas import (
    EndoscopyReading,
    FollowUpReportCheckup,
    FollowUpReportGroup,
    FollowUpReportHealthAge,
    FollowUpReportItem,
    FollowUpReportListFilter,
    FollowUpReportListItem,
    FollowUpReportListQuery,
    FollowUpReportListResponse,
    FollowUpReportResponse,
    FollowUpReportTarget,
    FollowUpStateLogChanger,
    FollowUpStateLogItem,
    SendReservationRequest,
    SendReservationResponse,
    SendStateResponse,
)
from app.health_ages.service import HealthAgeService
from app.integrations.msghub.client import SUCCESS_CODE, MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.lib.masking import mask_birthday, mask_name
from app.lib.send_times import (
    SEND_RETRY_DAYS,
    UNCONFIRMED_AFTER,
    find_send_attempt,
    log_months,
    oldest_send_date,
)
from app.lib.timezones import KST, kst_day_range, to_kst

# 목록 기간을 주지 않았을 때
_DEFAULT_LIST_DAYS = 90
# 추적관찰 보고서 알림톡 템플릿 행
_ALIMTALK_MSG_TYPE = "RESULT_DISPATCH"
# 발송 예약을 취소할 수 있는 발송 상태
_CANCELLABLE_SEND_STATES = frozenset({SendState.WAIT, SendState.FAIL_RETRY})
# 내시경 판독문에 넣는 소분류 코드. 경비내시경(CH241)은 넣지 않는다.
_ENDOSCOPY_TYPES = {
    # 위내시경, 수면 위내시경
    "CH238": EndoscopyType.GASTROSCOPY,
    "CH239": EndoscopyType.GASTROSCOPY,
    # 대장내시경, 수면 대장내시경, 위 + 대장 수면내시경
    "CH230": EndoscopyType.COLONOSCOPY,
    "CH231": EndoscopyType.COLONOSCOPY,
    "CH242": EndoscopyType.COLONOSCOPY,
}


class FollowUpReportService:
    """추적관찰 보고서. 목록, 보고서 조회, 상태 이력, 발송 예약과 취소가 있다."""

    def __init__(
        self,
        repository: FollowUpReportRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        health_age_service: HealthAgeService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.health_age_service = health_age_service

    async def list_follow_up_reports(
        self, query: FollowUpReportListQuery, account: CurrentAccount, client: ClientInfo
    ) -> FollowUpReportListResponse:
        """추적관찰 목록.

        병원 담당자는 접근 범위 안의 운영 센터만 본다. 기간을 주지 않으면 종료일은 오늘(KST),
        시작일은 종료일 90일 전이다. 검색어를 넣은 조회만 열람 기록에 SEARCH 와 검색 조건을 남긴다.
        검진 타입은 고정하지 않는다.
        """
        end_date = query.end_date or datetime.now(KST).date()
        start_date = query.start_date or end_date - timedelta(days=_DEFAULT_LIST_DAYS)
        list_filter = FollowUpReportListFilter(
            date_type=query.date_type,
            start_date=start_date,
            end_date=end_date,
            start_at=kst_day_range(start_date)[0],
            end_at=kst_day_range(end_date)[1],
            search=query.search,
            checkup_type=query.checkup_type,
            resv_type=query.resv_type,
            center_codes=query.center_codes,
            center_ids=await self.center_service.find_accessible_center_ids(account),
        )
        page = await self.repository.find_dispatches_paged(list_filter, query.send_state, query)
        counts = await self.repository.count_send_states(list_filter)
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
        return FollowUpReportListResponse(
            items=[_to_list_item(dispatch, account) for dispatch in page.items],
            page_data=PageData(
                page=page.page, pages=page.pages, size=page.size, total=page.total or 0
            ),
            send_state_counts={state: counts.get(state, 0) for state in FollowUpSendState},
        )

    async def get_follow_up_report(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> FollowUpReportResponse:
        """추적관찰 보고서 한 벌. 지금 저장된 값으로 만든다.

        병원 담당자는 접근 범위 안의 운영 센터만 본다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)

        열람 기록에 VIEW 를 남긴다. 관리자는 열람 사유가 없으면 여기서 막힌다.
        비어 있는 건강나이는 이때 AI 서버에서 다시 받는다. 받지 못해도 보고서는 열린다.
        """
        dispatch, _ = await self._check_access(
            await self.repository.find_report_dispatch(checkup_result_id), account
        )
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )
        health_ages = await self.health_age_service.get_health_ages(checkup_result_id)
        return await self._build_report(dispatch, health_ages)

    async def build_examinee_report(self, checkup_result_id: int) -> FollowUpReportResponse:
        """본인인증한 수검자에게 보일 보고서 한 벌. 지금 저장된 값으로 만든다.

        계정 권한을 보지 않고 열람 기록도 남기지 않는다. 부르는 쪽이 본인인증을 확인하고
        수검자 열람 기록을 남긴다. 비어 있는 건강나이는 이때 AI 서버에서 다시 받는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        """
        dispatch = await self.repository.find_report_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        health_ages = await self.health_age_service.get_health_ages(checkup_result_id)
        return await self._build_report(dispatch, health_ages)

    async def list_state_logs(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> list[FollowUpStateLogItem]:
        """추적관찰 보고서 상태 이력. 최신순이고 숨기는 줄은 없다.

        병원 담당자가 보면 같은 그룹 병원 담당자가 아닌 변경자는 가린다.
        수검자 개인정보가 없어 열람 기록은 남기지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        """
        dispatch, accessible_center_ids = await self._check_access(
            await self.repository.find_dispatch(checkup_result_id), account
        )
        logs = await self.repository.find_state_logs(dispatch.id)
        return [_to_state_log_item(log, accessible_center_ids) for log in logs]

    async def reserve_send(
        self, request: SendReservationRequest, account: CurrentAccount
    ) -> SendReservationResponse:
        """추적관찰 보고서를 발송 예약한다. 이미 예약했으면 날짜를 바꾼다.

        발송 상태는 보지 않는다 (성공 뒤 다시 예약도 된다). 예약 중인 줄은 취소하고 새 줄을
        만든다. 다시 시도할 실패 줄은 이력으로 두고, 새 줄이 생기면 더는 시도하지 않는다.
        하나라도 안 되면 아무것도 예약하지 않는다.

        - 없는 결과: CheckupResultNotFoundError (404, details 에 번호)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403, details 에 번호)
        - 메시지허브에 넣으려고 이미 집음: FollowUpSendAlreadyProcessingError (409, details 에 번호)
        """
        checkup_result_ids = list(dict.fromkeys(request.checkup_result_ids))
        async with in_transaction(DEFAULT_CONNECTION):
            dispatches = await self.repository.find_dispatches_for_update(checkup_result_ids)
            found = {dispatch.checkup_result_id for dispatch in dispatches}
            if missing := [id_ for id_ in checkup_result_ids if id_ not in found]:
                raise CheckupResultNotFoundError(details=[{"checkupResultIds": missing}])
            accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
            if accessible_center_ids is not None and (
                denied := _ids(
                    dispatches,
                    lambda dispatch: dispatch.checkup_result.center_id not in accessible_center_ids,
                )
            ):
                raise CheckupResultAccessDeniedError(details=[{"checkupResultIds": denied}])
            await self._close_send_schedules(dispatches, {SendState.WAIT})
            await self.repository.reserve_send(
                [dispatch.id for dispatch in dispatches], request.send_date, account.id
            )
        return SendReservationResponse(
            checkup_result_ids=checkup_result_ids, send_date=request.send_date
        )

    async def cancel_send(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> SendStateResponse:
        """추적관찰 보고서의 예약 중이거나 다시 시도할 발송을 취소한다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 취소할 발송이 없음: FollowUpSendNotReservedError (409)
        - 메시지허브에 넣으려고 이미 집음: FollowUpSendAlreadyProcessingError (409, details 에 번호)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatches = await self.repository.find_dispatches_for_update([checkup_result_id])
            dispatch, _ = await self._check_access(dispatches[0] if dispatches else None, account)
            if dispatch.send_state not in _CANCELLABLE_SEND_STATES:
                raise FollowUpSendNotReservedError()
            await self._close_send_schedules([dispatch], _CANCELLABLE_SEND_STATES)
            await self.repository.cancel_send(dispatch.id, account.id)
        return SendStateResponse(id=checkup_result_id, send_state=FollowUpSendState.CANCEL)

    async def _close_send_schedules(
        self, dispatches: list[CheckupResultDispatch], states: Set[SendState]
    ) -> None:
        """지금 상태가 states 인 예약 줄을 취소로 끝낸다. 이미 집은 예약이 하나라도 있으면 409.

        진행 상태를 잠근 트랜잭션 안에서 부른다.
        """
        latest = await self.repository.find_latest_send_schedules_for_update(
            [dispatch.id for dispatch in dispatches]
        )
        schedules = [schedule for schedule in latest.values() if schedule.status in states]
        processing_ids = {
            schedule.dispatch_id
            for schedule in schedules
            if schedule.status == SendState.WAIT and schedule.claimed_at is not None
        }
        if processing_ids:
            raise FollowUpSendAlreadyProcessingError(
                details=[
                    {
                        "checkupResultIds": _ids(
                            dispatches, lambda dispatch: dispatch.id in processing_ids
                        )
                    }
                ]
            )
        await self.repository.cancel_send_schedules([schedule.id for schedule in schedules])

    async def _build_report(
        self, dispatch: CheckupResultDispatch, health_ages: list[CheckupResultHealthAge]
    ) -> FollowUpReportResponse:
        details = await self.repository.find_details(dispatch.checkup_result_id)
        hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
        return _to_report(dispatch, details, hospital_summary, health_ages)

    async def _check_access(
        self, dispatch: CheckupResultDispatch | None, account: CurrentAccount
    ) -> tuple[CheckupResultDispatch, list[int] | None]:
        """없으면 404, 다룰 수 없는 센터면 403.

        진행 상태와 다룰 수 있는 센터 번호(관리자는 None)를 돌려준다.
        """
        if dispatch is None:
            raise CheckupResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch, accessible_center_ids


class FollowUpSendService:
    """추적관찰 보고서 알림톡 발송 작업. 사용자 요청이 아니라 서버가 정해진 간격으로 부른다."""

    def __init__(
        self,
        repository: FollowUpReportRepository,
        msghub_client: MsgHubClient,
        *,
        environment: str,
        send_time: time,
    ) -> None:
        self.repository = repository
        self.msghub_client = msghub_client
        # 알림톡 키에 넣는다. 개발과 운영이 같은 msg_hub 를 써서 번호만으로는 겹친다
        self.environment = environment
        # 발송일에 처음 넣는 시각 (KST)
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
                logger.opt(exception=True).error("follow_up_send_step_failed", step=step.__name__)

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
        notification = await self.repository.find_notification(_ALIMTALK_MSG_TYPE)
        template_code = notification.template_code if notification else None
        if not template_code:
            logger.error("follow_up_alimtalk_template_missing", msg_type=_ALIMTALK_MSG_TYPE)
        for schedule in schedules:
            try:
                await self._register_schedule(schedule.id, template_code)
            except Exception:
                logger.opt(exception=True).error(
                    "follow_up_send_register_failed", schedule_id=schedule.id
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
        if not schedule.dispatch.is_third_party:
            await self._finish_schedule(schedule, SendState.CANCEL)
            return
        if not template_code:
            await self._finish_schedule(schedule, SendState.FAIL_RETRY)
            return
        client_key = follow_up_alimtalk_client_key(self.environment, schedule_id)
        registered_at = datetime.now(UTC)
        try:
            await self.msghub_client.register(
                MsgHubMessage(
                    client_key=client_key,
                    template_code=template_code,
                    phone=schedule.dispatch.target_phone,
                    kv=_alimtalk_kv(schedule.dispatch),
                    req_date=registered_at,
                )
            )
        except MsgHubRequestError:
            logger.warning("follow_up_alimtalk_register_unconfirmed", client_key=client_key)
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
            await self.repository.find_unconfirmed_send_schedules(now - UNCONFIRMED_AFTER)
        )
        if not schedules:
            return
        try:
            registered = await self.msghub_client.find_registered_client_keys(
                list(schedules), log_months(schedule.send_date for schedule in schedules.values())
            )
        except MsgHubRequestError:
            logger.warning("follow_up_send_confirm_failed", client_keys=list(schedules))
            return
        for client_key, schedule in schedules.items():
            try:
                if client_key in registered:
                    await self.repository.mark_send_schedule_registered(
                        schedule.id, schedule.claimed_at or now
                    )
                else:
                    await self._finish_schedule(schedule, SendState.FAIL_RETRY)
            except Exception:
                logger.opt(exception=True).error(
                    "follow_up_send_confirm_failed", client_keys=[client_key]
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
                list(schedules), log_months(schedule.send_date for schedule in schedules.values())
            )
        except MsgHubRequestError:
            logger.warning("follow_up_send_result_read_failed", client_keys=list(schedules))
            return
        for client_key, done_code in results.items():
            try:
                await self._finish_schedule(
                    schedules[client_key],
                    SendState.SUCCESS if done_code == SUCCESS_CODE else SendState.FAIL,
                )
            except Exception:
                logger.opt(exception=True).error(
                    "follow_up_send_result_failed", client_keys=[client_key]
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
        schedules: list[FollowUpReportSendSchedule],
        settle: Callable[[FollowUpReportSendSchedule], Awaitable[None]],
    ) -> None:
        """넣지 못한 줄을 하나씩 정리한다. 진행 상태를 잠그고 가장 나중 줄이 그대로일 때만 한다.

        넣지 못한 줄로 보였어도 뒤늦게 들어갔을 수 있어 메시지허브를 먼저 본다. 들어가 있으면
        넣은 예약으로 되돌려 두 번 보내지 않는다. 읽지 못하면 이번에는 하지 않는다.
        """
        by_key = self._by_client_key(schedules)
        if not by_key:
            return
        try:
            registered = await self.msghub_client.find_registered_client_keys(
                list(by_key), log_months(schedule.send_date for schedule in schedules)
            )
        except MsgHubRequestError:
            logger.warning("follow_up_send_settle_read_failed", client_keys=list(by_key))
            return
        for client_key, schedule in by_key.items():
            try:
                async with in_transaction(DEFAULT_CONNECTION):
                    await self.repository.find_dispatches_for_update(
                        [schedule.dispatch.checkup_result_id]
                    )
                    locked = await self.repository.find_latest_send_schedules_for_update(
                        [schedule.dispatch_id]
                    )
                    latest = locked.get(schedule.dispatch_id)
                    if latest is None or (latest.id, latest.status) != (
                        schedule.id,
                        schedule.status,
                    ):
                        continue
                    if client_key in registered:
                        await self._restore_schedule(schedule)
                    else:
                        await settle(schedule)
            except Exception:
                logger.opt(exception=True).error(
                    "follow_up_send_settle_failed", schedule_id=schedule.id
                )

    async def _restore_schedule(self, schedule: FollowUpReportSendSchedule) -> None:
        """메시지허브에 들어가 있던 줄을 넣은 예약으로 되돌린다. 결과는 다음 바퀴에 읽는다."""
        if not await self.repository.restore_send_schedule(
            schedule.id, schedule.claimed_at or datetime.now(UTC)
        ):
            return
        if schedule.status != SendState.WAIT:
            await self.repository.change_send_state_by_system(
                schedule.dispatch_id, SendState.WAIT, schedule.send_date
            )
        logger.info("follow_up_send_restored", schedule_id=schedule.id)

    async def _replace_schedule(self, schedule: FollowUpReportSendSchedule) -> None:
        """같은 발송일로 새 예약을 만들고 발송예약으로 되돌린다."""
        replacement = await self.repository.create_retry_send_schedule(
            schedule.dispatch_id, schedule.send_date
        )
        await self.repository.change_send_state_by_system(
            schedule.dispatch_id, SendState.WAIT, schedule.send_date
        )
        logger.info(
            "follow_up_send_retried",
            schedule_id=replacement.id,
            previous_schedule_id=schedule.id,
        )

    async def _expire_schedule(self, schedule: FollowUpReportSendSchedule) -> None:
        if not await self.repository.expire_send_schedule(schedule.id):
            return
        await self.repository.change_send_state_by_system(schedule.dispatch_id, SendState.FAIL)
        logger.error("follow_up_send_expired", schedule_id=schedule.id)

    def _by_client_key(
        self, schedules: list[FollowUpReportSendSchedule]
    ) -> dict[str, FollowUpReportSendSchedule]:
        return {
            follow_up_alimtalk_client_key(self.environment, schedule.id): schedule
            for schedule in schedules
        }

    async def _finish_schedule(
        self, schedule: FollowUpReportSendSchedule, send_state: SendState
    ) -> None:
        """예약 줄을 끝내고 진행 상태의 발송 상태를 같게 바꾼다. 상태 이력도 남긴다."""
        async with in_transaction(DEFAULT_CONNECTION):
            await self.repository.find_dispatches_for_update([schedule.dispatch.checkup_result_id])
            if not await self.repository.finish_send_schedule(schedule.id, send_state):
                return
            await self.repository.change_send_state_by_system(schedule.dispatch_id, send_state)
        logger.info("follow_up_send_finished", schedule_id=schedule.id, status=send_state)


def follow_up_alimtalk_client_key(environment: str, schedule_id: int) -> str:
    """추적관찰 보고서 알림톡 키. 예약 줄 하나에 하나다. 메시지허브의 PK 라 두 번 들어가지 않는다.

    같은 메시지허브를 쓰는 다른 서비스와 겹치지 않게 이 서비스를 뜻하는 pw1 을 붙인다.
    """
    return f"pw1-rd-{environment}-{schedule_id}"


def _alimtalk_kv(dispatch: CheckupResultDispatch) -> dict[str, str]:
    """알림톡 치환 값. 키는 템플릿의 #{...} 와 같다. key 는 버튼 링크에 들어간다."""
    checkup_result = dispatch.checkup_result
    return {
        "center": checkup_result.center.name_kor,
        "done_date": to_kst(checkup_result.checkup_date).date().isoformat(),
        "name": checkup_result.target_name,
        "key": checkup_result.result_key,
    }


def follow_up_send_state(dispatch: CheckupResultDispatch) -> FollowUpSendState:
    """진행 상태 한 줄의 추적관찰 발송 상태. 저장소의 send_state_condition 과 같은 규칙이다."""
    if dispatch.send_state is None:
        return FollowUpSendState.AVAILABLE
    return FollowUpSendState(dispatch.send_state.value)


def _to_list_item(
    dispatch: CheckupResultDispatch, account: CurrentAccount
) -> FollowUpReportListItem:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return FollowUpReportListItem(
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
        send_state=follow_up_send_state(dispatch),
        edited_at=dispatch.last_edited_at,
        send_date=dispatch.send_date,
        account_name=None if dispatch.account is None else dispatch.account.name,
    )


def _to_report(
    dispatch: CheckupResultDispatch,
    details: list[CheckupResultDetail],
    hospital_summary: CheckupResultSummary | None,
    health_ages: list[CheckupResultHealthAge],
) -> FollowUpReportResponse:
    checkup_result = dispatch.checkup_result
    checkup_date = to_kst(checkup_result.checkup_date).date()
    birthday = checkup_result.target_birthday
    return FollowUpReportResponse(
        id=checkup_result.id,
        target=FollowUpReportTarget(
            name=checkup_result.target_name,
            gender=checkup_result.target_gender,
            age=None if birthday is None else _age_on(birthday, checkup_date),
        ),
        checkup=FollowUpReportCheckup(
            center_name=checkup_result.center.name_kor,
            checkup_type=checkup_result.checkup_type,
            checkup_date=checkup_date,
        ),
        # 빈 글은 병원 소견을 지운 것이다
        hospital_summary=(hospital_summary.summary or None) if hospital_summary else None,
        endoscopy_readings=_to_endoscopy_readings(details),
        health_ages=[
            FollowUpReportHealthAge(
                organ=health_age.organ,
                health_age=health_age.health_age,
                peer_rank=health_age.peer_rank,
                best_age_difference=health_age.best_age_difference,
            )
            for health_age in health_ages
        ],
        result_groups=_to_report_groups(details),
    )


def _age_on(birthday: date, day: date) -> int:
    """그날의 만 나이."""
    is_before_birthday = (day.month, day.day) < (birthday.month, birthday.day)
    return day.year - birthday.year - int(is_before_birthday)


def _to_endoscopy_readings(details: list[CheckupResultDetail]) -> list[EndoscopyReading]:
    """내시경 판독문. 값이 비었거나 빈칸뿐이면 뺀다."""
    return [
        EndoscopyReading(
            endoscopy_type=endoscopy_type,
            name=detail.small_checkup.name,
            content=detail.value,
        )
        for detail in details
        if detail.small_checkup is not None
        and (endoscopy_type := _ENDOSCOPY_TYPES.get(detail.small_checkup.code)) is not None
        and detail.value.strip()
    ]


def _to_report_groups(details: list[CheckupResultDetail]) -> list[FollowUpReportGroup]:
    """대분류·중분류별로 묶는다. 처음 나온 순서, 그 안은 저장한 순서다."""
    groups: dict[tuple[str, str], FollowUpReportGroup] = {}
    for detail in details:
        small_checkup = detail.small_checkup
        large = None if small_checkup is None else small_checkup.large_checkup
        middle = None if small_checkup is None else small_checkup.middle_checkup
        key = ("" if large is None else large.code, "" if middle is None else middle.code)
        group = groups.get(key)
        if group is None:
            group = FollowUpReportGroup(
                large_checkup_code=key[0],
                large_checkup_name="" if large is None else large.name,
                middle_checkup_code=key[1],
                middle_checkup_name="" if middle is None else middle.name,
                items=[],
            )
            groups[key] = group
        group.items.append(_to_report_item(detail))
    return list(groups.values())


def _to_report_item(detail: CheckupResultDetail) -> FollowUpReportItem:
    small_checkup = detail.small_checkup
    criteria = detail.small_checkup_criteria
    return FollowUpReportItem(
        small_checkup_code="" if small_checkup is None else small_checkup.code,
        name="" if small_checkup is None else small_checkup.name,
        value=detail.value,
        unit=detail.unit,
        is_positive=detail.is_positive,
        is_warning=detail.is_warning,
        male_min=None if criteria is None else criteria.male_min,
        male_max=None if criteria is None else criteria.male_max,
        female_min=None if criteria is None else criteria.female_min,
        female_max=None if criteria is None else criteria.female_max,
        basic_graph_type=None if criteria is None else criteria.basic_graph_type,
        detail_graph_type=None if criteria is None else criteria.detail_graph_type,
        description="" if small_checkup is None else small_checkup.detail,
        method="" if small_checkup is None else small_checkup.method,
        precaution="" if small_checkup is None else small_checkup.precaution,
        target_gender=None if small_checkup is None else small_checkup.gender,
        sources=[] if small_checkup is None else _split_sources(small_checkup.method_source),
    )


def _split_sources(method_source: str) -> list[str]:
    """쉼표로 이은 출처를 나눈다. 빈칸뿐인 것은 뺀다."""
    return [source.strip() for source in method_source.split(",") if source.strip()]


def _to_state_log_item(
    log: CheckupResultDispatchStateLog, accessible_center_ids: list[int] | None
) -> FollowUpStateLogItem:
    changer = _visible_changer(log.account, accessible_center_ids)
    return FollowUpStateLogItem(
        id=log.id,
        send_state=FollowUpSendState(log.state),
        send_date=log.send_date,
        changed_at=log.created_at,
        changer=FollowUpStateLogChanger(id=changer.id, name=changer.name) if changer else None,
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


def _ids(
    dispatches: list[CheckupResultDispatch], condition: Callable[[CheckupResultDispatch], bool]
) -> list[int]:
    """조건에 맞는 진행 상태의 검진 결과 번호. 작은 번호부터."""
    return sorted(dispatch.checkup_result_id for dispatch in dispatches if condition(dispatch))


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
