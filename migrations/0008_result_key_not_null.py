from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0007_fill_result_key')]

    initial = False

    operations = [
        ops.AlterField(
            model_name='CheckupResult',
            name='result_key',
            field=fields.CharField(unique=True, description='검진 결과 키 (UUID v4). AI 서버 요청·콜백 주소에 쓴다', max_length=36),
        ),
    ]
