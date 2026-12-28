from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0010_drop_changed_after_confirm')]

    initial = False

    operations = [
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='claimed_at',
            field=fields.DatetimeField(null=True, description='메시지허브에 넣으려고 집은 시각. 있으면 예약을 바꾸거나 취소할 수 없다', auto_now=False, auto_now_add=False),
        ),
        ops.AddField(
            model_name='CheckupResultEvaluationSendSchedule',
            name='msghub_registered_at',
            field=fields.DatetimeField(null=True, description='메시지허브에 넣은 시각. 집었는데 비어 있으면 들어갔는지 모른다', auto_now=False, auto_now_add=False),
        ),
    ]
