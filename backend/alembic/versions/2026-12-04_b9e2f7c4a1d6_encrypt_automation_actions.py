"""automation_rules.actions encrypted at rest

Webhook actions store the receiver URL, and for Slack / Teams / Discord the
URL path is the credential. The column becomes text holding one Fernet
token (models: EncryptedJSON). Existing rows keep their JSON as text here;
the boot backfill (utils/startup_backfills "automation-actions") encrypts
them before the app serves traffic.

Revision ID: b9e2f7c4a1d6
Revises: a6d1f4b8c2e7
Create Date: 2026-12-04
"""

import json

import sqlalchemy as sa
from alembic import op

revision = "b9e2f7c4a1d6"
down_revision = "a6d1f4b8c2e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "automation_rules", "actions",
        type_=sa.Text(), existing_nullable=False,
        postgresql_using="actions::text",
    )


def downgrade() -> None:
    # Decrypt back to JSON text first (needs VAULT_ENCRYPTION_KEY); a row
    # that doesn't decrypt (wrong key) falls back to an empty action list
    # rather than failing the cast.
    from cryptography.fernet import InvalidToken
    from utils.vault_crypto import _get_fernet

    f = _get_fernet()
    conn = op.get_bind()
    for row_id, value in conn.execute(sa.text("SELECT id, actions FROM automation_rules")).fetchall():
        if not value:
            continue
        try:
            plain = f.decrypt(value.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            try:
                json.loads(value)
                continue  # still plaintext JSON (backfill never ran)
            except ValueError:
                plain = "[]"
        conn.execute(sa.text("UPDATE automation_rules SET actions = :v WHERE id = :i"),
                     {"v": plain, "i": row_id})
    op.alter_column(
        "automation_rules", "actions",
        type_=sa.JSON(), existing_nullable=False,
        postgresql_using="actions::json",
    )
