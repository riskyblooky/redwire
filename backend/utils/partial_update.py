"""Partial-update rule shared by every PUT: a field that was sent is applied,
``null`` clears an optional field, and ``null`` on a required field is a 400
(it used to be silently ignored on some resources and stored on others)."""

from __future__ import annotations

from fastapi import HTTPException
from pydantic import BaseModel


def sent_fields(data: BaseModel, required: tuple[str, ...] = ()) -> dict:
    """The fields the client sent (``exclude_unset``), refusing ``null`` for ``required`` ones."""
    sent = data.model_dump(exclude_unset=True)
    nulled = [k for k in required if k in sent and sent[k] is None]
    if nulled:
        raise HTTPException(status_code=400, detail=f"{', '.join(nulled)} can't be empty")
    return sent
