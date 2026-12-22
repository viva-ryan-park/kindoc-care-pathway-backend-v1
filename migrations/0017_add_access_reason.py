from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.access_logs import AccessReason
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0016_add_account_totp')]

    initial = False

    operations = [
        ops.CreateModel(
            name='AccessReasonRecord',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', description='사유를 등록한 관리자 계정', db_constraint=True, to_field='id', related_name='access_reasons', on_delete=OnDelete.RESTRICT)),
                ('checkup_result_id', fields.BigIntField(description='열 검진 결과 번호')),
                ('logged_in_at', fields.DatetimeField(description='등록할 때 계정의 로그인 시각. 계정의 로그인 시각과 같을 때만 통한다', auto_now=False, auto_now_add=False)),
                ('reason_code', fields.CharEnumField(description='열람 사유', enum_type=AccessReason, max_length=20)),
                ('reason_detail', fields.CharField(null=True, description='상세 사유. 사유가 기타면 반드시 있다', max_length=255)),
            ],
            options={'table': 'access_reasons', 'app': 'models', 'indexes': [Index(fields=['account_id', 'checkup_result_id', 'logged_in_at'])], 'pk_attr': 'id', 'table_description': '관리자가 등록한 열람 사유. 그 검진 결과를 그 로그인 동안 열 수 있다 (보안 기준서 4절).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='AccessLog',
            name='reason_code',
            field=fields.CharEnumField(null=True, description='관리자의 열람 사유. 관리자의 상세 열람(VIEW)이면 반드시 있다', enum_type=AccessReason, max_length=20),
        ),
        ops.AddField(
            model_name='AccessLog',
            name='reason_detail',
            field=fields.CharField(null=True, description='관리자가 적은 상세 사유. 사유가 기타면 반드시 있다', max_length=255),
        ),
        ops.AddField(
            model_name='Account',
            name='logged_in_at',
            field=fields.DatetimeField(null=True, description='이번 로그인을 한 시각. 로그인한 적 없으면 비어 있다', auto_now=False, auto_now_add=False),
        ),
    ]
