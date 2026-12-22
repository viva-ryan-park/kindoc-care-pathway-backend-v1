from tortoise import migrations
from tortoise.migrations import operations as ops

class Migration(migrations.Migration):
    dependencies = [('models', '0018_add_criteria_change_reason')]

    initial = False

    # Tortoise 의 MySQL AddField 는 외래키 칸만 만들고 제약을 빠뜨린다 (ADR 0003).
    operations = [
        ops.RunSQL(
            "ALTER TABLE `small_checkup_criterias` "
            "ADD CONSTRAINT `fk_small_checkup_criterias_account_id` "
            "FOREIGN KEY (`account_id`) REFERENCES `accounts` (`id`) ON DELETE SET NULL",
            reverse_sql=(
                "ALTER TABLE `small_checkup_criterias` "
                "DROP FOREIGN KEY `fk_small_checkup_criterias_account_id`"
            ),
        ),
    ]
