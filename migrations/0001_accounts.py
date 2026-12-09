from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.accounts import AccountStatus, AccountType
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    initial = True

    operations = [
        ops.CreateModel(
            name='Account',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(unique=True, description='로그인 아이디 (이메일, 소문자)', max_length=255)),
                ('name', fields.CharField(description='이름', max_length=50)),
                ('account_type', fields.CharEnumField(description='계정 유형', enum_type=AccountType, max_length=20)),
                ('center_id', fields.BigIntField(null=True, description='소속 센터 번호 (병원 담당자만)')),
                ('status', fields.CharEnumField(default=AccountStatus.ACTIVE, description='계정 상태', enum_type=AccountStatus, max_length=20)),
                ('password_hash', fields.CharField(description='비밀번호 bcrypt 해시', max_length=100)),
                ('password_change_required', fields.BooleanField(default=False, description='다음 로그인에서 비밀번호를 바꿔야 하는지 (초기화된 계정)')),
                ('password_changed_at', fields.DatetimeField(description='비밀번호를 마지막으로 정한 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'accounts', 'app': 'models', 'pk_attr': 'id', 'table_description': 'Pathway 로그인 계정. 사람 한 명에 하나 (보안 준수 기준 AC-01).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='PasswordHistory',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', db_constraint=True, to_field='id', related_name='password_histories', on_delete=OnDelete.RESTRICT)),
                ('password_hash', fields.CharField(description='비밀번호 bcrypt 해시', max_length=100)),
            ],
            options={'table': 'password_histories', 'app': 'models', 'pk_attr': 'id', 'table_description': '계정이 썼던 비밀번호 해시. 최근 비밀번호를 다시 쓰지 못하게 비교한다 (PW-03).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
