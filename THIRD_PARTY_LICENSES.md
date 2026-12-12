# Third-Party Licenses

RedWire itself is licensed under the Apache License 2.0 (see `LICENSE` and
`NOTICE`). It also bundles third-party components that are licensed
separately. This file is the consolidated record of what came from where.

---

## Embedded web fonts (interactive HTML report)

- **Components:** Archivo, IBM Plex Sans, IBM Plex Mono
- **License:** SIL Open Font License 1.1 (OFL-1.1)
- **Copyright:** © the respective font authors (Omnibus-Type; IBM)
- **Source:** Google Fonts
- **Location in this repo:** base64-embedded (WOFF2) in
  `backend/report_templates/interactive/report.template.html`

These faces are embedded so the generated interactive HTML report renders with
its intended typography **fully offline** (no CDN). The OFL permits embedding
and redistribution of the fonts, including inside documents/software, provided
the fonts are not sold on their own.
