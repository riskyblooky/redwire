"""Theme values → CSS, through a whitelist and nothing else.

No value from a theme, a marking profile or a report is ever pasted into
CSS text except here: each token name must be on the list (or match one of
the indexed name patterns for marks and legend chips) and each value must
match that token's pattern (a hex colour, a number with a unit, a font
stack made only of bundled families). Anything else is dropped and logged.
Header, footer and banner *text* never goes through CSS at all: it reaches
the page as HTML text or attributes, read by ``string-set`` / ``attr()``.

Plain data only: the render process imports this.
"""
from __future__ import annotations

import logging
import re
from typing import Mapping

logger = logging.getLogger(__name__)

_HEX = re.compile(r'#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})')
_LENGTH = re.compile(r'(?:\d{1,2}(?:\.\d{1,2})?)(?:pt|mm)')
_NUMBER = re.compile(r'\d(?:\.\d{1,2})?')
_FAMILY = re.compile(r"'(RW [A-Za-z ]{1,40})'")


def _is_stack(value: str) -> bool:
    from utils.reports.font_catalog import FAMILIES
    parts = [p.strip() for p in value.split(',')]
    if not parts or len(parts) > 6:
        return False
    for p in parts:
        m = _FAMILY.fullmatch(p)
        if not m or m.group(1) not in FAMILIES:
            return False
    return True


_COLOUR_TOKENS = (
    'brand', 'on-brand', 'brand-text', 'ink', 'body', 'mute', 'rule', 'wash',
    'cover-bg', 'cover-fg', 'cover-mute', 'cover-accent',
    'critical', 'high', 'medium', 'low', 'info', 'on-severity',
    'table-head-fg', 'secondary', 'grid',
    'banner-bg', 'banner-fg',
)
# Colours that may also be "transparent" (no fill).
_COLOUR_OR_NONE = ('table-head-bg', 'zebra')
# name → validator
TOKENS: dict = {f'rw-{n}': _HEX.fullmatch for n in _COLOUR_TOKENS}
TOKENS.update({f'rw-{n}': (lambda v: v == 'transparent' or _HEX.fullmatch(v)) for n in _COLOUR_OR_NONE})
TOKENS.update({
    'rw-font-body': _is_stack, 'rw-font-head': _is_stack, 'rw-font-mono': _is_stack,
    'rw-size': _LENGTH.fullmatch, 'rw-leading': _NUMBER.fullmatch, 'rw-space': _NUMBER.fullmatch,
})
# Indexed names: one colour per mark level / legend chip in the document.
_INDEXED = re.compile(r'rw-(?:mark-\d{1,3}|legend-\d{1,3}-(?:bg|fg))')


def valid(name: str, value) -> bool:
    if not isinstance(value, str) or len(value) > 300:
        return False
    check = TOKENS.get(name)
    if check is None and _INDEXED.fullmatch(name):
        check = _HEX.fullmatch
    return bool(check and check(value))


def token_css(tokens: Mapping[str, str]) -> str:
    """``:root{--rw-x:value;…}`` for the tokens that pass; the rest are
    dropped. Names may be given with or without the leading ``--``."""
    out = []
    for raw_name, value in tokens.items():
        name = str(raw_name).lstrip('-')
        if valid(name, value):
            out.append(f'--{name}:{value}')
        else:
            logger.warning('paged report: theme token %r dropped (not on the list or bad value)', name[:40])
    return ':root{' + ';'.join(out) + '}'


def indexed_rules(n_marks: int, n_legend: int) -> str:
    """Class rules that read the indexed colour tokens (``.rw-mc-3`` is the
    third mark colour). Only numbers and fixed names are written."""
    rules = [f'.rw-mc-{i}{{color:var(--rw-mark-{i})}}' for i in range(n_marks)]
    rules += [f'.rw-lg-{i}{{background:var(--rw-legend-{i}-bg);color:var(--rw-legend-{i}-fg)}}'
              for i in range(n_legend)]
    return '\n'.join(rules)
