"""Template variables: the catalogue and the resolve request / response
(``routers/template_variables.py``, ``utils/template_variables.py``)."""

from typing import Optional

from pydantic import BaseModel, Field

from schemas._field_limits import LONG_TEXT, TITLE, IdStr
from schemas.base import ResponseModel

# A finding is linked to a handful of assets; the resolve takes the ones the
# form has picked.
MAX_RESOLVE_ASSETS = 100


class TemplateVariableResponse(ResponseModel):
    name: str
    group: str
    description: str
    example: str


class TemplateVariablesResolve(BaseModel):
    """The template text to resolve, field by field (the finding and test
    case template fields; omit the ones you don't need). ``title`` is plain
    text, the others markdown. Limits are the target records' create limits."""
    asset_ids: list[IdStr] = Field([], max_length=MAX_RESOLVE_ASSETS)
    title: Optional[str] = Field(None, max_length=TITLE)
    description: Optional[str] = Field(None, max_length=LONG_TEXT)
    impact: Optional[str] = Field(None, max_length=LONG_TEXT)
    mitigations: Optional[str] = Field(None, max_length=LONG_TEXT)
    fix_verification: Optional[str] = Field(None, max_length=LONG_TEXT)
    references: Optional[str] = Field(None, max_length=LONG_TEXT)
    steps: Optional[str] = Field(None, max_length=LONG_TEXT)
    expected_result: Optional[str] = Field(None, max_length=LONG_TEXT)


class TemplateVariablesResolveResponse(ResponseModel):
    # Only the fields that were sent, resolved.
    fields: dict[str, Optional[str]]
    # ``{{ … }}`` that are no variable (left as written).
    unknown: list[str]
    # Variables with no value here (left as written): no asset picked, an
    # unset engagement date, a client without a contact.
    unavailable: list[str]
