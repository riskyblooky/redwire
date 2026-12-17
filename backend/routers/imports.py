"""
routers/imports.py — Scanner Import Router

Two-step import flow:
  1. POST /imports/preview  → dry-run parse, returns preview data (no DB writes)
  2. POST /imports/commit   → creates assets + findings in the target engagement
"""

from fastapi import APIRouter, Depends, HTTPException, status, UploadFile, File, Form, Response
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select
from typing import Optional
from database import get_db
from models.user import User
from models.permission import Permission
from auth.rbac import has_engagement_perm, require_engagement_perm, permission_denied
from models.asset import Asset
from utils.asset_types import canonical_name, configured_asset_types
from models.asset_port import AssetPort, PortProtocol, PortState
from models.finding import Finding, Severity
from models.associations import FindingAsset
from auth.dependencies import get_current_user
from schemas.imports import (
    PreviewResponse, PreviewAsset, PreviewFinding, PreviewPort,
    CommitResponse, ScanImportResponse, ImportRecordsResponse, ImportUndoResponse,
)
from models.scan_import import ScanImport
from utils.parsers import detect_and_parse, ParsedImportData, render_instances
from utils.asset_identity import identifier_key, load_assets_by_key, normalize_identifier
from utils.collaboration import create_activity_log
from utils.uploads import read_upload_capped, scanner_import_max_bytes
from utils import status_roles
from utils.record_lifecycle import set_finding_status
import logging
import uuid

logger = logging.getLogger(__name__)


from schemas.user_ref import user_ref

router = APIRouter(prefix="/imports", tags=["imports"])


# ─── Helpers ──────────────────────────────────────────────────────────────────

_SEVERITY_ENUM = {
    "CRITICAL": Severity.CRITICAL,
    "HIGH": Severity.HIGH,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
    "INFO": Severity.INFO,
}


def _fit_asset_type(value: str) -> str:
    """A parsed asset type, cut to the assets.asset_type column. Parsers take
    it from the scan file, so it can be any length; preview and commit use
    the same cut, so the preview shows what will be stored."""
    from models.asset import Asset
    limit = Asset.__table__.c.asset_type.type.length
    return (value or "").strip()[:limit]


def _parsed_to_preview(
    parsed: ParsedImportData,
    existing_identifiers: set[str],
    existing_titles: set[str],
    existing_ports: Optional[dict[str, set[tuple[int, str]]]] = None,
    existing_links: Optional[dict[str, set[str]]] = None,
) -> PreviewResponse:
    """Convert ParsedImportData to API preview response with dedup flags.
    ``existing_ports`` (identifier key -> {(port, protocol)}) and
    ``existing_links`` (lower-cased finding title -> identifier keys of its
    hosts) say what a duplicate will do: ports it adds to the existing
    asset, hosts it links the existing finding to."""
    existing_ports = existing_ports or {}
    existing_links = existing_links or {}
    preview_assets = []
    for i, a in enumerate(parsed.assets):
        key = identifier_key(a.identifier)
        is_dup = key in existing_identifiers
        known_ports = existing_ports.get(key, set())
        port_keys = {(p.port_number, "UDP" if p.protocol == "UDP" else "TCP") for p in a.ports}
        preview_assets.append(PreviewAsset(
            index=i,
            name=a.name,
            asset_type=_fit_asset_type(a.asset_type),
            identifier=a.identifier,
            description=a.description,
            ports=[PreviewPort(
                port_number=p.port_number,
                protocol=p.protocol,
                service_name=p.service_name,
                state=p.state,
                version=p.version,
            ) for p in a.ports],
            is_duplicate=is_dup,
            new_port_count=len(port_keys - known_ports) if is_dup else 0,
            known_port_count=len(port_keys & known_ports) if is_dup else 0,
        ))

    preview_findings = []
    for i, f in enumerate(parsed.findings):
        hosts = [parsed.assets[j].identifier for j in f.affected_asset_indices if 0 <= j < len(parsed.assets)]
        is_dup = f.title.lower() in existing_titles
        linked = existing_links.get(f.title.lower(), set())
        preview_findings.append(PreviewFinding(
            index=i,
            title=f.title,
            severity=f.severity,
            description=f.description,
            impact=f.impact,
            mitigations=f.mitigations,
            references=f.references,
            cvss_score=f.cvss_score,
            cvss_vector=f.cvss_vector,
            category=f.category,
            affected_asset_count=len(f.affected_asset_indices),
            affected_assets=hosts[:200],
            is_duplicate=is_dup,
            new_asset_link_count=len({identifier_key(h) for h in hosts} - linked) if is_dup else 0,
        ))

    return PreviewResponse(
        source_tool=parsed.source_tool,
        assets=preview_assets,
        findings=preview_findings,
        warnings=parsed.warnings,
        metadata=parsed.raw_metadata,
    )


async def _start_scan_record(db: AsyncSession, parsed: ParsedImportData, filename: str,
                             engagement_id: str, current_user: User) -> Optional[ScanImport]:
    """Insert the scan-import record (command + scan metadata, so they can be
    revisited in the scans menu) ahead of the import's rows, which carry its
    id. Counts are filled in by the caller. Best effort: on failure the
    SAVEPOINT rolls back the record alone and None is returned. (A failed
    insert used to leave the session failed, so the raw-file attachment
    broke and the import returned a 500.)"""
    meta = parsed.raw_metadata or {}

    def _as_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    def _as_float(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    hosts_total = meta.get("hosts_total")
    if hosts_total is None:
        hosts_total = meta.get("total_hosts")
    try:
        scan = ScanImport(
            id=str(uuid.uuid4()),
            engagement_id=engagement_id,
            source_tool=parsed.source_tool,
            source_format=meta.get("format") or None,
            filename=filename,
            command=(meta.get("args") or meta.get("command") or None),  # nxc stores "command"
            scanner=(meta.get("scanner") or None),
            scanner_version=(meta.get("version") or None),
            started_at=(meta.get("start") or None),
            finished_at=(meta.get("finished") or None),
            elapsed_seconds=_as_float(meta.get("elapsed")),
            summary=(meta.get("summary") or None),
            hosts_total=_as_int(hosts_total),
            hosts_up=_as_int(meta.get("hosts_up")),
            hosts_down=_as_int(meta.get("hosts_down")),
            created_by=current_user.id,
        )
        async with db.begin_nested():
            db.add(scan)
        return scan
    except Exception:
        logger.exception("Saving the scan-import record failed (the import goes ahead without it)")
        return None


async def _check_import_permission(current_user: User, engagement_id: str, db: AsyncSession):
    """Ensure the user can import (i.e. has asset_create access)."""
    # Write gate: READ_ONLY_ADMIN views everything but only writes with an explicit grant.
    await require_engagement_perm(current_user, engagement_id, Permission.ASSET_CREATE, db, action="import scans")


# ─── Preview Endpoint ────────────────────────────────────────────────────────

@router.post("/preview", response_model=PreviewResponse)
async def preview_import(
    file: UploadFile = File(...),
    engagement_id: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Dry-run parse of a scanner output file.
    Returns parsed assets and findings with duplicate indicators.
    No database writes.
    """
    # If the caller scopes the preview to a specific engagement, they
    # need permission on that engagement — otherwise the response leaks
    # the foreign engagement's asset identifiers and finding titles via
    # the dedup pass below (RDW-100, follow-up to GHSA-ghw9-87v2-9453).
    # When no engagement_id is supplied, the parse is still gated to
    # authenticated callers and writes no DB rows; the underlying
    # XML-bomb risk it ran against is closed by defusedxml.
    if engagement_id:
        await _check_import_permission(current_user, engagement_id, db)

    max_bytes = scanner_import_max_bytes()
    content = await read_upload_capped(
        file,
        max_bytes,
        detail=f"Scanner import file too large. Maximum {max_bytes} bytes "
               "(override with SCANNER_IMPORT_MAX_BYTES).",
    )
    filename = file.filename or "unknown"

    try:
        parsed = detect_and_parse(content, filename)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception:
        # A parser crash: its text can carry library internals, so it's logged.
        logger.warning("Scanner import of %r failed to parse", filename, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Couldn't parse the file as a supported scanner export (Nmap XML, Nessus, Burp, ...).",
        )

    # Get existing identifiers/titles for dedup check
    existing_identifiers: set[str] = set()
    existing_titles: set[str] = set()

    existing_ports: dict[str, set[tuple[int, str]]] = {}
    existing_links: dict[str, set[str]] = {}

    if engagement_id:
        # Existing assets and their ports
        asset_result = await db.execute(
            select(Asset.identifier, AssetPort.port_number, AssetPort.protocol)
            .outerjoin(AssetPort, AssetPort.asset_id == Asset.id)
            .where(Asset.engagement_id == engagement_id)
        )
        for ident, port_number, protocol in asset_result.all():
            if not ident:
                continue
            key = identifier_key(ident)
            existing_identifiers.add(key)
            if port_number is not None:
                existing_ports.setdefault(key, set()).add((port_number, getattr(protocol, "value", protocol)))

        # Existing findings
        finding_result = await db.execute(
            select(Finding.title).where(Finding.engagement_id == engagement_id)
        )
        existing_titles = {
            row[0].lower() for row in finding_result.all() if row[0]
        }
        # ... and the hosts each is linked to
        link_result = await db.execute(
            select(Finding.title, Asset.identifier)
            .join(FindingAsset, FindingAsset.finding_id == Finding.id)
            .join(Asset, Asset.id == FindingAsset.asset_id)
            .where(Finding.engagement_id == engagement_id)
        )
        for title, ident in link_result.all():
            if title and ident:
                existing_links.setdefault(title.lower(), set()).add(identifier_key(ident))

    return _parsed_to_preview(parsed, existing_identifiers, existing_titles, existing_ports, existing_links)


# ─── Commit Endpoint ─────────────────────────────────────────────────────────

@router.post("/commit", response_model=CommitResponse)
async def commit_import(
    file: UploadFile = File(...),
    engagement_id: str = Form(...),
    import_assets: bool = Form(True),
    import_findings: bool = Form(True),
    asset_indices: Optional[str] = Form(None),      # JSON array string
    finding_indices: Optional[str] = Form(None),     # JSON array string
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Commit parsed scanner output to the database.
    Creates assets, ports, findings, and finding→asset links.
    """
    import json as json_mod

    await _check_import_permission(current_user, engagement_id, db)

    max_bytes = scanner_import_max_bytes()
    content = await read_upload_capped(
        file,
        max_bytes,
        detail=f"Scanner import file too large. Maximum {max_bytes} bytes "
               "(override with SCANNER_IMPORT_MAX_BYTES).",
    )
    filename = file.filename or "unknown"

    try:
        parsed = detect_and_parse(content, filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.warning("Scanner import of %r failed to parse", filename, exc_info=True)
        raise HTTPException(status_code=400, detail="Couldn't parse the file as a supported scanner export (Nmap XML, Nessus, Burp, ...).")

    # Parse optional index filters
    selected_asset_idx: set[int] | None = None
    selected_finding_idx: set[int] | None = None

    if asset_indices:
        try:
            selected_asset_idx = set(json_mod.loads(asset_indices))
        except (json_mod.JSONDecodeError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid asset_indices format.")

    if finding_indices:
        try:
            selected_finding_idx = set(json_mod.loads(finding_indices))
        except (json_mod.JSONDecodeError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid finding_indices format.")

    # Get existing assets for dedup
    existing_assets = await load_assets_by_key(db, engagement_id, with_ports=True)

    # Existing findings by title, for dedup. A re-import of a known finding
    # still links it to any hosts it's newly seen on.
    existing_finding_result = await db.execute(
        select(Finding).where(Finding.engagement_id == engagement_id).options(selectinload(Finding.assets))
    )
    existing_findings: dict[str, Finding] = {}
    for f in existing_finding_result.scalars().all():
        if f.title:
            existing_findings.setdefault(f.title.lower(), f)

    result = CommitResponse()

    # The scan-import record goes in first, so every asset, port and finding
    # below can carry its id (provenance, and what an undo removes). Best
    # effort: a failure leaves import_id None and the import goes ahead.
    scan = await _start_scan_record(db, parsed, filename, engagement_id, current_user)
    import_id = scan.id if scan is not None else None

    # ── Phase 1: Create Assets ───────────────────────────────────────────
    # Maps parsed asset index → database Asset object
    asset_map: dict[int, Asset] = {}

    if import_assets:
        type_names = await configured_asset_types(db)
        # (port, protocol) keys per asset identifier for this whole batch.
        # Ports added here go in by asset_id and never show up in
        # Asset.ports, so a second parsed asset with the same identifier
        # (Burp vhosts on one IP, a host listed twice) would re-insert them
        # and hit the asset_ports unique constraint.
        port_keys: dict[str, dict] = {
            ident: {(p.port_number, p.protocol): p for p in a.ports}
            for ident, a in existing_assets.items()
        }

        def add_ports(db_asset: Asset, identifier_lower: str, ports) -> None:
            seen = port_keys.setdefault(identifier_lower, {})
            for p in ports:
                proto = PortProtocol.UDP if p.protocol == "UDP" else PortProtocol.TCP
                state = PortState.OPEN
                if p.state == "CLOSED":
                    state = PortState.CLOSED
                elif p.state == "FILTERED":
                    state = PortState.FILTERED
                known = seen.get((p.port_number, proto))
                if known is not None:
                    # A newer scan of a known port: take what it observed,
                    # without blanking details it didn't report.
                    known.state = state
                    known.service_name = p.service_name or known.service_name
                    known.version = p.version or known.version
                    continue
                port = AssetPort(
                    id=str(uuid.uuid4()),
                    asset_id=db_asset.id,
                    port_number=p.port_number,
                    protocol=proto,
                    service_name=p.service_name,
                    state=state,
                    version=p.version,
                    import_id=import_id,
                )
                db.add(port)
                seen[(p.port_number, proto)] = port
                result.ports_added += 1

        for i, parsed_asset in enumerate(parsed.assets):
            if selected_asset_idx is not None and i not in selected_asset_idx:
                continue

            identifier_lower = identifier_key(parsed_asset.identifier)

            if identifier_lower in existing_assets:
                # Asset exists (in the engagement or earlier in this file) — merge ports
                db_asset = existing_assets[identifier_lower]
                asset_map[i] = db_asset
                add_ports(db_asset, identifier_lower, parsed_asset.ports)
                if parsed.source_tool in ("nmap", "httpx", "nxc"):
                    db_asset.is_scanned = True
                result.assets_skipped += 1
            else:
                # Create new asset
                # Port/service discovery tools mark the asset as scanned.
                is_port_scan = parsed.source_tool in ("nmap", "httpx", "nxc")
                db_asset = Asset(
                    id=str(uuid.uuid4()),
                    engagement_id=engagement_id,
                    name=parsed_asset.name,
                    asset_type=canonical_name(parsed_asset.asset_type, type_names) or _fit_asset_type(parsed_asset.asset_type),
                    identifier=normalize_identifier(parsed_asset.identifier),
                    description=parsed_asset.description,
                    is_scanned=is_port_scan,
                    created_by=current_user.id,
                    import_id=import_id,
                )
                db.add(db_asset)
                add_ports(db_asset, identifier_lower, parsed_asset.ports)

                existing_assets[identifier_lower] = db_asset
                asset_map[i] = db_asset
                result.assets_created += 1
    else:
        # Even if not importing assets, map existing ones for finding links
        for i, parsed_asset in enumerate(parsed.assets):
            identifier_lower = identifier_key(parsed_asset.identifier)
            if identifier_lower in existing_assets:
                asset_map[i] = existing_assets[identifier_lower]

    # Flush to get asset IDs
    await db.flush()

    # ── Phase 2: Create Findings ─────────────────────────────────────────
    if import_findings:
        asset_labels = {i: a.identifier for i, a in enumerate(parsed.assets)}
        import_statuses = await status_roles.finding_statuses(db)
        initial_status = import_statuses.initial
        for i, parsed_finding in enumerate(parsed.findings):
            if selected_finding_idx is not None and i not in selected_finding_idx:
                continue

            # Dedup by title; a known finding picks up hosts it's new on.
            known = existing_findings.get(parsed_finding.title.lower())
            if known is not None:
                new_idx = set()
                for asset_idx in parsed_finding.affected_asset_indices:
                    asset = asset_map.get(asset_idx)
                    if asset is not None and asset not in known.assets:
                        known.assets.append(asset)
                        new_idx.add(asset_idx)
                        result.finding_asset_links += 1
                # The evidence for hosts it's new on goes with them.
                added = render_instances(
                    [x for x in parsed_finding.instances if x.asset_index in new_idx], asset_labels)
                if added:
                    known.technical_details = "\n\n".join(p for p in (known.technical_details, added) if p)
                result.findings_skipped += 1
                continue

            sev = _SEVERITY_ENUM.get(parsed_finding.severity, Severity.INFO)

            # Clamp CVSS
            cvss = parsed_finding.cvss_score
            if cvss is not None:
                cvss = max(0.0, min(10.0, cvss))

            db_finding = Finding(
                id=str(uuid.uuid4()),
                engagement_id=engagement_id,
                title=parsed_finding.title,
                category=parsed_finding.category,
                description=parsed_finding.description or f"Imported from {parsed.source_tool}",
                severity=sev,
                status=initial_status,
                cvss_score=cvss,
                cvss_vector=parsed_finding.cvss_vector,
                impact=parsed_finding.impact,
                mitigations=parsed_finding.mitigations,
                references=parsed_finding.references,
                # Per-host evidence (port / location and the scanner's output
                # for each host); the parser merged the hosts into one finding.
                technical_details=render_instances(parsed_finding.instances, asset_labels) or None,
                created_by=current_user.id,
                import_id=import_id,
            )
            set_finding_status(db_finding, initial_status, import_statuses, is_new=True)
            db.add(db_finding)

            # Link finding to assets
            for asset_idx in parsed_finding.affected_asset_indices:
                if asset_idx in asset_map:
                    db_finding.assets.append(asset_map[asset_idx])
                    result.finding_asset_links += 1

            existing_findings[parsed_finding.title.lower()] = db_finding
            result.findings_created += 1

    if scan is not None:
        scan.assets_created = result.assets_created
        scan.assets_merged = result.assets_skipped
        scan.findings_created = result.findings_created
        scan.ports_added = result.ports_added
    await db.commit()
    result.scan_import_id = import_id

    # Log activity
    source = parsed.source_tool.upper()
    details_parts = []
    if result.assets_created:
        details_parts.append(f"{result.assets_created} assets created")
    if result.assets_skipped:
        details_parts.append(f"{result.assets_skipped} assets merged")
    if result.findings_created:
        details_parts.append(f"{result.findings_created} findings created")
    if result.findings_skipped:
        details_parts.append(f"{result.findings_skipped} findings skipped (duplicates)")
    if result.ports_added:
        details_parts.append(f"{result.ports_added} ports added")

    try:
        await create_activity_log(
            db,
            engagement_id=engagement_id,
            user_id=current_user.id,
            action="imported_scan",
            resource_type="import",
            resource_id=import_id or "",
            resource_name=f"{source} Import",
            details=f"Imported {source} scan: {', '.join(details_parts)}",
        )
    except Exception:  # Don't fail the import if activity logging fails
        logger.exception("Activity log for a scan import failed")

    # Retain the raw scan file as an engagement attachment (best-effort, excluded
    # from the report). The original file is preserved for the record alongside
    # the parsed assets/findings.
    from utils.attachments import save_bytes_as_evidence
    await save_bytes_as_evidence(
        db,
        engagement_id=engagement_id,
        content=content,
        original_filename=filename,
        user_id=current_user.id,
        description=f"{source} scan source file (auto-saved on import)",
        include_in_report=False,
    )

    return result


@router.get("/scans", response_model=Page[ScanImportResponse])
async def list_scan_imports(
    engagement_id: str,
    response: Response,
    page: listing.ListParams = Depends(listing.list_params(default_limit=50, max_limit=200)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Past scanner imports of an engagement (most recent first, 50 at a
    time by default), with the command line + scan metadata captured at
    import time. The total is in ``X-Total-Count``. ``q`` searches file
    name, tool, scanner and command. Sort by ``created_at`` or
    ``source_tool``."""
    # A read: ASSET_VIEW (read-only admins included), not the import write gate.
    if not await has_engagement_perm(current_user, engagement_id, Permission.ASSET_VIEW, db):
        raise permission_denied(Permission.ASSET_VIEW, "view this engagement's scan imports")

    filters = [ScanImport.engagement_id == engagement_id]
    cols = [ScanImport.filename, ScanImport.source_tool, ScanImport.scanner, ScanImport.command]
    if page.q:
        filters.append(listing.search_clause(page.q, cols))
    sortable = {"created_at": ScanImport.created_at, "source_tool": ScanImport.source_tool}
    rank = listing.search_rank(page.q, cols[:1]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=ScanImport.id, rank=rank)
    rows = await listing.count_and_page(
        db, response,
        select(ScanImport, User).outerjoin(User, ScanImport.created_by == User.id)
        .where(*filters),
        page, count_from=ScanImport, filters=filters, order=order)

    undoers = {}
    undoer_ids = {scan.undone_by for scan, _ in rows if scan.undone_by}
    if undoer_ids:
        undoers = {u.id: u for u in (await db.execute(select(User).where(User.id.in_(undoer_ids)))).scalars()}
    out = []
    for scan, creator in rows:
        d = ScanImportResponse.model_validate(scan).model_dump()
        d.update(user_ref("created_by", creator, scan.created_by))
        d.update(user_ref("undone_by", undoers.get(scan.undone_by), scan.undone_by))
        out.append(d)
    return listing.page(out, page)


# ─── Provenance and undo ─────────────────────────────────────────────────────

async def _scan_for(scan_import_id: str, current_user: User, db: AsyncSession, *, lock: bool = False) -> ScanImport:
    """The scan import, 404 when missing; reading it needs ASSET_VIEW on its
    engagement (as the scan list)."""
    q = select(ScanImport).where(ScanImport.id == scan_import_id)
    if lock:
        q = q.with_for_update()
    scan = (await db.execute(q)).scalar_one_or_none()
    if scan is None:
        raise HTTPException(status_code=404, detail="Scan import not found")
    if not await has_engagement_perm(current_user, scan.engagement_id, Permission.ASSET_VIEW, db):
        raise permission_denied(Permission.ASSET_VIEW, "view this engagement's scan imports")
    return scan


@router.get("/scans/{scan_import_id}/records", response_model=ImportRecordsResponse)
async def list_import_records(
    scan_import_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The assets, ports and findings this import created that still exist,
    each with whether an undo by the caller would remove it now and, if
    not, why (see utils/import_undo.py). Ports the import added to an asset
    that already existed are listed with that asset. Findings are listed
    only with finding_view."""
    from utils.import_undo import plan_undo
    scan = await _scan_for(scan_import_id, current_user, db)
    plan = await plan_undo(db, scan, current_user)
    can_see_findings = await has_engagement_perm(current_user, scan.engagement_id, Permission.FINDING_VIEW, db)
    records = [d.as_dict() for d in plan.all() if can_see_findings or d.kind != "finding"]
    return ImportRecordsResponse(scan_import_id=scan.id, undone_at=scan.undone_at, records=records)


@router.post("/scans/{scan_import_id}/undo", response_model=ImportUndoResponse)
async def undo_import(
    scan_import_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove what this import created that nobody has touched since, and
    say what was kept and why. Each record needs the permission its own
    delete needs (finding_delete / _any, asset_delete / _any, asset_edit /
    _any for a port on an asset that already existed); without it the
    record is kept. Needs at least one of those to start. Runs once it
    has removed something: a second undo changes nothing and says so. An
    undo that removed nothing (every record kept) isn't used up, so it can
    be retried, e.g. by someone allowed to delete what was kept. Finding
    records are listed only with finding_view."""
    from datetime import datetime
    from utils.import_undo import execute_undo, plan_undo, summary

    scan = await _scan_for(scan_import_id, current_user, db, lock=True)
    deleters = (Permission.FINDING_DELETE, Permission.FINDING_DELETE_ANY, Permission.ASSET_DELETE,
                Permission.ASSET_DELETE_ANY, Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY)
    if not any([await has_engagement_perm(current_user, scan.engagement_id, p, db) for p in deleters]):
        raise permission_denied(Permission.ASSET_DELETE, "undo this import")

    if scan.undone_at is not None:
        # The row lock goes when the request's session closes.
        return ImportUndoResponse(
            scan_import_id=scan_import_id, already_undone=True,
            message=f"This import was already undone on {scan.undone_at:%Y-%m-%d %H:%M} UTC; nothing changed.",
        )

    plan = await plan_undo(db, scan, current_user)
    if not plan.all():
        return ImportUndoResponse(
            scan_import_id=scan_import_id,
            message="Nothing to undo: none of the records this import created remain"
                    " (or it ran before imports recorded what they created).",
        )

    can_see_findings = await has_engagement_perm(current_user, scan.engagement_id, Permission.FINDING_VIEW, db)
    visible = [d for d in plan.all() if can_see_findings or d.kind != "finding"]
    if not any(d.removable for d in plan.all()):
        # Nothing would be removed: leave the undo unused (retryable).
        return ImportUndoResponse(
            scan_import_id=scan_import_id,
            message=summary(plan) + ". The undo wasn't used up; it can be run again.",
            kept=[d.as_dict() for d in visible],
        )

    await execute_undo(db, plan)
    scan.undone_at = datetime.utcnow()
    scan.undone_by = current_user.id
    engagement_id, label = scan.engagement_id, f"{scan.source_tool.upper()} Import"
    message = summary(plan) + "."
    await db.commit()

    removed = [d.as_dict() for d in visible if d.removable]
    kept = [d.as_dict() for d in visible if not d.removable]
    # The activity log names what went (any finding removed here was the
    # caller's to delete, so they could see it).
    names = ", ".join(d.label for d in plan.all() if d.removable and d.kind != "port")
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="undid_import",
        resource_type="import",
        resource_id=scan_import_id,
        resource_name=label,
        details=f"Undid {label.lower()}: {message}" + (f" Removed: {names[:1500]}" if names else ""),
    )
    return ImportUndoResponse(scan_import_id=scan_import_id, message=message, removed=removed, kept=kept)
