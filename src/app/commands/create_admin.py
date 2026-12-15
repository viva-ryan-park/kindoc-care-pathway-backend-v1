"""첫 관리자 계정을 만든다.

공개 가입 경로가 없으므로 첫 관리자는 서버에서 이 명령으로만 만든다. 그 뒤의 계정은 관리자가 만든다.
이 명령으로 만든 관리자는 언제나 계정 관리 권한을 가진다.
비밀번호는 명령 인자로 받지 않는다. 셸 기록과 프로세스 목록에 남기 때문이다.

    make create-admin email=admin@kindoc.care name=홍길동
"""

import argparse
import asyncio
import sys
from collections.abc import Callable
from getpass import getpass

from pydantic import ValidationError
from tortoise import Tortoise

from app.accounts.repository import AccountRepository
from app.accounts.schemas import AccountCreateRequest
from app.accounts.service import AccountService
from app.audit_logs.repository import AuditLogRepository
from app.audit_logs.schemas import SYSTEM_ACTOR
from app.audit_logs.service import AuditLogService
from app.checkup_centers.repository import CheckupCenterRepository
from app.checkup_centers.service import CheckupCenterService
from app.core.config import get_settings
from app.core.exceptions import ApiError
from app.db.config import build_tortoise_config
from app.enums.accounts import AccountRole
from app.enums.audit_logs import AuditReason
from app.lib.passwords import RULE_DESCRIPTION
from app.login_locks.repository import LoginLockRepository
from app.login_locks.service import LoginLockService

type PasswordReader = Callable[[str], str]


async def create_admin(email: str, name: str, read_password: PasswordReader = getpass) -> int:
    """관리자 계정을 만들고 종료 코드를 돌려준다 (0 성공, 1 실패). DB 연결은 열려 있어야 한다."""
    password = read_password("비밀번호: ")
    if read_password("비밀번호 확인: ") != password:
        print("비밀번호가 서로 다릅니다.", file=sys.stderr)
        return 1
    try:
        # 요청 스키마는 HTTP 로는 camelCase 만 받는다. 코드 안에서는 snake_case 이름으로 만든다.
        request = AccountCreateRequest.model_validate(
            {
                "email": email,
                "name": name,
                "account_role": AccountRole.ADMIN,
                "password": password,
                # 첫 관리자가 다른 계정을 만들 수 있어야 하므로 언제나 계정 관리 권한을 준다.
                "is_account_manager": True,
            },
            by_name=True,
        )
        settings = get_settings()
        audit_service = AuditLogService(AuditLogRepository())
        service = AccountService(
            AccountRepository(),
            audit_service,
            CheckupCenterService(CheckupCenterRepository(), audit_service),
            LoginLockService(LoginLockRepository(), settings),
            settings,
        )
        account = await service.create_account(
            request,
            SYSTEM_ACTOR,
            reason=AuditReason.SERVER_COMMAND,
            # 서버에서 직접 정한 비밀번호라 처음 로그인할 때 바꾸게 하지 않는다.
            is_password_change_required=False,
        )
    except ValidationError as error:
        print(_validation_message(error), file=sys.stderr)
        return 1
    except ApiError as error:
        print(error.message, file=sys.stderr)
        return 1
    print(f"관리자 계정을 만들었습니다. 계정 번호: {account.id}")
    return 0


def _validation_message(error: ValidationError) -> str:
    """비밀번호 규칙을 어겼으면 규칙을, 아니면 아이디·이름 형식 안내를 돌려준다."""
    if any(item["loc"] == ("password",) for item in error.errors()):
        return RULE_DESCRIPTION
    return "아이디(이메일) 또는 이름의 형식이 맞지 않습니다."


async def _main(email: str, name: str) -> int:
    await Tortoise.init(config=build_tortoise_config(get_settings().database_url))
    try:
        return await create_admin(email, name)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="첫 관리자 계정을 만든다.")
    parser.add_argument("--email", required=True, help="로그인 아이디 (이메일)")
    parser.add_argument("--name", required=True, help="이름")
    arguments = parser.parse_args()
    sys.exit(asyncio.run(_main(arguments.email, arguments.name)))
