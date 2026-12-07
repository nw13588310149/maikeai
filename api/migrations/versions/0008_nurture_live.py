"""nurture loop and live view

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-04 18:00:00

- platform_accounts：加 live_watch_until（网页上有人在看实时画面）、show_window（让执行端显示浏览器窗口）。
- campaigns：加 options（评论关键词筛选、要不要 AI 再筛一次、养号互动的设置）。
- leads：加 matched（命中的关键词）和 nurture_*（养号互动的进度）。
- live_events：执行端报上来的「账号现在在干什么」。
"""
from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('live_watch_until', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('show_window', sa.Boolean(), nullable=False, server_default=sa.text('0')))
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.add_column(sa.Column('options', sa.JSON(), nullable=True))
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.add_column(sa.Column('matched', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('nurture_state', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('nurture_account_id', _ID, nullable=True))
        batch_op.add_column(sa.Column('nurture_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('nurture_note', sa.String(length=200), nullable=True))
        batch_op.create_index('ix_leads_nurture_state', ['nurture_state'], unique=False)
    op.create_table(
        'live_events',
        sa.Column('id', _ID, autoincrement=True, nullable=False),
        sa.Column('workspace_id', _ID, nullable=False),
        sa.Column('account_id', _ID, nullable=False),
        sa.Column('job_id', _ID, nullable=True),
        sa.Column('kind', sa.String(length=24), nullable=True),
        sa.Column('level', sa.String(length=8), nullable=False),
        sa.Column('text', sa.String(length=200), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('live_events', schema=None) as batch_op:
        batch_op.create_index('ix_live_events_account', ['account_id', 'id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('live_events', schema=None) as batch_op:
        batch_op.drop_index('ix_live_events_account')
    op.drop_table('live_events')
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.drop_index('ix_leads_nurture_state')
        batch_op.drop_column('nurture_note')
        batch_op.drop_column('nurture_at')
        batch_op.drop_column('nurture_account_id')
        batch_op.drop_column('nurture_state')
        batch_op.drop_column('matched')
    with op.batch_alter_table('campaigns', schema=None) as batch_op:
        batch_op.drop_column('options')
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.drop_column('show_window')
        batch_op.drop_column('live_watch_until')
