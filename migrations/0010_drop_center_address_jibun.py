from tortoise import migrations
from tortoise.migrations import operations as ops

class Migration(migrations.Migration):
    dependencies = [('models', '0009_account_center_constraint')]

    initial = False

    operations = [
        ops.RemoveField(model_name='CheckupCenter', name='address_jibun'),
    ]
