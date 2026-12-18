"""AI 서버(이너핑크)에 종합소견 생성을 요청한다 (2026-12-18 결정).

검진 결과를 저장한 트랜잭션이 끝난 뒤에 부른다. DB 를 잠근 채 바깥 서버를 기다리지 않는다.
보낸 결과(소견생성중·소견생성실패)는 따로 트랜잭션을 열어 상태와 이력을 함께 남긴다.
"""

import hashlib
import hmac
import uuid
from datetime import UTC, date, datetime

from loguru import logger
from tortoise.transactions import in_transaction

from app.ai_summaries.exceptions import AiSummaryNotRequestedError, AiSummaryResultNotFoundError
from app.ai_summaries.repository import AiSummaryRepository
from app.ai_summaries.schemas import AiSummaryCallbackResponse, AiSummaryRequestData
from app.db.models import CheckupResultDetail, CheckupResultDispatch
from app.enums.checkup_results import CheckupType, SummaryKind, SummaryState
from app.integrations.innerpink.client import InnerpinkClient
from app.integrations.innerpink.exceptions import InnerpinkNotFoundError, InnerpinkRequestError
from app.integrations.innerpink.schemas import QueueCheckupDetail, QueueRequest
from app.lib.timezones import to_kst

# 기존 요청 번호 형식 {종류}_{KST 날짜}_{uuid4 hex} 의 종류
_ENQUEUE_PREFIX = "enq"
_RE_ENQUEUE_PREFIX = "renq"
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
# 콜백은 AI 소견을 요청한 결과에만 받는다 (2026-12-18 결정)
_CALLBACK_ACCEPTED_STATES = frozenset(
    {SummaryState.AI_SUMMARY_PROCESSING, SummaryState.AI_SUMMARY_FAIL}
)


class AiSummaryService:
    def __init__(
        self,
        repository: AiSummaryRepository,
        innerpink_client: InnerpinkClient,
        user_key_secret: str,
    ) -> None:
        self.repository = repository
        self.innerpink_client = innerpink_client
        self.user_key_secret = user_key_secret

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
        queue_request = self._queue_request(dispatch, details, request.is_update)
        is_sent = await self._send(queue_request, request.is_update)
        state = SummaryState.AI_SUMMARY_PROCESSING if is_sent else SummaryState.AI_SUMMARY_FAIL
        async with in_transaction():
            locked = await self.repository.get_dispatch_for_update(dispatch.id)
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

        - primary(AI_PRIMARY)·secondary(AI_SECONDARY) 모두 같다. 처음 소견이 두 번 와도 막지 않는다.
        - 소견이 비어 있으면 줄을 더하지 않고 소견생성실패로 본다 (기존과 다름: 기존은 완료).
        - 없는 검진 결과 키: AiSummaryResultNotFoundError (404)
        - 소견생성중·소견생성실패가 아님: AiSummaryNotRequestedError (409). 바꾸지 않는다.
        """
        return await self._receive(result_key, kind, summary)

    async def receive_failure(self, result_key: str) -> AiSummaryCallbackResponse:
        """AI 소견 생성 실패 콜백. 소견생성실패로 바꾼다. 오류는 receive_summary 와 같다."""
        return await self._receive(result_key, None, None)

    async def _receive(
        self, result_key: str, kind: SummaryKind | None, summary: str | None
    ) -> AiSummaryCallbackResponse:
        async with in_transaction():
            dispatch = await self.repository.find_dispatch_by_result_key_for_update(result_key)
            if dispatch is None:
                raise AiSummaryResultNotFoundError()
            if dispatch.summary_state not in _CALLBACK_ACCEPTED_STATES:
                raise AiSummaryNotRequestedError(details=[{"summaryState": dispatch.summary_state}])
            if kind is not None and summary is not None and summary.strip():
                # 소견은 받은 그대로 둔다 (기존과 같음)
                await self.repository.create_ai_summary(dispatch.id, summary, kind)
                state = SummaryState.AI_SUMMARY_SUCCESS
            else:
                state = SummaryState.AI_SUMMARY_FAIL
            await self.repository.update_summary_state(dispatch.id, state)
            # 변경자 없음 = 시스템 (기존과 같음)
            await self.repository.create_summary_state_log(dispatch.id, state, None)
        # 소견 내용은 남기지 않는다. 키·종류·결과만 (2026-12-18 결정)
        logger.info(
            "ai_summary_callback_received",
            result_key=result_key,
            kind=kind or "FAILURE",
            summary_state=state,
        )
        return AiSummaryCallbackResponse(result_key=result_key, summary_state=state)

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
        is_update: bool,
    ) -> QueueRequest:
        checkup_result = dispatch.checkup_result
        center = checkup_result.center
        prefix = _RE_ENQUEUE_PREFIX if is_update else _ENQUEUE_PREFIX
        return QueueRequest(
            examinee_id=checkup_result.result_key,
            transaction_id=new_transaction_id(prefix),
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
