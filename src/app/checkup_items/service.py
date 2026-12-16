from collections import defaultdict
from typing import Any

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.audit_logs.schemas import AuditActor, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_items.exceptions import (
    LargeCheckupCodeDuplicatedError,
    LargeCheckupNotFoundError,
    MiddleCheckupCodeDuplicatedError,
    MiddleCheckupNotFoundError,
    SmallCheckupCodeDuplicatedError,
    SmallCheckupCriteriaGraphTypeInvalidError,
    SmallCheckupCriteriaRangeInvalidError,
    SmallCheckupEvaluationLockedError,
    SmallCheckupNotFoundError,
)
from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import (
    CheckupCategorySummary,
    LargeCheckupCreateData,
    LargeCheckupCreateRequest,
    LargeCheckupResponse,
    LargeCheckupTreeItem,
    LargeCheckupTreeQuery,
    LargeCheckupUpdateRequest,
    MiddleCheckupCreateData,
    MiddleCheckupCreateRequest,
    MiddleCheckupResponse,
    MiddleCheckupTreeItem,
    MiddleCheckupUpdateRequest,
    SmallCheckupCreateData,
    SmallCheckupCreateRequest,
    SmallCheckupCriteriaResponse,
    SmallCheckupCriteriaUpdateRequest,
    SmallCheckupListItem,
    SmallCheckupListQuery,
    SmallCheckupMiddleSummary,
    SmallCheckupResponse,
    SmallCheckupUpdateRequest,
)
from app.db.models import LargeCheckup, MiddleCheckup, SmallCheckup, SmallCheckupCriteria
from app.enums.audit_logs import AuditAction, AuditTargetType

# 판정 항목에서 바꿀 수 있는 칸: 분류만 (대분류는 중분류를 따라 바뀐다).
_EVALUATION_CHANGEABLE_FIELDS = frozenset({"middle_checkup_id"})

# 판정 방식(detail_graph_type) → 함께 쓰는 기본 그래프 종류(basic_graph_type).
# 기존 데이터에 있는 네 짝만 받는다 (2026-12-16 결정).
# 1 min 이상 정상, 2 max 이하 정상, 3 min~max 정상, 5 정성(is_positive 로 판정).
_GRAPH_TYPE_PAIRS = {1: 3, 2: 4, 3: 2, 5: 0}

# 둘 다 있으면 최소 ≤ 최대여야 하는 칸 짝 (2026-12-16 결정).
_CRITERIA_RANGE_FIELDS = (
    ("male_min", "male_max"),
    ("female_min", "female_max"),
    ("graph_male_min", "graph_male_max"),
    ("graph_female_min", "graph_female_max"),
)


class CheckupItemService:
    def __init__(self, repository: CheckupItemRepository, audit_service: AuditLogService) -> None:
        self.repository = repository
        self.audit_service = audit_service

    async def list_large_checkups(self, query: LargeCheckupTreeQuery) -> list[LargeCheckupTreeItem]:
        """분류 트리뷰. 대분류·중분류 모두 코드 뒤 숫자 순서.

        검색어가 있으면 맞는 대분류는 중분류를 모두, 중분류만 맞는 대분류는 맞는 중분류만 담는다.
        """
        # 빈 검색어는 검색하지 않은 것과 같다.
        search = query.search or None
        larges = await self.repository.find_large_checkups(search=search)
        middles = await self.repository.find_middle_checkups(search=search)
        middles_by_large: defaultdict[int, list[MiddleCheckupTreeItem]] = defaultdict(list)
        for middle in middles:
            middles_by_large[middle.large_checkup_id].append(
                MiddleCheckupTreeItem(id=middle.id, code=middle.code, name=middle.name)
            )
        return [
            LargeCheckupTreeItem(
                id=large.id,
                code=large.code,
                name=large.name,
                middle_checkups=middles_by_large[large.id],
            )
            for large in larges
        ]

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

    async def create_large_checkup(
        self, request: LargeCheckupCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> LargeCheckupResponse:
        """대분류를 등록하고 감사 기록을 남긴다.

        - 이미 있는 코드: LargeCheckupCodeDuplicatedError (409)
        """
        try:
            async with in_transaction():
                if await self.repository.exists_large_checkup_code(request.code):
                    raise LargeCheckupCodeDuplicatedError()
                data = LargeCheckupCreateData(code=request.code, name=request.name)
                large_checkup = await self.repository.create_large_checkup(data)
                await self._record(
                    AuditAction.LARGE_CHECKUP_CREATED,
                    AuditTargetType.LARGE_CHECKUP,
                    large_checkup.id,
                    account_actor(account),
                    client,
                    after_value={"code": data.code, "name": data.name},
                )
        except IntegrityError as error:
            # 위에서 확인한 뒤 같은 코드가 동시에 저장되면 DB 고유 제약이 막는다.
            raise LargeCheckupCodeDuplicatedError() from error
        return _to_response(large_checkup)

    async def update_large_checkup(
        self,
        large_checkup_id: int,
        request: LargeCheckupUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> LargeCheckupResponse:
        """보낸 칸 가운데 바뀐 칸만 저장하고 감사 기록에 이전·새 값을 남긴다.

        코드는 바꾸지 않는다. 바뀐 칸이 없으면 저장도 기록도 하지 않는다.

        - 없는 대분류: LargeCheckupNotFoundError (404)
        """
        async with in_transaction():
            large_checkup = await self.repository.get_large_checkup(large_checkup_id)
            if large_checkup is None:
                raise LargeCheckupNotFoundError()
            sent = request.model_dump(by_alias=False, exclude_none=True)
            changes = {
                name: value for name, value in sent.items() if getattr(large_checkup, name) != value
            }
            if changes:
                before_value = {name: getattr(large_checkup, name) for name in changes}
                await self.repository.update_large_checkup(large_checkup, changes)
                await self._record(
                    AuditAction.LARGE_CHECKUP_UPDATED,
                    AuditTargetType.LARGE_CHECKUP,
                    large_checkup.id,
                    account_actor(account),
                    client,
                    before_value=before_value,
                    after_value=changes,
                )
        return _to_response(large_checkup)

    async def create_middle_checkup(
        self, request: MiddleCheckupCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> MiddleCheckupResponse:
        """중분류를 등록하고 감사 기록을 남긴다.

        - 없는 대분류: LargeCheckupNotFoundError (404)
        - 이미 있는 코드: MiddleCheckupCodeDuplicatedError (409)
        """
        try:
            async with in_transaction():
                await self._ensure_large_checkup(request.large_checkup_id)
                if await self.repository.exists_middle_checkup_code(request.code):
                    raise MiddleCheckupCodeDuplicatedError()
                data = MiddleCheckupCreateData(
                    code=request.code,
                    name=request.name,
                    large_checkup_id=request.large_checkup_id,
                )
                middle_checkup = await self.repository.create_middle_checkup(data)
                await self._record(
                    AuditAction.MIDDLE_CHECKUP_CREATED,
                    AuditTargetType.MIDDLE_CHECKUP,
                    middle_checkup.id,
                    account_actor(account),
                    client,
                    after_value={
                        "code": data.code,
                        "name": data.name,
                        "large_checkup_id": data.large_checkup_id,
                    },
                )
        except IntegrityError as error:
            # 위에서 확인한 뒤 같은 코드가 동시에 저장되면 DB 고유 제약이 막는다.
            raise MiddleCheckupCodeDuplicatedError() from error
        return _to_middle_response(middle_checkup)

    async def update_middle_checkup(
        self,
        middle_checkup_id: int,
        request: MiddleCheckupUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> MiddleCheckupResponse:
        """보낸 칸 가운데 바뀐 칸만 저장하고 감사 기록에 이전·새 값을 남긴다.

        코드는 바꾸지 않는다. 대분류를 옮기면 하위 소분류의 대분류도 함께 바꾼다
        (소분류도 대분류 번호를 가진다). 판정 항목인 소분류도 상위 분류는 바꿀 수 있다
        (2026-12-16 결정). 바뀐 칸이 없으면 저장도 기록도 하지 않는다.

        - 없는 중분류: MiddleCheckupNotFoundError (404)
        - 옮길 대분류가 없음: LargeCheckupNotFoundError (404)
        """
        async with in_transaction():
            middle_checkup = await self.repository.get_middle_checkup(middle_checkup_id)
            if middle_checkup is None:
                raise MiddleCheckupNotFoundError()
            sent = request.model_dump(by_alias=False, exclude_none=True)
            changes = {
                name: value
                for name, value in sent.items()
                if getattr(middle_checkup, name) != value
            }
            if "large_checkup_id" in changes:
                await self._ensure_large_checkup(changes["large_checkup_id"])
            if changes:
                before_value = {name: getattr(middle_checkup, name) for name in changes}
                await self.repository.update_middle_checkup(middle_checkup, changes)
                if "large_checkup_id" in changes:
                    await self.repository.update_small_checkups_large_checkup(
                        middle_checkup.id, changes["large_checkup_id"]
                    )
                await self._record(
                    AuditAction.MIDDLE_CHECKUP_UPDATED,
                    AuditTargetType.MIDDLE_CHECKUP,
                    middle_checkup.id,
                    account_actor(account),
                    client,
                    before_value=before_value,
                    after_value=changes,
                )
        return _to_middle_response(middle_checkup)

    async def get_small_checkup(self, small_checkup_id: int) -> SmallCheckupResponse:
        """- 없는 소분류: SmallCheckupNotFoundError (404)"""
        small_checkup = await self.repository.get_small_checkup(small_checkup_id)
        if small_checkup is None:
            raise SmallCheckupNotFoundError()
        criteria = await self.repository.get_active_criteria(small_checkup_id)
        return _to_small_response(small_checkup, criteria)

    async def create_small_checkup(
        self, request: SmallCheckupCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> SmallCheckupResponse:
        """소분류를 등록하고 감사 기록을 남긴다. 대분류는 중분류의 대분류로 정한다.

        화면에서 만든 항목은 판정 항목이 아니다 (is_evaluation_use 는 모델 기본값 거짓).

        - 없는 중분류: MiddleCheckupNotFoundError (404)
        - 이미 있는 코드: SmallCheckupCodeDuplicatedError (409)
        """
        try:
            async with in_transaction():
                middle_checkup = await self._middle_checkup(request.middle_checkup_id)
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
        async with in_transaction():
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
                middle_checkup = await self._middle_checkup(changes["middle_checkup_id"])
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
        남기지 않는다. 감사 기록은 소분류를 대상으로 바뀐 칸만 남긴다.

        - 없는 소분류: SmallCheckupNotFoundError (404)
        - 판정 항목: SmallCheckupEvaluationLockedError (422)
        - 판정 방식과 기본 그래프 종류가 짝이 아님: SmallCheckupCriteriaGraphTypeInvalidError (422)
        - 최소가 최대보다 큼: SmallCheckupCriteriaRangeInvalidError (422)
        """
        values = request.model_dump(by_alias=False)
        async with in_transaction():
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
            criteria = await self.repository.replace_criteria(small_checkup_id, values)
            await self._record(
                AuditAction.SMALL_CHECKUP_CRITERIA_UPDATED,
                AuditTargetType.SMALL_CHECKUP,
                small_checkup_id,
                account_actor(account),
                client,
                before_value=before_value,
                after_value=after_value,
            )
        return _to_criteria_response(criteria)

    async def _middle_checkup(self, middle_checkup_id: int) -> MiddleCheckup:
        middle_checkup = await self.repository.get_middle_checkup(middle_checkup_id)
        if middle_checkup is None:
            raise MiddleCheckupNotFoundError()
        return middle_checkup

    async def _ensure_large_checkup(self, large_checkup_id: int) -> None:
        if await self.repository.get_large_checkup(large_checkup_id) is None:
            raise LargeCheckupNotFoundError()

    async def _record(
        self,
        action: AuditAction,
        target_type: AuditTargetType,
        target_id: int,
        actor: AuditActor,
        client: ClientInfo,
        *,
        before_value: dict[str, Any] | None = None,
        after_value: dict[str, Any] | None = None,
    ) -> None:
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=actor,
                target_type=target_type,
                target_id=str(target_id),
                before_value=before_value,
                after_value=after_value,
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )


def _to_response(large_checkup: LargeCheckup) -> LargeCheckupResponse:
    return LargeCheckupResponse(
        id=large_checkup.id, code=large_checkup.code, name=large_checkup.name
    )


def _to_middle_response(middle_checkup: MiddleCheckup) -> MiddleCheckupResponse:
    return MiddleCheckupResponse(
        id=middle_checkup.id,
        code=middle_checkup.code,
        name=middle_checkup.name,
        large_checkup_id=middle_checkup.large_checkup_id,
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


def _to_small_response(
    small_checkup: SmallCheckup, criteria: SmallCheckupCriteria | None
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
    )
