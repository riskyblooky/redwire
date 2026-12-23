"""The engagement's assets: what was in scope, optionally with the findings
the report includes on each. Assets carry no marking of their own, so the
table carries the engagement's default mark, as other aggregates do."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'scope_assets'
label = 'Scope and assets'
description = 'The assets in scope: name, type and address, and the findings on each.'
needs = ('assets',)
formats = (PDF, DOCX, HTML)
template = 'scope_assets'

Column = Literal['name', 'type', 'identifier', 'findings']
COLUMN_LABELS = {'name': 'ASSET', 'type': 'TYPE', 'identifier': 'ADDRESS', 'findings': 'FINDINGS'}


class Options(CommonOptions):
    columns: list[Column] = Field(['name', 'type', 'identifier'], min_length=1, max_length=4,
                                  description='Table columns, in order.')
    only_in_scope: bool = Field(True, description='Leave out assets marked out of scope.')
    only_with_findings: bool = Field(False, description='List only assets that a finding in the report affects.')

    @field_validator('columns')
    @classmethod
    def _dedupe(cls, v):
        return list(dict.fromkeys(v))


def prepare(doc, spec) -> dict:
    """Plain rows from the loaded assets (``doc.extras['assets']``); finding
    refs only for findings the report includes."""
    opts = spec.options
    refs_by_asset: dict = {}
    for f in doc.findings:
        for a in (getattr(f.src, 'assets', None) or []):
            refs_by_asset.setdefault(getattr(a, 'id', None), []).append(f.ref)
    rows = []
    for a in doc.extras.get('assets') or []:
        if opts.get('only_in_scope', True) and not getattr(a, 'in_scope', True):
            continue
        refs = refs_by_asset.get(getattr(a, 'id', None), [])
        if opts.get('only_with_findings') and not refs:
            continue
        rows.append({'name': str(getattr(a, 'name', '') or ''),
                     'type': str(getattr(a, 'asset_type', '') or '').replace('_', ' ').title(),
                     'identifier': str(getattr(a, 'identifier', '') or ''), 'findings': ', '.join(refs)})
    rows.sort(key=lambda r: (r['name'].lower(), r['identifier']))
    return {'rows': rows}


def build(v, b):
    opts = b.get('options') or {}
    rows = (b.get('data') or {}).get('rows') or []
    if not rows and opts.get('hide_when_empty'):
        return None
    cols = [c for c in opts.get('columns') or [] if c in COLUMN_LABELS]
    return v.frame(b, template, rows=[[r.get(c) or '' for c in cols] for r in rows],
                   columns=[{'key': c, 'label': COLUMN_LABELS[c]} for c in cols],
                   above=v.agg_above, below=v.agg_below,
                   intro=v.rich(b.get('content') or '', v.marks(b.get('mark', ''), b.get('mark_color', '')),
                                 level=v.title_level(b)))
