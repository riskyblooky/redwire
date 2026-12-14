"""Undo of a scanner import: what it created, and which of it can go.

Every asset, port and finding a scanner import creates carries the import's
id (``import_id``, see models/scan_import.py). An undo removes the ones
nobody has touched since and keeps the rest, each with a reason:

Findings are kept when they were
- edited (``updated_at`` more than ``_GRACE`` after ``created_at``, a
  version-history row, or any activity-log entry on the finding), or
- linked to anything: evidence, tags, test cases, vault items, cleanup
  artifacts, notes, intel items, infra items, peer reviews, ATT&CK
  techniques, a discussion thread, an attack-chain edge, a host marked
  remediated, or a host created after the finding (a later import or a
  user linked it).

Assets are kept when they were edited (as above), or are linked to test
cases, vault items, cleanup artifacts, notes, spray results, a discussion
thread or an attacker node, or to a finding this undo keeps (including a
finding the import only re-linked), or carry a port that this import didn't
add or that is kept. A kept asset keeps all its ports.

Ports the import added to an asset that already existed are removed when
untouched (``updated_at`` within ``_GRACE`` of ``created_at``) and not named
by a kept finding's or a test case's port list. The asset itself is never
deleted.

Every record also needs the permission its own delete needs: findings
``finding_delete`` (own) / ``finding_delete_any``, assets ``asset_delete`` /
``asset_delete_any``, a port on an existing asset ``asset_edit`` /
``asset_edit_any``. Without it the record is kept, and says so.

Nothing here commits or raises HTTPException; the router owns both.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

from sqlalchemy import delete as sa_delete, or_, and_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from auth.rbac import has_engagement_perm, owned_perm
from models.asset import Asset
from models.asset_port import AssetPort
from models.finding import Finding
from models.permission import Permission
from models.scan_import import ScanImport

# created_at and updated_at are stamped separately at insert, and an import
# of thousands of rows takes a while to flush; a change inside this window
# is the import itself.
_GRACE = timedelta(seconds=5)
_REASON_MAX = 255


@dataclass
class RecordDecision:
    kind: str                       # asset | port | finding
    id: str
    label: str
    owner_id: Optional[str] = None
    asset_id: Optional[str] = None
    asset_label: Optional[str] = None
    severity: Optional[str] = None
    reason: Optional[str] = None    # why it's kept; None = removable

    @property
    def removable(self) -> bool:
        return self.reason is None

    def keep(self, reason: str) -> None:
        if self.reason is None:
            self.reason = reason[:_REASON_MAX]

    def as_dict(self) -> dict:
        return {
            "kind": self.kind, "id": self.id, "label": self.label[:500],
            "asset_id": self.asset_id, "asset_label": (self.asset_label or None) and self.asset_label[:500],
            "severity": self.severity, "removable": self.removable, "reason": self.reason,
        }


@dataclass
class UndoPlan:
    findings: list[RecordDecision] = field(default_factory=list)
    assets: list[RecordDecision] = field(default_factory=list)
    ports: list[RecordDecision] = field(default_factory=list)   # ports on assets the import didn't create
    # Ports of assets the import created: they go (or stay) with the asset.
    asset_ports: list[RecordDecision] = field(default_factory=list)

    def all(self) -> list[RecordDecision]:
        return [*self.findings, *self.assets, *self.ports, *self.asset_ports]


def _edited(created_at, updated_at) -> bool:
    return bool(created_at and updated_at and updated_at - created_at > _GRACE)


async def _ids_with(db: AsyncSession, column, ids: list[str], *where) -> set[str]:
    """The subset of ``ids`` that appear in ``column`` (under ``where``)."""
    if not ids:
        return set()
    rows = await db.execute(select(column).where(column.in_(ids), *where).distinct())
    return {r[0] for r in rows.all()}


async def _activity_ids(db: AsyncSession, engagement_id: str, ids: list[str]) -> set[str]:
    from models.discussion import ActivityLog
    return await _ids_with(db, ActivityLog.resource_id, ids, ActivityLog.engagement_id == engagement_id)


async def _version_ids(db: AsyncSession, entity_type: str, ids: list[str]) -> set[str]:
    from models.version_history import VersionHistory
    return await _ids_with(db, VersionHistory.entity_id, ids, VersionHistory.entity_type == entity_type)


async def _thread_ids(db: AsyncSession, resource_types: list[str], ids: list[str]) -> set[str]:
    from models.discussion import Thread
    return await _ids_with(db, Thread.resource_id, ids, Thread.resource_type.in_(resource_types))


def _port_label(port: AssetPort) -> str:
    proto = getattr(port.protocol, "value", port.protocol)
    return f"{port.port_number}/{proto}"


async def _finding_links(db: AsyncSession, ids: list[str]) -> dict[str, str]:
    """finding id -> the first link that keeps it."""
    from models.associations import (
        CleanupArtifactFinding, FindingAsset, FindingAttackTechnique, FindingTag, FindingTestCase,
        InfraItemFinding, IntelItemFinding, NoteFinding, VaultItemFinding,
    )
    from models.chain_link import ChainLink
    from models.evidence import Evidence
    from models.finding_review import FindingReview

    out: dict[str, str] = {}

    def mark(found: set[str], reason: str) -> None:
        for i in found:
            out.setdefault(i, reason)

    checks = [
        (Evidence.finding_id, "has evidence"),
        (FindingTag.finding_id, "has tags"),
        (FindingTestCase.finding_id, "is linked to a test case"),
        (VaultItemFinding.finding_id, "is linked to a vault item"),
        (CleanupArtifactFinding.finding_id, "is linked to a cleanup artifact"),
        (NoteFinding.finding_id, "is linked to a note"),
        (IntelItemFinding.finding_id, "is linked to an intel item"),
        (InfraItemFinding.finding_id, "is linked to an infrastructure item"),
        (FindingReview.finding_id, "has peer reviews"),
        (FindingAttackTechnique.finding_id, "has ATT&CK techniques"),
    ]
    for column, reason in checks:
        mark(await _ids_with(db, column, ids), reason)
    mark(await _ids_with(db, FindingAsset.finding_id, ids, FindingAsset.remediated.is_(True)),
         "has a host marked remediated")
    mark(await _thread_ids(db, ["finding", "finding_remediation"], ids), "has a discussion thread")
    if ids:
        rows = await db.execute(select(ChainLink.source_id, ChainLink.target_id).where(or_(
            and_(ChainLink.source_type == "finding", ChainLink.source_id.in_(ids)),
            and_(ChainLink.target_type == "finding", ChainLink.target_id.in_(ids)),
        )))
        idset = set(ids)
        mark({x for row in rows.all() for x in row if x in idset}, "is in the attack chain")
    return out


async def _asset_links(db: AsyncSession, ids: list[str]) -> dict[str, str]:
    """asset id -> the first non-finding link that keeps it."""
    from models.associations import CleanupArtifactAsset, NoteAsset, TestCaseAsset, VaultItemAsset
    from models.attacker_node import AttackerNodeEdge
    from models.spray import SprayResult

    out: dict[str, str] = {}

    def mark(found: set[str], reason: str) -> None:
        for i in found:
            out.setdefault(i, reason)

    checks = [
        (TestCaseAsset.asset_id, "is linked to a test case"),
        (VaultItemAsset.asset_id, "is linked to a vault item"),
        (CleanupArtifactAsset.asset_id, "is linked to a cleanup artifact"),
        (NoteAsset.asset_id, "is linked to a note"),
        (SprayResult.asset_id, "has spray results"),
    ]
    for column, reason in checks:
        mark(await _ids_with(db, column, ids), reason)
    mark(await _thread_ids(db, ["asset"], ids), "has a discussion thread")
    if ids:
        node_ids = {f"asset-{i}": i for i in ids}
        rows = await db.execute(select(AttackerNodeEdge.target_node_id).where(
            AttackerNodeEdge.target_node_id.in_(list(node_ids))))
        mark({node_ids[r[0]] for r in rows.all()}, "is in the attack graph")
    return out


async def _referenced_port_ids(db: AsyncSession, asset_ids: list[str],
                               skip_findings: set[str]) -> set[str]:
    """Port ids named by a finding's (outside ``skip_findings``) or a test
    case's port list on these assets."""
    from models.associations import FindingAsset, TestCaseAsset
    if not asset_ids:
        return set()
    out: set[str] = set()
    rows = await db.execute(select(FindingAsset.finding_id, FindingAsset.port_ids).where(
        FindingAsset.asset_id.in_(asset_ids), FindingAsset.port_ids.isnot(None)))
    for finding_id, port_ids in rows.all():
        if finding_id not in skip_findings and isinstance(port_ids, list):
            out.update(p for p in port_ids if isinstance(p, str))
    rows = await db.execute(select(TestCaseAsset.port_ids).where(
        TestCaseAsset.asset_id.in_(asset_ids), TestCaseAsset.port_ids.isnot(None)))
    for (port_ids,) in rows.all():
        if isinstance(port_ids, list):
            out.update(p for p in port_ids if isinstance(p, str))
    return out


async def plan_undo(db: AsyncSession, scan: ScanImport, user) -> UndoPlan:
    """Decide, for every record ``scan`` created that still exists, whether
    an undo by ``user`` removes it. Reads only."""
    from models.associations import FindingAsset

    plan = UndoPlan()
    eng = scan.engagement_id
    perm_cache: dict = {}

    async def allowed(owner_id, own, any_) -> Optional[str]:
        """None when the user may act, else the missing permission's name."""
        perm = owned_perm(user, owner_id, own, any_)
        if perm not in perm_cache:
            perm_cache[perm] = await has_engagement_perm(user, eng, perm, db)
        return None if perm_cache[perm] else perm.value

    # ── Findings ─────────────────────────────────────────────────────────
    findings = (await db.execute(select(Finding).where(
        Finding.import_id == scan.id, Finding.engagement_id == eng).order_by(Finding.title))).scalars().all()
    fids = [f.id for f in findings]
    f_links = await _finding_links(db, fids)
    f_versions = await _version_ids(db, "finding", fids)
    f_activity = await _activity_ids(db, eng, fids)
    # A host linked that was created after the finding: a later import or a
    # user added it (the import itself only links hosts that exist by then).
    f_later_hosts: set[str] = set()
    if fids:
        f_later_hosts = {r[0] for r in (await db.execute(
            select(FindingAsset.finding_id).join(Asset, Asset.id == FindingAsset.asset_id)
            .join(Finding, Finding.id == FindingAsset.finding_id)
            .where(FindingAsset.finding_id.in_(fids), Asset.created_at > Finding.created_at + _GRACE)
            .distinct())).all()}
    for f in findings:
        d = RecordDecision("finding", f.id, f.title, owner_id=f.created_by,
                           severity=getattr(f.severity, "value", f.severity))
        if _edited(f.created_at, f.updated_at) or f.id in f_versions:
            d.keep("edited since the import")
        elif f.id in f_activity:
            d.keep("has activity since the import")
        elif f.id in f_links:
            d.keep(f_links[f.id])
        elif f.id in f_later_hosts:
            d.keep("is linked to a host added after the import")
        elif missing := await allowed(f.created_by, Permission.FINDING_DELETE, Permission.FINDING_DELETE_ANY):
            d.keep(f"you need the '{missing}' permission to delete it")
        plan.findings.append(d)
    removed_findings = {d.id for d in plan.findings if d.removable}

    # ── Ports (both on new and on existing assets) ──────────────────────
    port_rows = (await db.execute(
        select(AssetPort, Asset).join(Asset, Asset.id == AssetPort.asset_id)
        .where(AssetPort.import_id == scan.id, Asset.engagement_id == eng)
        .order_by(Asset.identifier, AssetPort.port_number))).all()
    asset_ids_with_ports = list({a.id for _, a in port_rows})
    referenced = await _referenced_port_ids(db, asset_ids_with_ports, removed_findings)
    ports_by_asset: dict[str, list[RecordDecision]] = {}
    for port, asset in port_rows:
        d = RecordDecision("port", port.id, _port_label(port), owner_id=asset.created_by,
                           asset_id=asset.id, asset_label=asset.identifier or asset.name)
        if _edited(port.created_at, port.updated_at):
            d.keep("edited since the import")
        elif port.id in referenced:
            d.keep("named by a finding or test case")
        if asset.import_id == scan.id:
            plan.asset_ports.append(d)
            ports_by_asset.setdefault(asset.id, []).append(d)
        else:
            if d.removable:
                if missing := await allowed(asset.created_by, Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY):
                    d.keep(f"you need the '{missing}' permission to edit its asset")
            plan.ports.append(d)

    # ── Assets ───────────────────────────────────────────────────────────
    assets = (await db.execute(select(Asset).where(
        Asset.import_id == scan.id, Asset.engagement_id == eng).order_by(Asset.identifier))).scalars().all()
    aids = [a.id for a in assets]
    a_links = await _asset_links(db, aids)
    a_versions = await _version_ids(db, "asset", aids)
    a_activity = await _activity_ids(db, eng, aids)
    foreign_ports: set[str] = set()
    kept_finding_links: set[str] = set()
    if aids:
        foreign_ports = {r[0] for r in (await db.execute(select(AssetPort.asset_id).where(
            AssetPort.asset_id.in_(aids),
            or_(AssetPort.import_id.is_(None), AssetPort.import_id != scan.id)).distinct())).all()}
        kept_finding_links = {r[0] for r in (await db.execute(select(FindingAsset.asset_id).where(
            FindingAsset.asset_id.in_(aids),
            FindingAsset.finding_id.notin_(removed_findings) if removed_findings else true()).distinct())).all()}
    for a in assets:
        d = RecordDecision("asset", a.id, a.identifier or a.name, owner_id=a.created_by)
        own_ports = ports_by_asset.get(a.id, [])
        if _edited(a.created_at, a.updated_at) or a.id in a_versions:
            d.keep("edited since the import")
        elif a.id in a_activity:
            d.keep("has activity since the import")
        elif a.id in a_links:
            d.keep(a_links[a.id])
        elif a.id in kept_finding_links:
            d.keep("is linked to a finding that stays")
        elif a.id in foreign_ports:
            d.keep("has ports added since the import")
        elif any(not p.removable for p in own_ports):
            d.keep("has a port that was edited or is named by a finding or test case")
        elif missing := await allowed(a.created_by, Permission.ASSET_DELETE, Permission.ASSET_DELETE_ANY):
            d.keep(f"you need the '{missing}' permission to delete it")
        if not d.removable:
            for p in own_ports:
                p.keep("its asset stays")
        plan.assets.append(d)
    return plan


async def execute_undo(db: AsyncSession, plan: UndoPlan) -> None:
    """Delete the removable records of ``plan``, with the sweeps their own
    delete routes do (threads, version history, chain edges, evidence
    objects). Does not commit."""
    from utils.chain_links import sweep_chain_links
    from utils.thread_cleanup import sweep_threads
    from utils.versioning import sweep_versions

    fids = [d.id for d in plan.findings if d.removable]
    aids = [d.id for d in plan.assets if d.removable]
    pids = [d.id for d in plan.ports if d.removable]

    if fids:
        from utils.storage_cleanup import finding_object_keys
        from utils.storage_tx import delete_after_commit
        await sweep_chain_links(db, "finding", fids)
        await sweep_threads(db, ["finding", "finding_remediation"], fids)
        await sweep_versions(db, "finding", fids)
        for fid in fids:
            for key in await finding_object_keys(db, fid):
                delete_after_commit(db, key)
        await db.execute(sa_delete(Finding).where(Finding.id.in_(fids)))
    if pids:
        await db.execute(sa_delete(AssetPort).where(AssetPort.id.in_(pids)))
    if aids:
        await sweep_threads(db, "asset", aids)
        await sweep_versions(db, "asset", aids)
        # Ports and finding links go with the asset (ON DELETE CASCADE).
        await db.execute(sa_delete(Asset).where(Asset.id.in_(aids)))


def summary(plan: UndoPlan) -> str:
    def n(items, word):
        c = sum(1 for d in items if d.removable)
        return f"{c} {word}{'' if c == 1 else 's'}" if c else None
    removed = [n(plan.findings, "finding"), n(plan.assets, "asset"),
               n([*plan.ports, *(p for p in plan.asset_ports)], "port")]
    kept = sum(1 for d in plan.all() if not d.removable)
    parts = ", ".join(p for p in removed if p) or "nothing"
    return f"Removed {parts}" + (f"; kept {kept} record{'' if kept == 1 else 's'}" if kept else "")

