from datetime import UTC, datetime

from tortoise.expressions import Q
from tortoise.functions import Max

from app.db.models import (
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    EvaluationCenterDefaultText,
    EvaluationCycle,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
)
from app.enums.checkup_results import EvaluationLevel


class EvaluationFollowupRepository:
    """안내 문구·추적 주기의 기준과, 확정한 검사의 안내·추적 설정."""

    async def find_default_texts(self, small_checkup_ids: list[int]) -> list[EvaluationDefaultText]:
        """쓰기 시작한 가장 큰 버전의 시스템 기본 문구. 이 검사들의 전용 문구와 공통 문구다."""
        version = (
            await EvaluationDefaultTextVersion.filter(published_at__isnull=False)
            .order_by("-version")
            .first()
        )
        if version is None:
            return []
        return await EvaluationDefaultText.filter(
            Q(small_checkup_id__in=small_checkup_ids) | Q(small_checkup_id__isnull=True),
            version_id=version.id,
        )

    async def find_center_default_texts(
        self, center_id: int, small_checkup_ids: list[int]
    ) -> list[EvaluationCenterDefaultText]:
        """이 센터가 검사와 등급마다 마지막으로 저장한 문구. 해제한 줄(문구가 빔)도 준다."""
        rows = (
            await EvaluationCenterDefaultText.filter(
                center_id=center_id, small_checkup_id__in=small_checkup_ids
            )
            .annotate(latest_id=Max("id"))
            .group_by("small_checkup_id", "level")
            .values_list("latest_id", "small_checkup_id")
        )
        if not rows:
            return []
        return await EvaluationCenterDefaultText.filter(id__in=[latest_id for latest_id, _ in rows])

    async def find_cycles(
        self, small_checkup_ids: list[int]
    ) -> dict[tuple[int, EvaluationLevel], EvaluationCycle]:
        """(소분류 번호, 판정 등급) → 기준 추적 주기."""
        cycles = await EvaluationCycle.filter(small_checkup_id__in=small_checkup_ids)
        return {(cycle.small_checkup_id, cycle.level): cycle for cycle in cycles}

    async def find_published_texts(self, text_ids: list[int]) -> dict[int, EvaluationDefaultText]:
        """번호 → 쓴 적 있는 시스템 기본 문구. 지난 버전도 주고 아직 쓰지 않는 버전은 뺀다."""
        rows = await EvaluationDefaultText.filter(
            id__in=text_ids, version__published_at__isnull=False
        )
        return {row.id: row for row in rows}

    async def find_center_texts(
        self, center_id: int, text_ids: list[int]
    ) -> dict[int, EvaluationCenterDefaultText]:
        """번호 → 이 센터가 저장한 문구. 지난 줄과 해제한 줄도 준다."""
        rows = await EvaluationCenterDefaultText.filter(id__in=text_ids, center_id=center_id)
        return {row.id: row for row in rows}

    async def find_guides(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationGuide]:
        """소분류 번호 → 확정한 안내."""
        guides = await CheckupResultEvaluationGuide.filter(dispatch_id=dispatch_id)
        return {guide.small_checkup_id: guide for guide in guides}

    async def find_followups(self, dispatch_id: int) -> dict[int, CheckupResultEvaluationFollowup]:
        """소분류 번호 → 확정한 추적 설정."""
        followups = await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch_id)
        return {followup.small_checkup_id: followup for followup in followups}

    async def save_guide(self, guide: CheckupResultEvaluationGuide) -> None:
        """안내를 새로 넣거나, 있던 줄의 필수 문구와 추가 문구를 바꾼다."""
        if guide.id is None:
            await guide.save()
            return
        await CheckupResultEvaluationGuide.filter(id=guide.id).update(
            applied_default_text_id=guide.applied_default_text_id,
            applied_center_default_text_id=guide.applied_center_default_text_id,
            required_text=guide.required_text,
            required_text_source=guide.required_text_source,
            additional_text=guide.additional_text,
            updated_by_id=guide.updated_by_id,
            updated_at=datetime.now(UTC),
        )

    async def save_followup(self, followup: CheckupResultEvaluationFollowup) -> None:
        """추적 설정을 새로 넣거나, 있던 줄을 직접 지정한 날까지 모두 바꾼다."""
        if followup.id is None:
            await followup.save()
            return
        await CheckupResultEvaluationFollowup.filter(id=followup.id).update(
            cycle_months=followup.cycle_months,
            lead_days=followup.lead_days,
            cycle_source=followup.cycle_source,
            custom_send_date=followup.custom_send_date,
            updated_by_id=followup.updated_by_id,
            updated_at=datetime.now(UTC),
        )

    async def create_center_default_texts(
        self, rows: list[EvaluationCenterDefaultText]
    ) -> list[EvaluationCenterDefaultText]:
        """병원 기본 문구를 새 줄로 쌓는다. 번호가 채워진 줄을 돌려준다."""
        for row in rows:
            await row.save()
        return rows

    async def find_doctor_note(
        self, dispatch_id: int, small_checkup_id: int
    ) -> CheckupResultEvaluationDoctorNote | None:
        return await CheckupResultEvaluationDoctorNote.get_or_none(
            dispatch_id=dispatch_id, small_checkup_id=small_checkup_id
        )

    async def save_doctor_note(self, note: CheckupResultEvaluationDoctorNote) -> None:
        """의료진 소견을 새로 넣거나 고친다."""
        await note.save()

    async def delete_doctor_note(self, dispatch_id: int, small_checkup_id: int) -> None:
        await CheckupResultEvaluationDoctorNote.filter(
            dispatch_id=dispatch_id, small_checkup_id=small_checkup_id
        ).delete()

    async def delete_settings(self, dispatch_id: int) -> None:
        """검사별 안내·추적 설정·의료진 소견을 모두 지운다. 트랜잭션 안에서 부른다."""
        await CheckupResultEvaluationDoctorNote.filter(dispatch_id=dispatch_id).delete()
        await CheckupResultEvaluationGuide.filter(dispatch_id=dispatch_id).delete()
        await CheckupResultEvaluationFollowup.filter(dispatch_id=dispatch_id).delete()
