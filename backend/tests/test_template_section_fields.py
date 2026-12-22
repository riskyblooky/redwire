"""Report layout template sections store marking and page breaks like layout
sections do (docs/report-engine-weasyprint.md 9.1 closed that gap), and an
unknown field is still a 422, not silently dropped."""

from __future__ import annotations


async def test_template_section_keeps_marking_and_page_break(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    body = {"name": "T", "sections": [{
        "section_type": "text", "title": "Intro", "content": "x",
        "page_break_before": True, "classification_level": "SECRET", "classification_suffix": "NOFORN",
    }]}
    r = await client.post("/report-layout-templates", json=body)
    assert r.status_code in (200, 201), r.text
    sec = next(s for s in r.json()["sections"] if s["title"] == "Intro")
    assert sec["page_break_before"] is True
    assert (sec["classification_level"], sec["classification_suffix"]) == ("SECRET", "NOFORN")


async def test_template_section_rejects_unknown_fields(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    bad = {"name": "T2", "sections": [{"section_type": "text", "title": "Intro", "page_brake_before": True}]}
    r = await client.post("/report-layout-templates", json=bad)
    assert r.status_code == 422, (r.status_code, r.text)
