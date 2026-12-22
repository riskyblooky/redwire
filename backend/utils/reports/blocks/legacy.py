"""Old section kinds → blocks (docs/report-engine-weasyprint.md 9.1).

Used where sections arrive without a block type:

- the migration's frozen copy (``alembic/versions/2026-12-21_e8a4c2d9f1b7_report_blocks.py``)
  does the same for stored layouts, and ``tests/test_report_blocks_migration.py``
  checks the two agree;
- section lists built in memory without ``block_type`` (the theme preview,
  tests, plugins): ``expand_rows`` makes today's fixed output order explicit,
  so they render exactly as before;
- API clients that send only ``section_type`` (``derive_payload``), and
  engagement archives exported before blocks.

Old section → blocks:

=================== ============================================================
(implicit)          ``cover`` first, ``contents`` second
(implicit)          ``risk_overview`` and ``attack_narrative`` (mode graph) next,
                    when the layout has a findings section
``text``            ``text``
``findings``        ``findings_summary`` then ``finding_details`` (no title of its
                    own: it continues the summary, as the one section did)
``testcases``       ``test_cases``
``cleanup_artifacts`` ``cleanup``
=================== ============================================================
"""
from __future__ import annotations

from typing import Optional

# section_type value → block_type, one to one where it is.
_SINGLE = {'text': 'text', 'testcases': 'test_cases', 'cleanup_artifacts': 'cleanup'}
# block_type → the section_type still written for the old kinds (ReportLab,
# Word and Markdown read it until ReportLab is deleted); None for new kinds.
SECTION_TYPE_OF = {'text': 'text', 'findings_summary': 'findings', 'finding_details': 'findings',
                   'test_cases': 'testcases', 'cleanup': 'cleanup_artifacts'}

# Default titles of the parts that used to be implicit.
STRUCTURAL_TITLES = {'cover': 'Cover', 'contents': 'Contents', 'risk_overview': 'Risk Overview',
                     'attack_narrative': 'Attack Graph'}

# The finding details a findings section printed: today's fields in today's
# order (custom fields too: no cf: entry means all report-visible ones), every
# finding on its own page, no compact findings, each finding's attack path
# (still subject to the theme's attack graph switch), no title of its own.
LEGACY_DETAILS_OPTIONS = {
    'show_title': False,
    'fields': ['description', 'impact', 'steps_to_reproduce', 'technical_details', 'mitigations', 'references'],
    'compact_from': None,
    'attack_path': True,
}


def _value(v) -> str:
    return str(getattr(v, 'value', v) or '').lower()


def section_type_for(block_type: str) -> Optional[str]:
    return SECTION_TYPE_OF.get(block_type)


def blocks_for_section(row: dict) -> list[dict]:
    """One old section (a dict with section_type, title, content, marking,
    page break) → its block dicts (block_type, options added)."""
    st = _value(row.get('section_type')) or 'text'
    if st == 'findings':
        return [{**row, 'block_type': 'findings_summary', 'options': {}},
                {**row, 'block_type': 'finding_details', 'options': dict(LEGACY_DETAILS_OPTIONS)}]
    return [{**row, 'block_type': _SINGLE.get(st, 'text'), 'options': {}}]


def structural(block_type: str, **extra) -> dict:
    return {'block_type': block_type, 'section_type': None, 'title': STRUCTURAL_TITLES[block_type],
            'content': '', 'classification_level': None, 'classification_suffix': None,
            'page_break_before': False,
            'options': {'mode': 'graph'} if block_type == 'attack_narrative' else {}, **extra}


def expand_rows(rows: list[dict]) -> list[dict]:
    """A whole old layout → its blocks, with the implicit parts made explicit
    in the order they printed."""
    has_findings = any(_value(r.get('section_type')) == 'findings' for r in rows)
    out = [structural('cover'), structural('contents')]
    if has_findings:
        out += [structural('risk_overview'), structural('attack_narrative')]
    for r in rows:
        out += blocks_for_section(r)
    return out


def derive_payload(items: list[dict], existing: Optional[dict] = None) -> list[dict]:
    """An API section list in which some items carry no ``block_type`` (an
    old client): each such item gets one.

    - An item naming one of the layout's sections (``existing``: id →
      ``{block_type, options, content_ref_id}``) keeps that section's block
      type, and its options and library link unless it sends them, so an old
      client that loads, edits and saves a block layout changes only what it
      knows about.
    - Otherwise the type is derived from ``section_type`` (none → text).
      ``findings`` becomes ``findings_summary`` + ``finding_details``, except
      that a run of consecutive such items is read as one summary followed by
      details: a client round-tripping a migrated pair without its ids must
      not double it.

    Items that carry ``block_type`` pass through. Returns new dicts."""
    existing = existing or {}
    out: list[dict] = []
    run: list[dict] = []          # consecutive old-style findings items

    def flush():
        if not run:
            return
        first = dict(run[0], block_type='findings_summary', options=run[0].get('options') or {})
        out.append(first)
        rest = run[1:] or [dict(run[0], id=None)]
        for r in rest:
            out.append(dict(r, block_type='finding_details',
                            options=r.get('options') or dict(LEGACY_DETAILS_OPTIONS)))
        run.clear()

    for item in items:
        known = existing.get(item.get('id')) if item.get('id') else None
        if not item.get('block_type') and not known and (_value(item.get('section_type')) or 'text') == 'findings':
            run.append(item)
            continue
        flush()
        if item.get('block_type'):
            out.append(dict(item))
        elif known:
            merged = dict(item, block_type=known['block_type'])
            if merged.get('options') is None:
                merged['options'] = known.get('options')
            if 'content_ref_id' not in item:
                merged['content_ref_id'] = known.get('content_ref_id')
            out.append(merged)
        else:
            st = _value(item.get('section_type')) or 'text'
            out.append(dict(item, block_type=_SINGLE.get(st, 'text'), options=item.get('options') or {}))
    flush()
    return out
