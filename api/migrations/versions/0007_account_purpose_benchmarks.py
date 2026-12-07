"""account purpose and benchmark accounts

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04 11:00:00

- platform_accounts：加 purpose（publish 只发内容 / acquire 只获客 / both 都做），老账号按 both。
- campaigns：加 benchmarks（对标账号主页链接，扫描时读他们最近的作品，再走取评论找客户）。
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('purpose', sa.String(length=8), nullable=False, server_default='both'))
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('benchmarks', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.drop_column('benchmarks')
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.drop_column('purpose')
