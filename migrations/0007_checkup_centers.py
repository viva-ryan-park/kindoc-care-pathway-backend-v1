from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0006_account_inactivity')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CenterGroup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('group_name', fields.CharField(description='병원대분류 이름', max_length=100)),
            ],
            options={'table': 'center_groups', 'app': 'models', 'pk_attr': 'id', 'table_description': '병원대분류 (기존 center_groups 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='HospitalCategory',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('legacy_code', fields.IntField(source_field='node_code', description='기존 분류 코드')),
                ('name', fields.CharField(description='병원규모 이름. 센터 등록·수정은 이 이름으로 찾는다', max_length=10)),
                ('description', fields.CharField(default='', description='설명', max_length=50)),
                ('code', fields.CharField(description='병원규모 코드', max_length=10)),
                ('sort', fields.IntField(default=0, description='선택지 순서. 0 이면 선택지에서 뺀다')),
            ],
            options={'table': 'hospital_categories', 'app': 'models', 'pk_attr': 'id', 'table_description': '병원규모 (기존 hospital_categories 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupCenter',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='병원코드 (H 뒤에 숫자)', max_length=50)),
                ('name_kor', fields.CharField(description='병원명', max_length=100)),
                ('group', fields.ForeignKeyField('models.CenterGroup', source_field='group_id', null=True, description='병원대분류. 없으면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_centers', on_delete=OnDelete.RESTRICT)),
                ('hospital_category', fields.ForeignKeyField('models.HospitalCategory', source_field='hospital_category_id', description='병원규모', db_constraint=True, to_field='id', related_name='checkup_centers', on_delete=OnDelete.RESTRICT)),
                ('tel', fields.CharField(description='연락처', max_length=20)),
                ('address_full', fields.CharField(description='주소 (도로명과 상세 주소)', max_length=300)),
                ('address_jibun', fields.CharField(null=True, description='지번 주소', max_length=300)),
                ('is_operation', fields.BooleanField(default=True, description='운영 여부')),
            ],
            options={'table': 'checkup_centers', 'app': 'models', 'pk_attr': 'id', 'table_description': "검진센터 (기존 checkup_centers 가운데 병원 등록 '기본정보'에 해당하는 칸)."},
            bases=['Model', 'BaseMixin'],
        ),
        ops.RemoveField(model_name='Account', name='center_id'),
    ]
