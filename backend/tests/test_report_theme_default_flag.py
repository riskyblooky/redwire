"""Report theme default flag (fable_feature_ideas defect K): making a theme
the platform default stays admin-only (GHSA-3m9c-7f84-9cm2), but a theme
manager saving the default theme's form, which re-sends the flag it already
has, isn't refused; the system theme says it can't be deleted."""

from __future__ import annotations

import uuid

from models.report_theme import ReportTheme
from tests.factories import _grant


async def test_resending_the_current_default_flag_is_no_change(client, db_session, make_user, authenticate_as):
    lead = await make_user(role="team_lead")
    await _grant(db_session, lead, "manage_report_themes")
    default = ReportTheme(id=str(uuid.uuid4()), name=f"Default {uuid.uuid4().hex[:6]}", is_default=True)
    other = ReportTheme(id=str(uuid.uuid4()), name=f"Other {uuid.uuid4().hex[:6]}", is_default=False)
    db_session.add_all([default, other])
    await db_session.flush()
    authenticate_as(lead)

    r = await client.put(f"/report-themes/{default.id}", json={"is_default": True, "footer_text": "Edited"})
    assert r.status_code == 200, r.text
    assert r.json()["footer_text"] == "Edited" and r.json()["is_default"] is True
    # Making another theme the default is still refused.
    r = await client.put(f"/report-themes/{other.id}", json={"is_default": True})
    assert r.status_code == 403
    r = await client.post("/report-themes", json={"name": f"New {uuid.uuid4().hex[:6]}", "is_default": True})
    assert r.status_code == 403


async def test_response_says_which_theme_is_the_system_one(client, db_session, make_user, authenticate_as):
    sys_theme = ReportTheme(id=str(uuid.uuid4()), name=f"System {uuid.uuid4().hex[:6]}", is_system=True)
    db_session.add(sys_theme)
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    assert (await client.get(f"/report-themes/{sys_theme.id}")).json()["is_system"] is True
