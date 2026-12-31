"""Admin → Email → Templates: branding, text overrides, preview and test."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from schemas.base import Instant, ResponseModel

# Generous outer caps; the exact limits and the reasons a value is refused
# are utils/email_templates.py (branding_error, field_error).
_TEXT = 2000


class EmailFieldResponse(ResponseModel):
    name: str
    label: str
    help: str
    multiline: bool
    required: bool
    max_length: int
    default: str
    #: the site's text, or null while the default is in use
    override: Optional[str]


class EmailVariableResponse(ResponseModel):
    name: str
    description: str


class EmailTypeResponse(ResponseModel):
    key: str
    label: str
    description: str
    security: bool
    #: what the email always holds, whatever the text says
    locked: list[str]
    fields: list[EmailFieldResponse]
    variables: list[EmailVariableResponse]
    #: saved fields that no longer pass the rules; the default is sent instead
    ignored_fields: list[str]
    updated_at: Optional[Instant]
    # The last editor (names filled in by utils.user_refs).
    updated_by: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None


class EmailBrandingResponse(ResponseModel):
    product_name: str
    tagline: str
    footer: str
    accent: str
    logo: str
    content_level: str


class EmailTemplatesResponse(ResponseModel):
    types: list[EmailTypeResponse]
    branding: EmailBrandingResponse
    branding_defaults: EmailBrandingResponse
    has_custom_logo: bool


class EmailBrandingUpdate(BaseModel):
    product_name: Optional[str] = Field(None, max_length=_TEXT)
    tagline: Optional[str] = Field(None, max_length=_TEXT)
    footer: Optional[str] = Field(None, max_length=_TEXT)
    accent: Optional[str] = Field(None, max_length=20)
    logo: Optional[Literal["default", "custom", "none"]] = None
    content_level: Optional[Literal["full", "minimal"]] = None


class EmailTextUpdate(BaseModel):
    #: field → its text; null goes back to the default, fields left out keep theirs
    fields: dict[str, Optional[str]] = Field(..., max_length=20)


class EmailDraft(BaseModel):
    """What the editor holds, saved or not. Anything left out is as saved."""
    fields: dict[str, Optional[str]] = Field(default_factory=dict, max_length=20)
    branding: EmailBrandingUpdate = Field(default_factory=EmailBrandingUpdate)


class EmailPreviewRequest(EmailDraft):
    key: str = Field(..., max_length=64)


class EmailPreviewResponse(ResponseModel):
    subject: str
    html: str
    text: str
    #: draft values that can't be saved, by field; the preview shows what is saved
    errors: dict[str, str]
