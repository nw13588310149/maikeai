"""grants and activities

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-05 08:40:00

账号授权与活动（契约第 28 节）：
- platform_accounts：加 grants、routine、profile_url。
- workspaces：加 automation_paused_at（总开关）。
- jobs：加 progress（登录进度和二维码，任务结束即清空）。
- outreach_actions：加 target（浏览里起草的评论没有线索，靠它记对象）。
- activities、browse_sessions：活动记录。
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('grants', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('routine', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('profile_url', sa.String(length=500), nullable=True))
    with op.batch_alter_table('workspaces', schema=None) as batch_op:
        batch_op.add_column(sa.Column('automation_paused_at', sa.DateTime(), nullable=True))
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('progress', sa.JSON(), nullable=True))
    with op.batch_alter_table('outreach_actions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('target', sa.JSON(), nullable=True))

    op.create_table('browse_sessions',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('workspace_id', _ID, nullable=False),
    sa.Column('account_id', _ID, nullable=False),
    sa.Column('platform', sa.String(length=16), nullable=False),
    sa.Column('job_id', _ID, nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=False),
    sa.Column('ended_at', sa.DateTime(), nullable=True),
    sa.Column('minutes', sa.Integer(), nullable=False),
    sa.Column('viewed', sa.Integer(), nullable=False),
    sa.Column('liked', sa.Integer(), nullable=False),
    sa.Column('favorited', sa.Integer(), nullable=False),
    sa.Column('followed', sa.Integer(), nullable=False),
    sa.Column('commented', sa.Integer(), nullable=False),
    sa.Column('summary', sa.String(length=300), nullable=False),
    sa.Column('judge_calls', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('browse_sessions', schema=None) as batch_op:
        batch_op.create_index('ix_browse_sessions_ws_started', ['workspace_id', 'started_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_browse_sessions_account_id'), ['account_id'], unique=False)

    op.create_table('activities',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('workspace_id', _ID, nullable=False),
    sa.Column('account_id', _ID, nullable=False),
    sa.Column('platform', sa.String(length=16), nullable=False),
    sa.Column('action', sa.String(length=12), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('target', sa.JSON(), nullable=True),
    sa.Column('text', sa.Text(), nullable=True),
    sa.Column('reason', sa.String(length=200), nullable=True),
    sa.Column('artifact_id', _ID, nullable=True),
    sa.Column('session_id', _ID, nullable=True),
    sa.Column('job_id', _ID, nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('dedupe_key', sa.String(length=120), nullable=True),
    sa.Column('repeat', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('dedupe_key', name='uq_activities_dedupe')
    )
    with op.batch_alter_table('activities', schema=None) as batch_op:
        batch_op.create_index('ix_activities_ws_created', ['workspace_id', 'created_at'], unique=False)
        batch_op.create_index('ix_activities_account_created', ['account_id', 'created_at'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('activities', schema=None) as batch_op:
        batch_op.drop_index('ix_activities_account_created')
        batch_op.drop_index('ix_activities_ws_created')
    op.drop_table('activities')
    with op.batch_alter_table('browse_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_browse_sessions_account_id'))
        batch_op.drop_index('ix_browse_sessions_ws_started')
    op.drop_table('browse_sessions')
    with op.batch_alter_table('outreach_actions', schema=None) as batch_op:
        batch_op.drop_column('target')
    with op.batch_alter_table('jobs', schema=None) as batch_op:
        batch_op.drop_column('progress')
    with op.batch_alter_table('workspaces', schema=None) as batch_op:
        batch_op.drop_column('automation_paused_at')
    with op.batch_alter_table('platform_accounts', schema=None) as batch_op:
        batch_op.drop_column('profile_url')
        batch_op.drop_column('routine')
        batch_op.drop_column('grants')
