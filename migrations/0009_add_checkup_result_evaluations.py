from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import DispatchStateType, EvaluationLevel
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0008_result_key_not_null')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultEvaluation',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluations', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='판정한 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluations', on_delete=OnDelete.RESTRICT)),
                ('level', fields.CharEnumField(null=True, db_index=True, description='판정 등급. 비어 있으면 AI 가 판정하지 못한 항목', enum_type=EvaluationLevel, max_length=10)),
                ('origin_value', fields.TextField(null=True, description='검진결과 값', unique=False)),
                ('ai_ref_value', fields.TextField(null=True, description='판정 참고치', unique=False)),
                ('ai_ref_unit', fields.CharField(null=True, description='판정 참고치 단위', max_length=255)),
                ('fail_reason', fields.CharField(null=True, description='AI 판정 실패 사유. ai_unresolved, out_of_range 등', max_length=50)),
            ],
            options={'table': 'checkup_result_evaluations', 'app': 'models', 'pk_attr': 'id', 'table_description': '유소견 판정 결과 (기존 checkup_result_dispatches__evaluations 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='CheckupResultDispatch',
            name='evaluation_transaction_id',
            field=fields.CharField(null=True, description='AI 서버에 마지막으로 보낸 유소견 요청 번호', max_length=64),
        ),
        ops.AlterModelOptions(
            name='CheckupResultDispatchStateLog',
            options={'table': 'checkup_result_dispatch_state_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '종합소견·발송·유소견 상태 이력 (기존 checkup_result_dispatch_state_logs).'},
        ),
        ops.AlterField(
            model_name='CheckupResultDispatchStateLog',
            name='state_type',
            field=fields.CharEnumField(description='바꾼 상태. SUMMARY 소견, SEND 발송, EVALUATION 유소견', enum_type=DispatchStateType, max_length=20),
        ),
    ]
