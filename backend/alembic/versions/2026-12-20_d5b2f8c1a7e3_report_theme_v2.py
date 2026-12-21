"""report theme v2: five choices plus token overrides (new look)

Revision ID: d5b2f8c1a7e3
Revises: c7d1e9a2b5f4
Create Date: 2026-12-20

``report_themes`` gains the paged engine's theme (docs/report-engine-weasyprint.md
sections 8.1 to 8.4): ``brand_color``, ``font_pair``, ``cover_style``,
``density``, ``advanced`` (token name → value) and ``schema_version``
(1 = the old columns only, 2 = migrated).

``cover_style`` is a new column rather than a remap of ``cover_template``
in place: the ReportLab engine still reads ``cover_template`` and must keep
printing exactly what it prints today, so every old column is left alone.

Every row is then mapped by section 8.3. The mapping is FROZEN here (a copy
of ``utils/reports/tokens.py::legacy_theme_to_v2`` and of the old default
values it compares against as of this revision), not imported: a migration
must give the same result whenever it runs, and the app code will move on.
``tests/test_report_theme_v2.py`` checks this copy against the live
function.

The system theme (``SYSTEM_REPORT_THEME_ID``) is rewritten to the new look
outright (decision: the new look is the default for everyone). Another
theme an administrator made the default stays the default; it is migrated
like any other row (decision 3). ``is_default`` is not touched.

Downgrade drops the new columns; the old ones were never changed.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5b2f8c1a7e3'
down_revision: Union[str, None] = 'c7d1e9a2b5f4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SYSTEM_REPORT_THEME_ID = "00000000-0000-0000-0000-00000000d347"

# ── Frozen copy of the section 8.3 mapping (tokens.py at 84318932) ──────

NEW_LOOK = {
    "brand_color": "#b3202a",
    "font_pair": "modern",
    "cover_style": "dark",
    "density": "normal",
    "advanced": {},
}

# Every set of values a row got without anyone choosing them: the old
# renderer fallbacks (common._DEFAULTS), the old seeded system theme
# (seed_defaults._DEFAULT_REPORT_THEME) and the create form's defaults
# (schemas.report_theme.ReportThemeCreate). Colour columns only.
OLD_DEFAULT_SETS = (
    {   # common._DEFAULTS
        "primary_color": "#dc2626", "secondary_color": "#1e293b",
        "header_text_color": "#0f172a", "body_text_color": "#334155",
        "table_header_bg": "#1e293b", "table_header_text": "#ffffff",
        "table_alt_row_bg": "#f8fafc", "table_grid_color": "#cbd5e1",
        "severity_critical_color": "#dc2626", "severity_high_color": "#ea580c",
        "severity_medium_color": "#d97706", "severity_low_color": "#2563eb",
        "severity_info_color": "#64748b",
    },
    {   # seed_defaults._DEFAULT_REPORT_THEME
        "primary_color": "#dc2626", "secondary_color": "#1e293b",
        "header_text_color": "#0f172a", "body_text_color": "#334155",
        "table_header_bg": "#1e293b", "table_header_text": "#ffffff",
    },
    {   # ReportThemeCreate defaults
        "primary_color": "#4f46e5", "secondary_color": "#7c3aed",
        "header_text_color": "#1e293b", "body_text_color": "#334155",
        "table_header_bg": "#4f46e5", "table_header_text": "#ffffff",
    },
)
OLD_ZEBRA_DEFAULT = True
OLD_COVER_DEFAULT = "banded"

LEGACY_COVER = {"minimal": "light", "banded": "band", "full_bleed_image": "image", "classified": "dark"}
COVER_STYLES = ("dark", "light", "band", "image")
LEGACY_FONT_FAMILY = {"Helvetica": "classic", "Times-Roman": "formal", "Courier": "classic"}

LEGACY_COLOUR_TOKENS = {
    "secondary_color": "rw-secondary",
    "header_text_color": "rw-ink",
    "body_text_color": "rw-body",
    "table_header_bg": "rw-table-head-bg",
    "table_header_text": "rw-table-head-fg",
    "severity_critical_color": "rw-critical",
    "severity_high_color": "rw-high",
    "severity_medium_color": "rw-medium",
    "severity_low_color": "rw-low",
    "severity_info_color": "rw-info",
    "table_alt_row_bg": "rw-zebra",
    "table_grid_color": "rw-grid",
}

OLD_FONT_DEFAULT = "Helvetica"

COLUMNS = ("primary_color",) + tuple(LEGACY_COLOUR_TOKENS) + (
    "font_family", "font_size_body", "cover_template", "table_zebra_enabled")


def _hex(value):
    """``#rgb`` / ``#rrggbb`` → lowercase ``#rrggbb``; anything else → None."""
    if not isinstance(value, str):
        return None
    if len(value) not in (4, 7) or value[0] != "#":
        return None
    h = value[1:].lower()
    if not h.isascii() or any(c not in "0123456789abcdef" for c in h):
        return None
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _is_old_default(col, val):
    return any(val == d.get(col) for d in OLD_DEFAULT_SETS if d.get(col))


def _density(size):
    try:
        n = int(size)
    except (TypeError, ValueError):
        return "normal"
    if n <= 9:
        return "compact"
    if n == 10:
        return "normal"
    return "spacious"


def map_row(row: dict) -> dict:
    """One row's old columns → the v2 values (section 8.3)."""
    primary = _hex(row.get("primary_color"))
    brand = primary if primary and not _is_old_default("primary_color", primary) else NEW_LOOK["brand_color"]
    # Untouched cover / font (empty or the old default) → the new look's.
    cover_old = row.get("cover_template")
    if not cover_old or cover_old == OLD_COVER_DEFAULT:
        cover = NEW_LOOK["cover_style"]
    else:
        cover = LEGACY_COVER.get(cover_old, cover_old if cover_old in COVER_STYLES else "dark")
    font_old = (row.get("font_family") or "").strip()
    font_pair = (NEW_LOOK["font_pair"] if not font_old or font_old == OLD_FONT_DEFAULT
                 else LEGACY_FONT_FAMILY.get(font_old, "classic"))

    advanced = {}
    for col, token in LEGACY_COLOUR_TOKENS.items():
        if col == "table_alt_row_bg":
            continue
        val = _hex(row.get(col))
        if val is not None and not _is_old_default(col, val):
            advanced[token] = val
    zebra_on = row.get("table_zebra_enabled")
    zebra_on = OLD_ZEBRA_DEFAULT if zebra_on is None else bool(zebra_on)
    if zebra_on != OLD_ZEBRA_DEFAULT:
        if not zebra_on:
            advanced["rw-zebra"] = "transparent"
    else:
        alt = _hex(row.get("table_alt_row_bg"))
        if alt is not None and not _is_old_default("table_alt_row_bg", alt):
            advanced["rw-zebra"] = alt

    return {
        "brand_color": brand,
        "font_pair": font_pair,
        "density": _density(row.get("font_size_body")),
        "cover_style": cover,
        "advanced": advanced,
    }


def upgrade() -> None:
    op.add_column('report_themes', sa.Column('brand_color', sa.String(9), nullable=True))
    op.add_column('report_themes', sa.Column('font_pair', sa.String(20), nullable=True))
    op.add_column('report_themes', sa.Column('cover_style', sa.String(20), nullable=True))
    op.add_column('report_themes', sa.Column('density', sa.String(20), nullable=True))
    op.add_column('report_themes', sa.Column('advanced', sa.JSON(), nullable=True))
    op.add_column('report_themes', sa.Column('schema_version', sa.Integer(), nullable=False,
                                             server_default=sa.text('1')))

    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, " + ", ".join(COLUMNS) + " FROM report_themes")).mappings().all()
    update = sa.text(
        "UPDATE report_themes SET brand_color = :brand_color, font_pair = :font_pair, "
        "cover_style = :cover_style, density = :density, advanced = :advanced, "
        "schema_version = 2 WHERE id = :id"
    ).bindparams(sa.bindparam('advanced', type_=sa.JSON()))
    for row in rows:
        values = dict(NEW_LOOK) if row["id"] == SYSTEM_REPORT_THEME_ID else map_row(dict(row))
        conn.execute(update, {**values, "id": row["id"]})


def downgrade() -> None:
    for col in ('schema_version', 'advanced', 'density', 'cover_style', 'font_pair', 'brand_color'):
        op.drop_column('report_themes', col)
