from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.health_ages import HealthAgeOrgan
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0001_initial')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultHealthAge',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('checkup_result', fields.ForeignKeyField('models.CheckupResult', source_field='checkup_result_id', description='검진 결과', db_constraint=True, to_field='id', related_name='health_ages', on_delete=OnDelete.CASCADE)),
                ('organ', fields.CharEnumField(description='부위', enum_type=HealthAgeOrgan, max_length=20)),
                ('health_age', fields.FloatField(description='건강나이 (세)')),
                ('peer_rank', fields.IntField(null=True, description='또래 순위. 상위 몇 %인지 1~100. 순위표가 없으면 null')),
                ('best_age_difference', fields.IntField(null=True, description='또래 1위의 건강나이에서 실제 나이를 뺀 값 (세). 순위표가 없으면 null')),
            ],
            options={'table': 'checkup_result_health_ages', 'app': 'models', 'unique_together': (('checkup_result', 'organ'),), 'pk_attr': 'id', 'table_description': '검진 결과의 부위별 건강나이. AI 서버가 지금 저장된 검사값으로 계산한 값이다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
