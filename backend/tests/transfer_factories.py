"""Seed data for the engagement export / import tests: one engagement with a row of every kind the archive carries."""

from __future__ import annotations
import json
import uuid
from datetime import datetime
from sqlalchemy import select
from models.engagement import Engagement
from models.finding import Finding, Severity, Tag


async def _seed(db, users):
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
    from models.skill import EngagementSkill, Skill, SkillCategory
    from models.associations import (
        EngagementTag, FindingAsset, FindingAttackTechnique, FindingTag, TestCaseAsset,
        TestCaseAttackTechnique, VaultItemAsset,
    )
    author, reviewer = users
    u = lambda: str(uuid.uuid4())  # noqa: E731
    eng = Engagement(
        id=u(), name=f"RT {u()[:8]}", client_name="Acme", engagement_type="Red Team",
        default_classification_level="SECRET", default_classification_suffix="NOFORN",
        ceiling_classification_level="TOP SECRET", custom_fields={"cost_centre": "42"},
        allowed_score_models=["cvss31"], default_score_model="cvss31",
    )
    # The same tag name under two entity types (name-only lookup 500'd).
    ftag = Tag(id=u(), name=f"dup-{u()[:6]}", entity_type="finding", color="#ff0000")
    etag = Tag(id=u(), name=ftag.name, entity_type="engagement", color="#00ff00")
    asset = Asset(id=u(), engagement_id=eng.id, name="dc01", asset_type="Server", identifier="10.0.0.1",
                  custom_fields={"os": "win"})
    port = AssetPort(id=u(), asset_id=asset.id, port_number=445, protocol="TCP", state="OPEN", service_name="smb")
    finding = Finding(
        id=u(), engagement_id=eng.id, title="SMB signing", description="d", severity=Severity.HIGH,
        cvss_score=7.5, cvss_vector="CVSS:3.1/AV:N", score_model="cvss31", score_inputs={"av": "N"},
        classification_level="SECRET", classification_suffix="REL", custom_fields={"ticket": "T-1"},
        status="CLOSED", status_changed_at=datetime(2026, 1, 4), closed_at=datetime(2026, 1, 4),
        created_by=author.id,
    )
    parent = TestCase(id=u(), engagement_id=eng.id, title="parent", category="Recon", description="p",
                      classification_level="CUI", custom_fields={"k": 1})
    child = TestCase(id=u(), engagement_id=eng.id, parent_id=parent.id, title="child", category="Recon",
                     description="c", is_executed=True, executed_at=datetime(2026, 1, 3))
    note_p = Note(id=u(), engagement_id=eng.id, title="parent note", content="x")
    note_c = Note(id=u(), engagement_id=eng.id, parent_id=note_p.id, title="child note", content="y")
    vault = VaultItem(id=u(), engagement_id=eng.id, name="svc", item_type="password", username="svc", password="pw")
    attacker = AttackerNode(id=u(), engagement_id=eng.id, name="APT", point_of_presence="External")
    layout = ReportLayout(id=u(), engagement_id=eng.id, name="Main", is_default=True)
    cat = SkillCategory(id=u(), name=f"cat-{u()[:6]}")
    skill = Skill(id=u(), category_id=cat.id, name="AD")
    db.add_all([eng, ftag, etag, cat])
    await db.flush()
    db.add_all([asset, finding, parent, note_p, vault, attacker, layout, skill])
    await db.flush()
    db.add_all([port, child, note_c])
    await db.flush()
    db.add_all([
        EngagementTag(engagement_id=eng.id, tag_id=etag.id),
        FindingTag(finding_id=finding.id, tag_id=ftag.id),
        FindingAsset(finding_id=finding.id, asset_id=asset.id, port_ids=[port.id],
                     remediated=True, remediated_at=datetime(2026, 1, 2), remediated_by=reviewer.id),
        TestCaseAsset(testcase_id=child.id, asset_id=asset.id, port_ids=[port.id]),
        FindingAttackTechnique(finding_id=finding.id, technique_id="T1557.001"),
        TestCaseAttackTechnique(testcase_id=child.id, technique_id="T1046"),
        VaultItemAsset(vault_item_id=vault.id, asset_id=asset.id),
        ChainLink(id=u(), engagement_id=eng.id, source_type="testcase", source_id=child.id,
                  target_type="finding", target_id=finding.id, relation="led_to"),
        FindingReview(id=u(), finding_id=finding.id, reviewer_id=reviewer.id, status="APPROVED"),
        AttackerNodeEdge(id=u(), attacker_node_id=attacker.id, target_node_id=f"testcase-{parent.id}",
                         target_node_type="testcase"),
        AttackGraphLayout(id=u(), engagement_id=eng.id, name="Pinned", is_active=True,
                          positions={f"testcase-{parent.id}": {"x": 1, "y": 2},
                                                f"attacker-{attacker.id}": {"x": 3, "y": 4},
                                                "testcase-not-in-archive": {"x": 0, "y": 0}}),
        ReportSection(id=u(), report_layout_id=layout.id, section_type="text", title="Intro", content="hi",
                      sort_order=1, page_break_before=True, classification_level="SECRET"),
        EngagementPhase(id=u(), engagement_id=eng.id, phase_name="SCOPING", sort_order=1,
                        planned_start=datetime(2026, 2, 1)),
        EngagementSkill(id=u(), engagement_id=eng.id, skill_id=skill.id, min_level=3),
    ])
    await db.flush()
    return eng


async def _rows(db, model, **where):
    q = select(model)
    for k, v in where.items():
        q = q.where(getattr(model, k) == v)
    return (await db.execute(q)).scalars().all()


async def _export(client, eng_id):
    r = await client.get(f"/engagements/{eng_id}/export")
    assert r.status_code == 200, r.text
    return r.content


async def _import(client, blob, mapping=None):
    r = await client.post("/engagements/import", data={"user_mapping": json.dumps(mapping or {})},
                          files={"file": ("e.zip", blob, "application/zip")})
    assert r.status_code == 201, r.text
    return r.json()["id"]
