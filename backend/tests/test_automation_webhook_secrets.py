"""Webhook URLs (and header values) in automation actions are secrets:
the actions column is encrypted at rest (EncryptedJSON), legacy plaintext
rows are encrypted by the boot backfill, API responses mask them, and the
editor's masked echo keeps the stored value on save."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select, text

from utils.automation_secrets import (
    MASK, MaskedSecretError, mask_actions, mask_url, restore_webhook_secrets,
)

SLACK = "https://hooks.slack.com/services/T000/B000/s3cr3tT0ken"
TEAMS = "https://example.webhook.office.com/webhookb2/abc/IncomingWebhook/xyz"


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    # The schema's SSRF check resolves the host; the tests don't need DNS.
    import schemas.automation as sa_mod
    monkeypatch.setattr(sa_mod, "validate_outbound_url_sync", lambda _u: None)


def _hook(url, **extra):
    return {"type": "webhook", "url": url, "method": "POST", **extra}


# ── pure helpers ──────────────────────────────────────────────────────

def test_mask_url_keeps_scheme_and_host_only():
    assert mask_url(SLACK) == f"https://hooks.slack.com/{MASK}"
    assert mask_url("https://user:pw@h.example:8443/x?token=1") == f"https://h.example:8443/{MASK}"
    assert mask_url("not a url") == MASK


def test_mask_actions_masks_webhooks_only():
    actions = [_hook(SLACK, headers={"X-Api-Key": "k"}), {"type": "notify_users", "user_ids": ["u"]}]
    masked = mask_actions(actions)
    assert masked[0]["url"] == f"https://hooks.slack.com/{MASK}"
    assert masked[0]["headers"] == {"X-Api-Key": MASK}
    assert masked[1] == actions[1]
    assert actions[0]["url"] == SLACK  # input untouched


def test_restore_same_position_reordered_and_refused():
    stored = [_hook(SLACK, headers={"X-Api-Key": "k1"}), _hook(TEAMS)]
    echoed = mask_actions(stored)
    assert restore_webhook_secrets(echoed, stored) == stored
    # Reordered: matched by masked URL, not position.
    assert restore_webhook_secrets(echoed[::-1], stored) == stored[::-1]
    # A new URL replaces; its masked headers still come from the same slot.
    out = restore_webhook_secrets([{**echoed[0], "url": "https://new.example/h"}], stored)
    assert out[0]["url"] == "https://new.example/h" and out[0]["headers"] == {"X-Api-Key": "k1"}
    with pytest.raises(MaskedSecretError):
        restore_webhook_secrets([_hook(f"https://other.example/{MASK}")], stored)
    with pytest.raises(MaskedSecretError):
        restore_webhook_secrets(echoed, None)  # nothing stored (create)
    with pytest.raises(MaskedSecretError):
        restore_webhook_secrets([{**echoed[1], "headers": {"Nope": MASK}}], stored)


# ── storage ───────────────────────────────────────────────────────────

async def _raw(db, rule_id):
    return (await db.execute(text("SELECT actions FROM automation_rules WHERE id = :i"), {"i": rule_id})).scalar_one()


async def test_orm_writes_ciphertext_and_reads_json(db_session):
    from models.automation import AutomationRule
    rule = AutomationRule(name="r", trigger_type="created_finding", conditions=[], actions=[_hook(SLACK)])
    db_session.add(rule)
    await db_session.flush()
    raw = await _raw(db_session, rule.id)
    assert raw.startswith("gAAAAA") and "slack" not in raw
    got = (await db_session.execute(select(AutomationRule).where(AutomationRule.id == rule.id)
                                    .execution_options(populate_existing=True))).scalar_one()
    assert got.actions == [_hook(SLACK)]


async def test_backfill_encrypts_legacy_plaintext(db_session):
    from models.automation import AutomationRule
    from utils.automation_actions_field_migration import (
        backfill_legacy_automation_actions, count_legacy_automation_actions_rows)
    rule_id = str(uuid.uuid4())
    await db_session.execute(text(
        "INSERT INTO automation_rules (id, name, trigger_type, conditions, actions, is_enabled, trigger_count, "
        "created_at, updated_at) VALUES (:i, 'legacy', 'created_finding', '[]', :a, true, 0, now(), now())"),
        {"i": rule_id, "a": json.dumps([_hook(SLACK)])})
    assert await count_legacy_automation_actions_rows(db_session) == 1
    stats = await backfill_legacy_automation_actions(db_session)
    assert stats["re_encrypted"] == 1
    assert (await _raw(db_session, rule_id)).startswith("gAAAAA")
    assert await count_legacy_automation_actions_rows(db_session) == 0
    got = (await db_session.execute(select(AutomationRule).where(AutomationRule.id == rule_id)
                                    .execution_options(populate_existing=True))).scalar_one()
    assert got.actions == [_hook(SLACK)]
    assert (await backfill_legacy_automation_actions(db_session))["re_encrypted"] == 0


# ── API ───────────────────────────────────────────────────────────────

async def test_api_masks_and_keeps_secret_on_save(client, db_session, make_user, authenticate_as):
    from models.automation import AutomationRule
    authenticate_as(await make_user(role="admin"))
    body = {"name": "hook", "trigger_type": "created_finding", "conditions": [],
            "actions": [_hook(SLACK, headers={"X-Api-Key": "k1"})], "is_enabled": True}
    r = await client.post("/automations", json=body)
    assert r.status_code in (200, 201), r.text
    created = r.json()
    assert SLACK not in r.text and "k1" not in r.text
    assert created["actions"][0]["url"] == f"https://hooks.slack.com/{MASK}"

    # Echo the masked rule back (rename only): the stored secret survives.
    upd = {**body, "name": "renamed", "actions": created["actions"]}
    r = await client.put(f"/automations/{created['id']}", json=upd)
    assert r.status_code == 200, r.text
    stored = (await db_session.execute(select(AutomationRule).where(AutomationRule.id == created["id"])
                                       .execution_options(populate_existing=True))).scalar_one()
    assert stored.actions[0]["url"] == SLACK and stored.actions[0]["headers"] == {"X-Api-Key": "k1"}

    # A masked URL that matches nothing saved is refused.
    bad = {**upd, "actions": [_hook(f"https://evil.example/{MASK}")]}
    assert (await client.put(f"/automations/{created['id']}", json=bad)).status_code == 400
    # Creating with a masked value is refused (nothing to restore).
    assert (await client.post("/automations", json={**body, "actions": created["actions"]})).status_code == 400

    # A fresh URL replaces the stored one.
    r = await client.put(f"/automations/{created['id']}", json={**upd, "actions": [_hook(TEAMS)]})
    assert r.status_code == 200
    stored = (await db_session.execute(select(AutomationRule).where(AutomationRule.id == created["id"])
                                       .execution_options(populate_existing=True))).scalar_one()
    assert stored.actions[0]["url"] == TEAMS


async def test_export_preview_flags_webhook_rules(client, db_session, make_user, authenticate_as):
    from models.automation import AutomationRule
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    authenticate_as(admin)
    r = (await client.get(f"/engagements/{eng.id}/export/preview")).json()
    assert r["contains_plaintext_secrets"] is False and r["webhook_rule_count"] == 0
    db_session.add(AutomationRule(name="r", trigger_type="created_finding", conditions=[],
                                  actions=[_hook(SLACK)], engagement_id=eng.id))
    await db_session.flush()
    r = (await client.get(f"/engagements/{eng.id}/export/preview")).json()
    assert r["contains_plaintext_secrets"] is True and r["webhook_rule_count"] == 1
