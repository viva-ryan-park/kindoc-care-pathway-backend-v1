"""accounts.center_id 에 외래키 제약을 건다 (직접 쓴 RunSQL 마이그레이션, ADR 0003).

Tortoise 1.1.9 의 MySQL 처리는 있는 테이블에 외래키 칸을 추가할 때(0008 의 AddField)
ADD COLUMN 만 하고 FOREIGN KEY 제약을 만들지 않는다. 테이블을 새로 만들 때만 제약을 넣는다.
그래서 0008 이 만든 칸에 제약을 여기서 따로 건다. 모델(Account.center)과 같은 RESTRICT 다.
제약이 걸렸는지는 tests/integration/accounts/test_repository.py 가 확인한다.
"""

from tortoise import migrations
from tortoise.migrations import operations as ops


class Migration(migrations.Migration):
    dependencies = [('models', '0008_account_center_foreign_key')]

    initial = False

    operations = [
        ops.RunSQL(
            sql=(
                "ALTER TABLE `accounts` ADD CONSTRAINT `fk_accounts_center_id`"
                " FOREIGN KEY (`center_id`) REFERENCES `checkup_centers` (`id`)"
                " ON DELETE RESTRICT"
            ),
            reverse_sql="ALTER TABLE `accounts` DROP FOREIGN KEY `fk_accounts_center_id`",
        ),
    ]
