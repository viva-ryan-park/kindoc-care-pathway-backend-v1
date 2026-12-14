from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0004_login_locks')]

    initial = False

    operations = [
        ops.CreateModel(
            name='PasswordHistory',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', description='계정', db_constraint=True, to_field='id', related_name='password_histories', on_delete=OnDelete.RESTRICT)),
                ('password_hash', fields.TextField(description='이전 비밀번호 해시', unique=False)),
            ],
            options={'table': 'password_histories', 'app': 'models', 'pk_attr': 'id', 'table_description': '계정의 이전 비밀번호 해시 (보안 점검표 PW-03).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='Account',
            name='is_password_change_required',
            field=fields.BooleanField(description='비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다'),
        ),
    ]
