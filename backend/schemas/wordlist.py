"""Wordlists and the password / hash checks against them."""

from __future__ import annotations

from pydantic import BaseModel, Field
from schemas._field_limits import PASSWORD
from schemas.base import ResponseModel, Timestamp
from schemas.user_ref import UserRef
from typing import Optional


class CheckPasswordRequest(BaseModel):
    # Wordlist passwords are real-world strings; 256 covers the long tail.
    password: str = Field(..., max_length=PASSWORD)


class CheckPasswordResponse(BaseModel):
    found: bool


class LookupHashRequest(BaseModel):
    # Longest practical hash (e.g. krb5tgs) tops out around 1 KB; 4 KB is
    # safe headroom while still blocking the multi-MB-DoS path.
    hash: str = Field(..., max_length=4096)


class LookupHashResponse(BaseModel):
    found: bool
    password: Optional[str] = None
    hash_type: Optional[str] = None
    note: Optional[str] = None


class WordlistStatusItem(UserRef("uploaded_by")):
    id: str
    filename: str
    entry_count: int
    status: str
    error_message: Optional[str] = None
    created_at: Timestamp


class WordlistUploadAccepted(ResponseModel):
    """Processing continues in the background; poll GET /wordlist/status."""
    id: str
    status: str
    filename: str


class WordlistStatusResponse(BaseModel):
    bloom_loaded: bool
    bloom_loading: bool
    bloom_count: int
    wordlists: list[WordlistStatusItem]
