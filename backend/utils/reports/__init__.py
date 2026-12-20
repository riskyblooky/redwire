"""Report generation, one module per output format.

- ``content.py``          what a report says (``build_report_document``): order,
                          ids, fields, statuses and portion marks, shared by
                          every format
- ``common.py``           theme lookups, severity colours, attack-chain helpers
- ``pdf/``                PDF (ReportLab), split by report part — see its __init__
- ``paged/``              PDF from HTML and CSS (WeasyPrint), the engine replacing
                          ``pdf/`` in stages (docs/report-engine-weasyprint.md)
- ``richtext.py``         author markdown → sanitised HTML (every HTML output)
- ``isolated.py``         the bounded child process heavy renders run in
- ``render_slot.py``      one heavy render at a time across the workers
- ``markdown_report.py``  Markdown
- ``html_report.py``      interactive single-file HTML
                          (template: ``backend/report_templates/interactive``)
- ``word/``               Word (.docx) from a customer docxtpl template

JSON/ZIP exports are not rendered documents; they are built in
``routers/reports.py`` (``_do_generate_report``).

The generators are imported on first use (module ``__getattr__``), so a
process that only needs a leaf module (the paged and Word render processes
import ``richtext`` / ``isolated``) doesn't load ReportLab or the models.
"""

_LAZY = {
    "PDFReportGenerator": "utils.reports.pdf",
    "PagedReportGenerator": "utils.reports.paged",
    "MarkdownReportGenerator": "utils.reports.markdown_report",
    "HTMLReportGenerator": "utils.reports.html_report",
}

__all__ = ["PDFReportGenerator", "PagedReportGenerator", "MarkdownReportGenerator", "HTMLReportGenerator"]


def __getattr__(name):
    if name in _LAZY:
        import importlib
        value = getattr(importlib.import_module(_LAZY[name]), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

