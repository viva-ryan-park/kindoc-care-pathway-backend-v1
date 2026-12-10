from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0005_account_totp')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='inactivity_released_at',
            field=fields.DatetimeField(null=True, description='관리자가 미사용 차단을 푼 시각. 차단 기간은 이 시각부터 다시 센다', auto_now=False, auto_now_add=False),
        ),
    ]
