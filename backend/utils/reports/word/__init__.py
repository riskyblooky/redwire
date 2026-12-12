"""Word (.docx) reports from customer templates (docxtpl / Jinja).

- ``variables.py``     every template variable, in one list (reference,
                       sample context, tests)
- ``context.py``       ``ReportDocument`` → plain template context
- ``markdown_docx.py`` author markdown → Word paragraphs, tables, pictures
- ``render.py``        the Jinja sandbox and the bounded render process
- ``validate.py``      upload checks (package, macros, zip bomb) and the
                       sample render
- ``generator.py``     ``DocxReportGenerator`` (used by routers/reports.py)

The starter template is ``backend/report_templates/docx/starter.docx``, built
by ``scripts/build_docx_starter_template.py``.
"""
