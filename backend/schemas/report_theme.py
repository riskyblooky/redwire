from pydantic import BaseModel, Field, ConfigDict, field_validator
from schemas.base import Instant
from typing import Any, Literal, Optional
from schemas._field_limits import (
    DESCRIPTION,
    ENUM_STR,
    HEX_COLOR,
    JSON_BLOB,
    NAME,
    PAGE_SIZE_NAME,
    REPORT_REFERENCE,
    REPORT_VERSION,
    SHORT_LABEL,
    TITLE,
)


# The legacy font families (the removed Classic PDF engine's); kept on the theme.
ReportFont = Literal["Helvetica", "Times-Roman", "Courier"]

# ── v2 theme: the paged engine's five choices (docs/report-engine-weasyprint.md 8.1)
FontPair = Literal["classic", "formal", "modern"]
CoverStyle = Literal["dark", "light", "band", "image"]
Density = Literal["compact", "normal", "spacious"]
MAX_ADVANCED_TOKENS = 40


def check_brand_color(value: Optional[str]) -> Optional[str]:
    """A hex colour (``#rgb`` / ``#rrggbb``) → lowercase ``#rrggbb``."""
    if value is None:
        return None
    from utils.reports.tokens import normalise_hex
    hexed = normalise_hex(value)
    if hexed is None:
        raise ValueError("brand_color must be a hex colour such as #b3202a")
    return hexed


def check_advanced(value: Optional[dict]) -> Optional[dict]:
    """Token overrides: every name must be a known token and every value must
    match that token's pattern (``tokens.validate_override``); anything else
    is refused (422), never stored. Names are stored without a leading
    ``--``; colours in canonical ``#rrggbb``. Contrast is not checked here:
    a low-contrast override is allowed and reported as a warning."""
    if value is None:
        return None
    from utils.reports.tokens import TOKEN_SPECS, normalise_hex, validate_override
    if len(value) > MAX_ADVANCED_TOKENS:
        raise ValueError(f"advanced may hold at most {MAX_ADVANCED_TOKENS} overrides")
    out: dict[str, Any] = {}
    errors = []
    for raw_name, raw_value in value.items():
        name = raw_name[2:] if isinstance(raw_name, str) and raw_name.startswith("--") else raw_name
        shown = str(raw_name)[:64]
        if name not in TOKEN_SPECS:
            errors.append(f"{shown!r} is not a theme token")
            continue
        if validate_override(name, raw_value) is None:
            errors.append(f"{shown!r} has a value that is not allowed for it")
            continue
        spec = TOKEN_SPECS[name]
        if spec.kind == "colour" and raw_value != "transparent":
            raw_value = normalise_hex(raw_value)
        out[name] = raw_value
    if errors:
        raise ValueError("; ".join(errors[:10]))
    return out


class ThemeV2Fields(BaseModel):
    """The v2 choices, as accepted by create, update, derive and preview."""
    brand_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    font_pair: Optional[FontPair] = None
    cover_style: Optional[CoverStyle] = None
    density: Optional[Density] = None
    advanced: Optional[dict[str, Any]] = None

    @field_validator("brand_color")
    @classmethod
    def _brand(cls, v):
        return check_brand_color(v)

    @field_validator("advanced")
    @classmethod
    def _advanced(cls, v):
        return check_advanced(v)


class ReportThemeCreate(ThemeV2Fields):
    name: str = Field(..., max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    primary_color: str = Field("#4F46E5", max_length=HEX_COLOR)
    secondary_color: str = Field("#7C3AED", max_length=HEX_COLOR)
    header_text_color: str = Field("#1E293B", max_length=HEX_COLOR)
    body_text_color: str = Field("#334155", max_length=HEX_COLOR)
    table_header_bg: str = Field("#4F46E5", max_length=HEX_COLOR)
    table_header_text: str = Field("#FFFFFF", max_length=HEX_COLOR)
    font_family: ReportFont = "Helvetica"
    font_size_body: int = 10
    font_size_heading: int = 20
    logo_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    logo_scale: Optional[int] = Field(None, ge=10, le=400)
    show_page_numbers: bool = True
    show_cover_page: bool = True
    cover_title: str = Field("Security Assessment Report", max_length=TITLE)
    header_text: Optional[str] = Field(None, max_length=TITLE)
    footer_text: Optional[str] = Field("CONFIDENTIAL", max_length=TITLE)
    page_size: str = Field("letter", max_length=PAGE_SIZE_NAME)
    # Deepened controls (all optional; generator falls back to its defaults).
    severity_critical_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_high_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_medium_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_low_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_info_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_zebra_enabled: Optional[bool] = None
    table_alt_row_bg: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_grid_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    header_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    show_page_x_of_y: Optional[bool] = None
    cover_template: Optional[str] = Field(None, max_length=ENUM_STR)
    cover_subtitle: Optional[str] = Field(None, max_length=TITLE)
    cover_background_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    report_reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    report_version: Optional[str] = Field(None, max_length=REPORT_VERSION)
    show_evidence_filenames: Optional[bool] = None
    show_finding_severity_bar: Optional[bool] = None
    show_section_title_background: Optional[bool] = None
    # Findings-derived sections; null counts as on.
    show_risk_overview: Optional[bool] = True
    show_attack_graph: Optional[bool] = True
    is_default: bool = False


class ReportThemeUpdate(ThemeV2Fields):
    name: Optional[str] = Field(None, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    primary_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    secondary_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    header_text_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    body_text_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_header_bg: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_header_text: Optional[str] = Field(None, max_length=HEX_COLOR)
    font_family: Optional[ReportFont] = None
    font_size_body: Optional[int] = None
    font_size_heading: Optional[int] = None
    logo_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    logo_scale: Optional[int] = Field(None, ge=10, le=400)
    show_page_numbers: Optional[bool] = None
    show_cover_page: Optional[bool] = None
    cover_title: Optional[str] = Field(None, max_length=TITLE)
    header_text: Optional[str] = Field(None, max_length=TITLE)
    footer_text: Optional[str] = Field(None, max_length=TITLE)
    page_size: Optional[str] = Field(None, max_length=PAGE_SIZE_NAME)
    severity_critical_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_high_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_medium_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_low_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    severity_info_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_zebra_enabled: Optional[bool] = None
    table_alt_row_bg: Optional[str] = Field(None, max_length=HEX_COLOR)
    table_grid_color: Optional[str] = Field(None, max_length=HEX_COLOR)
    header_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    show_page_x_of_y: Optional[bool] = None
    cover_template: Optional[str] = Field(None, max_length=ENUM_STR)
    cover_subtitle: Optional[str] = Field(None, max_length=TITLE)
    cover_background_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    report_reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    report_version: Optional[str] = Field(None, max_length=REPORT_VERSION)
    show_evidence_filenames: Optional[bool] = None
    show_finding_severity_bar: Optional[bool] = None
    show_section_title_background: Optional[bool] = None
    show_risk_overview: Optional[bool] = None
    show_attack_graph: Optional[bool] = None
    is_default: Optional[bool] = None


class ReportThemeResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    primary_color: str
    secondary_color: str
    header_text_color: str
    body_text_color: str
    table_header_bg: str
    table_header_text: str
    font_family: str
    font_size_body: int
    font_size_heading: int
    logo_base64: Optional[str] = None
    logo_scale: Optional[int] = None
    show_page_numbers: bool
    show_cover_page: bool
    cover_title: str
    header_text: Optional[str] = None
    footer_text: Optional[str] = None
    page_size: str
    severity_critical_color: Optional[str] = None
    severity_high_color: Optional[str] = None
    severity_medium_color: Optional[str] = None
    severity_low_color: Optional[str] = None
    severity_info_color: Optional[str] = None
    table_zebra_enabled: Optional[bool] = None
    table_alt_row_bg: Optional[str] = None
    table_grid_color: Optional[str] = None
    header_left: Optional[str] = None
    header_center: Optional[str] = None
    header_right: Optional[str] = None
    footer_left: Optional[str] = None
    footer_center: Optional[str] = None
    footer_right: Optional[str] = None
    show_page_x_of_y: Optional[bool] = None
    cover_template: Optional[str] = None
    cover_subtitle: Optional[str] = None
    cover_background_base64: Optional[str] = None
    report_reference: Optional[str] = None
    report_version: Optional[str] = None
    show_evidence_filenames: Optional[bool] = None
    show_finding_severity_bar: Optional[bool] = None
    show_section_title_background: Optional[bool] = None
    show_risk_overview: Optional[bool] = None
    show_attack_graph: Optional[bool] = None
    # v2 (paged engine)
    brand_color: Optional[str] = None
    font_pair: Optional[str] = None
    cover_style: Optional[str] = None
    density: Optional[str] = None
    advanced: Optional[dict[str, Any]] = None
    schema_version: int = 1
    #: Contrast warnings for the v2 values (filled on get / create / update).
    warnings: list[dict] = []
    is_default: bool
    #: The built-in fallback theme: it can't be deleted.
    is_system: bool = False
    created_at: Instant
    updated_at: Instant
    created_by: Optional[str] = None
    updated_by: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ThemePreviewRequest(ThemeV2Fields):
    """Unsaved theme values for ``/report-themes/derive`` and ``/preview``.

    Besides the five choices, the page options the preview honours. Text
    fields are capped like the theme's own."""
    logo_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    logo_scale: Optional[int] = Field(None, ge=10, le=400)
    cover_background_base64: Optional[str] = Field(None, max_length=JSON_BLOB)
    cover_title: Optional[str] = Field(None, max_length=TITLE)
    cover_subtitle: Optional[str] = Field(None, max_length=TITLE)
    page_size: Optional[Literal["letter", "a4"]] = None
    show_cover_page: Optional[bool] = None
    show_page_numbers: Optional[bool] = None
    show_page_x_of_y: Optional[bool] = None
    footer_text: Optional[str] = Field(None, max_length=TITLE)
    header_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    header_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_left: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_center: Optional[str] = Field(None, max_length=SHORT_LABEL)
    footer_right: Optional[str] = Field(None, max_length=SHORT_LABEL)
    marking_profile_id: Optional[str] = Field(None, max_length=64)


class ThemeDeriveResponse(BaseModel):
    tokens: dict[str, str]
    warnings: list[dict]
    choices: dict[str, str]


class ThemePreviewPage(BaseModel):
    number: int
    width: int
    height: int
    #: ``data:image/webp;base64,...``
    image: str


class ThemePreviewResponse(BaseModel):
    pages: list[ThemePreviewPage]
    page_count: int
    warnings: list[dict]
    render_ms: int
