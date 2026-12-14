from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0005_password_change')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='inactivity_released_at',
            field=fields.DatetimeField(null=True, description='관리자가 미사용 차단을 푼 시각', auto_now=False, auto_now_add=False),
        ),
    ]
