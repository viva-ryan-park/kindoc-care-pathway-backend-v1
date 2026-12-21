from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0014_fill_identity_key')]

    initial = False

    operations = [
        ops.AlterField(
            model_name='CheckupResult',
            name='identity_key',
            field=fields.CharField(unique=True, description='같은 결과 판단 값. 이름·성별·생년월일·연락처·센터·검진일의 SHA-256', max_length=64),
        ),
    ]
