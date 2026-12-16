"""Internal-only operator notes on finding / test case templates.

The notes round-trip on the template, reach records made from it live
(``/{findings,testcases}/{id}/template-drift``, only while the caller can
see the template), travel in the template import / export document and in
revision snapshots, and never reach client output: every report format,
template variables and the AI draft context leave them out."""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from types import SimpleNamespace

import pytest

from models.report_layout import ReportLayout, ReportSection, SectionType
from tests.factories import _grant, _make_engagement

NOTES = "OPNOTE-7f3a: grab the SMB negotiate pcap; DC01 lies about signing"
TC_NOTES = "OPNOTE-91bc: run from a domain-joined host, else it false-negatives"


async def _finding_template(client, **body):
    r = await client.post("/finding-templates", json={
        "title": f"SMB signing {uuid.uuid4().hex[:6]}", "description": "Signing not required.",
        "impact": "Relay.", "mitigations": "Require signing.", "internal_notes": NOTES, **body})
    assert r.status_code == 201, r.text
    return r.json()


async def _testcase_template(client, **body):
    r = await client.post("/testcase-templates", json={
        "title": f"DCSync {uuid.uuid4().hex[:6]}", "category": "Credential Access",
        "description": "Replicate secrets.", "steps": "1. secretsdump", "internal_notes": TC_NOTES, **body})
    assert r.status_code == 201, r.text
    return r.json()


# ── the field itself ──────────────────────────────────────────────────────

async def test_round_trip_update_clear_and_cap(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    ft = await _finding_template(client)
    assert ft["internal_notes"] == NOTES
    assert (await client.get(f"/finding-templates/{ft['id']}")).json()["internal_notes"] == NOTES
    r = await client.put(f"/finding-templates/{ft['id']}", json={"internal_notes": "changed"})
    assert r.status_code == 200 and r.json()["internal_notes"] == "changed"
    r = await client.put(f"/finding-templates/{ft['id']}", json={"internal_notes": None})
    assert r.json()["internal_notes"] is None
    # The picker list carries them (shown in its preview).
    await client.put(f"/finding-templates/{ft['id']}", json={"internal_notes": NOTES})
    r = await client.get("/finding-templates", params={"q": ft["title"]})
    assert next(t for t in r.json()["items"] if t["id"] == ft["id"])["internal_notes"] == NOTES

    tc = await _testcase_template(client)
    assert tc["internal_notes"] == TC_NOTES
    r = await client.put(f"/testcase-templates/{tc['id']}", json={"internal_notes": "x"})
    assert r.json()["internal_notes"] == "x"

    from schemas._field_limits import DESCRIPTION
    r = await client.put(f"/finding-templates/{ft['id']}", json={"internal_notes": "a" * (DESCRIPTION + 1)})
    assert r.status_code == 422
    r = await client.put(f"/testcase-templates/{tc['id']}", json={"internal_notes": "a" * (DESCRIPTION + 1)})
    assert r.status_code == 422


# ── on records made from the template (read live) ─────────────────────────

async def test_records_read_the_notes_live_while_the_template_is_visible(
        client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    author = await make_user()
    await _grant(db_session, author, "template_view")
    eng = await _make_engagement(db_session)

    # Someone else's template, published by a curator.
    authenticate_as(author)
    ft = await _finding_template(client)
    tc = await _testcase_template(client)
    for root, t in (("finding-templates", ft), ("testcase-templates", tc)):
        r = await client.post(f"/{root}/{t['id']}/submit")
        assert r.status_code == 200, r.text
    authenticate_as(admin)
    for root, t in (("finding-templates", ft), ("testcase-templates", tc)):
        row = (await client.get(f"/{root}/{t['id']}")).json()
        if row["status"] == "SUBMITTED":
            r = await client.post(f"/{root}/{t['id']}/approve", json={"expected_updated_at": row["updated_at"]})
            assert r.status_code == 200, r.text

    r = await client.post("/findings", json={"engagement_id": eng.id, "title": ft["title"],
                                             "description": ft["description"], "severity": "MEDIUM",
                                             "template_id": ft["id"]})
    assert r.status_code == 201, r.text
    finding = r.json()
    # Not copied onto the record.
    assert "internal_notes" not in finding and NOTES not in json.dumps(finding)
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": tc["title"],
                                              "category": tc["category"], "description": "d",
                                              "template_id": tc["id"]})
    assert r.status_code == 201, r.text
    testcase = r.json()
    assert TC_NOTES not in json.dumps(testcase)

    drift = (await client.get(f"/findings/{finding['id']}/template-drift")).json()
    assert drift["visible"] is True and drift["internal_notes"] == NOTES
    drift = (await client.get(f"/testcases/{testcase['id']}/template-drift")).json()
    assert drift["visible"] is True and drift["internal_notes"] == TC_NOTES

    # Live: an edit to the template's notes reaches the existing record.
    await client.put(f"/finding-templates/{ft['id']}", json={"internal_notes": "updated note"})
    drift = (await client.get(f"/findings/{finding['id']}/template-drift")).json()
    assert drift["internal_notes"] == "updated note"
    assert "internal_notes" in drift["changed_fields"]

    # Unpublished (back to SUBMITTED: curators still see it), then withdrawn
    # to the author's draft: the record's viewer can't see the template any
    # more, so no notes.
    for root, t in (("finding-templates", ft), ("testcase-templates", tc)):
        assert (await client.post(f"/{root}/{t['id']}/unpublish")).status_code == 200
    drift = (await client.get(f"/findings/{finding['id']}/template-drift")).json()
    assert drift["visible"] is True and drift["internal_notes"] == "updated note"
    authenticate_as(author)
    for root, t in (("finding-templates", ft), ("testcase-templates", tc)):
        r = await client.post(f"/{root}/{t['id']}/withdraw")
        assert r.status_code == 200, r.text
    authenticate_as(admin)
    drift = (await client.get(f"/findings/{finding['id']}/template-drift")).json()
    assert drift["visible"] is False and drift.get("internal_notes") is None
    drift = (await client.get(f"/testcases/{testcase['id']}/template-drift")).json()
    assert drift["visible"] is False and drift.get("internal_notes") is None

    # Someone without finding_view on the engagement gets nothing at all.
    authenticate_as(await make_user())
    assert (await client.get(f"/findings/{finding['id']}/template-drift")).status_code == 403


# ── never in client output ────────────────────────────────────────────────

def _docx_text(content: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(content))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts += [c.text for c in row.cells]
    return "\n".join(parts)


def _pdf_text(pdf: bytes) -> str:
    from tests.report_factories import pdf_pages_text
    return "\n".join(pdf_pages_text(pdf))


def _zip_text(content: bytes) -> str:
    zf = zipfile.ZipFile(io.BytesIO(content))
    return "\n".join(zf.read(n).decode("utf-8", "replace") for n in zf.namelist())


def _flat(text: str) -> str:
    """Whitespace-insensitive (PDF / HTML wrap lines)."""
    return re.sub(r"\s+", "", text)


@pytest.fixture
def mem_storage(monkeypatch):
    from utils.storage import storage_service
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type=None):
        store[key] = body
        return key

    async def download_file(key):
        return store[key]
    monkeypatch.setattr(storage_service, "upload_file", upload_file)
    monkeypatch.setattr(storage_service, "download_file", download_file)
    return store


@pytest.mark.parametrize("fmt", ["markdown", "html", "pdf", "docx", "json_zip", "json_layout_zip"])
async def test_notes_absent_from_every_report_format(fmt, client, db_session, make_user, authenticate_as,
                                                     mem_storage):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session, name="Op Notes")
    ft = await _finding_template(client, title="Unsigned SMB sessions")
    tc = await _testcase_template(client, title="Replicate directory secrets")
    await client.post(f"/finding-templates/{ft['id']}/approve")
    await client.post(f"/testcase-templates/{tc['id']}/approve")
    r = await client.post("/findings", json={
        "engagement_id": eng.id, "title": ft["title"], "description": ft["description"],
        "impact": ft["impact"], "mitigations": ft["mitigations"], "severity": "HIGH",
        "template_id": ft["id"]})
    assert r.status_code == 201, r.text
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": tc["title"],
                                              "category": tc["category"], "description": tc["description"],
                                              "steps": tc["steps"], "template_id": tc["id"]})
    assert r.status_code == 201, r.text

    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    for kind, title in ((SectionType.FINDINGS, "Findings"), (SectionType.TESTCASES, "Tests")):
        db_session.add(ReportSection(report_layout_id=layout.id, section_type=kind, title=title))
    await db_session.flush()

    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                     "report_format": fmt})
    assert r.status_code == 200, r.text
    if fmt == "pdf":
        text = _pdf_text(r.content)
    elif fmt == "docx":
        text = _docx_text(r.content)
    elif fmt in ("json_zip", "json_layout_zip"):
        text = _zip_text(r.content)
    else:
        text = r.content.decode("utf-8", "replace")

    # The record made from the template is in the report (the check isn't vacuous)...
    if fmt != "pdf":  # PDF text runs are split per line / glyph run
        assert "Unsigned SMB sessions" in text
    else:
        assert _flat("Unsigned SMB") in _flat(text)
    # ...and the template's operator notes are not, in any form.
    for marker in ("OPNOTE-7f3a", "OPNOTE-91bc", "DC01 lies", "domain-joined host"):
        assert marker not in text and _flat(marker) not in _flat(text), f"{marker} leaked into {fmt}"


async def test_notes_stay_out_of_ai_draft_context_and_template_variables(
        client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    ft = await _finding_template(client)
    tc = await _testcase_template(client)

    from utils.ai_draft import DRAFT_FIELDS, build_context
    for rt, rid in (("finding_template", ft["id"]), ("testcase_template", tc["id"])):
        assert "internal_notes" not in DRAFT_FIELDS[rt]
        req = SimpleNamespace(resource_type=rt, resource_id=rid, section_title=None, engagement_id=None,
                              record_context=None)
        ctx = await build_context(req, "description", db_session, admin)
        text = "\n".join(f"{p.heading}\n{p.body}" for p in ctx.parts)
        assert "Relay." in text or "secretsdump" in text  # the other fields are there
        assert "OPNOTE" not in text

    # Template variables resolve only the client-facing text fields.
    from schemas.template_variables import TemplateVariablesResolve
    assert "internal_notes" not in TemplateVariablesResolve.model_fields


# ── import / export ───────────────────────────────────────────────────────

async def test_transfer_round_trip_carries_the_notes(client, db_session, make_user, authenticate_as):
    from sqlalchemy import select
    from models.finding_template import FindingTemplate
    from models.testcase_template import TestCaseTemplate
    alice = await make_user(role="operator")
    await _grant(db_session, alice, "template_view")
    authenticate_as(alice)
    ft = await _finding_template(client, title="Transfer FT")
    plain = await _finding_template(client, title="Transfer FT plain", internal_notes=None)
    tc = await _testcase_template(client, title="Transfer TC")

    r = await client.post("/template-transfer/export", json={"type": "finding", "ids": [ft["id"], plain["id"]]})
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["version"] == 1
    by_title = {t["title"]: t for t in doc["finding_templates"]}
    assert by_title["Transfer FT"]["internal_notes"] == NOTES
    # Empty notes leave the key out, so an older (key-refusing) reader still imports it.
    assert "internal_notes" not in by_title["Transfer FT plain"]

    # Identical when nothing changed; a notes-only change is a conflict showing the diff.
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    assert {i["action"] for i in p["items"]} == {"identical"}
    by_title["Transfer FT"]["internal_notes"] = "imported note"
    p = (await client.post("/template-transfer/import/preview", json=doc)).json()
    item = next(i for i in p["items"] if i["name"] == "Transfer FT")
    assert item["action"] == "conflict" and item["diff"]["internal_notes"] == {"old": NOTES, "new": "imported note"}
    r = await client.post("/template-transfer/import", json={"document": doc, "decisions": {"Transfer FT": "replace"}})
    assert r.status_code == 200, r.text
    row = (await db_session.execute(select(FindingTemplate).where(FindingTemplate.id == ft["id"]))).scalar_one()
    await db_session.refresh(row)
    assert row.internal_notes == "imported note"

    # Test case templates too; into a library without it, the notes land on the new row.
    r = await client.post("/template-transfer/export", json={"type": "testcase", "ids": [tc["id"]]})
    tdoc = r.json()
    assert tdoc["testcase_templates"][0]["internal_notes"] == TC_NOTES
    await client.delete(f"/testcase-templates/{tc['id']}")
    r = await client.post("/template-transfer/import", json={"document": tdoc})
    assert r.status_code == 200 and r.json()["created"] == 1, r.text
    new = (await db_session.execute(select(TestCaseTemplate).where(TestCaseTemplate.title == "Transfer TC"))).scalar_one()
    assert new.internal_notes == TC_NOTES

    # A document from before the field (no key) still imports.
    old_doc = {"kind": "redwire-template-export", "version": 1, "type": "finding", "finding_templates": [
        {"title": "Legacy FT", "category": "Web", "description": "d", "attack_technique_ids": []}]}
    r = await client.post("/template-transfer/import", json={"document": old_doc})
    assert r.status_code == 200 and r.json()["created"] == 1, r.text


# ── revision history ──────────────────────────────────────────────────────

@pytest.mark.parametrize("kind,root", [("finding", "finding-templates"), ("testcase", "testcase-templates")])
async def test_revisions_snapshot_and_diff_the_notes(kind, root, client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    t = await (_finding_template(client) if kind == "finding" else _testcase_template(client))
    original = t["internal_notes"]
    assert (await client.post(f"/{root}/{t['id']}/approve")).status_code == 200
    r = await client.put(f"/{root}/{t['id']}", json={"internal_notes": "verify with nxc first"})
    assert r.status_code == 200, r.text

    revs = (await client.get(f"/{root}/{t['id']}/revisions")).json()["items"]
    assert [v["revision"] for v in revs] == [2, 1]
    assert revs[0]["changed_fields"] == ["internal_notes"]
    r = await client.get(f"/{root}/{t['id']}/revisions/diff", params={"from": 1, "to": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["changes"] == [{"field": "internal_notes", "before": original, "after": "verify with nxc first"}]
    assert body["to_revision"]["snapshot"]["internal_notes"] == "verify with nxc first"
