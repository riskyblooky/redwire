"""What a layout's blocks need from the database beyond the findings, test
cases and cleanup artifacts every generator already takes
(docs/report-engine-weasyprint.md 9.2): the content library items its text
blocks link, the engagement's assets (scope_assets), its team (team), its
issued reports (document_control), the ATT&CK technique ids of its findings
and test cases (attack_coverage, detection_results, attack_narrative), its
attack chain (attack_narrative's timeline), the issued reports a retest
compares with and the state of their findings (retest_results), the
evidence attached to test cases (a test cases block printing evidence),
the attack chain with its entry points and its findings' severity
(fix_priorities, attack_narrative's attack path view), the layout's settings and the linked client (the
``client.*`` variables in report text).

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
        extras.update(await _document_control_inputs(db, engagement.id))

    if kinds & {'attack_coverage', 'detection_results', 'attack_narrative'}:
        extras['techniques'] = await _techniques(db, engagement.id)

    if 'attack_narrative' in kinds:
        from models.chain_link import ChainLink
        rows = (await db.execute(
            select(ChainLink.source_type, ChainLink.source_id, ChainLink.target_type, ChainLink.target_id)
            .where(ChainLink.engagement_id == engagement.id).order_by(ChainLink.created_at, ChainLink.id)
        )).all()
        extras['chain'] = [{'source_type': r[0], 'source_id': r[1], 'target_type': r[2], 'target_id': r[3]}
                           for r in rows]

    if 'retest_results' in kinds:
        extras['retest'] = await _retest_inputs(db, engagement.id)

    # Finding history (the "Previously reported as" line under a finding,
    # the previous findings block, history.* variables, the repeat
    # findings figure): this engagement's own links and verifications with
    # their snapshots, so the text is the same every time it is generated.
    extras['history'] = await history_inputs(db, engagement.id)

    # Test case evidence, when a test cases block prints it: test case id →
    # its evidence rows included in reports (the route loads test cases
    # without their evidence). The content model applies the marks.
    from utils.reports.content import testcase_evidence_wanted
    if testcase_evidence_wanted(specs):
        extras['testcase_evidence'] = await _testcase_evidence(db, engagement.id)

    if kinds & {'fix_priorities', 'attack_narrative'}:
        extras['attack_paths'] = await _attack_path_inputs(db, engagement.id)

    # The linked client, for the client.* variables in report text
    # (utils/reports/variables.py).
    client = None
    if getattr(engagement, 'client_id', None):
        from models.client import Client
        client = await db.get(Client, engagement.client_id)

    return {'content_items': content_items, 'extras': extras,
            'layout_settings': dict(getattr(layout, 'settings', None) or {}), 'client': client}


def _long(d) -> str:
    return d.strftime('%B %d, %Y').replace(' 0', ' ') if d else ''


async def _document_control_inputs(db: AsyncSession, engagement_id: str) -> dict:
    """The engagement's issued reports, oldest first (``reports``): version,
    reference, date, label, issuer, SHA-256, status (Draft / Final) and
    reviews ({name, verdict, date}: a draft's reviews, a final's approvals
    from the draft it followed); and ``draft_approvals``, the approvals of
    the latest issued version when it is a draft, which a final generated
    now follows. Plain data."""
    from datetime import datetime
    from models.engagement_report import ISSUE_DRAFT, EngagementReport
    from models.user import User
    from utils.report_review import reviews_of, status_label, tally
    rows = (await db.execute(
        select(EngagementReport, User.full_name, User.username)
        .outerjoin(User, User.id == EngagementReport.issued_by)
        .where(EngagementReport.engagement_id == engagement_id, EngagementReport.issued_at.is_not(None))
        .order_by(EngagementReport.issued_at, EngagementReport.id)
    )).all()
    drafts = [r for r, *_ in rows if r.issue_status == ISSUE_DRAFT]
    reviews = await reviews_of(db, [r.id for r in drafts])
    out = []
    for r, full_name, username in rows:
        if r.issue_status == ISSUE_DRAFT:
            revs = [{'name': (u.full_name or u.username) if u else 'Deleted user',
                     'verdict': 'Approved' if rv.status == 'APPROVED' else 'Changes requested',
                     'date': _long(rv.updated_at)}
                    for rv, u in reviews.get(r.id, []) if rv.reviewer_id not in {r.created_by, r.issued_by}]
        else:
            revs = []
            for a in r.approvals if isinstance(r.approvals, list) else []:
                if not isinstance(a, dict):
                    continue
                try:
                    at = datetime.fromisoformat(str(a.get('at'))) if a.get('at') else None
                except ValueError:
                    at = None
                revs.append({'name': str(a.get('name') or ''), 'verdict': 'Approved', 'date': _long(at)})
        out.append({
            'version': r.version or '', 'reference': r.reference or '', 'date': _long(r.issued_at),
            'label': r.label or '', 'issuer': full_name or username or '', 'sha256': r.file_sha256 or '',
            'status': status_label(r.issue_status), 'reviews': revs,
        })
    draft_approvals = []
    if rows and rows[-1][0].issue_status == ISSUE_DRAFT:
        last = rows[-1][0]
        approving, _ = tally(last, reviews.get(last.id, []))
        draft_approvals = [{'name': (u.full_name or u.username) if u else 'Deleted user',
                            'verdict': 'Approved', 'date': _long(rv.updated_at)} for rv, u in approving]
    return {'reports': out, 'draft_approvals': draft_approvals}


async def _testcase_evidence(db: AsyncSession, engagement_id: str) -> dict:
    """{test case id: [Evidence]} for the engagement's test cases, evidence
    marked for reports only, in upload order."""
    from models.evidence import Evidence
    from models.testcase import TestCase
    rows = (await db.execute(
        select(Evidence).join(TestCase, TestCase.id == Evidence.testcase_id)
        .where(TestCase.engagement_id == engagement_id, Evidence.include_in_report.is_(True))
        .order_by(Evidence.created_at, Evidence.id)
    )).scalars().all()
    out: dict = {}
    for e in rows:
        out.setdefault(e.testcase_id, []).append(e)
    return out


async def _attack_path_inputs(db: AsyncSession, engagement_id: str) -> dict:
    """What ``fix_priorities`` works the attack paths out from
    (``utils/reports/attack_paths.py``), plain data:

    - ``edges``: the chain links whose two ends still exist in the
      engagement, as (type, id) pairs;
    - ``entries``: chain nodes an attacker node points at (the attack
      graph's "attacks" edges into a test case or finding): where the
      attack started;
    - ``findings``: every finding on the chain, with its severity, number
      of affected assets and whether its status is one reports leave out
      (Withdrawn), for choosing between equally small sets of fixes. These
      reach the block only as data to compute with: a finding the report
      does not hold is never named (``blocks/fix_priorities.py``)."""
    from models.associations import FindingAsset
    from models.attacker_node import AttackerNode, AttackerNodeEdge
    from models.chain_link import ChainLink
    from models.finding import Finding
    from models.testcase import TestCase
    from models.vault import VaultItem
    from sqlalchemy import func
    from utils.status_roles import finding_statuses as _load_statuses

    links = (await db.execute(
        select(ChainLink.source_type, ChainLink.source_id, ChainLink.target_type, ChainLink.target_id)
        .where(ChainLink.engagement_id == engagement_id).order_by(ChainLink.created_at, ChainLink.id)
    )).all()
    ids = {'finding': set(), 'testcase': set(), 'vault_item': set()}
    for st, sid, tt, tid in links:
        if st in ids:
            ids[st].add(sid)
        if tt in ids:
            ids[tt].add(tid)
    exist: dict = {}
    for kind, model in (('finding', Finding), ('testcase', TestCase), ('vault_item', VaultItem)):
        want = ids[kind]
        exist[kind] = set((await db.execute(
            select(model.id).where(model.id.in_(list(want)), model.engagement_id == engagement_id)
        )).scalars().all()) if want else set()
    edges = [{'s': [st, sid], 't': [tt, tid]} for st, sid, tt, tid in links
             if sid in exist.get(st, ()) and tid in exist.get(tt, ()) and (st, sid) != (tt, tid)]

    entries = []
    for target in (await db.execute(
            select(AttackerNodeEdge.target_node_id).join(AttackerNode, AttackerNode.id == AttackerNodeEdge.attacker_node_id)
            .where(AttackerNode.engagement_id == engagement_id).order_by(AttackerNodeEdge.target_node_id)
    )).scalars().all():
        for kind in ('testcase', 'finding'):
            prefix = f'{kind}-'
            if str(target).startswith(prefix) and target[len(prefix):] in exist[kind]:
                entries.append([kind, target[len(prefix):]])

    findings: dict = {}
    if exist['finding']:
        statuses = await _load_statuses(db)
        excluded = set(statuses.excluded or ())
        n_assets = dict((await db.execute(
            select(FindingAsset.finding_id, func.count()).where(FindingAsset.finding_id.in_(list(exist['finding'])))
            .group_by(FindingAsset.finding_id))).all())
        for fid, sev, status in (await db.execute(
                select(Finding.id, Finding.severity, Finding.status).where(Finding.id.in_(list(exist['finding'])))
        )).all():
            findings[fid] = {'severity': str(getattr(sev, 'value', sev) or 'INFO').upper(),
                             'assets': int(n_assets.get(fid, 0)),
                             'excluded': str(getattr(status, 'value', status)) in excluded}
    return {'edges': edges, 'entries': entries, 'findings': findings}


async def _techniques(db: AsyncSession, engagement_id: str) -> dict:
    """ATT&CK technique ids by finding and by test case, for the whole
    engagement (the blocks look up only the records the document holds)."""
    from models.associations import FindingAttackTechnique, TestCaseAttackTechnique
    from models.finding import Finding
    from models.testcase import TestCase
    out: dict = {'finding': {}, 'testcase': {}}
    for key, assoc, owner, col in (
            ('finding', FindingAttackTechnique, Finding, FindingAttackTechnique.finding_id),
            ('testcase', TestCaseAttackTechnique, TestCase, TestCaseAttackTechnique.testcase_id)):
        rows = (await db.execute(
            select(col, assoc.technique_id).join(owner, owner.id == col)
            .where(owner.engagement_id == engagement_id).order_by(col, assoc.technique_id)
        )).all()
        for owner_id, tid in rows:
            out[key].setdefault(owner_id, []).append(tid)
    return out


async def history_inputs(db: AsyncSession, engagement_id: str) -> dict:
    """``{'links': {finding id: [row]}, 'verifications': [row]}``: the
    links of this engagement's findings to earlier findings and the
    verifications recorded here, each with the older finding's snapshot
    (``models/finding_history.py``). Plain data, oldest first."""
    from models.finding import Finding
    from models.finding_history import FindingLink, FindingVerification

    def snap(r) -> dict:
        key = r.previous_finding_id or f'snapshot:{r.id}'
        return {'previous': key, 'engagement_id': r.prev_engagement_id or f'snapshot:{r.prev_engagement_name or ""}',
                'engagement_name': r.prev_engagement_name or '', 'engagement_date': r.prev_engagement_date,
                'ref': r.prev_report_number or '', 'title': r.prev_title or '',
                'severity': (r.prev_severity or '').upper(),
                'classification_level': r.prev_classification_level,
                'classification_suffix': r.prev_classification_suffix}

    links: dict = {}
    for r in (await db.execute(
            select(FindingLink).join(Finding, Finding.id == FindingLink.finding_id)
            .where(Finding.engagement_id == engagement_id)
            .order_by(FindingLink.prev_engagement_date, FindingLink.created_at, FindingLink.id))).scalars().all():
        links.setdefault(r.finding_id, []).append(
            {**snap(r), 'relation': getattr(r.relation, 'value', r.relation), 'finding_id': r.finding_id})
    verifications = [{**snap(r), 'outcome': getattr(r.outcome, 'value', r.outcome)}
                     for r in (await db.execute(
                         select(FindingVerification).where(FindingVerification.engagement_id == engagement_id)
                         .order_by(FindingVerification.prev_engagement_date, FindingVerification.created_at,
                                   FindingVerification.id))).scalars().all()]
    return {'links': links, 'verifications': verifications}


async def _retest_inputs(db: AsyncSession, engagement_id: str) -> dict:
    """What a retest comparison needs (``blocks/retest_results.py``): the
    engagement's issued reports with the finding numbers they printed, and
    for every finding one of them printed its state now (status, severity,
    marking, each affected asset's remediation) and the status changes
    recorded since (``version_history``), to tell its status when a report
    was issued. Plain data."""
    from models.associations import FindingAsset
    from models.asset import Asset
    from models.engagement_report import EngagementReport
    from models.finding import Finding
    from models.version_history import VersionHistory

    reports = (await db.execute(
        select(EngagementReport.id, EngagementReport.label, EngagementReport.reference, EngagementReport.version,
               EngagementReport.issued_at, EngagementReport.finding_numbers, EngagementReport.layout_name,
               EngagementReport.settings)
        .where(EngagementReport.engagement_id == engagement_id, EngagementReport.issued_at.is_not(None))
        .order_by(EngagementReport.issued_at, EngagementReport.id)
    )).all()
    baselines = []
    ids: set = set()
    for r in reports:
        numbers = {}
        if isinstance(r.finding_numbers, dict):
            numbers = {str(k): int(v) for k, v in r.finding_numbers.items()
                       if isinstance(v, int) and not isinstance(v, bool) and v > 0}
        ids.update(numbers)
        baselines.append({'id': r.id, 'label': r.label or '', 'reference': r.reference or '',
                          'version': r.version or '', 'issued_at': r.issued_at, 'layout_name': r.layout_name or '',
                          'retest': isinstance(r.settings, dict) and r.settings.get('retest') is True,
                          'numbers': numbers})
    findings: dict = {}
    if ids:
        rows = (await db.execute(
            select(Finding.id, Finding.status, Finding.severity, Finding.classification_level,
                   Finding.classification_suffix, Finding.status_changed_at, Finding.created_at,
                   Finding.report_number)
            .where(Finding.engagement_id == engagement_id, Finding.id.in_(list(ids)))
        )).all()
        for r in rows:
            findings[r.id] = {'id': r.id, 'status': getattr(r.status, 'value', r.status),
                              'severity': str(getattr(r.severity, 'value', r.severity) or '').upper(),
                              'classification_level': r.classification_level,
                              'classification_suffix': r.classification_suffix,
                              'status_changed_at': r.status_changed_at, 'created_at': r.created_at,
                              'report_number': r.report_number, 'assets': [], 'status_changes': []}
        for fid, name, remediated, remediated_at in (await db.execute(
                select(FindingAsset.finding_id, Asset.name, FindingAsset.remediated, FindingAsset.remediated_at)
                .join(Asset, Asset.id == FindingAsset.asset_id)
                .where(FindingAsset.finding_id.in_(list(findings)))
                .order_by(FindingAsset.finding_id, Asset.name))).all():
            findings[fid]['assets'].append({'name': name or '', 'remediated': bool(remediated),
                                            'remediated_at': remediated_at})
        for fid, at, snapshot, changed in (await db.execute(
                select(VersionHistory.entity_id, VersionHistory.created_at, VersionHistory.snapshot,
                       VersionHistory.changed_fields)
                .where(VersionHistory.entity_type == 'finding', VersionHistory.entity_id.in_(list(findings)))
                .order_by(VersionHistory.entity_id, VersionHistory.created_at, VersionHistory.version))).all():
            if 'status' in (changed or []) and isinstance(snapshot, dict):
                findings[fid]['status_changes'].append({'at': at, 'before': snapshot.get('status')})
    return {'baselines': baselines, 'findings': findings}
