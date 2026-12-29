"""알림톡을 메시지허브에 넣는 때. 유소견 안내와 추적관찰 보고서 발송 작업이 함께 쓴다 (ADR 0023)."""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

from app.lib.timezones import KST

# 하루에 메시지허브에 넣는 횟수와 간격. 발송 시각이 14시면 14·15·16시다
_DAILY_SEND_ATTEMPTS = 3
_SEND_ATTEMPT_INTERVAL = timedelta(hours=1)
# 발송일을 포함해 이 날수 동안 넣는다
SEND_RETRY_DAYS = 3
# 발송 작업이 도는 간격
SEND_CYCLE_INTERVAL = timedelta(minutes=10)
# 집은 뒤 이만큼 지나도 넣은 시각이 없으면 들어갔는지 확인한다. 지금 넣는 중인 줄을 건드리지
# 않으면서 다음 바퀴에는 반드시 걸리도록 도는 간격보다 짧게 둔다
UNCONFIRMED_AFTER = timedelta(minutes=5)


def find_send_attempt(now: datetime, send_time: time) -> datetime | None:
    """지금 도는 바퀴가 메시지허브에 넣는 바퀴면 그 넣는 시각, 아니면 None.

    넣는 시각(발송 시각부터 한 시간 간격 세 번)마다 도는 간격만큼 열어, 10분마다 돌면 시각마다
    한 바퀴만 넣는다.
    """
    for attempt in _send_attempts(now, send_time):
        if timedelta() <= now - attempt < SEND_CYCLE_INTERVAL:
            return attempt
    return None


def oldest_send_date(now: datetime, send_time: time) -> date:
    """아직 넣을 수 있는 가장 이른 발송일. 이보다 앞이면 기한이 지났다.

    발송일을 포함해 3일 동안 넣는다. 오늘의 마지막 넣는 시각이 지나면 하루 당겨진다.
    """
    today = now.astimezone(KST).date()
    last_attempt = _send_attempts(now, send_time)[-1]
    is_today_over = now >= last_attempt + SEND_CYCLE_INTERVAL
    return today - timedelta(days=SEND_RETRY_DAYS - (2 if is_today_over else 1))


def _send_attempts(now: datetime, send_time: time) -> list[datetime]:
    """오늘(KST) 메시지허브에 넣는 시각들."""
    first = datetime.combine(now.astimezone(KST).date(), send_time, tzinfo=KST)
    return [first + _SEND_ATTEMPT_INTERVAL * index for index in range(_DAILY_SEND_ATTEMPTS)]


def log_months(send_dates: Iterable[date]) -> list[date]:
    """결과를 찾아볼 로그 테이블의 달. 발송일의 달과 앞뒤 달.

    어느 시각 기준으로 달을 나누는지 매뉴얼에 없어(확인 필요), UTC 로 바뀐 요청 시각이 앞 달로
    넘어가는 경우와 결과가 다음 달에 오는 경우(알림톡 결과 대기 최대 74시간)를 함께 본다.
    """
    months: set[date] = set()
    for send_date in send_dates:
        month = send_date.replace(day=1)
        months |= {
            (month - timedelta(days=1)).replace(day=1),
            month,
            (month + timedelta(days=32)).replace(day=1),
        }
    return sorted(months)
