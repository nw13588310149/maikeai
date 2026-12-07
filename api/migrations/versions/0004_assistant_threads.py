"""assistant threads

Revision ID: 0004
Revises: 0002_studio
Create Date: 2026-12-04 00:50:00

助手的多个对话（契约第 25.2 节）：
- chat_sessions：去掉 workspace_id 的唯一约束，换成「每个工作区只有一条主对话」的部分唯一索引；
  加 title、title_set（标题是否手动改过）；kind 多一个取值 thread（另开的对话）。
- chat_messages：加 attachments、steps、suggestions、stopped。
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0002_studio'
branch_labels = None
depends_on = None

_MAIN_WHERE = sa.text("kind = 'main'")
# SQLite 里 0002 建的唯一约束没有名字，按这个命名规则临时给它起名才能删
_UQ_CONVENTION = {"uq": "uq_%(table_name)s_%(column_0_name)s"}


def _workspace_unique_name() -> str | None:
    ctx = op.get_context()
    if ctx.as_sql:
        # 只生成 SQL 时连不上库、读不了表结构，用 0002 建表时各库自动起的名字
        return 'chat_sessions_workspace_id_key' if ctx.dialect.name == 'postgresql' else 'uq_chat_sessions_workspace_id'
    for item in sa.inspect(op.get_bind()).get_unique_constraints('chat_sessions'):
        if item.get('column_names') == ['workspace_id']:
            return item.get('name') or 'uq_chat_sessions_workspace_id'
    return None


def upgrade() -> None:
    name = _workspace_unique_name()
    with op.batch_alter_table('chat_sessions', schema=None, naming_convention=_UQ_CONVENTION) as batch_op:
        if name is not None:
            batch_op.drop_constraint(name, type_='unique')
        batch_op.add_column(sa.Column('title', sa.String(length=30), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('title_set', sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table('chat_sessions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_chat_sessions_workspace_id'), ['workspace_id'], unique=False)
        batch_op.create_index('uq_chat_main', ['workspace_id'], unique=True, sqlite_where=_MAIN_WHERE, postgresql_where=_MAIN_WHERE)

    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('attachments', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('steps', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('suggestions', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('stopped', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    # 回到一个工作区一条会话：另开的对话连同消息删掉
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM chat_messages WHERE session_id IN (SELECT id FROM chat_sessions WHERE kind = 'thread')"))
    bind.execute(sa.text("DELETE FROM chat_sessions WHERE kind = 'thread'"))

    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.drop_column('stopped')
        batch_op.drop_column('suggestions')
        batch_op.drop_column('steps')
        batch_op.drop_column('attachments')

    with op.batch_alter_table('chat_sessions', schema=None) as batch_op:
        batch_op.drop_index('uq_chat_main', sqlite_where=_MAIN_WHERE, postgresql_where=_MAIN_WHERE)
        batch_op.drop_index(batch_op.f('ix_chat_sessions_workspace_id'))
        batch_op.drop_column('title_set')
        batch_op.drop_column('title')
        batch_op.create_unique_constraint('chat_sessions_workspace_id_key', ['workspace_id'])
