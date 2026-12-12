"""report_docx_templates: customer Word report templates (docxtpl)

Revision ID: 5f7a37652fb3
Revises: ea1395a5e549
Create Date: 2026-12-12

A new table, nothing existing changes. The file is in the object store
(storage_key); client_id is an optional link (ON DELETE SET NULL); a
partial unique index keeps at most one row with is_default.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5f7a37652fb3'
down_revision: Union[str, None] = 'ea1395a5e549'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('report_docx_templates',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(length=255), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('client_id', sa.String(), nullable=True),
    sa.Column('storage_key', sa.String(length=512), nullable=False),
    sa.Column('original_filename', sa.String(length=255), nullable=False),
    sa.Column('file_size', sa.BigInteger(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('is_default', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('last_validated_at', sa.DateTime(), nullable=True),
    sa.Column('validation_error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=True),
    sa.Column('updated_by', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['client_id'], ['clients.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_report_docx_templates_client_id'), 'report_docx_templates', ['client_id'], unique=False)
    op.create_index(op.f('ix_report_docx_templates_name'), 'report_docx_templates', ['name'], unique=False)
    op.create_index('uq_report_docx_templates_default', 'report_docx_templates', ['is_default'], unique=True, postgresql_where=sa.text('is_default'))


def downgrade() -> None:
    op.drop_index('uq_report_docx_templates_default', table_name='report_docx_templates', postgresql_where=sa.text('is_default'))
    op.drop_index(op.f('ix_report_docx_templates_name'), table_name='report_docx_templates')
    op.drop_index(op.f('ix_report_docx_templates_client_id'), table_name='report_docx_templates')
    op.drop_table('report_docx_templates')
