from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from app.enums.checkup_results import EvaluationLevel
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0004_examinee_access_logs')]

    initial = False

    operations = [
        ops.CreateModel(
            name='SmallCheckupEvaluationRange',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('small_checkup_criteria', fields.ForeignKeyField('models.SmallCheckupCriteria', source_field='small_checkup_criteria_id', description='해석 기준', db_constraint=True, to_field='id', related_name='evaluation_ranges', on_delete=OnDelete.CASCADE)),
                ('evaluation_level', fields.CharEnumField(description='판정 등급. LOW 정상, MEDIUM 경계, HIGH 질환의심', enum_type=EvaluationLevel, max_length=20)),
                ('evaluation_male_min', fields.FloatField(null=True, description='남성 판정 범위 최소 (이상)')),
                ('evaluation_male_max', fields.FloatField(null=True, description='남성 판정 범위 최대 (미만)')),
                ('evaluation_female_min', fields.FloatField(null=True, description='여성 판정 범위 최소 (이상)')),
                ('evaluation_female_max', fields.FloatField(null=True, description='여성 판정 범위 최대 (미만)')),
                ('evaluation_keywords', fields.JSONField(default=list, description='이 등급으로 판정하는 글자 목록. 없으면 빈 목록', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
            ],
            options={'table': 'small_checkup_evaluation_ranges', 'app': 'models', 'pk_attr': 'id', 'table_description': '유소견 판정 범위. 판정 등급마다 한 행이다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
