from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from json import dumps, loads
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0011_add_checkup_result_memos')]

    initial = False

    operations = [
        ops.CreateModel(
            name='Notification',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('template_code', fields.CharField(default='', description='카카오 심사를 통과한 알림톡 템플릿 코드', max_length=50)),
                ('title', fields.TextField(default='', description='제목', unique=False)),
                ('body', fields.TextField(description='본문', unique=False)),
                ('msg_type', fields.CharField(default='', description='메시지 종류', max_length=50)),
                ('send_type', fields.CharField(default='', description='발송 채널 (KAKAO 등)', max_length=50)),
                ('data', fields.JSONField(description='추가 데이터', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('recipient_group', fields.CharField(default='ALL', description='받는 그룹', max_length=20)),
            ],
            options={'table': 'notifications', 'app': 'models', 'pk_attr': 'id', 'table_description': '알림 메시지 (기존 notifications 와 같은 칸, 2026-12-21 결정).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
