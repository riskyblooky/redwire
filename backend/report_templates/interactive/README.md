# Interactive HTML report viewer

The HTML report is one self-contained file: this viewer plus the report data.
`utils/reports/html_template.py` assembles the viewer from these sources at
generation time:

| File | What |
|---|---|
| `report.html` | Markup, with `__LOGO_DATA_URI__`, `__FONT_FACES__`, `__REPORT_CSS__`, `__REPORT_JS__` placeholders |
| `report.css` | Styles (screen, phone, print) |
| `report.js` | The viewer. Renders everything from `window.__REPORT__`; every author string goes through `esc()` |
| `fonts/*.woff2` | Archivo and IBM Plex, inlined as data: URIs |
| `logo.png` | Favicon and the default header logo (a theme logo replaces it) |

The generator injects the payload at `/*__REPORT_DATA__*/` and pins the final
script by SHA-256 in the file's CSP, so the viewer must stay a single inline
`<script>` with no inline event-handler attributes.

Fonts: Archivo (Omnibus-Type) and IBM Plex (IBM), both under the SIL Open
Font License 1.1.
