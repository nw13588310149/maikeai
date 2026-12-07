"""generations

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-04 01:30:00

生成工作台（契约第 27 节）：
- generations：生成任务，媒体进程按 status / run_after 领取，locked_by / locked_at 是租约。
- quota_holds：额度和视频段数的预扣流水，任务结束时结算或退回。
- assets：加 draft（工作台出的结果，还没存进素材库）。
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None

_ID = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    op.create_table('generations',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('workspace_id', _ID, nullable=False),
    sa.Column('user_id', _ID, nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('mode', sa.String(length=8), nullable=False),
    sa.Column('prompt', sa.Text(), nullable=False),
    sa.Column('model', sa.String(length=40), nullable=False),
    sa.Column('vendor_model', sa.String(length=80), nullable=False),
    sa.Column('ratio', sa.String(length=8), nullable=False),
    sa.Column('resolution', sa.String(length=8), nullable=True),
    sa.Column('seconds', sa.Integer(), nullable=True),
    sa.Column('count', sa.Integer(), nullable=False),
    sa.Column('ref_ids', sa.JSON(), nullable=False),
    sa.Column('last_frame_id', _ID, nullable=True),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('progress', sa.Integer(), nullable=False),
    sa.Column('result_ids', sa.JSON(), nullable=False),
    sa.Column('units', sa.Integer(), nullable=False),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('demo', sa.Boolean(), nullable=False),
    sa.Column('provider_task_id', sa.String(length=128), nullable=True),
    sa.Column('message_id', _ID, nullable=True),
    sa.Column('hold_id', _ID, nullable=True),
    sa.Column('retry_of', _ID, nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('run_after', sa.DateTime(), nullable=False),
    sa.Column('locked_at', sa.DateTime(), nullable=True),
    sa.Column('locked_by', sa.String(length=40), nullable=True),
    sa.Column('submitted_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('generations', schema=None) as batch_op:
        batch_op.create_index('ix_generations_status_after', ['status', 'run_after'], unique=False)
        batch_op.create_index('ix_generations_ws_created', ['workspace_id', 'created_at'], unique=False)

    op.create_table('quota_holds',
    sa.Column('id', _ID, autoincrement=True, nullable=False),
    sa.Column('workspace_id', _ID, nullable=False),
    sa.Column('ref_type', sa.String(length=16), nullable=False),
    sa.Column('ref_id', _ID, nullable=True),
    sa.Column('period', sa.String(length=10), nullable=False),
    sa.Column('units', sa.Integer(), nullable=False),
    sa.Column('day', sa.String(length=10), nullable=True),
    sa.Column('clips', sa.Integer(), nullable=False),
    sa.Column('state', sa.String(length=10), nullable=False),
    sa.Column('used_units', sa.Integer(), nullable=True),
    sa.Column('used_clips', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('settled_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('quota_holds', schema=None) as batch_op:
        batch_op.create_index('ix_quota_holds_state', ['state', 'created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_quota_holds_workspace_id'), ['workspace_id'], unique=False)

    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('draft', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    # 草稿素材（工作台没存进素材库的结果）回到旧版本后会混进素材列表：先标成已删除，由清理任务按老规则处理
    op.get_bind().execute(sa.text("UPDATE assets SET deleted_at = CURRENT_TIMESTAMP WHERE draft AND deleted_at IS NULL"))
    with op.batch_alter_table('assets', schema=None) as batch_op:
        batch_op.drop_column('draft')

    with op.batch_alter_table('quota_holds', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_quota_holds_workspace_id'))
        batch_op.drop_index('ix_quota_holds_state')
    op.drop_table('quota_holds')

    with op.batch_alter_table('generations', schema=None) as batch_op:
        batch_op.drop_index('ix_generations_ws_created')
        batch_op.drop_index('ix_generations_status_after')
    op.drop_table('generations')
