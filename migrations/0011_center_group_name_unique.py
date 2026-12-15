from tortoise import migrations
from tortoise.migrations import operations as ops
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0010_drop_center_address_jibun')]

    initial = False

    operations = [
        ops.AlterField(
            model_name='CenterGroup',
            name='group_name',
            field=fields.CharField(unique=True, description='병원대분류 이름', max_length=100),
        ),
    ]
