"""계정 관리자의 비밀번호를 새로 넣고 로그인 잠금과 미사용 차단을 푼다.

계정 관리자가 모두 잠겨 화면에서 풀 사람이 없을 때 서버에서 쓴다. 계정 관리 권한이 있는 계정만 푼다.
사용 중지는 풀지 않는다.
비밀번호는 명령 인자로 받지 않는다. 셸 기록과 프로세스 목록에 남기 때문이다.

    make unlock-account email=admin@kindoc.care
"""

import argparse
import asyncio
import sys
from collections.abc import Callable
from getpass import getpass

from tortoise import Tortoise

from app.commands.account_service import build_account_service
from app.core.config import get_settings
from app.core.exceptions import ApiError
from app.db.config import build_tortoise_config
from app.lib.passwords import RULE_DESCRIPTION, is_valid_password

type PasswordReader = Callable[[str], str]


async def unlock_account(email: str, read_password: PasswordReader = getpass) -> int:
    """잠금을 풀고 종료 코드를 돌려준다 (0 성공, 1 실패). DB 연결은 열려 있어야 한다."""
    password = read_password("새 비밀번호: ")
    if read_password("새 비밀번호 확인: ") != password:
        print("비밀번호가 서로 다릅니다.", file=sys.stderr)
        return 1
    if not is_valid_password(password):
        print(RULE_DESCRIPTION, file=sys.stderr)
        return 1
    settings = get_settings()
    service = build_account_service(settings)
    try:
        account = await service.restore_account_manager(
            email, password, history_count=settings.password_history_count
        )
    except ApiError as error:
        print(error.message, file=sys.stderr)
        return 1
    print(f"잠금을 풀고 비밀번호를 바꿨습니다. 계정 번호: {account.id}")
    if not account.is_active:
        print("사용 중지된 계정입니다. 사용 여부는 바꾸지 않았습니다.", file=sys.stderr)
    return 0


async def _main(email: str) -> int:
    await Tortoise.init(config=build_tortoise_config(get_settings().database_url))
    try:
        return await unlock_account(email)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="계정 관리자의 로그인 잠금을 푼다.")
    parser.add_argument("--email", required=True, help="로그인 아이디 (이메일)")
    arguments = parser.parse_args()
    sys.exit(asyncio.run(_main(arguments.email)))
