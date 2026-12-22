from typing import Any

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.audit_logs.schemas import AuditActor, AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.exceptions import (
    CenterCodeDuplicatedError,
    CenterCodeNotFoundError,
    CenterInUseError,
    CenterNotOperatingError,
    CheckupCenterNotFoundError,
    HospitalCategoryNotFoundError,
)
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.schemas import (
    AccessibleCenterItem,
    CenterGroupResponse,
    CheckupCenterCreateData,
    CheckupCenterCreateRequest,
    CheckupCenterListItem,
    CheckupCenterListQuery,
    CheckupCenterResponse,
    CheckupCenterUpdateRequest,
)
from app.core.pagination import to_page_response
from app.core.responses import PageResponse
from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupCenter
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_centers import CenterAccessScope


class CheckupCenterService:
    def __init__(self, repository: CheckupCenterRepository, audit_service: AuditLogService) -> None:
        self.repository = repository
        self.audit_service = audit_service

    async def list_checkup_centers(
        self, query: CheckupCenterListQuery
    ) -> PageResponse[CheckupCenterListItem]:
        """센터 목록. 없는 병원카테고리 코드로 거르면 HospitalCategoryNotFoundError (404)."""
        hospital_category_id = None
        if query.category is not None:
            hospital_category = await self.repository.get_hospital_category_by_code(query.category)
            if hospital_category is None:
                raise HospitalCategoryNotFoundError()
            hospital_category_id = hospital_category.id
        page = await self.repository.find_checkup_centers_paged(
            query,
            search=query.search,
            hospital_category_id=hospital_category_id,
            is_operation=query.is_operation,
            group_id=query.group_id,
        )
        return to_page_response(page, _to_list_item)

    async def get_center_id_by_code(self, code: str) -> int:
        """병원코드로 센터 번호를 찾는다. 다른 도메인이 코드를 입력받을 때 쓴다.

        기존 가입과 같이 대문자로 바꿔 찾는다. 운영 여부는 보지 않는다.
        - 없는 코드: CenterCodeNotFoundError (404)
        """
        center = await self.repository.get_checkup_center_by_code(code.upper())
        if center is None:
            raise CenterCodeNotFoundError()
        center_id: int = center.id
        return center_id

    async def find_center_names(self, center_ids: list[int]) -> dict[int, str]:
        """센터 번호별 병원명. 다른 도메인이 번호만 가진 기록에 병원명을 붙일 때 쓴다.

        지워진 센터는 빠진다. 빈 목록이면 조회하지 않는다.
        """
        if not center_ids:
            return {}
        centers = await self.repository.find_centers_by_ids(center_ids)
        return {center.id: center.name_kor for center in centers}

    async def ensure_center_operating(self, center_id: int) -> None:
        """운영 중인 센터인지 확인한다. 다른 도메인이 센터를 고를 때 쓴다.

        - 없는 센터: CheckupCenterNotFoundError (404)
        - 운영하지 않는 센터: CenterNotOperatingError (422)
        """
        center = await self.repository.get_checkup_center(center_id)
        if center is None:
            raise CheckupCenterNotFoundError()
        if not center.is_operation:
            raise CenterNotOperatingError()

    async def find_accessible_center_ids(self, account: CurrentAccount) -> list[int] | None:
        """계정이 데이터를 다룰 수 있는 센터 번호. 다른 도메인이 목록·상세·등록 범위를 정할 때 쓴다.

        - 관리자: None (모든 센터. 운영 여부를 보지 않는다)
        - 병원 담당자: 소속 센터의 access_scope 를 따르고, 운영하지 않는 센터는 뺀다
          (조회·등록·수정 모두 못 한다).
          - CENTER: 소속 센터만 (병원대분류가 있어도)
          - CENTER_GROUP: 소속 센터와 같은 병원대분류의 센터
        - 소속 센터가 없으면 빈 목록
        """
        if account.account_role == AccountRole.ADMIN:
            return None
        if account.center_id is None:
            return []
        center = await self.repository.get_checkup_center(account.center_id)
        if center is None:
            return []
        # CENTER_GROUP 인데 병원대분류가 없는 센터는 저장되지 않게 한다. 있더라도 소속 센터만 준다.
        if center.access_scope == CenterAccessScope.CENTER_GROUP and center.group_id is not None:
            return await self.repository.find_operating_center_ids_in_group(center.group_id)
        center_id: int = center.id
        return [center_id] if center.is_operation else []

    async def list_accessible_centers(self, account: CurrentAccount) -> list[AccessibleCenterItem]:
        """계정이 볼 수 있는 센터 (2026-12-17 결정). 범위는 find_accessible_center_ids 와 같다.

        관리자는 운영하지 않는 센터도 받는다. 목록에서 그 센터의 결과도 보기 때문이다.
        운영 여부를 함께 주어 화면이 등록·수정 선택지에서 운영하지 않는 센터를 뺄 수 있게 한다.
        """
        center_ids = await self.find_accessible_center_ids(account)
        if center_ids == []:
            return []
        return [
            AccessibleCenterItem(
                id=center.id,
                code=center.code,
                name=center.name_kor,
                is_operation=center.is_operation,
            )
            for center in await self.repository.find_centers_by_ids(center_ids)
        ]

    async def get_checkup_center(self, center_id: int) -> CheckupCenterResponse:
        center = await self.repository.get_checkup_center(center_id)
        if center is None:
            raise CheckupCenterNotFoundError()
        return _to_response(center)

    async def create_checkup_center(
        self, request: CheckupCenterCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> CheckupCenterResponse:
        """센터를 등록하고 감사 기록을 남긴다.

        기존과 같이 병원카테고리 → 병원대분류 → 병원코드 순서로 본다.

        - 없는 병원카테고리 이름: HospitalCategoryNotFoundError (404)
        - 이미 있는 병원코드: CenterCodeDuplicatedError (409)
        """
        actor = account_actor(account)
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                hospital_category_id = await self._hospital_category_id(request.category)
                group_id = await self._group_id(request.is_group, request.group_name, actor, client)
                if await self.repository.exists_checkup_center_code(request.code):
                    raise CenterCodeDuplicatedError()
                data = CheckupCenterCreateData(
                    code=request.code,
                    name_kor=request.name,
                    hospital_category_id=hospital_category_id,
                    tel=request.tel,
                    address_full=request.address,
                    group_id=group_id,
                    is_operation=request.is_operation,
                )
                center = await self.repository.create_checkup_center(data)
                await self._record(
                    AuditAction.CENTER_CREATED,
                    AuditTargetType.CHECKUP_CENTER,
                    center.id,
                    actor,
                    client,
                    after_value=_audit_values(data),
                )
        except IntegrityError as error:
            # 위에서 확인한 뒤 같은 병원코드가 동시에 저장되면 DB 고유 제약이 막는다.
            raise CenterCodeDuplicatedError() from error
        return await self.get_checkup_center(center.id)

    async def update_checkup_center(
        self,
        center_id: int,
        request: CheckupCenterUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> CheckupCenterResponse:
        """보낸 칸 가운데 바뀐 칸만 저장하고 감사 기록에 이전·새 값을 남긴다.

        바뀐 칸이 없으면 저장도 기록도 하지 않는다. 확인 순서와 오류는 등록과 같고,
        없는 센터는 CheckupCenterNotFoundError (404).
        """
        actor = account_actor(account)
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                center = await self.repository.get_checkup_center(center_id)
                if center is None:
                    raise CheckupCenterNotFoundError()
                changes = await self._changes(center, request, actor, client)
                if "code" in changes and await self.repository.exists_checkup_center_code(
                    changes["code"], exclude_center_id=center.id
                ):
                    raise CenterCodeDuplicatedError()
                if changes:
                    before_value = {name: getattr(center, name) for name in changes}
                    await self.repository.update_checkup_center(center, changes)
                    await self._record(
                        AuditAction.CENTER_UPDATED,
                        AuditTargetType.CHECKUP_CENTER,
                        center.id,
                        actor,
                        client,
                        before_value=before_value,
                        after_value=changes,
                    )
        except IntegrityError as error:
            # 위에서 확인한 뒤 같은 병원코드가 동시에 저장되면 DB 고유 제약이 막는다.
            raise CenterCodeDuplicatedError() from error
        return await self.get_checkup_center(center_id)

    async def ensure_center_code_available(self, code: str) -> None:
        """새 센터에 쓸 수 있는 병원코드인지 확인한다.

        이미 있으면 CenterCodeDuplicatedError (409).
        """
        if await self.repository.exists_checkup_center_code(code):
            raise CenterCodeDuplicatedError()

    async def delete_checkup_center(
        self, center_id: int, account: CurrentAccount, client: ClientInfo
    ) -> None:
        """센터를 지우고 지우기 전 값을 감사 기록에 남긴다. 병원대분류는 그대로 둔다.

        - 없는 센터: CheckupCenterNotFoundError (404)
        - 계정이 붙은 센터: CenterInUseError (409)
        """
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                center = await self.repository.get_checkup_center(center_id)
                if center is None:
                    raise CheckupCenterNotFoundError()
                before_value = _center_values(center)
                await self.repository.delete_checkup_center(center)
                await self._record(
                    AuditAction.CENTER_DELETED,
                    AuditTargetType.CHECKUP_CENTER,
                    center_id,
                    account_actor(account),
                    client,
                    before_value=before_value,
                )
        except IntegrityError as error:
            # 계정이 붙은 센터는 외래키(RESTRICT)가 막는다.
            raise CenterInUseError() from error

    async def list_center_groups(self) -> list[CenterGroupResponse]:
        groups = await self.repository.find_center_groups()
        return [CenterGroupResponse(id=group.id, name=group.group_name) for group in groups]

    async def _changes(
        self,
        center: CheckupCenter,
        request: CheckupCenterUpdateRequest,
        actor: AuditActor,
        client: ClientInfo,
    ) -> dict[str, Any]:
        """보낸 칸을 DB 칸 이름과 값으로 바꾸고, 지금 값과 다른 것만 돌려준다."""
        sent = request.model_dump(by_alias=False, exclude_none=True)
        values: dict[str, Any] = {}
        if "name" in sent:
            values["name_kor"] = sent["name"]
        if "code" in sent:
            values["code"] = sent["code"]
        if "category" in sent:
            values["hospital_category_id"] = await self._hospital_category_id(sent["category"])
        if "is_group" in sent:
            values["group_id"] = await self._group_id(
                sent["is_group"], sent["group_name"], actor, client
            )
        if "tel" in sent:
            values["tel"] = sent["tel"]
        if "address" in sent:
            values["address_full"] = sent["address"]
        if "is_operation" in sent:
            values["is_operation"] = sent["is_operation"]
        return {name: value for name, value in values.items() if getattr(center, name) != value}

    async def _hospital_category_id(self, name: str) -> int:
        hospital_category = await self.repository.get_hospital_category_by_name(name)
        if hospital_category is None:
            raise HospitalCategoryNotFoundError()
        hospital_category_id: int = hospital_category.id
        return hospital_category_id

    async def _group_id(
        self, is_group: bool, group_name: str, actor: AuditActor, client: ClientInfo
    ) -> int | None:
        """병원대분류 번호. 없으면 None. 이름으로 찾고 없으면 만들어 감사 기록을 남긴다."""
        # 기존과 같이 병원대분류가 없으면 이름을 보내도 쓰지 않는다.
        if not is_group:
            return None
        group, is_created = await self.repository.get_or_create_center_group(group_name)
        if is_created:
            await self._record(
                AuditAction.CENTER_GROUP_CREATED,
                AuditTargetType.CENTER_GROUP,
                group.id,
                actor,
                client,
                after_value={"group_name": group.group_name},
            )
        group_id: int = group.id
        return group_id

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


def _audit_values(data: CheckupCenterCreateData) -> dict[str, Any]:
    """감사 기록에 남길 등록 값. 키는 DB 칸 이름이다."""
    return {
        "code": data.code,
        "name_kor": data.name_kor,
        "hospital_category_id": data.hospital_category_id,
        "tel": data.tel,
        "address_full": data.address_full,
        "group_id": data.group_id,
        "is_operation": data.is_operation,
    }


def _center_values(center: CheckupCenter) -> dict[str, Any]:
    """감사 기록에 남길 저장된 센터 값. 등록 때 남기는 칸과 같다."""
    return {
        "code": center.code,
        "name_kor": center.name_kor,
        "hospital_category_id": center.hospital_category_id,
        "tel": center.tel,
        "address_full": center.address_full,
        "group_id": center.group_id,
        "is_operation": center.is_operation,
    }


def _to_response(center: CheckupCenter) -> CheckupCenterResponse:
    return CheckupCenterResponse(
        id=center.id,
        name=center.name_kor,
        code=center.code,
        category=center.hospital_category.name,
        tel=center.tel,
        address=center.address_full,
        is_group=center.group is not None,
        group_name=_group_name(center),
        is_operation=center.is_operation,
    )


def _group_name(center: CheckupCenter) -> str:
    # 기존 관리자 API 와 같이 병원대분류가 없으면 빈 문자열.
    return center.group.group_name if center.group is not None else ""


def _to_list_item(center: CheckupCenter) -> CheckupCenterListItem:
    # 응답 칸 이름이 모델 칸 이름과 달라(name_kor → name 등) model_validate 대신 직접 바꾼다.
    return CheckupCenterListItem(
        id=center.id,
        name=center.name_kor,
        code=center.code,
        category=center.hospital_category.name,
        tel=center.tel,
        address=center.address_full,
        group_name=_group_name(center),
        is_operation=center.is_operation,
    )
