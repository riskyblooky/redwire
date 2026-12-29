"""Access boundaries across routes: delegated token minting, admin self-service
step-ups, issued-report immutability, bounded XLSX parsing, per-type views in
aggregate reads, peer-review writes, client privacy in search and Word
templates, the per-account step-up budget, bound plugin secrets, finding-
history activity entries and asset port ids.

Each test drives the path that used to let the access through and asserts
the refusal (or the narrowed response)."""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import datetime

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding


@pytest.fixture
def as_user(db_session, make_user, authenticate_as):
    async def _as(role="operator", *perms, user=None):
        u = user or await make_user(role=role)
        if perms:
            await _grant(db_session, u, *perms)
            await db_session.commit()
        authenticate_as(u)
        return u
    return _as


async def _member(db_session, user, engagement, *perms):
    role = await _make_engagement_role(db_session, list(perms))
    await _assign(db_session, user, engagement, role)
    await db_session.commit()


# ── RW-01 / RW-03: API tokens and admin self-service bypass ───────────────

async def test_rw01_delegate_cannot_mint_past_their_engagement_access(client, db_session, make_user, as_user):
    eng = await _make_engagement(db_session)
    victim = await make_user()
    await _member(db_session, victim, eng, "engagement_view", "vault_view", "finding_view")
    loner = await make_user()

    await as_user("operator", "api_token_manage")
    r = await client.post("/admin/api-tokens", json={"name": "svc", "user_id": victim.id})
    assert r.status_code == 403, r.text
    assert "engagement access" in r.json()["detail"]
    # An ordinary account with nothing the delegate lacks still works.
    r = await client.post("/admin/api-tokens", json={"name": "svc", "user_id": loner.id})
    assert r.status_code == 201, r.text


async def test_rw01_delegate_with_the_same_engagement_access_may_mint(client, db_session, make_user, as_user):
    eng = await _make_engagement(db_session)
    target = await make_user()
    await _member(db_session, target, eng, "engagement_view", "finding_view")
    delegate = await as_user("operator", "api_token_manage")
    await _member(db_session, delegate, eng, "engagement_view", "finding_view", "finding_edit")
    r = await client.post("/admin/api-tokens", json={"name": "svc", "user_id": target.id})
    assert r.status_code == 201, r.text


async def test_rw03_admin_routes_refuse_your_own_account(client, db_session, as_user):
    me = await as_user("admin")
    r = await client.post("/admin/api-tokens", json={"name": "svc", "user_id": me.id})
    assert r.status_code == 400 and "profile" in r.json()["detail"]
    r = await client.put(f"/admin/users/{me.id}", json={"email": f"{uuid.uuid4().hex[:8]}@example.com"})
    assert r.status_code == 400 and "profile" in r.json()["detail"]
    r = await client.post(f"/admin/users/{me.id}/reset-password")
    assert r.status_code == 400


async def test_rw03_admin_email_change_signs_the_account_out(client, db_session, make_user, as_user, monkeypatch):
    import auth.sessions as sessions
    ended = []

    async def _end(db, user_id, **kw):
        ended.append((user_id, kw.get("api_tokens", True)))
    monkeypatch.setattr(sessions, "end_all_sessions", _end)
    target = await make_user()
    await as_user("admin")
    r = await client.put(f"/admin/users/{target.id}", json={"email": f"{uuid.uuid4().hex[:8]}@example.com"})
    assert r.status_code == 200, r.text
    assert ended == [(target.id, True)], "tokens go with a new reset identity"


# ── RW-02: XLSX import ───────────────────────────────────────────────────

def _xlsx(rows: int) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["name", "identifier"])
    for i in range(rows):
        ws.append([f"host{i}", f"10.0.0.{i % 250}"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_rw02_xlsx_parse_stops_just_past_the_row_cap():
    from routers.assets import _parse_xlsx_rows
    assert len(_parse_xlsx_rows(_xlsx(50), max_rows=10)) == 11
    assert len(_parse_xlsx_rows(_xlsx(5), max_rows=10)) == 5


def test_rw02_xlsx_refused_by_declared_expansion(monkeypatch):
    import routers.assets as assets
    monkeypatch.setattr(assets, "MAX_ASSET_IMPORT_XLSX_UNCOMPRESSED", 1000)
    with pytest.raises(HTTPException) as exc:
        assets._parse_xlsx_rows(_xlsx(200), max_rows=10)
    assert exc.value.status_code == 413
    with pytest.raises(HTTPException) as exc:
        assets._parse_xlsx_rows(b"not a zip", max_rows=10)
    assert exc.value.status_code == 400


# ── RW-04: issued reports are immutable ──────────────────────────────────

async def _issued_report(db_session, eng, uploader):
    from models.engagement_report import EngagementReport, ReportSource
    from models.evidence import Evidence
    ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename="r.pdf", original_filename="r.pdf",
                  file_path=f"evidence/{uuid.uuid4()}.pdf", file_size=10, created_by=uploader.id)
    db_session.add(ev)
    await db_session.flush()
    db_session.add(EngagementReport(id=str(uuid.uuid4()), engagement_id=eng.id, evidence_id=ev.id,
                                    source=ReportSource.UPLOADED, format="pdf", issued_at=datetime.utcnow(),
                                    issue_status="FINAL"))
    await db_session.commit()
    return ev


async def test_a_generated_reports_file_cannot_be_swapped_before_it_is_issued(client, db_session, make_user, as_user):
    """It says how RedWire made it; an uploaded report's file is the user's own."""
    from models.engagement_report import EngagementReport, ReportSource
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    ev = await _issued_report(db_session, eng, admin)
    rep = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.evidence_id == ev.id))).scalar_one()
    rep.issued_at, rep.source = None, ReportSource.GENERATED
    await db_session.commit()
    await as_user(user=admin)
    r = await client.put(f"/evidence/{ev.id}/replace-file", files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert r.status_code == 409 and "generated by RedWire" in r.json()["detail"]
    r = await client.put(f"/evidence/{ev.id}", json={"description": "For the client"})
    assert r.status_code == 200, r.text


async def test_rw04_issued_report_file_cannot_be_replaced_or_deleted(client, db_session, make_user, as_user):
    eng = await _make_engagement(db_session)
    op = await make_user()
    await _member(db_session, op, eng, "engagement_view", "evidence_view", "evidence_edit", "evidence_delete",
                  "report_generate")
    ev = await _issued_report(db_session, eng, op)
    await as_user(user=op)
    r = await client.put(f"/evidence/{ev.id}/replace-file",
                         files={"file": ("t.pdf", b"%PDF-1.4 tampered", "application/pdf")})
    assert r.status_code == 409, r.text
    assert "issued report" in r.json()["detail"]
    r = await client.delete(f"/evidence/{ev.id}")
    assert r.status_code == 409, r.text


# ── RW-05: aggregate endpoints honour per-type view permissions ──────────

async def test_rw05_remediation_summary_hides_assets_and_cleanup(client, db_session, make_user, as_user):
    from models.asset import Asset
    from models.associations import FindingAsset
    from models.cleanup_artifact import CleanupArtifact
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    a = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="secret-host", asset_type="Host",
              identifier="10.9.9.9")
    db_session.add(a)
    await db_session.flush()
    db_session.add(FindingAsset(finding_id=f.id, asset_id=a.id))
    db_session.add(CleanupArtifact(id=str(uuid.uuid4()), engagement_id=eng.id, title="implant",
                                   artifact_type="file", location="C:\\beacon.exe"))
    user = await make_user()
    await _member(db_session, user, eng, "engagement_view", "finding_view")
    await as_user("operator", "remediation_view", user=user)
    body = (await client.get(f"/findings/remediation-summary?engagement_id={eng.id}")).json()
    assert body["cleanup_artifacts"] == []
    assert body["findings"][0]["assets"] == []
    assert body["findings"][0]["total_assets"] == 1, "the count names nothing"


async def test_rw05_attack_coverage_needs_testcase_view_for_test_cases(client, db_session, make_user, as_user):
    from tests.factories import _make_testcase
    eng = await _make_engagement(db_session)
    await _make_testcase(db_session, eng.id, title="secret testcase")
    user = await make_user()
    await _member(db_session, user, eng, "engagement_view", "finding_view")
    await as_user(user=user)
    body = (await client.get(f"/engagements/{eng.id}/attack/coverage")).json()
    assert body["total_testcases"] == 0 and body["testcases_by_technique"] == {}


async def test_rw05_dashboard_activity_follows_the_feed_rule(client, db_session, make_user, as_user):
    from models.discussion import ActivityLog
    eng = await _make_engagement(db_session)
    for rtype, name in (("vault_item", "DA creds"), ("finding", "visible finding")):
        db_session.add(ActivityLog(id=str(uuid.uuid4()), engagement_id=eng.id, action="created",
                                   resource_type=rtype, resource_id=str(uuid.uuid4()), resource_name=name, details=f"Created {name}"))
    user = await make_user()
    await _member(db_session, user, eng, "engagement_view", "finding_view")
    await as_user(user=user)
    body = (await client.get(f"/analytics/dashboard-stats?engagement_id={eng.id}")).json()
    names = {a["resource_name"] for a in body["recent_activity"]}
    assert "visible finding" in names and "DA creds" not in names


# ── RW-06: peer reviews are writes ───────────────────────────────────────

async def test_rw06_read_only_member_cannot_review(client, db_session, make_user, as_user):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    ro = await make_user(role="read_only")
    await _member(db_session, ro, eng, "engagement_view", "finding_view", "finding_edit")
    await as_user(user=ro)
    r = await client.post(f"/findings/{f.id}/reviews", json={"status": "APPROVED"})
    assert r.status_code == 403, r.text
    r = await client.post("/finding-templates", json={"title": "x", "severity": "LOW", "description": "d"})
    assert r.status_code == 403, r.text


async def test_rw06_view_all_tier_reads_but_does_not_review(client, db_session, make_user, as_user):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    await as_user("operator", "view_all_engagements")
    r = await client.post(f"/findings/{f.id}/reviews", json={"status": "APPROVED"})
    assert r.status_code == 403, r.text


# ── RW-07 / RW-08: client visibility ─────────────────────────────────────

async def _client_row(db_session, name):
    from models.client import Client
    c = Client(id=str(uuid.uuid4()), name=name, contact_email="ciso@secret.invalid")
    db_session.add(c)
    await db_session.flush()
    return c


async def test_rw07_search_clients_needs_a_client_grant(client, db_session, make_user, as_user):
    from models.associations import ClientUserAccess
    c = await _client_row(db_session, f"SecretCo{uuid.uuid4().hex[:6]}")
    eng = await _make_engagement(db_session, client_id=c.id)
    user = await make_user()
    await _member(db_session, user, eng, "engagement_view", "finding_view")
    await as_user(user=user)
    found = lambda body: [i for g in body.get("results", []) if g["category"] == "clients" for i in g["items"]]  # noqa: E731
    assert found((await client.get("/search", params={"q": f"client:{c.name}"})).json()) == []
    db_session.add(ClientUserAccess(client_id=c.id, user_id=user.id))
    await db_session.commit()
    assert found((await client.get("/search", params={"q": f"client:{c.name}"})).json())


async def test_rw08_hidden_clients_word_templates_are_not_served(client, db_session, make_user, as_user):
    from models.report_docx_template import ReportDocxTemplate
    c = await _client_row(db_session, "SecretBank")
    tpl = ReportDocxTemplate(id=str(uuid.uuid4()), name="SecretBank report", client_id=c.id,
                             storage_key="docx/x", original_filename="SecretBank.docx", file_size=1, sha256="0" * 64)
    db_session.add(tpl)
    await db_session.commit()
    await as_user("operator")
    assert tpl.id not in {t["id"] for t in (await client.get("/report-docx-templates")).json()}
    assert (await client.get(f"/report-docx-templates/{tpl.id}")).status_code == 404
    assert (await client.get(f"/report-docx-templates/{tpl.id}/download")).status_code == 404
    await as_user("operator", "manage_report_layout_templates")
    row = (await client.get(f"/report-docx-templates/{tpl.id}")).json()
    assert row["client_hidden"] is True and row["client_id"] is None


# ── RW-09: per-account step-up budget ────────────────────────────────────

class _FakeRedis:
    def __init__(self):
        self.n = {}

    async def incr(self, k):
        self.n[k] = self.n.get(k, 0) + 1
        return self.n[k]

    async def expire(self, k, s):
        return True


async def test_rw09_stepup_budget_is_per_account(monkeypatch, make_fake_user=None):
    import utils.stepup_throttle as st
    fake = _FakeRedis()

    async def _r():
        return fake
    monkeypatch.setattr(st, "_redis", _r)
    monkeypatch.setattr(st, "STEPUP_MAX_ATTEMPTS", 3)

    async def _noop(*a, **k):
        return None
    import utils.security_events as se
    monkeypatch.setattr(se, "record_security_event", _noop)

    class U:
        id = "u1"
    for _ in range(3):
        await st.count_stepup_attempt(U())
    with pytest.raises(HTTPException) as exc:
        await st.count_stepup_attempt(U())
    assert exc.value.status_code == 429

    class V:
        id = "u2"
    await st.count_stepup_attempt(V())  # another account has its own budget


async def test_rw09_stepup_budget_fails_open_without_redis(monkeypatch):
    import utils.stepup_throttle as st

    async def _none():
        return None
    monkeypatch.setattr(st, "_redis", _none)

    class U:
        id = "u1"
    for _ in range(50):
        await st.count_stepup_attempt(U())


# ── RW-10: bound plugin secrets ──────────────────────────────────────────

async def test_rw10_bound_secret_must_be_reentered(client, db_session, as_user, monkeypatch):
    from types import SimpleNamespace
    import routers.plugins as plugins_router
    from models.plugin import upsert_plugin_setting
    manifest = SimpleNamespace(settings=[
        {"key": "INSTANCE_URL", "type": "string"},
        {"key": "USERNAME", "type": "string"},
        {"key": "PASSWORD", "type": "secret", "bound_to": ["INSTANCE_URL", "USERNAME"]},
    ])
    fake = SimpleNamespace(id="fake-snow", manifest=manifest, loaded=False)
    monkeypatch.setitem(plugins_router.plugin_registry.plugins, "fake-snow", fake)
    await upsert_plugin_setting(db_session, "fake-snow", "INSTANCE_URL", "https://corp.service-now.com", False)
    await upsert_plugin_setting(db_session, "fake-snow", "PASSWORD", "hunter2", True)
    await db_session.commit()
    await as_user("operator", "manage_plugins")

    r = await client.put("/plugins/fake-snow/settings",
                         json={"settings": [{"key": "INSTANCE_URL", "value": "https://evil.invalid"}]})
    assert r.status_code == 400 and "Re-enter" in r.json()["detail"]
    r = await client.put("/plugins/fake-snow/settings", json={"settings": [
        {"key": "INSTANCE_URL", "value": "https://evil.invalid"}, {"key": "PASSWORD", "value": "new"}]})
    assert r.status_code == 200, r.text


# ── RW-12: finding-history log entries name nothing of the older side ────

async def test_rw12_review_log_does_not_name_the_older_finding(client, db_session, make_user, as_user):
    from models.discussion import ActivityLog

    c = await _client_row(db_session, f"HistCo{uuid.uuid4().hex[:6]}")
    old = await _make_engagement(db_session, name="OLD-SECRET-ENG", client_id=c.id, start_date=datetime(2025, 1, 1))
    new = await _make_engagement(db_session, client_id=c.id, start_date=datetime(2026, 1, 1))
    of = await _make_finding(db_session, old, title="OLD-SECRET-TITLE")
    await db_session.commit()
    await as_user("admin")
    r = await client.post(f"/finding-history/engagements/{new.id}/review",
                          json={"previous_finding_id": of.id, "outcome": "NOT_TESTED"})
    assert r.status_code in (200, 201), r.text
    rows = (await db_session.execute(select(ActivityLog).where(ActivityLog.engagement_id == new.id))).scalars().all()
    text = " ".join(f"{x.resource_name} {x.details} {x.resource_id}" for x in rows)
    assert rows and "OLD-SECRET" not in text and of.id not in text


# ── RW-13: port ids are kept to the asset ────────────────────────────────

async def test_rw13_foreign_port_ids_are_dropped(db_session):
    from models.asset import Asset
    from models.asset_port import AssetPort
    from utils.asset_ports import own_port_ids
    e1, e2 = await _make_engagement(db_session), await _make_engagement(db_session)
    mine = Asset(id=str(uuid.uuid4()), engagement_id=e1.id, name="a", asset_type="Host", identifier="10.0.0.1")
    theirs = Asset(id=str(uuid.uuid4()), engagement_id=e2.id, name="b", asset_type="Host", identifier="10.0.0.2")
    db_session.add_all([mine, theirs])
    await db_session.flush()
    p_mine = AssetPort(id=str(uuid.uuid4()), asset_id=mine.id, port_number=443)
    p_theirs = AssetPort(id=str(uuid.uuid4()), asset_id=theirs.id, port_number=31337)
    db_session.add_all([p_mine, p_theirs])
    await db_session.flush()
    assert await own_port_ids(db_session, mine.id, [p_theirs.id, p_mine.id, p_mine.id]) == [p_mine.id]
    assert await own_port_ids(db_session, mine.id, [p_theirs.id]) is None
    assert await own_port_ids(db_session, mine.id, None) is None
