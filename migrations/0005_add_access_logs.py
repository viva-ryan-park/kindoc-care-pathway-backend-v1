from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from app.enums.access_logs import AccessAction
from app.enums.audit_logs import AuditActorType
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0004_checkup_results')]

    initial = False

    operations = [
        ops.CreateModel(
            name='AccessLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', description='본 계정', db_constraint=True, to_field='id', related_name='access_logs', on_delete=OnDelete.RESTRICT)),
                ('actor_type', fields.CharEnumField(description='본 계정의 유형', enum_type=AuditActorType, max_length=20)),
                ('center_id', fields.BigIntField(null=True, description='본 계정의 소속 센터 번호. 관리자는 비어 있다')),
                ('action', fields.CharEnumField(description='한 일', enum_type=AccessAction, max_length=20)),
                ('checkup_result_id', fields.BigIntField(null=True, description='본 검진 결과 번호. 검색이면 비어 있다')),
                ('detail', fields.JSONField(null=True, description='검색 조건. 상세 열람이면 비어 있다', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('ip_address', fields.CharField(null=True, description='요청한 IP', max_length=45)),
                ('user_agent', fields.CharField(null=True, description='요청한 브라우저 정보', max_length=255)),
                ('request_id', fields.CharField(null=True, description='요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다', max_length=128)),
            ],
            options={'table': 'access_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '열람 기록 한 건 (기획 T30, 보안 기준서 4절). 추가만 하고 고치거나 지우지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
