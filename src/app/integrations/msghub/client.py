"""메시지허브(LG U+) 클라이언트. msg_hub DB 의 UMS_MSG 에 줄을 넣고 지우며, 발송 결과를 읽는다.

DB 에 직접 쓴다. 에이전트가 ready 줄을 REQ_DATE 에
가져가 보낸다. 접속 정보가 없으면(로컬·테스트) 쓰지 않고 건너뛴다.
"""

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from loguru import logger

# 로그 테이블은 달마다 이름이 달라 모델이 없다. Tortoise 가 쓰는 쿼리 빌더로 만든다
from pypika_tortoise.dialects import MySQLQuery
from pypika_tortoise.queries import Table
from pypika_tortoise.terms import Function, Parameter
from tortoise.exceptions import BaseORMException

from app.integrations.msghub.exceptions import MsgHubRequestError
from app.integrations.msghub.models import UmsMsg

# 에이전트가 가져가기 전의 줄. 가져가면 request 등으로 바뀐다.
PENDING_STATUS = "ready"
# 일반 발송
_TRAFFIC_TYPE = "normal"
# 결과까지 받은 줄. 에이전트가 이 줄을 월별 로그 테이블로 옮긴다 (U+ 에이전트 매뉴얼)
COMPLETE_STATUS = "complete"
# 채널과 상관없는 성공 결과 코드 (U+ 에이전트 매뉴얼)
SUCCESS_CODE = "10000"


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
        """ready 인 줄만 지운다. 지운 줄 수. 에이전트가 가져간 줄은 남는다."""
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

    async def find_results(self, client_keys: list[str], months: list[date]) -> dict[str, str]:
        """결과까지 받은 줄의 결과 코드(DONE_CODE). 키 → 코드, 결과가 아직 없으면 빠진다.

        에이전트는 결과를 받으면 줄을 complete 로 바꾼 뒤 월별 로그 테이블(UMS_LOG_YYYYMM, 칸은
        UMS_MSG 와 같음)로 옮긴다. 그래서 UMS_MSG 의 complete 줄과 넘긴 달들의 로그 테이블을
        함께 본다. 없는 로그 테이블은 건너뛴다. 접속 정보가 없으면 빈 dict.
        """
        if not self.enabled or not client_keys:
            return {}
        try:
            rows = await UmsMsg.filter(
                client_key__in=client_keys, msg_status=COMPLETE_STATUS
            ).values_list("client_key", "done_code")
            results = {str(key): str(code or "") for key, code in rows}
            results.update(await _find_log_results(client_keys, months))
        except BaseORMException as error:
            raise MsgHubRequestError("find_results") from error
        return results

    async def find_registered_client_keys(
        self, client_keys: list[str], months: list[date]
    ) -> set[str]:
        """넘긴 키 가운데 메시지허브에 들어간 키. 발송 단계와 상관없이 본다.

        에이전트가 읽는 사이에 줄을 로그 테이블로 옮겨도 놓치지 않게 UMS_MSG 를 먼저 읽는다.
        접속 정보가 없으면 빈 집합.
        """
        if not self.enabled or not client_keys:
            return set()
        try:
            keys = await UmsMsg.filter(client_key__in=client_keys).values_list(
                "client_key", flat=True
            )
            logged = await _find_log_results(client_keys, months)
        except BaseORMException as error:
            raise MsgHubRequestError("find_registered") from error
        return {str(key) for key in keys} | set(logged)


async def _find_log_results(client_keys: list[str], months: list[date]) -> dict[str, str]:
    """넘긴 달들의 로그 테이블에 있는 키와 결과 코드. 없는 로그 테이블은 건너뛴다."""
    db = UmsMsg._meta.db
    names = sorted({f"UMS_LOG_{month:%Y%m}" for month in months})
    existing = await db.execute_query_dict(_existing_tables_sql(len(names)), names)
    results: dict[str, str] = {}
    for name in sorted(row["name"] for row in existing):
        found = await db.execute_query_dict(_log_results_sql(name, len(client_keys)), client_keys)
        results.update({row["client_key"]: row["done_code"] or "" for row in found})
    return results


def _existing_tables_sql(count: int) -> str:
    """msg_hub DB 에 있는 표 이름 가운데 넘긴 이름들. 값은 자리 표시(%s)로 넘긴다."""
    tables = Table("TABLES", schema="information_schema")
    return (
        MySQLQuery.from_(tables)
        .select(tables.TABLE_NAME.as_("name"))
        .where(Function("DATABASE") == tables.TABLE_SCHEMA)
        .where(tables.TABLE_NAME.isin([Parameter("%s")] * count))
        .get_sql()
    )


def _log_results_sql(table_name: str, count: int) -> str:
    """로그 테이블 하나에서 키들의 결과 코드. 표 이름은 날짜로 만들고 있는 표인지 확인한 것이다."""
    log = Table(table_name)
    return (
        MySQLQuery.from_(log)
        .select(log.CLIENT_KEY.as_("client_key"), log.DONE_CODE.as_("done_code"))
        .where(log.CLIENT_KEY.isin([Parameter("%s")] * count))
        .get_sql()
    )
