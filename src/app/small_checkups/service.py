import math
from typing import Any

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.audit_logs.schemas import AuditActor, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_items.service import CheckupItemService
from app.db.config import DEFAULT_CONNECTION
from app.db.models import SmallCheckup, SmallCheckupCriteria, SmallCheckupEvaluationRange
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_results import EvaluationLevel
from app.small_checkups.exceptions import (
    SmallCheckupCodeDuplicatedError,
    SmallCheckupCriteriaGraphTypeInvalidError,
    SmallCheckupCriteriaRangeInvalidError,
    SmallCheckupEvaluationLockedError,
    SmallCheckupNotFoundError,
)
from app.small_checkups.repository import SmallCheckupRepository
from app.small_checkups.schemas import (
    CheckupCategorySummary,
    SmallCheckupCreateData,
    SmallCheckupCreateRequest,
    SmallCheckupCriteriaHistoryItem,
    SmallCheckupCriteriaResponse,
    SmallCheckupCriteriaUpdateRequest,
    SmallCheckupEvaluationRangeItem,
    SmallCheckupListItem,
    SmallCheckupListQuery,
    SmallCheckupMiddleSummary,
    SmallCheckupResponse,
    SmallCheckupUpdateRequest,
)

# 판정 항목에서 바꿀 수 있는 칸: 분류만 (대분류는 중분류를 따라 바뀐다).
_EVALUATION_CHANGEABLE_FIELDS = frozenset({"middle_checkup_id"})

# 판정 방식(detail_graph_type) → 함께 쓰는 기본 그래프 종류(basic_graph_type).
# 정해진 네 짝만 받는다.
# 1 min 이상 정상, 2 max 이하 정상, 3 min~max 정상, 5 정성(is_positive 로 판정).
_GRAPH_TYPE_PAIRS = {1: 3, 2: 4, 3: 2, 5: 0}

# 둘 다 있으면 최소 ≤ 최대여야 하는 칸 짝.
_CRITERIA_RANGE_FIELDS = (
    ("male_min", "male_max"),
    ("female_min", "female_max"),
    ("graph_male_min", "graph_male_max"),
    ("graph_female_min", "graph_female_max"),
)

# 판정 범위를 보여 주는 등급 순서: 정상, 경계, 질환의심.
_EVALUATION_LEVEL_ORDER = (EvaluationLevel.LOW, EvaluationLevel.MEDIUM, EvaluationLevel.HIGH)


class SmallCheckupService:
    def __init__(
        self,
        repository: SmallCheckupRepository,
        audit_service: AuditLogService,
        checkup_item_service: CheckupItemService,
    ) -> None:
        self.repository = repository
        self.audit_service = audit_service
        self.checkup_item_service = checkup_item_service

    async def list_small_checkups(self, query: SmallCheckupListQuery) -> list[SmallCheckupListItem]:
        """소분류 목록. 코드 뒤 숫자 순서, 조건은 모두 AND.

        대분류와 중분류를 함께 주면 둘 다 맞는 것만 나온다 (중분류가 그 대분류 아래가 아니면
        빈 목록). 없는 분류 번호도 오류 없이 빈 목록이다.
        """
        small_checkups = await self.repository.find_small_checkups(
            large_checkup_id=query.large_checkup_id,
            middle_checkup_id=query.middle_checkup_id,
            # 빈 검색어는 검색하지 않은 것과 같다.
            search=query.search or None,
            is_active=query.is_active,
            is_result_use=query.is_result_use,
            is_evaluation_use=query.is_evaluation_use,
        )
        return [_to_small_list_item(small_checkup) for small_checkup in small_checkups]

    async def get_small_checkup(self, small_checkup_id: int) -> SmallCheckupResponse:
        """- 없는 소분류: SmallCheckupNotFoundError (404)"""
        small_checkup = await self.repository.get_small_checkup(small_checkup_id)
        if small_checkup is None:
            raise SmallCheckupNotFoundError()
        criteria = await self.repository.get_active_criteria(small_checkup_id)
        evaluation_ranges = (
            [] if criteria is None else await self.repository.find_evaluation_ranges(criteria.id)
        )
        return _to_small_response(small_checkup, criteria, evaluation_ranges)

    async def list_criteria_histories(
        self, small_checkup_id: int
    ) -> list[SmallCheckupCriteriaHistoryItem]:
        """해석 기준 변경 이력. 판정 항목도 똑같이 준다.

        - 없는 소분류: SmallCheckupNotFoundError (404)
        """
        if not await self.repository.exists_small_checkup(small_checkup_id):
            raise SmallCheckupNotFoundError()
        return [
            _to_criteria_history_item(criteria)
            for criteria in await self.repository.find_criteria_histories(small_checkup_id)
        ]

    async def create_small_checkup(
        self, request: SmallCheckupCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> SmallCheckupResponse:
        """소분류를 등록하고 감사 기록을 남긴다. 대분류는 중분류의 대분류로 정한다.

        화면에서 만든 항목은 판정 항목이 아니다 (is_evaluation_use 는 모델 기본값 거짓).

        - 없는 중분류: MiddleCheckupNotFoundError (404)
        - 이미 있는 코드: SmallCheckupCodeDuplicatedError (409)
        """
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                middle_checkup = await self.checkup_item_service.get_middle_checkup(
                    request.middle_checkup_id
                )
                if await self.repository.exists_small_checkup_code(request.code):
                    raise SmallCheckupCodeDuplicatedError()
                data = SmallCheckupCreateData(
                    code=request.code,
                    name=request.name,
                    large_checkup_id=middle_checkup.large_checkup_id,
                    middle_checkup_id=middle_checkup.id,
                    unit=request.unit,
                    value_type=request.value_type,
                    is_active=request.is_active,
                    is_result_use=request.is_result_use,
                )
                small_checkup = await self.repository.create_small_checkup(data)
                await self._record(
                    AuditAction.SMALL_CHECKUP_CREATED,
                    AuditTargetType.SMALL_CHECKUP,
                    small_checkup.id,
                    account_actor(account),
                    client,
                    after_value=_small_create_values(data),
                )
        except IntegrityError as error:
            # 위에서 확인한 뒤 같은 코드가 동시에 저장되면 DB 고유 제약이 막는다.
            raise SmallCheckupCodeDuplicatedError() from error
        return await self.get_small_checkup(small_checkup.id)

    async def update_small_checkup(
        self,
        small_checkup_id: int,
        request: SmallCheckupUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> SmallCheckupResponse:
        """보낸 칸 가운데 바뀐 칸만 저장하고 감사 기록에 이전·새 값을 남긴다.

        코드는 바꾸지 않는다. 중분류를 옮기면 대분류도 그 중분류의 대분류로 바꾼다.
        판정 항목은 분류 말고 다른 칸이 바뀌면 거절한다. 지금 값과 같은 칸은 보내도 된다.
        바뀐 칸이 없으면 저장도 기록도 하지 않는다.

        - 없는 소분류: SmallCheckupNotFoundError (404)
        - 옮길 중분류가 없음: MiddleCheckupNotFoundError (404)
        - 판정 항목의 분류 말고 다른 칸을 바꿈: SmallCheckupEvaluationLockedError (422)
        """
        async with in_transaction(DEFAULT_CONNECTION):
            small_checkup = await self.repository.get_small_checkup(small_checkup_id)
            if small_checkup is None:
                raise SmallCheckupNotFoundError()
            sent = request.model_dump(by_alias=False, exclude_none=True)
            changes = {
                name: value for name, value in sent.items() if getattr(small_checkup, name) != value
            }
            if small_checkup.is_evaluation_use and set(changes) - _EVALUATION_CHANGEABLE_FIELDS:
                raise SmallCheckupEvaluationLockedError()
            if "middle_checkup_id" in changes:
                middle_checkup = await self.checkup_item_service.get_middle_checkup(
                    changes["middle_checkup_id"]
                )
                if middle_checkup.large_checkup_id != small_checkup.large_checkup_id:
                    changes["large_checkup_id"] = middle_checkup.large_checkup_id
            if changes:
                before_value = {name: getattr(small_checkup, name) for name in changes}
                await self.repository.update_small_checkup(small_checkup, changes)
                await self._record(
                    AuditAction.SMALL_CHECKUP_UPDATED,
                    AuditTargetType.SMALL_CHECKUP,
                    small_checkup.id,
                    account_actor(account),
                    client,
                    before_value=before_value,
                    after_value=changes,
                )
        return await self.get_small_checkup(small_checkup_id)

    async def replace_small_checkup_criteria(
        self,
        small_checkup_id: int,
        request: SmallCheckupCriteriaUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> SmallCheckupCriteriaResponse:
        """해석 기준을 통째로 바꾼다. 지금 기준을 끄고 새 행을 넣는다.

        기준이 없으면 첫 행을 만든다. 보낸 값이 지금 기준과 모두 같으면 새 행도 기록도
        남기지 않는다 (사유도 쓰지 않는다). 새 행과 감사 기록에 바꾼 관리자와 사유를 남긴다.
        감사 기록은 소분류를 대상으로 바뀐 칸만 남긴다.

        - 없는 소분류: SmallCheckupNotFoundError (404)
        - 판정 항목: SmallCheckupEvaluationLockedError (422)
        - 판정 방식과 기본 그래프 종류가 짝이 아님: SmallCheckupCriteriaGraphTypeInvalidError (422)
        - 최소가 최대보다 큼: SmallCheckupCriteriaRangeInvalidError (422)
        """
        values = request.model_dump(by_alias=False, exclude={"reason"})
        async with in_transaction(DEFAULT_CONNECTION):
            small_checkup = await self.repository.get_small_checkup_for_update(small_checkup_id)
            if small_checkup is None:
                raise SmallCheckupNotFoundError()
            if small_checkup.is_evaluation_use:
                raise SmallCheckupEvaluationLockedError()
            _check_criteria(values)
            current = await self.repository.get_active_criteria(small_checkup_id)
            if current is None:
                before_value = None
                after_value = values
            else:
                after_value = {
                    name: value for name, value in values.items() if getattr(current, name) != value
                }
                if not after_value:
                    return _to_criteria_response(current)
                before_value = {name: getattr(current, name) for name in after_value}
            criteria = await self.repository.replace_criteria(
                small_checkup_id, values, account_id=account.id, reason=request.reason
            )
            await self._record(
                AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED,
                AuditTargetType.SMALL_CHECKUP,
                small_checkup_id,
                account_actor(account),
                client,
                reason=request.reason,
                before_value=before_value,
                after_value=after_value,
            )
        return _to_criteria_response(criteria)

    async def _record(
        self,
        action: AuditAction,
        target_type: AuditTargetType,
        target_id: int,
        actor: AuditActor,
        client: ClientInfo,
        *,
        reason: str | None = None,
        before_value: dict[str, Any] | None = None,
        after_value: dict[str, Any] | None = None,
    ) -> None:
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=actor,
                target_type=target_type,
                target_id=str(target_id),
                reason=reason,
                before_value=before_value,
                after_value=after_value,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )


def _to_small_list_item(small_checkup: SmallCheckup) -> SmallCheckupListItem:
    middle_checkup = small_checkup.middle_checkup
    return SmallCheckupListItem(
        id=small_checkup.id,
        code=small_checkup.code,
        name=small_checkup.name,
        middle_checkup=SmallCheckupMiddleSummary(id=middle_checkup.id, name=middle_checkup.name),
        unit=small_checkup.unit,
        is_result_use=small_checkup.is_result_use,
        is_evaluation_use=small_checkup.is_evaluation_use,
        is_active=small_checkup.is_active,
    )


def _small_create_values(data: SmallCheckupCreateData) -> dict[str, Any]:
    """감사 기록에 남길 등록 값. 키는 DB 칸 이름이다."""
    return {
        "code": data.code,
        "name": data.name,
        "large_checkup_id": data.large_checkup_id,
        "middle_checkup_id": data.middle_checkup_id,
        "unit": data.unit,
        "value_type": data.value_type,
        "is_active": data.is_active,
        "is_result_use": data.is_result_use,
    }


def _check_criteria(values: dict[str, Any]) -> None:
    if _GRAPH_TYPE_PAIRS.get(values["detail_graph_type"]) != values["basic_graph_type"]:
        raise SmallCheckupCriteriaGraphTypeInvalidError()
    for min_name, max_name in _CRITERIA_RANGE_FIELDS:
        minimum, maximum = values[min_name], values[max_name]
        if minimum is not None and maximum is not None and minimum > maximum:
            raise SmallCheckupCriteriaRangeInvalidError()


def _to_criteria_history_item(criteria: SmallCheckupCriteria) -> SmallCheckupCriteriaHistoryItem:
    return SmallCheckupCriteriaHistoryItem(
        id=criteria.id,
        changed_at=criteria.created_at,
        account_name=criteria.account.name if criteria.account is not None else None,
        reason=criteria.reason,
        is_active=criteria.is_active,
        male_min=criteria.male_min,
        male_max=criteria.male_max,
        female_min=criteria.female_min,
        female_max=criteria.female_max,
        graph_male_min=criteria.graph_male_min,
        graph_male_max=criteria.graph_male_max,
        graph_female_min=criteria.graph_female_min,
        graph_female_max=criteria.graph_female_max,
        basic_graph_type=criteria.basic_graph_type,
        detail_graph_type=criteria.detail_graph_type,
        is_positive=criteria.is_positive,
    )


def _to_criteria_response(criteria: SmallCheckupCriteria) -> SmallCheckupCriteriaResponse:
    return SmallCheckupCriteriaResponse(
        male_min=criteria.male_min,
        male_max=criteria.male_max,
        female_min=criteria.female_min,
        female_max=criteria.female_max,
        graph_male_min=criteria.graph_male_min,
        graph_male_max=criteria.graph_male_max,
        graph_female_min=criteria.graph_female_min,
        graph_female_max=criteria.graph_female_max,
        basic_graph_type=criteria.basic_graph_type,
        detail_graph_type=criteria.detail_graph_type,
        is_positive=criteria.is_positive,
    )


def _evaluation_range_order(
    evaluation_range: SmallCheckupEvaluationRange,
) -> tuple[int, float]:
    """등급 순서, 같은 등급은 낮은 범위 먼저. 최소가 비면 아래로 끝이 없는 범위다."""
    minimum = evaluation_range.evaluation_male_min
    return (
        _EVALUATION_LEVEL_ORDER.index(evaluation_range.evaluation_level),
        -math.inf if minimum is None else minimum,
    )


def _to_evaluation_range_item(
    evaluation_range: SmallCheckupEvaluationRange,
) -> SmallCheckupEvaluationRangeItem:
    return SmallCheckupEvaluationRangeItem(
        level=evaluation_range.evaluation_level,
        male_min=evaluation_range.evaluation_male_min,
        male_max=evaluation_range.evaluation_male_max,
        female_min=evaluation_range.evaluation_female_min,
        female_max=evaluation_range.evaluation_female_max,
        keywords=evaluation_range.evaluation_keywords,
    )


def _to_small_response(
    small_checkup: SmallCheckup,
    criteria: SmallCheckupCriteria | None,
    evaluation_ranges: list[SmallCheckupEvaluationRange],
) -> SmallCheckupResponse:
    large_checkup = small_checkup.large_checkup
    middle_checkup = small_checkup.middle_checkup
    return SmallCheckupResponse(
        id=small_checkup.id,
        code=small_checkup.code,
        name=small_checkup.name,
        large_checkup=CheckupCategorySummary(
            id=large_checkup.id, code=large_checkup.code, name=large_checkup.name
        ),
        middle_checkup=CheckupCategorySummary(
            id=middle_checkup.id, code=middle_checkup.code, name=middle_checkup.name
        ),
        unit=small_checkup.unit,
        value_type=small_checkup.value_type,
        is_active=small_checkup.is_active,
        is_result_use=small_checkup.is_result_use,
        is_evaluation_use=small_checkup.is_evaluation_use,
        criteria=None if criteria is None else _to_criteria_response(criteria),
        evaluation_ranges=[
            _to_evaluation_range_item(evaluation_range)
            for evaluation_range in sorted(evaluation_ranges, key=_evaluation_range_order)
        ],
    )
