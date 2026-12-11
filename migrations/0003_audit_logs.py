from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0002_account_refresh_token_expires_at')]

    initial = False

    operations = [
        ops.CreateModel(
            name='AuditLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('actor_account', fields.ForeignKeyField('models.Account', source_field='actor_account_id', null=True, description='한 사람의 계정. 로그인 전 사건이나 서버 명령이면 비어 있다', db_constraint=True, to_field='id', related_name='audit_logs', on_delete=OnDelete.RESTRICT)),
                ('actor_name', fields.CharField(null=True, description='한 사람의 당시 이름', max_length=30)),
                ('actor_type', fields.CharEnumField(description='한 사람의 유형', enum_type=AuditActorType, max_length=20)),
                ('center_id', fields.BigIntField(null=True, description='한 사람의 소속 센터 번호')),
                ('action', fields.CharEnumField(description='한 일', enum_type=AuditAction, max_length=50)),
                ('target_type', fields.CharEnumField(description='대상 종류', enum_type=AuditTargetType, max_length=30)),
                ('target_id', fields.CharField(null=True, description='대상 번호', max_length=64)),
                ('before_value', fields.JSONField(null=True, description='바뀌기 전 값', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('after_value', fields.JSONField(null=True, description='바뀐 뒤 값', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('reason', fields.CharField(null=True, description='사유. 사람이 쓴 사유나 시스템 이유 코드', max_length=255)),
                ('login_email', fields.CharField(null=True, description='로그인 사건에서 입력한 아이디', max_length=255)),
                ('ip_address', fields.CharField(null=True, description='요청한 IP', max_length=45)),
                ('user_agent', fields.CharField(null=True, description='요청한 브라우저 정보', max_length=255)),
                ('request_id', fields.CharField(null=True, description='요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다', max_length=128)),
            ],
            options={'table': 'audit_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '감사 기록 한 건 (SFR-022). 추가만 하고 고치거나 지우지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
