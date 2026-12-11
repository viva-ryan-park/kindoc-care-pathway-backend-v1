from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0001_accounts')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='refresh_token_expires_at',
            field=fields.DatetimeField(null=True, description='리프레시 토큰이 끝나는 시각', auto_now=False, auto_now_add=False),
        ),
    ]
