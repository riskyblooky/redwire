"""Engagement export → import is a round trip: every column of every
transferred table comes back (remapped where it is a reference), unless it
is listed in EXEMPT with the reason."""

from __future__ import annotations
import json
from datetime import datetime
from models.engagement import Engagement
from models.finding import Finding, Tag
from tests.transfer_factories import _seed, _rows


# Columns that legitimately differ after an import.
EXEMPT = {
    "*": {"id", "engagement_id", "created_by", "updated_by", "created_at", "updated_at"},
    "engagements": {"name"},                # gains " (imported)"
    "attack_graph_layouts": {"positions", "pinned_by", "pinned_at"},  # checked separately
    "vault_items": {"encryption_version", "file_path"},
    "evidence": {"filename", "file_path", "mime_type", "file_size"},
    "finding_assets": {"port_ids"},         # checked separately (remapped)
    "testcase_assets": {"port_ids"},
    "attacker_node_edges": {"target_node_id"},
    "chain_links": {"source_id", "target_id"},
}


def _plain(row, table) -> dict:
    skip = EXEMPT["*"] | EXEMPT.get(table, set())
    out = {}
    for c in row.__table__.columns:
        if c.key in skip or c.foreign_keys:
            continue
        v = getattr(row, c.key)
        out[c.key] = v.value if hasattr(v, "value") else v
    return out


async def test_export_import_round_trip(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.asset_port import AssetPort
    from models.testcase import TestCase
    from models.note import Note
    from models.vault import VaultItem
    from models.chain_link import ChainLink
    from models.finding_review import FindingReview
    from models.attacker_node import AttackerNode, AttackerNodeEdge
    from models.attack_graph_layout import AttackGraphLayout
    from models.report_layout import ReportLayout, ReportSection
    from models.engagement_phase import EngagementPhase
    from models.skill import EngagementSkill
    from models.associations import (
        EngagementTag, FindingAsset, FindingAttackTechnique, FindingTag, TestCaseAsset,
        TestCaseAttackTechnique, VaultItemAsset,
    )
    admin = await make_user(role="admin")
    author, reviewer = await make_user(), await make_user()
    old = await _seed(db_session, (author, reviewer))
    old_id = old.id
    db_session.expunge_all()
    authenticate_as(admin)

    exp = await client.get(f"/engagements/{old_id}/export")
    assert exp.status_code == 200, exp.text
    mapping = {reviewer.id: reviewer.id, author.id: author.id}
    imp = await client.post("/engagements/import", data={"user_mapping": json.dumps(mapping)},
                            files={"file": ("e.zip", exp.content, "application/zip")})
    assert imp.status_code == 201, imp.text
    new_id = imp.json()["id"]
    db = db_session

    # Plain columns of every engagement-owned table survive.
    per_engagement = [Engagement, Asset, Finding, TestCase, Note, VaultItem, AttackerNode,
                      ReportLayout, EngagementPhase, EngagementSkill, ChainLink]
    for model in per_engagement:
        key = "id" if model is Engagement else "engagement_id"
        before = sorted((_plain(r, model.__tablename__) for r in await _rows(db, model, **{key: old_id})), key=repr)
        after = sorted((_plain(r, model.__tablename__) for r in await _rows(db, model, **{key: new_id})), key=repr)
        assert after == before, model.__tablename__

    new = lambda model, **w: _rows(db, model, **w)  # noqa: E731
    [nf] = await new(Finding, engagement_id=new_id)
    [na] = await new(Asset, engagement_id=new_id)
    [nport] = await new(AssetPort, asset_id=na.id)
    tcs = {t.title: t for t in await new(TestCase, engagement_id=new_id)}
    notes = {n.title: n for n in await new(Note, engagement_id=new_id)}
    [nv] = await new(VaultItem, engagement_id=new_id)
    [natt] = await new(AttackerNode, engagement_id=new_id)

    # Hierarchies.
    assert tcs["child"].parent_id == tcs["parent"].id
    assert notes["child note"].parent_id == notes["parent note"].id

    # Port links point at the imported port, remediation keeps its author.
    [fa] = await new(FindingAsset, finding_id=nf.id)
    assert fa.port_ids == [nport.id] and fa.asset_id == na.id
    assert fa.remediated and fa.remediated_by == reviewer.id
    [tca] = await new(TestCaseAsset, testcase_id=tcs["child"].id)
    assert tca.port_ids == [nport.id]

    # Tags matched by (name, entity type).
    [ft] = await new(FindingTag, finding_id=nf.id)
    [et] = await new(EngagementTag, engagement_id=new_id)
    tags = {t.id: t.entity_type for t in await _rows(db, Tag)}
    assert tags[ft.tag_id] == "finding" and tags[et.tag_id] == "engagement"

    # ATT&CK, vault-asset, chain links, review.
    assert [r.technique_id for r in await new(FindingAttackTechnique, finding_id=nf.id)] == ["T1557.001"]
    assert [r.technique_id for r in await new(TestCaseAttackTechnique, testcase_id=tcs["child"].id)] == ["T1046"]
    assert [r.asset_id for r in await new(VaultItemAsset, vault_item_id=nv.id)] == [na.id]
    [cl] = await new(ChainLink, engagement_id=new_id)
    assert (cl.source_id, cl.target_id) == (tcs["child"].id, nf.id)
    assert [(r.reviewer_id, r.status) for r in await new(FindingReview, finding_id=nf.id)] == [(reviewer.id, "APPROVED")]

    # Attack graph: edge target and layout keys use the new graph ids.
    [edge] = await new(AttackerNodeEdge, attacker_node_id=natt.id)
    assert edge.target_node_id == f"testcase-{tcs['parent'].id}"
    [lay] = await new(AttackGraphLayout, engagement_id=new_id)
    assert lay.positions == {f"testcase-{tcs['parent'].id}": {"x": 1, "y": 2},
                                         f"attacker-{natt.id}": {"x": 3, "y": 4}}

    # Report section flags.
    [rl] = await new(ReportLayout, engagement_id=new_id)
    [sec] = await new(ReportSection, report_layout_id=rl.id)
    assert sec.page_break_before is True and sec.classification_level == "SECRET"


async def test_unmapped_reviewer_is_not_reattributed_to_importer(client, db_session, make_user, authenticate_as):
    from models.finding_review import FindingReview
    admin = await make_user(role="admin")
    author, reviewer = await make_user(), await make_user()
    old = await _seed(db_session, (author, reviewer))
    old_id = old.id
    db_session.expunge_all()
    authenticate_as(admin)
    exp = await client.get(f"/engagements/{old_id}/export")
    imp = await client.post("/engagements/import", files={"file": ("e.zip", exp.content, "application/zip")})
    assert imp.status_code == 201, imp.text
    [nf] = await _rows(db_session, Finding, engagement_id=imp.json()["id"])
    assert await _rows(db_session, FindingReview, finding_id=nf.id) == []


def test_import_coercion_rejects_wrong_types():
    from routers.engagements_transfer import _plain_fields
    from models.finding import Finding
    parse = lambda v: datetime.fromisoformat(v) if isinstance(v, str) else None  # noqa: E731
    got = _plain_fields(Finding, {
        "title": "t", "cvss_score": "9.8", "severity": "high", "status": "NOPE",
        "score_inputs": "not-a-dict", "custom_fields": {"a": 1}, "engagement_id": "x",
        "created_by": "someone", "id": "x",
    }, parse)
    assert got == {"title": "t", "severity": "HIGH", "custom_fields": {"a": 1}}


async def test_import_keeps_template_runbook_and_scan_import_links(client, db_session, make_user, authenticate_as):
    """Provenance survives a same-instance restore: template and runbook
    links are kept when the template / runbook exists here and the importer
    can see it (dropped otherwise), and scan-import links point at the
    engagement's imported copy of the scan import."""
    import uuid
    from models.asset import Asset
    from models.finding_template import FindingTemplate
    from models.runbook import Runbook, RunbookItem
    from models.scan_import import ScanImport
    from models.template_status import TemplateStatus
    from models.testcase import TestCase
    from models.testcase_template import TestCaseTemplate
    from tests.factories import _make_engagement, _make_finding

    admin, other = await make_user(role="admin"), await make_user()
    eng = await _make_engagement(db_session)
    pub = FindingTemplate(id=str(uuid.uuid4()), title="pub", description="d", status=TemplateStatus.PUBLISHED)
    # Someone else's draft: the importer can't see it.
    hidden = FindingTemplate(id=str(uuid.uuid4()), title="draft", description="d",
                             status=TemplateStatus.DRAFT, created_by=other.id)
    tct = TestCaseTemplate(id=str(uuid.uuid4()), title="t", category="web", description="d",
                           status=TemplateStatus.ARCHIVED)
    rb = Runbook(id=str(uuid.uuid4()), name="rb", status=TemplateStatus.PUBLISHED)
    db_session.add_all([pub, hidden, tct, rb])
    await db_session.flush()
    item = RunbookItem(id=str(uuid.uuid4()), runbook_id=rb.id, template_id=tct.id)
    scan = ScanImport(id=str(uuid.uuid4()), engagement_id=eng.id, source_tool="nmap")
    db_session.add_all([item, scan])
    await db_session.flush()
    await _make_finding(db_session, eng, title="from pub", source_template_id=pub.id, import_id=scan.id)
    await _make_finding(db_session, eng, title="from hidden", source_template_id=hidden.id)
    db_session.add(TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="tc", category="web", description="d",
                            source_template_id=tct.id, source_runbook_id=rb.id, source_runbook_item_id=item.id))
    db_session.add(Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="h", identifier="10.9.9.9",
                         asset_type="Server", import_id=scan.id))
    await db_session.commit()
    ids = dict(eng=eng.id, pub=pub.id, tct=tct.id, rb=rb.id, item=item.id, scan=scan.id)
    db_session.expunge_all()
    authenticate_as(admin)

    exp = await client.get(f"/engagements/{ids['eng']}/export")
    assert exp.status_code == 200, exp.text
    imp = await client.post("/engagements/import", files={"file": ("e.zip", exp.content, "application/zip")})
    assert imp.status_code == 201, imp.text
    new_id = imp.json()["id"]

    findings = {f.title: f for f in await _rows(db_session, Finding, engagement_id=new_id)}
    [new_scan] = await _rows(db_session, ScanImport, engagement_id=new_id)
    assert new_scan.id != ids["scan"]
    assert findings["from pub"].source_template_id == ids["pub"]
    assert findings["from pub"].import_id == new_scan.id
    assert findings["from hidden"].source_template_id is None
    [tc] = await _rows(db_session, TestCase, engagement_id=new_id)
    assert (tc.source_template_id, tc.source_runbook_id, tc.source_runbook_item_id) == (ids["tct"], ids["rb"], ids["item"])
    [asset] = await _rows(db_session, Asset, engagement_id=new_id)
    assert asset.import_id == new_scan.id
