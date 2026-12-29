"""검진 결과·진행 상태·종합소견·유소견·메모 테스트 데이터."""

from datetime import UTC, date, datetime
from uuid import uuid4

from app.db.models import (
    Account,
    CheckupCenter,
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationSendSchedule,
    CheckupResultMemo,
    FollowUpReportSendSchedule,
    SmallCheckup,
)
from app.enums.checkup_results import (
    CheckupType,
    EvaluationLevel,
    EvaluationSendStatus,
    MemoWriterType,
    ReservationType,
    SendState,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup, create_small_checkup_criteria


async def create_checkup_result(*, center: CheckupCenter | None = None) -> CheckupResult:
    """DB 에 저장한다 (통합 테스트용). 센터를 주지 않으면 새로 만든다."""
    return await CheckupResult.create(
        result_key=str(uuid4()),
        identity_key=uuid4().hex,
        target_name="홍길동",
        target_gender=1,
        target_birthday=date(1980, 1, 2),
        center=center or await create_checkup_center(),
        checkup_type=CheckupType.TOTAL,
        checkup_date=datetime(2026, 12, 1, tzinfo=UTC),
    )


async def create_checkup_result_detail(
    *,
    checkup_result: CheckupResult | None = None,
    small_checkup: SmallCheckup | None = None,
    value: str = "55",
) -> CheckupResultDetail:
    """DB 에 저장한다 (통합 테스트용). 소분류를 주지 않으면 해석 기준과 함께 새로 만든다."""
    criteria = await create_small_checkup_criteria(small_checkup=small_checkup)
    return await CheckupResultDetail.create(
        checkup_result=checkup_result or await create_checkup_result(),
        small_checkup_id=criteria.small_checkup_id,
        small_checkup_criteria=criteria,
        value=value,
        unit="mg/dL",
    )


async def create_checkup_result_dispatch(
    *, checkup_result: CheckupResult | None = None
) -> CheckupResultDispatch:
    """DB 에 저장한다 (통합 테스트용). 검진 결과를 주지 않으면 새로 만든다."""
    return await CheckupResultDispatch.create(
        checkup_result=checkup_result or await create_checkup_result(),
        resv_type=ReservationType.WALK_IN,
        target_phone="01012345678",
    )


async def create_checkup_result_evaluation(
    *,
    dispatch: CheckupResultDispatch | None = None,
    small_checkup: SmallCheckup | None = None,
    level: EvaluationLevel | None = EvaluationLevel.HIGH,
    ai_level: EvaluationLevel | None = None,
    fail_reason: str | None = None,
) -> CheckupResultEvaluation:
    """DB 에 저장한다 (통합 테스트용). 진행 상태·소분류를 주지 않으면 새로 만든다."""
    return await CheckupResultEvaluation.create(
        dispatch=dispatch or await create_checkup_result_dispatch(),
        small_checkup=small_checkup or await create_small_checkup(),
        level=level,
        ai_level=ai_level,
        fail_reason=fail_reason,
        origin_value="160",
        ai_ref_value="100 미만",
        ai_ref_unit="mg/dL",
    )


async def create_checkup_result_evaluation_send_schedule(
    *,
    dispatch: CheckupResultDispatch | None = None,
    small_checkup: SmallCheckup | None = None,
    send_date: date = date(2026, 12, 24),
    status: EvaluationSendStatus = EvaluationSendStatus.RESERVED,
) -> CheckupResultEvaluationSendSchedule:
    """DB 에 저장한다 (통합 테스트용). 진행 상태·소분류를 주지 않으면 새로 만든다."""
    return await CheckupResultEvaluationSendSchedule.create(
        dispatch=dispatch or await create_checkup_result_dispatch(),
        small_checkup=small_checkup or await create_small_checkup(),
        send_date=send_date,
        status=status,
    )


async def create_follow_up_report_send_schedule(
    *,
    dispatch: CheckupResultDispatch,
    send_date: date = date(2099, 1, 1),
    status: SendState = SendState.WAIT,
    claimed_at: datetime | None = None,
) -> FollowUpReportSendSchedule:
    """DB 에 저장한다 (통합 테스트용). 진행 상태의 발송 상태는 바꾸지 않는다."""
    return await FollowUpReportSendSchedule.create(
        dispatch=dispatch, send_date=send_date, status=status, claimed_at=claimed_at
    )


async def create_checkup_result_memo(
    *,
    dispatch: CheckupResultDispatch | None = None,
    account: Account | None = None,
    writer_type: MemoWriterType = MemoWriterType.ADMIN,
    memo: str = "보호자 통화 완료",
) -> CheckupResultMemo:
    """DB 에 저장한다 (통합 테스트용). 진행 상태·쓴 사람을 주지 않으면 새로 만든다."""
    return await CheckupResultMemo.create(
        dispatch=dispatch or await create_checkup_result_dispatch(),
        account=account or await create_account(),
        writer_type=writer_type,
        memo=memo,
    )
