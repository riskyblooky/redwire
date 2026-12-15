"""Help search and section anchors: search covers exactly the guides the
caller may read (the admin and plugin guides stay gated), hits name the
guide, heading, anchor and a snippet, and the anchors the frontend links to
(lib/page-help.ts) exist in the guides."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from routers.help import HELP_DIR, parse_sections, slugify
from tests.factories import _grant

PAGE_HELP = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "page-help.ts"


def test_slugify_and_sections():
    assert slugify('<span class="rw-icon rw-icon-Bug text-red-400"></span> Findings') == "findings"
    assert slugify("Planning, scheduling & calendar") == "planning-scheduling-calendar"
    assert slugify("`JWT_SECRET`") == "jwt-secret"
    assert slugify("1. Let's Encrypt (public internet)") == "1-lets-encrypt-public-internet"
    assert slugify("!!!") == "section"
    md = "\n".join([
        "# Guide", "intro text",
        "## Evidence", "Attach **files** to a [finding](/x).",
        "```bash", "# not a heading", "```",
        "### Evidence", "again",
        "#### Too deep", "kept in the body",
    ])
    secs = parse_sections(md)
    assert [(s["level"], s["anchor"]) for s in secs] == [(1, "guide"), (2, "evidence"), (3, "evidence-2")]
    assert secs[1]["text"].startswith("Attach files to a finding.") and "not a heading" in secs[1]["text"]
    assert "Too deep" in secs[2]["text"]


async def test_doc_returns_sections(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await client.get("/help/docs/user")
    assert r.status_code == 200
    anchors = [s["anchor"] for s in r.json()["sections"]]
    assert "findings" in anchors and len(anchors) == len(set(anchors))


async def test_search_hits_name_the_section(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await client.get("/help/search", params={"q": "sign out everywhere"})
    assert r.status_code == 200, r.text
    hits = r.json()
    assert hits and all(h["doc"] == "user" for h in hits)
    top = hits[0]
    assert set(top) == {"doc", "doc_title", "heading", "anchor", "level", "snippet"}
    assert top["doc_title"] == "User Guide" and top["anchor"]
    assert top["anchor"] == "your-profile" and "sign out everywhere" in top["snippet"].lower()


async def test_heading_match_ranks_first(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    hits = (await client.get("/help/search", params={"q": "automations"})).json()
    assert hits[0]["anchor"] == "automations"


async def test_search_follows_the_guide_gates(client, db_session, make_user, authenticate_as):
    # "VAULT_ENCRYPTION_KEY" and "deploy_server" live in the admin guide only.
    q = {"q": "VAULT_ENCRYPTION_KEY"}
    authenticate_as(await make_user())
    assert {h["doc"] for h in (await client.get("/help/search", params=q)).json()} <= {"user"}
    assert not [h for h in (await client.get("/help/search", params={"q": "deploy_server"})).json()
                if h["doc"] != "user"]

    delegate = await make_user()
    await _grant(db_session, delegate, "manage_custom_fields")
    authenticate_as(delegate)
    docs = {h["doc"] for h in (await client.get("/help/search", params=q)).json()}
    assert "admin" in docs
    plugin_q = {"q": "extension slots"}
    assert "plugins" not in {h["doc"] for h in (await client.get("/help/search", params=plugin_q)).json()}

    authenticate_as(await make_user(role="admin"))
    assert "plugins" in {h["doc"] for h in (await client.get("/help/search", params=plugin_q)).json()}


async def test_search_limits(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    assert (await client.get("/help/search", params={"q": "a"})).status_code == 422
    assert (await client.get("/help/search", params={"q": "x" * 201})).status_code == 422
    assert (await client.get("/help/search", params={"q": "the", "limit": 51})).status_code == 422
    assert len((await client.get("/help/search", params={"q": "the", "limit": 3})).json()) == 3
    assert (await client.get("/help/search", params={"q": "zzqqxxnotaword"})).json() == []


async def test_search_needs_auth(client):
    assert (await client.get("/help/search", params={"q": "findings"})).status_code in (401, 403)


@pytest.mark.skipif(not PAGE_HELP.exists(), reason="frontend/ not mounted")
def test_page_help_anchors_exist():
    """Every anchor the header "?" button links to is a real section."""
    body = PAGE_HELP.read_text(encoding="utf-8")
    anchors = {f: {s["anchor"] for s in parse_sections((HELP_DIR / f"{f}.md").read_text(encoding="utf-8"))}
               for f in ("user", "admin")}
    missing, checked = [], 0
    for entry in re.split(r"\n    \{\n", body)[1:]:
        doc = re.search(r"doc: '(\w+)'", entry)
        if not doc:
            continue
        used = re.findall(r"\banchor: '([^']+)'", entry)
        tabs = re.search(r"tabAnchors: \{([^}]*)\}", entry)
        if tabs:
            used += re.findall(r":\s*'([^']+)'", tabs.group(1))
        checked += len(used)
        missing += [f"{doc.group(1)}#{a}" for a in used if a not in anchors[doc.group(1)]]
    assert checked > 20 and not missing, missing
