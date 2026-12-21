from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0015_require_unique_identity_key')]

    initial = False

    operations = [
        ops.AddField(
            model_name='Account',
            name='totp_last_used_step',
            field=fields.BigIntField(null=True, description='마지막으로 쓴 2차 인증 번호의 시간 구간. 같은 번호를 다시 쓰지 못하게 한다'),
        ),
        ops.AddField(
            model_name='Account',
            name='totp_registered_at',
            field=fields.DatetimeField(null=True, description='2차 인증을 등록한 시각', auto_now=False, auto_now_add=False),
        ),
        ops.AddField(
            model_name='Account',
            name='totp_secret_encrypted',
            field=fields.CharField(null=True, description='2차 인증 비밀값 (암호화). 등록하지 않았으면 비어 있다', max_length=255),
        ),
    ]
