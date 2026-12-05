"""@-mention parsing and who gets notified."""

from __future__ import annotations


def test_mention_parsing_keeps_dotted_names_and_skips_emails():
    from utils.collaboration import _mentioned_usernames as m
    assert m("ping @john.doe please") == {"john.doe"}
    assert m("thanks @jane.") == {"jane"}
    assert m("mail alice@example.com") == set()
    assert m("(@Bob_Smith) and @a-b-c,") == {"bob_smith", "a-b-c"}


async def test_dotted_mention_notifies_only_that_user(db_session, make_user, monkeypatch):
    import utils.collaboration as collab
    john = await make_user(username="john")
    john_doe = await make_user(username="john.doe")
    notified = []

    async def _notify(db, user_id, **kw):
        notified.append(user_id)

    monkeypatch.setattr(collab, "create_notification", _notify)
    await collab.notify_mentions(db_session, "hey @john.doe", actor_id=john.id, title="t")
    assert notified == [john_doe.id]
