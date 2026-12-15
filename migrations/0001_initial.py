from tortoise import migrations
from tortoise.migrations import operations as ops
import functools
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditAction, AuditActorType, AuditTargetType
from app.enums.checkup_centers import CenterAccessScope
from app.enums.login_locks import LoginLockScope
from json import dumps, loads
from tortoise.fields.base import OnDelete
from tortoise import fields
from tortoise.indexes import Index

class Migration(migrations.Migration):
    initial = True

    operations = [
        ops.CreateModel(
            name='CenterGroup',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('group_name', fields.CharField(unique=True, description='병원대분류 이름', max_length=100)),
            ],
            options={'table': 'center_groups', 'app': 'models', 'pk_attr': 'id', 'table_description': '병원대분류 (기존 center_groups 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='HospitalCategory',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('legacy_code', fields.IntField(source_field='node_code', description='기존 분류 코드')),
                ('name', fields.CharField(description='병원규모 이름. 센터 등록·수정은 이 이름으로 찾는다', max_length=10)),
                ('description', fields.CharField(default='', description='설명', max_length=50)),
                ('code', fields.CharField(description='병원규모 코드', max_length=10)),
                ('sort', fields.IntField(default=0, description='선택지 순서. 0 이면 선택지에서 뺀다')),
            ],
            options={'table': 'hospital_categories', 'app': 'models', 'pk_attr': 'id', 'table_description': '병원규모 (기존 hospital_categories 와 같은 칸).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='CheckupCenter',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('code', fields.CharField(unique=True, description='병원코드 (H 뒤에 숫자)', max_length=50)),
                ('name_kor', fields.CharField(description='병원명', max_length=100)),
                ('group', fields.ForeignKeyField('models.CenterGroup', source_field='group_id', null=True, description='병원대분류. 없으면 비어 있다', db_constraint=True, to_field='id', related_name='checkup_centers', on_delete=OnDelete.RESTRICT)),
                ('hospital_category', fields.ForeignKeyField('models.HospitalCategory', source_field='hospital_category_id', description='병원규모', db_constraint=True, to_field='id', related_name='checkup_centers', on_delete=OnDelete.RESTRICT)),
                ('tel', fields.CharField(description='연락처', max_length=20)),
                ('address_full', fields.CharField(description='주소 (도로명과 상세 주소)', max_length=300)),
                ('is_operation', fields.BooleanField(default=True, description='운영 여부')),
                ('access_scope', fields.CharEnumField(default=CenterAccessScope.CENTER, description='병원 담당자 데이터 접근 범위. CENTER 면 소속 센터만, CENTER_GROUP 이면 같은 병원대분류 센터', enum_type=CenterAccessScope, max_length=20)),
            ],
            options={'table': 'checkup_centers', 'app': 'models', 'pk_attr': 'id', 'table_description': "검진센터 (기존 checkup_centers 가운데 병원 등록 '기본정보'에 해당하는 칸)."},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='Account',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('user_key', fields.CharField(unique=True, description='계정 키 (UUID)', max_length=100)),
                ('email', fields.CharField(unique=True, description='로그인 아이디 (이메일)', max_length=255)),
                ('password_hash', fields.TextField(description='비밀번호 해시', unique=False)),
                ('refresh_token_hash', fields.TextField(default='', description='리프레시 토큰 해시', unique=False)),
                ('refresh_token_expires_at', fields.DatetimeField(null=True, description='리프레시 토큰이 끝나는 시각', auto_now=False, auto_now_add=False)),
                ('name', fields.CharField(description='이름', max_length=30)),
                ('phone_number', fields.CharField(default='', description='전화번호', max_length=100)),
                ('account_role', fields.CharEnumField(description='계정 롤', enum_type=AccountRole, max_length=20)),
                ('center', fields.ForeignKeyField('models.CheckupCenter', source_field='center_id', null=True, description='소속 센터 (병원 담당자)', db_constraint=True, to_field='id', related_name='accounts', on_delete=OnDelete.RESTRICT)),
                ('is_active', fields.BooleanField(description='사용 여부. 거짓이면 로그인할 수 없다')),
                ('is_account_manager', fields.BooleanField(default=False, description='계정 관리 권한. 참이면 계정 만들기·고치기·중지·비밀번호 초기화·잠금 풀기를 할 수 있다')),
                ('is_password_change_required', fields.BooleanField(description='비밀번호 변경 필요 여부. 참이면 바꾸기 전까지 다른 기능을 쓸 수 없다')),
                ('last_visit_at', fields.DatetimeField(null=True, description='마지막 접속 시각', auto_now=False, auto_now_add=False)),
                ('last_visit_ip_address', fields.CharField(null=True, description='마지막 접속 IP', max_length=45)),
                ('last_visit_user_agent', fields.TextField(null=True, description='마지막 접속 브라우저 정보', unique=False)),
                ('inactivity_released_at', fields.DatetimeField(null=True, description='관리자가 미사용 차단을 푼 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'accounts', 'app': 'models', 'pk_attr': 'id', 'table_description': 'Pathway 로그인 계정 (관리자, 병원 담당자).'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='AuditLog',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('actor_account', fields.ForeignKeyField('models.Account', source_field='actor_account_id', null=True, description='한 사람의 계정. 로그인 전 사건이나 서버 명령이면 비어 있다', db_constraint=True, to_field='id', related_name='audit_logs', on_delete=OnDelete.RESTRICT)),
                ('actor_name', fields.CharField(null=True, description='한 사람의 당시 이름', max_length=30)),
                ('actor_type', fields.CharEnumField(description='한 사람의 유형', enum_type=AuditActorType, max_length=20)),
                ('center_id', fields.BigIntField(null=True, description='한 사람의 소속 센터 번호')),
                ('action', fields.CharEnumField(description='한 일', enum_type=AuditAction, max_length=50)),
                ('target_type', fields.CharEnumField(description='대상 종류', enum_type=AuditTargetType, max_length=30)),
                ('target_id', fields.CharField(null=True, description='대상 번호', max_length=64)),
                ('before_value', fields.JSONField(null=True, description='바뀌기 전 값', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('after_value', fields.JSONField(null=True, description='바뀐 뒤 값', encoder=functools.partial(dumps, separators=(',', ':')), decoder=loads)),
                ('reason', fields.CharField(null=True, description='사유. 사람이 쓴 사유나 시스템 이유 코드', max_length=255)),
                ('login_email', fields.CharField(null=True, description='로그인 사건에서 입력한 아이디', max_length=255)),
                ('ip_address', fields.CharField(null=True, description='요청한 IP', max_length=45)),
                ('user_agent', fields.CharField(null=True, description='요청한 브라우저 정보', max_length=255)),
                ('request_id', fields.CharField(null=True, description='요청 ID. 애플리케이션 로그와 이어 볼 때 쓴다', max_length=128)),
            ],
            options={'table': 'audit_logs', 'app': 'models', 'pk_attr': 'id', 'table_description': '감사 기록 한 건 (SFR-022). 추가만 하고 고치거나 지우지 않는다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='LoginFailure',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(description='입력한 아이디 (소문자)', max_length=255)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', null=True, description='입력한 아이디의 계정. 없는 아이디면 비어 있다', db_constraint=True, to_field='id', related_name='login_failures', on_delete=OnDelete.SET_NULL)),
                ('ip_address', fields.CharField(description='요청한 IP. 알 수 없으면 unknown', max_length=45)),
                ('failed_at', fields.DatetimeField(db_index=True, description='실패한 시각', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_failures', 'app': 'models', 'indexes': [Index(fields=['email', 'ip_address', 'failed_at']), Index(fields=['email', 'failed_at'])], 'pk_attr': 'id', 'table_description': '로그인 실패 한 번 (없는 아이디, 틀린 비밀번호). 잠금 판정에만 쓴다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='LoginLock',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('email', fields.CharField(db_index=True, description='잠근 아이디 (소문자)', max_length=255)),
                ('scope', fields.CharEnumField(description='잠금 범위', enum_type=LoginLockScope, max_length=30)),
                ('ip_address', fields.CharField(null=True, description='잠근 IP', max_length=45)),
                ('locked_until', fields.DatetimeField(null=True, db_index=True, description='풀리는 시각. 비어 있으면 관리자가 풀 때까지', auto_now=False, auto_now_add=False)),
            ],
            options={'table': 'login_locks', 'app': 'models', 'pk_attr': 'id', 'table_description': '로그인 잠금 한 건. 잠긴 동안에는 맞는 비밀번호도 거절한다.'},
            bases=['Model', 'BaseMixin'],
        ),
        ops.CreateModel(
            name='PasswordHistory',
            fields=[
                ('id', fields.BigIntField(generated=True, primary_key=True, unique=True, db_index=True)),
                ('created_at', fields.DatetimeField(auto_now=False, auto_now_add=True)),
                ('updated_at', fields.DatetimeField(auto_now=True, auto_now_add=False)),
                ('account', fields.ForeignKeyField('models.Account', source_field='account_id', description='계정', db_constraint=True, to_field='id', related_name='password_histories', on_delete=OnDelete.RESTRICT)),
                ('password_hash', fields.TextField(description='이전 비밀번호 해시', unique=False)),
            ],
            options={'table': 'password_histories', 'app': 'models', 'pk_attr': 'id', 'table_description': '계정의 이전 비밀번호 해시 (보안 점검표 PW-03).'},
            bases=['Model', 'BaseMixin'],
        ),
    ]
