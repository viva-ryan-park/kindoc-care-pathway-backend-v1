"""기초 데이터(병원규모, 검사 대·중·소분류, 해석 기준)를 넣는다.

값은 base_data/ 의 JSON 파일에 있다. 모든 환경이 같은 값을 쓴다.
검사항목은 번호 대신 검사 코드로 잇는다. 병원규모는 센터 데이터가 번호로 가리키므로 번호도 정해 넣는다.
"""

import json
from pathlib import Path

from tortoise import migrations
from tortoise.migrations import operations as ops

BASE_DATA_DIR = Path(__file__).parent / "base_data"


def read_rows(name):
    return json.loads((BASE_DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))


async def fill(apps, schema_editor):
    hospital_category_model = apps.get_model("models", "HospitalCategory")
    large_model = apps.get_model("models", "LargeCheckup")
    middle_model = apps.get_model("models", "MiddleCheckup")
    small_model = apps.get_model("models", "SmallCheckup")
    criteria_model = apps.get_model("models", "SmallCheckupCriteria")

    await hospital_category_model.bulk_create(
        [hospital_category_model(**row) for row in read_rows("hospital_categories")]
    )

    await large_model.bulk_create([large_model(**row) for row in read_rows("large_checkups")])
    large_ids = dict(await large_model.all().values_list("code", "id"))

    await middle_model.bulk_create(
        [
            middle_model(large_checkup_id=large_ids[row.pop("large_checkup_code")], **row)
            for row in read_rows("middle_checkups")
        ]
    )
    middle_ids = dict(await middle_model.all().values_list("code", "id"))

    await small_model.bulk_create(
        [
            small_model(
                large_checkup_id=large_ids[row.pop("large_checkup_code")],
                middle_checkup_id=middle_ids[row.pop("middle_checkup_code")],
                **row,
            )
            for row in read_rows("small_checkups")
        ]
    )
    small_ids = dict(await small_model.all().values_list("code", "id"))

    await criteria_model.bulk_create(
        [
            criteria_model(small_checkup_id=small_ids[row.pop("small_checkup_code")], **row)
            for row in read_rows("small_checkup_criterias")
        ]
    )


async def clear(apps, schema_editor):
    for name in (
        "SmallCheckupCriteria",
        "SmallCheckup",
        "MiddleCheckup",
        "LargeCheckup",
        "HospitalCategory",
    ):
        await apps.get_model("models", name).all().delete()


class Migration(migrations.Migration):
    dependencies = [("models", "0001_initial")]

    initial = False

    operations = [ops.RunPython(fill, clear)]
