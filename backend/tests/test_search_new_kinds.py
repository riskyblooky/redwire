"""Global search over cleanup artifacts, evidence, intel, infra, runbooks and
finding / test case templates: each kind is found by a caller its own list
GET would show it to, and hidden from one it wouldn't.

- cleanup / evidence: engagement-scoped, ``cleanup_view`` / ``evidence_view``
  in the engagement (evidence attached through a finding counts as the
  finding's engagement's, as GET /evidence/{id} resolves it);
- intel / infra: the global ``intel_view`` / ``infra_view``;
- runbooks / templates: the library rule (published to everyone, drafts to
  their creator)."""

from __future__ import annotations

import uuid

import pytest

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role, _make_finding


def _cats(r):
    assert r.status_code == 200, r.text
    return {c["category"]: {i["id"] for i in c["items"]} for c in r.json()["results"]}


async def _found(client, q, ids):
    cats = _cats(await client.get("/search", params={"q": q, "limit": 50}))
    return {k for k, wanted in ids.items() if wanted in cats.get(k[0], set())}


@pytest.fixture
async def seeded(db_session, make_user):
    from models.cleanup_artifact import CleanupArtifact
    from models.evidence import Evidence
    from models.finding_template import FindingTemplate
    from models.infra_domain import InfraDomain
    from models.infra_item import InfraItem
    from models.intel_item import IntelItem
    from models.runbook import Runbook
    from models.template_status import TemplateStatus
    from models.testcase_template import TestCaseTemplate

    tag = "zk" + uuid.uuid4().hex[:10]
    author = await make_user()
    eng = await _make_engagement(db_session, name=f"Op {tag}")
    finding = await _make_finding(db_session, eng)
    # (category, label) -> id; label tells same-category rows apart.
    ids = {
        ("cleanup", "artifact"): str(uuid.uuid4()),
        ("evidence", "direct"): str(uuid.uuid4()),
        ("evidence", "via finding"): str(uuid.uuid4()),
        ("intel", "item"): str(uuid.uuid4()),
        ("infra", "item"): str(uuid.uuid4()),
        ("domains", "domain"): str(uuid.uuid4()),
        ("runbooks", "published"): str(uuid.uuid4()),
        ("runbooks", "draft"): str(uuid.uuid4()),
        ("finding_templates", "published"): str(uuid.uuid4()),
        ("finding_templates", "draft"): str(uuid.uuid4()),
        ("testcase_templates", "published"): str(uuid.uuid4()),
        ("testcase_templates", "draft"): str(uuid.uuid4()),
    }
    pub, draft = TemplateStatus.PUBLISHED, TemplateStatus.DRAFT
    db_session.add_all([
        CleanupArtifact(id=ids[("cleanup", "artifact")], engagement_id=eng.id,
                        title=f"{tag} implant", artifact_type="File"),
        Evidence(id=ids[("evidence", "direct")], engagement_id=eng.id, filename="a.png",
                 original_filename=f"{tag}-shot.png", file_path="k/a", file_size=1),
        Evidence(id=ids[("evidence", "via finding")], finding_id=finding.id, filename="b.png",
                 original_filename="b.png", description=f"{tag} proof", file_path="k/b", file_size=1),
        IntelItem(id=ids[("intel", "item")], title=f"{tag} advisory", item_type="ADVISORY", severity="HIGH"),
        InfraItem(id=ids[("infra", "item")], name=f"{tag}-redirector", hostname="r.example"),
        InfraDomain(id=ids[("domains", "domain")], name=f"{tag}.example.com"),
        Runbook(id=ids[("runbooks", "published")], name=f"{tag} AD runbook", status=pub, created_by=author.id),
        Runbook(id=ids[("runbooks", "draft")], name=f"{tag} AD draft", status=draft, created_by=author.id),
        FindingTemplate(id=ids[("finding_templates", "published")], title=f"{tag} SQLi",
                        description="d", status=pub, created_by=author.id),
        FindingTemplate(id=ids[("finding_templates", "draft")], title=f"{tag} SQLi draft",
                        description="d", status=draft, created_by=author.id),
        TestCaseTemplate(id=ids[("testcase_templates", "published")], title=f"{tag} kerberoast",
                         category="AD", description="d", status=pub, created_by=author.id),
        TestCaseTemplate(id=ids[("testcase_templates", "draft")], title=f"{tag} kerberoast draft",
                         category="AD", description="d", status=draft, created_by=author.id),
    ])
    await db_session.commit()
    return tag, eng, author, ids


def _of(ids, *cats):
    return {k for k in ids if k[0] in cats}


PUBLISHED_LIBRARY = {("runbooks", "published"), ("finding_templates", "published"),
                     ("testcase_templates", "published")}
DRAFTS = {("runbooks", "draft"), ("finding_templates", "draft"), ("testcase_templates", "draft")}


async def test_admin_finds_every_kind(client, make_user, authenticate_as, seeded):
    tag, _, _, ids = seeded
    authenticate_as(await make_user(role="admin"))
    # Admin reviews submissions but doesn't see other people's drafts.
    assert await _found(client, tag, ids) == set(ids) - DRAFTS


async def test_outsider_sees_only_the_published_library(client, make_user, authenticate_as, seeded):
    tag, _, _, ids = seeded
    authenticate_as(await make_user())
    assert await _found(client, tag, ids) == PUBLISHED_LIBRARY


async def test_drafts_are_their_creators(client, authenticate_as, seeded):
    tag, _, author, ids = seeded
    authenticate_as(author)
    assert await _found(client, tag, ids) == PUBLISHED_LIBRARY | DRAFTS


async def test_engagement_kinds_need_their_view_permission(client, db_session, make_user, authenticate_as, seeded):
    tag, eng, _, ids = seeded
    cleaner = await make_user()
    await _assign(db_session, cleaner, eng, await _make_engagement_role(db_session, ["engagement_view", "cleanup_view"]))
    collector = await make_user()
    await _assign(db_session, collector, eng, await _make_engagement_role(db_session, ["engagement_view", "evidence_view"]))
    member = await make_user()  # in the engagement, but neither permission
    await _assign(db_session, member, eng, await _make_engagement_role(db_session, ["engagement_view", "finding_view"]))
    await db_session.commit()

    authenticate_as(cleaner)
    assert await _found(client, tag, ids) - PUBLISHED_LIBRARY == _of(ids, "cleanup")
    authenticate_as(collector)
    assert await _found(client, tag, ids) - PUBLISHED_LIBRARY == _of(ids, "evidence"), \
        "evidence on one of the engagement's findings counts as the engagement's"
    authenticate_as(member)
    assert await _found(client, tag, ids) - PUBLISHED_LIBRARY == set()


async def test_global_kinds_need_their_global_permission(client, db_session, make_user, authenticate_as, seeded):
    tag, _, _, ids = seeded
    analyst = await make_user()
    await _grant(db_session, analyst, "intel_view")
    infra = await make_user()
    await _grant(db_session, infra, "infra_view")
    await db_session.commit()

    authenticate_as(analyst)
    assert await _found(client, tag, ids) - PUBLISHED_LIBRARY == _of(ids, "intel")
    authenticate_as(infra)
    assert await _found(client, tag, ids) - PUBLISHED_LIBRARY == _of(ids, "infra", "domains")


async def test_category_keywords_and_dorks(client, make_user, authenticate_as, seeded):
    tag, eng, _, ids = seeded
    authenticate_as(await make_user(role="admin"))
    assert await _found(client, f"intel:{tag}", ids) == _of(ids, "intel")
    assert await _found(client, f"infra:{tag}", ids) == _of(ids, "infra", "domains")
    assert await _found(client, f"template:{tag}", ids) == _of(ids, "finding_templates", "testcase_templates") - DRAFTS
    assert await _found(client, f"intel: severity:HIGH {tag}", ids) == _of(ids, "intel")
    # engagement: filters the engagement-scoped kinds and matches no global one.
    assert await _found(client, f"{tag} engagement:\"{eng.name}\"", ids) == _of(ids, "cleanup", "evidence")
    # A dork a kind has no column for matches none of it (no runbook has a severity).
    assert not await _found(client, f"runbook: severity:HIGH {tag}", ids)


def test_comment_links_open_the_threads_record():
    """A comment on a vault item / note thread opened /engagements/<item id>
    (the record id in the engagement slot); it now links like its notification."""
    from routers.search import _comment_url
    assert _comment_url("vault_item", "v1", "e1", "c1") == "/engagements/e1?tab=vault&commentId=c1"
    assert _comment_url("note", "n1", "e1", "c1") == "/engagements/e1?tab=notes&noteId=n1&commentId=c1"
    assert _comment_url("finding", "f1", "e1", "c1") == "/findings/f1?engagementId=e1&commentId=c1"
    assert _comment_url("engagement", "e1", "e1", "c1") == "/engagements/e1?commentId=c1"
