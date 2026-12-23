from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0001_initial')]

    initial = False

    operations = [
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='is_changed_after_reservation',
            field=fields.BooleanField(default=False, description='예약 후 결과 변경. 발송예약 중 검사값이 바뀜'),
        ),
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='is_correction_send_required',
            field=fields.BooleanField(default=False, description='정정 발송 필요. 발송성공한 뒤 검사값이 바뀜'),
        ),
    ]
