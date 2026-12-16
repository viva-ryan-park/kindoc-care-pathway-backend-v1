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
)
from app.checkup_items.repository import CheckupItemRepository
from app.checkup_items.schemas import (
    LargeCheckupCreateData,
    LargeCheckupCreateRequest,
    LargeCheckupResponse,
    LargeCheckupTreeItem,
    LargeCheckupUpdateRequest,
    MiddleCheckupTreeItem,
)
from app.db.models import LargeCheckup
from app.enums.audit_logs import AuditAction, AuditTargetType


class CheckupItemService:
    def __init__(self, repository: CheckupItemRepository, audit_service: AuditLogService) -> None:
        self.repository = repository
        self.audit_service = audit_service

    async def list_large_checkups(self) -> list[LargeCheckupTreeItem]:
        """분류 나무. 대분류·중분류 모두 코드 뒤 숫자 순서."""
        larges = await self.repository.find_large_checkups()
        middles = await self.repository.find_middle_checkups()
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
                    large_checkup.id,
                    account_actor(account),
                    client,
                    before_value=before_value,
                    after_value=changes,
                )
        return _to_response(large_checkup)

    async def _record(
        self,
        action: AuditAction,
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
                target_type=AuditTargetType.LARGE_CHECKUP,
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
