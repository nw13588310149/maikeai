"""mute the account browser

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05 04:40:00

- platform_accounts：加 mute_audio（让执行端关掉这个账号浏览器的声音）。
"""
from alembic import op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 不用 batch_alter_table：SQLite 上它会重建整张表，库里开着外键、已经有记录指向账号时删旧表会失败
    op.add_column('platform_accounts', sa.Column('mute_audio', sa.Boolean(), nullable=False, server_default=sa.text('0')))


def downgrade() -> None:
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.drop_column('mute_audio')
