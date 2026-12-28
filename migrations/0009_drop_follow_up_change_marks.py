from tortoise import migrations
from tortoise.migrations import operations as ops

class Migration(migrations.Migration):
    dependencies = [('models', '0008_drop_sent_follow_up_reports')]

    initial = False

    operations = [
        ops.RemoveField(model_name='CheckupResultDispatch', name='is_changed_after_reservation'),
        ops.RemoveField(model_name='CheckupResultDispatch', name='is_correction_send_required'),
    ]
