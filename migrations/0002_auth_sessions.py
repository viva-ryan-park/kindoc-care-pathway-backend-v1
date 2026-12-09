from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.auth_sessions import SessionRevokeReason
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0001_accounts')]

    initial = False

    operations = [
        ops.CreateModel(
            name='AuthSession',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', db_constraint=True, to_field='id', related_name='auth_sessions', on_delete=OnDelete.RESTRICT)),
                ('refresh_token_hash', fields.CharField(unique=True, description='현재 리프레시 토큰의 SHA-256 해시', max_length=64)),
                ('previous_refresh_token_hash', fields.CharField(null=True, db_index=True, description='바로 전 리프레시 토큰의 SHA-256 해시. 다시 들어오면 탈취로 보고 세션을 끝낸다', max_length=64)),
                ('expires_at', fields.DatetimeField(description='세션이 끝나는 시각', auto_now=False, auto_now_add=False)),
                ('revoked_at', fields.DatetimeField(null=True, description='세션을 끝낸 시각', auto_now=False, auto_now_add=False)),
                ('revoked_reason', fields.CharEnumField(null=True, description='세션을 끝낸 이유', enum_type=SessionRevokeReason, max_length=30)),
                ('ip_address', fields.CharField(null=True, description='로그인한 IP', max_length=45)),
                ('user_agent', fields.CharField(null=True, description='로그인한 브라우저 정보', max_length=255)),
            ],
            options={'table': 'auth_sessions', 'app': 'models', 'pk_attr': 'id', 'table_description': '로그인 세션. 로그인 한 번에 하나 (보안 준수 기준 SS-01~04, SS-08).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='Account',
            name='last_login_at',
            field=fields.DatetimeField(null=True, description='마지막 로그인 시각', auto_now=False, auto_now_add=False),
        ),
    ]
