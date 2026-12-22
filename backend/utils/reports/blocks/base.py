"""What every block kind shares: the common options and the format names.

A block kind is one module in this package declaring (docs/report-engine-weasyprint.md 9.2):

- ``kind``, ``label``, ``description``: identity and what the picker shows;
- ``needs``: which records it uses (``findings``, ``testcases``, ``cleanup``,
  ``chain``, ``assets``, ``team``, ``reports``). ``content.py`` and the
  report route load and include only what some block in the layout needs;
- ``Options``: a Pydantic model (``extra='forbid'``) whose JSON Schema the
  API serves (``GET /report-blocks``) so the editor can build its form;
- ``formats``: the outputs that print it. Elsewhere it is left out with a
  pre-flight note (``utils/report_preflight.py::block_notes``);
- ``template``: the paged engine's template (``paged/templates/blocks/``);
- ``build(view, block)``: the paged view model for that template. It runs in
  the render process on plain data (``paged/view.py::BlockView``), so it
  must not touch the database or the object store;
- optionally ``prepare(doc, spec)``: plain data worked out in the web worker
  from the content model (``paged/job.py``) for ``build`` to use.

The title, the page break before and the marking are columns of the section
row, not options (``report_sections.title``, ``page_break_before``,
``classification_level`` / ``classification_suffix``).
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# Output formats, as pre-flight and the registry name them.
PDF = 'pdf'                  # the paged engine (WeasyPrint): prints every kind
PDF_CLASSIC = 'pdf_classic'  # ReportLab, until it is deleted
DOCX = 'docx'
HTML = 'html'
MARKDOWN = 'markdown'
FORMAT_LABELS = {PDF: 'PDF', PDF_CLASSIC: 'Classic PDF', DOCX: 'Word', HTML: 'HTML', MARKDOWN: 'Markdown'}
# Formats that lay out a layout's blocks (xlsx and the JSON exports are data,
# not documents: they take only the disclosure rule from the layout).
DOCUMENT_FORMATS = (PDF, PDF_CLASSIC, DOCX, HTML, MARKDOWN)
# What the formats built before blocks print: the four old section kinds,
# plus the parts they always printed in their own fixed place.
OLD_FORMATS = (PDF_CLASSIC, DOCX, HTML, MARKDOWN)


class CommonOptions(BaseModel):
    """Options every block has. Unknown keys are an error (a typo must not
    be silently ignored)."""
    model_config = ConfigDict(extra='forbid')

    show_title: bool = Field(True, description='Print the block title as a heading (and list it in the contents).')
    numbered: bool = Field(False, description='Number the heading (1, 2, 3 ... in document order).')
    landscape: bool = Field(False, description='Print this block on landscape pages (new PDF only).')
    hide_when_empty: bool = Field(False, description='Leave the block out entirely when it has nothing to show, '
                                                     'instead of printing its heading and a "none recorded" line.')
