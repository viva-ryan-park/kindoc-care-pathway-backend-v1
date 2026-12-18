from uuid import uuid4

from tortoise import migrations
from tortoise.migrations import operations as ops


async def fill_result_key(apps, schema_editor):
    """이미 있는 검진 결과에 검진 결과 키(UUID v4)를 채운다.

    MySQL UUID() 는 v1(시각 기반)이라 쓰지 않고 파이썬 uuid4 로 한 줄씩 넣는다.
    """
    client = schema_editor.client
    _, rows = await client.execute_query(
        "SELECT id FROM checkup_results WHERE result_key IS NULL"
    )
    for row in rows:
        await client.execute_query(
            "UPDATE checkup_results SET result_key = %s WHERE id = %s",
            [str(uuid4()), row["id"]],
        )


class Migration(migrations.Migration):
    dependencies = [('models', '0006_add_ai_request_fields')]

    initial = False

    operations = [
        ops.RunPython(fill_result_key, ops.RunPython.noop),
    ]
