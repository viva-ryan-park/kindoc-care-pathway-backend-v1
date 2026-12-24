from tortoise import fields
from tortoise.models import Model

from app.db.base import BaseMixin
from app.enums.examinee_reports import ExamineeAccessAction


class ExamineeAccessLog(Model, BaseMixin):
    """수검자 열람 기록 한 건. 추가만 하고 고치거나 지우지 않는다.

    created_at 이 그 일이 있었던 시각이다. 수검자는 계정이 없어 access_logs 와 나눈다.
    IP, 브라우저 정보, 본인인증으로 받은 이름·연락처와 어떤 값이 달랐는지는 남기지 않는다.
    """

    # 외래키를 걸지 않는다. 검진 결과가 지워져도 기록은 남는다 (access_logs 와 같다).
    checkup_result_id = fields.BigIntField(db_index=True, description="검진 결과 번호")
    action = fields.CharEnumField(ExamineeAccessAction, max_length=20, description="한 일")

    class Meta:
        table = "examinee_access_logs"
