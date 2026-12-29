from tortoise import migrations
from tortoise.migrations import operations as ops
from app.enums.evaluation_ai_retries import EvaluationAiRetryOutcome, EvaluationAiRetryStatus, EvaluationAiRetryStopReason
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    dependencies = [('models', '0025_evaluation_guides_followups_and_notes')]

    initial = False

    operations = [
        ops.CreateModel(
            name='EvaluationAiRetry',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('dispatch', fields.ForeignKeyField('models.CheckupResultDispatch', source_field='dispatch_id', description='진행 상태 한 줄', db_constraint=True, to_field='id', related_name='evaluation_ai_retries', on_delete=OnDelete.CASCADE)),
                ('transaction_id', fields.CharField(unique=True, description='AI 요청 번호', max_length=64)),
                ('status', fields.CharEnumField(description='단계', enum_type=EvaluationAiRetryStatus, max_length=16)),
                ('attempt_count', fields.SmallIntField(description='보낸 횟수. 최초 요청이 1. AI 서버가 받지 않은 것도 센다')),
                ('unresolved_count', fields.SmallIntField(default=0, description='판정하지 못한 검사가 남은 응답 수. 검사가 여러 개여도 응답마다 1')),
                ('deadline_at', fields.DatetimeField(description='최초 요청에서 48시간 뒤. 바꾸지 않는다', auto_now=False, auto_now_add=False)),
                ('next_action_at', fields.DatetimeField(null=True, description='READY 는 다음 요청 시각, WAITING 은 종료를 점검할 시각. 끝나면 비운다', auto_now=False, auto_now_add=False)),
                ('last_outcome', fields.CharEnumField(null=True, description='마지막 응답의 결과', enum_type=EvaluationAiRetryOutcome, max_length=24)),
                ('stop_reason', fields.CharEnumField(null=True, description='끝낸 까닭', enum_type=EvaluationAiRetryStopReason, max_length=24)),
            ],
            options={'table': 'evaluation_ai_retries', 'app': 'models', 'indexes': [Index(fields=['status', 'next_action_at'])], 'pk_attr': 'id', 'table_description': '유소견 AI 요청 하나의 자동 재시도 진행. 줄이 없는 요청은 다시 보내지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
