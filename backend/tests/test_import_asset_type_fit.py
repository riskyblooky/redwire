"""A scanner can report an asset type of any length; the preview and the
commit cut it to the assets.asset_type column instead of failing the import."""

from __future__ import annotations

from models.asset import Asset
from routers.imports import _fit_asset_type, _parsed_to_preview
from utils.parsers import ParsedAsset, ParsedImportData


def test_long_asset_type_fits_the_column():
    limit = Asset.__table__.c.asset_type.type.length
    long_type = "  " + "Very Long Scanner Category " * 20
    assert len(_fit_asset_type(long_type)) == limit
    assert _fit_asset_type(" Server ") == "Server"

    parsed = ParsedImportData(source_tool="nessus", assets=[
        ParsedAsset(name="h", asset_type=long_type, identifier="10.1.1.1")])
    preview = _parsed_to_preview(parsed, set(), set())
    assert len(preview.assets[0].asset_type) == limit
