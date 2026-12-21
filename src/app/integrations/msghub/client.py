"""메시지허브(LG U+) 클라이언트. msg_hub DB 의 UMS_MSG 에 줄을 넣고 지운다.

기존 adoc-backend 처럼 DB 에 직접 쓴다 (ums_msg/service.py). 에이전트가 ready 줄을 REQ_DATE 에
가져가 보낸다. 접속 정보가 없으면(로컬·테스트) 쓰지 않고 건너뛴다 (2026-12-21 결정).
"""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from loguru import logger
from tortoise.exceptions import BaseORMException

from app.integrations.msghub.exceptions import MsgHubRequestError
from app.integrations.msghub.models import UmsMsg

# 에이전트가 가져가기 전의 줄 (기존과 같음). 가져가면 request 등으로 바뀐다.
PENDING_STATUS = "ready"
# 기존과 같은 일반 발송
_TRAFFIC_TYPE = "normal"


@dataclass(frozen=True)
class MsgHubMessage:
    """넣을 줄 하나. kv 는 템플릿 치환 값이다 (키는 템플릿의 #{...} 와 같다)."""

    client_key: str
    template_code: str
    phone: str
    kv: dict[str, Any]
    # 시간대가 있는 시각. UTC 로 바꿔 넣는다
    req_date: datetime


class MsgHubClient:
    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled

    async def register(self, message: MsgHubMessage) -> bool:
        """ready 줄을 넣는다. 넣었으면 True, 접속 정보가 없어 건너뛰었으면 False.

        실패하면 MsgHubRequestError. 같은 client_key 가 이미 있어도 실패다 (CLIENT_KEY 가 PK).
        """
        if not self.enabled:
            logger.info("msghub_register_skipped", client_key=message.client_key)
            return False
        try:
            await UmsMsg.create(
                client_key=message.client_key,
                traffic_type=_TRAFFIC_TYPE,
                req_date=message.req_date,
                msg_status=PENDING_STATUS,
                template_code=message.template_code,
                phone=message.phone,
                kv_json=json.dumps(message.kv, ensure_ascii=False),
            )
        except BaseORMException as error:
            raise MsgHubRequestError("register") from error
        # 연락처·치환 값은 남기지 않는다
        logger.info("msghub_registered", client_key=message.client_key, req_date=message.req_date)
        return True

    async def find_pending_client_keys(self, client_keys: list[str]) -> set[str]:
        """넘긴 키 가운데 아직 ready 인 줄의 키. 접속 정보가 없으면 빈 집합."""
        if not self.enabled or not client_keys:
            return set()
        try:
            keys = await UmsMsg.filter(
                client_key__in=client_keys, msg_status=PENDING_STATUS
            ).values_list("client_key", flat=True)
        except BaseORMException as error:
            raise MsgHubRequestError("find_pending") from error
        return {str(key) for key in keys}

    async def delete_pending(self, client_keys: list[str]) -> int:
        """ready 인 줄만 지운다. 지운 줄 수. 에이전트가 가져간 줄은 남는다 (기존과 같음)."""
        if not self.enabled or not client_keys:
            return 0
        try:
            deleted = await UmsMsg.filter(
                client_key__in=client_keys, msg_status=PENDING_STATUS
            ).delete()
        except BaseORMException as error:
            raise MsgHubRequestError("delete_pending") from error
        logger.info("msghub_pending_deleted", client_keys=client_keys, deleted=deleted)
        return deleted
