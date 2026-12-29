"""모든 Tortoise 모델을 여기서 모은다.

Tortoise 는 이 패키지(app.db.models) 하나만 등록한다 (db/config.py).
모델 파일을 새로 만들면 아래에 import 를 추가해야 Tortoise 와 마이그레이션이 그 모델을 찾는다.
"""

from app.db.models.access_logs import AccessLog, AccessReasonRecord
from app.db.models.accounts import Account, PasswordHistory
from app.db.models.audit_logs import AuditLog
from app.db.models.checkup_centers import CenterGroup, CheckupCenter, HospitalCategory
from app.db.models.checkup_items import (
    BodyPart,
    LargeCheckup,
    MiddleCheckup,
    SmallCheckup,
    SmallCheckupCriteria,
    SmallCheckupEvaluationRange,
)
from app.db.models.checkup_results import (
    CheckupResult,
    CheckupResultDetail,
    CheckupResultDispatch,
    CheckupResultDispatchStateLog,
    CheckupResultEvaluation,
    CheckupResultEvaluationDoctorNote,
    CheckupResultEvaluationEvent,
    CheckupResultEvaluationFollowup,
    CheckupResultEvaluationGuide,
    CheckupResultEvaluationSendSchedule,
    CheckupResultEvaluationState,
    CheckupResultMemo,
    CheckupResultSummary,
    FollowUpReportSendSchedule,
)
from app.db.models.evaluation_ai_retries import EvaluationAiRetry
from app.db.models.evaluation_standards import (
    EvaluationCenterDefaultText,
    EvaluationCycle,
    EvaluationDefaultText,
    EvaluationDefaultTextVersion,
)
from app.db.models.examinee_reports import ExamineeAccessLog
from app.db.models.health_ages import CheckupResultHealthAge
from app.db.models.login_locks import LoginFailure, LoginLock
from app.db.models.notifications import Notification

__all__ = [
    "AccessLog",
    "AccessReasonRecord",
    "Account",
    "AuditLog",
    "BodyPart",
    "CenterGroup",
    "CheckupCenter",
    "CheckupResult",
    "CheckupResultDetail",
    "CheckupResultDispatch",
    "CheckupResultDispatchStateLog",
    "CheckupResultEvaluation",
    "CheckupResultEvaluationDoctorNote",
    "CheckupResultEvaluationEvent",
    "CheckupResultEvaluationFollowup",
    "CheckupResultEvaluationGuide",
    "CheckupResultEvaluationSendSchedule",
    "CheckupResultEvaluationState",
    "CheckupResultHealthAge",
    "CheckupResultMemo",
    "CheckupResultSummary",
    "EvaluationAiRetry",
    "EvaluationCenterDefaultText",
    "EvaluationCycle",
    "EvaluationDefaultText",
    "EvaluationDefaultTextVersion",
    "ExamineeAccessLog",
    "FollowUpReportSendSchedule",
    "HospitalCategory",
    "LargeCheckup",
    "LoginFailure",
    "LoginLock",
    "MiddleCheckup",
    "Notification",
    "PasswordHistory",
    "SmallCheckup",
    "SmallCheckupCriteria",
    "SmallCheckupEvaluationRange",
]
