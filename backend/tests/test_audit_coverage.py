"""Audit-trail coverage for actions that used to leave no record: a user's
own password or email change and self-registration (security events, like
their admin-side equivalents), report generation and an engagement's skill
requirements (engagement activity log)."""

from __future__ import annotations

import uuid

from sqlalchemy import select

PW = "Sup3rSecret!pw"


async def _events(db, event_type):
    from models.security_event import SecurityEvent
    return (await db.execute(select(SecurityEvent).where(SecurityEvent.event_type == event_type))).scalars().all()


async def _activity(db, action):
    from models.discussion import ActivityLog
    return (await db.execute(select(ActivityLog).where(ActivityLog.action == action))).scalars().all()


async def test_self_password_change_is_recorded(client, make_user, authenticate_as, security_events_on, monkeypatch):
    import auth.sessions
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda uid: True)
    user = await make_user()
    authenticate_as(user)
    r = await client.put("/users/me/password", json={"old_password": PW, "new_password": "An0ther!Secret-pw"})
    assert r.status_code == 204, r.text
    (ev,) = await _events(security_events_on, "password_changed")
    assert ev.user_id == user.id and ev.details == {"forced": False}


async def test_self_email_change_is_recorded(client, make_user, authenticate_as, security_events_on, monkeypatch):
    import auth.sessions
    monkeypatch.setattr(auth.sessions, "revoke_all_user_tokens", lambda uid: True)
    user = await make_user()
    authenticate_as(user)
    r = await client.put("/users/me", json={"email": f"n-{uuid.uuid4().hex[:6]}@example.org", "current_password": PW})
    assert r.status_code == 200, r.text
    (ev,) = await _events(security_events_on, "user_updated")
    assert ev.user_id == user.id and ev.actor_id == user.id and ev.details == {"fields": ["email"]}


async def test_profile_change_without_email_is_not_a_security_event(client, make_user, authenticate_as,
                                                                    security_events_on):
    authenticate_as(await make_user())
    assert (await client.put("/users/me", json={"full_name": "New Name"})).status_code == 200
    assert await _events(security_events_on, "user_updated") == []


async def test_self_registration_is_recorded(client, db_session, security_events_on):
    from models.registration_code import RegistrationCode
    code = RegistrationCode(code=f"c-{uuid.uuid4().hex[:8]}", max_uses=1)
    db_session.add(code)
    await db_session.commit()
    name = f"reg{uuid.uuid4().hex[:8]}"
    r = await client.post("/auth/register", json={"username": name, "email": f"{name}@example.org",
                                                  "full_name": "R", "password": "Str0ng!Passw0rd",
                                                  "registration_code": code.code})
    assert r.status_code == 201, r.text
    (ev,) = await _events(security_events_on, "register")
    assert ev.user_id == r.json()["id"] and ev.details == {"registration_code_id": code.id}


async def test_report_generation_is_in_the_activity_log(client, db_session, make_user, authenticate_as):
    from models.report_layout import ReportLayout, ReportSection, SectionType
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Final")
    db_session.add(layout)
    await db_session.flush()
    db_session.add(ReportSection(report_layout_id=layout.id, section_type=SectionType.FINDINGS, title="F"))
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng.id, "layout_id": layout.id,
                                                     "report_format": "markdown"})
    assert r.status_code == 200, r.text
    (row,) = await _activity(db_session, "generated_report")
    assert (row.engagement_id, row.user_id, row.resource_name) == (eng.id, admin.id, "Final")
    assert "markdown" in row.details


async def test_engagement_skill_requirements_are_in_the_activity_log(client, db_session, make_user, authenticate_as):
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.put(f"/skills/engagements/{eng.id}", json=[])).status_code == 200
    (row,) = await _activity(db_session, "updated_skill_requirements")
    assert row.engagement_id == eng.id

