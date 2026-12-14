from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.login_locks import LoginLockScope
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0003_audit_logs')]

    initial = False

    operations = [
        ops.CreateModel(
            name='LoginFailure',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(description='입력한 아이디 (소문자)', max_length=255)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='입력한 아이디의 계정. 없는 아이디면 비어 있다', db_constraint=True, to_field='id', related_name='login_failures', on_delete=OnDelete.SET_NULL)),
                ('ip_address', fields.CharField(description='요청한 IP. 알 수 없으면 unknown', max_length=45)),
                ('failed_at', fields.DatetimeField(db_index=True, description='실패한 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_failures', 'app': 'models', 'indexes': [Index(fields=['email', 'ip_address', 'failed_at']), Index(fields=['email', 'failed_at'])], 'pk_attr': 'id', 'table_description': '로그인 실패 한 번 (없는 아이디, 틀린 비밀번호). 잠금 판정에만 쓴다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='LoginLock',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(db_index=True, description='잠근 아이디 (소문자)', max_length=255)),
                ('scope', fields.CharEnumField(description='잠금 범위', enum_type=LoginLockScope, max_length=30)),
                ('ip_address', fields.CharField(null=True, description='잠근 IP', max_length=45)),
                ('locked_until', fields.DatetimeField(null=True, db_index=True, description='풀리는 시각. 비어 있으면 관리자가 풀 때까지', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_locks', 'app': 'models', 'pk_attr': 'id', 'table_description': '로그인 잠금 한 건. 잠긴 동안에는 맞는 비밀번호도 거절한다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
