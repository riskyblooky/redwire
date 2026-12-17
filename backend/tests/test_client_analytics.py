"""GET /clients/{id}/analytics and the /stats client filter.

A parent client (two engagements) with a child client (one engagement),
seeded with fixed dates so every number below is worked out by hand:

    E1  parent  2025-01-10  f1 CRITICAL CLOSED  2025-01-12 → 01-22 (10 d)  template T
                            f2 HIGH     CLOSED  2025-01-15 → 03-16 (60 d)  "SMB Signing Disabled (#1)"
                            f3 LOW      WITHDRAWN (excluded everywhere)
    E2  parent  2025-03-01  f4 CRITICAL OPEN    now-10 d                    template T
                            f5 HIGH     RISK_ACCEPTED 2025-03-05 → 04-05
                            f6 MEDIUM   OPEN    now-45 d                    "smb signing disabled"
    E3  child   2025-05-01  f7 MEDIUM   IN_REVIEW now-100 d
                            f8 LOW      OPEN    now-200 d                   "SMB signing disabled [2]"
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from models.associations import ClientUserAccess
from models.client import Client
from models.finding import Finding, Severity
from models.finding_template import FindingTemplate
from models.permission import Permission
from models.template_status import TemplateStatus
from models.testcase import TestCase as CaseRow
from utils.client_analytics import normalise_title
from utils.timeutil import utcnow
from tests.factories import _assign, _make_engagement, _make_engagement_role


def test_normalise_title():
    assert normalise_title("SMB Signing Disabled (#24)") == "smb signing disabled"
    assert normalise_title("  smb   signing-disabled [2] ") == "smb signing disabled"
    assert normalise_title("SMB signing disabled #3") == "smb signing disabled"
    assert normalise_title("Outdated Windows 10") == "outdated windows 10"  # a bare number stays
    assert normalise_title("Weak TLS (2) (#5)") == "weak tls"


async def _seed(db_session):
    parent = Client(id=str(uuid.uuid4()), name=f"Parent {uuid.uuid4().hex[:6]}")
    db_session.add(parent)
    await db_session.flush()
    child = Client(id=str(uuid.uuid4()), name=f"Child {uuid.uuid4().hex[:6]}", parent_id=parent.id)
    db_session.add(child)
    await db_session.flush()
    e1 = await _make_engagement(db_session, name="E1 alpha", client_id=parent.id, start_date=datetime(2025, 1, 10))
    e2 = await _make_engagement(db_session, name="E2 bravo", client_id=parent.id, start_date=datetime(2025, 3, 1))
    e3 = await _make_engagement(db_session, name="E3 charlie", client_id=child.id, start_date=datetime(2025, 5, 1))
    tpl = FindingTemplate(id=str(uuid.uuid4()), title="Default creds", description="d",
                          status=TemplateStatus.PUBLISHED)
    db_session.add(tpl)
    await db_session.flush()

    now = utcnow()
    edit = now  # updated_at: "last edited" today, nowhere near the close dates

    def f(eng, title, sev, status, created, closed=None, template=None):
        return Finding(id=str(uuid.uuid4()), engagement_id=eng.id, title=title, description="d",
                       severity=sev, status=status, created_at=created, updated_at=edit,
                       closed_at=closed, status_changed_at=closed or created, source_template_id=template)

    db_session.add_all([
        f(e1, "Default creds on Jenkins", Severity.CRITICAL, "CLOSED",
          datetime(2025, 1, 12), datetime(2025, 1, 22), tpl.id),
        f(e1, "SMB Signing Disabled (#1)", Severity.HIGH, "CLOSED", datetime(2025, 1, 15), datetime(2025, 3, 16)),
        f(e1, "Withdrawn thing", Severity.LOW, "WITHDRAWN", datetime(2025, 1, 20)),
        f(e2, "Jenkins default credentials", Severity.CRITICAL, "OPEN", now - timedelta(days=10), None, tpl.id),
        f(e2, "Accepted risk", Severity.HIGH, "RISK_ACCEPTED", datetime(2025, 3, 5), datetime(2025, 4, 5)),
        f(e2, "smb signing disabled", Severity.MEDIUM, "OPEN", now - timedelta(days=45)),
        f(e3, "Something in review", Severity.MEDIUM, "IN_REVIEW", now - timedelta(days=100)),
        f(e3, "SMB signing disabled [2]", Severity.LOW, "OPEN", now - timedelta(days=200)),
    ])

    def tc(eng, executed, result):
        return CaseRow(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                           is_executed=executed, detection_result=result)
    db_session.add_all([
        tc(e1, True, "DETECTED"), tc(e1, True, "NOT_DETECTED"), tc(e1, False, "NOT_ASSESSED"),
        tc(e2, True, "PARTIAL"), tc(e2, True, "DETECTED"),
    ])
    await db_session.flush()
    return parent, child, (e1, e2, e3), tpl


async def test_analytics_numbers(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    parent, child, (e1, e2, e3), tpl = await _seed(db_session)

    r = await client.get(f"/clients/{parent.id}/analytics", params={"from": "2025-01-01", "to": "2025-04-30"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["range_start"], d["range_end"], d["include_descendants"]) == ("2025-01-01", "2025-04-30", True)

    rem = d["remediation"]
    assert (rem["counted"], rem["fixed"], rem["resolved"], rem["open"]) == (7, 2, 3, 4)
    assert rem["remediation_rate"] == 28.6  # 2 fixed / 7 counted
    assert rem["mttr_days"] == 35.0  # (10 + 60) / 2, from closed_at, not updated_at
    mttr = {m["severity"]: (m["mttr_days"], m["count"]) for m in rem["mttr_by_severity"]}
    assert mttr["CRITICAL"] == (10.0, 1) and mttr["HIGH"] == (60.0, 1) and mttr["MEDIUM"] == (None, 0)
    ageing = {b["bucket"]: b for b in rem["ageing"]}
    assert ageing["lt_30"]["by_severity"]["CRITICAL"] == 1 and ageing["lt_30"]["total"] == 1
    assert ageing["30_90"]["by_severity"]["MEDIUM"] == 1 and ageing["30_90"]["total"] == 1
    assert ageing["90_180"]["by_severity"]["MEDIUM"] == 1 and ageing["90_180"]["total"] == 1
    assert ageing["gt_180"]["by_severity"]["LOW"] == 1 and ageing["gt_180"]["total"] == 1
    per = {p["engagement_id"]: p for p in rem["per_engagement"]}
    assert (per[e1.id]["counted"], per[e1.id]["fixed"], per[e1.id]["remediation_rate"], per[e1.id]["mttr_days"]) \
        == (2, 2, 100.0, 35.0)
    assert (per[e2.id]["counted"], per[e2.id]["fixed"], per[e2.id]["resolved"]) == (3, 0, 1)
    assert per[e3.id]["remediation_rate"] == 0.0

    months = [(m["month"], m["opened"], m["closed"], m["backlog"], m["critical_high_share"]) for m in d["monthly"]]
    assert months == [
        ("2025-01", 2, 1, 1, 100.0),
        ("2025-02", 0, 0, 1, 100.0),
        ("2025-03", 1, 1, 1, 100.0),
        ("2025-04", 0, 1, 0, None),
    ]

    det = {x["engagement_id"]: x for x in d["detection"]["engagements"]}
    assert [x["engagement_id"] for x in d["detection"]["engagements"]] == [e1.id, e2.id, e3.id]
    assert {k: det[e1.id][k] for k in ("total", "executed", "detected", "partial", "missed", "not_assessed",
                                        "assessed", "detection_rate")} == {
        "total": 3, "executed": 2, "detected": 1, "partial": 0, "missed": 1, "not_assessed": 1,
        "assessed": 2, "detection_rate": 50.0}
    assert (det[e2.id]["partial"], det[e2.id]["detected"], det[e2.id]["detection_rate"]) == (1, 1, 50.0)
    assert det[e3.id]["total"] == 0 and det[e3.id]["detection_rate"] is None
    ov = d["detection"]["overall"]
    assert (ov["total"], ov["executed"], ov["assessed"], ov["detected"], ov["detection_rate"]) == (5, 4, 4, 2, 50.0)

    rec = {g["group_by"]: g for g in d["recurring"]}
    assert d["recurring_total"] == 2 and set(rec) == {"template", "title"}
    t = rec["template"]
    assert t["template_id"] == tpl.id and t["severity"] == "CRITICAL" and t["still_open"] is True
    assert t["title"] == "Jenkins default credentials"  # as written in the latest engagement
    assert [(e["engagement_id"], e["status"], e["open"]) for e in t["engagements"]] == [
        (e1.id, "CLOSED", False), (e2.id, "OPEN", True)]
    n = rec["title"]
    assert n["key"] == "title:smb signing disabled" and n["engagement_count"] == 3
    assert n["severity"] == "HIGH" and n["still_open"] is True
    assert [e["name"] for e in n["engagements"]] == ["E1 alpha", "E2 bravo", "E3 charlie"]

    # This client only: the child's engagement drops out of everything.
    r = await client.get(f"/clients/{parent.id}/analytics",
                         params={"include_descendants": "false", "from": "2025-01-01", "to": "2025-04-30"})
    d = r.json()
    assert (d["remediation"]["counted"], d["remediation"]["open"]) == (5, 2)
    assert {b["bucket"]: b["total"] for b in d["remediation"]["ageing"]} == {
        "lt_30": 1, "30_90": 1, "90_180": 0, "gt_180": 0}
    assert len(d["detection"]["engagements"]) == 2
    assert {g["group_by"]: g["engagement_count"] for g in d["recurring"]} == {"template": 2, "title": 2}

    # The existing /stats MTTR now reads closed_at too.
    s = (await client.get(f"/clients/{parent.id}/stats")).json()
    assert s["mttr_days"] == 35.0


async def test_bad_range(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    parent, *_ = await _seed(db_session)
    r = await client.get(f"/clients/{parent.id}/analytics", params={"from": "2025-05-01", "to": "2025-01-01"})
    assert r.status_code == 400
    r = await client.get(f"/clients/{parent.id}/analytics", params={"from": "2000-01-01", "to": "2025-01-01"})
    assert r.status_code == 400
    r = await client.get(f"/clients/{parent.id}/analytics")  # default: the last 12 months
    assert r.status_code == 200 and len(r.json()["monthly"]) == 12


async def test_recurring_only_from_viewable_engagements(client, db_session, make_user, authenticate_as):
    parent, child, (e1, e2, e3), tpl = await _seed(db_session)
    op = await make_user(role="operator")
    db_session.add(ClientUserAccess(client_id=parent.id, user_id=op.id))
    role = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value, Permission.FINDING_VIEW.value])
    await _assign(db_session, op, e2, role)
    await _assign(db_session, op, e3, role)
    # On E1 without finding_view: the engagement, not its findings.
    eng_only = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value])
    await _assign(db_session, op, e1, eng_only)
    await db_session.flush()
    authenticate_as(op)

    r = await client.get(f"/clients/{parent.id}/analytics", params={"from": "2025-01-01", "to": "2025-04-30"})
    assert r.status_code == 200, r.text
    d = r.json()
    # Aggregates are the client's, as on /clients/{id}/stats.
    assert d["remediation"]["counted"] == 7
    # Recurring: E1 is out, so the template group (E1 + E2) no longer
    # recurs, and the title group spans E2 + E3 only.
    assert [g["group_by"] for g in d["recurring"]] == ["title"]
    g = d["recurring"][0]
    assert [e["engagement_id"] for e in g["engagements"]] == [e2.id, e3.id]
    assert g["severity"] == "MEDIUM"
    assert "Default creds on Jenkins" not in r.text
    assert all(e["name"] != "E1 alpha" for grp in d["recurring"] for e in grp["engagements"])


async def test_hidden_client_is_not_found(client, db_session, make_user, authenticate_as):
    parent, *_ = await _seed(db_session)
    authenticate_as(await make_user(role="operator"))
    # The client pages' visibility rule: a client you can't see is a 404
    # (the same answer as a missing one, so ids can't be probed).
    r = await client.get(f"/clients/{parent.id}/analytics")
    assert r.status_code == 404
    r = await client.get("/stats/overview", params={"client_id": parent.id})
    assert r.status_code == 404


async def test_stats_client_filter_and_grouping(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    parent, child, (e1, e2, e3), _ = await _seed(db_session)
    loose = await _make_engagement(db_session, client_name="Legacy Name Co", start_date=datetime(2025, 1, 1),
                                   end_date=datetime(2025, 1, 31))
    db_session.add(Finding(id=str(uuid.uuid4()), engagement_id=loose.id, title="x", description="d",
                           severity=Severity.LOW))
    await db_session.flush()

    ov = (await client.get("/stats/overview", params={"client_id": parent.id})).json()
    assert ov["total_findings"] == 8 and ov["total_engagements"] == 3  # child included
    ov = (await client.get("/stats/overview", params={"client_id": child.id})).json()
    assert ov["total_findings"] == 2 and ov["total_engagements"] == 1
    tc = (await client.get("/stats/testcase-stats", params={"client_id": parent.id})).json()
    assert (tc["total"], tc["detected"]) == (5, 2)
    sev = (await client.get("/stats/severity-distribution", params={"client_id": child.id})).json()
    assert {x["severity"]: x["count"] for x in sev["distribution"]} == {"MEDIUM": 1, "LOW": 1}

    # client-stats: one row per client record, named from the client (the
    # seeded engagements' free-text client_name is "Acme Corp"); engagements
    # with no client record group by their free-text name.
    rows = (await client.get("/stats/client-stats")).json()["clients"]
    by_id = {r["client_id"]: r for r in rows if r["client_id"]}
    assert by_id[parent.id]["client"] == parent.name and by_id[parent.id]["total_findings"] == 6
    assert by_id[child.id]["client"] == child.name and by_id[child.id]["total_findings"] == 2
    legacy = [r for r in rows if r["client"] == "Legacy Name Co"]
    assert len(legacy) == 1 and legacy[0]["client_id"] is None and legacy[0]["engagement_count"] == 1


async def test_client_avg_mttr_matches_the_analytics(client, db_session, make_user, authenticate_as):
    """The client "Avg MTTR" (stats) averages the same findings as the
    analytics' MTTR beside it: fixed ones only. E2 also holds an accepted
    risk (resolved, not fixed), which no MTTR counts; the old weighting by
    resolved count gave (35*2 + 2*2) / 4 = 18.5 instead of 24."""
    authenticate_as(await make_user(role="admin"))
    parent, _child, (_e1, e2, _e3), _ = await _seed(db_session)
    db_session.add(Finding(id=str(uuid.uuid4()), engagement_id=e2.id, title="Quick fix", description="d",
                           severity=Severity.HIGH, status="CLOSED", created_at=datetime(2025, 3, 10),
                           closed_at=datetime(2025, 3, 12), status_changed_at=datetime(2025, 3, 12)))
    await db_session.flush()
    stats = (await client.get(f"/clients/{parent.id}/stats")).json()
    rem = (await client.get(f"/clients/{parent.id}/analytics")).json()["remediation"]
    assert rem["mttr_days"] == 24.0  # (10 + 60 + 2) / 3
    assert round(stats["mttr_days"], 2) == rem["mttr_days"]
    per_eng = {e["id"]: e for e in (await client.get(f"/clients/{parent.id}/engagements")).json()}
    assert round(per_eng[e2.id]["mttr_days"], 2) == 2.0
