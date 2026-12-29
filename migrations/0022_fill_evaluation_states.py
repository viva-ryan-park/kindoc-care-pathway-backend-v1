"""이미 있는 유소견 판정에 AI 판정 등급과 검사별 상태 줄을 채운다.

- AI 판정 등급은 지금 등급으로 채운다. 확정하며 바꾼 등급은 바꾸기 전 값이 남아 있지 않다.
- 확정한 건은 검사마다 검토 완료로 둔다. 검토한 시각과 사람은 마지막 확정 이력에서 읽고,
  이력이 없으면 유소견을 마지막으로 바꾼 시각만 넣는다.
- 발송 상태는 그 검사의 마지막 예약 줄에서 읽는다. 확정 전이면 미예약이다.
- 발송 횟수는 성공한 예약 줄의 수다. 보낼 때의 등급은 남아 있지 않아 지금 등급을 넣는다.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops

FILL_AI_LEVEL_SQL = """
UPDATE `checkup_result_evaluations` SET `ai_level` = `level` WHERE `ai_level` IS NULL
"""

# 같은 검사의 판정이 둘이면 나중 줄을 쓴다. 되돌렸다가 다시 적용해도 두 줄이 되지 않는다
FILL_STATES_SQL = """
INSERT INTO `checkup_result_evaluation_states`
    (`created_at`, `updated_at`, `dispatch_id`, `small_checkup_id`,
     `review_status`, `reviewed_at`, `reviewed_by_id`,
     `send_status`, `send_date`, `send_round`, `sent_level`)
WITH `latest_evaluation` AS (
    SELECT `dispatch_id`, `small_checkup_id`, MAX(`id`) AS `id`
    FROM `checkup_result_evaluations`
    GROUP BY `dispatch_id`, `small_checkup_id`
), `schedule_summary` AS (
    SELECT `dispatch_id`, `small_checkup_id`, MAX(`id`) AS `latest_id`,
        SUM(`status` = 'SUCCESS') AS `success_count`
    FROM `checkup_result_evaluation_send_schedules`
    GROUP BY `dispatch_id`, `small_checkup_id`
), `latest_confirm` AS (
    SELECT `dispatch_id`, MAX(`id`) AS `id`
    FROM `checkup_result_dispatch_state_logs`
    WHERE `state_type` = 'EVALUATION' AND `state` = 'AI_CONFIRM'
    GROUP BY `dispatch_id`
), `source` AS (
    SELECT `evaluation`.`dispatch_id`, `evaluation`.`small_checkup_id`, `evaluation`.`level`,
        `dispatch`.`evaluation_state` IN ('AI_CONFIRM', 'SENDING', 'ALL_SENT') AS `is_reviewed`,
        `dispatch`.`evaluation_edited_at`,
        `confirm`.`created_at` AS `confirmed_at`, `confirm`.`account_id` AS `confirmed_by_id`,
        `schedule`.`status` AS `schedule_status`, `schedule`.`send_date`,
        COALESCE(`schedule_summary`.`success_count`, 0) AS `success_count`
    FROM `latest_evaluation`
    JOIN `checkup_result_evaluations` AS `evaluation`
        ON `evaluation`.`id` = `latest_evaluation`.`id`
    JOIN `checkup_result_dispatches` AS `dispatch`
        ON `dispatch`.`id` = `evaluation`.`dispatch_id`
    LEFT JOIN `latest_confirm` ON `latest_confirm`.`dispatch_id` = `evaluation`.`dispatch_id`
    LEFT JOIN `checkup_result_dispatch_state_logs` AS `confirm`
        ON `confirm`.`id` = `latest_confirm`.`id`
    LEFT JOIN `schedule_summary`
        ON `schedule_summary`.`dispatch_id` = `evaluation`.`dispatch_id`
        AND `schedule_summary`.`small_checkup_id` = `evaluation`.`small_checkup_id`
    LEFT JOIN `checkup_result_evaluation_send_schedules` AS `schedule`
        ON `schedule`.`id` = `schedule_summary`.`latest_id`
)
SELECT UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), `dispatch_id`, `small_checkup_id`,
    IF(`is_reviewed`, 'CONFIRMED', 'PENDING'),
    IF(`is_reviewed`, COALESCE(`confirmed_at`, `evaluation_edited_at`), NULL),
    IF(`is_reviewed`, `confirmed_by_id`, NULL),
    IF(`is_reviewed` AND `schedule_status` IS NOT NULL,
       CASE `schedule_status`
           WHEN 'RESERVED' THEN 'SCHEDULED'
           WHEN 'SUCCESS' THEN 'SENT'
           WHEN 'FAIL' THEN 'FAILED'
           WHEN 'FAIL_RETRY' THEN 'FAILED'
           WHEN 'CANCEL' THEN 'CANCELED'
       END,
       'NONE'),
    IF(`is_reviewed`, `send_date`, NULL),
    `success_count`,
    IF(`success_count` > 0, `level`, NULL)
FROM `source`
WHERE NOT EXISTS (
    SELECT 1 FROM `checkup_result_evaluation_states` AS `state`
    WHERE `state`.`dispatch_id` = `source`.`dispatch_id`
      AND `state`.`small_checkup_id` = `source`.`small_checkup_id`
)
"""


class Migration(migrations.Migration):
    dependencies = [("models", "0021_evaluation_states_and_events")]

    initial = False

    # 되돌릴 때는 그대로 둔다. 앞 마이그레이션(0021)을 되돌리면 테이블과 컬럼째 지워진다
    operations = [
        ops.RunSQL(FILL_AI_LEVEL_SQL, "SELECT 1"),
        ops.RunSQL(FILL_STATES_SQL, "SELECT 1"),
    ]
