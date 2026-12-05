"""AI assistant settings: chatbot mode switch and compaction settings."""

from __future__ import annotations


async def test_chatbot_mode_refused_when_disabled(client, make_user, authenticate_as, monkeypatch):
    from routers import ai

    async def _settings(db):
        return {"ai_enabled": "true", "ai_api_key": "k", "chatbot_enabled": "false"}
    monkeypatch.setattr(ai, "_get_ai_settings", _settings)

    authenticate_as(await make_user(role="operator"))
    r = await client.post("/ai/chat", json={
        "messages": [{"role": "user", "content": "hi"}],
        "field_context": {"resourceType": "chatbot"},
    })

    assert r.status_code == 403
    assert r.json()["detail"] == "AI chatbot is disabled on this instance."


async def test_ai_compaction_settings_round_trip(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    put = await client.put("/ai/settings", json={
        "ai_max_context_tokens": "32000", "ai_compact_keep_recent_turns": "6", "ai_compact_threshold_pct": "60"})
    assert put.status_code == 200, put.text

    got = (await client.get("/ai/settings")).json()
    assert (got["ai_max_context_tokens"], got["ai_compact_keep_recent_turns"], got["ai_compact_threshold_pct"]) \
        == ("32000", "6", "60")
