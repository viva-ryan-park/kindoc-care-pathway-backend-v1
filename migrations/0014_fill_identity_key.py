import hashlib
import json

from tortoise import migrations
from tortoise.migrations import operations as ops


def build_identity_key(row) -> str:
    """등록 코드(checkup_results.service.build_identity_key)와 같은 값을 낸다.

    마이그레이션은 만든 때의 계산을 그대로 지녀야 해서 앱 코드를 불러 쓰지 않고 옮겨 적는다.
    DB 의 검진일은 UTC 로 저장되어 있다.
    """
    birthday = row["target_birthday"]
    text = json.dumps(
        [
            row["target_name"],
            row["target_gender"],
            birthday.isoformat() if birthday else None,
            row["target_phone"] or "",
            row["center_id"],
            row["checkup_date"].strftime("%Y-%m-%dT%H:%M:%S"),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(text.encode()).hexdigest()


async def fill_identity_key(apps, schema_editor):
    """이미 있는 검진 결과에 같은 결과 판단 값을 채운다.

    연락처는 진행 상태 테이블에 있어 함께 읽는다. 진행 상태가 없는 행은 빈 연락처로 계산한다.
    """
    client = schema_editor.client
    _, rows = await client.execute_query(
        "SELECT r.id, r.target_name, r.target_gender, r.target_birthday, r.center_id, "
        "r.checkup_date, d.target_phone "
        "FROM checkup_results r "
        "LEFT JOIN checkup_result_dispatches d ON d.checkup_result_id = r.id "
        "WHERE r.identity_key IS NULL"
    )
    for row in rows:
        await client.execute_query(
            "UPDATE checkup_results SET identity_key = %s WHERE id = %s",
            [build_identity_key(row), row["id"]],
        )


class Migration(migrations.Migration):
    dependencies = [('models', '0013_add_identity_key')]

    initial = False

    operations = [
        ops.RunPython(fill_identity_key, ops.RunPython.noop),
    ]
