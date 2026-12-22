"""What a layout's blocks need from the database beyond the findings, test
cases and cleanup artifacts every generator already takes
(docs/report-engine-weasyprint.md 9.2): the content library items its text
blocks link, the engagement's assets (scope_assets), its team (team), its
issued reports (document_control), the layout's settings and the linked
client (the ``client.*`` variables in report text).

Loaded only for the blocks the layout has, then passed to every generator
as ``block_inputs`` (keyword arguments of ``build_report_document``).
Request path only.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from utils.reports import blocks as _blocks


async def load_block_inputs(db: AsyncSession, engagement, layout, sections) -> dict:
    specs = _blocks.specs(sections)
    kinds = {sp.kind for sp in specs}
    extras: dict = {}

    content_items: dict = {}
    refs = _blocks.content_ref_ids(sections)
    if refs:
        from models.report_content_item import ReportContentItem
        rows = (await db.execute(select(ReportContentItem.id, ReportContentItem.content)
                                 .where(ReportContentItem.id.in_(refs)))).all()
        content_items = {r.id: r.content or '' for r in rows}

    if 'scope_assets' in kinds:
        from models.asset import Asset
        extras['assets'] = list((await db.execute(
            select(Asset).where(Asset.engagement_id == engagement.id).order_by(Asset.name, Asset.id)
        )).scalars().all())

    if 'team' in kinds:
        from models.associations import EngagementAssignment
        from models.engagement_role import EngagementRole
        from models.user import User
        rows = (await db.execute(
            select(User.full_name, User.username, User.email, EngagementRole.name)
            .join(EngagementAssignment, EngagementAssignment.user_id == User.id)
            .outerjoin(EngagementRole, EngagementRole.id == EngagementAssignment.role_id)
            .where(EngagementAssignment.engagement_id == engagement.id)
        )).all()
        extras['team'] = [{'name': r[0] or r[1], 'email': r[2] or '', 'role': r[3] or ''} for r in rows]

    if 'document_control' in kinds:
        from models.engagement_report import EngagementReport
        from models.user import User
        rows = (await db.execute(
            select(EngagementReport.version, EngagementReport.reference, EngagementReport.issued_at,
                   EngagementReport.label, User.full_name, User.username)
            .outerjoin(User, User.id == EngagementReport.issued_by)
            .where(EngagementReport.engagement_id == engagement.id, EngagementReport.issued_at.is_not(None))
            .order_by(EngagementReport.issued_at, EngagementReport.id)
        )).all()
        extras['reports'] = [{
            'version': r[0] or '', 'reference': r[1] or '',
            'date': r[2].strftime('%B %d, %Y').replace(' 0', ' ') if r[2] else '',
            'label': r[3] or '', 'issuer': r[4] or r[5] or '',
        } for r in rows]

    # The linked client, for the client.* variables in report text
    # (utils/reports/variables.py).
    client = None
    if getattr(engagement, 'client_id', None):
        from models.client import Client
        client = await db.get(Client, engagement.client_id)

    return {'content_items': content_items, 'extras': extras,
            'layout_settings': dict(getattr(layout, 'settings', None) or {}), 'client': client}
