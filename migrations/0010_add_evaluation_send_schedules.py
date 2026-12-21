from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import EvaluationSendStatus
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0009_add_checkup_result_evaluations')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultEvaluationSendSchedule',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_send_schedules', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='안내할 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_send_schedules', on_delete=OnDelete.RESTRICT)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='예약한 사람. 시스템 처리면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_send_schedules', on_delete=OnDelete.SET_NULL)),
                ('send_date', fields.DateField(description='발송일 (KST)')),
                ('status', fields.CharEnumField(default=EvaluationSendStatus.RESERVED, description='예약 상태', enum_type=EvaluationSendStatus, max_length=10)),
            ],
            options={'table': 'checkup_result_evaluation_send_schedules', 'app': 'models', 'indexes': [Index(fields=['status', 'send_date']), Index(fields=['dispatch_id', 'small_checkup_id'])], 'pk_attr': 'id', 'table_description': '유소견 안내 발송 예약 (기존 checkup_result_dispatches__evaluation_send_schedules 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
