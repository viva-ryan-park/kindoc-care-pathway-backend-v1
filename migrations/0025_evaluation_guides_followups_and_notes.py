from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import EvaluationCycleSource, EvaluationLevel, EvaluationRequiredTextSource, EvaluationSendDateSource
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0024_fill_evaluation_default_texts_and_cycles')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultEvaluationDoctorNote',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_doctor_notes', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='판정한 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_doctor_notes', on_delete=OnDelete.RESTRICT)),
                ('doctor_note', fields.TextField(description='의료진 소견', unique=False)),
                ('updated_by', fields.ForeignKeyField('models.Account', source_field='updated_by_id', null=True, description='마지막으로 바꾼 사람', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_doctor_notes', on_delete=OnDelete.SET_NULL)),
            ],
            options={'table': 'checkup_result_evaluation_doctor_notes', 'app': 'models', 'unique_together': (('dispatch_id', 'small_checkup_id'),), 'pk_attr': 'id', 'table_description': '유소견 검사 하나의 의료진 소견. 병원 내부용이라 수검자에게 보이지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultEvaluationFollowup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_followups', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='판정한 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_followups', on_delete=OnDelete.RESTRICT)),
                ('cycle_months', fields.SmallIntField(description='검진일부터 다시 검사할 때까지의 개월 수. 0 은 즉시')),
                ('lead_days', fields.SmallIntField(description='다시 검사할 날보다 먼저 안내를 보내는 일수')),
                ('cycle_source', fields.CharEnumField(description='주기를 누가 정했는지', enum_type=EvaluationCycleSource, max_length=20)),
                ('custom_send_date', fields.DateField(null=True, description='직접 지정한 발송일 (KST). 비어 있으면 주기로 계산한다')),
                ('updated_by', fields.ForeignKeyField('models.Account', source_field='updated_by_id', null=True, description='마지막으로 바꾼 사람', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_followups', on_delete=OnDelete.SET_NULL)),
            ],
            options={'table': 'checkup_result_evaluation_followups', 'app': 'models', 'unique_together': (('dispatch_id', 'small_checkup_id'),), 'pk_attr': 'id', 'table_description': '유소견 검사 하나의 추적 주기와 발송일 설정. 검토를 확정할 때 만든다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='EvaluationCenterDefaultText',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('center', fields.ForeignKeyField('models.CheckupCenter', source_field='center_id', description='문구를 저장한 검진센터', db_constraint=True, to_field='id', related_name='evaluation_center_default_texts', on_delete=OnDelete.RESTRICT)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='검사항목(소분류)', db_constraint=True, to_field='id', related_name='evaluation_center_default_texts', on_delete=OnDelete.RESTRICT)),
                ('level', fields.CharEnumField(description='판정 등급', enum_type=EvaluationLevel, max_length=10)),
                ('text', fields.TextField(null=True, description='안내 문구. 비어 있으면 병원 기본 문구를 해제한 것이다', unique=False)),
                ('created_by', fields.ForeignKeyField('models.Account', source_field='created_by_id', null=True, description='저장한 사람', db_constraint=True, to_field='id', related_name='evaluation_center_default_texts', on_delete=OnDelete.SET_NULL)),
                ('request_id', fields.CharField(description='요청 번호. 같은 요청에서 생긴 변경 이벤트와 같다', max_length=36)),
            ],
            options={'table': 'evaluation_center_default_texts', 'app': 'models', 'indexes': [Index(fields=['center_id', 'small_checkup_id', 'level', 'id'])], 'pk_attr': 'id', 'table_description': '병원이 저장한 유소견 기본 안내 문구의 이력.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultEvaluationGuide',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_guides', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='판정한 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_guides', on_delete=OnDelete.RESTRICT)),
                ('applied_default_text', fields.ForeignKeyField('models.EvaluationDefaultText', source_field='applied_default_text_id', description='확정할 때의 시스템 기본 문구', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_guides', on_delete=OnDelete.RESTRICT)),
                ('applied_center_default_text', fields.ForeignKeyField('models.EvaluationCenterDefaultText', source_field='applied_center_default_text_id', null=True, description='확정할 때의 병원 기본 문구. 없으면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_guides', on_delete=OnDelete.RESTRICT)),
                ('required_text', fields.TextField(description='필수 문구', unique=False)),
                ('required_text_source', fields.CharEnumField(description='필수 문구가 어디서 왔는지', enum_type=EvaluationRequiredTextSource, max_length=20)),
                ('additional_text', fields.CharField(null=True, description='추가 문구', max_length=200)),
                ('updated_by', fields.ForeignKeyField('models.Account', source_field='updated_by_id', null=True, description='마지막으로 바꾼 사람', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_guides', on_delete=OnDelete.SET_NULL)),
            ],
            options={'table': 'checkup_result_evaluation_guides', 'app': 'models', 'unique_together': (('dispatch_id', 'small_checkup_id'),), 'pk_attr': 'id', 'table_description': '유소견 검사 하나의 병원 안내. 검토를 확정할 때 만든다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='cycle_months',
            field=fields.SmallIntField(null=True, description='예약할 때의 추적 주기(개월)'),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='fail_reason',
            field=fields.TextField(null=True, description='발송 실패 사유', unique=False),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='lead_days',
            field=fields.SmallIntField(null=True, description='예약할 때의 먼저 보내는 일수'),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='level',
            field=fields.CharEnumField(null=True, description='예약할 때의 판정 등급', enum_type=EvaluationLevel, max_length=10),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='planned_send_round',
            field=fields.IntField(null=True, description='예정 차수. 이 예약이 성공하면 몇 번째 발송인지'),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='send_date_source',
            field=fields.CharEnumField(null=True, description='발송일을 어떻게 정했는지', enum_type=EvaluationSendDateSource, max_length=20),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='template_code',
            field=fields.CharField(null=True, description='알림톡 템플릿 코드', max_length=50),
        ),
    ]
