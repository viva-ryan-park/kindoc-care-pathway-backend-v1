import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.ai_summaries.schemas import AiSummaryRequestData
from app.ai_summaries.service import AiSummaryService
from app.audit_logs.schemas import AuditEntry, account_actor
from app.audit_logs.service import AuditLogService
from app.auth.schemas import ClientInfo, CurrentAccount
from app.checkup_centers.service import CheckupCenterService
from app.checkup_result_values.service import CheckupResultValueService
from app.checkup_results.exceptions import (
    CenterAccessDeniedError,
    CheckupResultDuplicatedError,
    CheckupResultNotEditableError,
    CheckupResultNotFoundError,
    CheckupResultValueEmptyError,
    ThirdPartyConsentRequiredError,
)
from app.checkup_results.repository import CheckupResultRepository
from app.checkup_results.schemas import (
    CheckupResultCreateData,
    CheckupResultCreateRequest,
    CheckupResultCreateResponse,
    CheckupResultDetailCreateData,
    CheckupResultDispatchCreateData,
    CheckupResultSaveResult,
    CheckupResultSummaryCreateData,
    CheckupResultUpdateRequest,
    CheckupResultValueData,
    WalkInCheckupResultData,
)
from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResult, CheckupResultDispatch
from app.enums.audit_logs import AuditAction, AuditTargetType
from app.enums.checkup_results import (
    CHANGE_MARKED_EVALUATION_STATES,
    CONFIRMED_EVALUATION_STATES,
    ReservationType,
    SendState,
    SummaryKind,
)
from app.health_ages.service import HealthAgeService
from app.lib.timezones import KST

# 감사 기록에 남기는 등록 방법
_SOURCE_SINGLE = "SINGLE"
_SOURCE_BULK = "BULK"
_SOURCE_EDIT = "EDIT"
# 바뀌면 건강나이를 다시 받는 칸 (감사 기록에 남기는 칸 이름)
_HEALTH_AGE_FIELDS = frozenset({"target_gender", "target_birthday", "checkup_date", "details"})


class CheckupResultService:
    def __init__(
        self,
        repository: CheckupResultRepository,
        audit_service: AuditLogService,
        center_service: CheckupCenterService,
        value_service: CheckupResultValueService,
        ai_summary_service: AiSummaryService,
        health_age_service: HealthAgeService,
    ) -> None:
        self.repository = repository
        self.audit_service = audit_service
        self.center_service = center_service
        self.value_service = value_service
        self.ai_summary_service = ai_summary_service
        self.health_age_service = health_age_service

    async def create_checkup_result(
        self, request: CheckupResultCreateRequest, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultCreateResponse:
        """현장 검진 결과를 하나 등록하고 감사 기록을 남긴다.

        결과, 결과 값, 진행 상태(현장·발송가능), 병원 소견을 한 트랜잭션에 저장한다.
        저장한 뒤 AI 서버에 큐 등록을 보낸다 (못 보내도 등록은 성공).

        - 정보제공동의 거짓: ThirdPartyConsentRequiredError (422)
        - 빈 결과 값: CheckupResultValueEmptyError (422)
        - 없는 병원코드: CenterCodeNotFoundError (404)
        - 운영하지 않는 센터: CenterNotOperatingError (422)
        - 다룰 수 없는 센터: CenterAccessDeniedError (403)
        - 없는 검사 코드: CheckupCodeUnknownError (422)
        - 결과 입력 대상이 아니거나 사용 중지인 항목: CheckupResultNotAllowedError (422)
        - 값 형식이 틀림: CheckupResultValueInvalidError (422)
        - 수검자·센터·검진일이 같은 결과가 있음: CheckupResultDuplicatedError (409)
        """
        prepared = await self._prepare(_walk_in_data(request), account)
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                duplicate_id = await self._find_duplicate_id(prepared)
                if duplicate_id is not None:
                    raise CheckupResultDuplicatedError(details=[{"checkupResultId": duplicate_id}])
                checkup_result_id, _ = await self._create(prepared, account)
                await self._record(
                    AuditAction.CHECKUP_RESULT_CREATED,
                    checkup_result_id,
                    prepared,
                    _SOURCE_SINGLE,
                    account,
                    client,
                )
        except IntegrityError as error:
            duplicated = await self._duplicated_error(prepared)
            if duplicated is None:
                raise
            raise duplicated from error
        await self.ai_summary_service.request_summary(
            AiSummaryRequestData(checkup_result_id=checkup_result_id, is_update=False)
        )
        return CheckupResultCreateResponse(id=checkup_result_id)

    async def save_bulk_checkup_result(
        self, data: WalkInCheckupResultData, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultSaveResult:
        """일괄 등록 한 줄을 저장한다. 같은 결과가 있으면 덮어쓴다.

        검사는 개별 등록과 같고, 같은 결과가 있을 때만 다르다.
        결과 값을 모두 바꾼다. 발송 상태와 관계없이 덮어쓰고, 발송 상태와 발송일은 그대로 둔다.
        검사값이 바뀌면 예약 후 결과 변경, 정정 발송 필요, 확정 후 결과 변경을 켜고
        저장된 건강나이를 지운다.
        병원 소견은 지금과 다를 때만 한 줄 더하고, 비어 있으면 그대로 둔다.
        """
        prepared = await self._prepare(data, account)
        try:
            return await self._save_bulk_once(prepared, account, client)
        except IntegrityError:
            # 같은 결과가 거의 동시에 들어와 고유 제약에 걸렸다. 한 번 더 처리하면
            # 먼저 저장된 결과를 찾아 덮어쓴다.
            return await self._save_bulk_once(prepared, account, client)

    async def _save_bulk_once(
        self, prepared: _PreparedResult, account: CurrentAccount, client: ClientInfo
    ) -> CheckupResultSaveResult:
        async with in_transaction(DEFAULT_CONNECTION):
            duplicate_id = await self._find_duplicate_id(prepared)
            is_changed_before_confirm = False
            if duplicate_id is None:
                checkup_result_id, _ = await self._create(prepared, account)
                action = AuditAction.CHECKUP_RESULT_CREATED
            else:
                checkup_result_id = duplicate_id
                is_changed_before_confirm = await self._overwrite(duplicate_id, prepared, account)
                action = AuditAction.CHECKUP_RESULT_UPDATED
            await self._record(action, checkup_result_id, prepared, _SOURCE_BULK, account, client)
        return CheckupResultSaveResult(
            id=checkup_result_id,
            is_created=duplicate_id is None,
            is_changed_before_confirm=is_changed_before_confirm,
        )

    async def update_checkup_result(
        self,
        checkup_result_id: int,
        request: CheckupResultUpdateRequest,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> CheckupResultCreateResponse:
        """검진 결과를 고친다. 등록할 때 넣은 모든 칸을 바꾼다.

        결과 값은 모두 바꾼다.
        발송 상태와 관계없이 고치고, 발송 상태와 발송일은 그대로 둔다.
        검사값이 바뀌면 예약 후 결과 변경, 정정 발송 필요, 확정 후 결과 변경을 켠다.
        검사값·성별·생년월일·검진일이 바뀌면 저장된 건강나이를 지운다.
        저장한 뒤 AI 서버에 큐 재등록을 보낸다 (못 보내도 수정은 성공).
        병원 소견이 지금과 다르면 한 줄 더한다(지우면 빈 글).
        검사는 등록과 같고, 그 앞에 아래를 본다.

        - 없는 결과: CheckupResultNotFoundError (404)
        - 지금 센터를 다룰 수 없음: CenterAccessDeniedError (403)
        - 현장 결과가 아님: CheckupResultNotEditableError (422)
        - 고친 결과가 다른 결과와 겹침: CheckupResultDuplicatedError (409)
        """
        prepared: _PreparedResult | None = None
        is_changed_before_confirm = False
        try:
            async with in_transaction(DEFAULT_CONNECTION):
                dispatch = await self.repository.find_dispatch_for_update(checkup_result_id)
                if dispatch is None:
                    raise CheckupResultNotFoundError()
                checkup_result = dispatch.checkup_result
                accessible_center_ids = await self.center_service.find_accessible_center_ids(
                    account
                )
                if (
                    accessible_center_ids is not None
                    and checkup_result.center_id not in accessible_center_ids
                ):
                    raise CenterAccessDeniedError()
                if dispatch.resv_type != ReservationType.WALK_IN:
                    raise CheckupResultNotEditableError()
                prepared = await self._prepare(_walk_in_data(request), account)
                duplicate_id = await self._find_duplicate_id(prepared, exclude_id=checkup_result_id)
                if duplicate_id is not None:
                    raise CheckupResultDuplicatedError(details=[{"checkupResultId": duplicate_id}])
                hospital_summary = await self.repository.find_latest_hospital_summary(dispatch.id)
                is_value_changed = await self._is_value_changed(checkup_result_id, prepared)
                changed_fields = _changed_fields(checkup_result, dispatch, prepared)
                if is_value_changed:
                    changed_fields.append("details")
                if prepared.hospital_summary != hospital_summary:
                    changed_fields.append("hospital_summary")
                await self.repository.update_checkup_result(
                    checkup_result_id, _result_data(prepared)
                )
                await self.repository.delete_checkup_result_details(checkup_result_id)
                await self.repository.create_checkup_result_details(
                    checkup_result_id, prepared.details
                )
                await self.repository.update_walk_in_dispatch(
                    dispatch.id, _dispatch_data(prepared, account)
                )
                if is_value_changed:
                    await self._mark_value_changed(dispatch)
                    is_changed_before_confirm = _is_before_confirm(dispatch)
                if _HEALTH_AGE_FIELDS & set(changed_fields):
                    await self.health_age_service.clear_health_ages(checkup_result_id)
                if prepared.hospital_summary != hospital_summary:
                    # 지우면 빈 글 한 줄을 쌓는다
                    await self._create_hospital_summary(
                        dispatch.id, prepared.hospital_summary or "", account
                    )
                # 건강정보는 남기지 않는다. 바뀐 칸 이름만 남긴다.
                await self.audit_service.record(
                    AuditEntry(
                        action=AuditAction.CHECKUP_RESULT_UPDATED,
                        actor=account_actor(account),
                        target_type=AuditTargetType.CHECKUP_RESULT,
                        target_id=str(checkup_result_id),
                        after_value={"changed_fields": changed_fields, "source": _SOURCE_EDIT},
                        ip_address=client.ip_address,
                        user_agent=client.user_agent,
                    )
                )
        except IntegrityError as error:
            duplicated = (
                None
                if prepared is None
                else await self._duplicated_error(prepared, exclude_id=checkup_result_id)
            )
            if duplicated is None:
                raise
            raise duplicated from error
        await self.ai_summary_service.request_summary(
            AiSummaryRequestData(
                checkup_result_id=checkup_result_id,
                is_update=True,
                is_changed_before_confirm=is_changed_before_confirm,
            )
        )
        return CheckupResultCreateResponse(id=checkup_result_id)

    async def fill_health_ages(self, checkup_result_id: int) -> None:
        """등록·수정한 결과의 건강나이를 받는다. 응답한 뒤 백그라운드에서 부른다."""
        await self.health_age_service.fill_all_health_ages([checkup_result_id])

    async def _is_value_changed(self, checkup_result_id: int, prepared: _PreparedResult) -> bool:
        """저장된 결과 값과 하나라도 다른지. 항목이 늘거나 준 것도 바뀐 것이다.

        저장된 값을 지우기 전에 부른다.
        """
        saved_values = await self.repository.find_detail_values(checkup_result_id)
        new_values = [(detail.small_checkup_id, detail.value) for detail in prepared.details]
        return sorted(saved_values, key=str) != sorted(new_values, key=str)

    async def _mark_value_changed(self, dispatch: CheckupResultDispatch) -> None:
        """검사값이 바뀐 것을 담당자가 알게 표시한다 (위험통제).

        예약할 때 확인한 결과와 다른 결과가 나가거나, 수검자가 고치기 전 결과를 받은 채로
        남거나, 확정한 유소견이 고치기 전 판정으로 남는 것을 막는다.
        표시는 따로 켜지고 함께 켜질 수 있다.
        진행 상태를 잠근 트랜잭션 안에서 부른다.
        """
        if dispatch.send_state == SendState.WAIT:
            await self.repository.mark_changed_after_reservation(dispatch.id)
        if await self.repository.has_been_sent(dispatch.id):
            await self.repository.mark_correction_send_required(dispatch.id)
        if dispatch.evaluation_state in CHANGE_MARKED_EVALUATION_STATES:
            await self.repository.mark_changed_after_confirm(dispatch.id)

    async def _prepare(
        self, data: WalkInCheckupResultData, account: CurrentAccount
    ) -> _PreparedResult:
        """저장 전에 모든 검사를 한다. 검사 순서는 개별 등록에서 정한 그대로다."""
        if not data.is_third_party:
            raise ThirdPartyConsentRequiredError()
        empty_codes = [item.small_checkup_code for item in data.values if not item.value]
        if empty_codes:
            raise CheckupResultValueEmptyError(details=[{"smallCheckupCodes": empty_codes}])
        center_id = await self._center_id(data.center_code, account)
        details = await self.value_service.build_details(list(data.values), data.target_gender)
        # 조회 조건의 시각은 Tortoise 가 UTC 로 바꾸지 않아 직접 바꾼다 (저장은 UTC).
        checkup_date = datetime.combine(data.checkup_date, time.min, KST).astimezone(UTC)
        return _PreparedResult(
            data=data,
            center_id=center_id,
            checkup_date=checkup_date,
            details=details,
            hospital_summary=data.hospital_summary,
        )

    async def _duplicated_error(
        self, prepared: _PreparedResult, exclude_id: int | None = None
    ) -> CheckupResultDuplicatedError | None:
        """고유 제약에 걸린 뒤의 409 오류. 트랜잭션이 끝난 뒤 같은 결과를 다시 찾아 번호를 싣는다.

        같은 결과가 거의 동시에 등록되면 둘 다 조회를 통과하고 판단 값 고유 제약에서 걸린다.
        같은 결과가 없으면(다른 제약) None 이고, 부른 쪽이 원래 오류를 올린다.
        """
        duplicate_id = await self._find_duplicate_id(prepared, exclude_id=exclude_id)
        if duplicate_id is None:
            return None
        return CheckupResultDuplicatedError(details=[{"checkupResultId": duplicate_id}])

    async def _find_duplicate_id(
        self, prepared: _PreparedResult, exclude_id: int | None = None
    ) -> int | None:
        return await self.repository.find_duplicate_checkup_result_id(
            target_name=prepared.data.target_name,
            target_gender=prepared.data.target_gender,
            target_birthday=prepared.data.target_birthday,
            target_phone=prepared.data.target_phone,
            center_id=prepared.center_id,
            checkup_date=prepared.checkup_date,
            exclude_id=exclude_id,
        )

    async def _create(
        self, prepared: _PreparedResult, account: CurrentAccount
    ) -> tuple[int, CheckupResultDispatch]:
        # 밖(AI 서버)에 보낼 검진 결과 키. 만든 뒤 바꾸지 않는다
        checkup_result = await self.repository.create_checkup_result(
            _result_data(prepared), result_key=str(uuid.uuid4())
        )
        await self.repository.create_checkup_result_details(checkup_result.id, prepared.details)
        dispatch = await self.repository.create_walk_in_dispatch(
            checkup_result.id, _dispatch_data(prepared, account)
        )
        # 등록하면 바로 발송가능이다. 수정·덮어쓰기는 발송 이력에 남기지 않는다
        await self.repository.create_send_available_log(dispatch.id, account.id)
        if prepared.hospital_summary:
            await self._create_hospital_summary(dispatch.id, prepared.hospital_summary, account)
        return checkup_result.id, dispatch

    async def _overwrite(
        self, checkup_result_id: int, prepared: _PreparedResult, account: CurrentAccount
    ) -> bool:
        """덮어쓴다. 유소견을 확정하기 전에 검사값이 바뀌었으면 True."""
        dispatch = await self.repository.get_dispatch_for_update(checkup_result_id)
        is_value_changed = await self._is_value_changed(checkup_result_id, prepared)
        await self.repository.update_checkup_type(checkup_result_id, prepared.data.checkup_type)
        await self.repository.delete_checkup_result_details(checkup_result_id)
        await self.repository.create_checkup_result_details(checkup_result_id, prepared.details)
        await self.repository.overwrite_walk_in_dispatch(
            dispatch.id, _dispatch_data(prepared, account)
        )
        if is_value_changed:
            await self._mark_value_changed(dispatch)
            await self.health_age_service.clear_health_ages(checkup_result_id)
        if (
            prepared.hospital_summary
            and prepared.hospital_summary
            != await self.repository.find_latest_hospital_summary(dispatch.id)
        ):
            await self._create_hospital_summary(dispatch.id, prepared.hospital_summary, account)
        return is_value_changed and _is_before_confirm(dispatch)

    async def _create_hospital_summary(
        self, dispatch_id: int, summary: str, account: CurrentAccount
    ) -> None:
        # 소견은 고치지 않고 줄을 더한다. 쓴 계정을 함께 남긴다.
        await self.repository.create_checkup_result_summary(
            dispatch_id,
            CheckupResultSummaryCreateData(
                summary=summary, status=SummaryKind.HUMAN_PRIMARY, account_id=account.id
            ),
        )

    async def _record(
        self,
        action: AuditAction,
        checkup_result_id: int,
        prepared: _PreparedResult,
        source: str,
        account: CurrentAccount,
        client: ClientInfo,
    ) -> None:
        # 건강정보는 남기지 않는다. 센터·타입·검진일·결과 값 개수·등록 방법만 남긴다.
        await self.audit_service.record(
            AuditEntry(
                action=action,
                actor=account_actor(account),
                target_type=AuditTargetType.CHECKUP_RESULT,
                target_id=str(checkup_result_id),
                after_value={
                    "center_id": prepared.center_id,
                    "checkup_type": prepared.data.checkup_type,
                    "checkup_date": prepared.data.checkup_date.isoformat(),
                    "detail_count": len(prepared.details),
                    "source": source,
                },
                ip_address=client.ip_address,
                user_agent=client.user_agent,
            )
        )

    async def _center_id(self, center_code: str, account: CurrentAccount) -> int:
        """병원코드의 센터 번호. 운영 중이고 계정이 다룰 수 있는 센터여야 한다."""
        center_id = await self.center_service.get_center_id_by_code(center_code)
        await self.center_service.ensure_center_operating(center_id)
        accessible_center_ids = await self.center_service.find_accessible_center_ids(account)
        if accessible_center_ids is not None and center_id not in accessible_center_ids:
            raise CenterAccessDeniedError()
        return center_id


@dataclass(frozen=True)
class _PreparedResult:
    """검사를 마치고 저장할 준비가 된 결과."""

    data: WalkInCheckupResultData
    center_id: int
    checkup_date: datetime
    details: list[CheckupResultDetailCreateData]
    hospital_summary: str | None


def _walk_in_data(request: CheckupResultCreateRequest) -> WalkInCheckupResultData:
    return WalkInCheckupResultData(
        target_name=request.target_name,
        target_gender=request.target_gender,
        target_birthday=request.target_birthday,
        target_phone=request.target_phone,
        is_third_party=request.is_third_party,
        center_code=request.center_code,
        checkup_type=request.checkup_type,
        checkup_date=request.checkup_date,
        values=tuple(
            CheckupResultValueData(small_checkup_code=item.small_checkup_code, value=item.value)
            for item in request.details
        ),
        hospital_summary=(request.hospital_summary or "").strip() or None,
    )


def _result_data(prepared: _PreparedResult) -> CheckupResultCreateData:
    data = prepared.data
    return CheckupResultCreateData(
        target_name=data.target_name,
        target_gender=data.target_gender,
        target_birthday=data.target_birthday,
        center_id=prepared.center_id,
        checkup_type=data.checkup_type,
        checkup_date=prepared.checkup_date,
        identity_key=build_identity_key(
            target_name=data.target_name,
            target_gender=data.target_gender,
            target_birthday=data.target_birthday,
            target_phone=data.target_phone,
            center_id=prepared.center_id,
            checkup_date=prepared.checkup_date,
        ),
    )


def build_identity_key(
    *,
    target_name: str,
    target_gender: int,
    target_birthday: date,
    target_phone: str,
    center_id: int,
    checkup_date: datetime,
) -> str:
    """같은 결과 판단 값. 같은 결과를 찾는 조건(수검자·센터·검진일)과 같은 칸으로 만든다.

    칸 사이가 섞이지 않게 JSON 배열로 이어 SHA-256 을 낸다. 검진일은 UTC 로 맞춘다.
    만드는 법을 바꾸면 이미 저장한 값과 달라지므로, 바꿀 때는 마이그레이션으로 다시 채운다.
    """
    text = json.dumps(
        [
            target_name,
            target_gender,
            target_birthday.isoformat(),
            target_phone,
            center_id,
            checkup_date.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode()).hexdigest()


def _dispatch_data(
    prepared: _PreparedResult, account: CurrentAccount
) -> CheckupResultDispatchCreateData:
    return CheckupResultDispatchCreateData(
        account_id=account.id,
        target_phone=prepared.data.target_phone,
        is_third_party=prepared.data.is_third_party,
        last_edited_at=datetime.now(UTC),
    )


def _is_before_confirm(dispatch: CheckupResultDispatch) -> bool:
    return dispatch.evaluation_state not in CONFIRMED_EVALUATION_STATES


def _changed_fields(
    checkup_result: CheckupResult, dispatch: CheckupResultDispatch, prepared: _PreparedResult
) -> list[str]:
    """감사 기록에 남길 바뀐 칸 이름. 결과 값과 병원 소견은 부른 쪽이 더한다."""
    data = prepared.data
    before_after = {
        "target_name": (checkup_result.target_name, data.target_name),
        "target_gender": (checkup_result.target_gender, data.target_gender),
        "target_birthday": (checkup_result.target_birthday, data.target_birthday),
        "target_phone": (dispatch.target_phone, data.target_phone),
        "is_third_party": (dispatch.is_third_party, data.is_third_party),
        "center_id": (checkup_result.center_id, prepared.center_id),
        "checkup_type": (checkup_result.checkup_type, data.checkup_type),
        "checkup_date": (checkup_result.checkup_date, prepared.checkup_date),
    }
    return [name for name, (before, after) in before_after.items() if before != after]
