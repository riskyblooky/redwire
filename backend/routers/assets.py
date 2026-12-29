import asyncio
from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Form, Header, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.loaders import load, options
from typing import List, Optional
from datetime import date, datetime
from utils import listing
from database import get_db
from models.user import User
from models.asset import Asset
from models.asset_port import AssetPort, PortProtocol, PortState
from schemas.asset import AssetCreate, AssetUpdate, AssetResponse, AssetPortCreate, AssetPortUpdate, AssetPortResponse, AssetImportResult
from utils.uploads import content_disposition_attachment
from utils.link_visibility import hide_unviewable_links, linked_record_view
from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm, require_owned_perm, scope_filter
from models.permission import Permission
import logging
import os
import uuid
import io
import csv
from utils.collaboration import create_activity_log, build_change_summary, compute_changes_dict
from utils.uploads import read_upload_capped, MAX_ASSET_IMPORT_BYTES
from utils.custom_fields import validate_custom_fields
from utils.versioning import create_version_snapshot, ASSET_VERSIONED_FIELDS
from utils.asset_types import canonical_name, configured_asset_types, resolve_asset_type

logger = logging.getLogger(__name__)


# GHSA-4m4r-qhpf-5r8x: cap asset-import uploads at boundary. Defaults sized
# for an MSP-scale engagement (low tens of thousands of assets); both knobs
# are tunable via env without a code change (the byte cap lives in utils/uploads).
MAX_ASSET_IMPORT_ROWS = int(os.getenv("ASSET_IMPORT_MAX_ROWS", "50000"))


from utils.audit_links import log_link_change

from schemas.version import VersionDetail, VersionRestored, VersionSummary
from utils.versioning import get_version, list_versions, load_version

from schemas.facets import CreatorFacets
from schemas.page import Page
from schemas.work_queue import AssetSeenBefore
from schemas.asset import PortFilters

router = APIRouter(prefix="/assets", tags=["assets"])


# ─── Template Downloads ──────────────────────────────────────────────────────
# Public on purpose (no get_current_user): the files are static examples with
# no tenant data, and the import dialog links to them with a plain <a href>,
# which can't carry the bearer token. Anything that reads the database
# doesn't belong here.

TEMPLATE_COLUMNS = ["name", "asset_type", "identifier", "description", "in_scope", "ports"]
TEMPLATE_EXAMPLE = ["Web Server", "Server", "192.168.1.10", "Main web server", "true", "80/tcp,443/tcp,22/tcp"]
ASSET_TYPES_HELP = "asset_type: one of the configured asset types (defaults: IP Address, Domain, URL, Application, Server, Network, Other). Unknown values import as Other."
PORTS_HELP = "Ports format: port/protocol (comma-separated). Example: 80/tcp,443/tcp,53/udp"


@router.get("/templates/csv", response_class=StreamingResponse,
            responses={200: {"content": {"text/csv": {}}, "description": "CSV import template"}})
async def download_csv_template():
    """Download a CSV template for asset import."""
    output = io.StringIO()
    writer = csv.writer(output)
    # Header comment row
    writer.writerow([f"# {ASSET_TYPES_HELP}"])
    writer.writerow([f"# {PORTS_HELP}"])
    writer.writerow(TEMPLATE_COLUMNS)
    writer.writerow(TEMPLATE_EXAMPLE)
    writer.writerow(["Corporate DNS", "DOMAIN", "example.com", "Primary domain", "true", "53/tcp,53/udp"])
    writer.writerow(["Login Portal", "URL", "https://example.com/login", "Customer login page", "true", ""])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": content_disposition_attachment("asset_import_template.csv")},
    )


@router.get("/templates/xlsx", response_class=StreamingResponse,
            responses={200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}},
                             "description": "XLSX import template"}})
async def download_xlsx_template():
    """Download an XLSX template for asset import."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Assets"

    # Styles
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_fill = PatternFill(start_color="1F2937", end_color="1F2937", fill_type="solid")
    header_alignment = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="D1D5DB"),
        right=Side(style="thin", color="D1D5DB"),
        top=Side(style="thin", color="D1D5DB"),
        bottom=Side(style="thin", color="D1D5DB"),
    )

    # Column widths
    col_widths = {"A": 25, "B": 18, "C": 35, "D": 40, "E": 12, "F": 30}
    for col, width in col_widths.items():
        ws.column_dimensions[col].width = width

    # Headers
    for col_idx, header in enumerate(TEMPLATE_COLUMNS, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_alignment
        cell.border = thin_border

    # Example rows
    examples = [
        TEMPLATE_EXAMPLE,
        ["Corporate DNS", "DOMAIN", "example.com", "Primary domain", "true", "53/tcp,53/udp"],
        ["Login Portal", "URL", "https://example.com/login", "Customer login page", "true", ""],
        ["Internal App", "APPLICATION", "ERP System", "SAP instance", "true", "8080/tcp"],
    ]
    for row_idx, example in enumerate(examples, 2):
        for col_idx, value in enumerate(example, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.border = thin_border

    # Help sheet
    help_ws = wb.create_sheet("Help")
    help_ws.column_dimensions["A"].width = 20
    help_ws.column_dimensions["B"].width = 60
    help_data = [
        ("Column", "Description"),
        ("name", "Display name for the asset (required)"),
        ("asset_type", ASSET_TYPES_HELP),
        ("identifier", "IP address, domain, URL, or other identifier (required)"),
        ("description", "Optional description"),
        ("in_scope", "'true' or 'false' (default: true)"),
        ("ports", PORTS_HELP),
    ]
    for row_idx, (col_a, col_b) in enumerate(help_data, 1):
        cell_a = help_ws.cell(row=row_idx, column=1, value=col_a)
        cell_b = help_ws.cell(row=row_idx, column=2, value=col_b)
        if row_idx == 1:
            cell_a.font = header_font
            cell_a.fill = header_fill
            cell_b.font = header_font
            cell_b.fill = header_fill

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": content_disposition_attachment("asset_import_template.xlsx")},
    )


# ─── Asset Import ─────────────────────────────────────────────────────────────

def _parse_ports(ports_str: str) -> list:
    """Parse a ports string like '80/tcp,443/tcp,53/udp' into structured port dicts."""
    if not ports_str or not ports_str.strip():
        return []
    ports = []
    for part in ports_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "/" in part:
            port_num, proto = part.split("/", 1)
        else:
            port_num = part
            proto = "tcp"
        try:
            port_int = int(port_num.strip())
            if port_int < 1 or port_int > 65535:
                continue
            proto_upper = proto.strip().upper()
            protocol = PortProtocol.TCP if proto_upper != "UDP" else PortProtocol.UDP
            ports.append({"port_number": port_int, "protocol": protocol})
        except ValueError:
            continue
    return ports


def _parse_csv_rows(content: bytes) -> list:
    """Parse CSV content into list of row dicts."""
    try:
        text = content.decode("utf-8-sig")  # handle BOM
    except UnicodeDecodeError:
        # Excel's plain "CSV" export is Windows-1252, not UTF-8 (was a 500).
        try:
            text = content.decode("cp1252")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="CSV must be UTF-8 (or Windows-1252) text.")
    reader = csv.DictReader(
        (line for line in text.splitlines() if not line.strip().startswith("#")),
        fieldnames=None,
    )
    rows = []
    for row in reader:
        # Normalize keys to lowercase, strip whitespace
        normalized = {k.strip().lower(): (v.strip() if v else "") for k, v in row.items() if k}
        rows.append(normalized)
    return rows


# A workbook is a zip: its declared uncompressed size bounds what parsing
# it can cost, so a small, highly compressible file is refused up front.
MAX_ASSET_IMPORT_XLSX_UNCOMPRESSED = int(os.getenv("ASSET_IMPORT_MAX_XLSX_UNCOMPRESSED", str(100 * 1024 * 1024)))


def _parse_xlsx_rows(content: bytes, max_rows: int) -> list:
    """Parse XLSX content into list of row dicts: at most ``max_rows + 1``
    (enough for the caller's row cap to refuse), read lazily. Runs off the
    event loop (``asyncio.to_thread``): parsing is CPU-bound."""
    import zipfile
    import openpyxl
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            declared = sum(i.file_size for i in zf.infolist())
    except zipfile.BadZipFile:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Not a readable .xlsx file.")
    if declared > MAX_ASSET_IMPORT_XLSX_UNCOMPRESSED:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="The workbook expands to more than "
                   f"{MAX_ASSET_IMPORT_XLSX_UNCOMPRESSED // (1024 * 1024)} MB; split it into smaller files.",
        )
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True)
    try:
        rows = wb.active.iter_rows(values_only=True)
        first = next(rows, None)
        if first is None:
            return []
        # First row = headers
        headers = [str(h).strip().lower() if h else "" for h in first]
        result = []
        for row in rows:
            if all(cell is None for cell in row):
                continue
            row_dict = {}
            for idx, header in enumerate(headers):
                if header and idx < len(row):
                    val = row[idx]
                    row_dict[header] = str(val).strip() if val is not None else ""
            result.append(row_dict)
            if len(result) > max_rows:
                break
        return result
    finally:
        wb.close()


def _parse_nmap_xml(content: bytes) -> list:
    """Nmap XML -> the asset dicts /assets/import consumes, via the unified
    parser (utils/parsers/nmap.py) so both import paths read a scan the same
    way. This used to be a second copy of that parser that had drifted: it
    recorded closed|filtered ports as open, dropped the service extrainfo,
    and left OS and MAC out of the description."""
    from utils.parsers import nmap as nmap_parser

    states = {"OPEN": PortState.OPEN, "CLOSED": PortState.CLOSED, "FILTERED": PortState.FILTERED}
    return [
        {
            "name": a.name,
            "asset_type": a.asset_type,
            "identifier": a.identifier,
            "description": a.description,
            "ports": [
                {
                    "port_number": p.port_number,
                    "protocol": PortProtocol.UDP if p.protocol == "UDP" else PortProtocol.TCP,
                    "service_name": p.service_name,
                    "state": states.get(p.state, PortState.OPEN),
                    "version": p.version,
                }
                for p in a.ports
            ],
        }
        for a in nmap_parser.parse(content).assets
    ]


@router.post("/import", response_model=AssetImportResult)
async def import_assets(
    file: UploadFile = File(...),
    engagement_id: str = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Import assets from CSV, XLSX, or NMAP XML file."""
    # Check permissions
    await require_engagement_perm(current_user, engagement_id, Permission.ASSET_CREATE, db, action="import assets")

    content = await read_upload_capped(
        file, MAX_ASSET_IMPORT_BYTES,
        detail=f"Asset import upload exceeds the {MAX_ASSET_IMPORT_BYTES}-byte size limit.",
    )
    original_filename = file.filename or "unknown"
    filename = original_filename.lower()

    # Detect format and parse
    parsed_assets = []
    is_nmap = False
    type_names = await configured_asset_types(db)

    if filename.endswith(".csv"):
        rows = _parse_csv_rows(content)
        for row in rows:
            asset_type = canonical_name(row.get("asset_type"), type_names) or "Other"
            in_scope = row.get("in_scope", "true").lower() not in ("false", "0", "no", "n")
            parsed_assets.append({
                "name": row.get("name", "").strip(),
                "asset_type": asset_type,
                "identifier": row.get("identifier", "").strip(),
                "description": row.get("description", ""),
                "in_scope": in_scope,
                "ports": _parse_ports(row.get("ports", "")),
            })
    elif filename.endswith(".xlsx") or filename.endswith(".xls"):
        rows = await asyncio.to_thread(_parse_xlsx_rows, content, MAX_ASSET_IMPORT_ROWS)
        for row in rows:
            asset_type = canonical_name(row.get("asset_type"), type_names) or "Other"
            in_scope = row.get("in_scope", "true").lower() not in ("false", "0", "no", "n")
            parsed_assets.append({
                "name": row.get("name", "").strip(),
                "asset_type": asset_type,
                "identifier": row.get("identifier", "").strip(),
                "description": row.get("description", ""),
                "in_scope": in_scope,
                "ports": _parse_ports(row.get("ports", "")),
            })
    elif filename.endswith(".xml"):
        parsed_assets = _parse_nmap_xml(content)
        is_nmap = True
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file format. Use .csv, .xlsx, or .xml (NMAP).",
        )

    if not parsed_assets:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No assets found in the uploaded file.",
        )

    # GHSA-4m4r-qhpf-5r8x: row-count cap. Counts apply symmetrically to CSV,
    # XLSX, and Nmap-parsed hosts.
    if len(parsed_assets) > MAX_ASSET_IMPORT_ROWS:
        logger.warning(
            "Refused asset import: %d rows > %d limit",
            len(parsed_assets), MAX_ASSET_IMPORT_ROWS,
        )
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"Asset import row count ({len(parsed_assets)}) exceeds the "
                f"{MAX_ASSET_IMPORT_ROWS}-row limit. Split the file into smaller "
                "batches and try again."
            ),
        )

    # Get existing assets for dedup
    from utils.asset_identity import identifier_key, load_assets_by_key, normalize_identifier
    existing_assets = await load_assets_by_key(db, engagement_id, with_ports=True)

    result = AssetImportResult()
    # (port, protocol) keys per identifier for the whole batch: ports added
    # below go in by asset_id and never appear in Asset.ports, so a repeated
    # identifier (or port) in one file would re-insert them and hit the
    # asset_ports unique constraint.
    port_keys: dict[str, set] = {
        ident: {(p.port_number, p.protocol) for p in a.ports}
        for ident, a in existing_assets.items()
    }

    def add_ports(asset: Asset, identifier_lower: str, ports) -> None:
        seen = port_keys.setdefault(identifier_lower, set())
        for port_data in ports:
            port_key = (port_data["port_number"], port_data["protocol"])
            if port_key in seen:
                continue
            db.add(AssetPort(
                id=str(uuid.uuid4()),
                asset_id=asset.id,
                port_number=port_data["port_number"],
                protocol=port_data["protocol"],
                service_name=port_data.get("service_name"),
                state=port_data.get("state", PortState.OPEN),
                version=port_data.get("version"),
            ))
            seen.add(port_key)
            result.ports_added += 1

    for asset_data in parsed_assets:
        name = asset_data.get("name", "")
        identifier = normalize_identifier(asset_data.get("identifier", ""))

        if not name or not identifier:
            result.errors.append("Skipped row: missing name or identifier")
            continue

        identifier_lower = identifier_key(identifier)

        if identifier_lower in existing_assets:
            # Merge ports into the existing (or earlier-in-file) asset
            add_ports(existing_assets[identifier_lower], identifier_lower, asset_data.get("ports", []))
            result.skipped += 1
            continue

        # Create new asset
        db_asset = Asset(
            id=str(uuid.uuid4()),
            engagement_id=engagement_id,
            name=name,
            asset_type=asset_data.get("asset_type", "Other"),
            identifier=identifier,
            description=f"Imported from: {original_filename}" + (f"\n\n{asset_data['description']}" if asset_data.get('description') else ""),
            in_scope=asset_data.get("in_scope", True),
            is_scanned=is_nmap,  # Mark as scanned if from NMAP
            created_by=current_user.id,
        )
        db.add(db_asset)
        add_ports(db_asset, identifier_lower, asset_data.get("ports", []))

        existing_assets[identifier_lower] = db_asset
        result.created += 1

    await db.commit()

    # Log activity
    source = "NMAP XML" if is_nmap else filename.rsplit(".", 1)[-1].upper()
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="imported_assets",
        resource_type="asset",
        resource_id="",
        resource_name="Bulk Import",
        details=f"Imported assets from {source}: {result.created} created, {result.skipped} skipped, {result.ports_added} ports added",
    )

    # Retain the raw import file as an engagement attachment (best-effort,
    # excluded from the report) so the source is preserved alongside the assets.
    from utils.attachments import save_bytes_as_evidence
    await save_bytes_as_evidence(
        db,
        engagement_id=engagement_id,
        content=content,
        original_filename=original_filename,
        user_id=current_user.id,
        description=f"Asset import source file ({source}, auto-saved on import)",
        include_in_report=False,
    )

    return result


# ─── Port CRUD ────────────────────────────────────────────────────────────────

@router.post("/{asset_id}/ports", response_model=AssetPortResponse, status_code=status.HTTP_201_CREATED)
async def add_asset_port(
    asset_id: str,
    port_data: AssetPortCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a port to an asset."""
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    # Permission check
    # The owner rule, as for editing the asset itself: its ports and links
    # are part of the record.
    await require_owned_perm(current_user, asset.engagement_id, asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="modify this asset")

    # Check for duplicates
    existing = await db.execute(
        select(AssetPort).where(
            AssetPort.asset_id == asset_id,
            AssetPort.port_number == port_data.port_number,
            AssetPort.protocol == port_data.protocol,
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Port already exists on this asset")

    db_port = AssetPort(
        id=str(uuid.uuid4()),
        asset_id=asset_id,
        **port_data.model_dump(),
    )
    db.add(db_port)
    await db.commit()
    await db.refresh(db_port)
    await create_activity_log(
        db, engagement_id=asset.engagement_id, user_id=current_user.id,
        action="added_port", resource_type="asset", resource_id=asset.id,
        resource_name=asset.name, details=f"Added port {db_port.port_number}/{db_port.protocol}",
    )

    return db_port


@router.put("/{asset_id}/ports/{port_id}", response_model=AssetPortResponse)
async def update_asset_port(
    asset_id: str,
    port_id: str,
    port_data: AssetPortUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a port on an asset."""

    result = await db.execute(
        select(AssetPort).where(AssetPort.id == port_id, AssetPort.asset_id == asset_id)
    )
    db_port = result.scalar_one_or_none()
    if not db_port:
        raise HTTPException(status_code=404, detail="Port not found")

    # Permission check
    asset_result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = asset_result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    # The owner rule, as for editing the asset itself: its ports and links
    # are part of the record.
    await require_owned_perm(current_user, asset.engagement_id, asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="modify this asset")

    update_data = port_data.model_dump(exclude_unset=True)

    # Check for duplicate if port_number or protocol is changing
    new_port_num = update_data.get("port_number", db_port.port_number)
    new_protocol = update_data.get("protocol", db_port.protocol)
    if new_port_num != db_port.port_number or new_protocol != db_port.protocol:
        existing = await db.execute(
            select(AssetPort).where(
                AssetPort.asset_id == asset_id,
                AssetPort.port_number == new_port_num,
                AssetPort.protocol == new_protocol,
                AssetPort.id != port_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Port already exists on this asset")

    for key, value in update_data.items():
        setattr(db_port, key, value)

    await db.commit()
    await db.refresh(db_port)
    await create_activity_log(
        db, engagement_id=asset.engagement_id, user_id=current_user.id,
        action="updated_port", resource_type="asset", resource_id=asset.id,
        resource_name=asset.name, details=f"Updated port {db_port.port_number}/{db_port.protocol}",
    )
    return db_port


@router.delete("/{asset_id}/ports/{port_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset_port(
    asset_id: str,
    port_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove a port from an asset."""
    result = await db.execute(
        select(AssetPort).where(AssetPort.id == port_id, AssetPort.asset_id == asset_id)
    )
    db_port = result.scalar_one_or_none()
    if not db_port:
        raise HTTPException(status_code=404, detail="Port not found")

    # Get asset for permission check
    asset_result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = asset_result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    # The owner rule, as for editing the asset itself: its ports and links
    # are part of the record.
    await require_owned_perm(current_user, asset.engagement_id, asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="modify this asset")

    port_label = f"{db_port.port_number}/{db_port.protocol}"
    await db.delete(db_port)
    await db.commit()
    await create_activity_log(
        db, engagement_id=asset.engagement_id, user_id=current_user.id,
        action="deleted_port", resource_type="asset", resource_id=asset.id,
        resource_name=asset.name, details=f"Deleted port {port_label}",
    )
    return None


# ─── Existing CRUD Endpoints ─────────────────────────────────────────────────


@router.get("/port-filters", response_model=PortFilters)
async def get_port_filters(
    engagement_id: str = Query(..., description="Engagement to scope filters to"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distinct port numbers and service names for filter dropdowns"""
    from sqlalchemy import distinct

    # GHSA-q8mx-crhg-4mxr: require engagement membership; the endpoint
    # previously accepted no engagement_id (union across all tenants) or a
    # foreign engagement_id (no membership check), leaking cross-tenant
    # port/service inventory.
    await require_engagement_perm(current_user, engagement_id, Permission.ASSET_VIEW, db, action="view this asset")

    port_query = select(
        distinct(AssetPort.port_number),
        AssetPort.protocol,
    ).join(Asset, AssetPort.asset_id == Asset.id).where(
        AssetPort.state == PortState.OPEN,
        Asset.engagement_id == engagement_id,
    )

    service_query = select(
        distinct(AssetPort.service_name)
    ).join(Asset, AssetPort.asset_id == Asset.id).where(
        AssetPort.state == PortState.OPEN,
        AssetPort.service_name.isnot(None),
        AssetPort.service_name != '',
        Asset.engagement_id == engagement_id,
    )

    port_result = await db.execute(port_query.order_by(AssetPort.port_number))
    service_result = await db.execute(service_query.order_by(AssetPort.service_name))

    ports = [{"port_number": row[0], "protocol": row[1].value if row[1] else "TCP"} for row in port_result.all()]
    services = [row[0] for row in service_result.all()]

    return {"ports": ports, "services": services}

def _asset_list_filters(current_user: User, engagement_id, term, port, service, version, port_state,
                       asset_type, in_scope, is_scanned, is_pwned, created_by, created_after,
                       client_engs=None) -> list:
    """The WHERE clauses of the asset list (shared with its facets).
    ``engagement_id`` is one id or several; ``client_engs`` is the client
    filter's engagement subquery (utils.list_scope.client_engagements)."""
    from sqlalchemy import or_, exists
    from utils.list_scope import as_list
    filters = []
    if engagement_ids := as_list(engagement_id):
        filters.append(Asset.engagement_id.in_(engagement_ids))
    if client_engs is not None:
        filters.append(Asset.engagement_id.in_(client_engs))
    if term:
        # Free text also matches any of the asset's ports' service name or
        # version, so typing e.g. "OpenSSH 8.2" finds the asset by its port.
        filters.append(or_(
            listing.search_clause(term, [Asset.name, Asset.identifier, Asset.description]),
            exists().where(AssetPort.asset_id == Asset.id,
                           listing.search_clause(term, [AssetPort.service_name, AssetPort.version])),
        ))
    # Port / service / version filtering
    # An EXISTS, not a join: joining one row per matching port multiplied
    # the thread rows behind unresolved_count.
    if port is not None or service or version:
        port_conds = [AssetPort.asset_id == Asset.id,
                      AssetPort.state == (port_state or PortState.OPEN)]
        if port is not None:
            port_conds.append(AssetPort.port_number == port)
        if service:
            port_conds.append(listing.search_clause(service, [AssetPort.service_name]))
        if version:
            port_conds.append(listing.search_clause(version, [AssetPort.version]))
        filters.append(exists().where(*port_conds))
    if asset_type:
        filters.append(Asset.asset_type.in_(asset_type))
    if in_scope is not None:
        filters.append(Asset.in_scope.is_(in_scope))
    if is_scanned is not None:
        filters.append(Asset.is_scanned.is_(is_scanned))
    if is_pwned is not None:
        filters.append(Asset.is_pwned.is_(is_pwned))
    if created_by:
        filters.append(Asset.created_by.in_(select(User.id).where(User.username.in_(created_by))))
    if created_after:
        filters.append(Asset.created_at >= datetime.combine(created_after, datetime.min.time()))
    # Restrict to engagements where the caller's role can view these
    # (same rule as the single-item GET) for non-admins
    if (clause := scope_filter(current_user, Asset.engagement_id, Permission.ASSET_VIEW)) is not None:
        filters.append(clause)
    return filters


@router.get("/facets", response_model=CreatorFacets)
async def get_asset_facets(
    engagement_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The unfiltered total in scope (for "N of M") and the users who
    created assets there (the created-by filter's options)."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet".
    if engagement_id:
        await require_engagement_perm(current_user, engagement_id, Permission.ASSET_VIEW, db, action="view assets in this engagement")
    from sqlalchemy import func
    filters = _asset_list_filters(current_user, engagement_id, None, None, None, None, None,
                                  None, None, None, None, None, None)
    total = (await db.execute(select(func.count()).select_from(Asset).where(*filters))).scalar_one()
    creators = (await db.execute(
        select(User.id, User.username, User.full_name, User.profile_photo)
        .where(User.id.in_(select(Asset.created_by).where(*filters)))
        .order_by(func.lower(func.coalesce(User.full_name, User.username)))
    )).all()
    return {"total": total, "creators": [
        {"id": c.id, "username": c.username, "full_name": c.full_name, "profile_photo": c.profile_photo}
        for c in creators]}


@router.get("", response_model=Page[AssetResponse])
@hide_unviewable_links(AssetResponse)
async def get_assets(
    response: Response,
    engagement_id: Optional[List[str]] = Query(None, description="Engagement ids; any of them."),
    client_id: Optional[List[str]] = Query(None, description="Client ids; any of them (see include_descendants)."),
    include_descendants: bool = Query(True, description="With client_id: also the sub-clients' engagements."),
    port: Optional[int] = Query(None, description="Filter assets that have this port number"),
    service: Optional[str] = Query(None, max_length=200, description="Filter assets that have this service name"),
    version: Optional[str] = Query(None, max_length=200, description="Filter assets that have a port with this version"),
    port_state: Optional[str] = Query(None, description="Port state filter (OPEN, CLOSED, FILTERED). Defaults to OPEN when port/service/version filters active"),
    asset_type: Optional[List[str]] = Query(None),
    in_scope: Optional[bool] = Query(None),
    is_scanned: Optional[bool] = Query(None),
    is_pwned: Optional[bool] = Query(None),
    created_by: Optional[List[str]] = Query(None, description="Creator usernames; any of them."),
    created_after: Optional[date] = Query(None),
    import_id: Optional[str] = Query(None, max_length=64, description="Only assets this scanner import created."),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Assets matching the filters, paged, as ``{items, total}``; the total
    is also in ``X-Total-Count``. ``q`` (or ``search``) searches name,
    identifier, description and port service / version, best matches
    first. Sort by ``created_at`` (default, newest first), ``updated_at``,
    ``name``, ``identifier``, ``asset_type``, ``unresolved_thread_count``,
    ``created_by_username`` or ``cf:<custom field key>``."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet"; a hidden client
    # is a 404. Both only narrow the caller's scope.
    from utils.list_scope import as_list, check_count, client_engagements, engagement_refs, require_engagements
    engagement_id, client_id = as_list(engagement_id), as_list(client_id)
    check_count("engagement_id", engagement_id)
    check_count("client_id", client_id)
    await require_engagements(current_user, engagement_id, Permission.ASSET_VIEW, db, action="view assets in this engagement")
    client_engs = await client_engagements(current_user, client_id, include_descendants, db)
    from models.discussion import Thread
    from sqlalchemy import func

    unresolved = func.count(Thread.id).filter(Thread.is_resolved == False)  # noqa: E712
    # Join with threads to count unresolved threads
    query = select(
        Asset,
        User.username.label("creator_username"),
        User.full_name.label("creator_full_name"),
        User.profile_photo.label("creator_profile_photo"),
        unresolved.label("unresolved_count")
    ).outerjoin(
        Thread,
        (Thread.resource_type == "asset") & (Thread.resource_id == Asset.id)
    ).outerjoin(
        User,
        Asset.created_by == User.id
    ).group_by(Asset.id, User.username, User.full_name, User.profile_photo).options(*options("ASSET"))

    filters = _asset_list_filters(current_user, engagement_id, page.q, port, service, version, port_state,
                                  asset_type, in_scope, is_scanned, is_pwned, created_by, created_after,
                                  client_engs)
    if import_id:
        filters.append(Asset.import_id == import_id)
    sortable = {
        "created_at": Asset.created_at,
        "updated_at": Asset.updated_at,
        "name": func.lower(Asset.name),
        "identifier": func.lower(Asset.identifier),
        "asset_type": Asset.asset_type,
        "unresolved_thread_count": unresolved,
        "created_by_username": func.lower(User.username),
    }
    if page.sort_by and page.sort_by.startswith("cf:"):
        sortable[page.sort_by] = Asset.custom_fields[page.sort_by[3:]].as_string()
    # Searching: best match first (name, then identifier), the sort within.
    rank = listing.search_rank(page.q, [Asset.name, Asset.identifier]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=Asset.id, rank=rank)
    rows = await listing.count_and_page(db, response, query.where(*filters), page, count_from=Asset,
                                        filters=filters, order=order)
    total = page.total

    refs = await engagement_refs(db, (row[0].engagement_id for row in rows))
    assets_with_counts = []
    for asset, creator_username, creator_full_name, creator_profile_photo, unresolved_count in rows:
        asset_dict = AssetResponse.model_validate(asset).model_dump()
        asset_dict.update(refs.get(asset.engagement_id, {}))
        asset_dict["unresolved_thread_count"] = unresolved_count or 0
        asset_dict.update(created_by_username=creator_username, created_by_full_name=creator_full_name,
                          created_by_profile_photo=creator_profile_photo)
        assets_with_counts.append(asset_dict)
    
    return {"items": assets_with_counts, "total": total}

@router.get("/{asset_id}", response_model=AssetResponse)
@hide_unviewable_links(AssetResponse)
async def get_asset(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific asset by ID"""
    result = await db.execute(
        select(Asset, User.username, User.full_name, User.profile_photo)
        .options(*options("ASSET"))
        .outerjoin(User, Asset.created_by == User.id)
        .where(Asset.id == asset_id)
    )
    row = result.first()
    
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found"
        )
    
    asset, creator_username, creator_full_name, creator_profile_photo = row
    
    # Authorization Check using RBAC
    await require_engagement_perm(current_user, asset.engagement_id, Permission.ASSET_VIEW, db, action="view assets")
    
    asset_dict = AssetResponse.model_validate(asset).model_dump()
    asset_dict["created_by_username"] = creator_username
    asset_dict["created_by_full_name"] = creator_full_name
    asset_dict["created_by_profile_photo"] = creator_profile_photo
    return AssetResponse(**asset_dict)

@router.get("/{asset_id}/seen-before", response_model=AssetSeenBefore)
async def get_asset_seen_before(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Other engagements with the same host / domain: an asset whose
    identifier matches this one's, trimmed and case-insensitive (the import
    duplicate check's utils.asset_identity.identifier_key). Needs asset_view
    on this asset's engagement (as GET /assets/{asset_id}); lists only
    engagements where the caller holds engagement_view and asset_view, with
    no count of the rest. finding_count is null without finding_view there."""
    from utils.work_queue import seen_before
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id))).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    await require_engagement_perm(current_user, asset.engagement_id, Permission.ASSET_VIEW, db, action="view assets")
    key, items, total = await seen_before(db, current_user, asset)
    return AssetSeenBefore(match_key=key, items=items, total=total)


async def _require_asset_type(raw: str, db: AsyncSession) -> str:
    """Canonical configured asset type for ``raw`` (legacy spellings such as
    IP_ADDRESS or host are mapped), or 400 listing the valid types (semantic
    validation is 400; 422 is left to request-shape errors)."""
    resolved = await resolve_asset_type(raw, db)
    if resolved is None:
        valid = ", ".join(await configured_asset_types(db))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown asset type '{raw}'. Valid types: {valid}",
        )
    return resolved


async def _refuse_duplicate_identifier(db, engagement_id: str, identifier: str, exclude_id: str | None = None) -> None:
    """409 when the engagement already has an asset with this identifier
    (case and surrounding spaces ignored). The unique index catches the
    race; this gives the usual case a message naming the asset."""
    from utils.asset_identity import find_asset
    other = await find_asset(db, engagement_id, identifier, exclude_id=exclude_id)
    if other is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This engagement already has an asset with identifier '{other.identifier}' ({other.name}).",
        )


@router.post("", response_model=AssetResponse, status_code=status.HTTP_201_CREATED)
@hide_unviewable_links(AssetResponse)
async def create_asset(
    asset_data: AssetCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new asset"""
    # Check permissions using RBAC
    await require_engagement_perm(current_user, asset_data.engagement_id, Permission.ASSET_CREATE, db, action="add assets")
    await _refuse_duplicate_identifier(db, asset_data.engagement_id, asset_data.identifier)

    db_asset = Asset(
        id=str(uuid.uuid4()),
        created_by=current_user.id,
        **{**asset_data.model_dump(), "asset_type": await _require_asset_type(asset_data.asset_type, db)},
    )
    # Validate/coerce custom field values against the active definitions.
    db_asset.custom_fields = await validate_custom_fields("asset", asset_data.custom_fields, db)

    db.add(db_asset)
    await db.commit()
    db_asset = await load(db, Asset, db_asset.id)  # with the response's links
    
    # Log activity
    await create_activity_log(
        db,
        engagement_id=asset_data.engagement_id,
        user_id=current_user.id,
        action="created_asset",
        resource_type="asset",
        resource_id=db_asset.id,
        resource_name=db_asset.name,
        details=f"Created asset: {db_asset.name} ({db_asset.asset_type})",
        extra_context={
            "asset_type": db_asset.asset_type or None,
        },
    )

    return db_asset

@router.put("/{asset_id}", response_model=AssetResponse)
@hide_unviewable_links(AssetResponse)
async def update_asset(
    asset_id: str,
    asset_update: AssetUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update an existing asset"""
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    db_asset = result.scalar_one_or_none()
    
    if not db_asset:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found"
        )
    
    # Check permissions using RBAC with ANY model
    await require_owned_perm(current_user, db_asset.engagement_id, db_asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="modify this asset")
    
    # Update fields
    update_data = asset_update.model_dump(exclude_unset=True)
    if update_data.get("asset_type") is not None:
        update_data["asset_type"] = await _require_asset_type(update_data["asset_type"], db)
    if update_data.get("identifier") is not None:
        await _refuse_duplicate_identifier(db, db_asset.engagement_id, update_data["identifier"], exclude_id=db_asset.id)

    # Custom fields are validated + applied separately (full-replace on save)
    # so the raw dict doesn't flow through the change-summary/automation diff.
    if "custom_fields" in update_data:
        db_asset.custom_fields = await validate_custom_fields(
            "asset", update_data.pop("custom_fields"), db
        )

    # Capture change summary before applying updates
    change_details = build_change_summary(db_asset, update_data, label=f"Updated asset '{db_asset.name}'")
    # Structured changes for automation matching (GHSA-88hm follow-up).
    changes = compute_changes_dict(db_asset, update_data)

    # Pre-edit snapshot for version history (no-op when nothing versioned changes).
    await create_version_snapshot(db, db_asset, "asset", update_data, current_user.id)

    for field, value in update_data.items():
        setattr(db_asset, field, value)
    
    db_asset.updated_by = current_user.id
    
    await db.commit()
    db_asset = await load(db, Asset, db_asset.id)  # with the response's links
    
    # Log activity
    await create_activity_log(
        db,
        engagement_id=db_asset.engagement_id,
        user_id=current_user.id,
        action="updated_asset",
        resource_type="asset",
        resource_id=db_asset.id,
        resource_name=db_asset.name,
        details=change_details,
        extra_context={
            "asset_type": db_asset.asset_type or None,
            "changes": changes,
        },
    )

    return db_asset

@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete an asset"""
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    db_asset = result.scalar_one_or_none()
    
    if not db_asset:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Asset not found"
        )
    
    # Check permissions using RBAC with ANY model
    await require_owned_perm(current_user, db_asset.engagement_id, db_asset.created_by,
                             Permission.ASSET_DELETE, Permission.ASSET_DELETE_ANY, db, action="delete this asset")
    
    engagement_id, asset_name = db_asset.engagement_id, db_asset.name

    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "asset", asset_id)
    from utils.versioning import sweep_versions
    await sweep_versions(db, "asset", asset_id)
    await db.delete(db_asset)
    await db.commit()

    # Logged once the delete is committed (see create_activity_log).
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="deleted_asset",
        resource_type="asset",
        resource_id=asset_id,
        resource_name=asset_name,
        details=f"Deleted asset: {asset_name}"
    )
    
    return None


# ── Cross-Link Endpoints ──────────────────────────────────────────────────────

async def _require_asset(asset_id: str, db: AsyncSession, current_user: User) -> Asset:
    """Load an asset and verify the user has edit permission."""
    result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    # Write gate: READ_ONLY_ADMIN views everything but only writes with an explicit grant.
    # The owner rule, as for editing the asset itself: its ports and links
    # are part of the record.
    await require_owned_perm(current_user, asset.engagement_id, asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="modify this asset")
    return asset


# ── Asset ↔ Finding ──

# ── Version History ────────────────────────────────────────────────────

async def _asset_for_view(asset_id: str, current_user: User, db: AsyncSession) -> Asset:
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id))).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    await require_engagement_perm(current_user, asset.engagement_id, Permission.ASSET_VIEW, db, action="view assets")
    return asset


@router.get("/{asset_id}/versions", response_model=list[VersionSummary])
async def get_asset_versions(
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all versions for an asset (most recent first)."""
    await _asset_for_view(asset_id, current_user, db)

    return await list_versions(db, "asset", asset_id)


@router.get("/{asset_id}/versions/{version_id}", response_model=VersionDetail)
async def get_asset_version(
    asset_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the full snapshot of a specific asset version."""
    await _asset_for_view(asset_id, current_user, db)

    return await get_version(db, "asset", asset_id, version_id)


@router.post("/{asset_id}/versions/{version_id}/restore", response_model=VersionRestored)
async def restore_asset_version(
    asset_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_tab_id: Optional[str] = Header(None, max_length=64),
):
    """Restore an asset to a prior version's field values (snapshotting the
    current state first, so a restore is reversible)."""
    asset = (await db.execute(select(Asset).where(Asset.id == asset_id))).scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")

    await require_owned_perm(current_user, asset.engagement_id, asset.created_by,
                             Permission.ASSET_EDIT, Permission.ASSET_EDIT_ANY, db, action="restore an asset version")

    v = await load_version(db, "asset", asset_id, version_id)

    snap = v.snapshot or {}
    update_data = {f: snap[f] for f in ASSET_VERSIONED_FIELDS if f in snap}
    if update_data.get("asset_type") is not None:
        # The taxonomy may have changed since the snapshot.
        update_data["asset_type"] = await resolve_asset_type(update_data["asset_type"], db, fallback="Other") or update_data["asset_type"]

    from utils.collab_fields import assert_no_other_live_editors
    await assert_no_other_live_editors("asset", asset.id, current_user.id, tab_id=x_tab_id)
    await create_version_snapshot(db, asset, "asset", update_data, current_user.id)
    for field, value in update_data.items():
        setattr(asset, field, value)
    asset.updated_by = current_user.id
    await db.commit()

    await create_activity_log(
        db, engagement_id=asset.engagement_id, user_id=current_user.id,
        action="restored_version", resource_type="asset", resource_id=asset.id,
        resource_name=asset.name, details=f"Restored asset to version {v.version}",
    )
    return {"restored_version": v.version}


@router.post("/{asset_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_asset_to_finding(asset_id: str, finding_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link an asset to a finding (without remediation fields)."""
    from models.associations import FindingAsset
    from models.finding import Finding
    asset = await _require_asset(asset_id, db, current_user)
    existing = await db.execute(select(FindingAsset).where(FindingAsset.asset_id == asset_id, FindingAsset.finding_id == finding_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    finding = (await db.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    if finding.engagement_id != asset.engagement_id:
        raise HTTPException(status_code=400, detail="Finding belongs to a different engagement")
    db.add(FindingAsset(finding_id=finding_id, asset_id=asset_id))
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=True, other_type="finding", other_id=finding_id)


@router.delete("/{asset_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_asset_from_finding(asset_id: str, finding_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between an asset and a finding."""
    from models.associations import FindingAsset
    asset = await _require_asset(asset_id, db, current_user)
    result = await db.execute(select(FindingAsset).where(FindingAsset.asset_id == asset_id, FindingAsset.finding_id == finding_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=False, other_type="finding", other_id=finding_id)


# ── Asset ↔ TestCase ──

@router.post("/{asset_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_asset_to_testcase(asset_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link an asset to a test case."""
    from models.associations import TestCaseAsset
    from models.testcase import TestCase as TC
    asset = await _require_asset(asset_id, db, current_user)
    existing = await db.execute(select(TestCaseAsset).where(TestCaseAsset.asset_id == asset_id, TestCaseAsset.testcase_id == testcase_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    tc = (await db.execute(select(TC).where(TC.id == testcase_id))).scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")
    if tc.engagement_id != asset.engagement_id:
        raise HTTPException(status_code=400, detail="Test case belongs to a different engagement")
    db.add(TestCaseAsset(testcase_id=testcase_id, asset_id=asset_id))
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=True, other_type="testcase", other_id=testcase_id)


@router.delete("/{asset_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_asset_from_testcase(asset_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between an asset and a test case."""
    from models.associations import TestCaseAsset
    asset = await _require_asset(asset_id, db, current_user)
    result = await db.execute(select(TestCaseAsset).where(TestCaseAsset.asset_id == asset_id, TestCaseAsset.testcase_id == testcase_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=False, other_type="testcase", other_id=testcase_id)


# ── Asset ↔ VaultItem ──

@router.post("/{asset_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_asset_to_vault_item(asset_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link an asset to a vault item."""
    from models.associations import VaultItemAsset
    from models.vault import VaultItem
    asset = await _require_asset(asset_id, db, current_user)
    existing = await db.execute(select(VaultItemAsset).where(VaultItemAsset.asset_id == asset_id, VaultItemAsset.vault_item_id == vault_item_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    item = (await db.execute(select(VaultItem).where(VaultItem.id == vault_item_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Vault item not found")
    if item.engagement_id != asset.engagement_id:
        raise HTTPException(status_code=400, detail="Vault item belongs to a different engagement")
    db.add(VaultItemAsset(vault_item_id=vault_item_id, asset_id=asset_id))
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=True, other_type="vault_item", other_id=vault_item_id)


@router.delete("/{asset_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_asset_from_vault_item(asset_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between an asset and a vault item."""
    from models.associations import VaultItemAsset
    asset = await _require_asset(asset_id, db, current_user)
    result = await db.execute(select(VaultItemAsset).where(VaultItemAsset.asset_id == asset_id, VaultItemAsset.vault_item_id == vault_item_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=False, other_type="vault_item", other_id=vault_item_id)


@router.post("/{asset_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_asset_to_cleanup_artifact(asset_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link an asset to a cleanup artifact."""
    from models.associations import CleanupArtifactAsset
    from models.cleanup_artifact import CleanupArtifact as CA
    asset = await _require_asset(asset_id, db, current_user)
    existing = await db.execute(select(CleanupArtifactAsset).where(CleanupArtifactAsset.asset_id == asset_id, CleanupArtifactAsset.cleanup_artifact_id == cleanup_artifact_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    ca = (await db.execute(select(CA).where(CA.id == cleanup_artifact_id))).scalar_one_or_none()
    if not ca:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    if ca.engagement_id != asset.engagement_id:
        raise HTTPException(status_code=400, detail="Cleanup artifact belongs to a different engagement")
    db.add(CleanupArtifactAsset(cleanup_artifact_id=cleanup_artifact_id, asset_id=asset_id))
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=True, other_type="cleanup_artifact", other_id=cleanup_artifact_id)


@router.delete("/{asset_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_asset_from_cleanup_artifact(asset_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between an asset and a cleanup artifact."""
    from models.associations import CleanupArtifactAsset
    asset = await _require_asset(asset_id, db, current_user)
    result = await db.execute(select(CleanupArtifactAsset).where(CleanupArtifactAsset.asset_id == asset_id, CleanupArtifactAsset.cleanup_artifact_id == cleanup_artifact_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, asset, "asset", linked=False, other_type="cleanup_artifact", other_id=cleanup_artifact_id)
