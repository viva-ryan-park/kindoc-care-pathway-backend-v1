from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_results import EvaluationLevel
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0022_fill_evaluation_states')]

    initial = False

    operations = [
        ops.CreateModel(
            name='EvaluationCycle',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='검사항목(소분류)', db_constraint=True, to_field='id', related_name='evaluation_cycles', on_delete=OnDelete.RESTRICT)),
                ('level', fields.CharEnumField(description='판정 등급', enum_type=EvaluationLevel, max_length=10)),
                ('cycle_months', fields.SmallIntField(description='검진일부터 다시 검사할 때까지의 개월 수. 0 은 즉시')),
                ('lead_days', fields.SmallIntField(description='다시 검사할 날보다 먼저 안내를 보내는 일수')),
            ],
            options={'table': 'evaluation_cycles', 'app': 'models', 'unique_together': (('small_checkup_id', 'level'),), 'pk_attr': 'id', 'table_description': '유소견 추적 주기. 검사항목과 판정 등급마다 한 줄이다. 마이그레이션으로만 넣는다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='EvaluationDefaultTextVersion',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('version', fields.IntField(unique=True, description='버전 번호')),
                ('published_at', fields.DatetimeField(null=True, description='쓰기 시작한 시각. 비어 있으면 아직 쓰지 않는다', auto_now=False, auto_now_add=False)),
                ('description', fields.CharField(null=True, description='버전 설명', max_length=255)),
            ],
            options={'table': 'evaluation_default_text_versions', 'app': 'models', 'pk_attr': 'id', 'table_description': '유소견 기본 안내 문구 전체의 버전.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='EvaluationDefaultText',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('version', fields.ForeignKeyField('models.EvaluationDefaultTextVersion', source_field='version_id', description='문구 버전', db_constraint=True, to_field='id', related_name='default_texts', on_delete=OnDelete.RESTRICT)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', null=True, description='검사항목(소분류). 비어 있으면 공통 문구', db_constraint=True, to_field='id', related_name='evaluation_default_texts', on_delete=OnDelete.RESTRICT)),
                ('level', fields.CharEnumField(description='판정 등급', enum_type=EvaluationLevel, max_length=10)),
                ('text', fields.TextField(description='안내 문구', unique=False)),
            ],
            options={'table': 'evaluation_default_texts', 'app': 'models', 'unique_together': (('version_id', 'small_checkup_id', 'level'),), 'pk_attr': 'id', 'table_description': '유소견 기본 안내 문구. 검사 전용 문구가 없으면 그 등급의 공통 문구를 쓴다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
