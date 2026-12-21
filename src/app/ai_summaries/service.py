"""AI 서버(이너핑크)에 종합소견 생성을 요청한다 (2026-12-18 결정).

검진 결과를 저장한 트랜잭션이 끝난 뒤에 부른다. DB 를 잠근 채 바깥 서버를 기다리지 않는다.
보낸 결과(소견생성중·소견생성실패)는 따로 트랜잭션을 열어 상태와 이력을 함께 남긴다.
"""

import hashlib
import hmac
import uuid
from datetime import UTC, date, datetime, timedelta

from loguru import logger
from tortoise.transactions import in_transaction

from app.ai_summaries.exceptions import (
    AiCallbackResultNotFoundError,
    AiCallbackSmallCheckupNotFoundError,
    AiEvaluationRegenerateNotAllowedError,
    AiEvaluationRequestFailedError,
    AiPrimarySummaryExistsError,
    AiSummaryAccessDeniedError,
    AiSummaryRegenerateNotAllowedError,
    AiSummaryRequestFailedError,
    AiSummaryResultNotFoundError,
)
from app.ai_summaries.repository import AiSummaryRepository, EvaluationRowData
from app.ai_summaries.schemas import (
    AiEvaluationCallbackItem,
    AiEvaluationCallbackResponse,
    AiEvaluationFailureRequest,
    AiEvaluationItem,
    AiEvaluationRegenerateResponse,
    AiEvaluationSuccessRequest,
    AiSummaryCallbackResponse,
    AiSummaryRegenerateResponse,
    AiSummaryRequestData,
    LegacyEvaluationLevel,
)
from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResultDetail, CheckupResultDispatch, CheckupResultEvaluation
from app.enums.checkup_results import (
    CONFIRMED_EVALUATION_STATES,
    CheckupType,
    EvaluationLevel,
    EvaluationState,
    SendState,
    SummaryKind,
    SummaryState,
)
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueCheckupDetail, QueueRequest
from app.lib.timezones import to_kst

# 기존 요청 번호 형식 {종류}_{KST 날짜}_{uuid4 hex} 의 종류
_ENQUEUE_PREFIX = "enq"
_RE_ENQUEUE_PREFIX = "renq"
_CHANGE_STATE_PREFIX = "chg"
_REGENERATE_EVALUATION_PREFIX = "rgn"
# 기존은 검진 문서 종류마다 정해진 이름을 보냈다. 국가·특수는 기존 값이 없어 엑셀 양식 이름을 쓴다
# (2026-12-18 결정, 이너핑크 확인 필요).
_CHECKUP_TYPE_NAMES = {
    CheckupType.TOTAL: "일반",
    CheckupType.RECRUIT: "채용",
    CheckupType.ADDITIONAL: "추가",
    CheckupType.OPHTHALMOLOGY: "안과",
    CheckupType.NATIONAL: "국가",
    CheckupType.SPECIAL: "특수",
}
# 기존 현장 수검자 키의 접두어 (비회원 표시)
_WALK_IN_USER_KEY_PREFIX = "WALKIN#"
# 콜백은 AI 소견을 요청한 결과에만 반영한다. 다른 상태면 아무것도 바꾸지 않고 성공으로 응답한다
# (2026-12-18 결정, 기존과 다름: 기존은 상태를 보지 않고 저장). 오류를 주면 AI 서버가 다시 보낸다.
_CALLBACK_ACCEPTED_STATES = frozenset(
    {SummaryState.AI_SUMMARY_PROCESSING, SummaryState.AI_SUMMARY_FAIL}
)
# 콜백 응답의 진행 상태는 기존 숫자다 (ADR 0022). 기존은 한 칸이라 발송 상태가 있으면 그것이 보였다.
_LEGACY_SEND_STATES = {
    SendState.WAIT: 2,
    SendState.SUCCESS: 3,
    SendState.FAIL: 4,
    SendState.CANCEL: 5,
}
_LEGACY_SUMMARY_STATES = {
    SummaryState.REGISTERED: 1,
    SummaryState.AI_SUMMARY_SUCCESS: 6,
    SummaryState.AI_SUMMARY_FAIL: 7,
    SummaryState.SUMMARY_CONFIRM: 8,
    SummaryState.AI_SUMMARY_PROCESSING: 9,
}

# 유소견 콜백의 판정 등급·상태는 기존 숫자다 (ADR 0022)
_LEVEL_BY_LEGACY: dict[LegacyEvaluationLevel, EvaluationLevel] = {
    1: EvaluationLevel.LOW,
    2: EvaluationLevel.MEDIUM,
    3: EvaluationLevel.HIGH,
}
_LEGACY_BY_LEVEL: dict[EvaluationLevel, LegacyEvaluationLevel] = {
    EvaluationLevel.LOW: 1,
    EvaluationLevel.MEDIUM: 2,
    EvaluationLevel.HIGH: 3,
}
_LEGACY_EVALUATION_STATES = {
    EvaluationState.REGISTERED: 1,
    EvaluationState.AI_PROCESSING: 2,
    EvaluationState.AI_SUCCESS: 3,
    EvaluationState.AI_FAILURE: 4,
    EvaluationState.AI_CONFIRM: 5,
    EvaluationState.SENDING: 6,
    EvaluationState.ALL_SENT: 7,
}
# 판정하지 못한 항목의 실패 사유 (기존과 같음). 사유 없이 오면 다시 요청하면 풀릴 수 있다고 본다.
_FAIL_REASON_AI_UNRESOLVED = "ai_unresolved"
_KNOWN_FAIL_REASONS = frozenset({_FAIL_REASON_AI_UNRESOLVED, "out_of_range"})
# fail_reason 칸 길이. 넘으면 잘라 저장한다. 5xx 를 주면 AI 서버가 다시 보낸다 (기존과 같음)
_FAIL_REASON_MAX_LENGTH = 50


class AiSummaryService:
    def __init__(
        self,
        repository: AiSummaryRepository,
        innerpink_client: InnerpinkClient,
        center_service: CheckupCenterService,
        user_key_secret: str,
        regenerate_wait: timedelta,
    ) -> None:
        self.repository = repository
        self.innerpink_client = innerpink_client
        self.center_service = center_service
        self.user_key_secret = user_key_secret
        self.regenerate_wait = regenerate_wait

    async def regenerate_summary(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> AiSummaryRegenerateResponse:
        """종합소견 재생성. AI 서버에 다시 요청하고 소견생성중으로 바꾼다 (2026-12-18 결정).

        - 소견생성완료·소견생성실패, 요청한 지 기다리는 시간(10분)이 지난 소견생성중:
          상태 변경(change-state)을 보낸다. AI 서버에 없으면(404) 큐 등록으로 다시 보낸다.
        - 진행 상태를 만든 지 기다리는 시간이 지난 등록완료: AI 서버가 받은 적이 없어 큐 등록.
        - 누른 계정을 상태 이력의 변경자로 남긴다. 요청 번호는 새로 만든다.
        - 없는 결과: AiSummaryResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: AiSummaryAccessDeniedError (403)
        - 종합소견 확정, 기다리는 시간 안의 소견생성중·등록완료:
          AiSummaryRegenerateNotAllowedError (409, 기다리는 중이면 다시 요청할 수 있는 시각)
        - AI 서버에 보내지 못함: AiSummaryRequestFailedError (502). 상태는 그대로다.
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        self._ensure_regenerable(dispatch)
        details = await self.repository.find_details(checkup_result_id)
        is_registered = dispatch.summary_state == SummaryState.REGISTERED
        prefix = _ENQUEUE_PREFIX if is_registered else _CHANGE_STATE_PREFIX
        queue_request = self._queue_request(dispatch, details, new_transaction_id(prefix))
        try:
            if is_registered:
                await self.innerpink_client.enqueue(queue_request)
            else:
                await self._change_state(queue_request)
        except InnerpinkRequestError as error:
            raise AiSummaryRequestFailedError(
                details=[{"checkupResultId": checkup_result_id}]
            ) from error
        async with in_transaction(DEFAULT_CONNECTION):
            locked = await self.repository.get_dispatch_for_update(dispatch.id)
            if locked.summary_state == SummaryState.SUMMARY_CONFIRM:
                # 보내는 사이에 종합소견을 확정했다. 확정을 덮지 않는다.
                raise AiSummaryRegenerateNotAllowedError(
                    details=[{"summaryState": locked.summary_state}]
                )
            await self.repository.update_ai_requested(
                dispatch.id,
                summary_state=SummaryState.AI_SUMMARY_PROCESSING,
                transaction_id=queue_request.transaction_id,
                requested_at=datetime.now(UTC),
            )
            await self.repository.create_summary_state_log(
                dispatch.id, SummaryState.AI_SUMMARY_PROCESSING, account.id
            )
        return AiSummaryRegenerateResponse(
            id=checkup_result_id, summary_state=SummaryState.AI_SUMMARY_PROCESSING
        )

    async def regenerate_evaluation(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> AiEvaluationRegenerateResponse:
        """유소견 재판정. AI 서버에 다시 판정해 달라고 보내고 분류중으로 바꾼다 (2026-12-18 결정).

        - 새 유소견 요청 번호를 만든다. 이전 요청의 콜백은 버린다 (기존과 같음).
        - 누른 계정을 유소견 이력의 변경자로, 관리자 수정 시각을 함께 남긴다 (기존과 같음).
        - 없는 결과: AiSummaryResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: AiSummaryAccessDeniedError (403)
        - 검토 확정·발송 중·모두 발송: AiEvaluationRegenerateNotAllowedError (409)
          (기존과 다름: 기존은 검토 확정만 막고 발송 중·모두 발송은 발송 예약을 취소하고 다시 판정)
        - AI 서버에 보내지 못함: AiEvaluationRequestFailedError (502). 상태는 그대로다.
        """
        dispatch = await self._find_accessible_dispatch(checkup_result_id, account)
        _ensure_evaluation_regenerable(dispatch.evaluation_state)
        transaction_id = new_transaction_id(_REGENERATE_EVALUATION_PREFIX)
        try:
            await self.innerpink_client.regenerate_evaluation(
                dispatch.checkup_result.result_key, transaction_id
            )
        except InnerpinkRequestError as error:
            raise AiEvaluationRequestFailedError(
                details=[{"checkupResultId": checkup_result_id}]
            ) from error
        async with in_transaction(DEFAULT_CONNECTION):
            locked = await self.repository.get_dispatch_for_update(dispatch.id)
            # 보내는 사이에 유소견을 확정했다. 확정을 덮지 않는다.
            _ensure_evaluation_regenerable(locked.evaluation_state)
            await self.repository.update_evaluation_regenerated(
                dispatch.id, transaction_id=transaction_id, edited_at=datetime.now(UTC)
            )
            await self.repository.create_evaluation_state_log(
                dispatch.id, EvaluationState.AI_PROCESSING, account.id
            )
        logger.info(
            "ai_evaluation_regenerated",
            checkup_result_id=checkup_result_id,
            transaction_id=transaction_id,
            account_id=account.id,
        )
        return AiEvaluationRegenerateResponse(
            id=checkup_result_id, evaluation_state=EvaluationState.AI_PROCESSING
        )

    async def _find_accessible_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        """재생성할 결과. 없으면 404, 다룰 수 없는 센터면 403."""
        dispatch = await self.repository.find_dispatch(checkup_result_id)
        if dispatch is None:
            raise AiSummaryResultNotFoundError()
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if (
            accessible_center_ids is not None
            and dispatch.checkup_result.center_id not in accessible_center_ids
        ):
            raise AiSummaryAccessDeniedError()
        return dispatch

    def _ensure_regenerable(self, dispatch: CheckupResultDispatch) -> None:
        state = dispatch.summary_state
        if state == SummaryState.SUMMARY_CONFIRM:
            raise AiSummaryRegenerateNotAllowedError(details=[{"summaryState": state}])
        # 기다리는 기준: 소견생성중은 마지막으로 보낸 시각, 등록완료는 진행 상태를 만든 시각
        if state == SummaryState.AI_SUMMARY_PROCESSING:
            since = dispatch.ai_requested_at
        elif state == SummaryState.REGISTERED:
            since = dispatch.created_at
        else:
            return
        if since is None:
            return
        available_at = since + self.regenerate_wait
        if datetime.now(UTC) < available_at:
            raise AiSummaryRegenerateNotAllowedError(
                details=[
                    {
                        "summaryState": state,
                        "retryAvailableAt": to_kst(available_at).isoformat(),
                    }
                ]
            )

    async def _change_state(self, queue_request: QueueRequest) -> None:
        try:
            await self.innerpink_client.change_state(
                queue_request.examinee_id, queue_request.transaction_id
            )
        except InnerpinkNotFoundError:
            # AI 서버에 없는 결과(보내지 못했던 건)는 큐 등록으로 다시 보낸다 (2026-12-18 결정)
            await self.innerpink_client.enqueue(queue_request)

    async def request_summary(self, request: AiSummaryRequestData) -> SummaryState:
        """검진 결과 하나를 AI 서버에 보내고 바뀐 종합소견 상태를 돌려준다.

        - 등록: 큐 등록. 수정·덮어쓰기: 큐 재등록, AI 서버에 없으면(404) 큐 등록 (기존과 같음)
        - 받으면 소견생성중, 못 보내면 소견생성실패. 등록·수정 자체는 실패로 돌리지 않는다.
        - 보내는 사이에 상태가 등록완료가 아니게 됐으면(다른 수정 등) 상태를 덮지 않는다.
        """
        dispatch = await self.repository.find_dispatch(request.checkup_result_id)
        if dispatch is None:
            logger.warning(
                "ai_summary_request_skipped", checkup_result_id=request.checkup_result_id
            )
            return SummaryState.REGISTERED
        details = await self.repository.find_details(request.checkup_result_id)
        prefix = _RE_ENQUEUE_PREFIX if request.is_update else _ENQUEUE_PREFIX
        queue_request = self._queue_request(dispatch, details, new_transaction_id(prefix))
        is_sent = await self._send(queue_request, request.is_update)
        state = SummaryState.AI_SUMMARY_PROCESSING if is_sent else SummaryState.AI_SUMMARY_FAIL
        async with in_transaction(DEFAULT_CONNECTION):
            locked = await self.repository.get_dispatch_for_update(dispatch.id)
            # 유소견은 같은 요청으로 함께 판정한다. 종합소견 상태와 따로 바꾼다 (기존과 같음)
            await self._mark_evaluation_requested(
                locked, request.checkup_result_id, is_sent, queue_request.transaction_id
            )
            if locked.summary_state != SummaryState.REGISTERED:
                logger.warning(
                    "ai_summary_state_kept",
                    checkup_result_id=request.checkup_result_id,
                    summary_state=locked.summary_state,
                )
                return locked.summary_state
            await self.repository.update_ai_requested(
                dispatch.id,
                summary_state=state,
                transaction_id=queue_request.transaction_id,
                requested_at=datetime.now(UTC),
            )
            # 변경자 없음 = 시스템 (기존과 같음)
            await self.repository.create_summary_state_log(dispatch.id, state, None)
        return state

    async def _mark_evaluation_requested(
        self,
        dispatch: CheckupResultDispatch,
        checkup_result_id: int,
        is_sent: bool,
        transaction_id: str,
    ) -> None:
        """받으면 분류중, 못 보내면 분류실패. 유소견 요청 번호를 함께 남긴다 (2026-12-18 결정).

        검토 확정·발송 중·모두 발송이면 바꾸지 않는다 (기존과 같음). 변경자 없음 = 시스템.
        트랜잭션 안에서 잠근 진행 상태로 부른다.
        """
        if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
            logger.warning(
                "ai_evaluation_state_kept",
                checkup_result_id=checkup_result_id,
                evaluation_state=dispatch.evaluation_state,
            )
            return
        state = EvaluationState.AI_PROCESSING if is_sent else EvaluationState.AI_FAILURE
        await self.repository.update_evaluation_requested(
            dispatch.id, evaluation_state=state, transaction_id=transaction_id
        )
        await self.repository.create_evaluation_state_log(dispatch.id, state, None)

    async def request_summaries(self, requests: list[AiSummaryRequestData]) -> None:
        """일괄 등록 뒤 백그라운드에서 한 건씩 보낸다 (기존과 같음). 실패해도 다음 건으로."""
        for request in requests:
            try:
                await self.request_summary(request)
            except Exception:
                logger.opt(exception=True).error(
                    "ai_summary_request_failed", checkup_result_id=request.checkup_result_id
                )

    async def receive_summary(
        self, result_key: str, kind: SummaryKind, summary: str
    ) -> AiSummaryCallbackResponse:
        """AI 소견 콜백. 소견 한 줄을 더하고 소견생성완료로 바꾼다 (2026-12-18 결정).

        - 없는 검진 결과 키: AiCallbackResultNotFoundError (404, 기존과 같음)
        - 처음 소견이 이미 있는데 처음 소견이 또 옴: AiPrimarySummaryExistsError (400, 기존과 같음)
        - 소견생성중·소견생성실패가 아님: 바꾸지 않고 지금 상태를 돌려준다
        - 소견이 비어 있으면 줄을 더하지 않고 소견생성실패로 본다 (기존과 다름: 기존은 완료)
        """
        return await self._receive(result_key, kind, summary)

    async def receive_failure(self, result_key: str) -> AiSummaryCallbackResponse:
        """AI 소견 생성 실패 콜백. 소견생성실패로 바꾼다. 처리 규칙은 receive_summary 와 같다."""
        return await self._receive(result_key, None, None)

    async def _receive(
        self, result_key: str, kind: SummaryKind | None, summary: str | None
    ) -> AiSummaryCallbackResponse:
        saved_summary: str | None = None
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.find_dispatch_by_result_key_for_update(result_key)
            if dispatch is None:
                raise AiCallbackResultNotFoundError(f"검진결과 KEY: {result_key}")
            if kind == SummaryKind.AI_PRIMARY and await self.repository.has_summary(
                dispatch.id, SummaryKind.AI_PRIMARY
            ):
                raise AiPrimarySummaryExistsError(f"검진결과 KEY: {result_key}")
            if dispatch.summary_state not in _CALLBACK_ACCEPTED_STATES:
                logger.warning(
                    "ai_summary_callback_skipped",
                    result_key=result_key,
                    kind=kind or "FAILURE",
                    summary_state=dispatch.summary_state,
                )
                return _callback_response(result_key, dispatch, None)
            if kind is not None and summary is not None and summary.strip():
                # 소견은 받은 그대로 둔다 (기존과 같음)
                await self.repository.create_ai_summary(dispatch.id, summary, kind)
                state = SummaryState.AI_SUMMARY_SUCCESS
                saved_summary = summary
            else:
                state = SummaryState.AI_SUMMARY_FAIL
            await self.repository.update_summary_state(dispatch.id, state)
            # 변경자 없음 = 시스템 (기존과 같음)
            await self.repository.create_summary_state_log(dispatch.id, state, None)
            dispatch.summary_state = state
        # 소견 내용은 남기지 않는다. 키·종류·결과만 (2026-12-18 결정)
        logger.info(
            "ai_summary_callback_received",
            result_key=result_key,
            kind=kind or "FAILURE",
            summary_state=state,
        )
        return _callback_response(result_key, dispatch, saved_summary)

    async def receive_evaluation(
        self, request: AiEvaluationSuccessRequest
    ) -> AiEvaluationCallbackResponse:
        """AI 유소견 판정 성공 콜백. 판정 결과를 통째로 바꾼다 (기존과 같음).

        - 없는 검진 결과: AiCallbackResultNotFoundError (404 4040047)
        - 최신 요청 번호가 아님: 저장하지 않고 지금 상태를 돌려준다
        - 검토 확정·발송 중·모두 발송: 저장하지 않고 지금 상태와 저장된 판정을 돌려준다
        - 없는 소검사 코드: AiCallbackSmallCheckupNotFoundError (404 4040012)
        - 판정 항목이 모두 판정 실패(level null)면 분류실패, 아니면 분류 성공. 빈 목록은 성공이다.
        """
        result_key = request.result_key
        # 같은 소검사 코드가 두 번 오면 마지막 것만 남긴다 (기존과 같음)
        item_by_code = {item.small_checkup_code: item for item in request.evaluations}
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_evaluation_dispatch(result_key)
            if not _is_latest_evaluation(dispatch, request.transaction_id):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
                logger.warning(
                    "ai_evaluation_callback_skipped",
                    result_key=result_key,
                    evaluation_state=dispatch.evaluation_state,
                )
                stored = await self.repository.find_evaluations(dispatch.id)
                return _evaluation_response(
                    result_key, dispatch.evaluation_state, [_stored_item(row) for row in stored]
                )
            id_by_code = await self.repository.find_small_checkup_ids_by_codes(list(item_by_code))
            if missing := [code for code in item_by_code if code not in id_by_code]:
                raise AiCallbackSmallCheckupNotFoundError(
                    f"소검사 정보를 찾을 수 없습니다: {missing}"
                )
            await self.repository.replace_evaluations(
                dispatch.id,
                [
                    _evaluation_row(id_by_code[code], item, result_key)
                    for code, item in item_by_code.items()
                ],
            )
            is_all_failed = bool(item_by_code) and all(
                item.level is None for item in item_by_code.values()
            )
            state = EvaluationState.AI_FAILURE if is_all_failed else EvaluationState.AI_SUCCESS
            await self._change_evaluation_state(dispatch.id, state)
        logger.info(
            "ai_evaluation_callback_received",
            result_key=result_key,
            evaluation_state=state,
            evaluation_count=len(item_by_code),
        )
        return _evaluation_response(
            result_key,
            state,
            [
                AiEvaluationItem.model_validate(item, from_attributes=True)
                for item in item_by_code.values()
            ],
        )

    async def receive_evaluation_failure(
        self, request: AiEvaluationFailureRequest
    ) -> AiEvaluationCallbackResponse:
        """AI 유소견 판정 실패 콜백. 분류실패로 바꾼다. 오류 메시지는 저장하지 않는다 (기존과 같음).

        없는 결과·최신이 아닌 요청 번호·확정 뒤는 성공 콜백과 같이 다룬다.
        """
        result_key = request.result_key
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_evaluation_dispatch(result_key)
            if not _is_latest_evaluation(dispatch, request.transaction_id):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
                logger.warning(
                    "ai_evaluation_callback_skipped",
                    result_key=result_key,
                    evaluation_state=dispatch.evaluation_state,
                )
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            await self._change_evaluation_state(dispatch.id, EvaluationState.AI_FAILURE)
        logger.info(
            "ai_evaluation_callback_received",
            result_key=result_key,
            evaluation_state=EvaluationState.AI_FAILURE,
        )
        return _evaluation_response(result_key, EvaluationState.AI_FAILURE, None)

    async def _find_evaluation_dispatch(self, result_key: str) -> CheckupResultDispatch:
        dispatch = await self.repository.find_dispatch_by_result_key_for_update(result_key)
        if dispatch is None:
            raise AiCallbackResultNotFoundError(f"검진결과 KEY: {result_key}")
        return dispatch

    async def _change_evaluation_state(self, dispatch_id: int, state: EvaluationState) -> None:
        await self.repository.update_evaluation_state(dispatch_id, state)
        # 변경자 없음 = 시스템 (기존과 같음)
        await self.repository.create_evaluation_state_log(dispatch_id, state, None)

    async def _send(self, queue_request: QueueRequest, is_update: bool) -> bool:
        try:
            if is_update:
                try:
                    await self.innerpink_client.re_enqueue(queue_request)
                except InnerpinkNotFoundError:
                    # 이전에 보내지 못해 AI 서버에 없는 건은 큐 등록으로 살린다 (기존과 같음)
                    await self.innerpink_client.enqueue(queue_request)
            else:
                await self.innerpink_client.enqueue(queue_request)
        except InnerpinkRequestError:
            return False
        return True

    def _queue_request(
        self,
        dispatch: CheckupResultDispatch,
        details: list[CheckupResultDetail],
        transaction_id: str,
    ) -> QueueRequest:
        checkup_result = dispatch.checkup_result
        center = checkup_result.center
        return QueueRequest(
            examinee_id=checkup_result.result_key,
            transaction_id=transaction_id,
            user_key=self._walk_in_user_key(
                checkup_result.target_name,
                checkup_result.target_gender,
                checkup_result.target_birthday,
                dispatch.target_phone,
            ),
            name=checkup_result.target_name,
            birthday=checkup_result.target_birthday,
            gender=checkup_result.target_gender,
            center_name=center.name_kor,
            center_code=center.code,
            checkup_date=to_kst(checkup_result.checkup_date).date(),
            checkup_type=_CHECKUP_TYPE_NAMES[checkup_result.checkup_type],
            checkup_details=[_queue_detail(detail) for detail in details],
        )

    def _walk_in_user_key(
        self, name: str, gender: int | None, birthday: date | None, phone: str
    ) -> str:
        """기존 현장 수검자 키와 같은 모양. 같은 사람이면 같은 값이다.

        기존은 같은 글자를 AES-ECB 로 암호화했다. 다시 푸는 곳이 없어 HMAC-SHA256 으로 만든다
        (2026-12-18 결정).
        """
        text = f"{name}|{gender}|{birthday}|{phone}"
        digest = hmac.new(self.user_key_secret.encode(), text.encode(), hashlib.sha256).hexdigest()
        return _WALK_IN_USER_KEY_PREFIX + digest


def new_transaction_id(prefix: str) -> str:
    """기존 형식 {종류}_{KST 날짜}_{uuid4 hex}. 로그에서 출처를 읽기 위한 것이고 파싱하지 않는다."""
    return f"{prefix}_{to_kst(datetime.now(UTC)):%Y%m%d}_{uuid.uuid4().hex}"


def _queue_detail(detail: CheckupResultDetail) -> QueueCheckupDetail:
    small_checkup = detail.small_checkup
    large = None if small_checkup is None else small_checkup.large_checkup
    middle = None if small_checkup is None else small_checkup.middle_checkup
    criteria = detail.small_checkup_criteria
    return QueueCheckupDetail(
        small_checkup_code="" if small_checkup is None else small_checkup.code,
        small_checkup_name="" if small_checkup is None else small_checkup.name,
        middle_checkup_code="" if middle is None else middle.code,
        middle_checkup_name="" if middle is None else middle.name,
        large_checkup_code="" if large is None else large.code,
        large_checkup_name="" if large is None else large.name,
        value=detail.value,
        unit=detail.unit,
        is_positive=detail.is_positive,
        male_min=None if criteria is None else criteria.male_min,
        male_max=None if criteria is None else criteria.male_max,
        female_min=None if criteria is None else criteria.female_min,
        female_max=None if criteria is None else criteria.female_max,
        basic_graph_type=None if criteria is None else criteria.basic_graph_type,
        detail_graph_type=None if criteria is None else criteria.detail_graph_type,
        is_warning=detail.is_warning,
    )


def _callback_response(
    result_key: str, dispatch: CheckupResultDispatch, summary: str | None
) -> AiSummaryCallbackResponse:
    """기존 콜백 응답. 진행 상태는 기존 한 칸의 숫자로 바꾼다 (발송 상태가 있으면 발송 상태)."""
    if dispatch.send_state is not None:
        state = _LEGACY_SEND_STATES[dispatch.send_state]
    else:
        state = _LEGACY_SUMMARY_STATES[dispatch.summary_state]
    return AiSummaryCallbackResponse(result_key=result_key, state=state, summary=summary)


def _is_latest_evaluation(dispatch: CheckupResultDispatch, transaction_id: str | None) -> bool:
    """마지막으로 보낸 요청의 콜백인지. 어느 쪽 번호든 없으면 확인하지 않는다 (기존과 같음).

    최신이 아니면 저장하지 않고 성공으로 응답한다. 오류를 주면 AI 서버가 다시 보낸다.
    """
    if transaction_id is None or dispatch.evaluation_transaction_id is None:
        return True
    if transaction_id == dispatch.evaluation_transaction_id:
        return True
    logger.warning(
        "ai_evaluation_callback_stale",
        dispatch_id=dispatch.id,
        transaction_id=transaction_id,
        latest_transaction_id=dispatch.evaluation_transaction_id,
    )
    return False


def _fail_reason(item: AiEvaluationCallbackItem, result_key: str) -> str | None:
    """저장할 실패 사유. 판정이 있으면 없다. 모르는 사유도 거절하지 않고 저장한다 (기존과 같음)."""
    if item.level is not None:
        return None
    if not item.fail_reason:
        return _FAIL_REASON_AI_UNRESOLVED
    if item.fail_reason not in _KNOWN_FAIL_REASONS:
        logger.warning(
            "ai_evaluation_fail_reason_unknown",
            result_key=result_key,
            small_checkup_code=item.small_checkup_code,
            fail_reason=item.fail_reason,
        )
    return item.fail_reason[:_FAIL_REASON_MAX_LENGTH]


def _evaluation_row(
    small_checkup_id: int, item: AiEvaluationCallbackItem, result_key: str
) -> EvaluationRowData:
    return EvaluationRowData(
        small_checkup_id=small_checkup_id,
        level=None if item.level is None else _LEVEL_BY_LEGACY[item.level],
        origin_value=item.origin_value,
        ai_ref_value=item.ai_ref_value,
        ai_ref_unit=item.ai_ref_unit,
        fail_reason=_fail_reason(item, result_key),
    )


def _stored_item(row: CheckupResultEvaluation) -> AiEvaluationItem:
    return AiEvaluationItem(
        small_checkup_code=row.small_checkup.code,
        level=None if row.level is None else _LEGACY_BY_LEVEL[row.level],
        origin_value=row.origin_value or "",
        ai_ref_value=row.ai_ref_value,
        ai_ref_unit=row.ai_ref_unit,
    )


def _evaluation_response(
    result_key: str, state: EvaluationState, evaluations: list[AiEvaluationItem] | None
) -> AiEvaluationCallbackResponse:
    return AiEvaluationCallbackResponse(
        result_key=result_key, state=_LEGACY_EVALUATION_STATES[state], evaluations=evaluations
    )


def _ensure_evaluation_regenerable(state: EvaluationState) -> None:
    if state in CONFIRMED_EVALUATION_STATES:
        raise AiEvaluationRegenerateNotAllowedError(details=[{"evaluationState": state}])
