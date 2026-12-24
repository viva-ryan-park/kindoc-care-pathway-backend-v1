from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.examinee_reports import ExamineeAccessAction
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0003_sent_follow_up_reports')]

    initial = False

    operations = [
        ops.CreateModel(
            name='ExamineeAccessLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('checkup_result_id', fields.BigIntField(db_index=True, description='검진 결과 번호')),
                ('action', fields.CharEnumField(description='한 일', enum_type=ExamineeAccessAction, max_length=20)),
            ],
            options={'table': 'examinee_access_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '수검자 열람 기록 한 건. 추가만 하고 고치거나 지우지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
