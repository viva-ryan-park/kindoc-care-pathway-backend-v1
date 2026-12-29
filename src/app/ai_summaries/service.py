"""AI 서버(이너핑크)에 검진 결과를 보내고 유소견 판정을 받는다.

검진 결과를 저장한 트랜잭션이 끝난 뒤에 부른다. DB 를 잠근 채 바깥 서버를 기다리지 않는다.
보내기 전에 따로 트랜잭션을 열어 분류중으로 바꾼다. 보낸 뒤에 바꾸면 응답보다 먼저 온 콜백의
결과를 덮는다.
"""

import hashlib
import hmac
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Literal

from loguru import logger
from tortoise.transactions import in_transaction

from app.ai_summaries.exceptions import (
    AiCallbackResultNotFoundError,
    AiCallbackSmallCheckupNotFoundError,
    AiEvaluationRegenerateNotAllowedError,
    AiEvaluationRequestFailedError,
    AiSummaryAccessDeniedError,
    AiSummaryResultNotFoundError,
)
from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.schemas import (
    AiEvaluationCallbackItem,
    AiEvaluationCallbackResponse,
    AiEvaluationFailureRequest,
    AiEvaluationItem,
    AiEvaluationRegenerateResponse,
    AiEvaluationSuccessRequest,
    AiSummaryRequestData,
    LegacyEvaluationLevel,
)
from app.auth.schemas import CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import (
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    SmallCheckupEvaluationRange,
)
from app.enums.checkup_results import (
    CLASSIFYING_EVALUATION_STATES,
    CONFIRMED_EVALUATION_STATES,
    CheckupType,
    EvaluationLevel,
    EvaluationState,
)
from app.enums.evaluation_ai_retries import EvaluationAiRetryOutcome
from app.evaluation_ai_retries.service import EvaluationAiRetryService, classify_outcome
from app.evaluation_classifications.schemas import FAIL_REASON_AI_UNRESOLVED, EvaluationRowData
from app.evaluation_classifications.service import EvaluationClassificationService
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import (
    QueueCheckupDetail,
    QueueEvaluationCheckupDetail,
    QueueEvaluationRange,
    QueueRequest,
)
from app.lib.timezones import to_kst

# 요청 번호 형식 {종류}_{KST 날짜}_{uuid4 hex} 의 종류
_ENQUEUE_PREFIX = "enq"
_RE_ENQUEUE_PREFIX = "renq"
_REGENERATE_EVALUATION_PREFIX = "rgn"
# 검진 타입마다 AI 서버에 보내는 이름. 국가·특수는 엑셀 양식 이름을 쓴다
# (이너핑크 확인 필요).
_CHECKUP_TYPE_NAMES = {
    CheckupType.TOTAL: "일반",
    CheckupType.RECRUIT: "채용",
    CheckupType.ADDITIONAL: "추가",
    CheckupType.OPHTHALMOLOGY: "안과",
    CheckupType.NATIONAL: "국가",
    CheckupType.SPECIAL: "특수",
}
# 현장 수검자 키의 접두어 (비회원 표시)
_WALK_IN_USER_KEY_PREFIX = "WALKIN#"
# 유소견 콜백의 판정 등급·상태는 AI 서버와 주고받는 숫자다 (ADR 0022)
_LEVEL_BY_LEGACY: dict[LegacyEvaluationLevel, EvaluationLevel] = {
    1: EvaluationLevel.LOW,
    2: EvaluationLevel.MEDIUM,
    3: EvaluationLevel.HIGH,
}
# 판정 범위를 보낼 때 쓰는 AI 서버의 등급 이름
_QUEUE_LEVEL_BY_LEVEL: dict[EvaluationLevel, Literal["normal", "borderline", "abnormal"]] = {
    EvaluationLevel.LOW: "normal",
    EvaluationLevel.MEDIUM: "borderline",
    EvaluationLevel.HIGH: "abnormal",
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
_KNOWN_FAIL_REASONS = frozenset({FAIL_REASON_AI_UNRESOLVED, "out_of_range"})
# fail_reason 칸 길이. 넘으면 잘라 저장한다. 5xx 를 주면 AI 서버가 다시 보낸다
_FAIL_REASON_MAX_LENGTH = 50


class AiSummaryService:
    def __init__(
        self,
        repository: AiSummaryRepository,
        innerpink_client: InnerpinkClient,
        center_service: CheckupCenterService,
        classification_service: EvaluationClassificationService,
        retry_service: EvaluationAiRetryService,
        user_key_secret: str,
    ) -> None:
        self.repository = repository
        self.innerpink_client = innerpink_client
        self.center_service = center_service
        self.classification_service = classification_service
        self.retry_service = retry_service
        self.user_key_secret = user_key_secret

    async def regenerate_evaluation(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> AiEvaluationRegenerateResponse:
        """유소견 재판정. 분류중으로 바꾸고 AI 서버에 다시 판정해 달라고 보낸다.

        - 새 유소견 요청 번호를 만든다. 이전 요청의 콜백은 버린다.
        - 누른 계정을 유소견 이력의 변경자로, 관리자 수정 시각을 함께 남긴다.
        - 보낸 뒤에 앞 판정으로 잡은 예약을 취소한다.
        - 없는 결과: AiSummaryResultNotFoundError (404)
        - 다룰 수 없는 센터의 결과: AiSummaryAccessDeniedError (403)
        - 검토 확정·발송 중·모두 발송이거나, 확정한 검사나 발송 결과를 기다리는 예약이 있음:
          AiEvaluationRegenerateNotAllowedError (409)
        - AI 서버에 보내지 못함: AiEvaluationRequestFailedError (502). 요청 전 상태로 되돌린다.
        """
        found = await self._find_accessible_dispatch(checkup_result_id, account)
        transaction_id = new_transaction_id(_REGENERATE_EVALUATION_PREFIX)
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.get_dispatch_for_update(found.id)
            previous_state = dispatch.evaluation_state
            if not await self.classification_service.can_reclassify(dispatch):
                raise AiEvaluationRegenerateNotAllowedError(
                    details=[{"evaluationState": previous_state}]
                )
            await self._save_transaction_id(dispatch.id, transaction_id)
            await self.classification_service.change_state(
                dispatch, EvaluationState.AI_PROCESSING, account.id
            )
            schedule_ids = await self.classification_service.find_cancellable_schedule_ids(
                dispatch.id
            )
        try:
            await self.innerpink_client.regenerate_evaluation(
                found.checkup_result.result_key, transaction_id
            )
        except Exception as error:
            await self._undo_regeneration(found.id, transaction_id, previous_state, account.id)
            if not isinstance(error, InnerpinkRequestError):
                raise
            raise AiEvaluationRequestFailedError(
                details=[{"checkupResultId": checkup_result_id}]
            ) from error
        async with in_transaction(DEFAULT_CONNECTION):
            await self.repository.get_dispatch_for_update(found.id)
            # 예약은 취소하면 되돌릴 수 없어 요청이 접수된 뒤에, 요청할 때 있던 것만 취소한다
            await self.classification_service.cancel_schedules(found.id, schedule_ids, account.id)
            await self.repository.mark_evaluation_edited(found.id, datetime.now(UTC))
        logger.info(
            "ai_evaluation_regenerated",
            checkup_result_id=checkup_result_id,
            transaction_id=transaction_id,
            account_id=account.id,
        )
        return AiEvaluationRegenerateResponse(
            id=checkup_result_id, evaluation_state=EvaluationState.AI_PROCESSING
        )

    async def _undo_regeneration(
        self,
        dispatch_id: int,
        transaction_id: str,
        previous_state: EvaluationState,
        account_id: int,
    ) -> None:
        """재판정을 보내지 못하면 요청 전 상태로 되돌린다. 그사이 바뀐 상태는 그대로 둔다."""
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.get_dispatch_for_update(dispatch_id)
            if not await self._is_waiting_callback(dispatch, transaction_id):
                return
            if previous_state in CLASSIFYING_EVALUATION_STATES:
                # 이전 요청의 콜백은 이미 버리기로 해서, 분류중으로 되돌리면 끝낼 콜백이 없다
                await self.classification_service.finish_failed(dispatch)
                return
            await self.classification_service.change_state(dispatch, previous_state, account_id)

    async def _find_accessible_dispatch(
        self, checkup_result_id: int, account: CurrentAccount
    ) -> CheckupResultDispatch:
        """다시 판정할 결과. 없으면 404, 다룰 수 없는 센터면 403."""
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

    async def request_summary(self, request: AiSummaryRequestData) -> None:
        """검진 결과 하나를 분류중으로 바꾸고 AI 서버에 보낸다.

        - 등록: 큐 등록. 수정·덮어쓰기: 큐 재등록, AI 서버에 없으면(404) 큐 등록
        - 못 보내면 판정을 받지 못한 것으로 분류를 끝낸다. 등록·수정 자체는 실패로 돌리지 않는다.
        - 검토 확정·발송 중·모두 발송이면 보내기만 하고 상태는 바꾸지 않는다.
        """
        dispatch = await self.repository.find_dispatch(request.checkup_result_id)
        if dispatch is None:
            logger.warning(
                "ai_summary_request_skipped", checkup_result_id=request.checkup_result_id
            )
            return
        transaction_id = new_transaction_id(
            _RE_ENQUEUE_PREFIX if request.is_update else _ENQUEUE_PREFIX
        )
        await self._start_evaluation_request(dispatch.id, transaction_id)
        if await self._send(request, transaction_id):
            return
        async with in_transaction(DEFAULT_CONNECTION):
            locked = await self.repository.get_dispatch_for_update(dispatch.id)
            if await self._is_waiting_callback(locked, transaction_id):
                await self.classification_service.finish_failed(locked)

    async def _start_evaluation_request(self, dispatch_id: int, transaction_id: str) -> None:
        """요청 번호를 남기고 분류중으로 바꾼다. 앞 판정으로 잡은 예약은 취소한다."""
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self.repository.get_dispatch_for_update(dispatch_id)
            await self._save_transaction_id(dispatch_id, transaction_id)
            if dispatch.evaluation_state in CONFIRMED_EVALUATION_STATES:
                logger.warning(
                    "ai_evaluation_state_kept",
                    dispatch_id=dispatch_id,
                    evaluation_state=dispatch.evaluation_state,
                )
                return
            await self.classification_service.change_state(
                dispatch, EvaluationState.AI_PROCESSING, None
            )
            await self.classification_service.cancel_reservations(dispatch_id)

    async def _save_transaction_id(self, dispatch_id: int, transaction_id: str) -> None:
        """요청 번호를 남긴다. 자동 재시도를 켰으면 재시도 줄도 함께 만든다."""
        await self.repository.update_evaluation_transaction_id(dispatch_id, transaction_id)
        await self.retry_service.start(dispatch_id, transaction_id)

    async def _is_waiting_callback(
        self, dispatch: CheckupResultDispatch, transaction_id: str
    ) -> bool:
        """이 요청의 콜백을 아직 기다리는지. 콜백이 왔거나 새 요청이 나갔으면 아니다.

        콜백이 왔어도 다시 요청하기로 했으면 분류중이라 재시도 줄도 본다.
        """
        return (
            dispatch.evaluation_state == EvaluationState.AI_PROCESSING
            and dispatch.evaluation_transaction_id == transaction_id
            and not await self.retry_service.has_response(transaction_id)
        )

    async def _find_evaluation_ranges(
        self, details: list[CheckupResultDetail]
    ) -> dict[int, list[SmallCheckupEvaluationRange]]:
        """해석 기준 번호마다 판정 범위. 정상 범위처럼 결과 값에 딸린 해석 기준의 것을 쓴다."""
        criteria_ids = {
            detail.small_checkup_criteria.id
            for detail in details
            if detail.small_checkup_criteria is not None
        }
        ranges: dict[int, list[SmallCheckupEvaluationRange]] = defaultdict(list)
        for evaluation_range in await self.repository.find_evaluation_ranges(criteria_ids):
            ranges[evaluation_range.small_checkup_criteria_id].append(evaluation_range)
        return ranges

    async def request_summaries(self, requests: list[AiSummaryRequestData]) -> None:
        """일괄 등록 뒤 백그라운드에서 한 건씩 보낸다. 실패해도 다음 건으로."""
        for request in requests:
            try:
                await self.request_summary(request)
            except Exception:
                logger.opt(exception=True).error(
                    "ai_summary_request_failed", checkup_result_id=request.checkup_result_id
                )

    async def receive_evaluation(
        self, request: AiEvaluationSuccessRequest
    ) -> AiEvaluationCallbackResponse:
        """AI 유소견 판정 성공 콜백. 판정 결과를 통째로 바꾸고 분류를 끝낸다.

        - 없는 검진 결과: AiCallbackResultNotFoundError (404 4040047)
        - 최신 요청 번호가 아님: 저장하지 않고 지금 상태를 돌려준다
        - 사람이 확정한 검사가 있음: 저장하지 않고 지금 상태와 저장된 판정을 돌려준다.
          오류를 주면 AI 서버가 다시 보낸다
        - 없는 소검사 코드: AiCallbackSmallCheckupNotFoundError (404 4040012)
        - 자동으로 다시 요청하기로 함: 판정만 저장하고 분류중으로 둔다
        """
        result_key = request.result_key
        # 같은 소검사 코드가 두 번 오면 마지막 것만 남긴다
        item_by_code = {item.small_checkup_code: item for item in request.evaluations}
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_evaluation_dispatch(result_key)
            if not _is_latest_evaluation(dispatch, request.transaction_id):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            if await self.classification_service.is_judgment_protected(dispatch):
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
            managed_rows = await self.classification_service.store_judgments(
                dispatch.id,
                [
                    _evaluation_row(id_by_code[code], item, result_key)
                    for code, item in item_by_code.items()
                ],
            )
            if await self.retry_service.record_response(
                dispatch,
                request.transaction_id,
                classify_outcome(row.fail_reason for row in managed_rows),
            ):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            await self.classification_service.finish(dispatch, managed_rows)
        logger.info(
            "ai_evaluation_callback_received",
            result_key=result_key,
            evaluation_state=dispatch.evaluation_state,
            evaluation_count=len(item_by_code),
        )
        return _evaluation_response(
            result_key,
            dispatch.evaluation_state,
            [
                AiEvaluationItem.model_validate(item, from_attributes=True)
                for item in item_by_code.values()
            ],
        )

    async def receive_evaluation_failure(
        self, request: AiEvaluationFailureRequest
    ) -> AiEvaluationCallbackResponse:
        """AI 유소견 판정 실패 콜백. 오류 메시지는 저장하지 않는다.

        지금 검사값으로 한 앞 판정이 있으면 그 판정으로 되돌리고, 없으면 분류실패다.
        없는 결과·최신이 아닌 요청 번호는 성공 콜백과 같이 다룬다.
        분류하는 중이 아니면 바꾸지 않고 지금 상태를 돌려준다. 자동으로 다시 요청하기로 하면
        분류중으로 둔다.
        """
        result_key = request.result_key
        async with in_transaction(DEFAULT_CONNECTION):
            dispatch = await self._find_evaluation_dispatch(result_key)
            if not _is_latest_evaluation(dispatch, request.transaction_id):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            if dispatch.evaluation_state not in CLASSIFYING_EVALUATION_STATES:
                logger.warning(
                    "ai_evaluation_callback_skipped",
                    result_key=result_key,
                    evaluation_state=dispatch.evaluation_state,
                )
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            # 요청 번호 없는 실패는 마지막 요청의 실패로 본다
            if await self.retry_service.record_response(
                dispatch,
                request.transaction_id or dispatch.evaluation_transaction_id,
                EvaluationAiRetryOutcome.PROCESSING_FAILED,
            ):
                return _evaluation_response(result_key, dispatch.evaluation_state, None)
            await self.classification_service.finish_failed(dispatch)
        logger.info(
            "ai_evaluation_failure_callback_received",
            result_key=result_key,
            evaluation_state=dispatch.evaluation_state,
        )
        return _evaluation_response(result_key, dispatch.evaluation_state, None)

    async def _find_evaluation_dispatch(self, result_key: str) -> CheckupResultDispatch:
        dispatch = await self.repository.find_dispatch_by_result_key_for_update(result_key)
        if dispatch is None:
            raise AiCallbackResultNotFoundError(f"검진결과 KEY: {result_key}")
        return dispatch

    async def _send(self, request: AiSummaryRequestData, transaction_id: str) -> bool:
        """AI 서버에 보낸다. 못 보내면 False.

        요청 번호를 남긴 뒤에 검진 결과를 읽어야, 그사이 수정된 값이 최신 요청에 실린다.
        """
        try:
            queue_request = await self._load_queue_request(request, transaction_id)
            if request.is_update:
                try:
                    await self.innerpink_client.re_enqueue(queue_request)
                except InnerpinkNotFoundError:
                    # 이전에 보내지 못해 AI 서버에 없는 건은 큐 등록으로 살린다
                    await self.innerpink_client.enqueue(queue_request)
            else:
                await self.innerpink_client.enqueue(queue_request)
        except InnerpinkRequestError:
            return False
        except Exception:
            # 여기서 끝내지 않으면 분류중에 머문다
            logger.opt(exception=True).error(
                "ai_summary_request_failed", checkup_result_id=request.checkup_result_id
            )
            return False
        return True

    async def _load_queue_request(
        self, request: AiSummaryRequestData, transaction_id: str
    ) -> QueueRequest:
        dispatch = await self.repository.get_dispatch(request.checkup_result_id)
        details = await self.repository.find_details(request.checkup_result_id)
        ranges = await self._find_evaluation_ranges(details)
        return self._queue_request(dispatch, details, ranges, transaction_id)

    def _queue_request(
        self,
        dispatch: CheckupResultDispatch,
        details: list[CheckupResultDetail],
        ranges: dict[int, list[SmallCheckupEvaluationRange]],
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
            checkup_details=[_to_evaluation_detail(detail, ranges) for detail in details],
        )

    def _walk_in_user_key(
        self, name: str, gender: int | None, birthday: date | None, phone: str
    ) -> str:
        """현장 수검자 키. 같은 사람이면 같은 값이다.

        다시 풀 일이 없어 HMAC-SHA256 으로 만든다.
        """
        text = f"{name}|{gender}|{birthday}|{phone}"
        digest = hmac.new(self.user_key_secret.encode(), text.encode(), hashlib.sha256).hexdigest()
        return _WALK_IN_USER_KEY_PREFIX + digest


def new_transaction_id(prefix: str) -> str:
    """형식 {종류}_{KST 날짜}_{uuid4 hex}. 로그에서 출처를 읽기 위한 것이고 파싱하지 않는다."""
    return f"{prefix}_{to_kst(datetime.now(UTC)):%Y%m%d}_{uuid.uuid4().hex}"


def to_queue_detail(detail: CheckupResultDetail) -> QueueCheckupDetail:
    """AI 서버에 보내는 결과 값 하나. 큐 등록은 여기에 유소견 판정에 쓰는 값을 붙인다."""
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


def _to_evaluation_detail(
    detail: CheckupResultDetail, ranges: dict[int, list[SmallCheckupEvaluationRange]]
) -> QueueEvaluationCheckupDetail:
    small_checkup = detail.small_checkup
    criteria = detail.small_checkup_criteria
    return QueueEvaluationCheckupDetail(
        **to_queue_detail(detail).model_dump(),
        is_evaluation_use=small_checkup is not None and small_checkup.is_evaluation_use,
        evaluation_name=None if small_checkup is None else small_checkup.evaluation_name,
        evaluation_group=None if small_checkup is None else small_checkup.evaluation_group,
        evaluation_sub_group=None if small_checkup is None else small_checkup.evaluation_sub_group,
        evaluation_ranges=[
            QueueEvaluationRange(
                level=_QUEUE_LEVEL_BY_LEVEL[evaluation_range.evaluation_level],
                male_min=evaluation_range.evaluation_male_min,
                male_max=evaluation_range.evaluation_male_max,
                female_min=evaluation_range.evaluation_female_min,
                female_max=evaluation_range.evaluation_female_max,
                keywords=evaluation_range.evaluation_keywords,
            )
            for evaluation_range in ([] if criteria is None else ranges.get(criteria.id, []))
        ],
    )


def _is_latest_evaluation(dispatch: CheckupResultDispatch, transaction_id: str | None) -> bool:
    """마지막으로 보낸 요청의 콜백인지. 어느 쪽 번호든 없으면 확인하지 않는다.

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
    """저장할 실패 사유. 판정이 있으면 없다. 모르는 사유도 거절하지 않고 저장한다."""
    if item.level is not None:
        return None
    if not item.fail_reason:
        # 사유 없이 오면 다시 요청하면 풀릴 수 있다고 본다
        return FAIL_REASON_AI_UNRESOLVED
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
    level = None if item.level is None else _LEVEL_BY_LEGACY[item.level]
    return EvaluationRowData(
        small_checkup_id=small_checkup_id,
        level=level,
        ai_level=level,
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
