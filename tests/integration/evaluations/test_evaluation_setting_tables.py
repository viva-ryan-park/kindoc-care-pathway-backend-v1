"""유소견 검사별 안내·추적 설정·의료진 소견, 병원 기본 문구 테이블의 제약 통합 테스트."""

from typing import Any

import pytest
from tortoise.exceptions import IntegrityError

from app.db.models import (
    Account,
    CheckupCenter,
    CheckupResultDispatch,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    EvaluationCenterDefaultText,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
    SmallCheckup,
)
from app.enums.checkup_results import (
    EvaluationCycleSource,
    EvaluationLevel,
    EvaluationRequiredTextSource,
)
from tests.factories.accounts import create_account
from tests.factories.checkup_centers import create_checkup_center
from tests.factories.checkup_items import create_small_checkup
from tests.factories.checkup_results import (
    create_checkup_result_dispatch,
    create_checkup_result_evaluation,
)

pytestmark = pytest.mark.usefixtures("app")

_SETTING_MODELS: tuple[Any, ...] = (
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationDoctorNote,
)


async def _create_default_text() -> EvaluationDefaultText:
    version = await EvaluationDefaultTextVersion.create(version=901)
    return await EvaluationDefaultText.create(
        version=version, level=EvaluationLevel.HIGH, text="기본 문구"
    )


async def _create_center_default_text(
    center: CheckupCenter, small_checkup: SmallCheckup, account: Account
) -> EvaluationCenterDefaultText:
    return await EvaluationCenterDefaultText.create(
        center=center,
        small_checkup=small_checkup,
        level=EvaluationLevel.HIGH,
        text="병원 문구",
        created_by=account,
        request_id="request-1",
    )


async def _create_settings(
    dispatch: CheckupResultDispatch, small_checkup: SmallCheckup, account: Account
) -> dict[Any, dict[str, Any]]:
    """검사 하나의 안내·추적 설정·소견을 저장하고, 저장할 때 쓴 값을 돌려준다."""
    default_text = await _create_default_text()
    center_text = await _create_center_default_text(
        await create_checkup_center(), small_checkup, account
    )
    keys = {"dispatch": dispatch, "small_checkup": small_checkup, "updated_by": account}
    values: dict[Any, dict[str, Any]] = {
        CheckupResultEvaluationGuide: {
            **keys,
            "applied_default_text": default_text,
            "applied_center_default_text": center_text,
            "required_text": "병원 문구",
            "required_text_source": EvaluationRequiredTextSource.CENTER_DEFAULT,
        },
        CheckupResultEvaluationFollowup: {
            **keys,
            "cycle_months": 3,
            "lead_days": 14,
            "cycle_source": EvaluationCycleSource.DEFAULT,
        },
        CheckupResultEvaluationDoctorNote: {**keys, "doctor_note": "소견"},
    }
    for model, value in values.items():
        await model.create(**value)
    return values


async def test_settings_are_one_row_per_checkup() -> None:
    dispatch, account = await create_checkup_result_dispatch(), await create_account()
    values = await _create_settings(dispatch, await create_small_checkup(), account)
    other_checkup = await create_small_checkup()

    for model, value in values.items():
        with pytest.raises(IntegrityError):
            await model.create(**value)
        # 다른 검사는 따로 저장한다
        await model.create(**{**value, "small_checkup": other_checkup})


async def test_settings_survive_replaced_evaluations() -> None:
    dispatch, account = await create_checkup_result_dispatch(), await create_account()
    small_checkup = await create_small_checkup()
    await create_checkup_result_evaluation(dispatch=dispatch, small_checkup=small_checkup)
    await _create_settings(dispatch, small_checkup, account)

    await CheckupResultEvaluation.filter(dispatch_id=dispatch.id).delete()

    assert [await model.all().count() for model in _SETTING_MODELS] == [1, 1, 1]


async def test_settings_are_deleted_with_dispatch() -> None:
    dispatch, account = await create_checkup_result_dispatch(), await create_account()
    await _create_settings(dispatch, await create_small_checkup(), account)

    await CheckupResultDispatch.filter(id=dispatch.id).delete()

    assert [await model.all().count() for model in _SETTING_MODELS] == [0, 0, 0]
    # 병원 기본 문구는 수검자 한 명의 것이 아니다
    assert await EvaluationCenterDefaultText.all().count() == 1


async def test_rows_stay_without_deleted_account() -> None:
    dispatch, account = await create_checkup_result_dispatch(), await create_account()
    await _create_settings(dispatch, await create_small_checkup(), account)

    await Account.filter(id=account.id).delete()

    for model in _SETTING_MODELS:
        assert await model.filter(updated_by_id__isnull=True).count() == 1
    assert await EvaluationCenterDefaultText.filter(created_by_id__isnull=True).count() == 1


async def test_applied_texts_cannot_be_deleted() -> None:
    dispatch, account = await create_checkup_result_dispatch(), await create_account()
    await _create_settings(dispatch, await create_small_checkup(), account)

    for model in (EvaluationDefaultText, EvaluationCenterDefaultText):
        with pytest.raises(IntegrityError):
            await model.all().delete()


async def test_center_default_text_keeps_history() -> None:
    center, account = await create_checkup_center(), await create_account()
    small_checkup = await create_small_checkup()

    # 같은 센터·검사·등급으로 저장할 때마다 쌓인다
    for _ in range(2):
        await _create_center_default_text(center, small_checkup, account)

    assert await EvaluationCenterDefaultText.filter(center_id=center.id).count() == 2
    with pytest.raises(IntegrityError):
        await CheckupCenter.filter(id=center.id).delete()
