"""Test case detection results (docs/configurable-statuses.md, step 3): the
admin API's guardrails, the test case field, and the stats that read the
configured outcomes rather than the keys."""

from __future__ import annotations

from sqlalchemy import select

from models.detection_result import DetectionResultDef
from models import testcase as tc_model
from utils.status_roles import DEFAULT_DETECTION_RESULTS, DETECTION_RESULT_DEFAULTS, DetectionResults
from tests.factories import _make_engagement, _make_testcase


async def _admin(make_user, authenticate_as):
    u = await make_user(role="admin")
    authenticate_as(u)
    return u


# ── Registry ──

def test_defaults_have_one_of_each_outcome():
    assert sorted(d["outcome"] for d in DETECTION_RESULT_DEFAULTS) == ["detected", "missed", "not_assessed", "partial"]
    d = DEFAULT_DETECTION_RESULTS
    assert d.keys == ("DETECTED", "PARTIAL", "NOT_DETECTED", "NOT_ASSESSED")
    assert d.outcome("NOT_DETECTED") == "missed" and d.outcome("GONE") == "not_assessed"
    assert d.label("PARTIAL") == "Partially Detected" and d.label("GONE") == "GONE"


def test_migration_defaults_match_registry():
    import importlib.util, pathlib
    path = next(pathlib.Path(__file__).parent.parent.glob("alembic/versions/*_f5c9e3a7b2d1_*.py"))
    spec = importlib.util.spec_from_file_location("mig", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert [(d["key"], d["label"], d["color"], d["outcome"]) for d in DETECTION_RESULT_DEFAULTS] == list(mod._DEFAULTS)


def test_ordering_follows_sort_order():
    r = DetectionResults([{"key": "B", "label": "b", "sort_order": 2, "outcome": "missed"},
                          {"key": "A", "label": "a", "sort_order": 1, "outcome": "detected"}])
    assert r.keys == ("A", "B") and r.with_outcome("missed") == {"B"}


# ── Admin API ──

async def test_any_user_reads_without_usage(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    body = (await client.get("/detection-results")).json()
    assert [r["key"] for r in body["results"]] == list(DEFAULT_DETECTION_RESULTS.keys)
    assert {r["usage"] for r in body["results"]} == {None}
    assert {o["outcome"] for o in body["outcomes"]} == {"detected", "partial", "missed", "not_assessed"}


async def test_writes_need_manage_site_settings(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.post("/detection-results", json={"label": "X", "outcome": "missed"})).status_code == 403
    assert (await client.put("/detection-results/DETECTED", json={"label": "X"})).status_code == 403
    assert (await client.delete("/detection-results/PARTIAL")).status_code == 403


async def test_create_rename_reorder(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/detection-results", json={"label": "Alerted, no response", "outcome": "partial",
                                                     "color": "#aabbcc"})
    assert r.status_code == 201, r.text
    assert r.json()["key"] == "ALERTED_NO_RESPONSE"
    assert (await client.post("/detection-results", json={"label": "x", "outcome": "bogus"})).status_code == 400
    r = await client.put("/detection-results/DETECTED", json={"label": "Caught"})
    assert r.status_code == 200 and r.json()["label"] == "Caught"
    keys = ["NOT_ASSESSED", "ALERTED_NO_RESPONSE", "DETECTED", "PARTIAL", "NOT_DETECTED"]
    assert (await client.put("/detection-results/order", json={"keys": keys})).status_code == 200
    assert [x["key"] for x in (await client.get("/detection-results")).json()["results"]] == keys
    assert (await client.put("/detection-results/order", json={"keys": keys[:-1]})).status_code == 400


async def test_null_on_a_required_field_is_refused(client, make_user, authenticate_as):
    """null clears nothing here (every field is required): it's a 400, not silently ignored."""
    await _admin(make_user, authenticate_as)
    r = await client.put("/detection-results/DETECTED", json={"label": None})
    assert r.status_code == 400 and "label" in r.json()["detail"]


async def test_default_is_protected(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    assert (await client.delete("/detection-results/NOT_ASSESSED")).status_code == 409
    assert (await client.put("/detection-results/NOT_ASSESSED", json={"outcome": "missed"})).status_code == 400
    assert (await client.put("/detection-results/NOT_ASSESSED", json={"label": "Unknown"})).status_code == 200


async def test_delete_in_use_needs_move_to(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    tc = await _make_testcase(db_session, eng.id)
    tc.detection_result = "PARTIAL"
    await db_session.commit()
    await _admin(make_user, authenticate_as)
    assert (await client.delete("/detection-results/PARTIAL")).status_code == 409
    assert (await client.delete("/detection-results/PARTIAL?move_to=PARTIAL")).status_code == 400
    assert (await client.delete("/detection-results/PARTIAL?move_to=DETECTED")).status_code == 204
    moved = (await db_session.execute(select(tc_model.TestCase.detection_result).where(tc_model.TestCase.id == tc.id))).scalar_one()
    assert moved == "DETECTED"
    assert (await db_session.execute(select(DetectionResultDef).where(DetectionResultDef.key == "PARTIAL"))).first() is None


# ── Test case field ──

async def test_testcase_defaults_and_validates(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    await db_session.commit()
    await _admin(make_user, authenticate_as)
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": "T", "category": "web",
                                               "description": "d"})
    assert r.status_code in (200, 201), r.text
    tc = r.json()
    assert tc["detection_result"] == "NOT_ASSESSED"
    assert (await client.put(f"/testcases/{tc['id']}", json={"detection_result": "NOPE"})).status_code == 400
    r = await client.put(f"/testcases/{tc['id']}", json={"detection_result": "NOT_DETECTED"})
    assert r.status_code == 200 and r.json()["detection_result"] == "NOT_DETECTED"
    listed = await client.get("/testcases", params={"engagement_id": eng.id, "detection": ["NOT_DETECTED"]})
    assert [t["id"] for t in listed.json()["items"]] == [tc["id"]]
    listed = await client.get("/testcases", params={"engagement_id": eng.id, "detection": ["DETECTED"]})
    assert listed.json()["items"] == []
    r = await client.post("/testcases", json={"engagement_id": eng.id, "title": "T2", "category": "web",
                                               "description": "d", "detection_result": "DETECTED"})
    assert r.json()["detection_result"] == "DETECTED"


async def test_stats_count_by_outcome(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    for key in ("DETECTED", "DETECTED", "PARTIAL", "NOT_DETECTED", "NOT_ASSESSED"):
        tc = await _make_testcase(db_session, eng.id)
        tc.detection_result = key
    await db_session.commit()
    await _admin(make_user, authenticate_as)
    # A renamed / extra result still counts by its outcome.
    await client.post("/detection-results", json={"label": "Blocked", "outcome": "detected"})
    s = (await client.get("/stats/testcase-stats", params={"engagement_id": eng.id})).json()
    assert (s["assessed"], s["detected"], s["partial"], s["missed"]) == (4, 2, 1, 1)
    assert s["detection_rate"] == 50.0
    counts = {d["result"]: d["count"] for d in s["by_detection"]}
    assert counts["DETECTED"] == 2 and counts["BLOCKED"] == 0


def test_reports_show_detection_once_assessed():
    from types import SimpleNamespace as NS
    from utils.reports.content import build_report_document

    def tc(i, det):
        return NS(id=f"t{i}", parent_id=None, title=f"T{i}", category="web", description="", steps="",
                  expected_result="", actual_result="", notes="", is_executed=True, is_successful=True,
                  detection_result=det, assets=[], findings=[], classification_level=None,
                  classification_suffix=None, custom_fields=None)
    eng = NS(id="e", name="E", client_name="C", report_title=None, classification_level=None,
             classification_suffix=None, start_date=None, end_date=None)
    layout = [NS(section_type="testcases", title="Tests", content="", classification_level=None,
                 classification_suffix=None, page_break_before=False)]
    quiet = build_report_document(eng, layout, [], [tc(1, "NOT_ASSESSED")], [])
    assert not quiet.shows_detection
    doc = build_report_document(eng, layout, [], [tc(1, "DETECTED"), tc(2, "NOT_DETECTED")], [])
    assert doc.shows_detection and doc.testcases[1].detection == "Not Detected"
    assert doc.detection_summary == "1 detected · 0 partially detected · 1 not detected"


def test_stats_date_only_end_includes_that_day():
    from routers.stats import _parse_date_range
    start, end = _parse_date_range("2026-12-01", "2026-12-03")
    assert end.day == 3 and end.hour == 23 and start.hour == 0
    _, end = _parse_date_range("2026-12-01", "2026-12-03T10:00:00Z")
    assert end.hour == 10


def test_range_end_helper_covers_the_whole_day():
    from datetime import datetime
    from utils.timeutil import parse_iso_range_end
    assert parse_iso_range_end("2026-12-03") == datetime(2026, 12, 3, 23, 59, 59, 999999)
    assert parse_iso_range_end("2026-12-03T10:00:00Z") == datetime(2026, 12, 3, 10, 0)
    assert parse_iso_range_end("2026-12-03T10:00:00+02:00") == datetime(2026, 12, 3, 8, 0)
