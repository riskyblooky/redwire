"""Import provenance and undo.

Every asset, port and finding a scanner import creates carries the import's
id, and POST /imports/scans/{id}/undo removes the ones nobody has touched
since. These pin the contract the operator relies on:

- the commit stamps import_id on what it creates (never on an asset it
  merged into), and the assets / findings lists filter on it;
- undo removes untouched records, keeps edited or linked ones with a
  reason, never deletes an asset that existed before the import (it only
  takes back the ports the import added), and runs once;
- every record needs the permission its own delete needs.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select

from tests.factories import _assign, _make_engagement, _make_engagement_role
from tests.samples import _nuclei


def _nmap(host: str, *ports: int) -> bytes:
    rows = "".join(
        f'<port protocol="tcp" portid="{p}"><state state="open"/><service name="svc{p}"/></port>' for p in ports)
    return (f'<?xml version="1.0"?><nmaprun scanner="nmap" args="nmap -sV {host}">'
            f'<host><status state="up"/><address addr="{host}" addrtype="ipv4"/><ports>{rows}</ports></host>'
            f'</nmaprun>').encode()


async def _import(client, eng_id: str, name: str, body: bytes) -> dict:
    r = await client.post("/imports/commit", data={"engagement_id": eng_id},
                          files={"file": (name, body, "application/octet-stream")})
    assert r.status_code == 200, r.text
    assert r.json()["scan_import_id"]
    return r.json()


async def _fresh(db, model, *where):
    return (await db.execute(select(model).where(*where).execution_options(populate_existing=True))).scalars().all()


# ── Provenance stamping ───────────────────────────────────────────────────────

async def test_commit_stamps_what_it_creates_and_not_what_it_merges(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.asset_port import AssetPort
    from models.finding import Finding
    from models.scan_import import ScanImport

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    known = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="known", asset_type="Server",
                  identifier="10.1.1.1", created_by=admin.id)
    db_session.add(known)
    await db_session.flush()
    authenticate_as(admin)

    nuclei = await _import(client, eng.id, "n.jsonl", _nuclei("10.1.1.2"))
    sid = nuclei["scan_import_id"]
    (finding,) = await _fresh(db_session, Finding, Finding.engagement_id == eng.id)
    assert finding.import_id == sid
    (new_asset,) = await _fresh(db_session, Asset, Asset.identifier == "10.1.1.2", Asset.engagement_id == eng.id)
    assert new_asset.import_id == sid
    scan = (await _fresh(db_session, ScanImport, ScanImport.id == sid))[0]
    assert (scan.assets_created, scan.findings_created) == (1, 1)

    nmap = await _import(client, eng.id, "scan.xml", _nmap("10.1.1.1", 80))
    (port,) = await _fresh(db_session, AssetPort, AssetPort.asset_id == known.id)
    assert port.import_id == nmap["scan_import_id"]
    (known_after,) = await _fresh(db_session, Asset, Asset.id == known.id)
    assert known_after.import_id is None  # merged into, not created


async def test_lists_filter_on_import_id(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    first = await _import(client, eng.id, "a.jsonl", _nuclei("10.2.0.1"))
    await _import(client, eng.id, "b.xml", _nmap("10.2.0.2", 22))

    r = await client.get("/assets", params={"engagement_id": eng.id, "import_id": first["scan_import_id"]})
    assert r.status_code == 200, r.text
    assert [a["identifier"] for a in r.json()["items"]] == ["10.2.0.1"]
    r = await client.get("/findings", params={"engagement_id": eng.id, "import_id": first["scan_import_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1


# ── Undo ──────────────────────────────────────────────────────────────────────

async def test_undo_removes_untouched_records_and_runs_once(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.discussion import ActivityLog
    from models.finding import Finding
    from models.scan_import import ScanImport

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    sid = (await _import(client, eng.id, "n.jsonl", _nuclei("10.3.0.1", "10.3.0.2")))["scan_import_id"]

    preview = await client.get(f"/imports/scans/{sid}/records")
    assert preview.status_code == 200, preview.text
    recs = preview.json()["records"]
    # The two hosts, the 8080 port nuclei saw on each, and the finding.
    assert sorted(r["kind"] for r in recs) == ["asset", "asset", "finding", "port", "port"]
    assert all(r["removable"] for r in recs)

    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 200, r.text
    body = r.json()
    assert not body["already_undone"] and not body["kept"]
    assert sorted(x["kind"] for x in body["removed"]) == ["asset", "asset", "finding", "port", "port"]
    assert await _fresh(db_session, Finding, Finding.engagement_id == eng.id) == []
    assert await _fresh(db_session, Asset, Asset.engagement_id == eng.id) == []
    scan = (await _fresh(db_session, ScanImport, ScanImport.id == sid))[0]
    assert scan.undone_at is not None and scan.undone_by == admin.id
    logs = await _fresh(db_session, ActivityLog, ActivityLog.resource_id == sid, ActivityLog.action == "undid_import")
    assert len(logs) == 1

    again = await client.post(f"/imports/scans/{sid}/undo")
    assert again.status_code == 200
    assert again.json()["already_undone"] is True and again.json()["removed"] == []

    listed = await client.get("/imports/scans", params={"engagement_id": eng.id})
    assert listed.json()["items"][0]["undone_at"] and listed.json()["items"][0]["undone_by"] == admin.id


async def test_undo_keeps_edited_and_linked_records(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.associations import FindingTag, TestCaseAsset
    from models.finding import Finding, Tag
    from tests.factories import _make_testcase

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    edited_sid = (await _import(client, eng.id, "a.jsonl", _nuclei("10.4.0.1")))["scan_import_id"]
    (finding,) = await _fresh(db_session, Finding, Finding.import_id == edited_sid)
    finding.updated_at = finding.created_at + timedelta(hours=1)
    await db_session.flush()

    r = await client.post(f"/imports/scans/{edited_sid}/undo")
    assert r.status_code == 200, r.text
    kept = {x["kind"]: x["reason"] for x in r.json()["kept"]}
    assert kept["finding"] == "edited since the import"
    assert kept["port"] == "its asset stays"
    # Its host stays with it: deleting the asset would unlink the finding.
    assert kept["asset"] == "is linked to a finding that stays"
    assert r.json()["removed"] == []

    # A second import into a fresh engagement: a tagged finding, and an asset
    # linked to a test case.
    eng2 = await _make_engagement(db_session)
    sid = (await _import(client, eng2.id, "b.jsonl", _nuclei("10.4.0.2")))["scan_import_id"]
    (f2,) = await _fresh(db_session, Finding, Finding.import_id == sid)
    (a2,) = await _fresh(db_session, Asset, Asset.import_id == sid)
    tag = Tag(id=str(uuid.uuid4()), name=f"t{uuid.uuid4().hex[:6]}", entity_type="finding")
    db_session.add(tag)
    await db_session.flush()
    db_session.add(FindingTag(finding_id=f2.id, tag_id=tag.id))
    tc = await _make_testcase(db_session, eng2.id)
    db_session.add(TestCaseAsset(testcase_id=tc.id, asset_id=a2.id))
    await db_session.flush()

    r = await client.post(f"/imports/scans/{sid}/undo")
    kept = {x["kind"]: x["reason"] for x in r.json()["kept"]}
    assert kept == {"finding": "has tags", "asset": "is linked to a test case", "port": "its asset stays"}
    assert len(await _fresh(db_session, Finding, Finding.id == f2.id)) == 1


async def test_undo_takes_back_ports_added_to_an_existing_asset(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.asset_port import AssetPort

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    host = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="h", asset_type="Server",
                 identifier="10.5.0.1", created_by=admin.id)
    db_session.add(host)
    await db_session.flush()
    db_session.add(AssetPort(id=str(uuid.uuid4()), asset_id=host.id, port_number=22, protocol="TCP", state="OPEN"))
    await db_session.flush()
    authenticate_as(admin)

    sid = (await _import(client, eng.id, "scan.xml", _nmap("10.5.0.1", 22, 80, 443)))["scan_import_id"]
    ports = {p.port_number: p for p in await _fresh(db_session, AssetPort, AssetPort.asset_id == host.id)}
    assert ports[22].import_id is None and ports[80].import_id == sid and ports[443].import_id == sid
    # Someone edits 443 after the import.
    ports[443].updated_at = ports[443].created_at + timedelta(minutes=10)
    await db_session.flush()

    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 200, r.text
    assert [x["label"] for x in r.json()["removed"]] == ["80/TCP"]
    assert [(x["label"], x["reason"]) for x in r.json()["kept"]] == [("443/TCP", "edited since the import")]
    left = sorted(p.port_number for p in await _fresh(db_session, AssetPort, AssetPort.asset_id == host.id))
    assert left == [22, 443]
    assert len(await _fresh(db_session, Asset, Asset.id == host.id)) == 1  # never deleted


async def test_undo_keeps_a_new_asset_that_got_ports_from_a_later_import(client, db_session, make_user,
                                                                          authenticate_as):
    from models.asset import Asset

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    first = (await _import(client, eng.id, "a.xml", _nmap("10.6.0.1", 22)))["scan_import_id"]
    await _import(client, eng.id, "b.xml", _nmap("10.6.0.1", 8080))

    r = await client.post(f"/imports/scans/{first}/undo")
    kept = {(x["kind"], x["reason"]) for x in r.json()["kept"]}
    assert ("asset", "has ports added since the import") in kept
    assert ("port", "its asset stays") in kept
    assert len(await _fresh(db_session, Asset, Asset.engagement_id == eng.id)) == 1


async def test_undo_keeps_a_record_with_activity_since(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.discussion import ActivityLog

    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    sid = (await _import(client, eng.id, "a.xml", _nmap("10.9.0.1", 22)))["scan_import_id"]
    (asset,) = await _fresh(db_session, Asset, Asset.import_id == sid)
    db_session.add(ActivityLog(engagement_id=eng.id, user_id=admin.id, action="linked_asset",
                               resource_type="asset", resource_id=asset.id, resource_name="x"))
    await db_session.flush()

    r = await client.post(f"/imports/scans/{sid}/undo")
    kept = {x["kind"]: x["reason"] for x in r.json()["kept"]}
    assert kept == {"asset": "has activity since the import", "port": "its asset stays"}
    assert r.json()["removed"] == []


# ── Permissions ──────────────────────────────────────────────────────────────

async def test_undo_needs_delete_permissions(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.finding import Finding

    eng = await _make_engagement(db_session)
    importer_role = await _make_engagement_role(db_session, ["asset_view", "asset_create", "finding_view"])
    member = await make_user(role="operator")
    await _assign(db_session, member, eng, importer_role)
    authenticate_as(member)
    sid = (await _import(client, eng.id, "n.jsonl", _nuclei("10.7.0.1")))["scan_import_id"]

    # No delete or edit permission at all: refused outright.
    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 403, r.text

    # Not a member: can't even see what it created.
    outsider = await make_user(role="operator")
    authenticate_as(outsider)
    assert (await client.get(f"/imports/scans/{sid}/records")).status_code == 403
    assert (await client.post(f"/imports/scans/{sid}/undo")).status_code == 403

    # finding_delete only: their own finding goes, the asset stays.
    deleter_role = await _make_engagement_role(
        db_session, ["asset_view", "asset_create", "finding_view", "finding_delete"])
    from models.associations import EngagementAssignment
    assignment = (await db_session.execute(select(EngagementAssignment).where(
        EngagementAssignment.user_id == member.id))).scalar_one()
    assignment.role_id = deleter_role.id
    await db_session.flush()
    authenticate_as(member)
    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 200, r.text
    assert [x["kind"] for x in r.json()["removed"]] == ["finding"]
    kept = {x["kind"]: x["reason"] for x in r.json()["kept"]}
    assert "asset_delete" in kept["asset"] and kept["port"] == "its asset stays"
    assert await _fresh(db_session, Finding, Finding.engagement_id == eng.id) == []
    assert len(await _fresh(db_session, Asset, Asset.engagement_id == eng.id)) == 1


async def test_undo_that_removes_nothing_is_not_used_up(client, db_session, make_user, authenticate_as):
    """D9: an undo that removed nothing (every record kept) leaves the undo
    unused, so someone allowed to delete can run it later. And the kept
    list only names findings to a caller with finding_view."""
    from models.finding import Finding
    from models.scan_import import ScanImport

    eng = await _make_engagement(db_session)
    # asset_edit (a starter permission) but no delete, and no finding_view.
    role = await _make_engagement_role(db_session, ["asset_view", "asset_create", "asset_edit", "finding_create"])
    member = await make_user(role="operator")
    await _assign(db_session, member, eng, role)
    authenticate_as(member)
    sid = (await _import(client, eng.id, "n.jsonl", _nuclei("10.7.1.1")))["scan_import_id"]

    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["removed"] == [] and not body["already_undone"]
    assert body["kept"] and all(k["kind"] != "finding" for k in body["kept"])  # no finding_view
    scan = (await _fresh(db_session, ScanImport, ScanImport.id == sid))[0]
    assert scan.undone_at is None and scan.undone_by is None

    # An admin can still run it, and it removes the records.
    admin = await make_user(role="admin")
    authenticate_as(admin)
    r = await client.post(f"/imports/scans/{sid}/undo")
    assert r.status_code == 200, r.text
    assert {x["kind"] for x in r.json()["removed"]} >= {"finding", "asset"}
    assert await _fresh(db_session, Finding, Finding.engagement_id == eng.id) == []
    scan = (await _fresh(db_session, ScanImport, ScanImport.id == sid))[0]
    assert scan.undone_at is not None and scan.undone_by == admin.id


async def test_unknown_scan_import_is_404(client, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    assert (await client.get(f"/imports/scans/{uuid.uuid4()}/records")).status_code == 404
    assert (await client.post(f"/imports/scans/{uuid.uuid4()}/undo")).status_code == 404


# ── Preview: what a duplicate will do ────────────────────────────────────────

async def test_preview_says_what_a_duplicate_does(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    await _import(client, eng.id, "a.xml", _nmap("10.8.0.1", 22))
    await _import(client, eng.id, "n.jsonl", _nuclei("10.8.0.1"))

    r = await client.post("/imports/preview", data={"engagement_id": eng.id},
                          files={"file": ("b.xml", _nmap("10.8.0.1", 22, 80, 443), "application/xml")})
    assert r.status_code == 200, r.text
    (asset,) = r.json()["assets"]
    assert asset["is_duplicate"] and (asset["new_port_count"], asset["known_port_count"]) == (2, 1)

    r = await client.post("/imports/preview", data={"engagement_id": eng.id},
                          files={"file": ("m.jsonl", _nuclei("10.8.0.1", "10.8.0.2"), "application/json")})
    (finding,) = r.json()["findings"]
    assert finding["is_duplicate"] and finding["new_asset_link_count"] == 1
    assert sorted(finding["affected_assets"]) == ["10.8.0.1", "10.8.0.2"]
