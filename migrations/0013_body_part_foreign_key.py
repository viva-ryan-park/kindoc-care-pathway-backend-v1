"""small_checkups.body_part_id 에 외래키 제약을 건다.

컬럼을 추가하는 마이그레이션(0012)은 제약을 만들지 않는다 (ADR 0003).
"""

from tortoise import migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [("models", "0012_body_parts")]

    initial = False

    operations = [
        ops.RunSQL(
            "ALTER TABLE `small_checkups` ADD CONSTRAINT `fk_small_checkups_body_part_id` "
            "FOREIGN KEY (`body_part_id`) REFERENCES `body_parts` (`id`) ON DELETE RESTRICT",
            # 제약과 함께 생긴 인덱스도 지운다
            "ALTER TABLE `small_checkups` DROP FOREIGN KEY `fk_small_checkups_body_part_id`, "
            "DROP INDEX `fk_small_checkups_body_part_id`",
        ),
    ]
