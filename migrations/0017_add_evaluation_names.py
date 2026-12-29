from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0016_fill_follow_up_report_send_schedules')]

    initial = False

    operations = [
        ops.AddField(
            model_name='SmallCheckup',
            name='evaluation_name',
            field=fields.CharField(null=True, description='유소견 판정용 이름. 판정 항목이 아니면 비어 있다', max_length=50),
        ),
        ops.AddField(
            model_name='SmallCheckup',
            name='evaluation_sub_group',
            field=fields.CharField(null=True, description='유소견 판정 중분류. 판정 항목이 아니면 비어 있다', max_length=50),
        ),
    ]
