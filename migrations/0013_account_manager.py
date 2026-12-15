from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0012_center_access_scope')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='is_account_manager',
            field=fields.BooleanField(default=False, description='계정 관리 권한. 참이면 계정 만들기·고치기·중지·비밀번호 초기화·잠금 풀기를 할 수 있다'),
        ),
    ]
