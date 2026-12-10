"""plan prices

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-10 10:30:00

- 团队版月付 1299 元改成 999 元：只改还是原价 129900 的那一行，后台已经手动改过价格的不动。
- 取消年付：下架 starter_365、pro_365（enabled=false），不删行，已买的订单和订阅照常。
"""
from alembic import op

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE plans SET price_cents = 99900 WHERE code = 'team_30' AND price_cents = 129900")
    op.execute("UPDATE plans SET enabled = false WHERE code IN ('starter_365', 'pro_365')")


def downgrade() -> None:
    op.execute("UPDATE plans SET price_cents = 129900 WHERE code = 'team_30' AND price_cents = 99900")
    op.execute("UPDATE plans SET enabled = true WHERE code IN ('starter_365', 'pro_365')")
