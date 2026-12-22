"""The risk overview: overall rating, the severity donut and key figures, a
severity key and exposure by asset, over the findings the report includes.
It prints when the layout has this block, the report has findings and the
theme's ``show_risk_overview`` is not off (9.1's overlap rule)."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import HTML, PDF, PDF_CLASSIC, CommonOptions

kind = 'risk_overview'
label = 'Risk overview'
description = 'Overall rating, severity chart and key figures, and exposure by asset.'
needs = ('findings',)
formats = (PDF, PDF_CLASSIC, HTML)
template = 'overview'


class Options(CommonOptions):
    show_exposure: bool = Field(True, description='Include the exposure-by-asset chart.')


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _svg
    ctx = v.ctx
    findings = ctx['findings']
    if not findings or not v.show_overview:
        return None
    opts = b.get('options') or {}
    figs = _svgmod.key_figures(ctx)
    rating = figs[0]
    sev_rows = [{'severity': r['severity'].lower(), 'label': r['label'], 'count': r['count']}
                for r in ctx['counts']['severity_rows']]
    exposure = None
    if opts.get('show_exposure', True):
        exposure = _svg(_svgmod.asset_exposure_svg(_svgmod.asset_exposure(ctx), tokens=v.tokens, width=v.width_pt))
    return v.frame(
        b, template,
        rating=rating['value'], rating_sev=rating['severity'].lower(), rating_note=rating['note'],
        tiles=[{'value': f['value'], 'label': f['label'], 'key': f['key']} for f in figs[1:]],
        donut=_svg(_svgmod.severity_donut_svg(ctx['counts']['severity_rows'], len(findings),
                                              tokens=v.tokens, size=104.0)),
        legend=sev_rows, exposure=exposure, above=v.agg_above, below=v.agg_below)
