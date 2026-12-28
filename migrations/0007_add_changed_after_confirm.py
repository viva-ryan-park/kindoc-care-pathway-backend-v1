from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0006_fill_evaluation_ranges')]

    initial = False

    operations = [
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='is_changed_after_confirm',
            field=fields.BooleanField(default=False, description='확정 후 결과 변경. 유소견을 확정한 뒤 검사값이 바뀜'),
        ),
    ]
