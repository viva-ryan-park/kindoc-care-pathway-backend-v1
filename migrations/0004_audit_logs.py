from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.audit_logs import AuditEvent, AuditReason
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0003_login_locks')]

    initial = False

    operations = [
        ops.CreateModel(
            name='AuditLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('event', fields.CharEnumField(description='사건', enum_type=AuditEvent, max_length=40)),
                ('reason', fields.CharEnumField(null=True, description='사건의 이유', enum_type=AuditReason, max_length=30)),
                ('actor_account', fields.ForeignKeyField('models.Account', source_field='actor_account_id', null=True, description='한 사람의 계정. 로그인 전 사건이나 서버 명령이면 비어 있다', db_constraint=True, to_field='id', related_name='audit_logs_as_actor', on_delete=OnDelete.RESTRICT)),
                ('target_account', fields.ForeignKeyField('models.Account', source_field='target_account_id', null=True, description='사건의 대상 계정. 없는 아이디로 로그인했으면 비어 있다', db_constraint=True, to_field='id', related_name='audit_logs_as_target', on_delete=OnDelete.RESTRICT)),
                ('login_email', fields.CharField(null=True, description='로그인 사건에서 입력한 아이디 (소문자로 바꾼 이메일)', max_length=255)),
                ('ip_address', fields.CharField(null=True, description='요청한 IP', max_length=45)),
                ('user_agent', fields.CharField(null=True, description='요청한 브라우저 정보', max_length=255)),
                ('request_id', fields.CharField(null=True, description='요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다', max_length=64)),
                ('occurred_at', fields.DatetimeField(description='사건 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'audit_logs', 'app': 'models', 'indexes': [Index(fields=['login_email', 'occurred_at'])], 'pk_attr': 'id', 'table_description': '감사 기록 한 건 (보안 준수 기준 AU-01~03). 추가만 하고 고치거나 지우지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
