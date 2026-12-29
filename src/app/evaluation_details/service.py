"""유소견 상세. 검사마다 판정, 검토·발송 상태, 안내, 추적 설정을 모아 보여 준다."""

from dataclasses import dataclass
from datetime import date, datetime

from loguru import logger
from tortoise.transactions import in_transaction

from app.access_logs.schemas import AccessEntry
from app.access_logs.service import AccessLogService
from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    Account,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    SmallCheckup,
    SmallCheckupCriteria,
)
from app.enums.access_logs import AccessAction
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationItemSendStatus,
    EvaluationLevel,
    EvaluationReviewStatus,
    EvaluationSendStatus,
    EvaluationState,
)
from app.evaluation_details.exceptions import (
    CheckupResultAccessDeniedError,
    CheckupResultNotFoundError,
    EvaluationNotFoundError,
    EvaluationNotReviewedError,
)
from app.evaluation_details.repository import EvaluationDetailRepository
from app.evaluation_details.schemas import (
    EvaluationAlimtalkPreviewResponse,
    EvaluationChanger,
    EvaluationCyclePreset,
    EvaluationDetailItem,
    EvaluationDetailResponse,
    EvaluationDoctorNoteRequest,
    EvaluationDoctorNoteResponse,
    EvaluationFollowup,
    EvaluationFromTodayPreset,
    EvaluationGuide,
    EvaluationGuideRequest,
    EvaluationGuideResponse,
    EvaluationItemCategory,
    EvaluationLatestStateChange,
    EvaluationPatient,
    EvaluationReviewItem,
    EvaluationReviewRequest,
    EvaluationReviewResponse,
    EvaluationSendDatePresets,
    EvaluationSendScheduleItem,
    EvaluationSendScheduleRequest,
    EvaluationSendScheduleResponse,
)
from app.evaluation_followups.service import (
    EvaluationFollowupService,
    EvaluationStandards,
    find_schedule_block_reason,
    get_cycle_preset,
    get_earliest_send_date,
    get_from_today_presets,
    get_visit_date,
    latest_center_default_text,
    plan_send_date,
    select_guide,
)
from app.evaluation_states.service import EvaluationStateService, ItemStatus, derive_patient_status
from app.evaluations.schemas import (
    DoctorNoteChange,
    EvaluationGuideData,
    EvaluationReviewData,
    EvaluationSendScheduleData,
)
from app.evaluations.service import (
    CONFIRMABLE_EVALUATION_STATES,
    EvaluationReviewService,
    EvaluationScheduleService,
    EvaluationSettingService,
    find_visible_account,
    get_alimtalk_guide,
    is_confirmable,
)
from app.lib.normal_ranges import get_normal_range
from app.lib.timezones import KST, to_kst

# 발송일 선택지로 보이는 추적 주기(개월)
_PRESET_CYCLE_MONTHS = (3, 6, 9, 12)


@dataclass(frozen=True)
class _Context:
    """검사들이 함께 쓰는 값."""

    dispatch: CheckupResultDispatch
    checkup_date: date
    today: date
    earliest_send_date: date
    # 관리자는 None
    accessible_center_ids: list[int] | None
    standards: EvaluationStandards


@dataclass(frozen=True)
class _ItemRows:
    """검사 하나에 딸린 줄들."""

    state: CheckupResultEvaluationState | None
    guide: CheckupResultEvaluationGuide | None
    followup: CheckupResultEvaluationFollowup | None
    doctor_note: str | None
    criteria: SmallCheckupCriteria | None
    # 지금 분류에서 만든 가장 나중 예약
    schedule: CheckupResultEvaluationSendSchedule | None
    is_claimed: bool


class EvaluationDetailService:
    def __init__(
        self,
        repository: EvaluationDetailRepository,
        center_service: CheckupCenterService,
        access_log_service: AccessLogService,
        evaluation_state_service: EvaluationStateService,
        followup_service: EvaluationFollowupService,
        review_service: EvaluationReviewService,
        schedule_service: EvaluationScheduleService,
        setting_service: EvaluationSettingService,
        audit_service: AuditLogService,
        *,
        allows_same_day_send: bool = False,
    ) -> None:
        self.repository = repository
        self.center_service = center_service
        self.access_log_service = access_log_service
        self.evaluation_state_service = evaluation_state_service
        self.followup_service = followup_service
        self.review_service = review_service
        self.schedule_service = schedule_service
        self.setting_service = setting_service
        self.audit_service = audit_service
        # 운영은 내일부터 발송일을 고른다. 다른 환경은 오늘도 고른다
        self.allows_same_day_send = allows_same_day_send

    async def get_evaluations(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> EvaluationDetailResponse:
        """유소견 상세. 볼 때마다 열람 기록에 VIEW 를 남긴다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 관리자가 열람 사유를 적지 않음: AccessReasonRequiredError (403)
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        # 읽는 도중에 다시 분류해도 판정과 상태·설정이 같은 시점의 값이 되게 한다
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_dispatch(checkup_result_id, accessible_center_ids)
            response = await self._build_detail(dispatch, accessible_center_ids)
        await self._record_view(checkup_result_id, account, client)
        return response

    async def review_evaluations(
        self, checkup_result_id: int, request: EvaluationReviewRequest, account: CurrentAccount
    ) -> EvaluationReviewResponse:
        """검사들을 확정하거나 판정을 바꾸고, 바뀐 검사를 상세와 같은 모양으로 준다.

        하나라도 확정할 수 없으면 아무것도 저장하지 않는다. 거절하는 경우는
        EvaluationReviewService.review_evaluations 와 같다.
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        async with in_transaction(DEFAULT_CONNECTION):
            await self.review_service.review_evaluations(
                checkup_result_id,
                [_to_review_data(item) for item in request.items],
                account_id=account.id,
                accessible_center_ids=accessible_center_ids,
            )
            reviewed_ids = {item.evaluation_id for item in request.items}
            items = await self._build_changed_items(
                checkup_result_id, reviewed_ids, accessible_center_ids, datetime.now(KST).date()
            )
        logger.info(
            "evaluation_reviewed",
            checkup_result_id=checkup_result_id,
            evaluation_ids=sorted(reviewed_ids),
            account_id=account.id,
        )
        return EvaluationReviewResponse(items=items)

    async def schedule_sends(
        self,
        checkup_result_id: int,
        request: EvaluationSendScheduleRequest,
        account: CurrentAccount,
    ) -> EvaluationSendScheduleResponse:
        """검사들의 발송일을 지정하고, 그 검사를 상세와 같은 모양으로 준다.

        하나라도 예약할 수 없으면 아무것도 저장하지 않는다. 거절하는 경우는
        EvaluationScheduleService.schedule_sends 와 같다.
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        today = datetime.now(KST).date()
        async with in_transaction(DEFAULT_CONNECTION):
            await self.schedule_service.schedule_sends(
                checkup_result_id,
                [_to_schedule_data(item) for item in request.items],
                account_id=account.id,
                accessible_center_ids=accessible_center_ids,
                today=today,
            )
            scheduled_ids = {item.evaluation_id for item in request.items}
            items = await self._build_changed_items(
                checkup_result_id, scheduled_ids, accessible_center_ids, today
            )
        logger.info(
            "evaluation_send_scheduled",
            checkup_result_id=checkup_result_id,
            evaluation_ids=sorted(scheduled_ids),
            account_id=account.id,
        )
        return EvaluationSendScheduleResponse(items=items)

    async def save_doctor_note(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        request: EvaluationDoctorNoteRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> EvaluationDoctorNoteResponse:
        """검사 하나의 의료진 소견을 덮어쓴다. 바뀌었으면 감사 기록을 같은 트랜잭션에 남긴다.

        거절하는 경우는 EvaluationSettingService.save_doctor_note 와 같다.
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        async with in_transaction(DEFAULT_CONNECTION):
            change = await self.setting_service.save_doctor_note(
                checkup_result_id,
                evaluation_id,
                request.doctor_note,
                account_id=account.id,
                accessible_center_ids=accessible_center_ids,
            )
            if change.old_note != change.new_note:
                await self._record_doctor_note(checkup_result_id, change, account, client)
        logger.info(
            "evaluation_doctor_note_saved",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationDoctorNoteResponse(
            evaluation_id=evaluation_id, doctor_note=change.new_note
        )

    async def update_guide(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        request: EvaluationGuideRequest,
        account: CurrentAccount,
    ) -> EvaluationGuideResponse:
        """검사 하나의 방문 전 안내를 고치고, 그 검사를 상세와 같은 모양으로 준다.

        거절하는 경우는 EvaluationSettingService.update_guide 와 같다.
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        async with in_transaction(DEFAULT_CONNECTION):
            await self.setting_service.update_guide(
                checkup_result_id,
                evaluation_id,
                _to_guide_data(request),
                account_id=account.id,
                accessible_center_ids=accessible_center_ids,
            )
            [item] = await self._build_changed_items(
                checkup_result_id, {evaluation_id}, accessible_center_ids, datetime.now(KST).date()
            )
        logger.info(
            "evaluation_guide_updated",
            checkup_result_id=checkup_result_id,
            evaluation_id=evaluation_id,
            account_id=account.id,
        )
        return EvaluationGuideResponse(item=item)

    async def get_alimtalk_preview(
        self,
        checkup_result_id: int,
        evaluation_id: int,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> EvaluationAlimtalkPreviewResponse:
        """확정한 판정으로 만든 알림톡. 보내지 않는다.

        수검자 이름과 검사 이름이 들어 있어 상세처럼 열람 기록에 VIEW 를 남긴다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: CheckupResultAccessDeniedError (403)
        - 이 결과에 없는 판정: EvaluationNotFoundError (404)
        - 분류나 검토가 끝나지 않았거나 확인불가: EvaluationNotReviewedError (409)
        - 관리자가 열람 사유를 적지 않음: AccessReasonRequiredError (403)
        """
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        details = [{"evaluationId": evaluation_id}]
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_dispatch(checkup_result_id, accessible_center_ids)
            if not await is_confirmable(self.evaluation_state_service, dispatch):
                raise EvaluationNotReviewedError(details=details)
            evaluations = await self.repository.find_managed_evaluations(dispatch.id)
            evaluation = next((row for row in evaluations if row.id == evaluation_id), None)
            if evaluation is None:
                raise EvaluationNotFoundError(details=details)
            confirmed_ids = await self.evaluation_state_service.find_confirmed_small_checkup_ids(
                dispatch.id
            )
        if evaluation.level is None or evaluation.small_checkup_id not in confirmed_ids:
            raise EvaluationNotReviewedError(details=details)
        await self._record_view(checkup_result_id, account, client)
        return _to_alimtalk_preview(dispatch, evaluation.small_checkup.name, evaluation.level)

    async def _record_view(
        self, checkup_result_id: int, account: CurrentAccount, client: ClientInfo
    ) -> None:
        await self.access_log_service.record(
            AccessEntry(
                action=AccessAction.VIEW,
                account=account,
                checkup_result_id=checkup_result_id,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _record_doctor_note(
        self,
        checkup_result_id: int,
        change: DoctorNoteChange,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> None:
        """소견 글은 건강정보라 넣지 않고, 어느 검사에 소견이 있었는지만 남긴다."""
        await self.audit_service.record(
            AuditEntry(
                action=AuditAction.EVALUATION_DOCTOR_NOTE_UPDATED,
                actor=account_actor(account),
                target_type=AuditTargetType.CHECKUP_RESULT,
                target_id=str(checkup_result_id),
                before_value={
                    "small_checkup_code": change.small_checkup_code,
                    "has_doctor_note": change.old_note is not None,
                },
                after_value={
                    "small_checkup_code": change.small_checkup_code,
                    "has_doctor_note": change.new_note is not None,
                },
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _build_changed_items(
        self,
        checkup_result_id: int,
        evaluation_ids: set[int],
        accessible_center_ids: list[int] | None,
        today: date,
    ) -> list[EvaluationDetailItem]:
        """방금 바꾼 검사들. 바꾼 트랜잭션 안에서 부른다.

        잠금을 풀고 읽으면 뒤이은 요청이 바꾼 값이 이 응답에 섞인다.
        """
        dispatch = await self._find_dispatch(checkup_result_id, accessible_center_ids)
        evaluations = await self.repository.find_managed_evaluations(dispatch.id)
        return await self._build_items(
            dispatch,
            [evaluation for evaluation in evaluations if evaluation.id in evaluation_ids],
            accessible_center_ids,
            to_kst(dispatch.checkup_result.checkup_date).date(),
            today,
        )

    async def _find_dispatch(
        self, checkup_result_id: int, accessible_center_ids: list[int] | None
    ) -> CheckupResultDispatch:
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise CheckupResultNotFoundError()
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise CheckupResultAccessDeniedError()
        return dispatch

    async def _build_detail(
        self, dispatch: CheckupResultDispatch, accessible_center_ids: list[int] | None
    ) -> EvaluationDetailResponse:
        today = datetime.now(KST).date()
        checkup_date = to_kst(dispatch.checkup_result.checkup_date).date()
        is_all_unresolved = (
            dispatch.evaluation_state == EvaluationState.AI_FAILURE
            and await self.evaluation_state_service.is_all_unresolved(dispatch.id)
        )
        # AI 처리에 실패한 결과에 남은 판정은 지금 검사값으로 낸 것이 아니라 보이지 않는다
        is_readable = (
            dispatch.evaluation_state in CONFIRMABLE_EVALUATION_STATES or is_all_unresolved
        )
        evaluations = (
            await self.repository.find_managed_evaluations(dispatch.id) if is_readable else []
        )
        items = await self._build_items(
            dispatch, evaluations, accessible_center_ids, checkup_date, today
        )
        last_log = await self.repository.find_latest_state_log(dispatch.id)
        # 결과등록은 AI 에 보내기 전이라 판정할 검사가 있는지 보지 않는다
        has_no_targets = dispatch.evaluation_state in (
            EvaluationState.AI_PROCESSING,
            EvaluationState.AI_FAILURE,
        ) and not await self.repository.exists_target_detail(dispatch.checkup_result_id)
        status = derive_patient_status(
            dispatch.evaluation_state,
            [
                ItemStatus(item.review_status, item.send_status or EvaluationItemSendStatus.NONE)
                for item in items
                if item.level is not None and item.review_status is not None
            ],
            has_unclassified=any(
                item.level is None and item.review_status != EvaluationReviewStatus.CONFIRMED
                for item in items
            ),
            is_all_unresolved=is_all_unresolved and any(item.level is None for item in items),
            has_no_targets=has_no_targets,
        )
        return EvaluationDetailResponse(
            patient=_to_patient(dispatch, checkup_date, today),
            patient_state=status.state,
            latest_state_change=(
                None
                if last_log is None
                else EvaluationLatestStateChange(created_at=last_log.created_at)
            ),
            items=items,
        )

    async def _build_items(
        self,
        dispatch: CheckupResultDispatch,
        evaluations: list[CheckupResultEvaluation],
        accessible_center_ids: list[int] | None,
        checkup_date: date,
        today: date,
    ) -> list[EvaluationDetailItem]:
        if not evaluations:
            return []
        ids = [evaluation.small_checkup_id for evaluation in evaluations]
        checkup_result = dispatch.checkup_result
        context = _Context(
            dispatch=dispatch,
            checkup_date=checkup_date,
            today=today,
            earliest_send_date=get_earliest_send_date(
                today, allows_same_day=self.allows_same_day_send
            ),
            accessible_center_ids=accessible_center_ids,
            standards=await self.followup_service.find_standards(checkup_result.center_id, ids),
        )
        states = await self.repository.find_states(dispatch.id)
        guides = await self.repository.find_guides(dispatch.id)
        followups = await self.repository.find_followups(dispatch.id)
        notes = await self.repository.find_doctor_notes(dispatch.id)
        criteria = await self.repository.find_result_criteria(checkup_result.id, ids)
        claimed_ids = await self.repository.find_claimed_small_checkup_ids(dispatch.id)
        # 예약 줄은 만든 순서라 검사마다 마지막 줄이 남는다
        schedules = {
            schedule.small_checkup_id: schedule
            for schedule in await self.evaluation_state_service.find_current_schedules(dispatch.id)
        }
        items = [
            _to_item(
                evaluation,
                context,
                _ItemRows(
                    state=states.get(key),
                    guide=guides.get(key),
                    followup=followups.get(key),
                    doctor_note=notes.get(key),
                    criteria=criteria.get(key),
                    schedule=schedules.get(key),
                    is_claimed=key in claimed_ids,
                ),
            )
            for key, evaluation in zip(ids, evaluations, strict=True)
        ]
        missing = [
            item.small_checkup_code
            for item in items
            if item.level is not None and (item.guide is None or item.followup is None)
        ]
        if missing:
            logger.error("evaluation_standard_missing", small_checkup_codes=missing)
        return items


def _to_review_data(item: EvaluationReviewItem) -> EvaluationReviewData:
    return EvaluationReviewData(
        evaluation_id=item.evaluation_id,
        current_level=item.current_level,
        level=item.level,
        current_active_schedule_id=item.current_active_schedule_id,
        current_default_text_id=item.current_default_text_id,
        current_center_default_text_id=item.current_center_default_text_id,
        provided_fields=frozenset(item.model_fields_set),
    )


def _to_schedule_data(item: EvaluationSendScheduleItem) -> EvaluationSendScheduleData:
    return EvaluationSendScheduleData(
        evaluation_id=item.evaluation_id,
        current_send_status=item.current_send_status,
        current_level=item.current_level,
        current_active_schedule_id=item.current_active_schedule_id,
        current_followup_updated_at=item.current_followup_updated_at,
        send_date=item.send_date,
        cycle_months=item.cycle_months,
    )


def _to_guide_data(request: EvaluationGuideRequest) -> EvaluationGuideData:
    return EvaluationGuideData(
        current_level=request.current_level,
        current_guide_updated_at=request.current_guide_updated_at,
        required_text=request.required_text,
        additional_text=request.additional_text,
        is_center_default=request.is_center_default,
        current_center_default_text_id=request.current_center_default_text_id,
    )


def _to_alimtalk_preview(
    dispatch: CheckupResultDispatch, small_checkup_name: str, level: EvaluationLevel
) -> EvaluationAlimtalkPreviewResponse:
    """병원 대표번호가 없으면 문의 줄을 뺀다."""
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    checkup_date = to_kst(checkup_result.checkup_date).date().isoformat()
    guide = get_alimtalk_guide(level)
    tel = (center.tel or "").strip()
    lines = [
        f"{checkup_result.target_name}님, 안녕하세요.",
        f"{checkup_date} {center.name_kor} 검진 결과에 따라 {guide.guide_type} 시기를 안내드려요.",
        "",
        f"■ 검사항목 : {small_checkup_name}",
        f"■ 방문 전 준비 : {guide.preparation}",
        *([f"■ 문의 : {tel}"] if tel else []),
        "",
        "※ 방문 시 신분증을 지참해 주세요.",
        "▶ 아래 3D 유소견 보고서 보기를 통해, 유소견 확인과 추가로 필요한 검사를 "
        "확인 할 수 있어요.",
    ]
    return EvaluationAlimtalkPreviewResponse(
        emphasis_subtitle="건강검진 결과 안내",
        emphasis_title=f"{guide.guide_type} 안내",
        body="\n".join(lines),
        buttons=["3D 유소견 보고서 보기", "권장 검사 확인하기"],
    )


def _to_patient(
    dispatch: CheckupResultDispatch, checkup_date: date, today: date
) -> EvaluationPatient:
    checkup_result = dispatch.checkup_result
    center = checkup_result.center
    return EvaluationPatient(
        id=checkup_result.id,
        target_name=checkup_result.target_name,
        target_birthday=checkup_result.target_birthday,
        target_gender=checkup_result.target_gender,
        target_phone=dispatch.target_phone,
        center_code=center.code,
        center_name=center.name_kor,
        center_tel=center.tel or None,
        is_third_party=dispatch.is_third_party,
        checkup_date=checkup_date,
        resv_type=dispatch.resv_type,
        checkup_type=checkup_result.checkup_type,
        send_date_presets=_to_send_date_presets(checkup_date, today),
    )


def _to_send_date_presets(checkup_date: date, today: date) -> EvaluationSendDatePresets:
    cycle = []
    for months in _PRESET_CYCLE_MONTHS:
        preset = get_cycle_preset(checkup_date, months, today)
        if preset.visit_date is not None:
            cycle.append(
                EvaluationCyclePreset(
                    cycle_months=months, visit_date=preset.visit_date, send_date=preset.send_date
                )
            )
    return EvaluationSendDatePresets(
        cycle=cycle,
        from_today=[
            EvaluationFromTodayPreset(key=key, send_date=send_date)
            for key, send_date in get_from_today_presets(today).items()
        ],
    )


def _to_item(
    evaluation: CheckupResultEvaluation, context: _Context, rows: _ItemRows
) -> EvaluationDetailItem:
    small_checkup, level, state = evaluation.small_checkup, evaluation.level, rows.state
    is_confirmed = state is not None and state.review_status == EvaluationReviewStatus.CONFIRMED
    # 검토 필요로 돌아간 검사에는 앞 판정의 설정을 쓰지 않는다
    guide = rows.guide if is_confirmed else None
    followup = rows.followup if is_confirmed else None
    schedule = rows.schedule
    is_reserved = schedule is not None and schedule.status == EvaluationSendStatus.RESERVED
    normal_min, normal_max = _find_normal_range(evaluation, context, rows.criteria)
    return EvaluationDetailItem(
        id=evaluation.id,
        small_checkup_code=small_checkup.code,
        small_checkup_name=small_checkup.name,
        middle_checkup_code=small_checkup.middle_checkup.code,
        middle_checkup_name=small_checkup.middle_checkup.name,
        large_checkup_code=small_checkup.large_checkup.code,
        large_checkup_name=small_checkup.large_checkup.name,
        category=_to_category(small_checkup),
        level=level,
        ai_level=evaluation.ai_level,
        origin_value=evaluation.origin_value,
        ai_ref_value=evaluation.ai_ref_value,
        ai_ref_unit=evaluation.ai_ref_unit or small_checkup.unit or None,
        normal_min=normal_min,
        normal_max=normal_max,
        review_status=None if state is None else state.review_status,
        reviewed_at=None if state is None else state.reviewed_at,
        reviewed_by=None if state is None else _to_changer(state.reviewed_by, context),
        send_status=None if state is None else state.send_status,
        send_date=None if state is None else state.send_date,
        send_round=None if state is None else state.send_round,
        sent_level=None if state is None else state.sent_level,
        cancel_reason=None if state is None else state.cancel_reason,
        doctor_note=rows.doctor_note,
        active_schedule_id=schedule.id if schedule is not None and is_reserved else None,
        guide=None if level is None else _to_guide(evaluation, level, context, guide),
        followup=None if level is None else _to_followup(evaluation, level, context, followup),
        schedule_block_reason=find_schedule_block_reason(
            is_reviewed=(
                is_confirmed
                and level is not None
                and context.dispatch.evaluation_state in CONFIRMABLE_EVALUATION_STATES
            ),
            is_already_sent=(
                state is not None
                and state.send_status == EvaluationItemSendStatus.SENT
                and state.sent_level == level
            ),
            is_claimed=rows.is_claimed,
            custom_send_date=None if followup is None else followup.custom_send_date,
            earliest_send_date=context.earliest_send_date,
        ),
    )


def _to_category(small_checkup: SmallCheckup) -> EvaluationItemCategory | None:
    name, display_name = (
        small_checkup.evaluation_group,
        small_checkup.evaluation_group_display_name,
    )
    if name is None or display_name is None:
        return None
    return EvaluationItemCategory(name=name, display_name=display_name)


def _find_normal_range(
    evaluation: CheckupResultEvaluation, context: _Context, criteria: SmallCheckupCriteria | None
) -> tuple[float | None, float | None]:
    """수검자 성별의 정상 범위. 소분류 단위로 적은 값이라 판정 참고치 단위가 다르면 주지 않는다."""
    ai_unit, unit = evaluation.ai_ref_unit, evaluation.small_checkup.unit
    if criteria is None or (ai_unit and unit and ai_unit != unit):
        return None, None
    return get_normal_range(
        context.dispatch.checkup_result.target_gender,
        (criteria.male_min, criteria.male_max),
        (criteria.female_min, criteria.female_max),
    )


def _to_changer(account: Account | None, context: _Context) -> EvaluationChanger | None:
    visible = find_visible_account(account, context.accessible_center_ids)
    return None if visible is None else EvaluationChanger(id=visible.id, name=visible.name)


def _to_guide(
    evaluation: CheckupResultEvaluation,
    level: EvaluationLevel,
    context: _Context,
    saved: CheckupResultEvaluationGuide | None,
) -> EvaluationGuide | None:
    """확정한 안내(saved)가 없으면 지금 확정할 때 쓰일 문구. 시스템 기본 문구가 없으면 None."""
    key = evaluation.small_checkup_id
    default = select_guide(key, level, context.standards.default_texts, [])
    preview = select_guide(
        key, level, context.standards.default_texts, context.standards.center_default_texts
    )
    if default is None or preview is None:
        return None
    # 해제한 줄의 번호도 줘야 해서 고른 문구와 따로 찾는다
    center = latest_center_default_text(key, level, context.standards.center_default_texts)
    return EvaluationGuide(
        required_text=preview.text if saved is None else saved.required_text,
        required_text_source=preview.source if saved is None else saved.required_text_source,
        default_text=default.text,
        default_text_id=default.default_text_id,
        center_default_text=None if center is None else center.text,
        center_default_text_id=None if center is None else center.id,
        additional_text=None if saved is None else saved.additional_text,
        updated_at=None if saved is None else saved.updated_at,
        updated_by=None if saved is None else _to_changer(saved.updated_by, context),
    )


def _to_followup(
    evaluation: CheckupResultEvaluation,
    level: EvaluationLevel,
    context: _Context,
    saved: CheckupResultEvaluationFollowup | None,
) -> EvaluationFollowup | None:
    """확정한 추적 설정(saved)이 없으면 기준 주기로 계산한다. 기준 주기가 없으면 None."""
    default = context.standards.cycles.get((evaluation.small_checkup_id, level))
    if default is None:
        return None
    cycle_months = default.cycle_months if saved is None else saved.cycle_months
    plan = plan_send_date(
        checkup_date=context.checkup_date,
        cycle_months=cycle_months,
        lead_days=default.lead_days if saved is None else saved.lead_days,
        cycle_source=EvaluationCycleSource.DEFAULT if saved is None else saved.cycle_source,
        custom_send_date=None if saved is None else saved.custom_send_date,
        today=context.today,
    )
    return EvaluationFollowup(
        cycle_months=cycle_months,
        default_cycle_months=default.cycle_months,
        visit_date=get_visit_date(context.checkup_date, cycle_months),
        planned_send_date=plan.send_date,
        planned_send_date_source=plan.source,
        updated_at=None if saved is None else saved.updated_at,
    )
