"""단위 테스트 공통 설정. DB 없이 돈다."""

import pytest
from tortoise import Tortoise


@pytest.fixture(scope="session", autouse=True)
def _init_models() -> None:
    """DB 에 연결하지 않고 모델 관계만 초기화한다.

    외래키의 `<이름>_id` 칸(예: `Account.center_id`)은 Tortoise 가 초기화될 때 생긴다.
    초기화하지 않으면 DB 없이 만든 모델 객체에 그 칸이 없다.
    전체 테스트에서는 통합 테스트가 먼저 초기화해 가려지므로,
    단위 테스트만 돌려도 같게 동작하도록 여기서 초기화한다.
    """
    Tortoise.init_models(["app.db.models"], "models")
