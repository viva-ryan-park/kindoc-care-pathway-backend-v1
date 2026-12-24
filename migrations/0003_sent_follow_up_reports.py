from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0002_checkup_result_health_ages')]

    initial = False

    operations = [
        ops.CreateModel(
            name='SentFollowUpReport',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('checkup_result', fields.ForeignKeyField('models.CheckupResult', source_field='checkup_result_id', description='검진 결과', db_constraint=True, to_field='id', related_name='sent_follow_up_reports', on_delete=OnDelete.CASCADE)),
                ('report', fields.JSONField(description='보고서 한 벌. 추적관찰 보고서 조회 응답과 같은 내용이고 이름은 가린 값이다', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('sent_at', fields.DatetimeField(description='발송에 성공한 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'sent_follow_up_reports', 'app': 'models', 'pk_attr': 'id', 'table_description': '발송에 성공한 시점의 추적관찰 보고서 한 벌. 수검자에게는 가장 최근 행을 보여 준다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
