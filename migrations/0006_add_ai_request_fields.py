from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0005_add_access_logs')]

    initial = False

    operations = [
        ops.AddField(
            model_name='CheckupResult',
            name='result_key',
            field=fields.CharField(null=True, unique=True, description='검진 결과 키 (UUID v4). AI 서버 요청·콜백 주소에 쓴다', max_length=36),
        ),
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='ai_requested_at',
            field=fields.DatetimeField(null=True, description='AI 서버에 마지막으로 보낸 시각', auto_now=False, auto_now_add=False),
        ),
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='transaction_id',
            field=fields.CharField(null=True, description='AI 서버에 마지막으로 보낸 요청 번호', max_length=64),
        ),
    ]
