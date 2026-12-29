"""유소견 수검자 상태와 목록 칩 계산 단위 테스트."""

import pytest

from app.enums.checkup_results import (
    EvaluationItemSendStatus,
    EvaluationListChip,
    EvaluationPatientState,
    EvaluationReviewStatus,
    EvaluationState,
)
from app.evaluation_states.service import (
    ItemStatus,
    PatientStatus,
    derive_patient_status,
    get_item_filter_chips,
)

_Chip = EvaluationListChip
_Send = EvaluationItemSendStatus
_State = EvaluationPatientState


def _reviewed(send_status: EvaluationItemSendStatus) -> ItemStatus:
    return ItemStatus(EvaluationReviewStatus.CONFIRMED, send_status)


_PENDING = ItemStatus(EvaluationReviewStatus.PENDING, _Send.NONE)


def _derive(
    evaluation_state: EvaluationState,
    *items: ItemStatus,
    has_unclassified: bool = False,
    is_all_unresolved: bool = False,
    has_no_targets: bool = False,
) -> PatientStatus:
    return derive_patient_status(
        evaluation_state,
        items,
        has_unclassified=has_unclassified,
        is_all_unresolved=is_all_unresolved,
        has_no_targets=has_no_targets,
    )


@pytest.mark.parametrize(
    ("evaluation_state", "state", "chip"),
    [
        (EvaluationState.REGISTERED, _State.REGISTERED, _Chip.REGISTERED),
        (EvaluationState.AI_PROCESSING, _State.CLASSIFYING, _Chip.CLASSIFYING),
        (EvaluationState.AI_FAILURE, _State.CLASSIFY_FAILED, _Chip.CLASSIFY_FAILED),
    ],
)
def test_classify_stage_ignores_items(
    evaluation_state: EvaluationState, state: EvaluationPatientState, chip: EvaluationListChip
) -> None:
    # 다시 분류하는 동안 남아 있는 앞 판정은 보지 않는다
    status = _derive(evaluation_state, _reviewed(_Send.SENT), has_unclassified=True)

    assert status == PatientStatus(state, frozenset({chip}))


@pytest.mark.parametrize(
    ("items", "state", "chips"),
    [
        ([], _State.NO_FINDINGS, set()),
        ([_PENDING], _State.REVIEW_REQUIRED, {_Chip.REVIEW_REQUIRED}),
        # 하나라도 검토 전이면 검토 필요다. 보낸 검사의 칩은 남는다
        (
            [_PENDING, _reviewed(_Send.SENT)],
            _State.REVIEW_REQUIRED,
            {_Chip.REVIEW_REQUIRED, _Chip.SENT},
        ),
        ([_reviewed(_Send.NONE)], _State.UNSCHEDULED, {_Chip.REVIEWED, _Chip.UNSCHEDULED}),
        (
            [_reviewed(_Send.NONE), _reviewed(_Send.CANCELED)],
            _State.SENDING,
            {_Chip.REVIEWED, _Chip.UNSCHEDULED, _Chip.CANCELED},
        ),
        ([_reviewed(_Send.SCHEDULED)], _State.SENDING, {_Chip.REVIEWED, _Chip.SCHEDULED}),
        ([_reviewed(_Send.FAILED)], _State.SENDING, {_Chip.REVIEWED, _Chip.FAILED}),
        ([_reviewed(_Send.CANCELED)], _State.SENDING, {_Chip.REVIEWED, _Chip.CANCELED}),
        ([_reviewed(_Send.SENT)], _State.ALL_SENT, {_Chip.REVIEWED, _Chip.SENT}),
        # 취소한 검사는 발송완료를 막지 않는다
        (
            [_reviewed(_Send.SENT), _reviewed(_Send.CANCELED)],
            _State.ALL_SENT,
            {_Chip.REVIEWED, _Chip.SENT, _Chip.CANCELED},
        ),
        (
            [_reviewed(_Send.SENT), _reviewed(_Send.NONE)],
            _State.SENDING,
            {_Chip.REVIEWED, _Chip.SENT, _Chip.UNSCHEDULED},
        ),
    ],
)
def test_state_and_chips_come_from_items(
    items: list[ItemStatus], state: EvaluationPatientState, chips: set[EvaluationListChip]
) -> None:
    for evaluation_state in (
        EvaluationState.AI_SUCCESS,
        EvaluationState.AI_CONFIRM,
        EvaluationState.SENDING,
        EvaluationState.ALL_SENT,
    ):
        assert _derive(evaluation_state, *items) == PatientStatus(state, frozenset(chips))


def test_unclassified_checkup_keeps_review_required() -> None:
    status = _derive(EvaluationState.ALL_SENT, _reviewed(_Send.SENT), has_unclassified=True)

    assert status == PatientStatus(
        _State.REVIEW_REQUIRED, frozenset({_Chip.REVIEW_REQUIRED, _Chip.SENT})
    )


def test_all_unresolved_can_be_reviewed() -> None:
    assert _derive(
        EvaluationState.AI_FAILURE, has_unclassified=True, is_all_unresolved=True
    ) == PatientStatus(
        _State.CLASSIFY_FAILED, frozenset({_Chip.CLASSIFY_FAILED, _Chip.REVIEW_REQUIRED})
    )
    # 모두 확인불가로 닫음
    assert _derive(EvaluationState.AI_FAILURE, is_all_unresolved=True) == PatientStatus(
        _State.UNSCHEDULED, frozenset({_Chip.REVIEWED})
    )


@pytest.mark.parametrize(
    "evaluation_state", [EvaluationState.AI_PROCESSING, EvaluationState.AI_FAILURE]
)
def test_no_targets_is_no_findings(evaluation_state: EvaluationState) -> None:
    assert _derive(evaluation_state, has_no_targets=True) == PatientStatus(
        _State.NO_FINDINGS, frozenset()
    )


def test_item_filter_chips() -> None:
    assert get_item_filter_chips(_PENDING) == {_Chip.REVIEW_REQUIRED}
    assert get_item_filter_chips(_reviewed(_Send.FAILED)) == {_Chip.REVIEWED, _Chip.FAILED}
