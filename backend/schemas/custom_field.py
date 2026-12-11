"""Pydantic schemas for custom field DEFINITIONS (the admin-managed schema).
Values live on each entity's ``custom_fields`` dict and are validated by
``utils/custom_fields.py``, not here."""
from typing import Annotated, Optional, List
from pydantic import BaseModel, Field, ConfigDict
from schemas._field_limits import (
    CHOICE_LIST, FIELD_LABEL, IDENTIFIER, PLACEHOLDER, SHORT_ENUM_STR, SHORT_LABEL, SHORT_TEXT,
)

# One select / multiselect choice.
Option = Annotated[str, Field(max_length=SHORT_LABEL)]


class CustomFieldDefinitionBase(BaseModel):
    field_key: Optional[str] = Field(None, max_length=IDENTIFIER)  # auto-slugged from label if omitted
    label: str = Field(..., min_length=1, max_length=FIELD_LABEL)
    field_type: str = Field("text", max_length=SHORT_ENUM_STR)
    options: Optional[List[Option]] = Field(None, max_length=CHOICE_LIST)
    required: bool = False
    help_text: Optional[str] = Field(None, max_length=SHORT_TEXT)
    placeholder: Optional[str] = Field(None, max_length=PLACEHOLDER)
    position: Optional[int] = Field(None, ge=0)
    show_in_list: bool = False
    show_in_report: bool = False


class CustomFieldDefinitionCreate(CustomFieldDefinitionBase):
    pass


class CustomFieldDefinitionUpdate(BaseModel):
    label: Optional[str] = Field(None, min_length=1, max_length=FIELD_LABEL)
    field_type: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    options: Optional[List[Option]] = Field(None, max_length=CHOICE_LIST)
    required: Optional[bool] = None
    help_text: Optional[str] = Field(None, max_length=SHORT_TEXT)
    placeholder: Optional[str] = Field(None, max_length=PLACEHOLDER)
    position: Optional[int] = Field(None, ge=0)
    show_in_list: Optional[bool] = None
    show_in_report: Optional[bool] = None
    is_active: Optional[bool] = None


class CustomFieldDefinitionResponse(BaseModel):
    id: str
    entity_type: str
    field_key: str
    label: str
    field_type: str
    options: Optional[List[str]] = None
    required: bool
    help_text: Optional[str] = None
    placeholder: Optional[str] = None
    position: int
    show_in_list: bool
    show_in_report: bool
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class FieldReorderItem(BaseModel):
    id: str
    position: int = Field(..., ge=0)


class FieldReorderRequest(BaseModel):
    fields: List[FieldReorderItem] = Field(..., min_length=1)
