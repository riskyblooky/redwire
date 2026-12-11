"""Request lists that had no count or item cap: the ATT&CK suggest id lists,
custom-field options and the automation action's user_ids / tag_ids /
recipients. One past the cap (or one over-long item) is refused."""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from schemas._field_limits import CHOICE_LIST, ID_LIST, RECIPIENT_LIST, SHORT_LABEL


def _ids(n):
    return [str(uuid.uuid4()) for _ in range(n)]


@pytest.mark.parametrize("field", ["finding_ids", "testcase_ids"])
def test_suggest_request_id_lists(field):
    from schemas.attack import SuggestRequest
    SuggestRequest(**{field: _ids(ID_LIST)})
    with pytest.raises(ValidationError):
        SuggestRequest(**{field: _ids(ID_LIST + 1)})
    with pytest.raises(ValidationError):
        SuggestRequest(**{field: ["x" * 65]})


@pytest.mark.parametrize("model", ["CustomFieldDefinitionCreate", "CustomFieldDefinitionUpdate"])
def test_custom_field_options(model):
    import schemas.custom_field as m
    cls = getattr(m, model)
    base = {"label": "Env"}
    cls(**base, options=[f"o{i}" for i in range(CHOICE_LIST)])
    with pytest.raises(ValidationError):
        cls(**base, options=[f"o{i}" for i in range(CHOICE_LIST + 1)])
    with pytest.raises(ValidationError):
        cls(**base, options=["x" * (SHORT_LABEL + 1)])


def test_automation_action_lists():
    from schemas.automation import ActionSchema
    ActionSchema(type="notify_users", user_ids=_ids(3), tag_ids=_ids(3))
    for field in ("user_ids", "tag_ids"):
        with pytest.raises(ValidationError):
            ActionSchema(type="notify_users", **{field: _ids(ID_LIST + 1)})
    ActionSchema(type="email", recipients=[f"u{i}@example.com" for i in range(RECIPIENT_LIST)])
    with pytest.raises(ValidationError):
        ActionSchema(type="email", recipients=[f"u{i}@example.com" for i in range(RECIPIENT_LIST + 1)])
    with pytest.raises(ValidationError):
        ActionSchema(type="email", recipients=["a" * 250 + "@example.com"])
