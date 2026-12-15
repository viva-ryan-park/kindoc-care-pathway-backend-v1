"""서버 명령이 쓰는 계정 서비스. 요청이 없으니 FastAPI 의존성 대신 여기서 조립한다."""

from app.accounts.repository import AccountRepository
from app.accounts.service import AccountService
from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.service import AuditLogService
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.service import CheckupCenterService
from app.core.config import Settings
from app.login_locks.repository import LoginLockRepository
from app.login_locks.service import LoginLockService


def build_account_service(settings: Settings) -> AccountService:
    """accounts/dependencies.py 의 get_account_service 와 같은 조립이다."""
    audit_service = AuditLogService(AuditLogRepository())
    return AccountService(
        AccountRepository(),
        audit_service,
        CheckupCenterService(CheckupCenterRepository(), audit_service),
        LoginLockService(LoginLockRepository(), settings),
        settings,
    )
