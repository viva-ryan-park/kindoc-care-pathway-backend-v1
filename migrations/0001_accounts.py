from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.accounts import AccountType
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
                ('user_key', fields.CharField(unique=True, description='계정 키 (UUID)', max_length=100)),
                ('email', fields.CharField(unique=True, description='로그인 아이디 (이메일)', max_length=255)),
                ('password_hash', fields.TextField(description='비밀번호 해시', unique=False)),
                ('refresh_token_hash', fields.TextField(default='', description='리프레시 토큰 해시', unique=False)),
                ('name', fields.CharField(description='이름', max_length=30)),
                ('phone_number', fields.CharField(default='', description='전화번호', max_length=100)),
                ('account_type', fields.CharEnumField(description='계정 유형', enum_type=AccountType, max_length=20)),
                ('center_id', fields.BigIntField(null=True, description='소속 센터 번호 (병원 담당자)')),
                ('is_active', fields.BooleanField(description='사용 여부. 거짓이면 로그인할 수 없다')),
                ('last_visit_at', fields.DatetimeField(null=True, description='마지막 접속 시각', auto_now=False, auto_now_add=False)),
                ('last_visit_ip_address', fields.CharField(null=True, description='마지막 접속 IP', max_length=45)),
                ('last_visit_user_agent', fields.TextField(null=True, description='마지막 접속 브라우저 정보', unique=False)),
            ],
            options={'table': 'accounts', 'app': 'models', 'pk_attr': 'id', 'table_description': 'Pathway 로그인 계정 (관리자, 병원 담당자).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
