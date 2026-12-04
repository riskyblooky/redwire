"""Engagement notes and what they link to."""

from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant
from schemas.user_ref import UserRef
from typing import Optional


class NoteCreate(BaseModel):
    title: str = Field(..., max_length=255)
    # GHSA-82jh-8f6p-vgx9: cap body length at the schema layer. The note
    # body flows into notify_mentions which runs a regex with O(n)
    # materialized output; without a cap, a single oversized note could
    # drive multi-GB allocations on a worker. 32 KiB is generous.
    content: Optional[str] = Field("", max_length=32768)
    parent_id: Optional[str] = Field(None, max_length=64)


class NoteUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=255)
    content: Optional[str] = Field(None, max_length=32768)
    parent_id: Optional[str] = Field(None, max_length=64)


class LinkedResourceRef(BaseModel):
    id: str
    title: str

    model_config = ConfigDict(from_attributes=True)


class LinkedVaultRef(BaseModel):
    id: str
    name: str
    item_type: str

    model_config = ConfigDict(from_attributes=True)


class LinkedCleanupRef(BaseModel):
    id: str
    title: str
    artifact_type: str

    model_config = ConfigDict(from_attributes=True)


class NoteResponse(UserRef("created_by"), UserRef("updated_by")):
    id: str
    engagement_id: str
    parent_id: Optional[str] = None
    title: str
    content: Optional[str] = ""
    created_at: Instant
    updated_at: Instant
    linked_findings: list[LinkedResourceRef] = []
    linked_testcases: list[LinkedResourceRef] = []
    linked_assets: list[LinkedResourceRef] = []
    linked_vault_items: list[LinkedVaultRef] = []
    linked_cleanup_artifacts: list[LinkedCleanupRef] = []

    model_config = ConfigDict(from_attributes=True)
