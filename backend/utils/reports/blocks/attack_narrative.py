"""The attack narrative. Phase 3 has one mode, ``graph``: the whole
engagement's attack graph (findings, the test cases the report includes, and
the operators' chain links), on its own page when it is small enough to read
on paper. The ``timeline`` mode (chain links over time, detection results) is
M10. It prints when the layout has this block, the report has findings and
the theme's ``show_attack_graph`` is not off (9.1's overlap rule).

Needs ``chain`` and ``findings``. Test cases appear in it only when the
layout also has a test cases block: a graph must not bring test case titles
into a report that otherwise leaves them out."""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from utils.reports.blocks.base import HTML, PDF, PDF_CLASSIC, CommonOptions

kind = 'attack_narrative'
label = 'Attack narrative'
description = 'How the attack unfolded: the attack graph of findings, test cases and chain links.'
needs = ('chain', 'findings')
formats = (PDF, PDF_CLASSIC, HTML)
template = 'attack_graph'


class Options(CommonOptions):
    mode: Literal['graph'] = Field('graph', description='How the attack path is shown. A timeline comes in a later release.')


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _svg
    if not v.ctx['findings'] or not v.show_graph:
        return None
    graph = _svgmod.attack_graph_svg(v.ctx, chain=v.chain_t, tokens=v.tokens, width=v.width_pt)
    if not graph:
        return None
    return v.frame(b, template, svg=_svg(graph))
