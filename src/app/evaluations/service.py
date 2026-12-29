import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import NamedTuple

from loguru import logger
from tortoise.transactions import in_transaction

from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.core.exceptions import ApiError
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    EvaluationCycle,
)
from app.enums.accounts import AccountRole
from app.enums.checkup_results import (
    CLASSIFYING_EVALUATION_STATES,
    CONFIRMED_EVALUATION_STATES,
    EvaluationCancelReason,
    EvaluationEventType,
    EvaluationGuideRejectReason,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewBlockReason,
    EvaluationReviewStatus,
    EvaluationScheduleRejectReason,
    EvaluationSendAction,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluation_followups.service import (
    Editor,
    EvaluationFollowupService,
    EvaluationStandards,
    GuideEdit,
    ScheduleChoice,
    SeenTexts,
    find_cycle_reject_reason,
    get_earliest_send_date,
    get_send_date_source,
    is_text_changed,
    latest_center_default_text,
    select_guide,
)
from app.evaluation_states.schemas import EvaluationEventData
from app.evaluation_states.service import EvaluationStateService
from app.evaluations.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    EvaluationGuideRejectedError,
    EvaluationNotConfirmableError,
    EvaluationNotFoundError,
    EvaluationNotSchedulableError,
    EvaluationReviewRejectedError,
    EvaluationScheduleRejectedError,
    EvaluationSendAlreadyProcessingError,
    EvaluationSendDateError,
    EvaluationSendNotReservedError,
    EvaluationSendScheduleChangedError,
    EvaluationStateNotReadyError,
)
from app.evaluations.repository import EvaluationRepository
from app.evaluations.schemas import (
    DoctorNoteChange,
    EvaluationGuideData,
    EvaluationRegistrant,
    EvaluationReviewData,
    EvaluationSendScheduleCancelRequest,
    EvaluationSendScheduleCancelResponse,
    EvaluationSendScheduleData,
    EvaluationSendScheduleLogItem,
)
from app.integrations.msghub.client import SUCCESS_CODE, MsgHubClient, MsgHubMessage
from app.integrations.msghub.exceptions import MsgHubRequestError
from app.lib.send_times import (
    SEND_RETRY_DAYS,
    UNCONFIRMED_AFTER,
    find_send_attempt,
    log_months,
    oldest_send_date,
)
from app.lib.timezones import KST, to_kst

# 검사를 확정하거나 판정을 바꿀 수 있는 상태
CONFIRMABLE_EVALUATION_STATES = frozenset(
    {
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    }
)

# 유소견 안내 알림톡 템플릿 행
ALIMTALK_MSG_TYPE = "EVALUATION_SEND_SCHEDULE"
ALIMTALK_SEND_TYPE = "KAKAO"

# 발송 실패 사유
_FAIL_REASON_NO_TEMPLATE = "템플릿 누락"
_FAIL_REASON_NOT_REGISTERED = "최종 미등록 확인"
_FAIL_REASON_EXPIRED = "발송 기한 지남"


class EvaluationService:
    """유소견 현황."""

    def __init__(
        self,
        repository: EvaluationRepository,
        center_service: CheckupCenterService,
        evaluation_state_service: EvaluationStateService,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.evaluation_state_service = evaluation_state_service

    async def cancel_send_schedule(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        request: EvaluationSendScheduleCancelRequest,
        account: CurrentAccount,
    ) -> EvaluationSendScheduleCancelResponse:
        """판정 하나의 발송 예약을 취소한다. 추적 설정은 그대로 둔다.

        줄은 남아 이력이 된다. 그 뒤 유소견 상태와 검사별 상태를 다시 정한다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 분류가 끝나지 않음: EvaluationNotSchedulableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 취소할 예약이 없음: EvaluationSendNotReservedError (409)
        - 화면이 본 예약과 다름: EvaluationSendScheduleChangedError (409)
        - 메시지허브에 넣으려고 이미 집음: EvaluationSendAlreadyProcessingError (409)
        """
        details = [{"evaluationId": evaluation_id}]
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch, _ = await self._check_access_of(
                await self.repository.find_dispatch_for_update(checkup_result_id), account
            )
            _check_schedulable(dispatch)
            evaluation = await self.repository.find_judged_evaluation(dispatch.id, evaluation_id)
            if evaluation is None:
                raise EvaluationNotFoundError(details=details)
            latest = await self.repository.get_latest_send_schedule(
                dispatch.id, evaluation.small_checkup_id
            )
            if latest is None or latest.status != EvaluationSendStatus.RESERVED:
                raise EvaluationSendNotReservedError(details=details)
            if (
                "current_active_schedule_id" in request.model_fields_set
                and request.current_active_schedule_id != latest.id
            ):
                raise EvaluationSendScheduleChangedError(details=details)
            if not await self.repository.cancel_send_schedule(latest.id):
                raise EvaluationSendAlreadyProcessingError(details=details)
            await _sync_dispatch_state(
                self.repository,
                self.evaluation_state_service,
                dispatch.id,
                dispatch.evaluation_state,
                account.id,
            )
            await self.evaluation_state_service.sync_send_states(
                dispatch.id, account_id=account.id, cancel_reason=EvaluationCancelReason.DIRECT
            )
            await self.repository.mark_evaluation_edited(dispatch.id)
        logger.info(
            "evaluation_send_cancelled",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationSendScheduleCancelResponse(
            evaluation_id=evaluation.id,
            send_date=latest.send_date,
            send_state=EvaluationSendStatus.CANCEL,
        )

    async def list_send_schedule_logs(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> list[EvaluationSendScheduleLogItem]:
        """발송 예약 이력. 예약 줄 하나를 등록 사건과 끝난 사건으로 펼쳐 최신순으로 준다.

        등록한 사람은 등록 사건에만 넣고, 병원 담당자가 볼 수 없는 사람은 가린다.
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
                schedule, find_visible_account(schedule.account, accessible_center_ids)
            )
        ]
        # 시각이 같으면 먼저 펼친 사건이 앞이다
        return sorted(events, key=lambda event: event.occurred_at, reverse=True)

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
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        return _check_dispatch_access(dispatch, accessible_center_ids), accessible_center_ids


@dataclass(frozen=True)
class _ReviewContext:
    """확정할 검사들이 함께 쓰는 지금 값."""

    # 소분류 번호 → 검사별 상태
    states: dict[int, CheckupResultEvaluationState]
    # 소분류 번호 → 지금 분류에서 만든 예약 중인 줄
    reserved: dict[int, CheckupResultEvaluationSendSchedule]
    standards: EvaluationStandards
    seen_texts: SeenTexts


class EvaluationReviewService:
    """검사별로 확정하거나 판정을 바꾼다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        evaluation_state_service: EvaluationStateService,
        followup_service: EvaluationFollowupService,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service
        self.followup_service = followup_service

    async def review_evaluations(
        self,
        checkup_result_id: int,
        items: list[EvaluationReviewData],
        *,
        account_id: int,
        accessible_center_ids: list[int] | None,
    ) -> None:
        """보낸 검사를 모두 확정하거나 하나도 확정하지 않는다. 트랜잭션 안에서 부른다.

        - 검토 전 검사는 검토 완료가 되고, 그 등급의 안내와 추적 설정을 저장한다
        - 검토한 검사의 판정이 바뀌면 안내와 추적 설정을 새 등급의 기준으로 바꾸고 예약을 취소한다
        - AI 가 판정하지 못한 검사는 직접 분류하거나 확인불가(level None)로 닫는다. 확인불가는
          안내와 추적 설정을 만들지 않고 유소견 상태도 바꾸지 않는다. 나중에 다시 분류할 수 있다
        - 확정할 판정이 남지 않으면 유소견 상태를 확정 이후로 올린다

        거절하는 경우
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 분류가 끝나지 않음: EvaluationNotConfirmableError (409)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 확정할 수 없는 검사가 있음: EvaluationReviewRejectedError (409)
        """
        dispatch = _check_dispatch_access(
            await self.repository.find_dispatch_for_update(checkup_result_id),
            accessible_center_ids,
        )
        await self._check_confirmable(dispatch)
        evaluations = await self._find_evaluations(dispatch.id, items)
        context = await self._build_context(dispatch, items, evaluations)
        for item in items:
            evaluation = evaluations[item.evaluation_id]
            reason = _find_review_block_reason(item, evaluation, context)
            if reason is not None:
                raise EvaluationReviewRejectedError(
                    evaluation.id, evaluation.small_checkup.name, reason
                )

        request_id = str(uuid.uuid4())
        events: list[EvaluationEventData] = []
        for item in items:
            evaluation = evaluations[item.evaluation_id]
            state = context.states[evaluation.small_checkup_id]
            events += _build_review_events(item, evaluation, state, account_id)
            if item.level is not None and item.level != evaluation.level:
                await self.repository.update_evaluation_level(evaluation.id, item.level)
        levels = {
            evaluations[item.evaluation_id].small_checkup_id: item.level
            for item in items
            if item.level is not None
        }
        events += await self.followup_service.save_confirmed_settings(
            dispatch.id, levels, context.standards, account_id
        )
        await self.evaluation_state_service.mark_reviewed(
            dispatch.id,
            [evaluation.small_checkup_id for evaluation in evaluations.values()],
            account_id,
        )
        await self.evaluation_state_service.record_events(
            dispatch.id, events, request_id=request_id
        )
        changed = [
            evaluations[item.evaluation_id]
            for item in items
            if item.level != evaluations[item.evaluation_id].level
        ]
        is_cancelled = await _cancel_reserved_schedules(
            self.repository,
            dispatch.id,
            changed,
            lambda evaluation: EvaluationReviewRejectedError(
                evaluation.id,
                evaluation.small_checkup.name,
                EvaluationReviewBlockReason.SEND_RESULT_PENDING,
            ),
        )
        if is_cancelled:
            await self.evaluation_state_service.sync_send_states(
                dispatch.id,
                account_id=account_id,
                cancel_reason=EvaluationCancelReason.JUDGMENT_CHANGE,
                request_id=request_id,
            )
        if levels:
            await self._change_state(dispatch, account_id, is_cancelled=is_cancelled)
        await self.repository.mark_evaluation_edited(dispatch.id)

    async def _check_confirmable(self, dispatch: CheckupResultDispatch) -> None:
        """AI 처리가 실패한 결과에 남은 판정은 앞 분류의 것이라 받지 않는다."""
        if await is_confirmable(self.evaluation_state_service, dispatch):
            return
        raise EvaluationNotConfirmableError(
            details=[{"evaluationState": dispatch.evaluation_state}]
        )

    async def _find_evaluations(
        self, dispatch_id: int, items: list[EvaluationReviewData]
    ) -> dict[int, CheckupResultEvaluation]:
        ids = [item.evaluation_id for item in items]
        evaluations = await self.repository.find_managed_evaluations(dispatch_id, ids)
        missing = [{"evaluationId": id_} for id_ in ids if id_ not in evaluations]
        if missing:
            raise EvaluationNotFoundError(details=missing)
        return evaluations

    async def _build_context(
        self,
        dispatch: CheckupResultDispatch,
        items: list[EvaluationReviewData],
        evaluations: dict[int, CheckupResultEvaluation],
    ) -> _ReviewContext:
        center_id = dispatch.checkup_result.center_id
        return _ReviewContext(
            states=await self.evaluation_state_service.find_states(dispatch.id),
            reserved=_index_reserved(
                await self.evaluation_state_service.find_current_schedules(dispatch.id)
            ),
            standards=await self.followup_service.find_standards(
                center_id, [evaluation.small_checkup_id for evaluation in evaluations.values()]
            ),
            seen_texts=await self.followup_service.find_seen_texts(
                center_id,
                [item.current_default_text_id for item in items if item.current_default_text_id],
                [
                    item.current_center_default_text_id
                    for item in items
                    if item.current_center_default_text_id
                ],
            ),
        )

    async def _change_state(
        self, dispatch: CheckupResultDispatch, account_id: int, *, is_cancelled: bool
    ) -> None:
        """확정한 결과로 유소견 상태를 다시 정한다. 바뀔 때마다 이력을 남긴다.

        먼저 예약해 둔 검사가 있을 수 있어, 확정 이후가 되면 예약에 맞춰 한 번 더 정한다.
        """
        state = dispatch.evaluation_state
        if state not in CONFIRMED_EVALUATION_STATES:
            state = (
                EvaluationState.AI_SUCCESS
                if await self._exists_pending_judgment(dispatch.id)
                else EvaluationState.AI_CONFIRM
            )
        is_changed = state != dispatch.evaluation_state
        if is_changed:
            await self.repository.change_evaluation_state(dispatch.id, state, account_id)
        if not (is_changed or is_cancelled):
            return
        await _sync_dispatch_state(
            self.repository, self.evaluation_state_service, dispatch.id, state, account_id
        )

    async def _exists_pending_judgment(self, dispatch_id: int) -> bool:
        """판정이 있는데 검토하지 않은 검사가 남았는지. 분류 보류는 세지 않는다."""
        judged_ids = await self.repository.find_judged_small_checkup_ids(dispatch_id)
        states = await self.evaluation_state_service.find_states(dispatch_id)
        return any(
            key in judged_ids and state.review_status == EvaluationReviewStatus.PENDING
            for key, state in states.items()
        )


async def is_confirmable(
    evaluation_state_service: EvaluationStateService, dispatch: CheckupResultDispatch
) -> bool:
    """분류가 끝났는지. AI 가 모든 검사를 판정하지 못한 분류실패도 끝난 것이다."""
    return dispatch.evaluation_state in CONFIRMABLE_EVALUATION_STATES or (
        dispatch.evaluation_state == EvaluationState.AI_FAILURE
        and await evaluation_state_service.is_all_unresolved(dispatch.id)
    )


class EvaluationSettingService:
    """검사 하나의 의료진 소견과 방문 전 안내를 고친다. 트랜잭션 안에서 부른다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        evaluation_state_service: EvaluationStateService,
        followup_service: EvaluationFollowupService,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service
        self.followup_service = followup_service

    async def save_doctor_note(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        doctor_note: str | None,
        *,
        account_id: int,
        accessible_center_ids: list[int] | None,
    ) -> DoctorNoteChange:
        """의료진 소견을 덮어쓴다. 검토·발송 상태와 상관없이 쓴다. None 이면 지운다.

        거절하는 경우
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 분류가 끝나지 않았는데 판정이 없는 검사: EvaluationNotFoundError (404)
        - 검사별 상태가 없음: EvaluationStateNotReadyError (409)
        """
        dispatch, evaluation = await self._find_locked(
            checkup_result_id, evaluation_id, accessible_center_ids
        )
        details = [{"evaluationId": evaluation_id}]
        if evaluation.level is None and not await is_confirmable(
            self.evaluation_state_service, dispatch
        ):
            raise EvaluationNotFoundError(details=details)
        key = evaluation.small_checkup_id
        if key not in await self.evaluation_state_service.find_states(dispatch.id):
            raise EvaluationStateNotReadyError(details=details)
        old_note = await self.followup_service.save_doctor_note(
            dispatch.id, key, doctor_note, account_id
        )
        return DoctorNoteChange(evaluation.small_checkup.code, old_note, doctor_note)

    async def update_guide(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        data: EvaluationGuideData,
        *,
        account_id: int,
        accessible_center_ids: list[int] | None,
    ) -> None:
        """검토를 마친 검사의 안내를 고친다. 예약·발송 상태와 상관없이 고친다.

        거절하는 경우
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 고칠 수 없음: EvaluationGuideRejectedError (409)
        """
        dispatch, evaluation = await self._find_locked(
            checkup_result_id, evaluation_id, accessible_center_ids
        )
        key, level = evaluation.small_checkup_id, evaluation.level
        if level is None or level != data.current_level:
            raise EvaluationGuideRejectedError(
                evaluation_id, EvaluationGuideRejectReason.LEVEL_CHANGED
            )
        # 다시 분류하는 중에는 검토 완료 기록이 남아 있어도 안내가 곧 지워진다
        if not await is_confirmable(
            self.evaluation_state_service, dispatch
        ) or key not in await self.evaluation_state_service.find_confirmed_small_checkup_ids(
            dispatch.id
        ):
            raise EvaluationGuideRejectedError(
                evaluation_id, EvaluationGuideRejectReason.NOT_REVIEWED
            )
        guide = await self.followup_service.find_guide(dispatch.id, key)
        center_id = dispatch.checkup_result.center_id
        standards = await self.followup_service.find_standards(center_id, [key])
        reason = _find_guide_reject_reason(data, guide, key, level, standards)
        if guide is None or reason is not None:
            raise EvaluationGuideRejectedError(
                evaluation_id, reason or EvaluationGuideRejectReason.GUIDE_NOT_READY
            )
        editor = Editor(account_id, str(uuid.uuid4()))
        events = await self.followup_service.save_guide_edit(
            guide,
            GuideEdit(data.required_text, data.additional_text, data.is_center_default),
            level,
            center_id=center_id,
            standards=standards,
            editor=editor,
        )
        await self.evaluation_state_service.record_events(
            dispatch.id, events, request_id=editor.request_id
        )

    async def _find_locked(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        accessible_center_ids: list[int] | None,
    ) -> tuple[CheckupResultDispatch, CheckupResultEvaluation]:
        """진행 상태를 잠그고 판정을 읽는다.

        센터 줄도 함께 잠겨, 같은 센터의 병원 기본 문구는 한 번에 하나씩 저장된다.
        """
        dispatch = _check_dispatch_access(
            await self.repository.find_dispatch_for_update(checkup_result_id),
            accessible_center_ids,
        )
        evaluations = await self.repository.find_managed_evaluations(dispatch.id, [evaluation_id])
        if evaluation_id not in evaluations:
            raise EvaluationNotFoundError(details=[{"evaluationId": evaluation_id}])
        return dispatch, evaluations[evaluation_id]


def _find_guide_reject_reason(
    data: EvaluationGuideData,
    guide: CheckupResultEvaluationGuide | None,
    small_checkup_id: int,
    level: EvaluationLevel,
    standards: EvaluationStandards,
) -> EvaluationGuideRejectReason | None:
    """검토를 마친 검사의 안내를 고칠 수 없는 까닭. 할 수 있으면 None."""
    if guide is None:
        return EvaluationGuideRejectReason.GUIDE_NOT_READY
    # 화면은 초까지만 받는다
    if guide.updated_at.replace(microsecond=0) != data.current_guide_updated_at:
        return EvaluationGuideRejectReason.GUIDE_CHANGED
    if select_guide(small_checkup_id, level, standards.default_texts, []) is None:
        logger.error("evaluation_standard_missing", small_checkup_id=small_checkup_id, level=level)
        return EvaluationGuideRejectReason.STANDARD_MISSING
    center = latest_center_default_text(small_checkup_id, level, standards.center_default_texts)
    if data.is_center_default and data.current_center_default_text_id != (
        None if center is None else center.id
    ):
        return EvaluationGuideRejectReason.CENTER_DEFAULT_CHANGED
    return None


def _find_review_block_reason(
    item: EvaluationReviewData, evaluation: CheckupResultEvaluation, context: _ReviewContext
) -> EvaluationReviewBlockReason | None:
    """이 검사를 확정하거나 판정을 바꿀 수 없는 까닭. 할 수 있으면 None."""
    state = context.states.get(evaluation.small_checkup_id)
    if state is None:
        return EvaluationReviewBlockReason.STATE_NOT_READY
    if item.current_level != evaluation.level:
        return EvaluationReviewBlockReason.LEVEL_CHANGED
    if item.level == evaluation.level:
        if state.review_status == EvaluationReviewStatus.CONFIRMED:
            return EvaluationReviewBlockReason.ALREADY_REVIEWED
    elif item.level is None:
        return EvaluationReviewBlockReason.LEVEL_EXISTS
    elif "current_active_schedule_id" in item.provided_fields:
        reserved = context.reserved.get(evaluation.small_checkup_id)
        if item.current_active_schedule_id != (None if reserved is None else reserved.id):
            return EvaluationReviewBlockReason.SCHEDULE_CHANGED
    # 확인불가는 안내와 추적 설정을 저장하지 않는다
    if item.level is None:
        return None
    return _find_guide_block_reason(item, evaluation.small_checkup_id, item.level, context)


def _find_guide_block_reason(
    item: EvaluationReviewData,
    small_checkup_id: int,
    level: EvaluationLevel,
    context: _ReviewContext,
) -> EvaluationReviewBlockReason | None:
    """화면이 본 안내 문구가 그사이 바뀌었거나, 저장할 기준이 없는지."""
    standards, seen_texts = context.standards, context.seen_texts
    default = select_guide(small_checkup_id, level, standards.default_texts, [])
    center = latest_center_default_text(small_checkup_id, level, standards.center_default_texts)
    is_default_changed = "current_default_text_id" in item.provided_fields and is_text_changed(
        item.current_default_text_id,
        seen_texts.default_texts,
        small_checkup_id=small_checkup_id,
        level=level,
        current_text=None if default is None else default.text,
    )
    is_center_changed = (
        "current_center_default_text_id" in item.provided_fields
        and is_text_changed(
            item.current_center_default_text_id,
            seen_texts.center_default_texts,
            small_checkup_id=small_checkup_id,
            level=level,
            current_text=None if center is None else center.text,
        )
    )
    if is_default_changed or is_center_changed:
        return EvaluationReviewBlockReason.GUIDE_TEXT_CHANGED
    if not standards.has_standard(small_checkup_id, level):
        logger.error("evaluation_standard_missing", small_checkup_id=small_checkup_id, level=level)
        return EvaluationReviewBlockReason.STANDARD_MISSING
    return None


def _build_review_events(
    item: EvaluationReviewData,
    evaluation: CheckupResultEvaluation,
    state: CheckupResultEvaluationState,
    account_id: int,
) -> list[EvaluationEventData]:
    """검토와 판정 변경 이벤트. 검토하면서 판정도 바꾸면 둘 다 남긴다.

    검토 이벤트에 from_level 이 있으면(값은 None) 직접 분류했거나 확인불가로 닫은 것이다.
    """
    events = []
    is_unclassified = evaluation.level is None
    if is_unclassified or state.review_status == EvaluationReviewStatus.PENDING:
        detail: dict[str, EvaluationLevel | None] = {"level": item.level}
        if is_unclassified:
            detail["from_level"] = None
        events.append((EvaluationEventType.REVIEWED, detail))
    if not is_unclassified and item.level != evaluation.level:
        events.append(
            (
                EvaluationEventType.JUDGMENT_CHANGED,
                {"from_level": evaluation.level, "to_level": item.level},
            )
        )
    return [
        EvaluationEventData(
            event_type,
            small_checkup_id=evaluation.small_checkup_id,
            account_id=account_id,
            detail=detail,
        )
        for event_type, detail in events
    ]


@dataclass(frozen=True)
class _ScheduleContext:
    """발송일을 지정할 검사들이 함께 쓰는 지금 값. 키는 소분류 번호다."""

    states: dict[int, CheckupResultEvaluationState]
    # 지금 분류에서 만든 예약 중인 줄
    reserved: dict[int, CheckupResultEvaluationSendSchedule]
    followups: dict[int, CheckupResultEvaluationFollowup]
    # (소분류 번호, 판정 등급) → 기준 추적 주기
    cycles: dict[tuple[int, EvaluationLevel], EvaluationCycle]
    # 발송에 성공한 횟수. 다시 분류하기 전까지 더한다
    send_rounds: Counter[int]
    checkup_date: date
    today: date


class EvaluationScheduleService:
    """여러 검사의 발송일을 한 번에 지정하거나 바꾼다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        evaluation_state_service: EvaluationStateService,
        followup_service: EvaluationFollowupService,
        *,
        allows_same_day_send: bool = False,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service
        self.followup_service = followup_service
        # 운영은 내일부터 발송일을 고른다. 다른 환경은 오늘도 고른다
        self.allows_same_day_send = allows_same_day_send

    async def schedule_sends(
        self,
        checkup_result_id: int,
        items: list[EvaluationSendScheduleData],
        *,
        account_id: int,
        accessible_center_ids: list[int] | None,
        today: date,
    ) -> None:
        """보낸 검사를 모두 예약하거나 하나도 예약하지 않는다. 트랜잭션 안에서 부른다.

        - 고른 주기나 직접 지정한 날을 추적 설정에 남긴다
        - 예약 중인 줄이 있으면 취소하고 새 줄을 만든다. 끝난 줄은 이력으로 둔다
        - 유소견 상태와 검사별 상태를 다시 정한다

        예약만 남긴다. 알림톡은 발송일에 EvaluationSendService 가 메시지허브에 넣는다.

        거절하는 경우
        - 가장 이른 날보다 앞선 날: EvaluationSendDateError (400)
        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 분류가 끝나지 않음: EvaluationNotSchedulableError (409)
        - 이 결과에 없거나 판정하지 못한 검사: EvaluationNotFoundError (404)
        - 예약할 수 없는 검사가 있음: EvaluationScheduleRejectedError (409)
        """
        self._check_send_dates(items, today)
        dispatch = _check_dispatch_access(
            await self.repository.find_dispatch_for_update(checkup_result_id),
            accessible_center_ids,
        )
        _check_schedulable(dispatch)
        evaluations = await self._find_evaluations(dispatch.id, items)
        context = await self._build_context(dispatch, evaluations, today)
        for item in items:
            evaluation = evaluations[item.evaluation_id]
            reason = _find_schedule_reject_reason(item, evaluation, context)
            if reason is not None:
                raise EvaluationScheduleRejectedError(
                    evaluation.id, evaluation.small_checkup.name, reason
                )

        await _cancel_reserved_schedules(
            self.repository,
            dispatch.id,
            evaluations.values(),
            lambda evaluation: EvaluationScheduleRejectedError(
                evaluation.id,
                evaluation.small_checkup.name,
                EvaluationScheduleRejectReason.SEND_RESULT_PENDING,
            ),
        )
        events: list[EvaluationEventData] = []
        for item in items:
            key = evaluations[item.evaluation_id].small_checkup_id
            followup = context.followups[key]
            events += await self.followup_service.save_schedule_choice(
                followup,
                ScheduleChoice(item.send_date, item.cycle_months),
                context.cycles[key, item.current_level].cycle_months,
                account_id,
            )
            await self.repository.create_send_schedule(
                CheckupResultEvaluationSendSchedule(
                    dispatch_id=dispatch.id,
                    small_checkup_id=key,
                    account_id=account_id,
                    send_date=item.send_date,
                    level=item.current_level,
                    cycle_months=followup.cycle_months,
                    lead_days=followup.lead_days,
                    send_date_source=get_send_date_source(
                        followup.cycle_source, followup.custom_send_date
                    ),
                    planned_send_round=context.send_rounds[key] + 1,
                )
            )
        request_id = str(uuid.uuid4())
        await self.evaluation_state_service.record_events(
            dispatch.id, events, request_id=request_id
        )
        await _sync_dispatch_state(
            self.repository,
            self.evaluation_state_service,
            dispatch.id,
            dispatch.evaluation_state,
            account_id,
        )
        await self.evaluation_state_service.sync_send_states(
            dispatch.id, account_id=account_id, request_id=request_id
        )
        await self.repository.mark_evaluation_edited(dispatch.id)

    def _check_send_dates(self, items: list[EvaluationSendScheduleData], today: date) -> None:
        earliest = get_earliest_send_date(today, allows_same_day=self.allows_same_day_send)
        invalid = [
            {"evaluationId": item.evaluation_id, "earliestSendDate": earliest.isoformat()}
            for item in items
            if item.send_date < earliest
        ]
        if invalid:
            raise EvaluationSendDateError(details=invalid)

    async def _find_evaluations(
        self, dispatch_id: int, items: list[EvaluationSendScheduleData]
    ) -> dict[int, CheckupResultEvaluation]:
        ids = [item.evaluation_id for item in items]
        evaluations = {
            key: evaluation
            for key, evaluation in (
                await self.repository.find_managed_evaluations(dispatch_id, ids)
            ).items()
            if evaluation.level is not None
        }
        missing = [{"evaluationId": id_} for id_ in ids if id_ not in evaluations]
        if missing:
            raise EvaluationNotFoundError(details=missing)
        return evaluations

    async def _build_context(
        self,
        dispatch: CheckupResultDispatch,
        evaluations: dict[int, CheckupResultEvaluation],
        today: date,
    ) -> _ScheduleContext:
        return _ScheduleContext(
            states=await self.evaluation_state_service.find_states(dispatch.id),
            reserved=_index_reserved(
                await self.evaluation_state_service.find_current_schedules(dispatch.id)
            ),
            followups=await self.followup_service.find_followups(dispatch.id),
            cycles=await self.followup_service.find_cycles(
                [evaluation.small_checkup_id for evaluation in evaluations.values()]
            ),
            send_rounds=Counter(
                schedule.small_checkup_id
                for schedule in await self.repository.find_send_schedules([dispatch.id])
                if schedule.status == EvaluationSendStatus.SUCCESS
            ),
            checkup_date=to_kst(dispatch.checkup_result.checkup_date).date(),
            today=today,
        )


def _find_schedule_reject_reason(
    item: EvaluationSendScheduleData,
    evaluation: CheckupResultEvaluation,
    context: _ScheduleContext,
) -> EvaluationScheduleRejectReason | None:
    """이 검사의 발송일을 지정할 수 없는 까닭. 할 수 있으면 None."""
    key = evaluation.small_checkup_id
    state = context.states.get(key)
    if state is None:
        return EvaluationScheduleRejectReason.STATE_NOT_READY
    if state.review_status != EvaluationReviewStatus.CONFIRMED:
        return EvaluationScheduleRejectReason.NOT_REVIEWED
    if state.send_status != item.current_send_status:
        return EvaluationScheduleRejectReason.SEND_STATUS_CHANGED
    if state.send_status == EvaluationItemSendStatus.SENT and state.sent_level == evaluation.level:
        return EvaluationScheduleRejectReason.ALREADY_SENT
    if item.current_level != evaluation.level:
        return EvaluationScheduleRejectReason.LEVEL_CHANGED
    reserved = context.reserved.get(key)
    if item.current_active_schedule_id != (None if reserved is None else reserved.id):
        return EvaluationScheduleRejectReason.SCHEDULE_CHANGED
    followup = context.followups.get(key)
    # 응답의 시각은 초 단위라 화면이 본 값에 그 아래가 없다
    if (
        followup is None
        or followup.updated_at.replace(microsecond=0) != item.current_followup_updated_at
    ):
        return EvaluationScheduleRejectReason.FOLLOWUP_CHANGED
    default = context.cycles.get((key, item.current_level))
    if default is None:
        logger.error("evaluation_standard_missing", small_checkup_id=key, level=item.current_level)
        return EvaluationScheduleRejectReason.STANDARD_MISSING
    return find_cycle_reject_reason(
        ScheduleChoice(item.send_date, item.cycle_months),
        default.cycle_months,
        checkup_date=context.checkup_date,
        today=context.today,
    )


class EvaluationReservationService:
    """다시 분류하는 결과의 발송 예약. 모두 진행 상태를 잠근 트랜잭션 안에서 부른다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        evaluation_state_service: EvaluationStateService,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service

    async def exists_unconfirmed_send(self, dispatch_id: int) -> bool:
        """이미 나갔을 수 있어 발송 결과를 기다리는 예약이 있는지."""
        return await self.repository.exists_claimed_send_schedule(dispatch_id)

    async def find_cancellable_schedule_ids(self, dispatch_id: int) -> list[int]:
        """검사마다 가장 나중 줄 가운데 아직 보내지 않아 취소할 수 있는 예약."""
        latest = latest_send_schedules(await self.repository.find_send_schedules([dispatch_id]))
        return [
            schedule.id
            for schedule in latest.values()
            if schedule.status == EvaluationSendStatus.RESERVED
        ]

    async def cancel_outdated_schedules(
        self, dispatch_id: int, schedule_ids: list[int], account_id: int | None
    ) -> None:
        """앞 판정으로 잡은 예약을 취소하고 검사별 상태와 이벤트에 남긴다.

        메시지허브에 넣으려고 이미 집은 예약은 나갔을 수 있어 그대로 둔다.
        검사별 상태를 되돌리거나 분류 이벤트를 남기기 전에 부른다. 그 뒤에는 앞 분류의 예약으로
        봐서 취소 이벤트가 남지 않는다.
        """
        cancelled = [
            schedule_id
            for schedule_id in schedule_ids
            if await self.repository.cancel_send_schedule(schedule_id)
        ]
        if not cancelled:
            return
        await self.evaluation_state_service.sync_send_states(
            dispatch_id, account_id=account_id, cancel_reason=EvaluationCancelReason.RECLASSIFY
        )
        logger.info(
            "evaluation_send_cancelled_by_reclassify",
            dispatch_id=dispatch_id,
            schedule_ids=cancelled,
        )

    async def derive_current_state(self, dispatch_id: int) -> EvaluationState:
        """모든 검사를 검토한 결과의 유소견 상태. 지금 분류에서 만든 예약만 본다."""
        schedules = await self.evaluation_state_service.find_current_schedules(dispatch_id)
        return derive_evaluation_state(latest_send_schedules(schedules))


class EvaluationSendService:
    """유소견 안내 알림톡 발송 작업. 사용자 요청이 아니라 서버가 정해진 간격으로 부른다."""

    def __init__(
        self,
        repository: EvaluationRepository,
        evaluation_state_service: EvaluationStateService,
        msghub_client: MsgHubClient,
        *,
        environment: str,
        adoc_web_url: str | None,
        send_time: time,
    ) -> None:
        self.repository = repository
        self.evaluation_state_service = evaluation_state_service
        self.msghub_client = msghub_client
        # 알림톡 키에 넣는다. 개발과 운영이 같은 msg_hub 를 써서 번호만으로는 겹친다
        self.environment = environment
        self.adoc_web_url = adoc_web_url
        # 발송일에 처음 넣는 시각 (KST)
        self.send_time = send_time

    async def run_cycle(self, now: datetime) -> None:
        """발송 작업 한 바퀴. 한 단계가 실패해도 다음 단계를 이어서 한다."""
        steps: tuple[Callable[[datetime], Awaitable[None]], ...] = (
            self.confirm_claimed_schedules,
            self.read_send_results,
            self.expire_schedules,
            self.register_due_schedules,
        )
        for step in steps:
            try:
                await step(now)
            except Exception:
                logger.opt(exception=True).error("evaluation_send_step_failed", step=step.__name__)

    async def register_due_schedules(self, now: datetime) -> None:
        """넣는 시각이면 발송일이 된 예약을 하나씩 메시지허브에 넣는다.

        예약마다 한 번만 넣는다. 서버가 꺼져 있었거나 아직 보낼 수 없어 넣지 않은 예약은 발송일을
        포함해 3일 동안, 하루 세 번 다시 본다. 한 건의 실패가 다른 건을 막지 않는다.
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
                await self._register_schedule(schedule, template_code)
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_register_failed", schedule_id=schedule.id
                )

    async def _register_schedule(
        self, schedule: CheckupResultEvaluationSendSchedule, template_code: str | None
    ) -> None:
        """예약 하나를 집어 메시지허브에 넣는다. 이름·전화번호는 지금 값을 쓴다.

        넣다가 오류가 나면 들어갔는지 알 수 없어 집은 채로 둔다. 다음 바퀴에 확인한다.
        """
        claimed = await self._claim_schedule(schedule, template_code)
        if claimed is None or template_code is None:
            return
        client_key = alimtalk_client_key(self.environment, claimed.id)
        registered_at = datetime.now(UTC)
        try:
            await self.msghub_client.register(
                MsgHubMessage(
                    client_key=client_key,
                    template_code=template_code,
                    phone=claimed.dispatch.target_phone,
                    kv=build_alimtalk_kv(claimed, self.adoc_web_url),
                    req_date=registered_at,
                )
            )
        except MsgHubRequestError:
            logger.warning("evaluation_alimtalk_register_unconfirmed", client_key=client_key)
            return
        await self.repository.mark_send_schedule_registered(claimed.id, registered_at)

    async def _claim_schedule(
        self, schedule: CheckupResultEvaluationSendSchedule, template_code: str | None
    ) -> CheckupResultEvaluationSendSchedule | None:
        """진행 상태를 잠그고 보낼 수 있는지 본 뒤 집는다. 넣을 예약이 아니면 None.

        - 다른 서버가 먼저 집었거나 그사이 취소됨: 아무것도 하지 않는다
        - 정보제공동의가 아님: 발송취소
        - 아직 보낼 수 없음: 예약 그대로 둔다. 다음 넣는 시각에 다시 본다
        - 템플릿이 없음: 발송실패
        """
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_for_update(
                schedule.dispatch.checkup_result_id
            )
            current = await self.repository.get_send_schedule(schedule.id)
            if (
                dispatch is None
                or current.status != EvaluationSendStatus.RESERVED
                or current.claimed_at is not None
            ):
                return None
            if not dispatch.is_third_party:
                await self._finish_locked(dispatch, current, EvaluationSendStatus.CANCEL)
                return None
            if not await self._is_sendable(dispatch, current):
                logger.warning("evaluation_send_not_sendable", schedule_id=current.id)
                return None
            if not template_code:
                await self._finish_locked(
                    dispatch, current, EvaluationSendStatus.FAIL, _FAIL_REASON_NO_TEMPLATE
                )
                return None
            await self.repository.claim_send_schedule(current.id, datetime.now(UTC), template_code)
            return current

    async def _is_sendable(
        self, dispatch: CheckupResultDispatch, schedule: CheckupResultEvaluationSendSchedule
    ) -> bool:
        """예약한 때의 판정 그대로 보낼 수 있는지.

        분류 중이 아니고, 지금 분류에서 만든 그 검사의 가장 나중 예약이고, 예약한 때와 판정이 같고,
        검토 완료여야 한다.
        """
        if schedule.level is None or dispatch.evaluation_state in CLASSIFYING_EVALUATION_STATES:
            return False
        small_checkup_id = schedule.small_checkup_id
        latest = latest_send_schedules(
            await self.evaluation_state_service.find_current_schedules(dispatch.id)
        ).get(small_checkup_id)
        if latest is None or latest.id != schedule.id:
            return False
        level = await self.repository.find_evaluation_level(dispatch.id, small_checkup_id)
        if level != schedule.level:
            return False
        return small_checkup_id in (
            await self.evaluation_state_service.find_confirmed_small_checkup_ids(dispatch.id)
        )

    async def confirm_claimed_schedules(self, now: datetime) -> None:
        """집었는데 들어갔는지 모르는 예약을 메시지허브에서 찾아본다.

        있으면 넣은 것으로 남기고 결과를 기다린다. 없으면 발송실패다.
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
            logger.warning("evaluation_send_confirm_failed", client_keys=list(schedules))
            return
        for client_key, schedule in schedules.items():
            try:
                if client_key in registered:
                    await self.repository.mark_send_schedule_registered(
                        schedule.id, schedule.claimed_at or now
                    )
                else:
                    await self._finish_schedule(
                        schedule, EvaluationSendStatus.FAIL, _FAIL_REASON_NOT_REGISTERED
                    )
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_confirm_failed", client_keys=[client_key]
                )

    async def read_send_results(self, _now: datetime) -> None:
        """메시지허브에 넣은 예약의 결과를 읽어 발송성공·발송실패로 끝낸다.

        결과 코드 10000 은 성공, 그 밖은 실패다. 결과가 아직 없으면 발송예약으로 둔다.
        메시지허브를 읽지 못하면 다음 바퀴에 다시 읽는다.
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
            logger.warning("evaluation_send_result_read_failed", client_keys=list(schedules))
            return
        for client_key, done_code in results.items():
            is_success = done_code == SUCCESS_CODE
            try:
                await self._finish_schedule(
                    schedules[client_key],
                    EvaluationSendStatus.SUCCESS if is_success else EvaluationSendStatus.FAIL,
                    None if is_success else f"발송 결과 실패 ({done_code})",
                )
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_result_failed", client_keys=[client_key]
                )

    async def expire_schedules(self, now: datetime) -> None:
        """발송일을 포함해 3일째 마지막 시각까지 넣지 않은 예약을 발송실패로 끝낸다."""
        if not self.msghub_client.enabled:
            return
        schedules = await self.repository.find_expired_send_schedules(
            oldest_send_date(now, self.send_time)
        )
        for schedule in schedules:
            try:
                await self._expire_schedule(schedule)
            except Exception:
                logger.opt(exception=True).error(
                    "evaluation_send_expire_failed", schedule_id=schedule.id
                )

    async def _expire_schedule(self, schedule: CheckupResultEvaluationSendSchedule) -> None:
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_for_update(
                schedule.dispatch.checkup_result_id
            )
            current = await self.repository.get_send_schedule(schedule.id)
            # 그사이 다른 서버가 집은 예약은 나갔을 수 있다
            if dispatch is None or current.claimed_at is not None:
                return
            await self._finish_locked(
                dispatch, current, EvaluationSendStatus.FAIL, _FAIL_REASON_EXPIRED
            )
        logger.error("evaluation_send_expired", schedule_id=schedule.id)

    def _by_client_key(
        self, schedules: list[CheckupResultEvaluationSendSchedule]
    ) -> dict[str, CheckupResultEvaluationSendSchedule]:
        return {
            alimtalk_client_key(self.environment, schedule.id): schedule for schedule in schedules
        }

    async def _finish_schedule(
        self,
        schedule: CheckupResultEvaluationSendSchedule,
        status: EvaluationSendStatus,
        fail_reason: str | None = None,
    ) -> None:
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_for_update(
                schedule.dispatch.checkup_result_id
            )
            if dispatch is not None:
                await self._finish_locked(dispatch, schedule, status, fail_reason)

    async def _finish_locked(
        self,
        dispatch: CheckupResultDispatch,
        schedule: CheckupResultEvaluationSendSchedule,
        status: EvaluationSendStatus,
        fail_reason: str | None = None,
    ) -> None:
        """예약 줄을 끝내고 유소견 상태와 검사별 상태·이벤트를 시스템 처리로 맞춘다.

        진행 상태를 잠근 트랜잭션 안에서 부른다. 유소견 수정 시각은 그대로다.
        """
        if not await self.repository.finish_send_schedule(schedule.id, status, fail_reason):
            return
        await _sync_dispatch_state(
            self.repository,
            self.evaluation_state_service,
            dispatch.id,
            dispatch.evaluation_state,
            None,
        )
        await self.evaluation_state_service.sync_send_states(
            dispatch.id, account_id=None, finished=schedule
        )
        logger.info(
            "evaluation_send_finished",
            schedule_id=schedule.id,
            status=status,
            fail_reason=fail_reason,
        )


def _check_dispatch_access(
    dispatch: CheckupResultDispatch | None, accessible_center_ids: list[int] | None
) -> CheckupResultDispatch:
    """없으면 404, 다룰 수 없는 센터면 403. 다룰 수 있는 센터 번호는 관리자면 None 이다."""
    if dispatch is None:
        raise CheckupResultNotFoundError()
    if (
        accessible_center_ids is not None
        and dispatch.checkup_result.center_id not in accessible_center_ids
    ):
        raise CheckupResultAccessDeniedError()
    return dispatch


def _check_schedulable(dispatch: CheckupResultDispatch) -> None:
    if dispatch.evaluation_state not in CONFIRMABLE_EVALUATION_STATES:
        raise EvaluationNotSchedulableError(
            details=[{"evaluationState": dispatch.evaluation_state}]
        )


def _index_reserved(
    schedules: Iterable[CheckupResultEvaluationSendSchedule],
) -> dict[int, CheckupResultEvaluationSendSchedule]:
    """소분류 번호 → 예약 중인 줄."""
    return {
        schedule.small_checkup_id: schedule
        for schedule in schedules
        if schedule.status == EvaluationSendStatus.RESERVED
    }


async def _cancel_reserved_schedules(
    repository: EvaluationRepository,
    dispatch_id: int,
    evaluations: Iterable[CheckupResultEvaluation],
    build_claimed_error: Callable[[CheckupResultEvaluation], ApiError],
) -> bool:
    """이 검사들의 예약을 취소하고, 취소한 것이 있는지 돌려준다.

    메시지허브에 넣으려고 집은 예약은 이미 나갔을 수 있다. 다시 분류하기 전의 것이라도 하나
    있으면 거절해 모두 되돌린다.
    """
    by_checkup = {evaluation.small_checkup_id: evaluation for evaluation in evaluations}
    targets = [
        schedule
        for schedule in await repository.find_send_schedules([dispatch_id])
        if schedule.small_checkup_id in by_checkup
        and schedule.status == EvaluationSendStatus.RESERVED
    ]
    for schedule in targets:
        if not await repository.cancel_send_schedule(schedule.id):
            raise build_claimed_error(by_checkup[schedule.small_checkup_id])
    return bool(targets)


async def _sync_dispatch_state(
    repository: EvaluationRepository,
    evaluation_state_service: EvaluationStateService,
    dispatch_id: int,
    state: EvaluationState,
    account_id: int | None,
) -> None:
    """지금 분류의 예약으로 확정 이후의 유소견 상태를 다시 정한다. 바뀌면 이력을 남긴다.

    검토할 판정이 남은 결과는 예약해도 그대로 둔다. 변경자 None 은 시스템이다.
    """
    if state not in CONFIRMED_EVALUATION_STATES:
        return
    schedules = await evaluation_state_service.find_current_schedules(dispatch_id)
    send_state = derive_evaluation_state(latest_send_schedules(schedules))
    if send_state != state:
        await repository.change_evaluation_state(dispatch_id, send_state, account_id)


def alimtalk_client_key(environment: str, schedule_id: int) -> str:
    """알림톡 키. 예약 줄 하나에 하나다. 메시지허브의 PK 라 같은 예약이 두 번 들어가지 않는다.

    같은 메시지허브를 쓰는 다른 서비스도 evs-<환경>-<번호> 를 쓴다. 겹치면 그쪽 발송 결과를 우리
    예약의 결과로 읽으므로 앞에 이 서비스를 뜻하는 pw1 을 붙인다.
    """
    return f"pw1-evs-{environment}-{schedule_id}"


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


def find_visible_account(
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
                EvaluationRegistrant(id=registrant.id, name=registrant.name) if registrant else None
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


class AlimtalkGuide(NamedTuple):
    """판정으로 정하는 알림톡 문구."""

    # 검사 구분
    guide_type: str
    # 방문 전 준비 안내
    preparation: str


def get_alimtalk_guide(level: EvaluationLevel) -> AlimtalkGuide:
    if level == EvaluationLevel.LOW:
        return AlimtalkGuide("정기검사", "다음 정기 검진 때 함께 확인해요")
    return AlimtalkGuide("추적검사", "병원의 검사 준비 안내가 있어요. 보고서에서 꼭 확인해 주세요")


def build_alimtalk_kv(
    schedule: CheckupResultEvaluationSendSchedule, adoc_web_url: str | None
) -> dict[str, str]:
    """알림톡 치환 값. 키는 템플릿의 #{...} 와 같다.

    검사 구분과 준비 안내는 예약한 때의 판정으로 정한다. 링크는 언제나 병원 상세 페이지다.
    템플릿이 https:// 를 직접 붙이고 버튼이 & 로 utm 을 이어 붙여서, 스킴을 빼고 끝에 ? 를 둔다.
    """
    checkup_result = schedule.dispatch.checkup_result
    center = checkup_result.center
    host = (adoc_web_url or "").split("://", 1)[-1].rstrip("/")
    guide = get_alimtalk_guide(schedule.level)
    return {
        "name": checkup_result.target_name,
        "confirm_date": to_kst(checkup_result.checkup_date).date().isoformat(),
        "center_name": center.name_kor,
        "center_tel": center.tel,
        "evaluation_checkup": schedule.small_checkup.name,
        "hospital_additional_list": f"{host}/hospital/list/{center.code}?",
        "guide_type": guide.guide_type,
        "preparation": guide.preparation,
    }
