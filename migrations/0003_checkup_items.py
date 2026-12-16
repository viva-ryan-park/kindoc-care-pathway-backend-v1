from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_items import SmallCheckupValueType
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0002_access_service')]

    initial = False

    operations = [
        ops.CreateModel(
            name='LargeCheckup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='대분류 코드 (CA 뒤에 숫자)', max_length=10)),
                ('name', fields.CharField(description='대분류 이름', max_length=30)),
            ],
            options={'table': 'large_checkups', 'app': 'models', 'pk_attr': 'id', 'table_description': '검사 대분류 (기존 large_checkups 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='MiddleCheckup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='중분류 코드 (EX 뒤에 숫자)', max_length=10)),
                ('name', fields.CharField(description='중분류 이름', max_length=30)),
                ('large_checkup', fields.ForeignKeyField('models.LargeCheckup', source_field='large_checkup_id', description='상위 대분류', db_constraint=True, to_field='id', related_name='middle_checkups', on_delete=OnDelete.RESTRICT)),
            ],
            options={'table': 'middle_checkups', 'app': 'models', 'pk_attr': 'id', 'table_description': '검사 중분류 (기존 middle_checkups 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='SmallCheckup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='검사 코드 (CH 뒤에 숫자)', max_length=10)),
                ('name', fields.CharField(description='검사 이름', max_length=50)),
                ('large_checkup', fields.ForeignKeyField('models.LargeCheckup', source_field='large_checkup_id', description='대분류', db_constraint=True, to_field='id', related_name='small_checkups', on_delete=OnDelete.RESTRICT)),
                ('middle_checkup', fields.ForeignKeyField('models.MiddleCheckup', source_field='middle_checkup_id', description='중분류', db_constraint=True, to_field='id', related_name='small_checkups', on_delete=OnDelete.RESTRICT)),
                ('detail', fields.TextField(description='검사 설명. 입력하지 않으면 빈 문자열', unique=False)),
                ('precaution', fields.TextField(description='주의사항. 입력하지 않으면 빈 문자열', unique=False)),
                ('method', fields.TextField(description='검사 방법. 입력하지 않으면 빈 문자열', unique=False)),
                ('unit', fields.CharField(default='', description='측정 단위 (예: mg/dL)', max_length=30)),
                ('is_normal_use', fields.BooleanField(default=True, description='추이 그래프에 정상 범위를 그림')),
                ('is_warning_use', fields.BooleanField(default=True, description='추이 그래프에 주의를 그림')),
                ('is_active', fields.BooleanField(default=True, description='사용 여부')),
                ('is_result_use', fields.BooleanField(default=True, description='결과 입력 대상. 거짓이면 검진결과 입력에서 뺀다')),
                ('is_evaluation_use', fields.BooleanField(default=False, description='유소견 판정에 쓰는 항목. 참이면 상위 분류 말고는 화면에서 바꿀 수 없다')),
                ('method_source', fields.CharField(default='', description='검사 방법 출처', max_length=200)),
                ('national_checkup_key', fields.CharField(default='', description='국가검진 항목과 잇는 키', max_length=50)),
                ('extra_info', fields.CharField(default='', description='추가 정보', max_length=200)),
                ('reference', fields.CharField(default='', description='참고 출처', max_length=200)),
                ('reference_url', fields.CharField(default='', description='참고 출처 링크', max_length=255)),
                ('gender', fields.SmallIntField(null=True, description='검사 대상 성별. 1 남, 2 여, 3 공통')),
                ('state', fields.SmallIntField(default=1, description='노출 여부. 0 미노출, 1 노출')),
                ('sub_title', fields.CharField(null=True, default='', description='부제목. 검사 목록의 설명', max_length=200)),
                ('wetak_url', fields.CharField(default='', description='위탁검사 안내 링크', max_length=255)),
                ('sample_url', fields.CharField(default='', description='결과지 샘플 링크', max_length=255)),
                ('banner_img_url', fields.CharField(null=True, default='', description='배너 이미지 링크', max_length=255)),
                ('text_img_url', fields.CharField(null=True, default='', description='배너 안 글자 이미지 링크', max_length=255)),
                ('evaluation_group', fields.CharField(null=True, description='유소견 묶음 이름', max_length=255)),
                ('value_type', fields.CharEnumField(default=SmallCheckupValueType.STRING, description='결과값 허용 형식. 결과 등록 때 값 형식 검사에 쓴다', enum_type=SmallCheckupValueType, max_length=10)),
            ],
            options={'table': 'small_checkups', 'app': 'models', 'pk_attr': 'id', 'table_description': '검사 소분류 = 검사 항목 (기존 small_checkups 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='SmallCheckupCriteria',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='소분류', db_constraint=True, to_field='id', related_name='criteria', on_delete=OnDelete.CASCADE)),
                ('male_min', fields.FloatField(null=True, description='남성 정상 범위 최소')),
                ('male_max', fields.FloatField(null=True, description='남성 정상 범위 최대')),
                ('female_min', fields.FloatField(null=True, description='여성 정상 범위 최소')),
                ('female_max', fields.FloatField(null=True, description='여성 정상 범위 최대')),
                ('graph_male_min', fields.FloatField(null=True, description='남성 그래프 범위 최소')),
                ('graph_male_max', fields.FloatField(null=True, description='남성 그래프 범위 최대')),
                ('graph_female_min', fields.FloatField(null=True, description='여성 그래프 범위 최소')),
                ('graph_female_max', fields.FloatField(null=True, description='여성 그래프 범위 최대')),
                ('basic_graph_type', fields.IntField(default=0, description='기본 그래프 종류')),
                ('detail_graph_type', fields.IntField(default=5, description='판정 방식. 1 가운데 정상, 2 이하 정상, 3 이상 정상, 5 그래프 안 씀(정성)')),
                ('is_positive', fields.BooleanField(null=True, description='정성 기준. 거짓이면 음성이 정상, 참이면 양성이 정상')),
                ('is_active', fields.BooleanField(default=True, description='지금 쓰는 기준')),
            ],
            options={'table': 'small_checkup_criterias', 'app': 'models', 'indexes': [Index(fields=['small_checkup_id', 'is_active'])], 'pk_attr': 'id', 'table_description': '검사 해석 기준 (기존 small_checkup_criterias 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
