from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.accounts import AccessService
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0001_initial')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='access_service',
            field=fields.CharEnumField(description='접속할 수 있는 서비스', enum_type=AccessService, max_length=20),
        ),
    ]
