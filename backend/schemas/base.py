"""Base class for response models.

A response model documents what a route answers (OpenAPI, typed clients)
and FastAPI validates the handler's return value against it. Pydantic's
default drops a key the model doesn't declare, which would turn a model
that lags its handler into silent data loss. So:

- in production a ``ResponseModel`` lets undeclared keys through
  (``extra="allow"``); the field still reaches the client, just untyped;
- under the test suite (``REDWIRE_STRICT_RESPONSES=1``, set in
  ``tests/conftest.py``) an undeclared key fails the request, so the drift
  is caught where it is introduced.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Annotated, Union

from pydantic import BaseModel, ConfigDict, PlainSerializer, WithJsonSchema

STRICT = os.environ.get("REDWIRE_STRICT_RESPONSES") == "1"


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid" if STRICT else "allow", from_attributes=True)


# ── datetimes ───────────────────────────────────────────────────────────
# Columns hold naive UTC instants (utcnow()), except the wall-clock values a
# user types: calendar event times and engagement / phase dates, which have
# no zone by design. A response says which it is:
#   Instant   -> JSON "2026-12-01T09:30:00Z" (UTC, always with Z)
#   WallClock -> JSON "2026-12-01T09:30:00"  (as entered, never shifted)
# A plain ``datetime`` in a response model is refused by
# tests/test_datetime_serialisation.py, so every field picks one.

def _instant_json(value):
    """UTC ISO with ``Z``. Naive values are UTC (the column convention); an
    aware one is converted; a string from .isoformat() is treated the same."""
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
        if "T" not in value and " " not in value:
            return value  # a bare date
        value = parsed
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat() + "Z"


_DATE_TIME = WithJsonSchema({"type": "string", "format": "date-time"})
Instant = Annotated[datetime, PlainSerializer(_instant_json, return_type=str, when_used="json")]
WallClock = Annotated[datetime, PlainSerializer(lambda v: v.isoformat(), return_type=str, when_used="json")]

# A handler may hand back either a datetime or an .isoformat() string.
Timestamp = Annotated[Union[datetime, str], PlainSerializer(_instant_json, return_type=str, when_used="json"),
                      _DATE_TIME]
WallClockTimestamp = Annotated[Union[datetime, str],
                               PlainSerializer(lambda v: v if isinstance(v, str) else v.isoformat(),
                                               return_type=str, when_used="json"), _DATE_TIME]


def read_fields(base: type[BaseModel], exclude: tuple[str, ...] = (), name: str = "") -> type[BaseModel]:
    """``base``'s fields without its input limits, for a response to inherit.

    ``FooResponse(FooBase)`` would re-apply FooBase's max_length / ge / pattern
    checks and validators to what the route returns, and FastAPI validates
    the return value: a stored value outside today's input limit (a legacy
    row, a column wider than the schema) would turn the read into a 500.
    Types, defaults, aliases and descriptions carry over; limits don't."""
    from pydantic import Field, create_model

    fields = {}
    for field_name, f in base.model_fields.items():
        if field_name in exclude:
            continue
        kw = {k: v for k, v in {"description": f.description, "alias": f.alias,
                                 "validation_alias": f.validation_alias,
                                 "serialization_alias": f.serialization_alias}.items() if v is not None}
        # The default goes in as-is: None is a real default, not "unset".
        if f.default_factory is not None:
            kw["default_factory"] = f.default_factory
        elif not f.is_required():
            kw["default"] = f.default
        # Serializers (Instant / WallClock) stay; only the limits go.
        keep = [m for m in f.metadata if isinstance(m, (PlainSerializer, WithJsonSchema))]
        annotation = Annotated[(f.annotation, *keep)] if keep else f.annotation
        fields[field_name] = (annotation, Field(**kw))
    return create_model(name or f"{base.__name__}Read", **fields)
