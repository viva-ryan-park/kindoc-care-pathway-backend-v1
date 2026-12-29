from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0011_evaluation_send_retry_and_claim')]

    initial = False

    operations = [
        ops.CreateModel(
            name='BodyPart',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='부위 코드 (예: thyroid)', max_length=30)),
                ('name', fields.CharField(description='화면에 보이는 부위 이름', max_length=30)),
                ('sort_order', fields.IntField(default=0, description='화면에 보이는 순서')),
            ],
            options={'table': 'body_parts', 'app': 'models', 'pk_attr': 'id', 'table_description': '검사의 신체 부위. 유소견 보고서에서 부위별로 검사를 센다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='SmallCheckup',
            name='body_part',
            field=fields.ForeignKeyField('models.BodyPart', source_field='body_part_id', null=True, description='신체 부위. 정하지 않은 항목은 비어 있다', db_constraint=True, to_field='id', related_name='small_checkups', on_delete=OnDelete.RESTRICT),
        ),
    ]
