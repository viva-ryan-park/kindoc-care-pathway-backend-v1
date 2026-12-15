from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.checkup_centers import CenterAccessScope
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0011_center_group_name_unique')]

    initial = False

    operations = [
        ops.AddField(
            model_name='CheckupCenter',
            name='access_scope',
            field=fields.CharEnumField(default=CenterAccessScope.CENTER, description='병원 담당자 데이터 접근 범위. CENTER 면 소속 센터만, CENTER_GROUP 이면 같은 병원대분류 센터', enum_type=CenterAccessScope, max_length=20),
        ),
    ]
