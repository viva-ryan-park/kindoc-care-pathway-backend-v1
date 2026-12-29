"""유소견 검사별 상태로 수검자 한 명의 상태와 목록 칩을 정한다. DB 를 읽지 않는다."""

from collections.abc import Iterable
from typing import NamedTuple

from app.enums.checkup_results import (
    EvaluationItemSendStatus,
    EvaluationListChip,
    EvaluationPatientState,
    EvaluationReviewStatus,
    EvaluationState,
)

# 분류가 끝나지 않은 단계. 수검자의 유소견 상태만으로 정한다
_CLASSIFY_STAGES = {
    EvaluationState.REGISTERED: (EvaluationPatientState.REGISTERED, EvaluationListChip.REGISTERED),
    EvaluationState.AI_PROCESSING: (
        EvaluationPatientState.CLASSIFYING,
        EvaluationListChip.CLASSIFYING,
    ),
    EvaluationState.AI_FAILURE: (
        EvaluationPatientState.CLASSIFY_FAILED,
        EvaluationListChip.CLASSIFY_FAILED,
    ),
}

_SEND_CHIPS = {
    EvaluationItemSendStatus.NONE: EvaluationListChip.UNSCHEDULED,
    EvaluationItemSendStatus.SCHEDULED: EvaluationListChip.SCHEDULED,
    EvaluationItemSendStatus.SENT: EvaluationListChip.SENT,
    EvaluationItemSendStatus.FAILED: EvaluationListChip.FAILED,
    EvaluationItemSendStatus.CANCELED: EvaluationListChip.CANCELED,
}


class ItemStatus(NamedTuple):
    """판정이 있는 검사 하나의 상태."""

    review_status: EvaluationReviewStatus
    send_status: EvaluationItemSendStatus


class PatientStatus(NamedTuple):
    """수검자 한 명의 상태와 그 수검자가 드는 칩."""

    state: EvaluationPatientState
    chips: frozenset[EvaluationListChip]


def get_item_chip(item: ItemStatus) -> EvaluationListChip:
    """검사 하나가 드는 칩. 검토 전이면 검토 필요, 아니면 발송 상태다."""
    if item.review_status == EvaluationReviewStatus.PENDING:
        return EvaluationListChip.REVIEW_REQUIRED
    return _SEND_CHIPS[item.send_status]


def get_item_filter_chips(item: ItemStatus) -> frozenset[EvaluationListChip]:
    """카테고리로 거를 때 검사 하나가 맞는 칩. 검토한 검사는 검토 완료에도 든다."""
    chip = get_item_chip(item)
    if chip == EvaluationListChip.REVIEW_REQUIRED:
        return frozenset({chip})
    return frozenset({EvaluationListChip.REVIEWED, chip})


def derive_patient_status(
    evaluation_state: EvaluationState,
    items: Iterable[ItemStatus],
    *,
    has_unclassified: bool,
    is_all_unresolved: bool,
    has_no_targets: bool,
) -> PatientStatus:
    """수검자 한 명의 상태와 칩. 상태는 할 일이 먼저 보이게 고른다.

    - items: 판정이 있는 검사들
    - has_unclassified: 분류 보류(판정이 없고 검토 전)인 검사가 있음. 나머지를 모두 보냈어도
      검토 필요다
    - is_all_unresolved: AI 가 모든 검사를 판정하지 못해 분류실패가 됨. 의료진이 직접 분류할 수 있어
      검토 필요 칩에도 든다. 모두 확인불가로 닫으면 예약할 검사가 없는 검토 완료다
    - has_no_targets: 검진 결과에 판정할 검사가 없음. 분류 단계여도 판정 없음이다
    """
    if is_all_unresolved:
        if has_unclassified:
            return PatientStatus(
                EvaluationPatientState.CLASSIFY_FAILED,
                frozenset({EvaluationListChip.CLASSIFY_FAILED, EvaluationListChip.REVIEW_REQUIRED}),
            )
        return PatientStatus(
            EvaluationPatientState.UNSCHEDULED, frozenset({EvaluationListChip.REVIEWED})
        )
    if has_no_targets:
        return PatientStatus(EvaluationPatientState.NO_FINDINGS, frozenset())
    if evaluation_state in _CLASSIFY_STAGES:
        state, chip = _CLASSIFY_STAGES[evaluation_state]
        return PatientStatus(state, frozenset({chip}))

    chips = {get_item_chip(item) for item in items}
    if has_unclassified:
        chips.add(EvaluationListChip.REVIEW_REQUIRED)
    if not chips:
        return PatientStatus(EvaluationPatientState.NO_FINDINGS, frozenset())
    state = _derive_state(chips)
    if EvaluationListChip.REVIEW_REQUIRED not in chips:
        chips.add(EvaluationListChip.REVIEWED)
    return PatientStatus(state, frozenset(chips))


def _derive_state(chips: set[EvaluationListChip]) -> EvaluationPatientState:
    """검사들의 칩으로 수검자의 상태를 고른다."""
    if EvaluationListChip.REVIEW_REQUIRED in chips:
        return EvaluationPatientState.REVIEW_REQUIRED
    if chips - {EvaluationListChip.CANCELED} == {EvaluationListChip.SENT}:
        return EvaluationPatientState.ALL_SENT
    if chips == {EvaluationListChip.UNSCHEDULED}:
        return EvaluationPatientState.UNSCHEDULED
    return EvaluationPatientState.SENDING
