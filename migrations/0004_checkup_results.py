from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import CheckupType, DispatchStateType, EvaluationState, ReservationType, SendState, SummaryKind, SummaryState
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0003_checkup_items')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResult',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('target_name', fields.CharField(default='', description='수검자 이름', max_length=50)),
                ('target_gender', fields.SmallIntField(null=True, description='수검자 성별. 1 남, 2 여')),
                ('target_birthday', fields.DateField(null=True, description='수검자 생년월일')),
                ('center', fields.ForeignKeyField('models.CheckupCenter', source_field='center_id', description='검진 센터', db_constraint=True, to_field='id', related_name='checkup_results', on_delete=OnDelete.RESTRICT)),
                ('checkup_type', fields.CharEnumField(description='검진 타입', enum_type=CheckupType, max_length=20)),
                ('checkup_date', fields.DatetimeField(description='검진일', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'checkup_results', 'app': 'models', 'pk_attr': 'id', 'table_description': '검진 결과 한 건 (기존 checkup_results).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultDetail',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('checkup_result', fields.ForeignKeyField('models.CheckupResult', source_field='checkup_result_id', description='검진 결과', db_constraint=True, to_field='id', related_name='details', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', null=True, description='소분류', db_constraint=True, to_field='id', related_name='result_details', on_delete=OnDelete.SET_NULL)),
                ('small_checkup_criteria', fields.ForeignKeyField('models.SmallCheckupCriteria', source_field='small_checkup_criteria_id', null=True, description='등록 당시 해석 기준', db_constraint=True, to_field='id', related_name='result_details', on_delete=OnDelete.SET_NULL)),
                ('value', fields.TextField(description='결과 값. 값이 없으면 빈 문자열', unique=False)),
                ('unit', fields.CharField(default='', description='등록 당시 소분류 단위', max_length=30)),
                ('is_positive', fields.BooleanField(null=True, description='등록 당시 해석 기준의 정성 기준')),
                ('is_warning', fields.BooleanField(default=False, description='등록할 때 기준 범위를 벗어났는지 계산한 값')),
            ],
            options={'table': 'checkup_result_details', 'app': 'models', 'pk_attr': 'id', 'table_description': '검진 결과의 소분류별 값 (기존 checkup_result_details 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultDispatch',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('checkup_result', fields.OneToOneField('models.CheckupResult', source_field='checkup_result_id', description='검진 결과', db_constraint=True, to_field='id', related_name='dispatch', on_delete=OnDelete.CASCADE)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='최근 작성자', db_constraint=True, to_field='id', related_name='checkup_result_dispatches', on_delete=OnDelete.SET_NULL)),
                ('resv_type', fields.CharEnumField(description='예약 방식', enum_type=ReservationType, max_length=20)),
                ('target_phone', fields.CharField(description='수검자 연락처. 발송에 쓴다', max_length=50)),
                ('is_third_party', fields.BooleanField(default=True, description='정보제공동의')),
                ('summary_state', fields.CharEnumField(default=SummaryState.REGISTERED, db_index=True, description='종합소견 상태', enum_type=SummaryState, max_length=30)),
                ('send_state', fields.CharEnumField(null=True, db_index=True, description='발송 상태. 발송예약 전에는 비어 있다', enum_type=SendState, max_length=20)),
                ('send_date', fields.DateField(null=True, description='발송(예정)일')),
                ('summary_edited_at', fields.DatetimeField(null=True, description='관리자가 종합소견을 마지막으로 바꾼 시각', auto_now=False, auto_now_add=False)),
                ('send_edited_at', fields.DatetimeField(null=True, description='관리자가 발송을 마지막으로 바꾼 시각', auto_now=False, auto_now_add=False)),
                ('evaluation_state', fields.CharEnumField(default=EvaluationState.REGISTERED, db_index=True, description='유소견 상태', enum_type=EvaluationState, max_length=20)),
                ('evaluation_edited_at', fields.DatetimeField(null=True, description='관리자가 유소견을 마지막으로 바꾼 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'checkup_result_dispatches', 'app': 'models', 'pk_attr': 'id', 'table_description': '검진 결과 한 건의 진행 상태 (기존 checkup_result_dispatches).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultDispatchStateLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='state_logs', on_delete=OnDelete.CASCADE)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='바꾼 사람. 시스템 처리면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_dispatch_state_logs', on_delete=OnDelete.SET_NULL)),
                ('state_type', fields.CharEnumField(description='바꾼 상태. SUMMARY 소견, SEND 발송', enum_type=DispatchStateType, max_length=20)),
                ('state', fields.CharField(description='바뀐 뒤 상태', max_length=30)),
                ('send_date', fields.DateField(null=True, description='발송 예약할 때 고른 날짜')),
            ],
            options={'table': 'checkup_result_dispatch_state_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '종합소견·발송 상태 이력 (기존 checkup_result_dispatch_state_logs).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultSummary',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='summaries', on_delete=OnDelete.CASCADE)),
                ('summary', fields.TextField(description='소견 내용', unique=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='확정한 사람. AI 소견과 병원 원래 소견이면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_summaries', on_delete=OnDelete.SET_NULL)),
                ('status', fields.CharEnumField(null=True, db_index=True, description='소견 구분', enum_type=SummaryKind, max_length=20)),
            ],
            options={'table': 'checkup_result_summaries', 'app': 'models', 'pk_attr': 'id', 'table_description': '종합소견 (기존 checkup_result_dispatches__summary 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
