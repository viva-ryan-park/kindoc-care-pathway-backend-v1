"""검진 결과의 부위별 건강나이. AI 서버에서 받아 저장한다.

한 부위라도 비어 있으면 다시 받아 빈 부위만 채운다. AI 서버는 검사값이 부족한 부위와 모델이
응답하지 못한 부위를 구분해 주지 않아, 빈 부위가 있으면 언제나 다시 받아 본다.
"""

from loguru import logger
from tortoise.transactions import in_transaction

from app.ai_summaries.service import to_queue_detail
from app.db.config import DEFAULT_CONNECTION
from app.db.models import CheckupResult, CheckupResultDetail, CheckupResultHealthAge
from app.enums.health_ages import HealthAgeOrgan
from app.health_ages.repository import HealthAgeRepository
from app.health_ages.schemas import HealthAgeCreateData
from app.integrations.innerpink.exceptions import InnerpinkRequestError
from app.integrations.innerpink.health_ages import (
    HealthAgeClient,
    HealthAgeRequest,
    HealthAgeResponse,
)
from app.lib.timezones import to_kst

# 돌려주는 순서
_ORGAN_ORDER = {organ: order for order, organ in enumerate(HealthAgeOrgan)}


class HealthAgeService:
    def __init__(self, repository: HealthAgeRepository, client: HealthAgeClient) -> None:
        self.repository = repository
        self.client = client

    async def get_health_ages(self, checkup_result_id: int) -> list[CheckupResultHealthAge]:
        """저장된 건강나이. 빈 부위가 있으면 먼저 다시 받아 채운다. 받지 못한 부위는 빠진다."""
        await self.fill_health_ages(checkup_result_id)
        return await self.find_saved_health_ages(checkup_result_id)

    async def find_saved_health_ages(self, checkup_result_id: int) -> list[CheckupResultHealthAge]:
        """저장된 건강나이만. AI 서버를 부르지 않아 트랜잭션 안에서 써도 된다."""
        health_ages = await self.repository.find_health_ages(checkup_result_id)
        return sorted(health_ages, key=lambda health_age: _ORGAN_ORDER[health_age.organ])

    async def fill_health_ages(self, checkup_result_id: int) -> None:
        """빈 부위를 AI 서버에서 받아 채운다. 저장된 부위는 그대로 둔다.

        AI 서버가 응답하지 않으면 비워 둔다. 받는 사이에 결과를 고쳤으면 고치기 전 값으로
        계산한 것이라 저장하지 않는다. 고친 쪽이 다시 받는다.
        """
        if not self.client.enabled:
            logger.info("health_age_fill_skipped", checkup_result_id=checkup_result_id)
            return
        if not await self._find_missing_organs(checkup_result_id):
            return
        checkup_result = await self.repository.find_checkup_result(checkup_result_id)
        if checkup_result is None:
            return
        details = await self.repository.find_details(checkup_result_id)
        request = _to_request(checkup_result, details)
        if request is None:
            return
        try:
            response = await self.client.compute(request, result_key=checkup_result.result_key)
        except InnerpinkRequestError:
            # 실패는 클라이언트가 로그로 남긴다
            return
        received = _to_create_data(response)
        async with in_transaction(DEFAULT_CONNECTION):
            await self.repository.lock_dispatch(checkup_result_id)
            if await self.repository.find_detail_ids(checkup_result_id) != [
                detail.id for detail in details
            ]:
                logger.info("health_age_outdated", checkup_result_id=checkup_result_id)
                return
            # 거의 동시에 받은 다른 요청이 먼저 채웠을 수 있어 잠근 뒤 다시 본다
            missing_organs = await self._find_missing_organs(checkup_result_id)
            await self.repository.create_health_ages(
                checkup_result_id, [data for data in received if data.organ in missing_organs]
            )

    async def fill_all_health_ages(self, checkup_result_ids: list[int]) -> None:
        """일괄 등록 뒤 백그라운드에서 한 건씩 채운다. 실패해도 다음 건으로."""
        for checkup_result_id in checkup_result_ids:
            try:
                await self.fill_health_ages(checkup_result_id)
            except Exception:
                logger.opt(exception=True).error(
                    "health_age_fill_failed", checkup_result_id=checkup_result_id
                )

    async def clear_health_ages(self, checkup_result_id: int) -> None:
        """건강나이를 모두 지운다. 검사값을 고치는 트랜잭션 안에서 부른다.

        고친 검사값과 고치기 전 건강나이가 함께 보이지 않게 한다 (위험통제).
        """
        await self.repository.delete_health_ages(checkup_result_id)

    async def _find_missing_organs(self, checkup_result_id: int) -> set[HealthAgeOrgan]:
        saved = await self.repository.find_health_ages(checkup_result_id)
        return set(HealthAgeOrgan) - {health_age.organ for health_age in saved}


def _to_request(
    checkup_result: CheckupResult, details: list[CheckupResultDetail]
) -> HealthAgeRequest | None:
    """계산에 꼭 필요한 생년월일·성별이 없으면 None."""
    if checkup_result.target_birthday is None or checkup_result.target_gender is None:
        return None
    return HealthAgeRequest(
        birthday=checkup_result.target_birthday,
        gender=checkup_result.target_gender,
        checkup_date=to_kst(checkup_result.checkup_date).date(),
        checkup_details=[
            to_queue_detail(detail)
            for detail in details
            # 소분류가 지워진 값은 코드와 해석 기준이 없어 계산에 쓰이지 않고, 보내면 거절된다
            if detail.small_checkup is not None and detail.small_checkup_criteria is not None
        ],
    )


def _to_create_data(response: HealthAgeResponse) -> list[HealthAgeCreateData]:
    """건강나이가 있는 부위만. 모르는 부위는 뺀다."""
    received = []
    for organ in HealthAgeOrgan:
        result = response.organs.get(organ.value.lower())
        if result is None or result.prediction.scaled_age is None:
            continue
        received.append(
            HealthAgeCreateData(
                organ=organ,
                health_age=result.prediction.scaled_age,
                peer_rank=None if result.ranking is None else result.ranking.rank,
                best_age_difference=None if result.ranking is None else result.ranking.best_age,
            )
        )
    return received
