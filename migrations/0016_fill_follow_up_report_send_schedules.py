"""이미 발송예약인 추적관찰 보고서마다 예약 줄을 하나 만든다.

발송 작업은 예약 줄만 찾는다. 줄이 없으면 예약한 보고서가 나가지 않는다. 예약한 사람은 발송
상태 이력의 마지막 발송예약에서 읽는다.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops

# 되돌렸다가 다시 적용해도 두 줄이 되지 않게, 예약 중인 줄이 있으면 넘어간다
FILL_SQL = """
INSERT INTO `follow_up_report_send_schedules`
    (`created_at`, `updated_at`, `dispatch_id`, `account_id`, `send_date`, `status`)
SELECT UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), `dispatch`.`id`,
    (SELECT `log`.`account_id` FROM `checkup_result_dispatch_state_logs` AS `log`
     WHERE `log`.`dispatch_id` = `dispatch`.`id`
       AND `log`.`state_type` = 'SEND' AND `log`.`state` = 'WAIT'
     ORDER BY `log`.`id` DESC LIMIT 1),
    `dispatch`.`send_date`, 'WAIT'
FROM `checkup_result_dispatches` AS `dispatch`
WHERE `dispatch`.`send_state` = 'WAIT' AND `dispatch`.`send_date` IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM `follow_up_report_send_schedules` AS `schedule`
                  WHERE `schedule`.`dispatch_id` = `dispatch`.`id`
                    AND `schedule`.`status` = 'WAIT')
"""


class Migration(migrations.Migration):
    dependencies = [("models", "0015_follow_up_report_send_schedules")]

    initial = False

    # 되돌릴 때는 그대로 둔다. 앞 마이그레이션(0015)을 되돌리면 테이블째 지워진다
    operations = [ops.RunSQL(FILL_SQL, "SELECT 1")]
