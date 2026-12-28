from tortoise import migrations
from tortoise.migrations import operations as ops

class Migration(migrations.Migration):
    dependencies = [('models', '0007_add_changed_after_confirm')]

    initial = False

    operations = [
        ops.DeleteModel(name='SentFollowUpReport'),
    ]
