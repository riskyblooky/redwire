"""Render jobs (utils/reports/jobs.py, routers/report_jobs.py): queue → run →
done, failures, cancel, a lapsed lease, the file sweep, permissions, state
read through Redis by any worker, bundles (several files from one request,
named by the filename rule, each saved with its finding numbers and hash),
and the synchronous /reports/generate left as it was.

Uses the dev stack's Redis under throwaway keys (like the render slot tests);
the job's runner is captured instead of spawned, so a test runs it on the
test session when it is ready (two coroutines must not share the session)."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import time
import uuid
import zipfile

import pytest
from sqlalchemy import select

from models.permission import Permission
from models.report_layout import SectionType
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding


@pytest.fixture
async def rj(monkeypatch, db_session):
    """Isolated keys, fast timings, an in-memory object store, the runner on
    the test session and captured rather than spawned."""
    from utils.reports import jobs, render_slot as rs
    tag = f"test:{uuid.uuid4().hex[:10]}:"
    monkeypatch.setattr(jobs, "KEY_PREFIX", tag + "job:")
    monkeypatch.setattr(jobs, "QUEUE_KEY", tag + "queue")
    monkeypatch.setattr(jobs, "ACTIVE_KEY", tag + "active")
    monkeypatch.setattr(jobs, "FILES_KEY", tag + "files")
    monkeypatch.setattr(jobs, "USER_KEY_PREFIX", tag + "user:")
    monkeypatch.setattr(jobs, "POLL_S", 0.05)
    monkeypatch.setattr(jobs, "HEARTBEAT_S", 0.2)
    monkeypatch.setattr(rs, "SLOT_KEY", tag + "slot")
    monkeypatch.setattr(rs, "STARTED_KEY", tag + "slot:started")
    jobs._client = None
    jobs._failed_at = 0.0
    r = await jobs.redis()
    if r is None:
        pytest.fail("Redis is not reachable for the render job tests")

    from utils.storage import storage_service
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type=None):
        store[key] = bytes(body)
        return key

    async def download_file(key):
        return store[key]

    async def delete_file(key):
        store.pop(key, None)

    async def get_file_stream(key, chunk_size=65536):
        if key not in store:
            raise FileNotFoundError(key)
        body = store[key]

        async def _chunks():
            yield body
        return _chunks()
    for name, fn in (("upload_file", upload_file), ("download_file", download_file),
                     ("delete_file", delete_file), ("get_file_stream", get_file_stream)):
        monkeypatch.setattr(storage_service, name, fn)

    @contextlib.asynccontextmanager
    async def _session():
        yield db_session
    monkeypatch.setattr(jobs, "session_factory", _session)

    runners: list = []

    def _capture(coro, *, name=None, group=None, loop=None):
        runners.append(coro)
    import utils.tasks
    monkeypatch.setattr(utils.tasks, "spawn", _capture)

    class H:
        pass
    h = H()
    h.jobs, h.r, h.store, h.runners, h.tag = jobs, r, store, runners, tag

    async def run_all(timeout=60):
        pending, runners[:] = list(runners), []
        await asyncio.wait_for(asyncio.gather(*pending), timeout)
    h.run_all = run_all
    yield h
    for c in runners:
        c.close()
    keys = [k async for k in r.scan_iter(match=tag + "*")]
    if keys:
        await r.delete(*keys)
    jobs._client = None


async def _layout(db, eng, name="Main", findings=True):
    from models.report_layout import ReportLayout, ReportSection
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name=name)
    db.add(layout)
    await db.flush()
    if findings:
        db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                             block_type="finding_details", title="Findings", sort_order=0))
    else:
        db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.TEXT,
                             block_type="text", title="Letter", content="Testing took place.", sort_order=0))
    # Committed (a savepoint release under the test session): the runner
    # rolls back after a failed file, which must not undo the test's rows.
    await db.commit()
    return layout


async def _setup(db, make_user, *, role="admin"):
    user = await make_user(role=role)
    eng = await _make_engagement(db, name="Internal Pentest", client_name="Acme")
    layout = await _layout(db, eng)
    await _make_finding(db, eng, title="SQL injection", status="OPEN")
    await db.commit()
    return user, eng, layout


def _body(eng, layout, **kw):
    return {"engagement_id": eng.id, "layout_id": layout.id, "report_format": "markdown",
            "reference": "RT-2026-014", "version": "1.0", **kw}


# ── lifecycle ───────────────────────────────────────────────────────────────

async def test_job_queues_runs_and_hands_over_the_file(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    r = await client.post("/reports/jobs", json=_body(eng, layout))
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["state"] == "queued" and job["queue_position"] == 1 and job["files"] == []
    assert job["items"] == [{"label": "Main", "layout_id": layout.id, "layout_name": "Main",
                             "report_format": "markdown", "state": "pending", "error": None}]

    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "done" and got["queue_position"] is None and got["error"] is None
    assert got["started_at"] and got["finished_at"] and got["expires_at"]
    (f,) = got["files"]
    assert f["filename"] == "Acme_RT-2026-014_v1.0_Internal-Pentest.md"
    assert f["download_url"] == f"/reports/jobs/{job['id']}/files/0" and "storage_key" not in f
    assert f["media_type"].startswith("text/markdown") and f["sha256"]

    dl = await client.get(f["download_url"])
    assert dl.status_code == 200
    assert "SQL injection" in dl.text
    assert "Acme_RT-2026-014_v1.0_Internal-Pentest.md" in dl.headers["content-disposition"]
    import hashlib
    assert hashlib.sha256(dl.content).hexdigest() == f["sha256"] == dl.headers["x-report-sha256"]
    # The record and the file expire with the result TTL; the job left the queue.
    ttl = await rj.r.ttl(rj.jobs._key(job["id"]))
    assert 0 < ttl <= rj.jobs.RESULT_TTL_S
    assert await rj.r.zcard(rj.jobs.QUEUE_KEY) == 0
    assert not await rj.r.exists(rj.jobs._lease_key(job["id"]))
    score = await rj.r.zscore(rj.jobs.FILES_KEY, rj.jobs.storage_key(job["id"], 0))
    assert abs(score - (time.time() + rj.jobs.RESULT_TTL_S)) < 60

    listed = (await client.get("/reports/jobs")).json()
    assert [j["id"] for j in listed] == [job["id"]]


async def test_failed_render_fails_the_job_with_its_message(client, db_session, make_user, authenticate_as, rj):
    user, eng, _ = await _setup(db_session, make_user)
    letter = await _layout(db_session, eng, "Letter", findings=False)
    authenticate_as(user)
    # A findings spreadsheet from a layout with no findings block: the
    # generator refuses it (400 on the synchronous path).
    job = (await client.post("/reports/jobs", json=_body(eng, letter, report_format="xlsx"))).json()
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "failed" and got["files"] == []
    assert "finding" in got["error"].lower()
    assert got["items"][0]["state"] == "failed" and got["items"][0]["error"] == got["error"]
    assert (await client.get(f"/reports/jobs/{job['id']}/files/0")).status_code == 404


async def test_unexpected_error_is_generic(client, db_session, make_user, authenticate_as, rj, monkeypatch):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    import routers.reports as reports

    async def boom(*a, **k):
        raise RuntimeError("secret internals /etc/passwd")
    monkeypatch.setattr(reports, "_do_generate_report", boom)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "failed" and got["error"] == rj.jobs.GENERIC_ERROR


async def test_cancel_a_queued_job(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    assert (await client.delete(f"/reports/jobs/{job['id']}")).status_code == 204
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "cancelled" and got["queue_position"] is None
    await rj.run_all()          # the runner sees it and stops without building
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "cancelled" and got["files"] == [] and rj.store == {}
    # Deleting the finished (cancelled) job removes it.
    assert (await client.delete(f"/reports/jobs/{job['id']}")).status_code == 204
    assert (await client.get(f"/reports/jobs/{job['id']}")).status_code == 404


async def test_cancel_a_running_job_stops_before_the_next_file(client, db_session, make_user, authenticate_as,
                                                              rj, monkeypatch):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    import routers.reports as reports
    real = reports._do_generate_report
    calls = []

    async def gen(config, db, u, **kw):
        calls.append(config.report_format.value)
        resp = await real(config, db, u, **kw)
        # The creator cancels while the first file is being built.
        jid = (await rj.r.zrange(rj.jobs.QUEUE_KEY, 0, 0))[0].decode()
        await rj.jobs.request_cancel(rj.r, await rj.jobs.load(rj.r, jid))
        return resp
    monkeypatch.setattr(reports, "_do_generate_report", gen)
    job = (await client.post("/reports/jobs", json=_body(eng, layout, bundle=[
        {"report_format": "markdown"}, {"report_format": "html"}]))).json()
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert calls == ["markdown"]
    assert got["state"] == "cancelled" and got["files"] == []
    assert rj.store == {}          # the first file was uploaded, then deleted


async def test_jobs_run_one_at_a_time_in_queue_order(client, db_session, make_user, authenticate_as, rj,
                                                     monkeypatch):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    import routers.reports as reports
    real = reports._do_generate_report
    order = []

    async def gen(config, db, u, **kw):
        order.append(("start", config.reference))
        await asyncio.sleep(0.2)
        resp = await real(config, db, u, **kw)
        order.append(("end", config.reference))
        return resp
    monkeypatch.setattr(reports, "_do_generate_report", gen)
    a = (await client.post("/reports/jobs", json=_body(eng, layout, reference="A"))).json()
    b = (await client.post("/reports/jobs", json=_body(eng, layout, reference="B"))).json()
    assert a["queue_position"] == 1 and b["queue_position"] == 2
    await rj.run_all()
    assert order == [("start", "A"), ("end", "A"), ("start", "B"), ("end", "B")]
    for j in (a, b):
        assert (await client.get(f"/reports/jobs/{j['id']}")).json()["state"] == "done"


async def test_lapsed_lease_fails_the_job_and_frees_the_queue(client, db_session, make_user, authenticate_as, rj):
    """A worker that died mid-job stops refreshing its lease: the job is
    failed by whoever looks next, and the next job in the queue runs."""
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    dead = (await client.post("/reports/jobs", json=_body(eng, layout, reference="dead"))).json()
    rj.runners.pop().close()                             # its worker died
    await rj.jobs.update(rj.r, dead["id"], state="running", progress="Building Main (Markdown)")
    live = (await client.post("/reports/jobs", json=_body(eng, layout, reference="live"))).json()
    assert live["queue_position"] == 2

    await rj.r.delete(rj.jobs._lease_key(dead["id"]))   # ... and LEASE_S passed
    got = (await client.get(f"/reports/jobs/{dead['id']}")).json()
    assert got["state"] == "failed" and got["error"] == rj.jobs.DEAD_ERROR
    await rj.run_all()
    assert (await client.get(f"/reports/jobs/{live['id']}")).json()["state"] == "done"


async def test_sweep_fails_dead_jobs_and_deletes_expired_files(db_session, make_user, rj):
    jobs, r = rj.jobs, rj.r
    user, eng, layout = await _setup(db_session, make_user)
    from schemas.report import ReportConfiguration
    plan = jobs.Plan(engagement_id=eng.id, items=[jobs.PlanItem(
        config=ReportConfiguration(engagement_id=eng.id, layout_id=layout.id, report_format="markdown"),
        label="Main", layout_name="Main")])
    job = await jobs.create(r, user, eng, plan)
    rj.runners.pop().close()
    await r.delete(jobs._lease_key(job["id"]))
    rj.store["report-jobs/old/0"] = b"x"
    rj.store["report-jobs/new/0"] = b"y"
    await r.zadd(jobs.FILES_KEY, {"report-jobs/old/0": time.time() - 5, "report-jobs/new/0": time.time() + 600})
    out = await jobs.sweep_once(r)
    assert out == {"files_deleted": 1, "jobs_failed": 1}
    assert set(rj.store) == {"report-jobs/new/0"}
    assert (await jobs.load(r, job["id"]))["state"] == "failed"
    assert await r.zcard(jobs.QUEUE_KEY) == 0 and await r.scard(jobs.ACTIVE_KEY) == 0


async def test_shutdown_marks_running_job_failed(client, db_session, make_user, authenticate_as, rj, monkeypatch):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    import routers.reports as reports
    started = asyncio.Event()

    async def slow(*a, **k):
        started.set()
        await asyncio.sleep(30)
    monkeypatch.setattr(reports, "_do_generate_report", slow)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    task = asyncio.ensure_future(rj.runners.pop())
    await asyncio.wait_for(started.wait(), 10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "failed" and got["error"] == rj.jobs.RESTART_ERROR


# ── visibility across workers ───────────────────────────────────────────────

async def test_state_is_read_from_redis_by_any_worker(client, db_session, make_user, authenticate_as, rj):
    """Another worker's job: nothing of it is in this process, only in Redis."""
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    await rj.run_all()
    # A "second worker": a fresh client on the same Redis.
    rj.jobs._client = None
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "done" and len(got["files"]) == 1
    # A job written by some other worker entirely.
    other_id = str(uuid.uuid4())
    await rj.r.set(rj.jobs._lease_key(other_id), b"1", ex=60)
    await rj.r.set(rj.jobs._key(other_id), json.dumps({
        "id": other_id, "user_id": user.id, "engagement_id": eng.id, "engagement_name": eng.name,
        "state": "running", "created_at": "2026-12-22T10:00:00Z", "started_at": "2026-12-22T10:00:01Z",
        "finished_at": None, "expires_at": None, "progress": "Building 2 of 3: Executive brief (PDF)",
        "error": None, "cancel_requested": False, "zip": False, "save_to_engagement": False,
        "items": [], "files": []}), ex=600)
    await rj.r.zadd(rj.jobs.QUEUE_KEY, {other_id: time.time()})
    got = (await client.get(f"/reports/jobs/{other_id}")).json()
    assert got["state"] == "running" and got["queue_position"] == 1
    assert got["progress"] == "Building 2 of 3: Executive brief (PDF)"


# ── permissions ─────────────────────────────────────────────────────────────

async def test_a_job_is_its_creators_only(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    await rj.run_all()
    other = await make_user(role="admin")      # even an administrator
    authenticate_as(other)
    for call in (client.get(f"/reports/jobs/{job['id']}"), client.get(f"/reports/jobs/{job['id']}/files/0"),
                 client.delete(f"/reports/jobs/{job['id']}")):
        assert (await call).status_code == 404
    assert (await client.get("/reports/jobs")).json() == []
    authenticate_as(user)
    assert (await client.get(f"/reports/jobs/{job['id']}")).json()["state"] == "done"


async def test_report_generate_is_needed(client, db_session, make_user, authenticate_as, rj):
    _, eng, layout = await _setup(db_session, make_user)
    viewer = await make_user(role="operator")
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value]))
    authenticate_as(viewer)
    r = await client.post("/reports/jobs", json=_body(eng, layout))
    assert r.status_code == 403
    # Saving to the engagement also needs evidence_create.
    gen = await make_user(role="operator")
    await _assign(db_session, gen, eng, await _make_engagement_role(db_session, [Permission.REPORT_GENERATE.value]))
    authenticate_as(gen)
    assert (await client.post("/reports/jobs", json=_body(eng, layout, save_to_engagement=True))).status_code == 403
    r = await client.post("/reports/jobs", json=_body(eng, layout))
    assert r.status_code == 202
    # A layout of another engagement: 404.
    other = await _make_engagement(db_session)
    foreign = await _layout(db_session, other)
    assert (await client.post("/reports/jobs", json=_body(eng, foreign))).status_code == 404


async def test_download_rechecks_report_generate(client, db_session, make_user, authenticate_as, rj):
    _, eng, layout = await _setup(db_session, make_user)
    gen = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [Permission.REPORT_GENERATE.value])
    await _assign(db_session, gen, eng, role)
    authenticate_as(gen)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    await rj.run_all()
    assert (await client.get(f"/reports/jobs/{job['id']}/files/0")).status_code == 200
    from models.associations import EngagementAssignment
    for a in (await db_session.execute(select(EngagementAssignment).where(
            EngagementAssignment.user_id == gen.id))).scalars().all():
        await db_session.delete(a)
    await db_session.flush()
    assert (await client.get(f"/reports/jobs/{job['id']}/files/0")).status_code == 403


async def test_request_validation_and_limits(client, db_session, make_user, authenticate_as, rj, monkeypatch):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    r = await client.post("/reports/jobs", json=_body(eng, layout, report_format="json_zip"))
    assert r.status_code == 422 and "/reports/generate" in r.text
    r = await client.post("/reports/jobs", json=_body(eng, layout, bundle=[{"report_format": "json_layout_zip"}]))
    assert r.status_code == 422
    r = await client.post("/reports/jobs", json=_body(eng, layout, bundle=[{}] * 7))
    assert r.status_code == 422
    # A password with a bundle: fine when some item is a PDF.
    r = await client.post("/reports/jobs", json=_body(eng, layout, report_format="xlsx", pdf_password="pw",
                                                       bundle=[{"report_format": "pdf"}, {}]))
    assert r.status_code == 202, r.text
    r = await client.post("/reports/jobs", json=_body(eng, layout, report_format="xlsx", pdf_password="pw"))
    assert r.status_code == 422
    monkeypatch.setattr(rj.jobs, "MAX_ACTIVE_PER_USER", 2)
    assert (await client.post("/reports/jobs", json=_body(eng, layout))).status_code == 202
    assert (await client.post("/reports/jobs", json=_body(eng, layout))).status_code == 429


async def test_the_pdf_password_never_reaches_redis(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(
        eng, layout, report_format="pdf", pdf_password="Hunter2-secret"))).json()
    raw = [await rj.r.get(k) async for k in rj.r.scan_iter(match=rj.tag + "*")
           if (await rj.r.type(k)) == b"string"]
    assert raw and not any(v and b"Hunter2-secret" in v for v in raw)
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "done", got
    pdf = await client.get(got["files"][0]["download_url"])
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf.content))
    assert reader.is_encrypted and not reader.decrypt("") and reader.decrypt("Hunter2-secret")


# ── bundles ─────────────────────────────────────────────────────────────────

async def test_bundle_builds_named_files_saves_each_and_zips(client, db_session, make_user, authenticate_as, rj):
    from models.engagement_report import EngagementReport
    from models.evidence import Evidence
    user, eng, layout = await _setup(db_session, make_user)
    brief = await _layout(db_session, eng, "Executive brief")
    letter = await _layout(db_session, eng, "Attestation letter", findings=False)
    authenticate_as(user)
    body = _body(eng, layout, report_format="html", draft=False, zip=True, save_to_engagement=True, pin=True,
                 bundle=[{"label": "Full report"},
                         {"layout_id": brief.id, "label": "Executive brief", "report_format": "markdown"},
                         {"report_format": "xlsx", "label": "Findings spreadsheet"},
                         {"layout_id": letter.id, "report_format": "markdown"}])
    job = (await client.post("/reports/jobs", json=body)).json()
    assert [i["label"] for i in job["items"]] == ["Full report", "Executive brief", "Findings spreadsheet",
                                                  "Attestation letter"]
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "done", got
    stem = "Acme_RT-2026-014_v1.0_Internal-Pentest"
    assert [f["filename"] for f in got["files"]] == [
        f"{stem}.html", f"{stem}.md", f"{stem}_Findings.xlsx", f"{stem}_Attestation-letter.md",
        f"{stem}_Reports.zip"]
    assert [f["kind"] for f in got["files"]] == ["report"] * 4 + ["zip"]
    assert all(i["state"] == "done" for i in got["items"])

    # Each report saved to the engagement with its own record, numbers and hash.
    reports_ = {r.id: r for r in (await db_session.execute(
        select(EngagementReport).where(EngagementReport.engagement_id == eng.id))).scalars().all()}
    saved = [f for f in got["files"] if f["kind"] == "report"]
    assert all(f["saved_report_id"] in reports_ and f["save_error"] is None for f in saved)
    for f in saved:
        rec = reports_[f["saved_report_id"]]
        assert rec.file_sha256 == f["sha256"]
        ev = await db_session.get(Evidence, rec.evidence_id)
        assert ev.original_filename == f["filename"]
    full = reports_[saved[0]["saved_report_id"]]
    assert full.is_pinned and full.format == "html" and full.layout_id == layout.id
    assert full.settings["draft"] is False and full.settings["report_format"] == "html"
    assert full.finding_numbers and list(full.finding_numbers.values()) == [1]
    assert reports_[saved[1]["saved_report_id"]].layout_id == brief.id
    assert not reports_[saved[1]["saved_report_id"]].is_pinned
    assert reports_[saved[2]["saved_report_id"]].format == "xlsx"
    assert not reports_[saved[3]["saved_report_id"]].finding_numbers     # the letter names no finding

    # The zip holds the four files under their names.
    zf = zipfile.ZipFile(io.BytesIO((await client.get(got["files"][4]["download_url"])).content))
    assert sorted(zf.namelist()) == sorted(f["filename"] for f in saved)
    md = (await client.get(saved[1]["download_url"])).content
    assert zf.read(saved[1]["filename"]) == md


async def test_bundle_with_a_failed_item_keeps_the_others(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    letter = await _layout(db_session, eng, "Letter", findings=False)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(eng, layout, bundle=[
        {}, {"layout_id": letter.id, "report_format": "xlsx"}]))).json()
    await rj.run_all()
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()
    assert got["state"] == "done"
    assert [i["state"] for i in got["items"]] == ["done", "failed"]
    assert got["items"][1]["error"] and len(got["files"]) == 1


# ── saving a finished file: the server's own copy ───────────────────────────

async def test_save_uses_the_servers_copy_and_what_it_was_built_with(client, db_session, make_user,
                                                                      authenticate_as, rj):
    from models.engagement_report import EngagementReport
    from models.evidence import Evidence
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    job = (await client.post("/reports/jobs", json=_body(eng, layout, report_format="html"))).json()
    url = f"/reports/jobs/{job['id']}/files/0/save"
    assert (await client.post(url, json={})).status_code == 404      # not built yet
    await rj.run_all()
    shown = (await client.get(f"/reports/jobs/{job['id']}")).json()["files"][0]
    assert "record" not in shown and "storage_key" not in shown
    built = (await client.get(shown["download_url"])).content

    # Changes after the build don't change what the saved record says it printed.
    await _make_finding(db_session, eng, title="Added later", status="OPEN", severity="CRITICAL")
    await db_session.commit()
    # Anything else a caller sends (a file, settings) is not read.
    r = await client.post(url, json={"pin": True, "label": "For review", "settings": {"draft": False}})
    assert r.status_code == 201, r.text
    rec = await db_session.get(EngagementReport, r.json()["report_id"])
    assert rec.source.value == "GENERATED" and rec.is_pinned and rec.label == "For review"
    assert rec.settings["draft"] is True and rec.layout_id == layout.id
    assert list(rec.finding_numbers.values()) == [1]
    ev = await db_session.get(Evidence, rec.evidence_id)
    assert rj.store[ev.filename] == built and rec.file_sha256 == shown["sha256"]

    # The job shows it, still expires, and saving it again is refused until
    # the saved copy is deleted.
    got = (await client.get(f"/reports/jobs/{job['id']}")).json()["files"][0]
    assert got["saved_report_id"] == rec.id
    assert 0 < await rj.r.ttl(rj.jobs._key(job["id"])) <= rj.jobs.RESULT_TTL_S
    assert (await client.post(url, json={})).status_code == 409
    assert (await client.delete(f"/evidence/{ev.id}")).status_code == 204
    assert (await client.post(url, json={})).status_code == 201


async def test_save_refusals(client, db_session, make_user, authenticate_as, rj):
    from models.engagement_report import EngagementReport
    _, eng, layout = await _setup(db_session, make_user)
    gen = await make_user(role="operator")
    await _assign(db_session, gen, eng, await _make_engagement_role(db_session, [Permission.REPORT_GENERATE.value]))
    authenticate_as(gen)
    job = (await client.post("/reports/jobs", json=_body(eng, layout))).json()
    await rj.run_all()
    url = f"/reports/jobs/{job['id']}/files/0/save"
    assert (await client.post(url, json={})).status_code == 403      # evidence_create too
    authenticate_as(await make_user(role="admin"))
    assert (await client.post(url, json={})).status_code == 404      # someone else's job

    # The stored copy no longer matches its hash, or is gone.
    admin = await make_user(role="admin")
    authenticate_as(admin)
    job = (await client.post("/reports/jobs", json=_body(eng, layout, zip=True, bundle=[{}, {
        "report_format": "xlsx"}]))).json()
    await rj.run_all()
    base = f"/reports/jobs/{job['id']}/files"
    assert (await client.post(f"{base}/2/save", json={})).status_code == 400      # the zip
    assert (await client.post(f"{base}/9/save", json={})).status_code == 404
    key = rj.jobs.storage_key(job["id"], 0)
    rj.store[key] += b"edited"
    assert (await client.post(f"{base}/0/save", json={})).status_code == 409
    del rj.store[key]
    r = await client.post(f"{base}/0/save", json={})
    assert r.status_code == 404 and "expired" in r.json()["detail"]
    # A save under way blocks a second one.
    assert await rj.jobs.claim_save(rj.r, job["id"], 1)
    assert (await client.post(f"{base}/1/save", json={})).status_code == 409
    assert (await db_session.execute(select(EngagementReport.id).where(
        EngagementReport.engagement_id == eng.id))).first() is None


async def test_no_route_takes_a_generated_report_from_the_client(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    r = await client.post("/reports/save-to-engagement", data={"engagement_id": eng.id, "filename": "R.pdf"},
                          files={"file": ("R.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code in (404, 405)


# ── the synchronous path is unchanged ───────────────────────────────────────

async def test_synchronous_generate_still_answers_the_file(client, db_session, make_user, authenticate_as, rj):
    user, eng, layout = await _setup(db_session, make_user)
    authenticate_as(user)
    r = await client.post("/reports/generate", json=_body(eng, layout))
    assert r.status_code == 200
    assert "SQL injection" in r.text
    assert "Acme_RT-2026-014_v1.0_Internal-Pentest.md" in r.headers["content-disposition"]
    assert rj.runners == [] and await rj.r.zcard(rj.jobs.QUEUE_KEY) == 0


async def test_render_slot_is_reentrant_within_its_holder(rj):
    from utils.reports import render_slot as rs
    async with rs.render_slot(wait_s=1):
        async with rs.render_slot(wait_s=0.1):      # the generate path inside a job
            pass
        # Another task still waits for it.
        with pytest.raises(rs.SlotBusy):
            await asyncio.create_task(_take(rs))
    await _take(rs)


async def _take(rs):
    async with rs.render_slot(wait_s=0.2):
        pass
