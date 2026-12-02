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
from datetime import datetime
from typing import Annotated, Union

from pydantic import BaseModel, ConfigDict, WithJsonSchema

STRICT = os.environ.get("REDWIRE_STRICT_RESPONSES") == "1"


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid" if STRICT else "allow", from_attributes=True)


# A timestamp the handler returns either as a datetime or already formatted
# with .isoformat(): either passes through unchanged (a plain ``datetime``
# field would re-render "+00:00" as "Z"), documented as an ISO date-time.
Timestamp = Annotated[Union[datetime, str], WithJsonSchema({"type": "string", "format": "date-time"})]


def read_fields(base: type[BaseModel]) -> type[BaseModel]:
    """``base``'s fields without its input limits, for a response to inherit.

    ``FooResponse(FooBase)`` would re-apply FooBase's max_length / ge / pattern
    checks and validators to what the route returns, and FastAPI validates
    the return value: a stored value outside today's input limit (a legacy
    row, a column wider than the schema) would turn the read into a 500.
    Types, defaults, aliases and descriptions carry over; limits don't."""
    from pydantic import Field, create_model

    fields = {}
    for name, f in base.model_fields.items():
        kw = {k: v for k, v in {"description": f.description, "alias": f.alias,
                                 "validation_alias": f.validation_alias,
                                 "serialization_alias": f.serialization_alias}.items() if v is not None}
        # The default goes in as-is: None is a real default, not "unset".
        if f.default_factory is not None:
            kw["default_factory"] = f.default_factory
        elif not f.is_required():
            kw["default"] = f.default
        fields[name] = (f.annotation, Field(**kw))
    return create_model(f"{base.__name__}Read", **fields)
