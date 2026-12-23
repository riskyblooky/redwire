"""Report theme v2 (docs/report-engine-weasyprint.md 8.1 to 8.5, milestone M5):
the data migration, the API's new fields and their validation, the derive
and preview endpoints, and the paged engine's cover style."""

from __future__ import annotations

import asyncio
import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from models.report_theme import ReportTheme

MIGRATION = next((Path(__file__).resolve().parent.parent / "alembic" / "versions")
                 .glob("*_d5b2f8c1a7e3_report_theme_v2.py"))
SYSTEM_ID = "00000000-0000-0000-0000-00000000d347"


def _migration():
    spec = importlib.util.spec_from_file_location("m5_report_theme_v2", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    """The dev stack's Redis is shared: a slot key of our own."""
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


# ── the migration's frozen mapping ──────────────────────────────────────────

_ROWS = [
    {},                                                                   # all null
    {"primary_color": "#DC2626", "font_family": "Helvetica", "font_size_body": 10, "cover_template": "banded"},
    {"primary_color": "#4F46E5", "secondary_color": "#7C3AED", "header_text_color": "#1E293B",
     "table_header_bg": "#4F46E5", "table_header_text": "#FFFFFF"},      # the create form's defaults
    {"primary_color": "#7C3AED", "secondary_color": "#3B0764", "header_text_color": "#1E1B4B",
     "table_header_bg": "#4C1D95", "severity_high_color": "#EA580C"},    # a preset palette
    {"primary_color": "#c10005", "cover_template": "minimal", "table_zebra_enabled": False,
     "font_family": "Times-Roman", "font_size_body": 8},
    {"primary_color": "#abc", "table_alt_row_bg": "#eeeeee", "table_zebra_enabled": True,
     "cover_template": "full_bleed_image", "font_size_body": 12, "font_family": "Courier"},
    {"primary_color": "not a colour", "severity_critical_color": "#zzzzzz", "table_grid_color": "#123456",
     "cover_template": "classified", "font_size_body": "x"},
    {"cover_template": "something-else", "font_family": "Comic Sans", "severity_info_color": "#64748B"},
]


@pytest.mark.parametrize("row", _ROWS)
def test_frozen_mapping_matches_tokens_legacy_theme_to_v2(row):
    """The migration carries a frozen copy of the 8.3 mapping; today it must
    agree with the live function exactly."""
    from utils.reports.tokens import legacy_theme_to_v2
    live = legacy_theme_to_v2(row)
    frozen = _migration().map_row(row)
    assert frozen == {"brand_color": live["brand_color"], "font_pair": live["font_pair"],
                      "density": live["density"], "cover_style": live["cover_template"],
                      "advanced": live["advanced"]}


def test_seeded_system_theme_is_the_new_look():
    from seed_defaults import _DEFAULT_REPORT_THEME as seed
    new_look = _migration().NEW_LOOK
    assert {k: seed[k] for k in new_look} == new_look and seed["schema_version"] == 2
    # The old columns stay as they were (the HTML and Word reports read them).
    assert seed["primary_color"] == "#DC2626" and seed["font_family"] == "Helvetica"


def _sync_url():
    from tests.conftest import _test_db_url
    return _test_db_url().replace("+asyncpg", "+psycopg2")


_OLD_COLUMNS = """
id varchar primary key, name varchar(255) not null, is_default boolean not null default false,
is_system boolean not null default false,
primary_color varchar(9) not null default '#4F46E5', secondary_color varchar(9) not null default '#7C3AED',
header_text_color varchar(9) not null default '#1E293B', body_text_color varchar(9) not null default '#334155',
table_header_bg varchar(9) not null default '#4F46E5', table_header_text varchar(9) not null default '#FFFFFF',
font_family varchar(50) not null default 'Helvetica', font_size_body integer not null default 10,
severity_critical_color varchar(9), severity_high_color varchar(9), severity_medium_color varchar(9),
severity_low_color varchar(9), severity_info_color varchar(9), table_zebra_enabled boolean,
table_alt_row_bg varchar(9), table_grid_color varchar(9), cover_template varchar(40)
"""


def test_migration_upgrade_and_downgrade_on_a_real_table():
    """Upgrade on a copy of the old table: the system theme becomes the new
    look, a customised theme keeps its customisations as overrides, an
    administrator's default stays the default; old columns are untouched.
    Downgrade drops exactly the new columns."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    mig = _migration()
    schema = f"m5mig_{uuid.uuid4().hex[:8]}"
    engine = sa.create_engine(_sync_url())
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(sa.text(f'SET search_path TO "{schema}"'))
            conn.execute(sa.text(f"CREATE TABLE report_themes ({_OLD_COLUMNS})"))
            ins = sa.text("INSERT INTO report_themes (id, name, is_default, is_system, primary_color, secondary_color, "
                          "header_text_color, table_header_bg, font_family, font_size_body, cover_template, "
                          "severity_high_color, table_zebra_enabled) VALUES (:id, :name, :d, :s, :p, :sec, :h, :th, "
                          ":ff, :fs, :ct, :high, :zebra)")
            conn.execute(ins, [
                # The system theme, even customised, becomes the new look.
                dict(id=SYSTEM_ID, name="RedWire Default", d=False, s=True, p="#0055ff", sec="#1E293B",
                     h="#0F172A", th="#1E293B", ff="Helvetica", fs=10, ct=None, high=None, zebra=None),
                # A customised theme an administrator made the default.
                dict(id="custom", name="Acme", d=True, s=False, p="#7C3AED", sec="#3B0764", h="#1E1B4B",
                     th="#4C1D95", ff="Times-Roman", fs=11, ct="minimal", high="#ff00aa", zebra=False),
                # A copy of the create form's defaults: nothing customised.
                dict(id="plain", name="Plain", d=False, s=False, p="#4F46E5", sec="#7C3AED", h="#1E293B",
                     th="#4F46E5", ff="Helvetica", fs=9, ct="banded", high="#EA580C", zebra=True),
            ])
            before = [dict(r) for r in conn.execute(sa.text("SELECT * FROM report_themes ORDER BY id")).mappings()]

            ops = Operations(MigrationContext.configure(conn))
            mig.op = ops
            mig.upgrade()
            rows = {r["id"]: dict(r) for r in conn.execute(sa.text("SELECT * FROM report_themes")).mappings()}

            sys_row = rows[SYSTEM_ID]
            assert {k: sys_row[k] for k in mig.NEW_LOOK} == mig.NEW_LOOK and sys_row["schema_version"] == 2
            custom = rows["custom"]
            assert custom["is_default"] is True                       # decision 3
            assert custom["brand_color"] == "#7c3aed" and custom["font_pair"] == "formal"
            assert custom["density"] == "spacious" and custom["cover_style"] == "light"
            assert custom["advanced"] == {"rw-secondary": "#3b0764", "rw-ink": "#1e1b4b",
                                          "rw-table-head-bg": "#4c1d95", "rw-high": "#ff00aa",
                                          "rw-zebra": "transparent"}
            plain = rows["plain"]
            assert plain["brand_color"] == "#b3202a" and plain["advanced"] == {}
            assert plain["density"] == "compact" and plain["cover_style"] == "dark"
            assert plain["font_pair"] == "modern"                     # untouched Helvetica → Plex
            # Old columns: byte for byte what they were.
            for old in before:
                for k, v in old.items():
                    assert rows[old["id"]][k] == v, (old["id"], k)

            mig.downgrade()
            cols = {c["name"] for c in sa.inspect(conn).get_columns("report_themes", schema=schema)}
            assert not cols & {"brand_color", "font_pair", "cover_style", "density", "advanced", "schema_version"}
            after = [dict(r) for r in conn.execute(sa.text("SELECT * FROM report_themes ORDER BY id")).mappings()]
            assert after == before
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()


# ── API: fields and validation ──────────────────────────────────────────────

async def _admin(make_user, authenticate_as):
    user = await make_user(role="admin")
    authenticate_as(user)
    return user


async def test_create_and_update_carry_the_v2_fields(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes", json={
        "name": f"V2 {uuid.uuid4().hex[:6]}", "brand_color": "#1D4ED8", "font_pair": "formal",
        "cover_style": "band", "density": "compact", "advanced": {"--rw-high": "#C2410C", "rw-size": "9pt"}})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["brand_color"] == "#1d4ed8" and body["font_pair"] == "formal"
    assert body["cover_style"] == "band" and body["density"] == "compact" and body["schema_version"] == 2
    assert body["advanced"] == {"rw-high": "#c2410c", "rw-size": "9pt"}
    assert body["warnings"] == []

    # A low-contrast override is saved, with a warning (not an error).
    r = await client.put(f"/report-themes/{body['id']}", json={"advanced": {"rw-high": "#ff9999"}})
    assert r.status_code == 200, r.text
    assert r.json()["advanced"] == {"rw-high": "#ff9999"}
    assert [w["token"] for w in r.json()["warnings"]] == ["rw-high"]
    r = await client.get(f"/report-themes/{body['id']}")
    assert [w["token"] for w in r.json()["warnings"]] == ["rw-high"]


async def test_create_without_v2_fields_maps_the_old_ones(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes", json={"name": f"Old {uuid.uuid4().hex[:6]}", "primary_color": "#059669",
                                                  "font_family": "Times-Roman", "cover_template": "minimal"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["brand_color"], b["font_pair"], b["cover_style"], b["density"]) == ("#059669", "formal", "light", "normal")
    assert b["schema_version"] == 2 and b["cover_template"] == "minimal"   # old column untouched


async def test_update_of_a_v1_row_settles_its_v2_values(client, db_session, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    row = ReportTheme(id=str(uuid.uuid4()), name=f"V1 {uuid.uuid4().hex[:6]}", primary_color="#0D9488",
                      schema_version=1)
    db_session.add(row)
    await db_session.flush()
    r = await client.put(f"/report-themes/{row.id}", json={"description": "touched"})
    assert r.status_code == 200, r.text
    assert r.json()["schema_version"] == 2 and r.json()["brand_color"] == "#0d9488"


@pytest.mark.parametrize("advanced", [
    {"rw-unknown": "#ffffff"},                                   # not a token
    {"rw-brand;}body{background:red": "#ffffff"},               # injection in the name
    {"rw-brand": "red;}body{background:url(http://x)}"},        # injection in the value
    {"rw-brand": "#fff;color:red"},
    {"rw-font-body": "'Comic Sans', serif"},                     # fonts take a pair key only
    {"rw-font-body": "modern'}"},
    {"rw-size": "99pt"},                                          # out of range
    {"rw-size": "9px"},                                           # unit not allowed
    {"rw-leading": True},
    {"rw-space": {"nested": 1}},
    {"rw-zebra": "url(rw-font:x)"},
    {"rw-table-head-bg": "var(--rw-brand)"},
    {f"rw-x{i}": "#fff" for i in range(41)},                     # too many
])
async def test_bad_advanced_overrides_are_refused(client, make_user, authenticate_as, advanced):
    await _admin(make_user, authenticate_as)
    for method, url in (("post", "/report-themes"), ("post", "/report-themes/derive"),
                        ("post", "/report-themes/preview")):
        body = {"advanced": advanced}
        if url == "/report-themes":
            body["name"] = f"Bad {uuid.uuid4().hex[:6]}"
        r = await getattr(client, method)(url, json=body)
        assert r.status_code == 422, (url, r.text)


@pytest.mark.parametrize("field,value", [("brand_color", "red"), ("brand_color", "#12345"),
                                         ("font_pair", "comic"), ("cover_style", "full_bleed_image"),
                                         ("density", "huge")])
async def test_bad_choices_are_refused(client, make_user, authenticate_as, field, value):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes/derive", json={field: value})
    assert r.status_code == 422


async def test_derive_returns_tokens_and_contrast_warnings(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes/derive", json={"brand_color": "#ffdd00", "font_pair": "classic",
                                                         "advanced": {"rw-high": "#ff9999"}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["tokens"]["rw-brand"] == "#ffdd00" and d["tokens"]["rw-on-brand"] == "#16202c"
    assert "Liberation Sans" in d["tokens"]["rw-font-body"]
    assert d["choices"]["font_pair"] == "classic"
    assert {w["token"] for w in d["warnings"]} == {"rw-high"}
    # The brand's link colour is darkened until readable: no warning for it.
    from utils.reports.tokens import contrast_ratio
    assert contrast_ratio(d["tokens"]["rw-brand-text"], "#ffffff") >= 4.5


async def test_derive_and_preview_need_manage_report_themes(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    for url in ("/report-themes/derive", "/report-themes/preview"):
        r = await client.post(url, json={})
        assert r.status_code == 403, (url, r.text)


async def test_derive_and_preview_need_a_login(client):
    for url in ("/report-themes/derive", "/report-themes/preview"):
        assert (await client.post(url, json={})).status_code == 401


# ── preview ─────────────────────────────────────────────────────────────────

def _is_webp(data_uri: str) -> bool:
    import base64
    assert data_uri.startswith("data:image/webp;base64,")
    raw = base64.b64decode(data_uri.split(",", 1)[1])
    return raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"


async def test_preview_returns_page_images(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes/preview", json={"brand_color": "#0f766e", "cover_style": "light",
                                                          "density": "spacious", "page_size": "a4"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert 4 <= len(d["pages"]) <= 6 and d["page_count"] >= len(d["pages"])
    assert all(_is_webp(p["image"]) for p in d["pages"])
    assert d["pages"][0]["number"] == 1 and d["pages"][0]["width"] < d["pages"][0]["height"]
    assert d["warnings"] == []


async def test_preview_with_an_unknown_marking_profile_is_404(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/report-themes/preview", json={"marking_profile_id": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_one_preview_at_a_time_per_worker(client, make_user, authenticate_as, monkeypatch):
    import routers.report_themes as rt
    await _admin(make_user, authenticate_as)
    monkeypatch.setattr(rt, "PREVIEW_WAIT_S", 0.05)
    await rt.preview_lock().acquire()
    try:
        r = await client.post("/report-themes/preview", json={})
        assert r.status_code == 503 and r.headers.get("retry-after")
    finally:
        rt.preview_lock().release()


async def test_preview_does_not_take_the_render_slot(client, make_user, authenticate_as):
    """A long report holding the cross-worker slot must not block the editor."""
    from utils.reports.render_slot import render_slot
    await _admin(make_user, authenticate_as)
    async with render_slot():
        r = await asyncio.wait_for(client.post("/report-themes/preview", json={"font_pair": "classic"}), 60)
    assert r.status_code == 200, r.text


def test_preview_renders_with_a_marking_profile():
    from tests.report_factories import _profile
    from utils.reports.theme_preview import render_preview
    out = render_preview({"cover_style": "dark"}, _profile(), max_pages=2)
    assert len(out["pages"]) == 2 and all(p["webp"][:4] == b"RIFF" for p in out["pages"])


# ── the paged engine: cover style and tokens ────────────────────────────────

def _job(theme, tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.job import build_job
    from utils.reports.theme_preview import _sample
    gen = PagedReportGenerator(theme=theme, **_sample())
    return build_job(gen, str(tmp_path))


def _png_uri():
    import base64
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 60), (10, 80, 160)).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@pytest.mark.parametrize("style", ["dark", "light", "band", "image"])
def test_job_carries_the_cover_style(style, tmp_path):
    from utils.reports.theme_preview import preview_theme
    job = _job(preview_theme({"cover_style": style, "cover_background_base64": _png_uri()}), tmp_path)
    assert job["paged"]["cover"]["style"] == style
    assert job["paged"]["cover"]["background"] is (style == "image")
    assert ("cover-bg" in job["assets"]) is (style == "image")


def test_job_tokens_follow_the_v2_theme(tmp_path):
    from utils.reports.paged.style import valid
    from utils.reports.theme_preview import preview_theme
    job = _job(preview_theme({"brand_color": "#1d4ed8", "font_pair": "formal", "density": "compact",
                              "advanced": {"rw-critical": "#990000"}}), tmp_path)
    t = job["paged"]["tokens"]
    assert t["rw-brand"] == "#1d4ed8" and t["rw-critical"] == "#990000" and t["rw-size"] == "8.8pt"
    assert "Liberation Serif" in t["rw-font-body"]
    assert all(valid(k, v) for k, v in t.items())


def test_a_legacy_row_keeps_its_cover_template_mapping(tmp_path):
    """A row the migration has not seen (schema_version 1) maps its old
    cover template the way tokens.py does."""
    from types import SimpleNamespace
    from utils.reports.paged.job import cover_style_of
    assert cover_style_of(SimpleNamespace(cover_template="minimal", schema_version=1)) == "light"
    assert cover_style_of(None) == "dark"
