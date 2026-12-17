"""Customer Word (.docx) report templates."""

from typing import Any, List, Optional

from pydantic import BaseModel, Field

from schemas._field_limits import DESCRIPTION, NAME, UUID_FIELD
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef


class ReportDocxTemplateUpdate(BaseModel):
    """Metadata only (the file is replaced with PUT /{id}/file). Partial: a
    field that is sent applies; null clears description / client_id."""
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    client_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # True makes this the one global default; false clears it.
    is_default: Optional[bool] = None


class ReportDocxTemplateResponse(UserRef("created_by"), UserRef("updated_by"), ResponseModel):
    id: str
    name: str
    description: Optional[str] = None
    client_id: Optional[str] = None
    client_name: Optional[str] = None
    # Linked to a client the reader can't see: client_id and client_name
    # are withheld (the clients list's rule).
    client_hidden: bool = False
    original_filename: str
    file_size: int
    sha256: str
    is_default: bool
    last_validated_at: Optional[Instant] = None
    # The last sample render's problem (a warning; the template is still
    # usable) and external-reference notes. None when it rendered cleanly.
    validation_error: Optional[str] = None
    # ok | warning | unvalidated
    validation_status: str = "unvalidated"
    # Listing for an engagement: linked to that engagement's client.
    client_linked: bool = False
    created_at: Instant
    updated_at: Instant


class DocxTemplateVariable(ResponseModel):
    path: str
    type: str          # text, number, bool, rich, image, list, list[text], list[rich], dict, helper
    description: str
    example: Any = None
    snippet: str


class DocxTemplateVariables(ResponseModel):
    variables: List[DocxTemplateVariable]
    # Short syntax notes shown above the reference.
    notes: List[str]
