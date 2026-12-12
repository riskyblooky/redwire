"""add infra domains, domain-server links and engagement assignments

Revision ID: 3b6845729899
Revises: 9e3b5d7f1a24
Create Date: 2026-12-12

Infrastructure lifecycle (docs/competitive-landscape.md gap 6):
- infra_domains: registered domains with registrar, purchase / expiry dates,
  auto-renew, status (AVAILABLE / IN_USE / BURNED / EXPIRED / RETIRED as
  uppercase strings), burned date and reason, hand-entered categorisation
  and health notes, DNS provider, the last on-demand DNS check, and the
  last expiry threshold notified;
- infra_domain_servers: which servers (infra_items) a domain points at;
- infra_assignments: one server or one domain used by one engagement for a
  date range (a check constraint keeps exactly one target).

New tables only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


revision = "3b6845729899"
down_revision = "9e3b5d7f1a24"
branch_labels = None
depends_on = None


def _audit_columns():
    return [
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    ]


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())

    if "infra_domains" not in existing:
        op.create_table(
            "infra_domains",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("registrar", sa.String(100), nullable=True),
            sa.Column("purchased_on", sa.Date(), nullable=True),
            sa.Column("expires_on", sa.Date(), nullable=True),
            sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(20), nullable=False, server_default="AVAILABLE"),
            sa.Column("burned_on", sa.Date(), nullable=True),
            sa.Column("burned_reason", sa.Text(), nullable=True),
            sa.Column("categorisation", sa.Text(), nullable=True),
            sa.Column("health_notes", sa.Text(), nullable=True),
            sa.Column("dns_provider", sa.String(100), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            sa.Column("last_dns_check_at", sa.DateTime(), nullable=True),
            sa.Column("last_dns_check_result", sa.JSON(), nullable=True),
            sa.Column("last_expiry_notice_days", sa.Integer(), nullable=True),
            *_audit_columns(),
        )
        op.create_index("ix_infra_domains_name", "infra_domains", ["name"], unique=True)
        op.create_index("ix_infra_domains_expires_on", "infra_domains", ["expires_on"])

    if "infra_domain_servers" not in existing:
        op.create_table(
            "infra_domain_servers",
            sa.Column("domain_id", sa.String(), sa.ForeignKey("infra_domains.id", ondelete="CASCADE"),
                      primary_key=True),
            sa.Column("infra_item_id", sa.String(), sa.ForeignKey("infra_items.id", ondelete="CASCADE"),
                      primary_key=True),
        )
        op.create_index("ix_infra_domain_servers_infra_item_id", "infra_domain_servers", ["infra_item_id"])

    if "infra_assignments" not in existing:
        op.create_table(
            "infra_assignments",
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("infra_item_id", sa.String(), sa.ForeignKey("infra_items.id", ondelete="CASCADE"),
                      nullable=True),
            sa.Column("domain_id", sa.String(), sa.ForeignKey("infra_domains.id", ondelete="CASCADE"),
                      nullable=True),
            sa.Column("engagement_id", sa.String(), sa.ForeignKey("engagements.id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("purpose", sa.String(20), nullable=True),
            sa.Column("started_on", sa.Date(), nullable=False),
            sa.Column("ended_on", sa.Date(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            *_audit_columns(),
            sa.CheckConstraint("(infra_item_id IS NULL) <> (domain_id IS NULL)",
                               name="ck_infra_assignments_one_target"),
        )
        op.create_index("ix_infra_assignments_infra_item_id", "infra_assignments", ["infra_item_id"])
        op.create_index("ix_infra_assignments_domain_id", "infra_assignments", ["domain_id"])
        op.create_index("ix_infra_assignments_engagement_id", "infra_assignments", ["engagement_id"])


def downgrade() -> None:
    op.drop_table("infra_assignments")
    op.drop_table("infra_domain_servers")
    op.drop_table("infra_domains")
