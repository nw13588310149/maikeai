"""action comment images

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05 05:30:00

- outreach_actions：加 image_ids（评论/回复附图，素材 id 列表）。
"""
from alembic import op
import sqlalchemy as sa

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 同 0009：直接 ADD COLUMN，不重建表
    op.add_column('outreach_actions', sa.Column('image_ids', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('outreach_actions', schema=None) as batch_op:
        batch_op.drop_column('image_ids')
