from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import MemoWriterType
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0010_add_evaluation_send_schedules')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultMemo',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='memos', on_delete=OnDelete.CASCADE)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', description='쓴 사람', db_constraint=True, to_field='id', related_name='checkup_result_memos', on_delete=OnDelete.CASCADE)),
                ('memo', fields.TextField(null=True, description='메모 내용', unique=False)),
                ('writer_type', fields.CharEnumField(db_index=True, description='쓴 쪽. 관리자 또는 병원', enum_type=MemoWriterType, max_length=10)),
            ],
            options={'table': 'checkup_result_memos', 'app': 'models', 'pk_attr': 'id', 'table_description': '검진 결과 메모 (기존 checkup_result_dispatch__memo 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
