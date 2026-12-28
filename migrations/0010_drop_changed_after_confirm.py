from tortoise import migrations
from tortoise.migrations import operations as ops

class Migration(migrations.Migration):
    dependencies = [('models', '0009_drop_follow_up_change_marks')]

    initial = False

    operations = [
        ops.RemoveField(model_name='CheckupResultDispatch', name='is_changed_after_confirm'),
    ]
