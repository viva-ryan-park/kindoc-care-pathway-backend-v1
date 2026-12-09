from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.auth_sessions import LoginLockScope
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0002_auth_sessions')]

    initial = False

    operations = [
        ops.CreateModel(
            name='LoginFailure',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(description='입력한 아이디 (소문자로 바꾼 이메일)', max_length=255)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='아이디에 해당하는 계정. 없는 아이디면 비어 있다', db_constraint=True, to_field='id', related_name='login_failures', on_delete=OnDelete.RESTRICT)),
                ('ip_address', fields.CharField(null=True, description='로그인을 시도한 IP', max_length=45)),
                ('failed_at', fields.DatetimeField(description='실패한 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_failures', 'app': 'models', 'indexes': [Index(fields=['email', 'failed_at'])], 'pk_attr': 'id', 'table_description': '로그인 실패 한 번 (보안 준수 기준 LG-02). 잠글지 셀 때 쓴다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='LoginLock',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(description='잠근 아이디 (소문자로 바꾼 이메일)', max_length=255)),
                ('scope', fields.CharEnumField(description='잠금 범위', enum_type=LoginLockScope, max_length=20)),
                ('ip_address', fields.CharField(null=True, description='잠근 IP. 범위가 EMAIL 이면 비어 있다', max_length=45)),
                ('locked_until', fields.DatetimeField(description='잠금이 풀리는 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_locks', 'app': 'models', 'indexes': [Index(fields=['email', 'locked_until'])], 'pk_attr': 'id', 'table_description': '로그인 잠금 한 번 (보안 준수 기준 LG-02). 풀리는 시각까지 맞는 비밀번호도 거절한다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
