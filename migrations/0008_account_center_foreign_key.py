from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0007_checkup_centers')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='center',
            field=fields.ForeignKeyField('models.CheckupCenter', source_field='center_id', null=True, description='소속 센터 (병원 담당자)', db_constraint=True, to_field='id', related_name='accounts', on_delete=OnDelete.RESTRICT),
        ),
    ]
