from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import SendState
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0014_fill_body_parts')]

    initial = False

    operations = [
        ops.CreateModel(
            name='FollowUpReportSendSchedule',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='follow_up_report_send_schedules', on_delete=OnDelete.CASCADE)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='예약한 사람. 시스템 처리면 비어 있다', db_constraint=True, to_field='id', related_name='follow_up_report_send_schedules', on_delete=OnDelete.SET_NULL)),
                ('send_date', fields.DateField(description='발송일 (KST)')),
                ('status', fields.CharEnumField(default=SendState.WAIT, description='예약 상태', enum_type=SendState, max_length=10)),
                ('claimed_at', fields.DatetimeField(null=True, description='메시지허브에 넣으려고 집은 시각. 있으면 예약을 바꾸거나 취소할 수 없다', auto_now=False, auto_now_add=False)),
                ('msghub_registered_at', fields.DatetimeField(null=True, description='메시지허브에 넣은 시각. 집었는데 비어 있으면 들어갔는지 모른다', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'follow_up_report_send_schedules', 'app': 'models', 'indexes': [Index(fields=['status', 'send_date'])], 'pk_attr': 'id', 'table_description': '추적관찰 보고서 발송 예약.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
