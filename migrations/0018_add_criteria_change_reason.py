from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0017_add_access_reason')]

    initial = False

    operations = [
        ops.AddField(
            model_name='SmallCheckupCriteria',
            name='account',
            field=fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='기준을 바꾼 관리자. 마이그레이션으로 넣은 행은 비어 있다', db_constraint=True, to_field='id', related_name='small_checkup_criterias', on_delete=OnDelete.SET_NULL),
        ),
        ops.AddField(
            model_name='SmallCheckupCriteria',
            name='reason',
            field=fields.CharField(null=True, description='기준을 바꾼 사유. 마이그레이션으로 넣은 행은 비어 있다', max_length=255),
        ),
    ]
