from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0018_fill_evaluation_names')]

    initial = False

    operations = [
        ops.AddField(
            model_name='SmallCheckup',
            name='evaluation_group_display_name',
            field=fields.CharField(null=True, description='유소견 묶음의 화면 이름. 판정 항목이 아니면 비어 있다', max_length=30),
        ),
        ops.AddField(
            model_name='SmallCheckup',
            name='evaluation_group_sort_order',
            field=fields.IntField(null=True, description='유소견 묶음이 화면에 보이는 순서. 판정 항목이 아니면 비어 있다'),
        ),
    ]
