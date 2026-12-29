from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from app.enums.checkup_results import EvaluationCancelReason, EvaluationEventType, EvaluationItemSendStatus, EvaluationLevel, EvaluationReviewStatus
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields

class Migration(migrations.Migration):
    dependencies = [('models', '0020_fill_evaluation_group_display')]

    initial = False

    operations = [
        ops.CreateModel(
            name='CheckupResultEvaluationEvent',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_events', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', null=True, description='검사항목(소분류). 등록·분류처럼 수검자 단위 이벤트면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_events', on_delete=OnDelete.RESTRICT)),
                ('event_type', fields.CharEnumField(description='이벤트 종류', enum_type=EvaluationEventType, max_length=30)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='바꾼 사람. 시스템 처리면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_events', on_delete=OnDelete.SET_NULL)),
                ('request_id', fields.CharField(db_index=True, description='요청 번호. 한 요청에서 생긴 이벤트는 같다', max_length=36)),
                ('detail', fields.JSONField(default=dict, description='바뀌기 전·뒤 값 같은 상세 내용', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
            ],
            options={'table': 'checkup_result_evaluation_events', 'app': 'models', 'pk_attr': 'id', 'table_description': '유소견 변경 이벤트. 더하기만 하고 고치지 않는다. created_at 이 일어난 시각이다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupResultEvaluationState',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_states', on_delete=OnDelete.CASCADE)),
                ('small_checkup', fields.ForeignKeyField('models.SmallCheckup', source_field='small_checkup_id', description='판정한 검사항목(소분류)', db_constraint=True, to_field='id', related_name='checkup_result_evaluation_states', on_delete=OnDelete.RESTRICT)),
                ('review_status', fields.CharEnumField(default=EvaluationReviewStatus.PENDING, description='검토 상태', enum_type=EvaluationReviewStatus, max_length=20)),
                ('reviewed_at', fields.DatetimeField(null=True, description='검토한 시각', auto_now=False, auto_now_add=False)),
                ('reviewed_by', fields.ForeignKeyField('models.Account', source_field='reviewed_by_id', null=True, description='검토한 사람', db_constraint=True, to_field='id', related_name='reviewed_evaluation_states', on_delete=OnDelete.SET_NULL)),
                ('send_status', fields.CharEnumField(default=EvaluationItemSendStatus.NONE, description='지금 발송 상태', enum_type=EvaluationItemSendStatus, max_length=20)),
                ('send_date', fields.DateField(null=True, description='지금 예약이나 마지막 예약의 발송일 (KST). 미예약이면 비어 있다')),
                ('send_round', fields.IntField(default=0, description='발송에 성공한 횟수')),
                ('sent_level', fields.CharEnumField(null=True, description='마지막으로 보낼 때의 판정 등급', enum_type=EvaluationLevel, max_length=10)),
                ('cancel_reason', fields.CharEnumField(null=True, description='예약을 취소한 까닭', enum_type=EvaluationCancelReason, max_length=20)),
            ],
            options={'table': 'checkup_result_evaluation_states', 'app': 'models', 'unique_together': (('dispatch_id', 'small_checkup_id'),), 'pk_attr': 'id', 'table_description': '유소견 검사 하나의 지금 검토·발송 상태. 진행 상태와 검사항목마다 한 줄이다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.AddField(
            model_name='CheckupResultEvaluation',
            name='ai_level',
            field=fields.CharEnumField(null=True, description='AI 가 낸 판정 등급. 사람이 level 을 바꿔도 그대로 둔다', enum_type=EvaluationLevel, max_length=10),
        ),
    ]
