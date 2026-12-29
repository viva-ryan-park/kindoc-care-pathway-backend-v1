"""검사항목과 신체 부위 연결의 외래키 제약(0013) 통합 테스트."""

import pytest
from tortoise.exceptions import IntegrityError

from app.db.models import BodyPart, SmallCheckup
from tests.factories.checkup_items import create_small_checkup


async def test_small_checkup_has_no_body_part_by_default() -> None:
    small_checkup = await create_small_checkup()

    assert (await SmallCheckup.get(id=small_checkup.id)).body_part_id is None


async def test_unknown_body_part_id_is_rejected() -> None:
    small_checkup = await create_small_checkup()

    with pytest.raises(IntegrityError):
        await SmallCheckup.filter(id=small_checkup.id).update(body_part_id=999_999)


async def test_body_part_in_use_cannot_be_deleted() -> None:
    body_part = await BodyPart.create(code="thyroid", name="갑상선", sort_order=2)
    small_checkup = await create_small_checkup()
    await SmallCheckup.filter(id=small_checkup.id).update(body_part_id=body_part.id)

    with pytest.raises(IntegrityError):
        await BodyPart.filter(id=body_part.id).delete()

    assert (await SmallCheckup.get(id=small_checkup.id)).body_part_id == body_part.id
