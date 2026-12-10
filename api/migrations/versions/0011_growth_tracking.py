"""growth tracking

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-10 04:30:00

- users：加 signup_source（注册来源：utm、来源网址、落地页）。
- funnel_events：首页漏斗事件（打开、开始聊、拿到定位卡、存图、注册）。
"""
from alembic import op
import sqlalchemy as sa

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 同 0009：直接 ADD COLUMN，不重建表
    op.add_column('users', sa.Column('signup_source', sa.JSON(), nullable=True))
    op.create_table(
        'funnel_events',
        sa.Column('id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), primary_key=True, autoincrement=True),
        sa.Column('day', sa.String(length=10), nullable=False),
        sa.Column('visitor_id', sa.String(length=40), nullable=False),
        sa.Column('event', sa.String(length=16), nullable=False),
        sa.Column('user_id', sa.BigInteger().with_variant(sa.Integer(), 'sqlite'), nullable=True),
        sa.Column('path', sa.String(length=200), nullable=True),
        sa.Column('source', sa.String(length=60), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('day', 'visitor_id', 'event', name='uq_funnel_once'),
    )
    op.create_index('ix_funnel_day_event', 'funnel_events', ['day', 'event'])


def downgrade() -> None:
    op.drop_index('ix_funnel_day_event', table_name='funnel_events')
    op.drop_table('funnel_events')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('signup_source')
