"""The block registry (docs/report-engine-weasyprint.md 9.2).

A report layout is an ordered list of blocks: ``report_sections`` rows with
a ``block_type`` (a registry kind, a string so that adding a kind needs no
``ALTER TYPE``) and ``options`` (JSON, validated by the kind's ``Options``).
One module per kind declares what it is; see ``base.py`` for the contract.

This module also answers the layout-wide questions the content model, the
route and pre-flight ask:

- ``specs(sections)``: the layout's blocks with resolved options, from ORM
  rows or plain objects; a list with no ``block_type`` at all is an old
  in-memory layout and is expanded as the migration expands stored ones
  (``legacy.expand_rows``), so it renders exactly as before;
- ``needs(specs)``: which records some block uses (R7 generalised);
- ``validate_options``: the write-path check (unknown keys are an error).
"""
from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from pydantic import ValidationError

from utils.reports.blocks.base import DOCUMENT_FORMATS, FORMAT_LABELS, OLD_FORMATS  # noqa: F401
from utils.reports.blocks.filters import FINDING_BLOCKS, SEVERITIES, STATUS_GROUPS  # noqa: F401
from utils.reports.blocks import legacy

logger = logging.getLogger(__name__)

# Picker order.
KINDS = (
    'cover', 'contents', 'text', 'key_facts', 'risk_overview', 'findings_summary', 'finding_details',
    'retest_results', 'previous_findings', 'attack_narrative', 'fix_priorities', 'detection_results', 'attack_coverage', 'test_cases',
    'cleanup', 'scope_assets', 'severity_definitions', 'team', 'document_control',
)
# The parts the formats built before blocks always printed in their own
# fixed place; a layout without the block leaves the part out where it can.
STRUCTURAL = ('cover', 'contents', 'risk_overview', 'attack_narrative')


def _known(formats) -> tuple:
    from utils.reports.blocks.base import DOCUMENT_FORMATS
    return tuple(f for f in formats if f in DOCUMENT_FORMATS)


class Block:
    """A kind, read from its module (``blocks/<kind>.py``)."""

    def __init__(self, module):
        self.module = module
        self.kind: str = module.kind
        self.label: str = module.label
        self.description: str = module.description
        self.needs: tuple = tuple(module.needs)
        # Only formats that exist (the Classic PDF was removed in 2.9).
        self.formats: tuple = _known(module.formats)
        self.template: str = getattr(module, 'template', module.kind)
        self.Options = module.Options

    def needs_of(self, options: Optional[dict]) -> tuple:
        """What this block uses with these (resolved) options: a module's
        ``needs_for(options)`` when an option changes it (the attack
        narrative's timeline needs test cases, its graph does not), else
        ``needs``."""
        fn = getattr(self.module, 'needs_for', None)
        return tuple(fn(options or {})) if fn else self.needs

    def formats_of(self, options: Optional[dict]) -> tuple:
        """The formats that print the block *as configured*: a module's
        ``formats_for(options)`` when an option is printed by fewer formats
        than the kind (no kind has one now), else ``formats``."""
        fn = getattr(self.module, 'formats_for', None)
        return _known(fn(options or {})) if fn else self.formats

    def defaults(self) -> dict:
        return self.Options().model_dump(mode='json')

    def schema(self) -> dict:
        return self.Options.model_json_schema()

    def resolve(self, options: Any) -> dict:
        """Stored options → the full option set (defaults filled in). Lenient:
        a stored value that no longer validates (an option removed in a later
        version, a hand-edited row) falls back to its default and is logged;
        a report must still build."""
        raw = options if isinstance(options, dict) else {}
        try:
            return self.Options.model_validate(raw).model_dump(mode='json')
        except ValidationError as exc:
            bad = {str(e['loc'][0]) for e in exc.errors() if e.get('loc')}
            logger.warning('report block %s: stored options %s ignored (%s)', self.kind, sorted(bad),
                           exc.errors()[0].get('msg'))
            kept = {k: v for k, v in raw.items() if k not in bad}
            try:
                return self.Options.model_validate(kept).model_dump(mode='json')
            except ValidationError:
                return self.defaults()

    def prepare(self, doc, spec) -> dict:
        fn = getattr(self.module, 'prepare', None)
        return fn(doc, spec) if fn else {}

    def build(self, view, block: dict):
        return self.module.build(view, block)


_REGISTRY: dict[str, Block] = {}


def _load() -> dict[str, Block]:
    if not _REGISTRY:
        for kind in KINDS:
            _REGISTRY[kind] = Block(importlib.import_module(f'utils.reports.blocks.{kind}'))
    return _REGISTRY


def get(kind: str) -> Optional[Block]:
    return _load().get(kind)


def all_blocks() -> list[Block]:
    return list(_load().values())


class BlockOptionsError(ValueError):
    """Options that don't fit the block's model. ``str()`` is a message for
    the API's 422."""


def validate_options(kind: str, options: Any) -> dict:
    """The write path: options as they will be stored, only the keys sent
    (defaults are not written, so a later default change reaches them).
    Unknown kinds and keys, wrong types and out-of-range values raise
    ``BlockOptionsError``."""
    block = get(kind)
    if block is None:
        raise BlockOptionsError(f"Unknown block type '{kind}'. Known types: {', '.join(KINDS)}.")
    if options is None:
        return {}
    if not isinstance(options, dict):
        raise BlockOptionsError(f'{block.label} options must be an object.')
    try:
        block.Options.model_validate(options)
    except ValidationError as exc:
        msgs = []
        for e in exc.errors():
            where = '.'.join(str(p) for p in e.get('loc') or ()) or 'options'
            if e.get('type') == 'extra_forbidden':
                msgs.append(f"unknown option '{where}'")
            else:
                msgs.append(f"'{where}': {e.get('msg')}")
        raise BlockOptionsError(f"{block.label} block ({kind}): " + '; '.join(msgs[:8]) + '.')
    return dict(options)


def catalogue() -> list[dict]:
    """``GET /report-blocks``: every kind with its options schema and
    defaults."""
    return [{'kind': b.kind, 'label': b.label, 'description': b.description, 'needs': list(b.needs),
             'formats': list(b.formats), 'options_schema': b.schema(), 'default_options': b.defaults()}
            for b in all_blocks()]


# ── a layout's blocks ───────────────────────────────────────────────────────

@dataclass
class BlockSpec:
    """One block of a layout, as the content model uses it. ``src`` is the
    section row (None for a part made explicit from an old in-memory
    layout)."""
    kind: str
    options: dict
    title: str = ''
    content: str = ''
    content_ref_id: Optional[str] = None
    classification_level: Optional[str] = None
    classification_suffix: Optional[str] = None
    page_break_before: bool = False
    section_id: Optional[str] = None
    src: Any = None
    extra: dict = field(default_factory=dict)


def _attr(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def is_legacy(sections) -> bool:
    """A section list built without block types (in memory, before blocks)."""
    return bool(sections) and not any(
        (isinstance(s, dict) and 'block_type' in s) or (not isinstance(s, dict) and hasattr(s, 'block_type'))
        for s in sections)


def specs(sections) -> list[BlockSpec]:
    """The layout's blocks in order, options resolved. Unknown kinds (a row
    written by a later version) are skipped and logged."""
    rows = list(sections or [])
    if is_legacy(rows):
        expanded = legacy.expand_rows([{
            'section_type': _attr(s, 'section_type'), 'title': _attr(s, 'title') or '',
            'content': _attr(s, 'content') or '',
            'classification_level': _attr(s, 'classification_level'),
            'classification_suffix': _attr(s, 'classification_suffix'),
            'page_break_before': bool(_attr(s, 'page_break_before', False)),
            'id': _attr(s, 'id'), '_src': s,
        } for s in rows])
        out = []
        for d in expanded:
            block = get(d['block_type'])
            out.append(BlockSpec(
                kind=d['block_type'], options=block.resolve(d.get('options')), title=d.get('title') or '',
                content=d.get('content') or '', classification_level=d.get('classification_level'),
                classification_suffix=d.get('classification_suffix'),
                page_break_before=bool(d.get('page_break_before')), section_id=d.get('id'), src=d.get('_src')))
        return out
    out = []
    for s in rows:
        kind = str(_attr(s, 'block_type') or 'text')
        block = get(kind)
        if block is None:
            logger.warning('report layout: unknown block type %r skipped', kind)
            continue
        out.append(BlockSpec(
            kind=kind, options=block.resolve(_attr(s, 'options')), title=_attr(s, 'title') or '',
            content=_attr(s, 'content') or '', content_ref_id=_attr(s, 'content_ref_id'),
            classification_level=_attr(s, 'classification_level'),
            classification_suffix=_attr(s, 'classification_suffix'),
            page_break_before=bool(_attr(s, 'page_break_before', False)), section_id=_attr(s, 'id'), src=s))
    return out


def needs(block_specs) -> set:
    """Every kind of record some block uses."""
    out: set = set()
    for sp in block_specs:
        b = get(sp.kind)
        if b:
            out.update(b.needs_of(sp.options))
    return out


def finding_block_options(block_specs) -> list[dict]:
    return [sp.options for sp in block_specs if sp.kind in FINDING_BLOCKS]


def content_ref_ids(sections) -> set:
    """Library items the layout's text blocks print."""
    return {str(r) for r in (_attr(s, 'content_ref_id') for s in (sections or [])) if r}
