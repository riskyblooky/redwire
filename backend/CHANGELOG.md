# Changelog

All notable user-facing changes to RedWire. This file is the source for the
in-app **What's New** modal and the `/changelog` page — each `## [version] — date`
section becomes one release entry.

**Writing entries.** The bullets under Added / Changed / Fixed / Security /
Upgrade notes are shown to users: describe what they see and can do, in plain
words. Permission names (`finding_view`) are fine, since the admin UI shows
them. Developer detail (endpoint paths, request fields, migration ids, column
names, env vars, MCP tool names) goes in a `### Technical` sub-section, last
in the release; the changelog parser (`backend/routers/changelog.py`) leaves
it out of What's New and the `/changelog` page, so it lives only here.

## [Unreleased]

### Security
- **An issued report can't be changed.** Once a report is issued, its file can no longer be replaced, stripped of metadata or deleted from the Evidence routes, by anyone. Before, a member with ordinary evidence permissions could swap the file of a Final, approved report while it kept its status and approvals.
- **Delegated token managers stay within their own access.** A user who manages API tokens without being an admin can only create a token for an account whose access, on every engagement as well as globally, they hold themselves. Your own tokens, email and password can no longer be changed through the admin pages, which skipped the password and 2FA check the profile asks for; an admin changing someone's email now signs that account out everywhere, tokens included.
- **Password and 2FA checks are rate limited.** Changing your password or email, and creating an API token, are limited per address and per account; repeated attempts on one account are refused for a few minutes and show in the Security Center.
- **Asset imports refuse oversized spreadsheets up front.** An `.xlsx` file that expands far beyond its size, or holds more rows than the import allows, is refused before it is read in full.
- **Summaries show only what you may open.** The Remediation page lists assets and cleanup items only for users who can view them; ATT&CK coverage lists test cases only with `testcase_view` (and AI suggestions for test cases need it too); the dashboard's recent activity and top findings follow the same rules as each engagement's activity feed.
- **Peer reviews are a write.** Read-only accounts, the read-only admin and users who only read every engagement can no longer submit finding reviews that count toward approval. Read-only accounts also can't create template drafts.
- **Clients stay private in search and Word templates.** Global search shows a client only to users with access to that client. A client's Word templates are listed, opened, downloaded and used in reports only by users who can see the client (template managers still see them, as "a client you can't see").
- **Finding history keeps earlier engagements private in activity.** Activity entries about links and reviews name an earlier finding only by its report number, and the earlier engagement as "an earlier engagement".
- **Plugin passwords can't be redirected.** Changing the ServiceNow plugin's instance URL or username now requires re-entering its password.
- **Uploaded HTML reports preview without scripts.** The in-app preview runs scripts only in RedWire's own HTML reports, which can't reach the network; other HTML files show as static pages.
- A test case or finding can only list ports of its own assets.

### Technical
- `utils/stepup_throttle.py`: `count_stepup_attempt` (Redis `rw:stepup:<user id>`, `STEPUP_MAX_ATTEMPTS` default 10 per `STEPUP_WINDOW_S` default 900; 429 past it, one `stepup_throttled` security event; not enforced while Redis is down). Called by `PUT /users/me/password`, `PUT /users/me` (email change) and `POST /api-tokens`, which also gain `@limiter.limit` (5, 20 and 5 per minute).
- `POST /admin/api-tokens` refuses the caller's own id (400) and, for a non-admin, a target whose `engagement_permissions` on any assigned engagement exceed the caller's (403). `PUT /admin/users/{id}` refuses an email change on yourself and calls `end_all_sessions` on any email change; `POST /admin/users/{id}/reset-password` refuses yourself.
- `_assert_evidence_mutable` refuses (409) any evidence backing an `EngagementReport` with `issued_at`.
- `_parse_xlsx_rows(content, max_rows)` runs in `asyncio.to_thread`, refuses a workbook whose declared uncompressed size exceeds `ASSET_IMPORT_MAX_XLSX_UNCOMPRESSED` (default 100 MB, 413) and stops at `max_rows + 1`.
- `auth.rbac.activity_scope_filter` (cross-engagement form of the feed's visibility rule) on `/analytics/dashboard-stats` `recent_activity`; `top_findings` scoped with `scope_filter(finding_view)`. `/findings/remediation-summary` gates assets on `asset_view` and cleanup artifacts on `cleanup_view`; `/engagements/{id}/attack/coverage` and `suggest` with `source=testcase` on `testcase_view`.
- Finding reviews (`POST /findings/{id}/reviews`) need an engagement assignment with `finding_view` and a role that isn't READ_ONLY / READ_ONLY_ADMIN. `POST /finding-templates` refuses read-only roles.
- `/search` clients use `get_accessible_client_ids` / `sees_every_client`. `/report-docx-templates` list, get and download, and DOCX generation with `docx_template_id`, hide another client's template from users who can't see it unless they hold `manage_report_layout_templates`.
- Plugin manifest settings: a `type: secret` setting may declare `bound_to: [KEY, ...]`; changing a bound key without re-entering the secret is refused (400). ServiceNow `PASSWORD` binds `INSTANCE_URL` and `USERNAME`.
- Frontend `lib/report-html-trust.ts` `hasLockedDownCsp`: the report preview iframe gets `allow-scripts` only when the file's CSP `<meta>` precedes its first script and allows no network, forms or base; otherwise `sandbox=""`.
- `utils/asset_ports.own_port_ids` keeps finding and test case port ids to the asset's own ports on write; test case reads resolve only ports of the listed asset.

## [2.10.0] — 2026-12-23

### Added
- **Finding history across a client's engagements.** A finding can now be linked to the same finding in one of the client's earlier engagements, as **Still open**, **Re-found** (fixed and back again), **Partially fixed** or **Related**. A new **Seen before** panel on the finding page lists its links and suggests likely matches from the client's earlier engagements (made from the same template, a similar title, or on the same assets), each linked with one click; **Find another** searches them by title or number (F04). While you write a new finding, a hint lists earlier findings of the client that look like it. Only an engagement that started before this one, for the same client, can be linked, and an earlier finding in an engagement you can't open is shown only as such, never by name.
- **Review previous findings.** On an engagement's **Findings** tab, **Review previous findings** walks through what the client's earlier engagements left open, grouped by engagement, newest first. For each, record **Still open**, **Re-found** or **Partially fixed** (linked to a finding here, or copied into a new one: title, write-up, severity and marking, not evidence or assets), **Fixed** or **Not tested**. **Fixed** can also mark the earlier finding fixed in its own engagement; this is off by default and needs permission to edit that finding there. A badge on the button counts what is left to review; **Undo** takes a decision back.
- **Reports say what was reported before.** Under each linked finding, PDF, Word and HTML reports print a line such as *Previously reported as F04 in Q2 External Test (June 2026): still open.* (never the earlier finding's title), marked like the finding; the finding details block's *Show history* option turns it off. A new **Previous findings** block (PDF, Word and HTML) gives counts (still open, re-found, partially fixed, fixed, not retested) and a table of the earlier findings with their outcome and the finding that holds them now, for the latest earlier engagement or all of them. Rows print only for findings the report includes, each with the earlier finding's marking; a layout with no findings block prints the counts only. New variables `{{ history.previous_engagement }}`, `{{ history.previous_date }}`, `{{ history.still_open }}`, `{{ history.refound }}`, `{{ history.partially_fixed }}`, `{{ history.fixed }}`, `{{ history.not_retested }}`, `{{ history.repeat }}` and `{{ history.reviewed }}`, a **Repeat findings** figure for key facts, and a *Show repeat findings* option on the risk overview.
- **Repeat findings on the client page.** The client's **Recurring** tab shows what its engagements recorded: repeat findings, re-found, partially fixed, verified fixed and not retested, a row per engagement, and each finding's history across engagements (with how it was linked each time). Engagements you can't open are left out and counted.
- **Admin › Policies › Finding history** chooses what counts as the same client: **the whole client family** (a parent client and its sub-clients, the default) or **the same client only**.
- Engagement export and import carry the links and review decisions. On a server that has the earlier findings, they link to them again; elsewhere they keep what the report prints (reference, engagement, date, title, severity and marking), so the imported reports read the same.

### Changed
- **An asset's Seen Before card matches the host, not the exact text.** `10.0.0.5`, `10.0.0.5:443` and `https://10.0.0.5/login` now count as the same host, and a short name matches its full name (`web01` and `web01.corp.local`); full names in different domains still don't match. Finding suggestions use the same matching for shared assets.

### Upgrade notes
- Nothing to do: finding history starts empty, and the setting defaults to the whole client family. Your own Word templates print the *Previously reported* lines only once you add the starter's `f.previously` loop (or download the starter again); the Previous findings block prints through the starter's `BLOCK` branch like the other blocks.

### Technical
- Migration `a3477e50212c` (`2026-12-23_a3477e50212c_finding_history.py`): enums `findinglinkrelation` (`STILL_OPEN`, `REFOUND`, `PARTIALLY_FIXED`, `RELATED`) and `findingverificationoutcome` (`FIXED`, `NOT_TESTED`); tables `finding_links` (newer `finding_id` CASCADE, `previous_finding_id` SET NULL, unique pair) and `finding_verifications` (`engagement_id` CASCADE, `previous_finding_id` SET NULL, unique pair, `marked_fixed`). Both hold a snapshot of the earlier finding (`prev_engagement_id/name/date`, `prev_report_number`, `prev_title`, `prev_severity`, `prev_classification_level/suffix`) taken when recorded; reports read only the snapshot, so a deleted or edited earlier finding doesn't change them.
- New router `routers/finding_history.py` (`/finding-history`): `GET /findings/{finding_id}/links`, `/suggestions`, `/search`; `GET /engagements/{engagement_id}/suggestions` (create hint, `finding_create`); `POST /links`, `PUT`/`DELETE /links/{link_id}` (`finding_edit` on the newer engagement, `finding_view` on the earlier one: 404 otherwise); `GET`/`POST /engagements/{engagement_id}/review` (`limit`, max 200); `DELETE /verifications/{verification_id}`. `mark_previous_fixed` needs `finding_edit` (own) or `finding_edit_any` on the earlier engagement and sets the status configured as *fixed*. A Fixed/Not tested verification and a non-Related link for the same earlier finding exclude each other (409). Rules in `utils/finding_history.py` (`check_pair`, `client_family`, `viewable_engagement_ids` with the Clients rule for other clients of the family). Suggestions: same template 100, title similarity (token Dice ≥ 0.5) 60, shared asset identifiers 10 each (max 3), over the 50 most recent earlier engagements and at most 2000 candidates; no `pg_trgm`.
- `GET`/`PUT /admin/settings/finding-history` (`manage_site_settings`; AuthSetting key `FINDING_HISTORY_SCOPE`, `tree` / `exact`).
- Reports: `block_inputs` `extras['history']` (`links` by newer finding id, `verifications`); block kind `previous_findings` (options `engagement` `latest`/`all`, `show_summary`, `show_table`); `finding_details.show_history`; `key_facts` figure `repeat`; `risk_overview.show_repeat`; Word context `findings[].previously` and `history.*`; HTML payload `findings[].prev` and `repeat`. Starter Word template rebuilt.
- `GET /clients/{client_id}/analytics` gains `repeat` (`counts`, `per_engagement`, `chains`, `chains_total`). Engagement export gains `finding_links` and `finding_verifications`.

## [2.9.0] — 2026-12-23

### Added
- **Report Builder: search, filter and sort the findings, test cases and cleanup artifacts a report includes.** The picker under a findings, test cases or cleanup block has a search box, a **Filter** menu (included or left out, severity, status, category, and a test case's result), and a sort (title, severity, status). Shift-click picks a range, and **Include shown** / **Leave out shown** act on what the search and filters show.
- **Report Builder: Expand all is back.** **Expand all** beside *Add block* opens every block's editor stacked in print order, full screen, one card per block with its type, title, badges, marking, duplicate, remove and drag handle; each card folds with its arrow, and **Collapse blocks** folds them all. The cover, contents, risk overview and attack narrative, which have only options to set, open folded. Each card shows the block's title and content; its settings (start on a new page, classification marking, and the block's options) open from the **cog** beside *Duplicate*. Review threads sit in one slim line until opened. A list of the blocks down the left side jumps to a block's card (opening it), reorders by drag, and adds a block at any place with its **+** lines. Edit any block there, text blocks live with others included, and save from its header; **Close** or Esc goes back to the list. It works in the template editor too.
- **Add a block exactly where you want it.** Hover between two blocks, or above the first or below the last, and a line with a **+** appears: click it to pick a block and it goes in at that place, not at the end. It works in the block list and in the expanded view, and the **+** can be reached with Tab.
- **Attack graph: choose what happens to unlinked findings.** The attack narrative block's *Everything* view has a new *Unlinked findings* option for findings linked only to their assets (no test case led to them and they aren't in the attack chain), such as a scanner import. **Group by asset**, the default, draws more than three of them on one asset as one *N findings* box, as the HTML report already did; **Show each one** keeps the old drawing; **Leave out** draws only what is linked. With either of those, a graph still too tall for the page also drops boxes nothing links to, such as a test case that found nothing; a graph that fits is drawn as before. Engagements with many such findings now get an attack graph in the PDF where before they got none.
- **Every report block now prints in Word and the HTML report.** Key facts, the risk overview (Word), the attack narrative (its path figure and timeline), fixes that break the attack paths, detection results, ATT&CK coverage, retest results, scope and assets, severity definitions, team and document control used to print only in the PDF. Word and the HTML report now print them with the same content as the PDF: the same figures and tables, only the findings and test cases the report holds, and each part's classification marking. In Word, tables are real Word tables and figures (the attack path, the fixes' attack graph, the risk overview's charts) are pictures with alt text. In the HTML report each block is a page of its own in the contents, and the attack narrative's timeline is a page beside the interactive graph. *Landscape* and *Numbered* still apply to the PDF only. Markdown prints these blocks as before (not at all), and the pre-flight check says so. The "PDF only" badges and pre-flight notes for these blocks are gone.
- **Issue reports as a draft or as final, with an optional required review.** The Issue dialog now asks whether this version is a **Draft** (for review or comment) or the **Final** document, and issued reports show **Issued draft** or **Issued final**. Members who can issue the engagement's reports can **Approve** the latest issued draft or **Request changes** from its card; whoever generated or issued it can't, and the issuer is told of each review. Under **Admin › Policies**, **Report review** can require a final to follow a draft with a minimum number of approvals and nobody asking for changes; reviewers are then notified when a draft is issued, and the Issue dialog and the pre-flight check say why a final can't be issued yet. A final records the draft it followed and who approved it. Issuing a **Final** needs the new **report_finalize** permission: team leads, admins and the *Engagement Lead* engagement role have it, and an admin can grant it to other engagement roles (or take it away) under **Roles**. Reviewing a draft needs permission to open the engagement's reports as well as to issue them.
- **Document control shows status and reviews.** The block prints this document's status (Draft or Final), a status column in the version history, and a **Reviews** table of who reviewed each version, their verdict and when; a final generated after a reviewed draft lists its approvers. *Status* and *Reviews* options turn them off. The PDF cover of a draft says *Status: Draft*, and the new `{{ report.status }}` variable prints Draft or Final.
- **Clear a marking the engagement no longer uses.** A block marked under a marking profile the engagement no longer has (or with a level its profile doesn't define) now shows the mark greyed, "U · not in use", with the reason on hover, and its editor has **Clear marking**. In the template editor marks are checked against the default marking profile.

### Changed
- **The PDF attack narrative now draws the attack path.** Instead of every finding, test case and asset in boxes too small to read, the attack narrative's graph shows the path the attack took: where it started, each step with the time it ran and whether it was detected, the findings it led to with the asset they are on, and the objective, marked *Start* and *Objective*. The finding whose fix breaks the path (the same one *Fixes that break the attack paths* picks) is marked *FIX*. A caption under each figure tells the story from the data, for example "From “Password spray against the VPN portal” to “Domain admin through backup operators” in 4 hours. 2 of 3 steps were not detected. Fixing F01 breaks this path.", and one line says how many other findings are not on a path, pointing to the findings summary. Text is always printed at a readable size: titles wrap inside their boxes, a path of more than three steps gets a landscape page of its own, and a longer one continues on a second row. Separate attack paths are separate, numbered figures (up to six; a path too big for a page is split by objective). With no attack chain, each test case and the findings it led to is a path; with nothing to draw, the block is left out as before (its preview says why). The old drawing of everything is still there: set the block's new *Graph* option to *Everything*. A finding the report leaves out never appears; the path joins over it. Test cases show as steps when the report includes test cases (a test cases block, the timeline or detection results); without them the path runs through its findings. *Fixes that break the attack paths* draws its chain with the same readable boxes. The HTML report keeps its interactive graph.
- **The block preview can be minimised.** The button at the top right of the preview hides it to a slim *Show preview* rail and the block's editor takes the width; the choice is remembered. The *Preview* button above the block list is gone.
- **A bigger, sharper preview you can zoom.** In the expanded view the preview takes half the screen, and the bar between the blocks and the preview resizes them (drag it, or focus it and use the arrow keys; double-click resets; the width is remembered), pages are drawn sharper, and the preview has zoom controls (50% to 200%; click the percentage to fit the width again), remembered for next time. Zoomed in, drag the page (or use the arrow keys) to move around it.
- **Previews are reused while nothing changes.** Going back to a block you already previewed shows its pages straight away instead of rendering them again, for up to half an hour. When the engagement's findings, test cases or other data change, the preview says so and offers **Render again**; saving the layout renders afresh as before.
- **A variable with no value prints as nothing.** A variable that is unknown or has no value (a client with no contact name, say) used to be printed as typed, braces and all, in the client's report. Every format (PDF, Word, HTML and Markdown) now prints nothing in its place. The block preview still shows it as typed so you can spot it, and the pre-flight check still lists it.
- **The risk overview starts a new page only when you ask.** The risk overview block always started a new page, whatever its *Start on a new page* setting. It now follows the setting. Risk overview blocks in your layouts and templates are set to start a new page, so they print as before; the executive brief's is not.
- **The executive brief is a two-page letter.** It is now a *Letter*: a letterhead with the date, reference and recipient on the first page instead of a cover, so the brief fits on two pages. Templates › Report Layouts updates RedWire's own executive brief unless you changed its kind; layouts already made from it are not changed.
- **Clearer counts in the starting layouts.** The summary text of the starting layouts read "1 were detected" when a count was one. It now reads, for example, "Findings by severity: 1 critical, 2 high … (7 in total)" and "Attacks that succeeded: 1; detected: 1". RedWire updates the text in its own templates only where you haven't changed it; layouts already made from them keep their text.
- **The HTML report's timeline-only attack narrative.** A layout whose attack narrative is set to *Timeline* now prints the timeline in the HTML report and no longer shows the interactive attack graph; choose *Both* to have both.

### Fixed
- **The Insert variable menu stays on screen.** Opened from a text block low on the screen (often in the expanded view), the menu ran past the bottom of the window and its last variables couldn't be reached. It now fits the space there is, opening above the button when that's where the room is. The variables menu in the template editors had the same problem and is fixed too.
- **A missing attack graph now says why.** When the *Everything* attack graph has too many boxes in one column for a printed page (more than 12), it was left out without a word: the block's preview was a blank page. The preview now says the graph was left out, how many boxes the column has and which *Unlinked findings* setting may make it fit, and generating the report shows the same warning. Nothing is printed for the client.
- **A block's marking tooltip names the level.** It read "Title marked U"; it now reads "Block marked U (Unclassified)", with the level's name from the marking profile.
- **Remediation: clicking an engagement in the list opens its remediation.** Clicking the engagement's name in the Remediation page's engagement list took you to the engagement instead of showing its findings to remediate, as choosing it from the dropdown does. The name now selects it like the rest of the row; the small arrow beside the name opens the engagement.
- **The first finding follows its heading.** In the PDF, the *Findings in detail* heading was left alone at the bottom of a page, with the first finding starting on the next. The first finding now starts on the same page as the heading; each later finding still starts on a new page.
- **Each starting layout has its own cover title.** Every starting layout printed the cover title "Red Team Assessment Report", whatever the report was. Each now has its own: *External Penetration Test Report*, *Internal Penetration Test Report*, *Web Application Security Assessment*, *Red Team Assessment Report*, *Executive brief*, *Retest Letter* and *Attestation Letter*. RedWire's own templates get their title unless you already set one. Layouts already made from a template are not changed: set the title in the layout's settings.
- **A retest letter with nothing to compare no longer prints instructions.** When the engagement has no issued report to compare with, the retest results block printed the note meant for you ("Issue a report of this engagement first") in the client's letter. The block is now left out, or, with its heading shown, says only "There is no earlier report to compare with." The pre-flight check still warns you.
- **Test case figures appear only with test cases.** Key facts and the risk overview printed test case figures ("0 test cases") in reports with no test cases block. They now show them only when the layout has a test cases block.

### Removed
- **The Classic PDF engine.** Every PDF is now built with the look the report theme sets. The *PDF Engine* choice in the report generator and the *Default PDF engine* card under **Admin › Policies** are gone, and the generator no longer lists *Classic PDF* among the formats a block may be left out of. Regenerating a report saved with Classic builds it the same way as every other PDF, with a warning that Classic is gone. Saved reports and their settings are kept.

### Upgrade notes
- **Reports you already issued are recorded as final**, except a file that was generated as a draft (watermarked) and issued anyway, which is recorded as a draft. Report review is off until an admin turns it on. **Issuing a final version now needs the new report_finalize permission.** Upgrading grants it to the *Engagement Lead* role (team leads and admins have it through their role); members with other roles, such as *Operator*, can still issue drafts but no longer finals until an admin grants it to their role.
- **PDFs made with Classic will look different.** If your team used the Classic engine for some reports, check those reports' look and theme the first time you regenerate them.
- **Your own Word templates need one addition to print the new blocks.** The starter template prints them. A template made from an older starter leaves them out, and generating a Word report with such a template warns you which blocks were skipped. Add the starter's `BLOCK` branch to your template (see *Word report templates* in Help), or download the starter again.

### Technical
- Report review: migration `7bf60d6c18b7` adds `engagement_reports.issue_status` (`DRAFT` / `FINAL`, string, null until issued; backfilled `FINAL` for issued rows, `DRAFT` where `settings.draft` was true in pdf/html/docx), `approved_from_id` (self FK, `SET NULL`) and `approvals` (JSON snapshot `[{reviewer_id, name, at}]`), and the `report_reviews` table (one row per report and reviewer, `APPROVED` / `CHANGES_REQUESTED`). `POST /engagements/{id}/reports/{report_id}/issue` takes `status` (unset: what the file is; `issue_draft` maps to `DRAFT`); a mismatch with the file's draft flag is a 409, and so is `FINAL` while the review gate isn't met. New `GET /engagements/{id}/reports/review-state`, `POST /engagements/{id}/reports/{report_id}/reviews`, `DELETE …/reviews/mine` (`report_generate` + `evidence_view`); issuing `FINAL` needs the new engagement permission `report_finalize` (seed revision 4 grants it to *Engagement Lead*; admin / team lead bypass), and the review state gains `can_finalize`, `GET`/`PUT /admin/settings/report-review` (`manage_site_settings`; AuthSetting keys `REPORT_REVIEW_REQUIRED`, `REPORT_REVIEW_MIN_APPROVALS`). Report responses gain `issue_status`, `approved_from_id`, `approvals`, `reviews`, `review_open`. Preflight takes `draft` and adds a `final_blocked` warning. Notification events `report_review_requested`, `report_reviewed`. Engagement export carries `report_reviews` (imported for mapped reviewers only) and the new columns. `ReportDocument.status` (set by `use_report_identity(draft=)`), Word/variable `report.status`, document control options `show_status` / `show_reviews`.
- Removed `backend/utils/reports/pdf/` (the ReportLab engine), `utils/reports/paged/engine.py` (`resolve_engine`), the `reportlab` dependency (and `chardet`, which only it needed), `GET`/`PUT /admin/settings/report-engine` (now 404), the `X-Report-Engine` response header, the `PDF_ENGINE_FORCE` env var, the `pdf_classic` block format and `pdf_engine_default` / `pdf_engine_forced` in the preflight response. `pdf_engine` is still accepted on `POST /reports/generate`, `/reports/preflight` and `/reports/jobs` and ignored; `"reportlab"` adds an `X-Report-Warning`. Accepting it will be removed in a later release. Saved report settings no longer record `pdf_engine` / `pdf_engine_requested`; old saved settings that hold them still load. A leftover `report.pdf_engine` row in `auth_settings` is no longer read and is harmless.
- Migration `7d005fd01bc3` (`2026-12-22_7d005fd01bc3_risk_overview_page_break.py`): sets `page_break_before = true` on every `risk_overview` row in `report_sections` and `report_layout_template_sections`, except in the template with slug `executive-brief`; the downgrade is a no-op. The overview template no longer forces `rw-break`.
- Starting layouts (`utils/reports/starting_layouts.py`): `SeedLayout.ledger_settings` applies a settings key once through the seed ledger (`<slug>@settings.<key>`) when the template's value is unset; `TEXT_UPGRADES` replaces seeded text (name `counts-wording`) only on blocks with no `content_ref_id` whose text equals the old seed. Engagement layouts are never repaired.
- Variables: `template_variables.resolve_text(blank_unresolved=)`, `utils/reports/variables.resolve(blank=)` and `ReportDocument.show_unresolved` (set by the block preview). Only name-shaped tokens are blanked; anything else between braces is printed as typed. New Word context value `counts.shows_testcases`.
- New `utils/reports/portable.py`: each block's PDF view model (`build()`, run via `paged.job.build_job(gen, None, prepare_only=...)` and `paged.view.BlockView`) turned into format-neutral parts (`p`, `h`, `md`, `tiles`, `kv`, `table`, `heatmap`, `figure`), rendered by `partsHTML` in `report_templates/interactive/report.js` and by `utils/reports/word/blocks_docx.py`. `ReportDocument.layout_entries()` gives the layout in order for both. Word figures are `svg.py` SVGs rasterised to PNG in the render child (WeasyPrint → PDF → pypdfium2); no new dependency.
- Word context: `sections[]` gains `kind == 'BLOCK'`, `block` (kind) and `body` (`{{p s.body }}`; the `$block` marker, a `BlockBody` the sandbox exposes no attribute of). `DocxReportGenerator(chain_edges=, chain_vault_items=)`. `validate.template_prints_block_bodies()`; `POST /reports/generate` adds an `X-Report-Warning` when the layout has body blocks and the template has no `.body`. Starter template rebuilt (`scripts/build_docx_starter_template.py`).
- HTML payload: block pages carry `parts` (markdown cells and `md` parts sanitised server-side, figures as `data:image/svg+xml;base64` URIs, everything else text escaped by `esc()`) and `lv` (the block's highest level, for the viewer's ceiling filter). `theme.graph` is on only when some attack narrative block is in graph or both mode.
- Block registry: `formats` of key_facts, risk_overview, attack_narrative, fix_priorities, detection_results, attack_coverage, retest_results, scope_assets, severity_definitions, team and document_control are `pdf, docx, html`; `attack_narrative.formats_for` / `partial_what` removed.

## [2.8.0] — 2026-12-22

### Added
- **Report layouts are made of blocks.** Each part of a layout is now a block with its own settings: cover, contents, text, key facts, risk overview, findings summary, finding details, attack narrative, test cases, cleanup, scope and assets, severity definitions, team and document control. The finding blocks can be filtered by severity and status, so one report can show Critical and High findings in full and list the rest in a table.
- **A new layout editor, built around blocks.** The Report Builder on the Reporting tab and the layout template editor (Templates › Report Layouts) now show the layout as a list of blocks. **Add block** opens a picker grouped into front matter, text, findings and engagement records, with what each block prints; drag a block to move it, and duplicate or remove it from its row. Each row shows the block's type and title, a one-line summary of the options you changed, its classification marking, whether it starts a new page, and which formats leave it out ("PDF only", "No Word, Markdown").
- **Options for each block.** Selecting a block shows its options: which severities and statuses a finding block lists, which fields it prints and in what order (including your custom finding fields shown in reports), different headings for fields, the summary table's columns and grouping, how compact low-severity findings are, where evidence goes, the key facts figures, your own wording for severity definitions, and more. Each changed option has its own reset, and **Reset to defaults** clears them all. If the server refuses a block's options when you save, the block is marked in the list and the reason is shown on it. Title, marking and *Start on a new page* work as before.
- **Preview a block with real data.** With `report_generate`, **Preview** beside the block editor shows the selected block as the new PDF engine prints it, with this engagement's findings, test cases and cleanup items and the theme and marking chosen in the generator, about a second after you stop editing (unsaved changes included). Long blocks show their first few pages and first few findings. If another preview is being built, it waits its turn. The Preview button hides or shows it, and the choice is remembered.
- **The generator names blocks the chosen format leaves out.** Picking Word, HTML, Markdown or the Classic PDF lists, under the format, the blocks of the layout that format doesn't print; click one to open it in the builder.
- **Layout templates for engagement types.** The template editor has **Starting layout for**: pick the engagement types a template suits, and *Import Template* on those engagements lists it first. Templates that come with RedWire carry a **System** badge and can be edited but not deleted. **Save as Template** in the Report Builder now copies the saved layout as it is, blocks, options, markings and page breaks included (unsaved changes are saved first), and needs `manage_report_layout_templates`; **Duplicate** on a template keeps all of it too.
- **Only what a layout's blocks show goes into the report.** A finding is in a report only if a findings summary or finding details block lets it in; one filtered out of every block is not in any count, chart, the attack graph or a test case's list of linked findings, in any format (PDF, Classic PDF, Word, HTML, Markdown and the spreadsheet). Test cases need a test cases block and cleanup artifacts a cleanup block, as before.
- **Templates keep everything.** Saving a layout as a template and making a layout from a template now keep each block's settings, its classification marking and its page break (templates used to drop the marking and page breaks). A template can say which engagement types it is the starting layout for.
- **The pre-flight check names blocks a format leaves out.** Some blocks print only in the PDF for now (key facts, scope and assets, severity definitions, team, document control); generating another format lists the blocks it skips, instead of leaving them out silently.
- **Variables in report text.** Text blocks, library items, the cover title and subtitle, and the page header and footer can use variables such as `{{ engagement.name }}`, `{{ client.name }}`, `{{ report.ref }}`, `{{ counts.critical }}` or `{{ counts.testcases.total }}`; every format fills them in when the report is generated. **Insert variable** above a text block lists them by group, with an example of each. Counts are of what the report holds, so a finding the layout leaves out isn't counted. A variable that is unknown or has no value is printed as typed, and the pre-flight check lists it; click it to open the block.
- **Mention findings and figures.** **Mention finding** above a text block links to one of the engagement's findings, showing the number it has in this layout. The report always prints the finding's current number (its permanent number once a report holding it was issued), and in the new PDF engine it is a link to the finding's page; the HTML report opens the finding; Word, Markdown and the Classic PDF print the number. **Mention figure** links to an evidence image the report prints: the new PDF prints "Figure N" linked to it, other formats its caption and finding. A mention of a finding or figure the report leaves out prints "[finding not in this report]" and the pre-flight check warns about it. Mentions also work in a finding's own text fields. They are for engagement layouts; the template editor explains that instead.
- **A report content library.** Templates › Report Content holds reusable report text: methodology, severity definitions, limitations, a confidentiality notice and your own. Anyone can browse and search it; `manage_report_layout_templates` can add, edit and delete items. **Insert from library** above a text block links the block to an item, and the report prints the item's current text (variables filled in), so a change in the library shows in every report that uses it. A linked block shows the item's text with **Edit in library** and **Detach and edit here**, which copies the text into the block so you can change it there. Deleting an item copies its text into every layout and template block that used it. RedWire's own items carry a **System** badge: they can be edited but not deleted. An exported engagement carries the text of the library items it uses.
- **Seven starting layouts.** Templates › Report Layouts now comes with layouts for an external penetration test, an internal penetration test, a web application test, a red team, a retest letter, an executive brief and an attestation letter, with guidance text to replace. Each is offered to engagements of its type. Upgrades add blocks RedWire ships to these layouts but never remove or rewrite yours.
- **A starting layout for new engagements.** An engagement with no report layout now shows the template for its engagement type, preselected, with **Create layout**. A template can name a theme, which the generator then picks.
- **Letters.** A layout can be a *Letter* instead of a *Report* (the **Kind** field beside its name). In the new PDF a letter has a letterhead on its first page (logo, date, reference, to and about) instead of a cover, and no contents.
- **Layouts without finding blocks still count findings.** In a layout with no findings summary or finding details block, such as the attestation letter, key facts, the risk overview and count variables count the findings picked for the report: numbers only, never a title, asset or evidence. The pre-flight check says how many will be counted, and issuing such a report gives no finding a permanent number.
- **Attack timeline.** The attack narrative block has a **Style**: the attack graph (as before), a timeline, or both. The timeline lists the test cases that were run in the order they ran, grouped by day, with each one's result, whether it was detected, its ATT&CK techniques and the findings it led to. Test cases with a result but no recorded time come last, under *Time not recorded*; *Test cases not run yet* adds those too. The timeline is printed by the new PDF engine; the Classic PDF and HTML report print the graph only, and the pre-flight check says so.
- **Detection results block.** Lists the test cases by their detection result (your own results, in your order), with a headline ("4 of 9 assessed test cases were detected, 2 partially and 3 not at all"), a figure per result and a table of test case, techniques, when it ran and the result. Options pick which results are listed, whether to group by result or list in the order they ran, and whether to print notes.
- **ATT&CK coverage block.** The techniques the report's findings and test cases carry, grouped by tactic, with how many findings and test cases each has and whether it was detected, missed or partly detected. **Style** prints it as a table or as a heat map (one column per tactic). Technique names come from the ATT&CK list built into RedWire; nothing is fetched from the internet.
- **Retest results block.** Compares the findings with an earlier issued report of the engagement: the latest one that isn't itself a retest, or one you pick by its id. Each finding that report printed gets its number, its status then and now and an outcome: *Fixed*, *Partially fixed* (fixed on some of its assets), *Still open*, *Risk accepted* or *No longer reported* (withdrawn or deleted); findings created since are listed as *New since the baseline*. Figures for each outcome head the table. A finding this report leaves out shows its number and statuses but never its title; a layout without finding blocks prints the figures only. With no issued report to compare with, the block says so and the pre-flight check warns.
- **Document control shows each issued file's hash.** The issue history prints the first 16 characters of the SHA-256 of each issued file, so a reader can check their copy is the one issued (*File hash (SHA-256)* turns it off).
- **Test case evidence in reports.** Screenshots and files attached to a test case now print with it, as finding evidence does: only evidence marked *Include in report*, with its own classification marking or the test case's. In the new PDF the test cases block's **Evidence** option puts them under each test case (default), in an appendix after the block, or leaves them out; screenshots are numbered figures, and **Mention figure** can link to them. The Classic PDF, Word, HTML and Markdown reports print them too.
- **Fixes that break the attack paths.** A new block works out the smallest set of findings whose fix cuts every recorded attack path in the engagement's attack chain, from where the attacker came in to where each path ends. It prints a headline ("Fixing these 2 findings breaks every attack path used (5 attack paths from 1 starting point to 3 objectives)"), each fix with its severity and the paths it breaks, and the attack graph with those findings highlighted. When two sets are as small, the one with more severe findings, then fewer affected assets, is chosen. A finding the report leaves out is never named: the block says the smallest set also holds findings the report does not cover instead. With no attack chain it prints "No attack paths recorded" (or nothing, with *Hide when empty*). New PDF only; the internal penetration test and red team starting layouts gain it after the attack narrative.
- **How to confirm the fix.** Findings and finding templates have a new field, under the remediation, for the check that shows an issue is gone ("rerun the request; expect a 403"). Applying a template copies it, and the finding details block prints it after the recommendations as "How to confirm the fix" in every format, including the spreadsheet; layouts that list their fields get it added after the recommendations. It is in the Word template variables, finding history, comments and review, and the AI tools.
- **A layout's own cover title.** Beside a layout's **Kind**, **Cover title** and **Cover subtitle** print on the cover instead of the theme's (variables such as `{{ client.name }}` are filled in); empty uses the theme's. The executive brief starting layout reads "Executive brief".

- **Reports build in the background.** **Generate** on the Reporting tab now queues the report and shows where it is: its place in the queue, then what it is building. You can keep working anywhere in the app; a notice with **Download** appears when it is ready (or why it failed), and a one-file report opens in the preview as before if you are still on the tab. **Cancel** stops a queued report at once, or a running one before its next file. Finished files can be downloaded from the tab for an hour, then they are deleted (**Clear** deletes them sooner). Reports are built one at a time across the server, so a large one never slows the others down. The JSON exports are still made straight away.
- **One click, several files.** Turn on **Several files** in the generator to build the full report (from the open layout, in the chosen format), an executive brief, the findings spreadsheet and an attestation letter together, with the same theme, marking, selection, reference, version, draft setting and PDF password. Each file is named as usual, with the layout's name added when two would have the same name; **Also a zip of all files** adds one download with everything. If the engagement has no executive brief or attestation letter layout, **Create from the starting layout** makes one. **Save each file to the engagement** (with `evidence_create`) saves every file with its own finding numbers and SHA-256, and can pin the full report as the current one. A file that fails is listed with the reason; the others are still built.
- **Accessible PDFs.** PDFs from the new engine are tagged PDFs: screen readers follow their headings, paragraphs, lists, tables and links, read the document's language and title, and announce a text alternative for every image: the evidence description (else "Screenshot" and the file name), a pasted image's alt text, the logo, and a summary of each chart's numbers. Sample reports are checked by an automated accessibility validator on every change. A password-protected PDF can still be read by assistive technology once opened.

### Changed
- **The Report Builder has one view.** Select a block to edit it; the *Expand all* view that showed every section's editor at once is gone. Picking findings, test cases or cleanup items for a report is now under the finding, test case and cleanup blocks, and still applies to the whole report.
- **Existing layouts were converted to blocks and print the same.** The parts every report always had (cover, contents, risk overview and attack graph) are now blocks of their own at the top of each layout, and each Findings section became a findings summary followed by finding details. Reports come out as before; the theme's switches for the cover, risk overview and attack graph still apply.
- **The red team and retest letter starting layouts use the new blocks.** The red team layout gains detection results and ATT&CK coverage, and its attack narrative prints the graph and the timeline; the retest letter gains retest results. Installs that already have these layouts get the blocks added once, after the block they follow; an attack narrative whose style you changed is left as it is, and a block you removed is not added back.
- **Report headings and contents in the new PDF.** Headings you write in report text now continue the report's own outline (a "###" under a chapter becomes its sub-heading, with no level skipped), so the bookmarks and a screen reader's heading list read in order. In the contents, the page number and the title are the link; the finding reference and mark before them are not. The ATT&CK heat map prints each cell's detection result as text as well as its colour.

### Fixed
- **Typing a variable no longer makes a link.** In any text editor, typing `{{ engagement.name }}` or `{{ report.date }}` used to turn the name into a web link (it looks like an address); it now stays as typed. Real addresses are still linked.
- **A block preview shows the report's numbers.** Previewing a text block prints the finding numbers, counts and mentions the whole report would, not those of the block alone.
- **Choosing the order of fields in finding details works again.** The finding details block's *Fields* option had lost its drag-to-order list and showed plain checkboxes.

### Technical
- Migration `e8a4c2d9f1b7` (`2026-12-21_e8a4c2d9f1b7_report_blocks.py`): new table `report_content_items` (the content library, AuditMixin); `report_sections` and `report_layout_template_sections` gain `block_type` (String(40), not null, server default `text`), `options` (JSON) and `content_ref_id` (FK → `report_content_items`, ON DELETE SET NULL); template sections also gain `classification_level`, `classification_suffix` and `page_break_before`; `section_type` becomes nullable (still written for the four old kinds); `settings` (JSON) on layouts and templates; templates gain `slug` (unique), `is_system` and `engagement_types`. Data step per docs/report-engine-weasyprint.md 9.1 with the mapping frozen in the migration; the downgrade folds summary + details back into one findings section and drops blocks of the new kinds.
- Block registry: `backend/utils/reports/blocks/` (one module per kind: `kind`, `label`, `description`, `needs`, `Options` with `extra='forbid'`, `formats`, `template`, `build`, optional `prepare`). The paged engine renders `doc.blocks` in order (`paged/view.py::BlockView`, `templates/document.html.j2`); the other formats keep reading the four old kinds from `doc.sections`. Text blocks: `content_ref_id` prints the library item's current text.
- API: `GET /report-blocks` (kinds, options JSON Schema, defaults, formats). Layout and template sections take `block_type`, `options`, `content_ref_id` (validated on write: 422 naming the block and the unknown option); a section sent with only `section_type` gets its block type derived, and an old-style list that names none of the layout's sections is expanded as the migration expands stored layouts. Layouts and templates take `settings` (`kind`, `number_headings`, `default_theme_id`); templates `engagement_types`, and return `slug` / `is_system` (read-only; a system template can't be deleted: 409). New `POST /report-layout-templates/from-layout/{layout_id}` (save as template, server side). New `POST /reports/preview-block` (`report_generate`; `section_id` or an unsaved `block`; PNG page images; shares the one-per-worker preview lock with the theme preview, `utils/reports/preview_lock.py`). `POST /reports/preflight` takes an optional `report_format` and returns `block_unsupported` warnings. The JSON layout export's sections add `block_type`, `options`, `content_ref_id`, `page_break_before` (`type` is null for the new kinds). Engagement export carries a copy of linked library items; import keeps the link when the item exists, else prints the copy, expands archives from before blocks and drops unknown kinds and invalid options.
- Word context: `report.parts` (the layout's structural blocks) and `findings[].custom_fields[].key`.
- Frontend (M7): `components/reports/` (`block-list-editor.tsx` shared by the Reporting tab and `app/templates/report-layouts/[id]/edit`, `block-options-form.tsx` generated from `options_schema` via `lib/report-blocks.ts::fieldsFromSchema`, `block-picker.tsx`, `block-preview-panel.tsx`, `report-layout-builder.tsx` + `use-report-layout-editor.ts`, split out of `reporting-tab.tsx`); `lib/hooks/use-report-blocks.ts` (registry, 1 h staleTime; preview query retried on 503 after `Retry-After`). Stored options are only the keys that differ from the defaults. Preflight is called with `report_format`. `copyReportLayout` copies block fields, `settings` and `engagement_types`. Vitest transforms `.tsx` with the automatic JSX runtime so components can be rendered with `react-dom/server` in tests.
- M8 (docs/report-engine-weasyprint.md 7.3, 9.4, 9.5). Variables: `utils/reports/variables.py` (the report-scoped whitelist, values taken from `word/context.serialize_report`, so they equal the Word context's; resolved with `utils/template_variables.resolve_text(names=...)`, whose name pattern now allows up to four dotted parts; values markdown-escaped, one pass). `ReportDocument.resolve_variables()` runs in `build_report_document` and again from `use_report_identity` (ref and version); `doc.resolve_plain()` for zones and the cover. `build_report_document(text_resolver=)` is gone; it takes `client=` (block_inputs loads the client). Word context `counts` gains the flat aliases `critical` … `info`, `open`, `remediated` (documented in `word/variables.py`). New `GET /report-variables`.
- Mentions: stored as markdown links `[F03](rw:finding/<uuid>)` / `[…](rw:figure/<evidence uuid>)`; `utils/reports/xrefs.py` matches only those two forms with a UUID, normalises the label to the current/frozen ref in the content model (finding, test case and cleanup fields too), and `richtext.render(xref=)` rewrites the anchors before sanitising: no callback → label text; paged engine → `<a class="rw-xref" href="#F03">` (figures via a per-render placeholder filled after the template has numbered them); HTML viewer → `#findings/F03`. The sanitiser keeps an in-document `href` only on `<a class="rw-xref">` matching `#F\d+`, `#fig-\d+` or `#findings/F\d+`; every other `rw:` or `#` link is stripped as before. Word, Markdown and Classic print text (`xrefs.to_text`). Pre-flight adds `unknown_variable` and `rw:`-mention `excluded_reference` warnings with `section_id`. New `GET /reports/mention-targets?engagement_id&layout_id` (finding_view; figures need evidence_view). Engagement import remaps `rw:` ids to the new finding and evidence ids.
- Content library API: `GET/POST/PUT/DELETE /report-content` (`?q=` search; writes need `manage_report_layout_templates`; activity-logged; system items 409 on delete; delete copies the text into linked `report_sections` and `report_layout_template_sections` in the same transaction, 204, counts in the activity log; path parameter `content_item_id`; writes are in the admin audit). Migration `f3b9d6a1c8e2` adds `report_content_items.slug` (unique, nullable); `seed_defaults.add_report_content_items` seeds the four system items by slug, idempotently (the severity table is built from `blocks/severity_definitions`). Frontend: `lib/hooks/use-report-content.ts`, `use-report-variables.ts`, `useMentionTargets` in `use-reports.ts`, `lib/report-mentions.ts` (the TipTap Link extension's `isAllowedUri` admits exactly the two mention forms), `components/reports/text-block-tools.tsx`, `components/templates/report-content-tab.tsx`; `BlockListEditor.renderText` gets an `onEditorReady` argument and a `mentions` prop. `tiptap-editor.tsx`: StarterKit's own Link is turned off (v3 bundles one, so there were two link extensions and the default one's autolink and URL check applied); the configured Link gets `isAllowedUri` (mentions) and `shouldAutoLink` (not variable names). The block preview passes the whole layout as `build_report_document(context_sections=)` (disclosure, numbering, counts, mention targets; `ReportDocument.record_kinds` for the counts).

- M9 (docs/report-engine-weasyprint.md 9.7). Counting rule: `blocks/filters.count_only(options)`; `build_report_document` keeps `doc.counted` (`CountedFinding`: severity, status, group, label, marking level) and an empty `doc.findings` when the layout has no finding block; `doc.tally` / `doc.count_only`; the marking banner covers counted findings' levels when the layout prints a count (key facts, risk overview, or a `counts.` variable in a block); a layout that prints none keeps the engagement default (gate R7). Word context `counts.count_only`, `counts.findings` = counted. Key facts, risk overview (paged, Classic, HTML viewer `data.tally`) print counts without assets or exposure. Preflight adds `counted` / `counted_by_status`; `report_issue` assigns no numbers in count-only layouts. Spreadsheet still refuses a layout with no Findings section (400).
- Starting layouts: `utils/reports/starting_layouts.py` (seven `SeedLayout`s by slug; phase-4 kinds `detection_results`, `attack_coverage`, `retest_results` listed in `DEFERRED` and seeded once registered), `seed_defaults.seed_starting_layouts`, ledger kind `starting_layout_blocks` (`SeedLedger.has`). Repair: seed blocks are recorded per `<slug>/<key>`; one not yet recorded is added once after the preceding seed block unless an equivalent block exists; nothing is deleted, reordered or edited; settings gain missing keys only; `engagement_types` filled only when null (seed names plus installed engagement type names that match).
- Letters: layout `settings.kind = "letter"`; the paged job's `layout.kind`; `paged/view.py` skips cover and contents; `templates/letterhead.html.j2`, `@page :first` without top zones, `body.rw-letter` styles.
- Frontend: `lib/starting-layouts.ts` (type matching, case-insensitive; an admin template before a system one), no-layout empty state and `LayoutKindField` (`components/reports/layout-kind-field.tsx`) in the builder, `useReportLayoutEditor` tracks `settings` and takes `onImported` (Reporting tab applies `settings.default_theme_id`); template editor Kind and Theme; Letter badge in the templates list; preflight card shows counted findings; the finding picker sits under key facts and risk overview in count-only layouts.

- M10 (docs/report-engine-weasyprint.md 9.2, 11). New block kinds `detection_results`, `attack_coverage`, `retest_results` (`utils/reports/blocks/`, shared helpers in `blocks/records.py`; templates `paged/templates/blocks/*.html.j2`; styles at the end of `paged/css/blocks.css`); all are new-PDF only (`formats = ("pdf",)`, others get `block_unsupported`). `attack_narrative` gains `mode` (`graph` | `timeline` | `both`, default `graph`), `show_techniques`, `show_detection`, `show_findings`, `show_not_executed`; its template is renamed `attack_graph.html.j2` → `attack_narrative.html.j2`. A block module may define `needs_for(options)` (the narrative needs test cases only for a timeline) and `formats_for(options)` + `partial_what(options)` (formats that print all of it); `report_preflight.block_notes` then says a format prints the block "in part". `TestcaseItem` gains `detection_key`, `executed_at`; `CountedFinding` gains `id` (never printed); `ReportDocument` gains `finding_statuses`, `detection_results`. Test cases are in the document whenever some block needs them (`record_kinds`).
- Data: `block_inputs` loads `extras.techniques` (`finding_attack_techniques`, `testcase_attack_techniques`), `extras.chain` (chain links) and `extras.retest` (issued `engagement_reports` with `finding_numbers`, oldest first; for each finding they numbered: status, `status_changed_at`, `report_number`, assets with `remediated`/`remediated_at`, and the status before each recorded change from `version_history` rows whose `changed_fields` hold `status`). Status at the baseline: the `before` of the first change after `issued_at`, else the current status if unchanged since, else unknown. Outcome: deleted or excluded status → `removed`; report group `remediated` → `fixed`; `accepted` → `accepted`; any asset remediated → `partial`; else `open`; `new` = in the document and not in the baseline's numbers. No migration. Document control history adds `file_sha256`. The report banner covers the marking of every finding the baseline numbered (out-of-document rows print a number and statuses only).
- ATT&CK catalogue: `backend/utils/attack_enterprise.json` (v16, 14 tactics, 597 techniques) generated from `frontend/src/lib/attack-data.ts` by `scripts/gen_attack_catalogue.py` (no network); `utils/attack_catalogue.py` (`tactics`, `technique_name`, `technique_tactics`, `normalise`).
- Pre-flight: new warning kind `no_baseline` (`report_preflight.retest_notes`) per retest block with nothing to compare with.
- Starting layouts: `DEFERRED` is empty; repair adds `red-team/detection_results`, `red-team/attack_coverage` and `retest-letter/retest_results` once. New `OPTION_UPGRADES` (recorded in the ledger as `<slug>/<key>@<name>`): the red team narrative's options move from `{"mode": "graph"}` to `{"mode": "both"}` only while they are exactly the old value; `SeedResult.upgraded_options`.
- Frontend: block picker group *Attack and detection*; labels for the new option keys and values (`lib/report-blocks.ts`); `no_baseline` in `PreflightWarning`. An array option is ordered when its description says "in order" or "in the order" (the finding details `fields` wording had stopped matching).

- Test case evidence: `test_cases` option `evidence` (`inline` | `appendix` | `none`, default `inline`; inline falls back to the appendix when details are off). `block_inputs` loads `extras.testcase_evidence` (`Testcase.evidence` is `lazy="raise"`) only when a test cases block wants it (`content.testcase_evidence_wanted`); `TestcaseItem.evidence` (`EvidenceItem`, own mark else the test case's; counted in the banner); `xrefs.Targets.of(..., testcase_evidence=)` resolves `rw:figure/` to them. Paged: `macros/evidence.html.j2` (shared with finding details), staged as `ev-N` with finding images; Word context `testcases[].evidence` (same shape as findings'), Classic `_render_evidence`, HTML viewer `testcases[].ev`, Markdown `#### Evidence`. Marking gate (`tests/marking_inventory.py`, `test_paged_marking.py` inventory scenario) covers test case evidence.
- `fix_priorities` block (`utils/reports/blocks/fix_priorities.py`, `utils/reports/attack_paths.py`; options `show_paths`, `paths_each`, `show_graph`; needs `chain`, `findings`; PDF only). Graph: chain links (test case / finding / credential nodes) plus attacker-entry edges (`attacker_node_edges`). Sources: attacker-entry targets, else (per weakly connected part with no entry) nodes with no incoming link; targets: nodes with no outgoing link. Exact minimum vertex cut over finding nodes by max-flow (Edmonds–Karp) on a node-split product graph (tracks whether a path has passed a fixable finding, so a path with no finding on it is reported as unbreakable instead of making the cut infinite); capacity `M + 2^rank` makes the smallest set win and break ties by severity (desc), assets (asc), in-document first, ref, id. Findings with an excluded status pass through. Path listing is capped (`MAX_PATHS` 200, `MAX_WORK` 50 000 steps; headline says "more than"). `block_inputs` loads `extras.attack_paths` (edges, entries, per-finding severity, asset count, excluded). Seed repair adds `internal-pentest/fix_priorities` and `red-team/fix_priorities` (`hide_when_empty`) after the attack narrative. `svg.graph_svg` nodes take `hl`.
- Migration `a6c3e9f2d4b8` (`2026-12-22_a6c3e9f2d4b8_finding_fix_verification.py`): nullable `fix_verification` (Text) on `findings` and `finding_templates`; stored `finding_details` options whose `fields` list `mitigations` get `fix_verification` after it (downgrade removes it from `fields` and `field_labels`). Field added to the finding / template schemas (`LONG_TEXT`; omitted from `GET /findings` rows), template export (omitted when empty), revisions, template variables, versioning, collab fields, discussions anchors, peer review, AI drafts and tool schemas, preflight text fields, Word variables (`findings[].fix_verification`), the spreadsheet (column after *Remediation*). `finding_details` default fields: `description, impact, mitigations, fix_verification, steps_to_reproduce, technical_details, references`.
- Layout `settings.cover_title` / `cover_subtitle` (`LayoutSettings`, ≤ 500 characters, variables resolved) override the theme's in every format; seed repair adds `cover_title: "Executive brief"` to the executive brief only when the key is absent. Frontend `LayoutCoverFields` (`components/reports/layout-kind-field.tsx`) in the builder and the template editor.
- M11 render jobs (docs/report-engine-weasyprint.md 3.6): `POST /reports/jobs` (the generate body plus `bundle` [≤ 6 items: `layout_id`, `report_format`, `docx_template_id`, `pdf_engine`, `label`; omitted fields take the top-level ones], `zip`, `save_to_engagement`, `pin`; formats pdf/docx/html/markdown/xlsx, the JSON exports 422) → 202 with the job; `GET /reports/jobs` (yours), `GET /reports/jobs/{id}` (state `queued|running|done|failed|cancelled`, `queue_position`, `progress`, `error`, `items[]`, `files[]` with `download_url`), `GET /reports/jobs/{id}/files/{file_id}` (streamed from storage; `report_generate` re-checked), `DELETE /reports/jobs/{id}` (cancel, or delete a finished job and its files; 204). Creator-only (others, administrators included, get 404); `report_generate` (+ `evidence_create` to save) on create and again when it runs; 3 unfinished jobs per user (429), 20 queued (503); 503 when Redis is down (the Reporting tab then generates synchronously). `POST /reports/generate` is unchanged.
- Job state lives in Redis only (no migration): `report:job:<id>` (JSON; 6 h TTL while unfinished, `REPORT_JOB_RESULT_TTL_S` = 3600 once finished), the queue `report:jobs:queue` (sorted set; the head runs, rank = position), a lease `report:job:<id>:lease` renewed every lease/4 by the owning worker from the moment it is queued (`REPORT_JOB_LEASE_S` = 60; a lapsed lease marks the job failed when the queue head, a GET or the sweep sees it), a cancel flag, per-user index `report:jobs:user:<uid>`. Files in object storage under `report-jobs/<id>/<n>`, each key entered in `report:jobs:files` (scored by delete time) before upload; `utils/reports/jobs.sweep_loop` (lifespan, cluster claim, every 5 min) deletes due files and fails dead jobs. The worker that accepts a job runs it (the PDF password never leaves its memory); shutdown marks its jobs failed. Each file is built through `_do_generate_report` holding the render slot (`render_slot.render_slot` is now re-entrant within the task that holds it), so jobs and synchronous renders take turns, one at a time across workers. Saving uses `routers/reports.store_generated_report` (split out of `/reports/save-to-engagement`). Live nudge `report_job_updated` on the creator's `user` channel. Env: `REPORT_JOB_RESULT_TTL_S`, `REPORT_JOB_LEASE_S`, `REPORT_JOB_MAX_PER_USER`, `REPORT_JOB_MAX_QUEUE`.
- Frontend: `lib/report-jobs.ts` (states, polling interval, bundle preset), `lib/hooks/use-report-jobs.ts` (job list polled every 2 s while one is unfinished), `components/reports/report-job-panel.tsx` (job panel, several-files picker), `components/reports/report-jobs-watcher.tsx` (app-wide toast, mounted in the dashboard layout).
- M12 tagged PDF (docs/report-engine-weasyprint.md 7.5): `paged/worker.py` writes with WeasyPrint's `pdf_variant="pdf/ua-1"` (structure tree, `/Lang`, `DisplayDocTitle`, XMP with `pdfuaid:part`; job key `tags` false turns tagging off, for measuring). Measured on dev `test123` (68 pages, median of 3): 4.53 s → 4.81 s (+6 %), child peak RSS 224 → 239 MB, file 891 → 1011 KB. `RenderLog` collects WeasyPrint's `.notdef` and missing-alt warnings in the render child into `result["missing_glyphs"]` / `["images_without_alt"]` (logged as a warning). `pdf_security.encrypt_pdf` passes `permissions_flag` explicitly (all permissions; bits 5 and 10 asserted). View: `relevel_headings`, `scope_header_cells`, `text_only_links` on author markdown (`_Rich(level=)`); figure alt text fallbacks (evidence: description → "Screenshot: <file>" when the theme shows file names → "Screenshot, figure N"; markdown: alt → "Image: <file>" via the new `markdown_image_map[...]["filename"]` / job `markdown_image_names` → "Image, figure N"); `LOGO_ALT`. Templates: every `<th>` has `scope`; detection result group heads are `h2`; contents entries are `<p class="rw-toc">` with a text-only `<a class="rw-toc-link">`; cover meta and letterhead use flex instead of layout tables; the cover photo is a CSS background (artifact). `svg.attack_graph` titles pluralise.
- CI: new job `pdf-ua` in `.github/workflows/backend-tests.yml` renders `tests/ua_fixtures.py` (`python -m tests.ua_fixtures <dir>`: golden unmarked / IC / TLP, every block kind with marks and without, a letter, a photo cover, a draft; exits 1 on a missing glyph or an image without alt text) and runs veraPDF `--flavour ua1` (`verapdf/cli:v1.30.3@sha256:d74b7026…`, pushed 2026-10-27); blocking. Before the fixes veraPDF failed every fixture on 7.1-8 (no XMP metadata), 7.18.5 (link annotations inside spans), 7.5-1 (row headers without scope), 7.3-1 (logo without alt) and 7.4.2-1 (h1 → h3). Tests: `tests/test_paged_accessibility.py`. The PDF/UA claim waits for the manual check in `backend/help/admin.md` ("Accessible PDF reports").

## [2.7.0] — 2026-12-21

### Upgrade notes
- **Rebuild the backend image.** The new PDF engine adds system libraries (Pango, HarfBuzz) and fonts (IBM Plex, Noto Sans CJK); the image grows by about 110 MB, so check the server has the disk space for the build. The deploy script rebuilds; a hand-run `docker compose up` needs `--build`.
- **The backend may use up to 2 GB of memory** (was 1.5 GB), for building large PDFs. Make sure the server has the headroom.
- **Reports switch to the new PDF engine and look** (see *Changed*). If a report comes out wrong, an administrator can switch back under **Admin › Policies › Default PDF engine**; nothing in the data changes.

### Added
- **A real pre-flight check before you generate.** The Pre-flight Check beside *Generate Report* now shows how many findings the report will include, by status, and what's left out (Withdrawn, not selected, or no Findings section in the layout). It warns about template placeholder text still in a text section, Critical and High findings with no evidence in the report, and findings with no description or remediation; click a warning to open the finding or the section. It used to be fixed text that said only Verified and Open findings were included, which wasn't true.
- **Warning when placeholder text is about to ship.** Generating a report whose layout still has template placeholder text (written as `[PLACEHOLDER: …]`, or the built-in layout's old *Replace this placeholder…* guidance) shows a warning naming the sections. The built-in *Standard Pentest Report* layout now marks its guidance as `[PLACEHOLDER: …]` in bold, so it stands out.
- **Markdown reports show each finding's status.**
- **Findings summary table in the PDF.** The Findings section of a PDF report now opens with a table of every finding: reference, title, severity (in the theme's colours), score, status and the page its details start on; click a row to jump to it. It carries portion marks like every other table.
- **The PDF's contents list every finding.** Each finding (F01, F02…) appears under the findings section in the table of contents and in the viewer's bookmarks, with its page number, and clicking it opens the finding.
- **Issue a report, and its finding numbers become permanent.** When a report goes to the client, press **Issue** on it in the Reporting tab (the current-report card, or *Issue…* in a previous report's menu). You can give it a label such as "Final v1.0", and it is pinned as the current report unless you untick that. Issued reports carry an **Issued** badge with who issued them and when; issuing can't be undone. The finding numbers an issued report printed stay the same in every later report: F03 in the client's copy is still F03 in the retest. A finding added later gets the next number after the highest ever given out (a new Critical may be F09 listed above F01, since findings are still listed most severe first), and a deleted finding's number is never reused. Numbered findings show a small **F03** badge on the finding page, its side panel and the engagement's Findings list. The Pre-flight Check says how many findings have permanent numbers and which numbers new ones will get. An uploaded report is only recorded as issued; numbers don't change. Needs `report_generate`.
- **PDF findings show their status.** Each finding's header row shows its status next to criticality and score, so Risk Accepted and Fix Pending Retest findings no longer look open.
- **Reference and version belong to each report.** The generator has **Reference** and **Version** fields, printed on the cover (and the PDF's page header), the HTML title block, Word's `report.ref` / `report.version` and the top of the Markdown file. They start from this engagement's last report (its version raised once that report was issued: 1.0 → 1.1), else the engagement's **Report reference** (new, on the engagement's edit page). The saved report records them, and the Issue dialog lets you correct what it went out as. A theme's reference and version are now only used by reports that set none, so two clients sharing a theme no longer share a reference.
- **Consistent file names.** Reports download and save as *Client_Reference_Version_Engagement*, for example `Acme_RT-2026-014_v1.0_Internal-Pentest.pdf`. A report with neither a reference nor a version keeps the old `Report_<engagement>` name.
- **The file's SHA-256 is recorded.** A saved or uploaded report shows its SHA-256 on the current-report card, in Previous reports and in the Issue dialog, with a button to copy it, and issuing writes it to the activity log so a copy can be checked later. Reports saved before this get it when they are issued.
- **Issuing a draft asks first.** A report generated as a draft (watermarked) shows a **Draft** badge, and the Issue dialog warns "Generate a final version first"; you can still issue it with *Issue it anyway*.
- **Findings spreadsheet (.xlsx).** A new format in the generator: one row per finding the report includes, with the same selection, order and F-numbers as the PDF (reference, title, severity, score and vector, client-facing status, affected assets, description, impact, remediation and references as plain text, date found, and the classification when marking is on, under a classification banner row). Header row frozen and filterable. Save it to the engagement like any report. Text that a spreadsheet would run as a formula is kept as text.
- **Fuller pre-flight check.** It also warns about images that won't load (an inline image whose upload is gone, an image linked from outside RedWire, a report evidence file missing from storage), text that mentions a finding the report leaves out (its permanent number, such as F07, or a link to it), and possible unredacted secrets (private keys, AWS access keys, JWTs, `password=…`) in included findings, text sections and evidence captions. Secrets are shown masked, never in full. Each warning names the field and opens the record.
- **Draft copies are marked.** The generator has a **Draft (watermark)** switch, on by default: a draft PDF carries a light diagonal DRAFT watermark behind the content of every page, and draft HTML and Word reports a DRAFT banner at the top (Word also puts DRAFT in the page header). Turn it off for the version you'll issue. It is drawn as a shape, so copying text out of the PDF doesn't pick up the word. The saved report records whether it was a draft.
- **Password-protect a PDF.** An optional **PDF Password** field (with show / hide) in the generator encrypts the PDF so it needs the password to open; printing and copying stay allowed once it's open. The password is never stored: the saved report only records that it is protected, so send the password to the client separately. The preview shows the protected file itself, so the viewer asks for the password. Up to 32 characters, letters, digits, punctuation and spaces.
- **Findings summary in the HTML report.** The Findings page opens with a summary table of every finding (reference, title, severity, score, status); select one to open it. It follows the layout (only with a Findings section), carries portion marks, and prints with the report.
- **Theme switches for the risk overview and the attack graph.** The theme editor has **Risk overview** and **Attack graph** switches (both on for existing themes). Off, the PDF leaves out the risk-overview charts page or the attack graph page and each finding's attack path; the HTML report leaves out the overview charts or the Attack Narrative page. Before, both were always on.

- **A rebuilt theme editor with real page previews.** A report theme is now five choices: logo, brand colour, font pair (Modern: IBM Plex; Classic: Liberation Sans; Formal: serif body), cover style (Dark, Light, Band, or Image with your picture) and density (Compact, Normal, Spacious). Colours for links, text on the brand colour and the rest are worked out from them so they stay readable. An **Advanced** section overrides a single design token when a brand guide insists; a choice with too little contrast is saved with a warning, not refused. The mock-up preview is replaced by real pages: the new PDF engine renders a short fictional sample report with your unsaved settings (and, if you pick one, a marking profile) about a second after you stop changing things. PDF reports print the new look; the Classic engine (below) keeps the old look, whose colour, font and cover fields are kept under **Legacy (old engine)**, collapsed. The built-in *RedWire Default* theme moves to the new look (IBM Plex, a dark cover, the brand red); a theme you made the default stays the default and keeps its customised colours as overrides.
### Changed
- **Reports use the new PDF engine and the new look.** PDF reports are now built by a new engine and print the new default look: IBM Plex type, a dark cover and your brand colour, with charts, contents, bookmarks, marking banners and the rest as before. Themes whose colours you customised keep them, and a theme an administrator made the default stays the default. For this release the previous engine is still there as **Classic (fallback)**: pick it under **PDF Engine** in the generator to build one report the old way, and *Regenerate with the same settings* remembers it. Administrators can make Classic the default again under **Admin › Policies › Default PDF engine**. Classic is removed in the next release.
- **Finding numbers stay put.** Findings are numbered most severe first, then by score (an 8.1 above a 7.7; unscored last), then oldest first, so F03 is the same finding every time you generate the report. Before, findings of the same severity could swap places between two generations, and the score was ignored.
- **Reports show "Open", not "Draft".** A finding the team is still working on (Draft, In Review, or any status with the *initial* or *outstanding* role) shows as **Open** in the HTML, Word, Markdown and JSON reports; other statuses keep their names (Confirmed, Fix Pending Retest, Risk Accepted…). Clients read "Draft" as an unfinished report. Word templates can still print the app's name with `internal_status_label`.
- **Test case results read from the client's side.** Reports say **Attack succeeded** (red) and **Attack blocked** (green) instead of *Pass* (green) and *Fail* (red), which clients read backwards; the summary reads "2 attacks succeeded · 1 blocked". The app itself still says Passed and Failed.
- **The Word starter template follows your layout's order.** Text sections, findings, test cases and cleanup print where the layout puts them, under the layout's section titles, so a Conclusion section now comes after the findings. Download the starter again to pick this up in a template of your own.

### Fixed
- **Numbered lists keep their numbers in the PDF.** Steps to reproduce printed as bullets; ordered lists now print 1., 2., 3. (or start at the number you typed), nested lists are indented under their parent item, and `[ ]` / `[x]` task items print check boxes.
- **Code blocks keep their indentation in the PDF.** Leading spaces were dropped, so Python and YAML printed wrong. Long lines now wrap onto the next line under the same indentation, and long blocks still continue across pages.
- **Polish, Ukrainian, Greek, Chinese, Japanese and Korean text print in the PDF.** Characters outside Western European printed as black boxes. Reports now embed fonts that cover them (the theme's Helvetica, Times and Courier map to look-alike fonts with the same letter widths, so layouts barely move). Chinese, Japanese and Korean use the PDF viewer's standard Asian fonts, which Acrobat, browsers and Preview provide.
- **No blank page after the risk overview** when the report also has an attack graph.
- **Headings and field labels no longer sit alone at the bottom of a page.** A label such as DESCRIPTION or AFFECTED ASSETS, a section title such as TEST CASES EXECUTED, or a finding's title bar now moves to the next page with the first lines of what follows it.
- **Title bars line up with the text** under them (they were narrower), and charts and graph labels use the report's font instead of Times. The attack graph legend shows its arrows instead of black boxes.
- **Strikethrough prints struck through** in the PDF instead of as `~~text~~`, and an image inside a sentence prints as an image instead of its raw link.
- **PDF title and author are filled in.** A viewer's title bar and document properties showed "(anonymous)"; they now show the engagement and report title (with the classification banner when the report is marked), the subject and "RedWire" with its version.
- **Long names fit the PDF cover.** A long cover title now wraps onto up to three lines and shrinks to fit, and a long engagement or client name wraps under it instead of running off the page; the subtitle and reference move down to make room, and text that still doesn't fit ends in "…". The running header and footer are cut to the space they have (with "…") instead of at a fixed 60 characters, so left, centre and right texts never print over each other.
- **The theme's table header colours and finding severity bar now apply.** They were in the theme editor but did nothing in the PDF. Every PDF table header (the findings summary, cleanup artifacts, and tables written in text) uses the theme's **Table Header** colours, and **Finding severity bar** draws a bar in the severity colour down the left of each finding's title; switch it off for none. The HTML report uses both too.

### Security
- **A layout without a Findings section no longer delivers findings.** The PDF printed the risk overview (finding counts and affected assets) and the attack graph (finding and test case names) even when the layout had only text sections, for example a cover letter. Every format now includes findings, test cases and cleanup items only when the layout has a section for them, and the PDF's overview and attack graph only with a Findings section. A test case's list of discovered findings no longer names findings left out of the report (Withdrawn, not selected, or no Findings section), in the PDF, Markdown and Word reports.

### Technical
- `utils/reports/content.py` is the one place for these rules: `build_report_document` drops every kind the layout has no section for (and links test cases only to included findings), `finding_sort_key` orders findings (also applied in `routers/reports.py` before every format, JSON export included, whose query is now ordered by `created_at, id`), `FindingItem.status_label` (from `FindingStatuses.report_label`: "Open" for an `initial` or `outstanding` status, else the configured label), `TESTCASE_STATUS_LABELS` / `testcase_summary_line`, and `has_placeholder`. Stored values are unchanged (`is_successful`, status keys).
- New `POST /reports/preflight` (`engagement_id`, `layout_id`, optional `finding_ids` / `exclude_severities`; needs `report_generate`): answers included / excluded counts by status and `warnings` (`placeholder` with `section_id`, `no_evidence` and `missing_fields` with `finding_id`). Generation sends placeholder warnings in `X-Report-Warning` (all rendered formats and the JSON layout export), joined with the Word template marking warning.
- JSON export findings gain `status_label`. Word context: `findings[].status_label` is the client label, new `findings[].internal_status_label`; `counts.status_rows` has one row per client label. HTML payload `slabel` is the client label; the viewer colours test cases by `st`.
- Word starter (`scripts/build_docx_starter_template.py`, `report_templates/docx/starter.docx`) loops over `sections` with `if/elif s.kind`.
- Goldens updated: `tests/fixtures/reports/report_{ic,tlp,unmarked}.{md,html.json}` (status line, "Open", test case wording). New tests in `tests/test_report_shared_content.py`.
- PDF fonts: `utils/reports/fonts/` bundles Liberation Sans / Serif (4 faces each) and Liberation Mono (regular, bold) 2.1.5 under the SIL OFL 1.1, and DejaVu Sans 2.37 (Bitstream Vera licence) as the symbol fallback, unmodified, licence texts beside them (about 4.4 MB). `utils/reports/pdf/fonts.py` registers them once per process (`RW-Sans`, `RW-Serif`, `RW-Mono`, `RW-Symbol`, plus the ReportLab CID fonts `HeiseiKakuGo-W5`, `STSong-Light`, `MSung-Light`, `HYGothic-Medium`, not embedded) and wraps runs the body font lacks in `<font>` tags (`fallback_markup`, applied by its `Paragraph` subclass, `draw_string` on the canvas, `label_strings` in charts). Theme `font_family` values are unchanged. No image or dependency change.
- PDF layout: `keep_with_next()` flags a label / heading and `_OutlineDocTemplate.multiBuild` inserts a `_KeepNextGuard` before it (breaks the frame when the label plus ~30pt of what follows doesn't fit); code blocks are `CodeBlock` (wrapped `XPreformatted`); the attack graph starts with `PageBreakIfNotEmpty`; widths come from the frame (`StylesMixin._content_width` / `_cols`). Findings get outline level 1 with key `finding-Fnn`; `FindingsSummaryTable` is an `IndexingFlowable` filled from `FindingPage` notifications over the multiBuild passes. `PDFReportGenerator.author` sets the PDF Author (falls back to "RedWire").
- Issued reports and permanent finding numbers (migration `ff67f1cddf08`): `engagement_reports` gains `issued_at`, `issued_by` (users, ON DELETE SET NULL; responses carry the `issued_by_*` user-ref set) and `finding_numbers` (JSON `{finding_id: number}`, worked out by `utils/report_issue.report_finding_numbers` from the settings when a generated report is saved, with the same selection rules as `/reports/generate`); `findings` gains `report_number` (partial unique index `uq_findings_engagement_report_number` on `(engagement_id, report_number)` where not null), `report_number_frozen_at`, `report_number_frozen_in` (the report's name then); `engagements` gains `last_report_number` (high-water mark, so numbers are never reused). New `POST /engagements/{id}/reports/{report_id}/issue` (`label`, `pin` default true; `report_generate`; 409 when already issued) answers `EngagementReportIssued` (`report`, `numbers_fixed`, `numbers_moved`, `numbers_kept`); it locks the engagement row, keeps numbers already fixed, fixes the saved mapping (a number another issue has taken since moves to the next free one; a report saved without a mapping is worked out from its settings) and logs `issued_report`. Report responses gain `issued_at`, `issued_by*`, `finding_count`. `content.finding_numbers` / `finding_refs` / `ref_width` number every format: fixed numbers kept, the rest after `last_report_number` in sort order, padded to the widest (min 2); with nothing fixed the output is unchanged. JSON export findings gain `ref`. `POST /reports/preflight` answers `numbers_fixed`, `numbers_permanent`, `numbers_new`, `numbers_new_first`, `numbers_new_last`, and its warnings use the same refs. Finding responses gain `report_number`, `report_number_frozen_at`, `report_number_frozen_in` (no request schema takes them). Engagement export / import carries them, `last_report_number` (raised to the highest imported number; duplicate or non-positive numbers dropped), `issued_at` / `issued_by` (user mapping) and `finding_numbers` (keys remapped). New tests `tests/test_report_issue.py`.
- New tests `tests/test_pdf_layout_and_fonts.py` (text read back through the fonts' ToUnicode maps). `tests/test_pdf_inline_emphasis.py` expects the bundled mono font name.
- Report reference / version (migration `c7d1e9a2b5f4`, after `a4c8e2f61b93`): `engagement_reports` gains `reference` (120), `version` (40) and `file_sha256` (64); `engagements` gains `report_reference` (120; `EngagementBase` / `EngagementUpdate`, blank → null). `ReportConfiguration` gains `reference` / `version`; `utils/engagement_reports.report_identity` resolves them per field (request, else the theme's `report_reference` / `report_version`, kept and marked deprecated in the theme editor) and `ReportDocument.reference` / `.version` carry them to every renderer (`use_report_identity`, applied in `routers/reports.py` after the generator is built); the PDF header's right zone falls back to them when the theme sets none. JSON exports gain top-level `reference` / `version`. Saved reports store what printed in the new columns (settings keep the request). `POST …/reports/{id}/issue` takes `reference`, `version` (sent → replace) and `issue_draft` (a report whose settings have `draft: true` in pdf / html / docx is a 409 without it); report responses gain `reference`, `version`, `file_sha256`, `draft`.
- File names: `utils/engagement_reports.report_filename` (`<Client>_<Reference>_<Version>_<Engagement>.<ext>`, parts cleaned to letters, digits, `.` and `-`; `Report_` / `Export_` / `Findings_<engagement>` when there is no reference or version), used by every format of `/reports/generate` through `content_disposition_attachment`; save-to-engagement keeps the name the download had.
- Hash: SHA-256 of the bytes at `save-to-engagement` and `…/reports/upload`; `…/issue` reads the file from storage when `file_sha256` is null. The `saved_report` and `issued_report` activity details carry `SHA-256 <hex>`.
- `ReportFormat.XLSX` (`xlsx`): `utils/reports/xlsx_report.XLSXReportGenerator` (openpyxl 3.1.2, already a dependency) over `build_report_document`; 400 when the layout has no Findings section. Cells starting with `= + - @`, tab or CR get a leading `'`; Excel-illegal control characters are dropped; cells cut at 32,767 characters. `.xlsx` is registered as `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`.
- `POST /reports/preflight` warnings gain kinds `missing_image`, `excluded_reference`, `possible_secret` and fields `evidence_id`, `field` (`utils/report_preflight.py`; HEAD requests to storage capped at 200 per run, a storage error counts as present). New tests `tests/test_report_delivery.py`, `frontend/src/lib/__tests__/report-identity.test.ts`; `tests/test_report_issue.py` saves final (non-draft) copies.
- Draft / password (`schemas/report.py`): `ReportConfiguration.draft` (bool, default true) and `pdf_password` (`SecretStr`, 1–32 printable ASCII; 422 for a format other than pdf). `routers/reports.py` sets `generator.draft` on the PDF, HTML and Word generators and `generator.pdf_password` on the PDF one; `_generated_report_fields` stores settings without `pdf_password` and adds `password_protected: true` when the request had one or the client sent that flag (the frontend's `settingsForSave` strips it before upload). PDF encryption is AES-256 (standard security handler revision 6) applied to the finished file with the new dependency `pypdf` 7.2.0 (`PdfWriter(clone_from=…)` keeps the outline, links and metadata), with a random owner password; ReportLab 4.0.9 only offers RC4 or a beta revision-5 AES. The watermark is `utils/reports/pdf/watermark.py`: the word's Liberation Sans Bold outlines as path data, drawn from the page callbacks before the content (unshaded table rows are now unfilled so it shows through them). HTML: payload `meta.draft` (only when true) → `.draftbar` banner, footer, title and a print-only `.draftmark`. Word: `render_docx` / `render_isolated(draft=)` add the banner paragraph and a header paragraph to every header part the sections reference.
- Theme (migration `a4c8e2f61b93`, after `ff67f1cddf08`): `report_themes.show_risk_overview` and `show_attack_graph` (Boolean, nullable, server default true); create / update / response schemas and the editor carry them. PDF: `MarkingMixin._table_header_colors()` (`table_header_bg` / `table_header_text`) for the findings summary, cleanup table, row-mark header cell and markdown tables (`_md_to_flowables(table_style=…)`, which also takes the zebra / alt-row / grid tokens); the finding card's title and meta rows get a 4pt `LINEBEFORE` in the severity colour unless `show_finding_severity_bar` is false. HTML payload `theme` gains `overview`, `sevbar` and `th` (`{bg, fg}`, only when both are valid colours; CSS `--th-bg` / `--th-fg`); the viewer's `findingsSummary()` builds the table from the (ceiling-filtered) findings. Goldens `tests/fixtures/reports/report_{ic,tlp,unmarked}.html.json` gain `theme.overview` / `theme.sevbar`.
- PDF cover / header fitting: `utils/reports/pdf/fonts.py` `text_width`, `ellipsize`, `wrap_text`, `fit_lines`; `cover._fit_zones` splits the header / footer line between zones. New tests `tests/test_report_draft_password_theme.py`; `tests/test_docx_templates.py` generates with `draft: false`.
- Paged PDF engine building blocks (not wired in yet): `utils/reports/fonts/` adds IBM Plex Sans 1.3.6 (Regular, Italic, Medium, SemiBold, Bold) and IBM Plex Mono 2.5.0 (Regular, Bold), 1.4 MB, and Noto Sans CJK 2.004 `NotoSansCJK-Regular.ttc` (19.5 MB), all unmodified under the SIL OFL 1.1 with `LICENSE-IBM-Plex.txt` / `LICENSE-Noto-CJK.txt`; `.gitattributes` marks `*.ttc` binary. `utils/reports/font_catalog.py` (bundled families, `rw-font:` allowlist, `@font-face` writer, the `classic` / `formal` / `modern` pairs and the legacy `font_family` map), `utils/reports/tokens.py` (`derive_tokens`, `css_tokens`, `legacy_theme_to_v2`: theme to whitelisted CSS custom properties with WCAG contrast warnings; new severity colours #b3142a / #c2410c / #a16207 / #1d5fbf / #566472, all at least 4.9:1 with white text), `utils/reports/svg.py` (severity bar, donut, key figures, attack graph and per-finding path as escaped inline SVG with resolved colours) and `utils/reports/stamp.py` (`stamp_image`: marks burned into PNG / JPEG / WebP evidence with Pillow, 40 MP cap). New tests `tests/test_report_tokens.py`, `tests/test_report_svg.py`, `tests/test_report_stamp.py`, `tests/test_font_catalog.py`.
- New PDF engine, behind a switch (docs/report-engine-weasyprint.md, milestones M0 / M1 / M4): new dependency `weasyprint` 70.0 (lock adds brotli, cssselect2, fonttools, pydyf, pyphen, tinycss2, tinyhtml5, webencodings, zopfli; `jinja2` now listed directly); the backend image and the CI test job install `libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`, and `images.yml` smoke-renders a page in the built backend image. `utils/reports/paged/` (`PagedReportGenerator`, same constructor and `author` / `draft` / `pdf_password` / `doc.use_report_identity` as `PDFReportGenerator`) renders cover, contents with page numbers, text sections, the findings summary and finding pages (marks, status, score, evidence with caption marks), test case and cleanup tables, banners top and bottom, header / footer zones, page X of Y, bookmarks, metadata, the draft watermark (SVG outlines) and AES-256 password, from Jinja templates (autoescape, StrictUndefined) and CSS whose theme values pass a token whitelist (`paged/style.py`). Its URL fetcher serves only `rw-font:` (bundled fonts), `rw-asset:` (the job's staged, Pillow-checked images; 40 MP cap, shrunk past 3200 px) and `rw-internal:`; everything else is refused and logged. Engine choice (`paged/engine.py`): `PDF_ENGINE_FORCE`, else `ReportConfiguration.pdf_engine` (`reportlab` / `weasyprint`), else the site setting `report.pdf_engine` (`GET`/`PUT /admin/settings/report-engine`, `manage_site_settings`); the default and who may choose changed with the switch (last bullet). PDF responses carry `X-Report-Engine`; saved report settings record `pdf_engine`. Not yet rendered by the new engine (M2): risk overview, attack graph, test case / cleanup detail pages, stamped images.
- Report renders in a child process share `utils/reports/isolated.py` (forkserver, cleared environment, `oom_score_adj` 1000, address-space / CPU / file-size limits, resident-memory watchdog, timeout); the Word renderer moved onto it unchanged. The new PDF engine and Word take one cluster-wide slot (`utils/reports/render_slot.py`: Redis `SET NX EX` with compare-and-delete release, `flock` when Redis is down); a request that waits past `PDF_RENDER_QUEUE_WAIT_S` (120) gets 503 with `Retry-After`. New optional settings `PDF_RENDER_TIMEOUT_S` (300), `PDF_RENDER_MAX_RSS_MB` (900), `PDF_RENDER_MAX_AS_MB` (1800); a report over the ceiling or time is refused with 422 and what to do about it, and `POST /reports/preflight` (new optional `pdf_engine`) warns `too_large` past 80% of the estimated page limit. Backend `mem_limit` 1536m → 2048m in `docker-compose.yml`.
- Refactors with unchanged output: `utils/reports/richtext.py` (markdown → sanitised HTML, shared by the HTML report and Word; `sanitise_html(image_src=)` predicate), `MarkedImage` moved to `utils/reports/pdf/marked_image.py`, watermark outlines to `utils/reports/draft_outline.py`, PDF encryption to `utils/reports/pdf_security.py`. Word context gains `mark_color` on findings, evidence, test cases, cleanup and sections, and `marking.default_mark_color` / `structural_mark_color`. `tests/report_factories.pdf_pages_text` reads text through pypdf, and the golden-file engagement moved there (`golden_report`). New tests `tests/test_paged_engine.py`.
- Report theme v2 (docs/report-engine-weasyprint.md 8.1 to 8.5, M5; migration `d5b2f8c1a7e3`, after `c7d1e9a2b5f4`): `report_themes` gains `brand_color` (9), `font_pair` (20), `cover_style` (20), `density` (20), `advanced` (JSON) and `schema_version` (integer, not null, server default 1). `cover_style` is a new column rather than a remap of `cover_template` in place, so the ReportLab engine, which reads `cover_template` and the other old columns, prints exactly what it did. The data migration maps every row by 8.3 with a frozen copy of `tokens.legacy_theme_to_v2` and its old-default sets (checked against the live function by `tests/test_report_theme_v2.py`), sets `schema_version` 2, writes the system theme (`SYSTEM_REPORT_THEME_ID`) to the new look (`#b3202a`, `modern`, `dark`, `normal`, no overrides), and leaves `is_default` alone; downgrade drops the six columns. `seed_defaults._DEFAULT_REPORT_THEME` gains the same v2 values (its old columns unchanged).
- Theme API: create / update / response carry the v2 fields; `advanced` names must be tokens and values must match the token's pattern (`tokens.validate_override`; at most 40), else 422; `brand_color` is a hex colour, the choices are enums. Get / create / update responses add `warnings` (contrast checks, never errors). A theme saved without v2 values (or a `schema_version` 1 row on update) gets them from its old columns. New `POST /report-themes/derive` (unsaved values → `tokens`, `warnings`, `choices`) and `POST /report-themes/preview` (unsaved values plus optional `marking_profile_id` → WebP page images of a built-in fictional sample, `utils/reports/theme_preview.py`, rendered by the paged engine and rasterised with pypdfium2 in the same isolated child at 80 dpi, first 6 pages; 60 s / 450 MB limits). Both need `manage_report_themes`. One preview at a time per worker (`asyncio.Lock`, 503 with `Retry-After` after 20 s); previews do not take the cluster-wide render slot. New dependency `pypdfium2` 5.15.2 (lock adds only it).
- Paged engine look: `paged/css/base.css` and `blocks.css` rewritten for the new look (IBM Plex by default, brand bar over chapter titles, unfilled ruled table headers, the new severity chip colours, finding header, fix box, density through `--rw-space` in `calc()`), cover styles `rw-cover-dark|light|band|image` with a full-bleed picture and scrim for `image`; `blocks/cover.html.j2` reworked (style class, picture, brand bar, "Prepared for", a Reference / Version / Date / Classification row; marking legend and distribution kept); `paged/job.py` passes `cover.style` / `cover.background` and stages `cover_background_base64` as `cover-bg`.
- Theme editor (`frontend/src/app/templates/report-themes/[id]/edit/page.tsx`) rebuilt; `use-report-themes.ts` gains the v2 types, `useThemeDerive` and `useThemePreview` (debounced 800 ms by the page; an overtaken request is aborted through the query signal).
- Paged PDF engine content parity (docs/report-engine-weasyprint.md M2): risk overview (`svg.asset_exposure` / `asset_exposure_svg`), attack graph section and per-finding attack path (same too-tall rule as ReportLab), test case and cleanup detail entries (`paged/templates/macros/detail.html.j2`), evidence figures with caption / strip / stamped marks (stamped images burned with `stamp.py` in the render process plus a positioned text label over the burn), inline markdown images as numbered figures, figure numbers in document order, "Detailed Findings" sub-heading, logo in the running header, keep-with-next / orphans / widows and below-object mark strips kept with their object; new `paged/css/content.css`. `richtext.normalise_lists` (all HTML-based outputs: HTML report, Word, paged PDF) nests lists the editor writes with 2–3 space indentation and starts a list typed straight under a paragraph line. Tests: `tests/test_paged_content.py`; `test_paged_engine.py` expects the evidence figure as Figure 2 (the inline image before it is Figure 1).
- PDF engine switch (docs/report-engine-weasyprint.md 10.1 stage 3, M6): `paged/engine.DEFAULT_ENGINE` is `weasyprint`, so an unset `report.pdf_engine` means the new engine (`GET /admin/settings/report-engine` answers `weasyprint`; an explicit `reportlab` row keeps working). `ReportConfiguration.pdf_engine` is honoured for anyone who may generate (`report_generate`; the `manage_site_settings` restriction and `may_choose_engine` are gone, `resolve_engine(requested, db)` no longer takes the user). Precedence: `PDF_ENGINE_FORCE` (`reportlab` / `weasyprint`; anything else ignored) > request `pdf_engine` > site setting > `weasyprint`. Rollback: `PUT /admin/settings/report-engine {"pdf_engine": "reportlab"}` or `PDF_ENGINE_FORCE=reportlab` in `.env` and recreate the backend; no data change either way. `X-Report-Engine` reports the engine used; Word and other formats are unaffected. Saved report settings record `pdf_engine` (the engine used, resolved at save) and the new `pdf_engine_requested` (the request's choice, null = the site default); the Reporting tab restores `pdf_engine_requested` on *Regenerate*, so reports saved before this (and default ones) follow the current default. `POST /reports/preflight` answers `pdf_engine_default` (engine with no request: forced, else site) and `pdf_engine_forced`, and its `too_large` warning now applies by default. Frontend: generator **PDF Engine** select (`reporting-tab.tsx`, sends `pdf_engine` only when it differs from the default), **Default PDF engine** card on Admin › Policies (`components/admin/report-engine-settings.tsx`, `useReportEngineSetting` / `useUpdateReportEngineSetting` in `use-admin.ts`), theme editor Legacy hint. New developer tool `scripts/report_compare.py` (run in the dev backend container): renders an engagement or the golden fixtures with both engines and prints page counts, time, peak RSS, marks-inventory and banner differences and content strings in only one, plus a side-by-side PNG contact sheet; the marks-inventory helpers moved from `tests/test_paged_marking.py` to `tests/marking_inventory.py` so both use them. Tests: `tests/test_paged_engine.py` (default, any generating user picks Classic, admin setting honoured, env force both ways, saved settings); API tests that generate a PDF without naming an engine now exercise the new engine, and the ReportLab-only tests construct `PDFReportGenerator` directly as before.

## [2.6.0] — 2026-12-19

### Added
- **Pin records to the sidebar from any list.** The ⋮ menu on each row of the Engagements, Findings, Test Cases and Assets lists, and of the engagement Findings, Test Cases, Assets, Evidence and Cleanup tabs, now has **Pin to sidebar** / **Unpin from sidebar** (the Vault tab already had it); notes get a pin on hover in the note list. Cleanup artifacts can be pinned too, from the row menu or their details: the pin opens the Cleanup tab with that artifact's details shown.
- **Pin from the keyboard.** **Alt+Shift+P** pins (or unpins) the page you're on: the record it shows, a finding or asset opened in its side panel, or else the sidebar page. It stays quiet while you type or while a dialog is open over the page. The Ctrl / Cmd-K palette has the same command under **This page**, and **Alt+Enter** on a search result or an engagement there pins it without opening it, leaving the palette open.
- **See when someone else is editing a template or a test case result.** The finding template, test case template, runbook, report layout and report theme editors, and a test case's Execution Result while you record it, show "<name> is also editing this — changes may overwrite each other" when another person has the same one open for editing. It is a warning only: these editors don't merge changes, so the last save wins. Someone on the test case's edit page and someone recording its result see each other too.
- **Esc leaves the fullscreen attack graph.** Pressing Esc in a fullscreen attack graph or attack chain (the engagement Reporting tab, or a finding's or test case's attack path) returns to the normal view. An open menu, list, dialog or the Add / Connect attacker box closes first, and Esc in a text field stays with the field.
- **The engagement's current report, at a glance.** Saving a generated report to the engagement now records how it was made (format, layout, theme, Word template, who and when) and makes it the engagement's current report: a card at the top of the Reporting tab with Preview, Download, Pin / Unpin, a label such as "Final delivered", Regenerate with the same settings and Open in Evidence, older reports under Previous reports, and a *Report: name · date* chip in the engagement header. Pin one to keep it current while you save newer drafts. Reports made elsewhere can be added with Upload report, or with Mark as report on an engagement file in Evidence, where report files get a Report badge and a Reports filter. Seeing reports needs `evidence_view`; pinning, labelling, uploading and marking need `report_generate`.

### Changed
- The frontend runs on Node.js 26 LTS (was 24); rebuild the frontend image when upgrading (the deploy script does).
- **Cut-off names show in full on hover, everywhere.** Like the sidebar's pinned and recent items, a record name that doesn't fit now shows its full text when you hover it, with the record type and engagement where that helps: the engagement switcher, the Ctrl+K palette and Search results, the link and template pickers, linked records, the notifications bell and Notifications page, dashboard widgets (My engagements, top findings, upcoming engagements, My queue), Clients, test case titles on Test Cases, and the engagement and client columns of the Findings, Test Cases and Assets lists. Names that fit don't pop a tooltip.

### Fixed
- **Lists no longer jump when they finish loading.** While a list loads, its placeholder now has as many rows as will arrive, at the real row height, with room for the pager below: engagement tabs (findings, test cases, assets, evidence, cleanup, vault, notes) use the counts on their tab badges, and Findings, Test Cases, Assets, Engagements, Intelligence, Clients and the engagement activity log and feed, the Infrastructure servers and domains (cards and table), and the template libraries (finding and test case templates, runbooks, report layouts, report themes, Word templates) use how many rows they showed you last time. When the guess is still off, the list slides to its size instead of jumping (no animation if you prefer reduced motion).
- **PDF reports with a table in a test case or cleanup field build again.** A markdown table in a test case or cleanup artifact field (steps, notes, cleanup notes and so on) failed the whole PDF once the field had to continue onto the next page. These fields now flow down the page like a finding's, with the short details (category, type, status, location, assets) kept in their box above.
- **A saved report no longer rides along in the next export.** Reports saved to the engagement were stored with *include in report* on, so the next JSON export bundled the previous report among the engagement's evidence files. Saved and uploaded reports now default to off (reports saved before keep their setting; switch it off in Evidence if needed).

### Technical
- **Sidebar pins:** new pin kind `cleanup` (`schemas/ui_preferences.py` `PinKind`; frontend `lib/sidebar.ts` `RECORD_KINDS`, checked equal by `test_pin_kinds_match_frontend`), linked as `/engagements/{id}?tab=cleanup&cleanupId={artifact}`; the Cleanup tab opens the artifact's detail for `?cleanupId=` and drops it on close. Stored in `users.ui_preferences` (JSON), so no migration.
- **Presence socket:** `/ws/{resource_type}/{resource_id}` also serves `finding_template`, `testcase_template`, `runbook`, `report_layout_template` and `report_theme` (presence only). Joining needs read access by the item's GET rule (published / archived for all, a draft its creator's, a submission its creator's and the library's reviewers'; layouts and themes any signed-in user), re-checked while open (1008 once lost).
- **Engagement reports:** new table `engagement_reports` (`EngagementReport`, migration `eebb5a4922a7`; new enum `reportsource` GENERATED | UPLOADED; `evidence_id` FK ON DELETE CASCADE, layout / theme / Word template ids ON DELETE SET NULL with name snapshots, `settings` JSON, partial unique index `uq_engagement_reports_one_pinned`). Routes: `GET /engagements/{id}/reports` (paged, current first, `is_current`), `POST …/reports/upload` (multipart: `file`, `label`, `produced_in`, `pin`), `POST …/reports/mark` (`evidence_id`), `PUT …/reports/{report_id}` (`label`, `produced_in`), `POST …/reports/{report_id}/pin` and `/unpin`. `POST /reports/save-to-engagement` takes optional `settings` (the generate request as JSON), `label` and `pin`, answers `report_id`, and stores the Evidence with `include_in_report=false`. `GET /engagements/{id}/evidence` takes `reports_only` and answers `report_id` per file. Activity resource type `engagement_report` (`saved_report`, `uploaded_report`, `marked_report`, `updated_report`, `pinned_report`, `unpinned_report`). Engagement export / import carries `engagement_reports` (evidence and layout ids remapped, theme / Word template / marking profile ids kept only when they exist here, one pin kept).

## [2.5.0] — 2026-12-17

### Security
- **Automation run log no longer names records you can't open.** A rule you can see may fire on an engagement you can't (only custom groups holding `automation_view` were affected). The run history now withholds the record's name and id unless you may view that record type on its engagement, the same rule as the dry run; infrastructure runs need `infra_view`. Searching the runs no longer matches a hidden record's name.
- **Word templates follow the report theme and layout permissions, and hide clients you can't see.** Listing, reading and downloading Word templates and the variable reference are open to anyone signed in, like report themes and layout templates (they no longer use `template_view`); managing still needs `manage_report_layout_templates`. A template linked to a client you can't see (the Clients rule) shows no client; filtering by such a client lists nothing, a manager can't link a template to it, and saving the template keeps the existing link. Picking a template for an engagement's report needs `report_generate` there and always shows that engagement's own client.
- **The Word template check no longer stalls the server.** The external-reference scan of an uploaded template's relationship parts was quadratic (a few hundred bytes held a worker for seconds) and ran on the request loop. It is now a linear scan and runs in a worker thread, on upload, file replace and re-validate.
- **Changing your password or 2FA revokes your calendar feed link**, like API tokens: password change or reset (self-service, forced or by an admin) and turning 2FA on or off delete it, so a subscribed calendar stops updating until you subscribe again. "Sign out everywhere" and disabling an account leave it as before (a disabled owner's feed already answers 404). Creating, regenerating and revoking the link are security events, shown under Admin → Security → Sign-ins. The link's secret is now kept out of the web server's error log too (the access logs already left it out); existing links keep working.
- **Admin audit covers every admin write.** Word templates, template import, AI prompts, page reminder settings, finding statuses, detection results, the template review workflow and stats pages were missing from Admin → Security → Admin audit and are recorded now. A test walks the real route table and fails when an admin-gated write is neither audited nor explicitly exempted with a reason.

### Fixed
- **Failed loads say so on the rest of the screens.** Page reminders, AI prompts, client analytics, Word templates, template usage and history, Planning, Tags, Automations, the Calendar, the template libraries, report layouts and themes, Plugins, Search, the release notes, Admin › Operators and the other Admin panels, the spray tracker, discussions, peer reviews, version history, the record side sheets and the template editors now show an error with Retry instead of an empty list, an empty form or a spinner that never stops. Settings forms and the template editors show the error instead of the form, so a failed load can't be saved back as defaults or blanks.
- **Infinite scroll stays under each list's limit.** Notifications (100 rows) and Infrastructure servers and domains (200) no longer ask for more rows than the server allows, which replaced the list with an error.
- **Back on a record page no longer bounces.** Going back from one record to another doesn't send the second one back to the first, and Back never lands on the sign-in pages.
- **Dashboard rows without a link.** In global stats mode, Upcoming engagements and Recent activity rows whose names are hidden are no longer links (they opened a broken page).
- **"Export filtered list" in the template libraries** honours *Never used* and *Not updated in 12 months*.
- **Saved views keep their sort.** A view saved with the sort (or *Show proposed*) that was this browser's default now stores it, so it opens the same way everywhere.
- **Links filtered to a proposed engagement** keep the filter for users who can see proposed engagements.
- **Deleting the server or domain open in the side pane** closes the pane.
- **Word template dialogs forget abandoned input.** *Replace file* no longer keeps a file picked for one template after Cancel, so it can't be uploaded onto the next template you open; *Edit details* and *Upload* reopen with the saved values instead of the text you cancelled.
- **Moving an engagement on Planning is one save.** Phases someone adjusted by hand now move with the engagement in the same request and transaction, so a failure leaves nothing half-saved; before, a failed second request left the new dates saved while the screen said it all failed.
- **Planning Undo no longer overwrites later changes.** Undo of a reschedule or a phase drag applies only while the engagement or phase still has the dates it set; if someone changed them since, it is refused with a message and their change stays.
- **Calendar Subscribe can't revoke your link by mistake.** If the dialog can't load your link's status it shows an error with Retry instead of "You don't have a subscribe link yet", and offers no Create; Create checks again first and asks before replacing a link made in the meantime.
- **Pins from two browsers no longer overwrite each other.** Pinning, unpinning, reordering, refreshing a pin's label and folding sidebar sections are now saved as single changes to your stored preferences, not as a whole list from a copy up to five minutes old, and every preferences save starts from the latest stored value.
- **Template variables on the edit pages.** Applying a template on an existing finding or test case fills in `{{ client.name }}` and the other variables, as the new finding and test case pages do; if they can't be filled in, the template isn't applied, so raw tokens no longer reach the record or a report.
- **Undo import isn't used up when it removed nothing.** An undo that kept every record (edited since, or missing a delete permission) leaves the import undoable, e.g. by someone allowed to delete what was kept. The undo's lists name findings only to callers with `finding_view`.
- **Merging a tag keeps automation rules working.** *Add tags* actions and tag conditions that named the merged tag now use the target tag, in the same transaction (condition rewrites only on rules whose trigger reads that kind of tag).
- **Engagement import keeps template, runbook and scan-import links.** Findings and test cases keep the template, runbook and runbook step they were made from when that template or runbook exists on this server and the importer can see it (a restore on the same server); other links are dropped as before. Assets, ports and findings keep their scan import, pointing at the engagement's imported copy of it.
- **Pages no longer jump while they load.** The sidebar and top bar now stay mounted across page changes, so a collapsed sidebar stays collapsed instead of opening and sliding shut on every click, and the sidebar's permission-gated links are drawn at once from the last known set (display only; pages and the server still check). Page reminders load with the app and the page shows once they are known, so a banner no longer pushes the page down. The dashboard waits for the setup checklist before drawing its widgets, the Infrastructure summary strip and the Engagements top pager keep their height while loading, and the engagement page, the Reporting builder, Vault, Clients and the engagement Findings, Test Cases, Assets, Evidence, Cleanup, Activity, Logs, Notes, ATT&CK, Spray and Overview tabs, the Findings, Test Cases, Assets and Intelligence lists, and the finding, test case and asset pages show placeholders shaped like their content instead of a spinner.
- **The page keeps taking clicks after a dialog opened from a menu.** Opening a dialog or confirmation from a ⋮ or Views menu (Delete, Edit, Link, Export, Save view and others) and closing it could leave the whole page ignoring clicks until a reload.
- **Failed counts don't read as zero.** Planning's summary cards show a placeholder while loading and “— couldn't load” when their data fails, instead of 0. The Reporting tab's layout picker offers Retry when the layouts don't load.
- **Cut-off lists.** The asset page's *Seen before* list says how many engagements matched when it shows only the newest 50; the infrastructure server and domain pickers list every server and domain (they stopped at 200); a rule's run history lists every kept run (up to 200, it showed 50) and says when it shows only part.
- **Smaller wording fixes.** The calendar link's Regenerate and Revoke confirmations name their action on the button, required fields in a few dialogs are marked with *, and confirmation titles use the same capitalisation everywhere.

- **Template export files always import.** Two templates with the same title are exported as "Title" and "Title (2)" (the second used to be refused on import, or, in a runbook export, merged into the first so one test case's content was lost), a test case template without a category exports as General, and runbook steps nested more than 16 levels deep move up to the 16th. You're told what was changed when you export.
- **One bad entry no longer refuses a whole template import.** An entry that can't be imported (a missing or too-long field, a field this version doesn't know, a runbook nested too deep, a name already in the file) is left out and named in the import review; the rest imports.
- **Giving a finding status the Resolved role closes its findings** (as of when they entered the status), so they count in trends and MTTR; taking the role away reopens them.
- **Renaming an infrastructure type renames it on its servers**, so they can still be saved, and a type that servers use can't be deleted until they are re-typed (as for the other types). A server whose type is no longer listed still saves as long as its type isn't changed.
- **Draft with AI leaves Withdrawn findings out** of an engagement's finding summary, as the report does.
- **Client Avg MTTR matches the per-severity MTTR beside it.** Both average every fixed finding; the overall figure used to weight each engagement by all its resolved findings, including accepted risks, which no MTTR counts.
- **Report themes:** only administrators see "Set as default theme" as a switch they can change, and saving the default theme's other settings no longer fails for theme managers; the system theme no longer offers Delete.
- **Wording:** the remediation sort button, the sidebar collapse button, the calendar legend (engagements take their phase's colour), the server delete confirmation (credentials, files and assignment history go; linked records are only unlinked) and the role on the profile and sidebar ("Team Lead", not "team_lead").
- **Infrastructure:** the daily expiry check no longer turns a Burned domain or server into Expired; renewing an expired one (an expiry date in the future) makes it Available / Active again so its expiry reminders run for the new date. Server triggers offer recent events in an automation rule's dry run, as domain triggers do.
- **Word reports:** a template that prints no classification markings warns when you generate a report under a marking profile (the report comes out unmarked); a template's external links written with single quotes are flagged like the others.
- **Applying a template on a test case's edit page links the test case to it**, as on a new test case, so the template's "where used" and "changed since" include it.
- **The setup checklist** ticks e-mail only when a sender address is set too (without one no e-mail is sent).
- **A blank "days before the end date"** on an Engagement ending soon rule is refused instead of saving as 0.
- **Calendar:** saving an event with a time zone offset (API) keeps the clock time instead of failing.

### Technical
- **Automation runs:** `GET /automations/runs` and `GET /automations/{rule_id}/runs` return `resource_name` / `resource_id` null for records the caller can't view (infrastructure runs need `infra_view`); `q` skips hidden names.
- **Word templates:** a template linked to a hidden client returns no client id or name and `client_hidden: true`; `?engagement_id=` listing needs `report_generate` there.
- **Calendar feed:** security events `calendar_feed_created` (with `regenerated`) and `calendar_feed_revoked`; nginx's feed location has error logging off (the error log prints the raw request line with the token); URL format unchanged.
- **Template export:** `POST /template-transfer/export` takes `unused` and `stale`.
- **Planning:** `shift_phases_days` on `PUT /engagements/{engagement_id}` moves hand-adjusted phases in the same transaction. Undo sends `expected_start_date` / `expected_end_date` on `PUT /engagements/{engagement_id}` and `expected_planned_start` / `expected_planned_end` per phase on `PUT /engagements/{engagement_id}/phases`; a mismatch is a 409.
- **Preferences:** `POST /users/me/preferences/ops` (`pin_add`, `pin_remove`, `pin_relabel`, `pin_move`, `section_collapse`); a full pin list on `PUT /users/me/preferences` is a 409. Every preferences save reads the stored row under a row lock.
- **Template transfer:** export adds `export_warnings` (left out when empty; the import accepts and ignores it); an entry failing its own validation or repeating a name is skipped and listed in `warnings` (preview and import) instead of a 422; the envelope is still all-or-nothing.
- **Validation status codes:** tag merge into itself / across kinds, the infra bulk `set_status` value, a calendar end before start and the admin bulk `group_id` are 400 (were 422). Null on a required field of the server, domain, server vault item, calendar event and page reminder updates goes through `sent_fields` (400).
- **Infrastructure types:** names are capped at 20 characters (the servers' column); `GET /report-themes` returns `is_system`; `PUT /testcases/{id}` takes `template_id`; `GET /assets/{asset_id}/seen-before` returns `total`; Word reports set `X-Report-Warning`.
- **`.env.example`** lists `DOCX_TEMPLATE_MAX_BYTES`, `DOCX_REPORT_MAX_EMBED_BYTES`, `DOCX_RENDER_TIMEOUT_S`, `DOCX_VALIDATE_TIMEOUT_S`, `DOCX_RENDER_MAX_MEMORY_MB` and `TEMPLATE_IMPORT_MAX_BYTES`; `tests/test_env_example_guard.py` fails on an env var the backend reads that isn't in it (the dev compose mounts `.env.example` read-only for it). The activity-type guard resolves constants, locals and wrapper parameters, and the catalogue gains `intel_item`, `intel_feed` and `report_docx_template`.
- **Queries:** runbook apply reads template revisions and bumps usage counts in one statement each; template import reads the finding tag vocabulary once.

## [2.4.0] — 2026-12-16

### Added
- **Internal notes on finding and test case templates.** A markdown **Internal notes (never in reports)** field on both template editors for operator reminders (gotchas, evidence to capture, how to verify), up to 32,768 characters. Operators see them in the template picker's preview, after picking a template on the new finding / test case form, and in a collapsible **Template notes** panel on findings and test cases made from the template. Records read them live from the template (only while you can see the template), so an edit reaches existing records; they are never copied onto the record. They stay out of every report format (PDF, HTML, Markdown, Word, JSON exports), template variables and the Draft with AI context. Template import / export carries them (left out of the file when empty, so older instances still import it), and revision history snapshots and diffs them.
- **Customisable AI prompts.** Admin → AI Assistant → **Prompts** lists every instruction behind Draft with AI and the editor assistant bar, grouped by record type: the shared rules (draft rules, assistant bar rules, human-readability rules, the writing guide's voice and assistant rules) and one prompt per field (finding description, impact, steps to reproduce, technical details, mitigations and references; test case description, steps, expected result and notes; the finding and test case template fields; report sections and report layout template sections by kind: executive summary, scope and methodology, conclusion, other; runbook template description; engagement description, scope and objectives; asset description and notes). Each can be overridden (up to 8,192 characters), shows its shipped default, and resets to it. Placeholders are a fixed list (`{resource_type}`, `{field}`, `{section_title}`, `{section_note}`, `{engagement_type}`, `{word_count}`) replaced on the server; anything else in braces is sent as written. The record's content still goes after the prompt inside the untrusted-data markers. The assistant bar now also sends the edited field's prompt. Editing needs `manage_site_settings` (read-only admins can view); overrides are encrypted at rest and changes are recorded in the activity log.
- **Pages or infinite scroll for long lists.** Profile › **Lists** switches the server-paged lists (Findings, Test Cases, Assets, Engagements, Intelligence, Infrastructure, Notifications, the template libraries, Admin › Operators and the engagement Findings, Test Cases, Assets, Evidence, Vault, Cleanup, Activity, Logs and spray tabs) between numbered pages and infinite scroll, which loads the next rows as the bottom of the list comes into view (or with **Load more**), up to 500 rows; filters and sort stay in the address, the page number doesn't, and ticked rows stay ticked. Saved per user.
- **Choose your dashboard quick actions.** The dashboard header's quick actions are now up to three of Finding, Asset, Test Case, Engagement, Note, Vault Item, Evidence and Cleanup, picked from a small popover beside them (Finding + Asset stays the default; picking none hides them). Each shows only to holders of its create permission (on some engagement, or `create_engagement`). With the dashboard scoped to an engagement where you may create the record, the action uses it; otherwise the finding / asset / test case forms ask as before, and the note, vault item, evidence and cleanup actions ask which engagement and open that tab's create dialog. Saved per user.
- **More pinnable records, and pins you can arrange.** Notes, vault items, assets and evidence can be pinned to the sidebar besides engagements, findings and test cases (the pin next to the title; a note's pin is in the Notes tab's editor header, a vault item's in its ⋮ menu), and they show under Recent. A pinned vault item opens the Vault tab with that item on top. A pinned record shows its engagement on a muted second line and its full title and engagement on hover; the engagement name is refreshed with the label when the record's page loads. Drag pins to reorder them, or use each pin's grip menu (Move up / Move down / Unpin) or Alt+↑ / Alt+↓ on a focused pin; the order is saved to your account.
- **Collapsible sidebar sections, renamed.** Each sidebar section folds on its title, remembered per user; folding is ignored while the sidebar is collapsed to icons. The sections are now **Ops**, **Intel**, **Arsenal** and **Command** (formerly Work, Knowledge, Operations, Administration), with console-style titles in your accent colour.
- **Page reminders.** The Cleanup tab's reminder is now one of twenty admin-set banners: one per engagement tab and one each on the Engagements, Findings, Test Cases, Assets, Remediation, Templates, Infrastructure and Intelligence pages. Admin → Policies → **Page reminders** switches each on or off and sets its title, Markdown text (up to 2,000 characters) and tone (info / warning) with a preview; only the Cleanup reminder ships on, with its old text. Users can hide a reminder for the rest of the session. Changing them needs `manage_site_settings` (read-only admins can view), and changes are recorded in the activity log.
- **Template defaults on the finding edit page.** **Use Template** on an existing finding now also offers the template's default severity, score and tags, listing only the ones that would change ("Severity High (currently Medium)", the score with its model when the engagement allows it, "Add tags …") as checkboxes instead of overwriting; severity and score start unticked. Saving links the finding to the template and its current revision (only a template you can see), so it shows under **Where used** and in **changed since**.
- **Where a runbook is used.** A runbook's **Used** number opens the test cases its applications created, grouped by engagement, sortable by engagement, date or title and searchable by title. Anyone who can see the runbook can open it; it lists and counts only test cases in engagements where you hold `testcase_view`. Each row shows the runbook revision current when it was created, and rows from an older revision are marked.
- **Template history for AI assistants.** The MCP server gains tools to list template and runbook revisions, diff them, list where a template or runbook is used, and check a finding's or test case's template drift. They act with the user's own access, so they see what the user sees. The finding template drift check is in the in-app chat too.
- **Operators table: 2FA and sign-in columns, sorting, filters, CSV export and bulk actions.** Admin → Operators shows each account's sign-in method (Local / LDAP / SAML) and whether two-factor is on, sorts by any column header, and filters by role, enabled / disabled, online now, two-factor, sign-in method and group, with search and paging; the view is kept in the address. **Export CSV** downloads the filtered list (`view_all_users`; no password hashes, 2FA seeds or tokens; cells a spreadsheet would run as a formula are quoted). Ticked rows (up to 1000) can be added to or removed from a group, enabled, disabled or signed out everywhere in one step: groups and enable / disable need `manage_users`, sign-out `manage_security_center`, as their single-account forms do. Your own account (disable, sign-out, group removal), the last active admin, accounts outside a delegated manager's ceiling and accounts already in that state are skipped and reported with the reason; disabling ends the accounts' sessions, and a failed sign-out is reported with how many. Each account's change is a security event, as a single change is.
- **System status on Admin → About.** Version, database migration level (current vs. the code's), PostgreSQL database size, object-store objects and bytes per bucket (cached 10 minutes, with a recount button), disk free on the install directory and the Docker data disk, Redis reachability and memory, the TLS certificate's expiry and the last backup's age, each ok / warn / fail with thresholds (disk under 10 % / 5 %, certificate under 30 / 14 days or self-signed, backup older than 7 / 30 days or a failed restore drill). Checks time out to *unknown* instead of stalling the page. Needs `manage_site_settings`; read-only admins can view it. `backup.sh` now records each finished backup and restore drill; nothing is recorded while the backend is down.
- **Linkable admin tabs.** Admin tabs and the Taxonomy, Permissions and Security sub-tabs are in the address, so a tab can be bookmarked or shared and Back / Forward move between tabs opened from links. Every admin tab you can see is in the command palette (Ctrl-K, *Admin › …*).
- **Help search, contents and deep links.** The Help page searches every guide you can read (the admin and plugin guides only for those who can use what they document) and lists each matching section with its guide, heading and a snippet, opening the guide at that section. Each guide has a table of contents, sticky on wide screens and highlighting the section you're reading, and sections can be linked to directly. The **?** button in the top bar opens the guide at the section about the page you're on, and on Admin at the open tab's section: every admin tab has one in the Admin Guide (Policies, Invite codes, Taxonomy, Auth & Sessions, API tokens, Wordlists, AI Assistant, Skills, Dashboard widgets, Custom fields and Audit are new).
- **Your sign-in history and "Sign out everywhere".** Profile › Security lists your own recent sign-ins, successful and failed: when, how (password, LDAP, SSO, 2FA or recovery code), IP address and browser, filterable by result and paged (only ever your own, admins included). **Sign out everywhere** ends every session on every browser and device, the current one included, after a confirmation; API tokens keep working. If the sign-out can't be stored nothing is signed out and you're told. It is recorded as a security event and in the activity log. The profile's tabs are in the address.
- **Staffing conflicts on the Planning timeline.** A row gets a marker when an assignee is out of office during the engagement or is on another engagement whose dates overlap; its tooltip lists who, the OOO block or other engagement, and the overlapping days, and an amber strip marks those days on the bar. The toolbar counts the engagements in view with a conflict and filters to them. Completed engagements don't count; proposed ones do. Out-of-office checks need `calendar_view`.
- **Drag to reschedule on the Planning Gantt.** Drag a bar to move an engagement or its edges to change the start or end; days snap and the new dates show while you drag, with conflicts recomputed live. The change saves on drop with an *Undo* in the toast. From the keyboard, focus a bar and use Shift+←/→ (move) or Ctrl+Shift+←/→ (end), then Enter; or use *Reschedule…* in the inspector. Only engagements you can edit (`engagement_edit`) can be dragged, and completed ones stay locked unless you hold `override_engagement_workflow`. Moving an engagement moves its phases with it.
- **Automation run history.** Every rule firing is recorded: when, what triggered it, and per action whether it succeeded, failed or was skipped, with a short reason (a webhook's HTTP status or connection error, how many people were notified). Each rule card shows its last run's status and flags a failure, and **Runs** opens the history. A failing webhook now shows up there instead of only in the server logs. Webhook URLs are masked and their headers and bodies aren't stored; the newest 200 runs per rule are kept. The **History** tab on the Automations page lists every rule's runs together, with status, org/personal and text filters.
- **Test an automation rule (dry run).** Pick a recent matching event you can see and the rule shows which conditions match and what each action would do: recipients, the rendered message, subject and body, and the masked webhook URL. Nothing is sent, no tags change, and the test isn't recorded. Needs `automation_edit`.
- **Time-based automation triggers:** *Engagement Ending Soon* (end date within the rule's number of days), *Phase Overdue* (a phase's planned end has passed and the engagement hasn't moved past it) and *Cleanup Pending at Reporting* (in Reporting with cleanup items outstanding). Each fires once per engagement (and phase), and again if the date changes. They are checked hourly by default (configurable by the server admin).
- **Edit calendar events, all-day events and locations.** Events and out-of-office blocks can be edited from the calendar's side panel: title, description, location, dates and all-day. All-day events show as a bar across the days they cover in the Month and Week views, and in the Day view's all-day strip; timed events show their start time. Click empty space on a Month day, a Week column or a Day-view hour to create an event there. Shared events need `calendar_edit`, and holders can edit anyone's; an out-of-office block is its owner's, or needs `calendar_manage_ooo`.
- **Subscribe to the calendar in Outlook or Google.** *Subscribe* on the calendar gives you a private iCal link with your engagements as all-day spans, shared events and team out-of-office. It's built on each fetch from what you can see then. Engagement scope, targets and descriptions are left out, and you can hide client names. The link is shown once and can be regenerated or revoked. Only its hash is stored, and the link's secret is kept out of the server's request logs. Disabling the account or removing `calendar_view` turns it off.
- **Tag usage counts and merge.** The Tags page has a **Used by** column (findings, test cases, engagements), each number opening that list filtered to the tag, and an **Unused only** filter. Counts include only records in engagements you can view. **Merge into…** moves every record from one tag to another of the same kind and deletes the first (needs `manage_tags`; it reaches records in every engagement, as a delete does). The delete confirmation states the count. Tag creates, edits, deletes and merges are recorded in the activity log.
- **Intel as a working queue.** Intel items have a team-wide review state, *New*, *Reviewed* or *Dismissed*, with who set it and when. Feed items arrive as New and the Intelligence page shows New by default, with state and feed filters; select items (or the page, up to 500) to mark them in bulk (`intel_edit`), or *Select all N matching* to mark everything the current filters match in one step, after a confirmation (one activity-log entry with the filter and count). The item dialog can mark, **Edit** the item, **Link to…** a finding, test case or note, and **Create finding**: the new-finding form pre-filled from the item, in the engagement you pick, which links the item to the finding and marks it reviewed (needs `finding_create` there and `intel_edit`). Intel item and feed writes and review changes are recorded in the activity log. On upgrade, existing feed items start as New; manual items and feed items already linked to something start as Reviewed.
- **Intel feed health.** Each refresh records a feed's last success or its last error and when, and the Feed Sources tab shows them with the feed's item count, so a feed failing with HTTP 403 for weeks stands out. Feeds can be edited and switched off from the tab; disabled feeds aren't fetched.
- **Intel retention (optional, off by default).** An admin setting (`manage_site_settings`) for how many days after review a reviewed or dismissed feed item with no links and no attachments is deleted; the purge runs after each refresh and keeps items the feed still lists.
- **Import provenance and undo.** Every asset, port and finding a scanner import creates records which import made it. Scan-history rows and the import results step get **View what this created** (needs `asset_view`; findings listed with `finding_view`) and links into the Findings and Assets lists filtered to the import. **Undo import** removes what the import created that is untouched since: records edited, with activity or version history, or linked to anything (evidence, tags, test cases, vault items, notes, comments, attack chain, hosts added later, …) are kept and listed with the reason; an asset that existed before the import is never deleted, only the ports the import added to it. Each record needs the permission its own delete needs; an import is undone once, and the undo is recorded in the activity log. Imports from before this release recorded nothing to undo.
- **Import preview says what a duplicate does** ("Merges into existing asset: adds 3 ports", "Existing finding: links 2 new hosts") in place of the DUP badge, with **Deselect duplicates**, a severity filter and expandable rows.
- **Who is using what on Infrastructure.** Every server and domain shows the engagement and client using it now, *Assigned (restricted)* when that engagement is one you can't view (counted, never named), or *Idle N days* (since the day after its last assignment ended, or since it was added). A summary strip shows servers and domains in use, idle, expiring within 30 days and burned, the monthly spend and the part of it on idle items; each number filters the page. The lists filter by in use / idle and several statuses, sort by expiry or monthly cost, and have a dense table view; a server's details list the domains pointing at it.
- **Server lifecycle and cost.** Servers get an expiry / renewal date with auto-renew and the Burned and Expired statuses (burned date and reason), and the daily expiry job now covers them: `infra_edit` holders are notified 30, 14 and 3 days ahead and on lapse (*server expiring* notification and automation trigger, plus *Server Marked Burned*). Servers and domains take a cost (amount, monthly / yearly / one-time) in one org currency set under Admin › Policies › Infrastructure (USD by default). Spend counts items still held (not decommissioned, retired or expired) at their monthly rate: yearly ÷ 12, one-time left out.
- **Bulk infrastructure actions.** Select servers or domains to set their status, mark them burned or end their current assignments, up to 200 at once (`infra_edit`; ending also needs view of each assignment's engagement, others are skipped and reported), and paste a list of domains to add them together (`infra_create`; existing names skipped, invalid ones reported). Every item is activity-logged as its single change is.
- **Template review in the editors and previews.** The finding / test case template and runbook editors show the status and a rejected draft's reviewer feedback, and offer **Submit for review** and **Save and submit** to the author (**Publish** when the library doesn't require review). Reviewers (the library's manage permission) approve or reject with feedback inside the hub's preview, which now names the author and the publisher, and each of those tabs shows how many submissions await review.
- **Template and runbook import / export.** The Finding template, Test case template and Runbook tabs export the ticked rows or the current searched / filtered list as a portable JSON file (content only, no ids, statuses or owners; runbooks carry the test case templates their steps use, finding templates their default severity, CVSS, scoring inputs and tags by name). Only rows the exporter can read are included. **Import** previews the file: new, identical or conflicting by name (case-insensitive, among the rows you can see), with a field diff and a keep / replace choice per conflict, then applies it all at once or not at all. Imported rows are the importer's drafts; *Publish on import* needs the library's manage permission or review switched off. Replace follows the row's edit rules. Runbook steps reuse existing test case templates by title, create the file's, and skip the rest. Files are capped at 16 MB by default, 1000 templates, 500 runbooks of up to 500 steps and 16 levels; unknown keys are refused. Needs `template_view`; imports are activity-logged.
- **Duplicate templates.** Finding and test case templates, runbooks, report layouts and report themes can be duplicated from their preview or editor (themes also from the list): a "Copy of …", a draft owned by you for the reviewed libraries, opened in the editor. A theme copy is never the default.
- **Apply part of a runbook, or under an existing test case.** The Import Runbook dialog has a checkbox per item (ticking an item ticks everything under it) and an **Add under** picker of the engagement's test cases; a test case's row menu has **Apply Runbook Here…**. A left-out item is skipped and its chosen descendants attach to the nearest chosen ancestor, else the parent test case or the top level. Only the chosen items' templates must be published.
- **Runbook provenance on test cases.** A test case made by a runbook apply records the runbook and runbook item, shows **From runbook …** in its detail, and the test case lists filter by it (**From Runbook**). Editing a runbook's items replaces them, so earlier applies keep the runbook link but lose the item link. Existing test cases stay unattributed.
- **Runbook editor palette.** A category filter, each template's status, a preview of its description, steps and expected result on hover or keyboard focus, and adding under the tree node you select (click its title) instead of only at the top level.
- **ATT&CK coverage of the template library.** A Templates tab maps which ATT&CK techniques have a test case or finding template and which have none, by tactic, with covered / gaps and per-library views; clicking a technique lists the templates covering it. Counts only the templates you can list (published, your own drafts, and submissions where you review that library); archived templates are left out.
- **Finding template defaults.** Finding templates carry an optional default severity, score / vector (typed, or from a scoring model's calculator, which then computes severity, score and vector as on a finding) and finding tags (a tag merge or delete follows them). **Use Template…** on a new finding pre-fills them; templates without defaults keep today's Medium / 5.0.
- **Where a template is used.** The Used number on the finding and test case template tabs opens the findings / test cases made from that template, listing and counting only records in engagements where you hold `finding_view` / `testcase_view`. Test cases now record their template when made from the picker or a runbook apply. The three library lists have **Never used** (never applied, nothing made from it) and **Not updated in 12 months** filters.
- **Template revision history and diff.** Publishing a finding template, test case template or runbook, and editing a published one, saves a numbered revision of its content (unchanged re-publishes, archiving and draft edits add none; revisions are kept for the template's life and deleted with it). **Revision history** on published rows lists them with who and when and diffs any two field by field (readable by whoever can see the template). Findings and test cases record the template revision they were made from and show **The template has changed since this was created** with a link to the diff. On upgrade every published or archived template and runbook gets a *baseline* revision.
- **Sidebar sections, pins and recents.** The sidebar groups its pages under Work (Dashboard, Engagements, Calendar, Planning, Remediation, Stats), Knowledge (Intelligence, Templates, Tags), Operations (Infrastructure, Automations, Clients) and Administration (Admin); labels hide when it's collapsed, where every item gets a tooltip. Hover a page and click the pin, or use the pin next to an engagement, finding or test case title, to keep it in **Pinned** at the top (up to 20). Pins are saved per user and follow you across browsers (a pinned page you lose access to stops showing). **Recent** lists the last records you opened in this browser (kept locally, cleared on sign-out). Page visibility is gated exactly as before.
- **First-run setup checklist.** Holders of `view_security_center` see a card on the dashboard with the steps a new instance needs, each with a link to where it's done: change the default admin password, admin 2FA, own secrets and keys, site URL, a trusted TLS certificate, SMTP, other users, a first client and engagement, and scheduled backups. States come from the Security Center posture checks and the instance's own data; the backups step ticks when `backup.sh` has recorded a full backup in the last 8 days, or can be marked done by hand. The card hides when every step is done or you dismiss it (per user; **Show setup checklist on the dashboard** under Admin › Security › Posture brings it back).
- **Help and What's New in the sidebar footer.** What's New carries a dot while the running release's notes are unopened; opening the Changelog page clears it (per user). The one-time What's New popup is unchanged and tracked separately. Collapsed, both get tooltips.
- **Plugin pages inside the app shell, "restart required" banner and per-plugin health.** Plugin pages now render in the sidebar / top-bar shell with the plugin's name as the header, and show one clear state when the plugin is disabled, failed to load, waits for a backend restart or needs permissions you don't hold, instead of a page whose calls fail. Admin → Plugins shows a **Backend restart required** banner listing the plugins waiting for a restart and why (enabled after startup, installed, upgraded or removed since startup, or a setting the plugin marks as needing a restart changed); it clears by itself once the backend has restarted with the new state. Each plugin card shows loaded / failed / disabled / pending restart, whether its migrations are applied, how many routes are mounted and which events it handles (`manage_plugins`; read-only admins can view it). Load errors are shown as a one-line summary with credentials redacted; the full error stays in the backend log.
- **Variables in finding, test case and runbook templates.** Template titles and text can hold `{{ engagement.name }}`, `{{ engagement.client }}`, `{{ engagement.type }}`, `{{ engagement.status }}`, `{{ engagement.start_date }}`, `{{ engagement.end_date }}`, `{{ client.name }}`, `{{ client.contact_name }}` (the same names and values as the Word report templates), plus `{{ asset.name }}`, `{{ asset.identifier }}`, `{{ operator.name }}`, `{{ operator.username }}`, `{{ today }}` and `{{ today_iso }}`. They are filled in when the template is used: **Use Template…** on a new finding or test case (needs `engagement_view` there, and `asset_view` for asset values) and runbook apply. It is a plain text replace of the listed names, never template evaluation: values are inserted as text (markdown / HTML characters escaped in the rich fields), and anything else in `{{ … }}` (a typo, `{{ 7*7 }}`) or a variable with no value is left as written and reported (runbook apply notes them in its activity-log entry). The template editors get **Insert variable**, a red flag on unknown variables and **Preview with engagement…**. Export / import carry the variables unchanged.
- **Drag individual phases on the Planning Gantt.** A row with phases has a chevron that expands it into one bar per phase; drag a phase bar to move it or its edges to change its start or end (days snap, Shift+←/→ and Ctrl+Shift+←/→ from the keyboard), saved on drop with *Undo* in the toast. A phase stays inside its engagement's dates: a move stops at the engagement's start or end keeping the phase's length, an edge stops at it (an open-ended engagement only limits the start); the engagement itself is never changed by a phase drag. Same gate as the engagement bar: `engagement_edit`, and completed engagements only with `override_engagement_workflow`. The collapsed row still drags the whole engagement.

### Changed
- **The Planning Gantt is fast with many engagements.** It draws the first 20 rows in the range, with **Show more** / **Show all** (the selected engagement's row is always shown), rows re-render only when their own data changes, and staffing conflicts are summarised per row (a count and the merged conflicting days, one amber strip per run of days) instead of one marker per conflict; a marker's tooltip lists up to eight people. With 99 engagements of 25-person teams in view, drawing the range took 24–37 s and a drag step ~10 s; it now takes 0.2–0.4 s, and ten drag steps take ~1.4 s in all.
- **Changelog: new since your last visit, older releases collapsed.** The Changelog page marks the releases newer than the one you had on your last visit under a *New since your last visit* divider (none on a first visit). The newest three releases, and every new one, are expanded; older ones are one-line headers that open on click, with **Expand all**.
- **404 and error pages inside the app.** Signed in, a missing page or a page that fails to render keeps the sidebar and search, with links to the dashboard, search and help; signed out and on the sign-in pages they stay bare.
- **Sign-in pages only offer what works.** The login page hides **Forgot password?** while email (SMTP) is off or incomplete and **Request credentials** while no invite code can be used (none active, unexpired and with uses left); opening the forgot-password or register page directly then explains why instead of showing a form that would fail. This tells anyone who loads the login page whether SMTP and an invite code are set up. Hiding the links is cosmetic: resetting and registering keep their own checks.
- **Register asks for the password twice and shows the rules.** The rules the server enforces (at least 8 characters, at most 72 bytes) tick as you type, with a "passwords match" check; Register stays disabled until all are met.
- **One notification-preferences editor.** The account menu's *Notification Settings* dialog was a second copy of Profile › Notifications; it now opens Profile › Notifications, and the Notifications page has a **Preferences** button to the same place.
- **Tag names are unique ignoring case and separators.** Creating "sqli" next to an existing "SQLi" finding tag, or renaming a tag onto another, is refused with the existing tag's name. Existing duplicates stay; the Tags page lists them with a merge action.

### Fixed
- The calendar no longer fails to load when a shared event or out-of-office block falls in the visible range. Its feed's response model only described engagements, so any other item made the request fail with a server error.

### Technical
- **Migrations:** `d5a9c3e7f214` (nullable `internal_notes` on `finding_templates` and `testcase_templates`), `e0acfad583c7` (server expiry / burned / cost columns), `a3c71e9b5d24` (`source_runbook_id`, `source_runbook_item_id` on test cases, both ON DELETE SET NULL), `e01b39fd5c2d` (template revisions table, `source_template_revision` on findings / test cases, baseline revisions), `b7d2e4f6a813` (`users.ui_preferences`).
- **Internal notes:** `internal_notes` on the finding / test case template create, update and read routes and on `GET /findings/{finding_id}/template-drift` and `GET /testcases/{testcase_id}/template-drift` (only while the caller can see the template); an optional `internal_notes` key in the version 1 export document, omitted when empty.
- **AI prompts:** `GET /ai/prompts`, `PUT /ai/prompts/{prompt_key}` (≤ 8,192 characters), `DELETE /ai/prompts/{prompt_key}` (reset), all `manage_site_settings`. Overrides live in `ai_settings` as `prompt.<key>`; no migration.
- **User preferences** (`GET` / `PUT /users/me/preferences`): `list_paging` (`pages` | `infinite`), `dashboard_quick_actions` (known ids, each once, at most 3; empty hides them), `collapsed_sections` (known section ids), `changelog_seen_version` (a release number only), pins (`kind` accepts `note`, `vault_item`, `asset`, `evidence`; optional `engagement_name` up to 255 characters, not on page and engagement pins). Quick actions open a tab's create dialog with `?create=1`; a pinned vault item opens `?vaultItemId=`.
- **Page reminders:** `GET /page-reminders` (any signed-in user, cached briefly); `GET` / `PUT /page-reminders/settings` (`manage_site_settings`).
- **Templates and runbooks:** `template_id` on `PUT /findings/{finding_id}` (unknown or unseen template = 400; omitted keeps the link) and on `POST /testcases` (`source_template_id`); `GET /runbooks/{runbook_id}/usage` (`sort_by` engagement | created_at | title, `q`); `GET /finding-templates/{template_id}/usage`, `GET /testcase-templates/{template_id}/usage`; library lists take `unused` and `stale`; `GET /{finding-templates|testcase-templates}/{template_id}/revisions[/diff]`, `GET /runbooks/{runbook_id}/revisions[/diff]`; `GET /template-library/attack-coverage`; finding template `default_score_model`, `default_score_inputs`, `default_tag_ids`; `POST /runbooks/{runbook_id}/apply/{engagement_id}` takes `item_ids` (omitted = all, empty or unknown = 400) and `parent_testcase_id` (same engagement, else 400); test cases return `source_runbook_name` and filter by `source_runbook` on `GET /testcases`.
- **Template import / export:** `POST /template-transfer/export` (format `redwire-template-export` version 1), `POST /template-transfer/import/preview`, `POST /template-transfer/import` (one transaction); size cap `TEMPLATE_IMPORT_MAX_BYTES` (16 MB). Duplicates go through each library's normal create endpoint.
- **Template variables:** `POST /engagements/{engagement_id}/template-variables/resolve` (nothing saved; `asset_ids` must belong to the engagement), `GET /template-variables`; unresolved tokens are reported as `unknown` / `unavailable`.
- **MCP tools:** `list_finding_template_revisions`, `list_testcase_template_revisions`, `list_runbook_revisions`, the matching `get_…_revision_diff` tools, `list_finding_template_usage`, `list_testcase_template_usage`, `list_runbook_usage`, `get_finding_template_drift`, `get_testcase_template_drift` (in-app chat: `get_finding_template_drift`).
- **Operators:** `GET /admin/users` takes `online`, `totp_enabled`, `group_id` and sorts by `auth_provider`, `totp_enabled`, `is_active`; `GET /admin/users/summary`; `GET /admin/users/export`; `POST /admin/users/bulk` (≤ 1000 ids; a failed revocation is a 500). URL state uses `op_…` parameters.
- **System status:** `GET /admin/system-status` (`refresh=true` recounts the object store); the TLS check reads nginx over the compose network; `backup.sh` records through `python -m utils.backup_marker` in the backend container.
- **Admin and help links:** `/admin?tab=…&sub=…`; `GET /help/search?q=`; `GET /help/docs/{slug}` returns `sections` with anchors (`/help?doc=user#findings`); `/profile?tab=security`.
- **Sign-ins:** `GET /auth/me/sign-ins`, `POST /auth/me/revoke-sessions` (a revocation that can't be stored fails the request); `GET /auth/sign-in-options` (public, `{password_reset_available, registration_available}`, cached up to 15 s per worker).
- **Automations:** `GET /automations/runs`; the schedule job runs every `AUTOMATION_SCHEDULE_INTERVAL` seconds (default 3600).
- **Calendar feed:** `/api/calendar/feed/<token>.ics`; the token is redacted from nginx and backend request logs.
- **Tags:** `GET /tags?with_usage=true`, `POST /tags/{tag_id}/merge`; a duplicate name is a 409.
- **Intel:** `POST /intel/items/review-status` (≤ 500 ids, all must exist), `POST /intel/items/review-status/by-filter`; `GET /intel/items` takes `review_status` and `feed_id` (`manual` for items not from a feed); feeds carry `last_error`, `last_error_at`; retention is `PUT /intel/settings`; `intel_item_id` on `POST /findings`.
- **Imports:** `import_id` on assets, ports and findings (cleared if the import record is deleted) and as a filter on `GET /findings` / `GET /assets`; `GET /imports/scans/{scan_import_id}/records`, `POST /imports/scans/{scan_import_id}/undo`.
- **Infrastructure:** `GET /infra/summary`; lists take `usage=in_use|idle` and several statuses; `POST /infra/bulk` (≤ 200), `POST /infra/domains/bulk-add`.
- **Plugins:** pages under `/plugins/<slug>` render through `frontend/src/app/plugins/layout.tsx`; `GET /plugins/pages/{slug}` (any signed-in user, no error details), `GET /plugins/health` (`manage_plugins`); manifest settings can set `restart_required: true`; the restart banner clears on every worker.
- **Planning:** phase drags save through `PUT /engagements/{engagement_id}/phases`. The Gantt's conflict entries are built per engagement on demand (≈150,000 entries / ≈152,000 DOM nodes before, ≈1,100 nodes after; conflict computation ~230 ms → ~20 ms per pass, dev build).

## [2.3.0] — 2026-12-14

### Upgrade notes
- **Rebuild the backend image.** Word templates add `docxtpl` (with `docxcompose`, `jinja2`, `babel`) and pin `python-docx` 1.2.0. The deploy script rebuilds; a hand-run `docker compose up` needs `--build`.
- **Four migrations run:** infrastructure domains and assignments, finding close times (backfills `closed_at` for closed findings from their status history, else their last edit), Word templates, and saved views (plus an index on asset identifiers). The deploy's usual database backup is taken first.
- **MTTR numbers change.** They now measure time to close, not time to last edit, so client and engagement MTTR will move.
- **Stats date presets are whole days.** "30 days" now covers today and the 30 days before it.

### Added
- **Draft with AI.** Finding and test case fields, finding and test case templates, report builder and report layout template sections, the runbook template description, and an engagement's description, scope and objectives get a *Draft with AI* button. Once the field has text it reads *Redraft*. It writes the field from the record's other fields and shows a preview; nothing goes in until you choose Insert, Replace or Append, and nothing is saved until the field is. Report sections draw on the engagement's facts, findings and test cases, limited to what you can view. A test case's actual result is never drafted.
- Report builder sections now also offer the editor's Ask AI and Review panel.
- **Domains on the Infrastructure page.** A new Domains tab tracks each domain's registrar, purchase and expiry dates, auto-renew, status (Available, In use, Burned, Expired, Retired), burned date and reason, categorisation and health notes, DNS provider and the servers it points at. The list counts down to expiry (amber under 30 days, red under 14) and filters by status and "expiring soon".
- **Engagement usage history for servers and domains.** Assign a server or domain to an engagement with a purpose and start date, end it when the engagement is done, and see every engagement that used it. The engagement overview has an Infrastructure card listing what's assigned. Assigning a burned domain, or one already used against the same client, asks you to confirm first.
- **Domain expiry alerts.** A daily check notifies everyone with `infra_edit` 30, 14 and 3 days before a domain expires and when it lapses, once each. Lapsed domains are marked Expired unless they auto-renew. The interval is `DOMAIN_EXPIRY_CHECK_INTERVAL`.
- **On-demand DNS check** (Admin › Policies › Infrastructure domains, off by default). Looks up a domain's A, AAAA and CNAME records and says whether they point at its linked servers. It runs only when someone clicks Check now.
- **Automation triggers:** infrastructure assigned to an engagement, domain marked burned, and domain expiring.
- Infrastructure servers, domains and assignments are recorded in the activity log, and a server's type must be one of the configured infrastructure types.
- Global search (`infra:`) and the MCP tools (`list_infra_domains`) cover domains.
- **Client analytics.** A client's page adds a remediation rate (findings closed as fixed ÷ all findings, Withdrawn left out), MTTR per severity and how long open findings have been open (< 30, 30–90, 90–180, > 180 days). Trends gets a *By month* view: findings opened and closed per calendar month and the open backlog at each month end, over a range you pick. A detection coverage chart shows each engagement's test cases by detection outcome with the detection rate. A new **Recurring** tab lists findings that came up in two or more engagements (same template, or the same title once case, punctuation and "(#24)"-style numbering are ignored) with their highest severity, the engagements they appeared in and whether they're still open in the latest one; it only draws on engagements whose findings you can view. Every piece follows the include-sub-clients toggle. API: `GET /clients/{id}/analytics?include_descendants=&from=&to=`.
- **Findings record when they close.** A finding now carries `status_changed_at`, `closed_at` (set when it enters a resolved status, cleared when it's reopened) and `source_template_id` (the template it was created from: send `template_id` on `POST /findings`; the new-finding page does when you use a template). Test cases carry `executed_at`, set when a result is first recorded.
- **Stats by client.** The Stats page has a client picker, and the `/stats/*` endpoints that take `engagement_id` also take `client_id` (that client and its sub-clients; a client you can't see answers 404).

- **Word reports from your own templates.** Reporting has a new *Word Document (.docx)* format built from a Word template: an ordinary .docx with Jinja tags (`{{ f.title }}`, `{%p for f in findings %}`, `{%tr … %}` table rows, `{% cellbg f.severity_color %}`). Markdown fields come out as real Word content (headings, lists, code blocks, tables, links, pasted images scaled to the page) and evidence images are embedded. **Templates → Word Templates** uploads, replaces, downloads and deletes them, marks a default and links them to a client (that client's templates are offered first, newest preselected); a **Starter template** download shows every feature, and a searchable reference lists every variable with copyable snippets. Uploads are checked (no macros, size and zip limits) and test-rendered; templates run sandboxed with time and memory limits. Saving a Word report to the engagement works like the other formats. Managing templates needs `manage_report_layout_templates`, viewing them `template_view`. API: `/report-docx-templates`, and `report_format: "docx"` with an optional `docx_template_id` on report generation. The backend image needs a rebuild (new `docxtpl` dependency).

- **Remediation queue.** The Remediation page opens on a sortable, searchable table of every engagement you can view that has findings: remediation % (fixed ÷ non-excluded, as the client analytics count it), open criticals and highs, pending cleanup items and the oldest open finding's age. Clicking a row opens that engagement as before. API: `GET /remediation/queue` (needs `remediation_view`; rows need `engagement_view` and `finding_view`, the cleanup count `cleanup_view`).
- **Seen before.** An asset's page lists the other engagements where the same host or domain appeared (identifier matched ignoring case and surrounding spaces), with client, dates, whether it was pwned there and its finding count. Only engagements where you hold `asset_view` are listed, with no count of the others. API: `GET /assets/{id}/seen-before`.
- **My queue** widget component and `GET /users/me/queue`: findings waiting for your review, unread mentions, your engagements ending within seven days and, for template curators, submissions to review, each with a count and the first five.
- **Filters on the global Findings, Test Cases and Assets lists.** Each list gets Engagement and Client columns and a filter row: findings by severity, status, category, tag, created date, engagement and client; test cases by result (passed, failed, executed with no result, not run), detection result, category, tag, engagement and client; assets by type, compromised, engagement and client. A client filter includes sub-clients unless *Include sub-clients* is off. Filters live in the URL (shareable, back-button safe) and *Clear filters* resets them. API: `GET /findings`, `/testcases` and `/assets` take repeatable `engagement_id` and `client_id` plus `include_descendants` (default true; a client you can't see answers 404), and rows carry `engagement_name`, `client_id` and `client_name`; `/testcases` `result` is repeatable and adds `no_result` and `not_run`; `/findings` adds `created_before` (inclusive day). Access scoping is unchanged.
- **Numbers open the list they count.** Dashboard, Stats and client-page counts that a list can show exactly link to it with the matching filters. A slice of the dashboard's severity, finding-status or category chart opens the findings list for that value over the chart's 30 days (`/findings?severity=CRITICAL&created_after=…&created_before=…`), keeping the dashboard's engagement. Unscoped numbers link only for users who see every engagement, since only then do the counts and the list cover the same engagements.
- **Saved views.** Save a list's filters, search and sort under a name; pin views to show them as chips above the filters and in the Ctrl-K palette, and rename, update or delete them from the *Views* menu. Views are personal. A saved filter that no longer resolves (a deleted tag) is ignored. API: `/saved-views` (owner only; another user's view is a 404).
- **Stats charts open their lists.** Severity, finding status, category, per-engagement findings, client and operator finding counts open the Findings list; test case coverage by category and blue-team detection open Test Cases; the engagement pipeline, types and clients open Engagements, each over the page's date range and client. The Engagements list gets URL filters for several statuses and types, client (with sub-clients), created date and *Show proposed*, plus saved views; Test Cases gets a created-date filter. API: `GET /engagements` takes repeatable `status` / `type`, `client_id` + `include_descendants` and `created_after` / `created_before`; `GET /testcases` adds `created_before`; `GET /findings` adds repeatable `created_by_id`; `/saved-views` accepts `engagements`; `/stats/engagement-metrics` rows carry `engagement_id` and `client_id`.

### Changed
- **AI Review gives a verdict.** A review opens with an Assessment (Ready, Needs work or Not ready), then lists what's blocking, what's worth fixing, polish, and what to keep. It also checks the field against the record's facts, such as severity and CVSS.
- **The AI writing guidance is RedWire's own.** The vendored GPL-3.0 `yeswehack/claude-kit` skills are gone; the review checklist, field-writing and evidence guidance live in `backend/ai_skills/` under RedWire's Apache-2.0 licence.
- **Stats › Clients groups by client record.** `/stats/client-stats` has one row per client (named from the client, with its `client_id`) instead of one per free-text client name, so renamed clients and differently-spelled names no longer split. Engagements with no client record still group by their client name.

### Fixed
- **Stats › Total Findings "N critical"** counted critical and high findings together. It now counts critical only (the API adds `critical_findings`; `critical_high_findings` is unchanged).
- **Stats › Engagement Pipeline and Top Contributors count the end day.** Their range stopped at the first instant of the end day, unlike the other Stats charts. Stats › Engagements by Client groups by client record, like the Clients tab.
- **The dashboard severity chart counts today.** Its date range stopped at the first instant of the end day, unlike the status and category charts.
- **Calendar metrics.** "Active Engagements" read 0 and completed engagements still counted as ending soon, because the page compared statuses in the wrong case. It now counts planning, in-progress and reporting engagements, as the rest of the app does.
- **Automations: notify a role.** The role list offered "Viewer", which isn't a role, so the rule couldn't be saved. It now lists Admin, Read-only Admin, Team Lead, Operator and Read-only.
- **Imports no longer advertise CSV, XLSX or OpenVAS,** which have no parser. Supported: Nessus, Nmap, Burp, Nuclei, httpx and NetExec.
- **Admin › About** (version, commit, build time) has its tab back.
- **Applying a runbook keeps its ATT&CK techniques.** The created test cases now carry their template's technique mappings, so ATT&CK coverage counts them.
- **Imports re-check duplicates** when you change the target engagement on the preview step.
- **Failed loads say so.** Dashboard widgets, Help, the main lists, Stats and the engagement tabs (except Reporting and the spray tracker) show an error with Retry instead of spinning forever or showing an empty list.
- **Dashboard engagement scope.** With an engagement selected, every built-in chart now follows it, as the scope badge says. Custom-query widgets are labelled "All engagements".
- **MTTR measures time to close, not time to last edit.** Client and engagement MTTR used a finding's last edit time as its close time, so any edit after closing stretched it. It now uses the new `closed_at`. The upgrade backfills `closed_at` for findings that are already closed from their version history (when they last moved into a closed status), falling back to their last edit time where the history doesn't say; `status_changed_at` is backfilled the same way and `executed_at` from each executed test case's last edit.
- **Back returns to the engagement tab you came from.** Records opened from the Vault, Cleanup, Notes, Evidence, ATT&CK, Logs and Overview tabs, and linked records opened from a finding, test case or asset page, now go back to that tab. Several of these went to the all-engagements Findings, Test Cases or Assets list, as did saving an asset edit.

## [2.2.0] — 2026-12-11

### Upgrade notes
- **Duplicate types are merged.** Older installs carry the same type twice in a category: once in different case or punctuation (`EXTERNAL_PENTEST` and `External Pentest`, `Jumpbox` and `JUMPBOX`), or under two names for the same thing (`External Penetration Test` and `External Pentest`, finding `Authentication` and `Authentication Failures`). The upgrade folds each pair into one type and moves engagements, findings, test cases, templates, assets, runbooks and clients onto the kept name. The deploy takes its usual database backup first; the merge can't be undone except by restoring that backup.
- **For API clients:** a few answers changed shape.
  - Semantic errors (a null required field, an id that names nothing, an unknown status) answer 400. An unknown `status` filter on `GET /engagements` answers 422, as on every other list.
  - `GET /engagements/{id}/counts` reports `evidence` instead of `attachments`.
  - `GET /engagements/{id}/note-links` groups are `vault_item` and `cleanup_artifact`.
  - Vault items are `vault_item` everywhere, including activity entries, threads and automation conditions. Stored rows are converted.

### Security
- **HTML report markdown can no longer carry script or remote loads.** Author markdown could attach attributes such as `onerror` to images, and entity-encoded `javascript:` links slipped through; both ran when the client opened the report. Report HTML is now rebuilt from an allowlist. Images must be embedded, and the file pins its one script with a content security policy.

### Added
- **Ctrl-K searches.** The command palette lists the top matches for what you type: findings, test cases, assets, notes, evidence and more, with the same permissions as the search page. Enter opens the top match unless a command matches.
- **Global search covers more:** cleanup artifacts, evidence, threat intel, infrastructure, runbooks and templates. Each has its own keyword (`cleanup:`, `evidence:`, `intel:`, `infra:`, `runbook:`, `template:`).
- **Note version history.** Preview any earlier version of a note and restore it. A restore waits until nobody else has the note open for editing.
- **Interactive HTML report tools for the client:**
  - jump to any finding with `/`;
  - a severity × status matrix;
  - an evidence lightbox with zoom;
  - remediation tracking and retest comparison;
  - a releasable view;
  - WebP evidence thumbnails;
  - an attack graph that zooms, groups scanner findings per asset and reads as text.
- **Report integrity.** Every generated report's SHA-256 goes into the activity log. HTML reports embed a manifest, and with `REPORT_SIGNING_KEY` set they are signed. `scripts/verify_html_report.py` checks a file.
- **Anonymous feature-usage analytics** (Admin › Usage, off by default). It shows which pages and actions teams use, without recording who did what.
- **MCP read tools** for infrastructure, runbooks, evidence, clients, discussions and calendar events.
- Comments can be anchored to a test case's actual result.
- `q` filters calendar events and discussion comments.

### Fixed
- **The HTML report follows the layout, theme and marking**: only the sections the layout lists, in its order and titles. It also prints and works on phones.
- **Category dropdowns no longer show blank** for a record stored with an old spelling such as `EXPLOITATION`. Finding, test case, asset, engagement and template editors all pick from the configured types, and a type that only differs from another in case or punctuation can't be created.
- **Search links** for comments on notes, vault items and cleanup artifacts opened a page that doesn't exist. All search results now open where their notifications do, and evidence opens its own page.
- **Keyboard access:** clickable rows, file drop zones, scheduling-assistant members and saved attack-graph layouts work from the keyboard, and icon-only buttons have labels.
- **Toasts are readable on the light palette.**
- The deleted-engagement audit log pages past 1,000 rows.
- Remediating or reopening a finding refreshes both the finding and the remediation views.
- Report and layout activity entries need `report_view`, and the admin and plugin help guides follow permissions rather than the admin role.
- Scanner imports cut over-long asset types to fit the column instead of failing.
- The scheduling-assistant legend matches its bars under every accent colour.

### Changed
- **Attachments are called Evidence everywhere**, matching the permissions and the API. Old `?tab=attachments` links still open the tab.
- **Consistency pass:**
  - activity entries read "updated vault item" (no underscores), with one set of icons and colours;
  - one required-field marker;
  - configured category colours on templates;
  - primary buttons follow your accent;
  - profile messages are toasts;
  - template editors use the sticky header.
- Permission refusals name the permission that's missing, and every request limit fits its database column.

## [2.1.0] — 2026-12-05

### Security
- **Linking a note to a record needs view of that record.** The ten note link routes (findings, assets, test cases, vault items, cleanup artifacts) only checked that you could edit the note, so you could link or unlink a vault item or test case you couldn't see, and the response showed whether a hidden record existed. They now check the far record like every other link route, and a test fails if a new engagement link route skips the check.

### Added
- **More actions reach the audit trail.** Changing your own password records a *Password changed* security event and changing your own email a *User changed* one (as an admin edit does); self-registration records *Registration*. Generating a report (any format) and setting an engagement's required skills write an activity-log entry.
- **Reporting tab › Attack Graph** is its own sub-tab, shown expanded; the "who's watching" indicator sits in the Report Builder header.
- `GET /upload-limits` returns the evidence, intel attachment and vault file size caps the server enforces.
- `MARKDOWN_IMAGE_MAX_BYTES` (default 10 MiB) sets the cap on images pasted into markdown editors, next to the other upload caps.

### Fixed
- **Engagement tabs switch instantly.** A tab click waited on a full route navigation (~800 ms of the old tab on screen) and six tab bodies faded in over 500 ms; tabs now paint on the first frame, and Back and reload keep the tab.
- **Uploads above the default size are no longer refused in the browser.** Raising `EVIDENCE_MAX_BYTES` (or the intel / vault caps) took effect on the server, but the browser still stopped files at the built-in default; it now asks the server.
- **Live refresh:** the Intelligence page now refreshes when someone else changes an item or a feed brings in new ones, and the engagement Vault tab when a vault item changes.
- **Recent activity on the Overview tab** opened comment entries at a broken finding link; they now open the thread, as the Logs tab does.
- **A failed request nothing else handled now shows an error toast** instead of failing silently. Resolving or deleting a discussion thread reports its own failures.
- **Revoking a service token asks first**, and deleting from the global Findings / Test Cases lists confirms with a toast.
- **Intel attachments get their content type from the file extension**, not the type the browser claimed.
- A wrong two-factor code reads the same everywhere ("Invalid or already-used two-factor authentication code"), and automation / markdown-image refusals name the permission that's missing.

### Changed
- **One date and time format, from your browser's locale** ("Nov 28, 2026, 12:18 AM"); the clock follows your system's 12/24-hour setting. The admin user list shows the date of the last login, not only the time. Security Center logs keep their sortable format with seconds.
- **Lists behave alike.** On the global Findings, Assets and Test Cases lists and the engagement tabs, clicking a row opens the record, row actions live in a ⋮ menu, and empty lists say "No … yet" or "No … match your filters".
- **Finding, asset and test case details look and act the same in the side sheet and on the full page** (one implementation behind both); linked assets are listed by name.
- **One sub-tab size** across the app, and a tighter engagement tab bar with natural-width tabs.
- The custom-field settings offer "Include in generated reports" only for findings (the only entity reports print) and "Show as a column" for every entity except clients.

## [2.0.0] — 2026-12-05

### Upgrade notes
- **Object storage moves from MinIO to SeaweedFS** (Apache-2.0; the `minio/minio` image is no longer published, so a fresh install or an image prune broke storage). **Run `./backup.sh` before deploying.** The first deploy of 2.0.0 adds `S3_ACCESS_KEY` / `S3_SECRET_KEY` to `.env`, copies every MinIO object and every profile photo into SeaweedFS with `backend/migrate_storage.py`, and stops unless each one is present with the same size. Nothing is deleted: the `minio_data` volume and `backend/uploads/profile_photos` stay until you remove them (ADMIN_GUIDE › Moving to SeaweedFS). Backups now hold `seaweedfs.tar.gz` instead of `minio.tar.gz`. A `--rollback` to an older release still finds every file. Settings are renamed `MINIO_*` → `S3_*` (`S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`, `S3_SECURE`).

### Security
- **Settings secrets show no characters.** The AI API key used to read back with its first and last four characters, and plugin secrets with their last four; every stored secret now reads as `••••••••`. Sending that mask back on save keeps the stored value on every settings screen and API: the SMTP update used to save the literal mask over the real password when an API client sent the settings back unchanged.
- **Automation webhook URLs are treated as secrets.** A rule's actions are encrypted at rest under `VAULT_ENCRYPTION_KEY` (existing rules are encrypted at the next startup, and `rotate_encryption_keys.py` covers them). The API shows a webhook only as `https://host/••••` and its header values as `••••`; saving a rule with the masked URL unchanged keeps the stored one, and a masked value that matches nothing saved is refused. Engagement exports that include webhook rules carry the plaintext-secrets warning, and the Security Center flags rules that aren't encrypted.

### Fixed
- **Failures that used to vanish are now logged.** A login that couldn't read the LDAP/SAML settings (and so treated them as off), @mention notifications that failed, evidence and vault files skipped on engagement import, report markdown and PDF outline errors, and storage errors other than "not found" now leave a log line. Broad `except` blocks that stay quiet carry a reason, and a test keeps new ones from swallowing errors silently.
- **Deleting an engagement, finding or test case removes its stored files only once the delete commits.** The objects used to be removed in a separate step after the commit; now they go through the same after-commit queue as evidence deletes.
- **`user.created` plugin event now fires** (it was documented in plugins/README.md but never emitted) when an admin creates a user, someone registers, or LDAP / SAML provisions an account on first login. The payload has `user_id`, `username`, `role`, `auth_provider` and `source`.
- **Date filters include the whole end day.** Every date filter with a date-only end (Stats, the findings-over-time chart, dashboard widget custom ranges and the engagement list's start-date filter) now runs through the end of that day. The findings-over-time chart and the engagement filter still left that day out.
- **Dashboard layout on smaller screens.** A desktop-width window was getting the 4-column grid (the breakpoints were measured on the content area, which excludes the sidebar), and rearranging widgets there saved the squeezed 4-column copy over your full layout. Desktop windows now get the 6-column grid, and narrower ones reflow it without overwriting it (rearranging asks for a wider window).
- **Upcoming Engagements widget** showed each engagement a day early anywhere west of UTC.
- **Shodan plugin:** its routes and its enrichment hook shared no rate-limit or cache state, because the plugin's router loaded its own copy of the plugin's modules. Plugin routers now share their plugin's modules.
- **Edit Engagement › Discard** now resets your unsaved Details, Timeline and Skills changes and keeps you on the page (it used to leave the page), and the save bar's spinner covers a Skills save too.
- **`backup.sh` exit status:** a successful run exited 1, so cron mail or monitoring flagged good backups as failed. Also, `.env` values with trailing spaces after a closing quote no longer make `--restore-db` and `--verify` report a false key mismatch.

### Changed
- **Profile photos are kept in the object store** (they were files under `backend/uploads`), so they are in the store's backups and no longer depend on the bind mount. Photo URLs and the `profile_photo` field are unchanged. Wordlist uploads are staged in a temporary file until imported, as before; `/uploads/wordlists/...` no longer serves anything (no wordlist file outlived its import).
- **Intel attachments download through the backend**, like evidence, so the object store never has to be reachable from the browser. They used to open a presigned storage link, which only worked when `MINIO_EXTERNAL_ENDPOINT` pointed at a published storage port (prod publishes none). **API (breaking):** `GET /intel/items/{id}/attachments/{aid}/url` is now `GET .../download` and returns the file; the unused `GET /evidence/{id}/url` is gone (use `GET /evidence/{id}/download`), and so is the `MINIO_EXTERNAL_ENDPOINT` setting. The storage client now signs with SigV4 explicitly.
- **One loading indicator.** Pages and panels show the same primary-colour spinner (announced to screen readers); the dashboard and stats pages no longer flash the full-screen boot splash while their data loads.
- **Enter submits dialogs.** Pressing Enter in a dialog's text field runs its main button (Save, Create, Export, Next...), as it already did on full pages. Dialogs whose main action deletes or removes something still need a click.
- **UI consistency pass:** the asset side sheet has version history like the finding and test case sheets; finding, asset and test case pages title themselves with a heading; finding and asset names in the global lists are links; clickable rows and cards (engagement list, findings tab, cleanup, attachments, intel, infrastructure, dashboard lists, security center) work from the keyboard; deleting a finding, asset or test case from its page confirms with a toast; unlinking from a test case no longer asks for confirmation, as everywhere else; client, group and role deletes use the standard confirm dialog; "Create Finding" and "New Finding" use the primary button colour instead of red; toasts follow the selected palette; engagement team wording says Team / Member / Engagement Role instead of Personnel / Mission.
- **Activity log covers report layouts and attacker nodes:** creating, editing, importing and deleting a report layout, and adding, editing, removing, connecting or disconnecting an attack-graph attacker node, now appear in the engagement's activity. Saving a graph layout is view state and still isn't logged.
- **Moving an engagement to another client** needs the `manage_clients` permission (or a role that writes every engagement) instead of being admin/team-lead only, and a refused move is now a 403 that says so; it used to be dropped silently while the rest of the save went through. The edit page shows the client read-only to users who can't move it.
- **New Finding / New Asset / New Test Case** buttons (list pages and dashboard quick actions) show only to users who can create one on at least one engagement. `GET /engagements` takes `permission=<engagement permission>` to list just those engagements.
- **Status codes for failed checks on a signed-in request:** a wrong current password on force-change-password, TOTP setup, TOTP disable or recovery-code regeneration is now **400** (was 401), like the profile and API-token step-up checks. A 401 there read as an expired session, so the client refreshed the token and sent the password again. An unknown asset type and an unparseable scanner import are 400 instead of 422 (422 is kept for malformed request bodies).
- **Removed `GET /tags/can-manage`:** the Tags page reads the `manage_tags` permission like every other page.
- **Finding lists are lighter:** `GET /findings` rows leave out impact, technical details, steps to reproduce, mitigations and references (`GET /findings/{id}` still has them), and the query no longer loads those columns.

## [1.9.9] — 2026-12-03

### Added
- **Configurable finding statuses** (Admin → Policies → Finding statuses). Rename, recolour, reorder and add statuses. Each status keeps a fixed key, so renaming one never touches findings, automation rules, dashboard widgets or version history. What a status *does* comes from its roles: initial, outstanding, needs peer review, no self-attest, evidence locked, resolved, fixed, remediation target and excluded. The roles that enforce security controls (peer review, two-person rule, evidence lock) always stay on at least one status. A status holding one of them can't be deleted, and deleting a status that is in use moves its findings to another one (never into a peer-reviewed status). Changes are audit-logged and need `manage_site_settings`.
- **New default statuses and labels:** Draft (OPEN), In Review, Confirmed (VERIFIED), **Reported**, Fix Pending Retest (REMEDIATED), Closed – Fixed (CLOSED), **Risk Accepted** and **Withdrawn**. Reported keeps the evidence lock and the two-person rule. Risk Accepted counts as resolved but not fixed, and shows as "Risk accepted" in the interactive report. Withdrawn findings are left out of reports and dashboard totals.
- **Test case detection result:** record whether the blue team caught each test (Detected, Partially Detected, Not Detected, Not Assessed), separate from whether the attack worked. Set it from the test case page, detail sheet or edit page; the engagement's test case table has a Detection column, filter and sort. Stats show the detection rate (detected ÷ assessed), reports add detection once any test case has a verdict, and automation rules on test case triggers can match on it. Admins rename, recolour, reorder and add results under Admin → Policies → Detection results; each result's *outcome* decides how it counts. Existing test cases start as Not Assessed. API: `GET/POST/PUT/DELETE /detection-results`, `detection_result` on test cases, `?detection=` on `GET /testcases`.
- **Test Case Detection dashboard widget:** a pie chart of detection results in their configured colours (Customize → Add Widget). The custom query builder can group, filter and split test cases by detection result.
- **Archived templates and runbooks:** curators can archive a published finding template, test case template or runbook. It drops out of pickers and the default list (find it under the Archived filter), stays readable so everything made from it keeps working, and can be unarchived. An archived runbook can't be applied; a runbook still using an archived template shows a warning and applies, but can't be re-approved with it.
- **Template workflow settings** (Admin → Policies → Template workflow): rename and recolour Draft / Submitted / Published / Archived, and turn review on or off per library. With review off, the author's Submit publishes straight away.
- **Review notifications:** submitting a template or runbook notifies the library's curators; approving or rejecting it notifies the author (with the reviewer's note). Moving a finding into a status with the new *Notify reviewers* role (In Review by default) notifies the engagement's members who can review it.

### Changed
- **Finding status behaviour follows the configured roles.** The peer-review gate, two-person rule, evidence lock, dashboard and client counts, MTTR, the report's status groups and the "mark as remediated" prompts all read the roles. The status picker, filters, badges and charts show the configured labels and colours in the configured order, and sorting by status follows that order. The AI tools' status list comes from the configured statuses. Engagement transfer keeps a finding's status when the target has it, and otherwise uses the initial status.
- **API:** `findings.status` is a string key validated against `/finding-statuses`, not a fixed enum. New endpoints: `GET/POST /finding-statuses`, `PUT /finding-statuses/{status_key}`, `PUT /finding-statuses/order`, and `DELETE /finding-statuses/{status_key}?move_to=`. The migration (`e4b8d2f6a1c9`) drops the `findingstatus` Postgres type.
- **Frontend data layer:**
  - Pages refresh from live changes through one `useLiveInvalidate` hook, replacing 15 hand-written listeners.
  - Plugins, registration codes and AI status have their own hook files.
  - Asset remediate/reopen is one call.
  - Duplicate hooks and types are merged (`useEngagementTypes` versus the stats hook, `useCheckPassword`, `TemplateStatus`, `LinkedEntity`).
  - File downloads go through `lib/download`, which revokes the object URL after the download starts instead of immediately.
  - The WebSocket base URL is worked out in one place.
  - Two engagement queries that were never refreshed now share `useEngagement`.
- **Audit log:** every action is named `<verb>_<resource>`. Comments log as `created_comment` (was `commented`), finding and engagement uploads as `uploaded_evidence` (was `uploaded`), stats pages as `created_stats_page` / `updated_stats_page` / `deleted_stats_page`, and asset remediation as `remediated_asset` / `unremediated_asset`. A migration renames the existing rows. The activity feed's "Created" filter no longer includes comments and threads.
- **Live updates:** every WebSocket nudge carries `type`, `actor_id` and `actor_username`. `discussion_update` is now `discussion_updated`. Chain-link changes send `chain_links_changed`, including note edits, which sent nothing before.
- **Backend:** background tasks start through `utils/tasks.spawn` / `spawn_thread`, which hold the task and log a failure. Settings read in more than one place (`REDIS_URL`, `DATABASE_URL`, `BACKEND_URL`, `CORS_ORIGINS`, `ADMIN_USERNAME`, `AUTOMATION_EMAIL_DOMAIN_ALLOWLIST`) come from `config.py`. The TOTP seed is read and written through `User.totp_secret_plain`. Errors that were swallowed silently (fail-closed permission checks, Redis claims, logout bookkeeping, report logos) are now logged.
- **API:** timestamps are sent in UTC with a `Z` suffix (`2026-12-01T09:30:00Z`); they had no offset, so a client parsing them with `new Date()` read them as local time. Calendar event times and engagement and phase dates stay as entered, without a zone.
- "x ago" times are worked out the same way everywhere. On the Infrastructure and Intelligence pages and in the admin user list's online status they used to be off by the viewer's UTC offset. Chart dates no longer show the previous day for viewers west of UTC, and follow the browser's locale instead of US English.
- Automation rule events (and the webhook payloads built from them) carry finding severity and status, asset type and cleanup status exactly as stored (`CRITICAL`, `OPEN`, `CLEANED`, ...) instead of lowercased. Rule conditions compare without case, so existing rules match as before.
- The AI assistant's search tool takes `q`, like the list tools.
- **API:** every response that names a user (created, updated, published, remediated, deleted, pinned or granted by) also carries that user's username, full name and profile photo, as findings, assets and test cases already did for their creator.
- A record holding a value outside today's input limits (an imported finding with an empty description, an over-long older text) opens normally; reading it returned a server error.
- **API:** query parameter names line up across the API. `mine_only` is now `mine` (finding / test case templates, runbooks, as on engagements); a date window is `start_date` / `end_date` everywhere (the calendar's `start` / `end` and the activity feed's `date_from` / `date_to` are renamed); `GET /notifications` takes `read_status`, `event_type` and `q` and replaces `GET /notifications/browse`. The old `mine_only`, `unread_only`, `date_from` and `date_to` answer 422 naming the new parameter.
- **API:** `/engagements` and `/calendar/events` take the same `skip` / `limit` / `q` / `sort_by` / `sort_order` parameters as the other lists (calendar events can now be sorted, and an unknown `sort_by` is a 422); `/infra/items` documents its `{items, total}` response and refuses an unknown status filter with 422.
- **API:** a wrong current password or two-factor code when changing your email or password or creating an API token is a 400, as on the login and 2FA screens. It was a 401, which reads as "your session expired".
- Every "you can't do that" answer names the permission it needs (about fifty said only "Insufficient permissions", "Permission denied" or "Access denied").
- An unexpected failure in an AI tool, engagement import, report save or scanner-file parse no longer returns the raw exception text; the response says what failed and the details go to the server log.
- API docs (/docs): every endpoint has a description, the chain links, scoring, changelog and help sections are described, and the permissions endpoints are listed once instead of twice. The custom field section is named `custom-field-definitions` after its URL.
- The Resolve button on a comment shows only with `discussion_edit`, and "Add Finding" on a test case only with `finding_create`, matching what the server allows.
- The template and runbook edit pages, and the admin area, wait for your permissions to load instead of flashing "no permission" first.
- A dashboard widget's custom date range includes its whole end day when the end is a date, accepts `Z`/offset datetimes, and answers a malformed date with a 400 instead of a server error.
- Automation rule conditions suggest the real cleanup statuses (Partially Cleaned, Not Applicable) instead of "Skipped", which no cleanup artifact has.
- Notification links from comments and automation rules go to the same place: a note opens on the Notes tab with that note selected, and test case and asset links carry their engagement.
- Unlinking a vault item or cleanup artifact from a record it isn't linked to answers 404 "Link not found", as the other record types do (it answered 204 and did nothing).
- A note title over 255 characters is refused with a validation error instead of failing to save.
- Linking an infrastructure item, and adding, editing, deleting or sharing its vault items, refreshes other people's open Infrastructure pages, as item edits already did.
- People added to an engagement when it's created get the "added to engagement" notification, as people added later do.
- Editing a skill or an intelligence feed changes only the fields sent, like the other edits: a skill's description can be cleared with `null`, a feed edit no longer needs every field, and a skill moved to a category that doesn't exist is a 404 rather than a server error.
- Deleting someone else's spray campaign needs `vault_delete_any`; `vault_delete` covers your own, as for vault items.
- The engagement activity log and activity feed refuse an engagement you have no permission on (403) instead of answering an empty list.
- Linking or unlinking two records now also needs permission to view the record on the other side (a vault item, test case, cleanup artifact, asset or finding linked from another record's page, and the finding, test case or note an infrastructure or intelligence item is linked to). Without it the request answers that the record wasn't found, the same as for one that doesn't exist. Before, edit permission on one side was enough to link a record you couldn't see.
- The AI assistant's list tools page through long lists: they ask for 50 rows by default (the engagements list used to stop at 25), accept `skip`, `limit` and a search term, and the findings, assets and test cases tools can list across every engagement you can see when no engagement is given.
- The Engagements, Templates, Intelligence, Infrastructure and Notifications pages keep their search, filters, sort order, page and (on Templates and Intelligence) open tab in the address bar, like the Findings, Assets and Test Cases pages already did. Back and forward, a reload and a shared link all show the same view. These pages use the same pager as the others (25, 50 or 100 rows), and the Intelligence and Infrastructure searches wait for a pause in typing before searching.
- Icon-only buttons (delete, edit, close, copy, more actions, pagination, the editor toolbar and the rest) have an accessible name, so screen readers announce what they do. A test keeps new ones labelled.
- Cleanup artifact statuses look the same everywhere: the cleanup tab, the artifact detail, the remediation page and the report preview use one set of colours and labels (Pending was yellow in some places and amber in others, Partially Cleaned orange, blue or yellow).
- Success messages say what happened without "successfully" or "!", and a bare "Deleted" names what was deleted (vault item, infrastructure item, intel item, cleanup artifact, marking profile).
- The MCP server's `/health` reports the RedWire version.
- The admin guide in the in-app help and in `docs/` is one text again (they had drifted), and covers external MCP clients, hiding pages, the Security Center and installing plugins.
- Unused frontend and backend dependencies are removed and the packages the code imports directly are declared.
- Asset type and test case category badges take the colour configured for the type in Admin (they were all grey, because the pages looked colours up by the old fixed names), and a custom type gets its own colour instead of "Other". The type dropdown on the asset page and asset panel lists the configured types and shows the current one.
- Template, test case template and runbook status badges use the same colours on the Templates page and in the template picker.
- Pressing Enter in a text field submits the dialog it's in (new or edited client, custom field, registration code, dashboard widget, personal automation rule, engagement client, quick-created vault item or cleanup artifact, vault item, report template name, marking profile, attachment), unless the save button is disabled.
- **Status definitions are consistent.** A finding counts as *resolved* only when Closed (dashboard "resolved this month" also counted Verified and Remediated; client rollups counted Remediated), and as *fixed* — client MTTR and the built-in Remediation Rate widget — only when Closed. Remediated means the fix is waiting for a retest: in the interactive report it now shows as "In progress" instead of "Remediated". An engagement is *active* in Planning, In Progress or Reporting everywhere (some views counted only Planning and In Progress); the overview's upcoming list includes Scoping and Reporting engagements too. These numbers change.
- The Planning page shows Upcoming (being scoped) and Active (planning to reporting) instead of In Planning and Active (in progress only).
- An engagement's Cleanup tab count includes partially cleaned artifacts, as the dashboard's pending cleanup count does.
- The interactive report colours cleanup statuses (it compared against a status that doesn't exist, so every artifact showed as open).
- Global search suggests the real finding and engagement statuses after `status:` (it offered `active`, `completed` and `archived`); automation rule conditions suggest engagement statuses as well.

### Fixed
- Dashboard and Stats charts left out everything created today: a date-only end date now runs through the end of that day.

## [1.9.8] — 2026-12-01

### Changed
- Bypassing the engagement workflow (changing a COMPLETED engagement, skipping status steps, an author closing or verifying their own finding) is now the grantable `override_engagement_workflow` permission instead of the team-lead role. Admins hold it, and existing installs add it to the Team Leads group on upgrade; grant it to any other group that should have it.
- The **Read-only** global role is now read-only everywhere: a user with it can't create, edit or delete anything, whatever their groups or engagement roles grant. Before, the role changed nothing.
- A client-access grant shows the client and its engagement summaries but no longer lists the client's engagements on the Engagements page; those engagements refused to open anyway. Engagement access comes from being on the team, or from `view_all_engagements`.
- **API (breaking for API-token scripts):** write responses follow one contract.
  - Every DELETE answers `204 No Content` with no body (14 used to answer 200 with assorted bodies).
  - Links between records: `POST /{a}/{id}/{b}/{b_id}` answers 204 and a repeat answers `409 Already linked`, from either side; unlinking answers 204. The vault, cleanup-artifact and test-case sides used to answer 200/201 with a body and accept repeats silently.
  - Intel and infrastructure links take the target in the path: `POST`/`DELETE /intel/items/{id}/links/{entity_type}/{entity_id}` (same for `/infra/items`), replacing `/link` with a JSON body (a DELETE body some proxies drop).
  - Test-case asset links take their ports as a JSON body (`{"port_ids": [...]}`) instead of a JSON string in the query; change the ports of an existing link with `PUT /testcases/{id}/assets/{asset_id}`.
  - Actions that only acknowledge (logout, forgot / reset password, notification read / unread / mark-all / clear-all / preferences, changelog seen, Security Center revoke / disable, apply runbook, seed skills, change own password) answer 204. Disabling 2FA returns only the new `access_token`.
  - Creates answer `201`: evidence uploads, vault file upload, saving a report to an engagement, registration codes, attack-graph layouts / attackers / edges, phase generation.
  - A username or e-mail already in use, and deleting a client that still has child clients, answer `409` instead of 400.
- **API (breaking for API-token scripts):** updates and actions follow one contract.
  - Updates are `PUT` with partial semantics: send only the fields to change. `null` now clears an optional field (a note's content, a rule's description, a skill category's colour, ...); on a required field it is a `400`. Users, registration codes, chain links, cleanup artifacts, evidence, notes and vault items took `PATCH` and now take `PUT`; a field sent as `null` used to be silently ignored on some resources.
  - State changes are explicit `POST` action pairs that can be retried safely, replacing toggles that flipped on every call: automations `/{id}/enable` and `/disable` (was `/toggle`), plugins `/{id}/enable` and `/disable` (was `PUT /toggle` with a body), discussion threads `/resolve` and `/reopen`, comments `/resolve` and the new `/reopen`, finding assets `/assets/{id}/remediate` and `/reopen` (was `PATCH /remediate?remediated=`), notifications `/read` and `/unread` (were `PATCH`), and attack-graph layout `/activate` (was `PUT`).
  - Request bodies are typed, so a bad field is a `422` naming it: the attack-graph layout and attacker routes, a client access grant (`{"user_id"}`, now `204`), an infrastructure vault access grant (`{"user_id", "can_manage"}` in the body instead of the query, now `204`), and applying a runbook (`{"parent_testcase_id"}` in the body instead of the query). An oversized attack-graph layout answers `422` instead of `400`.
- **API (breaking for API-token scripts):** every paged list answers `{"items": [...], "total": n}`.
  - Findings, test cases, vault items, notes, evidence, cleanup artifacts, threads, comments, clients, users, tags, templates, runbooks, notifications, API tokens, scan imports, spray campaigns, registration codes, deleted-engagement logs, engagements and calendar events used to answer a bare array with the total only in the `X-Total-Count` header; automations answered `{rules, total}` and intel items added `limit` / `offset`. `total` counts every match, ignoring paging, and is still mirrored in `X-Total-Count`.
  - One set of parameter names: `skip`, `limit`, `q`, `sort_by`, `sort_order`. The aliases `offset`, `search` and `sort_dir` are retired; on a list they answer `422` naming the replacement rather than being silently ignored. The Security Center traffic and audit-activity lists and the ATT&CK suggestion batches take `skip` (the batch response's `next_offset` is now `next_skip`). An unknown engagements `sort_by` answers `422` like the other lists.
- **API:** version history (findings, test cases, assets) is typed and shared: entries add `changed_by_full_name` and `changed_by_profile_photo`, and a restore answers `{"restored_version": n}` (the `"status": "ok"` key is gone). The history panel shows the full name.
- **API (breaking):** every response names the user who acted the same way: `<role>` (the id) plus `<role>_username`, `<role>_full_name` and `<role>_profile_photo`, each null once the account is deleted. Comments: `author_name` / `author_profile_photo` / `resolver_name` → `created_by_*` / `resolved_by_*`. Activity log, activity feed, notifications, security events and audit activity: `user_id` / `user_name` / `user_profile_photo`, `actor_id` / `actor_name` → `actor` / `actor_*` (activity no longer says "Deleted user"; the UI does). Finding reviews: `reviewer_id` → `reviewer`. Admin API tokens: `username` / `user_full_name` → `owner_*`. Notes gain `updated_by_full_name` / `_profile_photo`; cleanup artifacts `cleaned_by_*`; attack-graph layouts `pinned_by_*`; wordlists `uploaded_by_*`; records with `created_by_*` all carry the full set.
- **API:** every route declares what it answers: JSON routes have a response model (so `/docs` and `/openapi.json` describe every body), file / stream / redirect routes their content type. The models pass an undeclared key through in production rather than drop it; the test suite rejects one, so a handler that drifts from its model fails there.
- **API (breaking):** the remaining acknowledgement bodies are gone. `PUT /dashboard/layout` and `POST /dashboard/layout/reset` answer `{layout, is_default}` like `GET`; `PUT /ai/settings` and `PUT /plugins/{id}/settings` answer the settings; attack-graph layout update / activate / pin answer the layout (with `pinned_by_*`), attacker update the attacker node, and a new attacker edge the whole edge; `POST /clients/reorder` is 204; `POST /intel/feeds/refresh` drops `status`. The remediation summary's `remediated_by_username` and the dashboard's recent-activity `user` become the full `remediated_by_*` / `actor_*` sets, and a per-asset remediate / reopen answer carries `remediated_by_*`.
- **API (breaking):** URLs follow one pattern. Moved: `/attack/engagement/{id}/coverage|suggest|navigator` → `/engagements/{id}/attack/…`; `/skills/skills[/{id}]` → `/skills[/{id}]`; `/plugins/` → `/plugins`; `/admin/permissions/list` → `/admin/permissions`; `/vault/download/{id}` → `/vault/{id}/download`; attack-graph `/attacker[/{id}/edge]` → `/attackers[/{id}/edges]`; finding templates `/templates` → `/finding-templates`; the intel attachment link (JSON, not a file) `/…/attachments/{id}/download` → `/…/attachments/{id}/url`. Retired duplicates: `/engagement-types` and `/client-types` (use `/configurable-types/engagement` and `/configurable-types/client`; client types still need `manage_clients`), `/findings/tags/list` (use `/tags`) and `/findings/{id}/evidence/{eid}/url` (use `/evidence/{eid}/url`).
- **API / MCP:** path parameters name their entity (`{vault_item_id}`, `{cleanup_artifact_id}`, `{infra_item_id}`, `{infra_vault_item_id}`, `{intel_item_id}`, `{category_id}` instead of `{item_id}`, `{artifact_id}`, `{vault_id}`, `{cat_id}`); URLs are unchanged. The MCP tools that take one of these ids take it under the new name (`get_vault_item`, `update_vault_item`, `delete_vault_item`, the cleanup-artifact tools, `get_intel_item`). Response schemas have one name each in `/openapi.json` (no more module-qualified duplicates, `*Out` → `*Response`).
- **API:** a finding review's `status` and a scoring `evaluate` request's `model_id` are length-capped like every other request string.
- **AI assistant:** the in-app chat's tools now call the REST API (in-process, as the user) instead of running their own database queries, so they answer exactly what the API and the MCP server answer that user, with the same permission checks. Their results take the API's shape: lists come as `{items, total}` with a few key fields per row (also for MCP clients), the stats tools return the counts, overview and severity breakdowns the MCP tools already did, and a refused call carries the API's status and message. New `GET /ai/field-examples` serves the editor's "write it like our other findings" examples; `POST /ai/mcp/call-tool` runs tools the same way.

### Fixed
- Users given `view_all_engagements` through a group now see every client, as they already saw every engagement.
- Read-only admins can see submitted finding templates, test case templates and runbooks, a client's access list, and an infrastructure item's vault access list, like the other admin lists.
- Revoking an API token from the Security Center needs `api_token_manage`, the same permission as revoking it from API Tokens.
- Team Leads get `automation_delete` on upgrade; they could create and edit automations but not delete them.
- Asking for the findings, assets or test cases of an engagement you can't see is refused with a message naming the missing permission instead of returning an empty list; pickers and link dialogs no longer make those requests.
- A missing-global-permission refusal names the permission in the same wording as every other refusal.
- The comment box on a thread, the reply box on an anchored comment and the "Add comment" button on selected text only appear with `discussion_create`; without it they ended in a refusal. The command palette offers Admin Settings only to users who can open it.
- Lists that went stale until a reload now refresh: the calendar feed and team availability on live updates, the engagement Overview's recent activity, the Cleanup tab and an open cleanup item after a change, the port filters after editing a port, the average-skills chart after saving your skills, and the template picker after a template change.
- Notification actions (mark read/unread, mark all read, clear, delete), notification preferences, unlinking a finding or asset from a test case, resolving a comment thread and the Security Center posture refresh now show an error when they fail; they used to fail silently.
- The engagement activity log records links made or removed from a finding, asset, note or test case page (before, only the vault and cleanup pages logged them), comment edits, resolves and deletes, port changes on an asset, phase generation and date changes, and withdrawn peer reviews. A deleted thread is logged as a thread, not a comment.
- Changes to clients, infrastructure, intel, automations, tags, dashboard widget definitions, the finding / test case template and runbook libraries, report themes and layout templates, and the skill catalogue now appear in the Security Center's admin audit.
- Creating a finding, or changing a finding's or engagement's status, no longer returns an error after saving when the follow-up notification fails; the save stands and the failure is logged. Asset port selections on a finding, and the default phases created when an engagement leaves Proposed, now save in the same transaction as the change itself.
- Saving the same site setting (LDAP / SAML / SMTP, stats scope, peer review, scoring policy, request-log retention) from two tabs at once no longer fails with a conflict.
- Intel attachments are stored under a generated name instead of the uploader's filename, and download with their original name.
- Password-reset mails, notification mails and SAML redirects use one web address: `FRONTEND_URL`, else `https://$DOMAIN_NAME`. Before, with `FRONTEND_URL` unset, each used a different localhost default.
- Startup, plugin-loading and backfill messages go through the backend log (with its timestamp, level and `LOG_LEVEL` filter) instead of bare console output.
- `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_HOURS`, `MINIO_ENDPOINT`, `MINIO_BUCKET` and `MINIO_SECURE` set in `.env` now take effect in production; the prod compose file used to pin them, overriding `.env`. Defaults are unchanged.
- `.env.example` documents every variable the backend reads (per-file upload caps, report render concurrency, automation and plugin timeouts, Redis and request-log tuning), and lists the ones supplied by compose or scripts.
- The help page's engagement lifecycle diagram shows the real order (Proposed → Scoping → Planning), and the upload-limit note in the README gives the actual per-type defaults.

## [1.9.7] — 2026-11-30

### Fixed
- Opening a finding, asset, test case, evidence item or engagement you aren't allowed to see says so ("You can't view this …") instead of "not found", and the evidence page no longer jumps to a separate Permission Denied page.
- Opening an engagement's edit page waits for your permissions instead of briefly saying you lack permission and sending you back; without engagement_edit it says so in place.
- Intelligence, infrastructure, skills and focus-fit lists no longer show as empty when you lack the permission to see them: those requests aren't sent, and a refusal is no longer retried three times or turned into an empty list. Finding, test case and note pages stop requesting linked intel, infrastructure and comment threads you can't see.
- Signing in with SSO now keeps the session refreshed in the background like a password sign-in; it used to wait for a request to fail first. Changing your password or two-factor settings on the profile page does the same with the new session. A sign-in the server rejects also clears the stored token and the previous user's engagement selection.
- Creating or renaming a configurable type, an engagement type or an infrastructure link no longer reports any failure as "must be unique" / "already exists": only a real duplicate says so. A duplicate group, engagement role, client type or skills import now answers 409 like every other duplicate, not 400.
- Replacing an evidence file (image edit) or stripping its EXIF data keeps the original file if the save fails; the file used to be overwritten before the save, so a failure left the new bytes with the old details.
- Intel feed items whose publish date carries a timezone offset (most RSS feeds, e.g. `+0200`) are stored at the right time; the offset used to be dropped, putting them hours off. The same applies to a manual intel item's published date and to dashboard date ranges sent with an offset.
- Report cover and Markdown report dates use UTC rather than the server's local time zone.
- Uploading or downloading large vault files, reading or stripping EXIF data, exporting an engagement and importing a spray log no longer stall other requests on the same server worker while they run.

## [1.9.6] — 2026-11-30

### Changed
- The backend's informational log lines now reach `docker compose logs backend`: LDAP debug traces (the admin LDAP debug switch did nothing in production before), automation actions, retention pruning and wordlist import progress. Set `LOG_LEVEL` (default `INFO`) in `.env` to change the level.

### Fixed
- `.env.example` documented plugin signature modes that don't exist (`warn`, `enforce`) and a PEM key. The modes are `off`, `preferred` and `required`, and the key is base64 (as `scripts/sign_plugin.py` prints it). `PLUGIN_VERIFY=enforce` used to switch signature checks **off** as an unknown value; `enforce` and `warn` are now accepted as `required` and `preferred`. If you set `enforce`, plugins without a valid signature will now be refused, as you intended.
- The in-app admin help's "Rolling back" section still told you to check out an older tag and rebuild, which leaves the backend restarting in a loop. It now describes `deploy_server.sh --rollback` and `backup.sh --restore-db`, like the admin guide on GitHub.
- Clicking a "New finding" notification opens the finding. It linked to a page that doesn't exist.
- Managing an engagement's team follows **engagement_manage_members**, as the server always required. Manage Team showed to anyone with engagement_edit (saving then failed without manage_members), and someone with manage_members but not engagement_edit or the admin manage_engagement_roles permission saw no roles to pick and couldn't save. Team changes now need only engagement_manage_members, and the role list comes from the engagement (`GET /engagements/{id}/assignable-roles`).
- An engagement's activity log and feed show password-spray entries only to people with vault_view, and scan-import entries only to people with asset_view. They showed to everyone who could view the engagement, with campaign and file names.
- The in-app AI assistant and dashboard widgets show what the rest of the app shows you. Both counted only engagements you're assigned to: someone who can view all engagements got nothing from them, and a member without finding_view still saw finding counts on a dashboard widget. They now follow each record type's view permission.
- Dashboard widgets on the activity log count only the entries you could see in the engagement's activity feed: vault, finding, spray and other record activity needs that record type's view permission, as the feed already required.
- Controls the server would refuse are hidden outside engagements too: New/Edit/Delete/drag on Clients (manage_clients); New Event offers only Out of Office without calendar_create, and Delete shows only where it would work; org automation rules' create, edit, toggle, run and delete (automation_create / _edit / _delete); attachments and unlinking in an intel item (intel_edit, and deleting an attachment now asks first); Import and New Engagement (create_engagement); and a global test case row's Add Sub-Test Case, Edit and Delete.
- Opening a finding's, asset's or test case's edit page without permission to change it now says so instead of showing a form whose Save fails, and `/engagements/new` needs create_engagement. The new finding / asset / test case forms and the scan import say when you lack the create permission on the engagement you picked.
- Personal automation rules work for users without automation_view: the editor's trigger list needed that permission, so it was empty.
- Error messages from inline edits (titles, descriptions, tags, scores, selects) and review comments show the server's reason; a validation error used to appear as "[object Object]". When the server gives no reason, the toast says what failed ("Failed to delete rule") instead of "Request failed with status code 500".
- The engagement Findings tab's status filter offered "False Positive", which no finding can have, and lacked Remediated; remediated findings also showed an unstyled badge there. Finding status lists, labels and colours now come from one place.
- Deleting or revoking now asks first everywhere: registration codes, configurable types, dashboard widgets, skills and skill categories, intel feeds, infrastructure and client access, your own API tokens, chain links, saved attack-graph layouts and attacker nodes, ports on the asset edit page, and "clear all" notifications. Withdrawing your own peer review also asks. The evidence page and the Notifications page use the app's dialog instead of the browser's.
- Deleting an intel item, or a feed and its items, also deletes their attachments' files from storage; they used to stay behind.
- Editing or resolving a discussion thread now needs discussion_edit, and adding evidence to a finding or test case needs evidence_create, for the record's creator too. A creator later moved to a view-only role could still do both. No built-in role loses access: every role that can create these records holds both permissions.
- `%` and `_` typed into global search, the engagements list search, the AI search tool, the Security Center path and flag filters and dashboard widget "contains" filters match themselves; they used to act as wildcards, so a search for `%` matched everything.
- An oversized image pasted into a markdown field is refused as soon as it passes 10 MB, instead of after the whole upload has been read into memory.
- The report layout and report theme editors refuse direct links without manage_report_layout_templates / manage_report_themes, instead of opening an editor whose Save fails; clicking a theme row opens the editor only for those who can change it.

## [1.9.5] — 2026-11-30

### Added
- `rotate_encryption_keys.py --verify` checks that every encrypted value and vault file opens under the current keys, without changing anything. The key-rotation guides now end with it.
- Vault, cleanup, notes, evidence, discussion, spray and scan-import lists accept paging, search and sort parameters and report their total in X-Total-Count (no limit still returns everything).
- The admin and global lists (users, clients, tags, API tokens, registration codes, deleted-engagement logs, automations, security events, notifications, activity logs, intel, infra and finding / test case templates) take the same paging, search and sort parameters and report their total in X-Total-Count. An unknown sort column is a 422. The AI assistant's template tools can now search and page.
- The admin Users tab, API tokens, registration codes and automation rules show 25 rows a page, with the same pager as the other lists, once they grow past that. Their counts and filters still cover every row.

### Changed
- Deleting a large engagement is much faster: the database removes its findings, assets, test cases and their children in one step instead of one row at a time.
- Managing wordlists (upload and delete) now needs the new **wordlist_manage** global permission. Admins have it and no default group does, so team leads can no longer upload or delete wordlists unless a group grants it.
- Findings lists are paged, filtered, sorted and searched on the server, with exact and whole-word matches ranked first; the view (search, filters, sort, page and an open finding) is kept in the URL.
- Test case lists are paged, filtered, sorted and searched on the server; the tree view pages by top-level test case, so a parent and its children stay together.
- The vault, cleanup and attachments tabs, spray campaigns and scan history are paged; their search, sort and filters run on the server, and the vault type counts and cleanup stats count the whole engagement.
- Peer-review, scoring-policy and AI settings can be delegated with the new **manage_site_settings** global permission, plugins with **manage_plugins**, and every user's API tokens with **api_token_manage**; the stats scope mode follows **manage_stats_pages**. Admins hold all of them and read-only admins can still view these pages. A delegated token manager can't mint or revoke tokens for an account that holds more than they do. LDAP, SAML and SMTP settings stay admin-only.
- Team leads no longer get the calendar, other users' skill profiles, the dashboard widgets' vault and notification tables, or every infra vault item from their role; each is now a group permission (**calendar_manage_ooo**, **view_all_skill_profiles**, **view_sensitive_widget_data**, **view_all_infra_vault** and **manage_all_infra_vault** are new). On upgrade, existing team leads are added to a new **Team lead access** group that holds them, so nobody loses access.
- Exporting an engagement now needs the new **export_engagement** global permission and every view permission on that engagement, since the archive includes all of it, vault plaintexts included. Existing team leads get it through the **Team lead access** group. The Export menu item shows only to holders.
- An engagement's tabs show only with the view permission their data needs (vault_view for Vault, finding_view for Findings and ATT&CK, and so on); a link to a hidden tab opens Overview. Overview, Team and Logs are always shown. Plugin tabs are unchanged.
- The admin Users and Security → Accounts lists show an account's actions only where you can act on it: a delegated user or security manager no longer sees Edit, Reset or Disable on accounts above their own access, which the server refused.
- Admin sections you can view but not change (read-only admins, or view-only permission holders) now say so and hide their Save, Create, Edit, Delete and toggle controls, which the server refused; settings stay visible with their fields disabled. Read-only admins can now see plugin settings (secrets stay masked).
- Linking and unlinking an asset, test case or vault item, and adding, editing or removing an asset's ports, now follow the same owner rule as editing the record: on someone else's record you need asset_edit_any / testcase_edit_any / vault_edit_any. Before, the base edit permission was enough, so someone who couldn't edit a colleague's asset could still re-link it or change its ports. Findings, notes and cleanup artifacts already worked this way.
- The seeded **Engagement Lead** role now holds asset_edit_any, asset_delete_any, testcase_edit_any, testcase_delete_any, vault_edit_any and vault_delete_any, like its finding, note and cleanup pairs. Existing deployments get them once on upgrade (unless the role was renamed); an Engagement Lead who isn't a team lead can now edit, delete and re-link a colleague's assets, test cases and vault items.
- **discussion_edit_any** now lets you edit other people's comments; it did nothing before. Authors still need discussion_edit for their own.
- Removed four permissions nothing checked: delete_any_engagement, view_all_analytics, runbook_view and runbook_create (runbooks stay open to every user). They are removed from existing groups and roles on upgrade.
- Downloading a wordlist file directly (`/uploads/wordlists/...`) now needs **wordlist_manage** (read-only admins can still read them), like uploading and deleting; team leads got it from their role before. The app itself never links to these files.

### Fixed
- The engagement tab badges no longer count resources you can't view: someone with only engagement_view saw how many vault items, findings or notes an engagement held.
- Edits made in a shared note or field while your connection was down now reach the other editors when you reconnect; before, they could stay on your screen only. Joining a busy shared document also no longer sends the whole document to every other editor.
- Every open tab no longer receives the full list of signed-in users, with photos, each time someone opens or closes a page. That list was never displayed, and the traffic grew with the square of the number of users online.
- Database downgrades (`migrate.py downgrade`) work again for every revision, down to an empty database; several failed partway. Unused leftover enum types are removed on upgrade.
- Users who can view all engagements now see an engagement's findings, assets and test cases (and find them in search). Those tabs used to come back empty for them unless they were also a member.
- A review comment anchored on a phrase that appears more than once with the same surrounding text now stays on the copy it was left on, instead of moving to the first one.
- Scan imports: Burp findings keep their reference links (they were dropped) and show lists on separate lines; Nessus hosts scanned by name keep that name instead of the IP.
- Report exports: titles, names and other plain-text fields are now escaped in the Markdown export (an HTML tag in a finding title was live markup in the .md file), and finding and test case categories appear as typed instead of title-cased.
- Users who can view all engagements now find engagements and clients by name in search, not just their findings, assets and test cases.
- Importing an Nmap scan from the Assets page now reads it the same way as the scan import: closed|filtered ports are no longer recorded as open, service versions include Nmap's extra info, and the OS match and MAC address appear in the asset description.
- The asset filters (type, scope, scanned, pwned, created by, created after) apply to every asset, not just the page on screen, and the type filter and type badges match the configured asset types.
- A comment's Edit button now shows for exactly who can edit it: team leads see it on other people's comments, and authors without the discussion_edit permission no longer get a button that fails. A thread's Resolve button shows only for its creator, admins, team leads and discussion_edit holders.
- Controls that the server would refuse are hidden in engagements: a row's Link…, Attack Chain and Quick Add items, Add Sub-Test Case, the overview Import button and New Discussion now show only with the permission they need, and attack-chain and attack-graph editing needs engagement_edit. The Link dialog leaves out the kinds you can't view (and never unlinks them), and the Activity filter and Overview counts skip what you can't view instead of failing.
- Linked records now follow their own view permission everywhere. Someone who can view an engagement's findings but not its vault items or test cases no longer sees their names, titles or ids through the attack graph, chain links, a finding's, asset's or test case's linked items, the note and intel/infra link tooltips, the AI chat's stats, or the intel/infra "linked to" lookups. A record's live channel needs that record's view permission, and live activity events no longer carry record names or change details.
- Team leads now see plugin tabs inside engagements (such as ServiceNow CMDB). A tab gated on an engagement permission was checked without the team lead's role bypass, so it showed to members and admins but not to team leads.

## [1.9.4] — 2026-11-27

### Changed
- The frontend runs on Node.js 24 LTS (was 22); rebuild the frontend image when upgrading.
- **Backups no longer include `.env` (the encryption keys).** Keep `VAULT_ENCRYPTION_KEY` / `TOTP_ENCRYPTION_KEY` in your secret store, as the guides advise; `BACKUP_INCLUDE_ENV=1` restores the old behaviour. Backups now record key fingerprints, and restoring a backup with different keys is refused. A weekly restore drill (`backup.sh --verify`, Sundays 04:30) checks the newest backup restores and decrypts, failed runs no longer count toward retention, MinIO is archived stopped for a consistent copy, and `BACKUP_*` settings can live in `.env`.
- The Notes editor now uses the same editor as findings, test cases and assets: the full toolbar with tooltips (lesser-used controls under More), @mentions, pasting a URL over selected text to make a link, and a Saving/Saved indicator. Undo in a shared note now only undoes your own changes.

### Fixed
- **Frontend security updates.** Next.js 15.5.29 (fixes, among others, remote-code-execution and denial-of-service advisories in the image optimizer and Server Actions), axios 1.21.1, TipTap 3.35 / ProseMirror (paste XSS), DOMPurify, zod and PostCSS, plus transitive packages; `npm audit` goes from 31 advisories (1 critical, 14 high) to 2 low.
- **Diagram rendering updated to mermaid 12**, closing its prototype-pollution and CSS-injection advisories; diagrams look slightly different (wider nodes, soft shadow).
- Backend security updates: python-multipart 0.0.34 (form-parsing denial-of-service advisories) and Markdown 3.11.3. Backend and MCP server dependencies are now fully locked, so every build installs the same versions.
- AI chat no longer keeps a database connection open while a reply streams or waits for a tool approval, which could exhaust connections with several chats open and stall database migrations during an upgrade.
- Paging through notifications, activity logs, scan imports and the Security Center no longer repeats some entries and skips others when several share the same time (or, in the activity log sorted by action, the same action).
- Deleting an asset, or an engagement with its assets, now also removes the Shodan and ServiceNow CMDB enrichment data stored for those assets; data left behind by earlier deletes is cleaned up on upgrade.
- The dashboard loads faster: its statistics now take 9 database queries instead of 33 and no longer load every finding and test case of your engagements to count them.
- The ATT&CK matrix now uses the standard severity colours (Medium yellow, Low light blue, Info grey) to match the rest of the app.

## [1.9.3] — 2026-11-24

### Fixed
- **Security Center account actions respect the user-management ceiling.** A delegated security manager could disable or sign out team leads, read-only admins and accounts holding permissions they don't; only admin accounts were protected. It now follows the same rule as admin user management.
- **The engagement activity log hides what you can't open.** Members without a resource's view permission (for example the vault) no longer see its entries' names and change details in the activity log; the activity feed already worked this way. Users with view-all access now see the non-vault entries too.
- **Sign out everywhere also ends sessions started the same second.** Tokens issued earlier in the second a password change, 2FA change or forced sign-out happened could keep working until they expired. Revoked tokens also stay revoked on servers not set to UTC.
- **Automations lists every organisation rule you can open.** Without an admin or team-lead role you only saw the rules you wrote, although you could open and edit the others.
- **Saving with a reference that no longer exists explains what's wrong.** Picking a client type, marking profile or similar that had been deleted meanwhile gave a server error; it now names the field. Listing the same ATT&CK technique twice on a finding or test case no longer fails the save.
- **Renaming a permission group no longer shows an error.** The rename was saved, but the page reported a failure. Group responses also show the actual member count instead of 0.
- **Deleting a user no longer deletes their automation rules and reviews.** Organisation rules they wrote and peer reviews they left are kept, without an author. Their personal rules are still removed.
- **Linking reports failures.** If some links in the link dialog couldn't be saved, it showed a success message and closed. It now shows an error with the reason and stays open.
- **Sessions stay signed in with short token lifetimes.** If `ACCESS_TOKEN_EXPIRE_MINUTES` was set below 28 minutes, the background refresh came too late and requests briefly failed and were retried. It now refreshes shortly before the actual expiry.
- The sign-in and registration pages show the installed version instead of a fixed "v2.0".
- **Copy buttons tell you when copying fails.** Copying a temporary password, API token, recovery codes or similar showed "copied" even if the browser blocked it. It now shows an error instead.
- **Muting an event in the app actually quiets it.** With an event's *Site* notifications turned off, new ones still raised the unread badge; they're now stored as read and only appear in the history.
- **Engagements without a start date no longer show 12/31/1969** or crowd the top of the engagements list; they show a dash and sort last.
- **Email and 2FA changes always end API tokens.** If session revocation failed partway, an email change or 2FA enable/disable could leave the account's API tokens working. They're now ended together with the change.
- **One asset per host in an engagement.** Adding an asset whose identifier (IP, hostname, URL) already exists in the engagement, in any letter case, now says so instead of creating a duplicate, and password-spray imports match existing assets regardless of case. Existing duplicates are merged into the oldest one when you upgrade.
- Leaving a new finding, asset or test case, the runbook builder, or the report layout / theme editors with unsaved changes now asks first, like the edit pages.
- Engagement status menus (list filter, new engagement, status control) list Scoping before Planning, matching the lifecycle.
- Engagement members without the note_view permission no longer see linked notes' titles in the findings / test case / asset / vault / cleanup tables.
- Engagement statuses use one colour palette everywhere (the planning page's): the engagements list, status control, dashboard widgets, stats charts and remediation previously used a different mix.
- Engagement phases now follow changes to the engagement's dates (including dates added after creation), unless a phase's dates were adjusted by hand.
- Attack-chain links that would make a loop through three or more items are refused, not just direct back-links.
- Scan imports (Nessus, Burp, Nuclei) keep each host's evidence — port or location and the scanner's output — in the merged finding's technical details, instead of only the first host's.
- Deleting someone else's draft template or runbook follows the manage / runbook_delete permission instead of the admin role, and the templates page offers Delete on the same terms.
- Hash lookup recognises LM:NT pairs and pwdump / secretsdump lines (user:rid:LM:NT:::) and looks up the NT hash, instead of reporting an unrecognised format.
- Saving a finding, test case, asset or engagement with a blank required field (title, name, identifier, start date) stops with a message instead of saving a whitespace title or failing with a validation error.
- Scoring a finding with malformed calculator inputs (a non-text CVSS value, NaN / infinite / out-of-range DREAD or OWASP numbers) is rejected with a clear error instead of failing or storing an invalid score.

## [1.9.2] — 2026-11-22

### Changed
- **Responses load only the links they show.** The 35 `lazy="selectin"` relationships on findings, assets, test cases, vault items, cleanup artifacts, notes, intel/infra items, spray campaigns and runbook items chained into each other: one finding loaded its assets, every asset's ports, findings, test cases, vault items (decrypting them) and cleanup items, and so on. They are now `lazy="raise"` (an unloaded relationship is an error, not a hidden query), and each response loads one level from a shared set in `models/loaders.py` (`options("FINDING")`, `load(db, Model, id)` after a create or update). On dev data one finding went from 11 statements / 94 objects to 7 / 8, and an engagement's findings from 35 / 171 to 7 / 71. Spray campaigns no longer load every result row unless the endpoint asks for them.
- `User.recovery_codes_remaining` is a count subquery on the user row instead of loading every recovery code on each authenticated request.

- **One AI tool registry.** The MCP server's 50 tools and the in-app chat's tools were separate hand-kept lists (plus a third static list behind `/ai/mcp/tools`). They now come from `backend/utils/ai_tool_registry.py`: each entry carries the tool's schema and the API route it calls. The MCP server reads it from `GET /ai/tool-registry` and dispatches generically (its enum mirrors and per-tool branches are gone; the write gate, UUID/pattern checks, vault redaction and untrusted-data wrapper stay in the MCP server). `tests/test_ai_tool_registry.py` checks every entry against the real routes and request schemas.
- **One report document behind every format.** `utils/report_content.py` builds what a report says (finding and test-case order, `F01`/`T1` ids, fields and labels, statuses, custom fields, evidence, and each portion's effective mark plus the banner); the PDF, Markdown and interactive HTML renderers keep their own layout and render from it.
- **Markdown reports are marked.** With a marking profile they open and close with the banner, carry portion marks on section, finding, test-case and cleanup headings (and a mark column in their tables), and end with the distribution statement. Findings are headed by their report id (`F01: ...`) as in the PDF and HTML reports, and test cases get detail entries, not only a table row.
- The interactive HTML report shows report-visible custom fields and the portion marks of test cases, cleanup items and evidence.
- **Deploys wait for health and can roll back.** The backend, frontend and MCP server have healthchecks; `deploy_server.sh` starts the stack with `docker compose up -d --wait` instead of a fixed `sleep 15`, and stops with the failing service's logs if one doesn't come up. Each deploy that starts from a healthy install keeps a rollback point (the running images tagged `:previous`, plus its pre-deploy database snapshot), and `./deploy_server.sh --rollback` restores both after saving a dump of the current database.
- `backup.sh --restore-db <dump>` replaces the database safely: it stops the app containers, recreates the database empty and restores into it.
- CI typechecks and lints the frontend and builds the backend, frontend and MCP server images (`.github/workflows/frontend.yml`, `images.yml`).

### Fixed
- Cleanup items in generated reports now get their linked finding (the report loaded only their assets).
- AI tool schemas that didn't match the API, found by the new registry test: `create_testcase` / `create_testcase_template` didn't require `category` and `description` (calls without them 422'd); `create_asset` / `update_asset` offered `os`, the vault tools `url` and `notes` (the field is `note`), the finding-template tools `severity`, and `update_testcase` `status` / `result` (it's `actual_result`, `is_executed`, `is_successful`) — none of which the API takes, so they were dropped silently.
- The in-app chat's `list_notes` tool was advertised but had no executor ("Unknown tool"); its system prompt also promised vault, cleanup and template tools it doesn't have.
- A zip deploy extracted a new `deploy_server.sh` over the copy that was running, and bash went on reading the new file mid-run. The script is now one function, read whole before it starts.
- The restore command printed after the pre-deploy snapshot (`pg_restore --clean` over the live database) left the newer release's tables behind, and the backend crash-looped re-running the migrations that created them. The documented rollback (check out the old tag and rebuild) crash-looped as well, because the old backend didn't know the database's revision.
- Changes to nginx's config weren't applied by a redeploy (`up -d` leaves an unchanged container running); nginx is now recreated on each deploy.
- Certbot had no restart policy, so a crash or reboot stopped certificate renewal.
- PDF and Markdown reports left out a finding's Technical Details (only the HTML report showed them).
- A sub-test's display id in the PDF attack graph and the HTML report came from list order, so a child could be numbered before its parent; ids now follow the test-case tree the PDF lists.
- A scan or asset import that named the same host twice (Burp vhosts on one IP, a host repeated in an nmap run) or listed a port twice failed with a server error and imported nothing. Repeated hosts now merge and repeated ports are added once.
- Opening a note recorded you as its last editor (and bumped its modified time) even if you changed nothing, and every keystroke, yours or a co-editor's, made each open editor send the whole note to the server. Notes are now saved after a pause in your own typing (and when you leave the page), and a save that changes nothing is ignored.
- Changing only a finding's custom fields on its edit page didn't count as an edit: Save stayed disabled and leaving the page didn't warn about unsaved changes.
- The AI settings form showed defaults for the context budget, recent turns kept and compaction threshold (the settings endpoint didn't return them), so saving the form reset them. A stored "keep recent turns" of 0 also compacted away the turn being answered; it's at least 1.
- PDF reports in a theme set to Times Roman failed to generate (bold text asked ReportLab for "Times-Roman-Bold", which doesn't exist). Theme fonts are now limited to the three the editor offers.
- JSON + attachments exports were named after the last evidence file instead of the engagement, and two evidence files with the same name overwrote each other in the archive. Each file is now prefixed with the start of its evidence id (the JSON's `attachment_path` matches).
- A password reset turned 2FA off but left the account's recovery codes, and turning 2FA back on added new codes without removing the old ones, so codes from before the reset worked again. Both now remove the earlier codes.
- The authentication settings page showed the first and last four characters of the LDAP bind password; it's now fully masked.
- The only active admin could change their own role or deactivate their account, leaving the install with no admin. That's now refused until another user is an admin.
- Changing a user's email to one another account already has returned a server error instead of saying so (409). An admin's change to a user's email is now recorded in the security events log, as role and active-status changes are.
- A note could be overwritten with an empty one: when the server asked for the note's text to save, it could ask a browser that had just opened the note and hadn't loaded it yet, and a slow load let you type into the empty editor. The server now asks whoever made the last edit, and the editor accepts typing and saves only once the note has loaded.
- Renaming a client left the old name on its engagements (in search, reports, the calendar and stats). Renames now carry over, and upgrading fixes engagements of clients renamed before.
- Comparing engagements showed zero findings for an engagement with no client, and refused engagements a user could open through the "view all engagements" permission.
- A 2FA secret that could no longer be decrypted (after an encryption key change) made login and the 2FA settings fail with a server error; the code is now just rejected as invalid.
- An API token expiry given with a UTC offset (`+05:00`) had the offset dropped, so the token expired that many hours late (or early).
- Setting `REFRESH_TOKEN_EXPIRE_HOURS` above 24 still ended sessions after a day: the refresh cookie's own lifetime was fixed at 24 hours.
- NetExec scan imports didn't record the command line that produced them.
- Updating an engagement with `tag_ids: null` (documented as "leave the tags alone") removed all its tags.
- A vault file could be changed to another item type, after which it couldn't be downloaded, and other items could be changed into files with no file attached.
- Re-importing a scan didn't link an existing finding to hosts it was newly found on, didn't update a known port's state, service or version, and didn't mark existing hosts as scanned.
- Filtering assets by port, service or version multiplied each asset's open-discussion count by its number of matching ports.
- Sorting the assets table by "Created by" or by discussions sorted by creation date instead.
- Spray imports from NetExec logs turned informational lines such as `Domain: lab.local` into credential attempts (and "successful" ones into vault entries), cut passwords at the first space, recorded an empty password as unknown, and skipped lines whose target was a hostname or IPv6 address.
- Phase health on the planning page and the engagement edit page treated Planning as coming before Scoping, so an engagement still in Scoping showed its Planning phase as complete. The edit page's status list is in lifecycle order and includes Proposed.
- Generate on the Reports page built the report and then did nothing with it; it now downloads.
- The New Finding page had a Status picker that did nothing (findings always start Open); it's removed.
- The AI assistant panel could drop words from a streamed answer where a network read ended mid-line.
- Ticking "always allow" for a tool in the AI chat didn't apply to further calls in the same answer.
- Calendar auto-assign suggestions listed the names and clients of every engagement a suggested user was on, including ones the caller isn't on; they're now limited the same way as team availability. Completed engagements no longer count towards a user's load.
- **Security:** an engagement member allowed to edit only their own findings could add and remove test case, vault item and cleanup links on other people's findings. These links now need permission to edit any finding.
- **Security:** the AI provider API key was stored unencrypted in the database (the "encrypted" flag only hid it in API responses). AI settings are now encrypted at rest like the other secrets; existing values are encrypted on first startup after upgrading, and key rotation covers them.
- Installs from a git clone never got the daily backup job (the deploy script looked for `backup.sh` only in the install root), and installing it by hand with `scripts/backup.sh --install-cron` wrote a path that doesn't exist into the cron job.
- The deploy script aborted when `.env` had an inline comment, a value with spaces or a `$` in a value; it now reads `.env` the way Docker Compose does.
- If a deploy that generated new encryption keys failed before re-keying existing data, running it again skipped the re-key and left vault and 2FA data unreadable. The pending re-key is now remembered until it succeeds.
- The temporary self-signed certificate expired after one day (on-prem installs keep it), and its presence made the first Let's Encrypt request fail. It now lasts 825 days, is renewed by the deploy script when close to expiry, and is moved aside for the Let's Encrypt request.
- Requests that got a 401 while the background token refresh was running (or while a failed refresh was in flight) never finished, leaving the page stuck loading.
- Live updates and shared notes reconnected every two seconds forever when the server refused the connection, and stopped trying after a few minutes during a real outage. They now stop on a refusal, keep retrying through outages, and reconnect as soon as the network or tab comes back.
- Deleting a finding, test case, asset, note or engagement left its edit history in the database. It is now deleted with it, and an upgrade migration removes the history already left behind.
- On new installs the built-in finding and test case templates were drafts visible only to the first admin. They are now published, and the upgrade publishes the ones already seeded as drafts.
- Global search: lowercase "and", "or" and "not" were treated as operators; `engagement:` and `client:` filters, bare scopes like `vault:` (and the page's quick filters built on them) did nothing; `NOT` hid every result with an empty field; and relevance only reordered the most recent results. All work as documented now.
- Deleting a test case template silently removed it from every runbook that used it. Templates in use can't be deleted now; the error names the runbooks.
- Dashboard: the "Last 7d vs Prior 7d" widget compared against a fixed week from when the server was first started; time-series widgets showed the oldest dates instead of the newest when there were more than fit; and labels read "Severity.CRITICAL" instead of "CRITICAL".
- Live notifications were pushed before they were saved, so the notification list and unread badge could refresh without the new one, and a notification whose action then failed was still pushed and emailed. The push and email now wait until it is saved.
- LDAP users whose directory entry has no email address were created with the email "[]", and after the first one, further such users couldn't sign in. They now get a `<username>@ldap.local` address.
- Plugin tabs on the engagement page that require an engagement permission (such as the ServiceNow CMDB tab) were only shown to admins. Members with that permission on the engagement now see them.
- Enabling a plugin that was disabled when the backend started showed it as active, but its pages returned "not found" until a restart. The admin page now says a restart is required, and the plugin's menu items and tabs stay hidden until then.
- **Security:** a role manager whose only access was "view all engagements" could add vault access to engagement roles, though view-all itself never grants the vault; and couldn't add note or cleanup viewing, which it does grant. The limit now matches what view-all grants.
- HTML reports showed code with `&lt;` in place of `<` and dropped blockquotes, and markdown exports deleted any text written in angle brackets (`<username>`, `List<String>`, code like `cat <file>`). Both now keep the text as written, and raw HTML in a finding still can't run in either.
- PDF reports italicised text between underscores inside identifiers and paths (`xp_cmdshell via sp_configure`, `2 * 3 * 4`, `~/.ssh … ~/.bashrc`) and showed the editor's escaped underscores as backslashes. Emphasis now only applies where markdown would put it.
- A test case or cleanup item with a field longer than a page (long steps, a big code block) made PDF generation fail outright, and those fields were cut at 3,000 characters. They now continue onto the next page, untruncated.
- A report item marked with a classification level the report's marking profile doesn't define (e.g. marked under IC/DoD, report run under TLP) was left out of the banner roll-up, so the banner could understate the document or be missing, and BLOCK enforcement didn't catch it. Such levels now always raise the banner, and BLOCK/WARN flag them.
- JSON/ZIP exports of a marked engagement had no classification on any item and no banner. Each exported item now has its effective classification and portion mark, and the export carries the document banner and distribution statement.
- Interactive HTML reports shipped sample content from the template design: a fake "Meridian Financial" scope and methodology page, made-up remediation numbers and a sample timeline on the overview, and wrong sidebar counts. Every page now shows only the engagement's own data. Scope & Method shows the engagement's scope, objectives and the layout's text sections (which this format previously left out). Non-image evidence is listed instead of dropped, captions no longer show `&amp;`, and `·`/`–` display correctly when the file is opened from disk.
- The "chain, in words" list in interactive HTML reports showed blank step numbers, bare IDs and no notes. Each step now reads "source → target" with names, the operator's note, and a link to the finding.
- Generating a report while the layout builder had unsaved changes produced a report without them. Generate now offers to save the changes first.
- Editing a note's title and switching to another note (or leaving the page) within a second or two lost the edit, and another user's update could overwrite a title you were typing. Both are fixed.
- API tokens (admin and profile), authentication settings, engagement export and AI chat failed once your session's access token expired instead of refreshing it, and revoking an API token could report success when the server refused. They now refresh like the rest of the app and show real errors.
- Automation rules on "Evidence Uploaded" only fired for test case uploads, not for evidence added to findings or engagements. They now fire for all three.
- **Security:** a user who was deactivated, or removed from an engagement, kept receiving that engagement's live updates (and their notification feed) until they closed the tab. Open connections now re-check access every 15 seconds and are closed once it's gone.
- In timezones away from UTC, calendar views missed events near the edges of the range shown, such as an early-morning event in US Pacific time missing from its own day. Views now query in the same local time the events are entered in.
- A collaborator joining a note that others were already editing could, after a brief Redis hiccup or on a room left open for over a day, load a second copy of the note's text into it. Each server worker now re-publishes its open connections every 10 seconds.
- One collaborator with a stalled connection (e.g. a sleeping laptop) could delay live updates for everyone on the same engagement, and slow down the save that triggered them. Updates now go out to everyone at once, and a connection that doesn't accept one within 5 seconds is dropped so it reconnects.
- Long AI-assistant chats re-summarized the whole earlier conversation on every new message once they reached the context limit, so each message cost more as the chat went on. Compaction now builds on the previous summary, and a failed summary is retried instead of being reused for an hour.
- Exporting an engagement silently left out any evidence or vault file that couldn't be read from storage, and importing silently dropped rows whose file was missing from the archive. Both now warn, and the export manifest lists the missing files.
- "Strip EXIF" on evidence lowered JPEG quality, made phone photos display sideways, reduced animated images to their first frame, and removed the capture date it was documented to keep. It now removes only identifying metadata (GPS, camera, etc.) and leaves the image itself as it was.
- AI ATT&CK auto-suggest on a large engagement could run past the server's timeout and lose every suggestion it had made. It now works through items one request at a time and shows its progress.
- The ATT&CK Navigator export left out techniques mapped only on test cases. They're now included, shown in green as "Tested, no finding".
- Some Burp Suite XML exports were sent to the Nmap parser on import and imported nothing. The format is now detected from the file's real root element, and an XML file of an unsupported format gets a clear error.
- Opening and saving a dashboard widget grouped by two columns (such as the Severity × Status heatmap) in the widget editor dropped the second column and broke the widget. The editor now keeps it.
- On an attack graph with a pinned layout, every node added after pinning was drawn in the same top-left spot, on top of each other. New nodes are now placed beside the nodes they connect to.
- "Remediate all assets" on a finding could un-remediate an asset a colleague had just marked remediated, and so could ticking a checkbox on a page that wasn't up to date. Both now set the state you chose instead of flipping it.
- Deleting a test case left its evidence behind as unattached engagement evidence. It's now deleted with the test case, as a finding's evidence is; evidence that's also on a finding stays with the finding.
- Built-in defaults an admin deleted (tags, types, templates, groups, engagement roles) came back after every server restart. Each default is now created only once, and a problem in one kind of default no longer stops the others from being set up.
- With an LDAP CA certificate configured, every LDAP login left a certificate file behind in the server's temp directory. The certificate is now passed in memory.
- Logging out with an API token, or with a malformed token, returned a server error. It now succeeds (an API token isn't revoked by logout).
- Threat-intel feed entries without a link were added again on every refresh, and feeds published as a plain JSON list never loaded. Both are fixed, and the intel list loads faster.
- The Shodan plugin's "Rate limit (per minute)" setting had no effect. It's now enforced, and manual lookups reuse recently fetched results instead of spending API quota again.
- SAML sign-in and SP metadata failed with a server error when the SP entity ID was left blank. A blank ID now defaults to the metadata URL, and a broken SAML setup returns a clear "not configured" message.
- Changing a calculator-scored finding's severity or CVSS by hand kept the old calculator inputs, which no longer matched the score. The finding now counts as manually scored.
- Clearing an engagement's name through the API saved it as blank and returned a server error, and clearing its client returned a server error. A blank name is now rejected, and a cleared client unlinks the client.
- Editing, replacing or deleting evidence that wasn't tied to an engagement returned a server error even though the change was saved, and the change was missing from the activity log. It now succeeds and is logged.
- A cleanup artifact created as Cleaned didn't record who cleaned it or when, and one moved back out of Cleaned still showed it as cleaned. Both now follow the status.
- Unpublishing a template or runbook created by someone else hid it from every manager. It now goes back to the review queue instead.
- Attack graph: an attacker's link to an item that was later deleted kept showing as a link to nothing. Such links are now removed.
- Deleting a password wordlist while it was still importing left part of the list behind. The import now stops and removes what it added.
- Scan imports: Nuclei no longer stores the CVSS score as the vector, keeps every port seen for a host, and handles IPv6 hosts; Nmap ports reported as closed|filtered no longer import as open; an httpx line with an invalid port no longer fails the import; and asset CSVs saved by Excel (Windows-1252) import instead of failing.
- The attack-chain panel showed executed test cases that had no result yet as "Fail". They now show as "Executed".
- Attack graph: saved layouts pinned by a since-deleted user disappeared from the layout list. They're listed again.
- Previewing the same password-spray log more than once saved a new copy to the vault each time. It's now saved once, and oversized spray logs are refused.
- Users without calendar edit permission could add their own out-of-office entry but not change it. They can now edit their own.
- An automation rule that still listed a deleted user could stop its notifications from reaching anyone. Deleted and deactivated users are now skipped.
- Clearing a discussion thread's title through the API returned a server error. It's now rejected with a clear message.
- Discussions: an edited comment now updates for everyone viewing the thread, and plugins subscribed to thread and comment events now receive them.
- Restoring an earlier version was blocked when someone was only viewing the record, yet allowed while the same user had it open for editing in another tab (which would then save the old text back). Viewers no longer block it, and the other tab does.
- Live co-editing: when a collaborator's connection dropped abruptly, their cursor could stay on screen and the next auto-save could be lost. A dropped connection is now cleaned up like a normal disconnect.
- Email: leaving the SMTP port blank broke sending and the SMTP settings page, and port 465 with TLS turned off hung until it timed out. A blank port now means 587, and port 465 always uses TLS.
- Statistics: operators with no findings in the chosen date range disappeared from the operator table, evidence not attached to a finding wasn't counted, average CVSS included non-CVSS risk ratings, and calendar team utilisation counted read-only accounts. All fixed.
- MCP server: the AI chat tool failed on some model responses and returned an empty answer when the AI provider reported an error; it now returns the answer or the error. Sessions whose token was revoked now say so.
- Text longer than a field allows now gets a clear "too long" error instead of a server error, and an evidence upload with an over-long description no longer leaves the uploaded file behind.
- Security: passwords set through a password reset, by an administrator creating a user, or at a forced password change are now held to the same 72-byte limit as other passwords (beyond it, the extra characters didn't count).
- Database migrations failed when the database password contained a "%" character. They now run.
- Report layout templates silently discarded classification and page-break settings sent for their sections. They're now refused, since templates don't store them.
- Deleting an engagement left behind the stored files of older evidence that was linked only to one of its findings or test cases. Those files are now removed too.
- Docs: development migration commands now target the development setup, and the plugin install steps now work on a production install.
- SAML sign-in could fail with "request too large" for identity providers that send many attributes or groups. The sign-in callback now accepts larger responses.
- Docs: the MCP server isn't reachable from outside on a default production install. The Admin Guide now says so and explains how to opt in.
- Test pipeline: a storage service that fails to start now fails the run immediately, with its logs.
- A brief backend outage (for example during an update) logged everyone out. The app now waits and reconnects, and signs you out only if the session is actually rejected.
- Several screens (counts, stats, the attack graph, linked items, user pickers) showed stale data after an edit until the page was reloaded. They now refresh.
- In shared editing, collaborators who weren't typing kept disappearing from and reappearing in the presence list. They now stay listed while connected.
- The weak-password warning for infrastructure credentials checked every keystroke and kept each partial password in browser memory. It now checks once you stop typing and keeps nothing.
- Signing in as a different user in one browser tab left other open tabs showing the first user while acting as the second. Those tabs now reload as the new user.
- If the engagement selected in the header was deleted or you lost access to it, it stayed selected and the dashboard kept trying to load it. It's now cleared.
- Logging out on a slow connection could leave the session valid on the server. Logout now waits (up to 3 seconds) for the server to end the session.
- Opening an engagement no longer sends a request whose result was never used.
- The evidence page showed edit and delete buttons to users who weren't allowed to use them. It now shows only the actions you can take.
- Users with limited admin access waited on a loading screen in the admin console and it kept making failed requests in the background. It now loads straight away.
- Signing in with SSO and two-factor authentication didn't accept recovery codes. It now does, like the regular sign-in.
- The engagement status control in the page header now appears for everyone allowed to change the status, shows proposed engagements correctly, and explains failures.
- After saving a test case opened from an engagement, Back now returns to that engagement instead of the general test case list.
- AI assistant: error messages are no longer fed back to the model as part of the conversation, a reply can be stopped, and a failed approval now says so.
- Attack graph: nodes you moved no longer jump back when the graph refreshes (e.g. after adding an attacker) or when switching to fullscreen.
- Filtering test cases now shows matching test cases nested under collapsed parents.
- Version history showed wrong relative times ("just now" for hours, or hours off) outside the UTC timezone. Fixed.
- Outside UTC, some dates showed or filtered a day off (scheduling date range, dashboard chart labels, "created after" filters). Fixed.
- Retrying a partly failed evidence upload no longer uploads a second copy of a file that had already succeeded when two files shared a name.
- Images pasted or dropped into an editor could land in the wrong place (even mid-word) if you kept typing during the upload, and were sometimes reported as failed when they hadn't. Fixed.

### Removed
- One-off scripts in `backend/` that were never part of the app and could damage a live install if run: `seed_rbac.py` (`create_all` outside Alembic), `seed_skills.py` (wiped user skills), `seed_test_data.py`, `manual_migrate.py`, `run_migrations.py`, `check_models.py`, `check_tables.py`, `db_diag.py`, `inspect_schema.py`. Default data is seeded at startup; use `migrate.py` for migrations.

## [1.9.1] — 2026-11-16

### Added
- **Sign-in returns you to the page you wanted.** Opening a link while
  signed out, or having your session expire mid-use, now sends you to the
  login page with that page remembered, and you land on it after signing in
  (password, two-factor or SSO) instead of on the dashboard. Only pages
  inside RedWire are accepted as a return target. Signing out on purpose
  still starts you at the dashboard next time.

### Fixed
- **Encryption-key rotation no longer loses data.** `rotate_encryption_keys.py`
  now also re-encrypts auth settings (LDAP / SMTP / SAML secrets), plugin
  settings and spray-result usernames, which it used to skip, leaving them
  unreadable after a rotation. A value encrypted under neither the old nor the
  new key (a wrong old key) is no longer encrypted a second time, which made it
  unrecoverable: a read-only first pass finds such values and stops the run
  before anything is written (`--allow-undecryptable` re-keys the rest and
  leaves them as they are). The rotation steps in the admin guide, the in-app
  help and SECURITY.md named a variable the script never read; they now give
  the real procedure, including stopping the backend and recreating it
  (`docker compose up -d backend`, since `restart` keeps the old `.env`).
- **The AI assistant can no longer read vault secrets.** Every `*_id` tool
  argument must now be a UUID; the vault and cleanup tools' `item_id` /
  `artifact_id` weren't checked, so a crafted id could reach the vault reveal
  endpoint. Viewing, creating or updating a vault item through the assistant
  now hides the username, password and note, as listing already did.
- **Vault: an edited credential no longer shows its old value.** After an
  edit (yours, or another user's once the list refreshes) the revealed,
  copied and edit-form values are fetched fresh instead of served from the
  page's cache.
- **Report layouts: saving no longer overwrites co-editors.** Saving a
  layout's sections now checks it hasn't changed since you opened it. If
  someone else saved in the meantime you're told, and offered their version,
  instead of overwriting their text and deleting the sections they added
  (with those sections' review threads). With no unsaved changes, their
  version is picked up automatically.
- **Link dialog: applying no longer drops intel and infrastructure links.**
  Opening the dialog before its existing intel / infra links had loaded,
  then pressing Apply, unlinked all of them. Apply now waits for them, and
  a failed load skips that type rather than treating it as "no links".
- **Admin → Authentication: a failed load no longer shows a blank form.**
  If the current settings can't be loaded you now get an error and a Retry
  button, instead of an empty form whose Save would replace the real LDAP,
  SAML and splash configuration.
- **SAML sign-in works again.** Every SAML login failed: the replay check
  expected a date where the SAML library hands back a number. With an
  external identity provider the login also failed at the return step,
  because the browser didn't send the request cookie on the provider's
  cross-site POST; over HTTPS that cookie is now sent cross-site.
- **Production now gets its public URLs and optional settings.** The prod
  compose file passed the backend a fixed list of variables, so SAML,
  password-reset and notification links pointed at `localhost`, and settings
  such as `PLUGIN_VERIFY` and the upload size limits had no effect when set
  in `.env`. `BACKEND_URL` and `FRONTEND_URL` now default to
  `https://$DOMAIN_NAME/api` and `https://$DOMAIN_NAME`, and everything in
  `.env` reaches the backend.
- **Password reset and SSO two-factor pages no longer bounce to login.**
  The page guard and the server-side redirect disagreed about which pages
  need no session; both now use one list, and a stale session cookie no
  longer sends the SSO callback or reset-password page to the dashboard.
- **Turning two-factor on (or off) keeps you signed in.** The change signs
  out every session, and it used to sign out yours too, sending you to the
  login page before your recovery codes were shown. You now get a fresh
  session and the codes appear as intended.
- **AI assistant: asset, test case, vault and cleanup creation, and the
  stats tools, work.** The four create tools sent the engagement in the
  wrong place and were always rejected, and `create_asset` didn't ask for
  the required identifier; the two stats tools called endpoints that don't
  exist.
- **Admin → Stats scope mode saves without an error.** The setting was
  saved, but the request then failed, so the page reported an error.
- **Deleting a user no longer breaks other pages or fails.** Test case,
  vault and test-case-template lists failed to load after the person who
  created an item was deleted, and a user who had ever had an API token
  couldn't be deleted at all.
- **PDF reports with filters and the attack graph generate again.** A
  filtered report whose attack graph linked to a filtered-out finding
  failed.
- **Wordlist password checks are accurate again, and NTLM lookups work.**
  After the first wordlist upload on a fresh install the filter behind
  `check-password` filled up and reported every password as found; it is
  now sized with headroom and rebuilt when an upload outgrows it. NTLM
  hashes were stored empty on every import (the server's OpenSSL no longer
  provides MD4), so NTLM lookups never matched; they are computed again, and
  existing entries are filled in by a background job on startup (it resumes
  if interrupted and can take a while on a large wordlist).
- **Many open tabs no longer exhaust the database connections.** Each live
  connection (presence, live notes, live editing) held a database connection
  for as long as the tab stayed open, so a few dozen tabs per worker made
  other requests wait for a free connection. The connection is now released
  once the socket is set up.
- **Sending email no longer stalls the server.** Mail went out on the main
  request loop, so a slow or unreachable mail server held up every other
  request on that worker for up to the SMTP timeouts.
- **Automation rules no longer slow down the change that triggers them.**
  Rules (webhooks, email, notifications) ran inside the request that saved
  the finding, asset or note, so a slow webhook delayed that save by up to
  its timeout. They now run in the background right after the change is
  saved, each limited to `AUTOMATION_TIMEOUT_S` (default 120 s).
- **Generating a report no longer freezes the app for everyone else.** PDF
  and HTML rendering, their evidence-image downloads, and ZIP export
  compression ran on the main request loop. They now run in the background,
  at most two renders at a time per worker (`REPORT_RENDER_CONCURRENCY`).
- **A slow Redis no longer hangs every request.** The session-revocation
  check on each request had no timeout and pinged Redis every time. It now
  uses bounded timeouts (`REDIS_TIMEOUT_S`, default 1.5 s), one round trip,
  and runs off the main loop; if Redis can't answer, requests are refused as
  before.
- **Filtering findings by severity or status works.** `GET /findings`
  accepted `severity` and `status` but ignored them and returned every
  finding.
- **@mentions of dotted usernames reach the right person.** `@john.doe`
  notified the user `john` (if one existed), and e-mail addresses in a
  comment mentioned their domain. Mentions now match the full username and
  ignore e-mail addresses.
- **Cancelling a confirmation dialog no longer leaves the page waiting.**
  Cancel (or Escape) closed the dialog without answering it, so code waiting
  on the answer never continued.
- **The Templates and Runbooks pages update after a create, edit or
  delete.** Their lists stayed stale until a reload.
- **Automation rules on comments, test case execution and team changes
  run.** The "Comment Created", "Test Case Executed", "User Assigned to
  Engagement" and "User Removed from Engagement" triggers were never
  raised. Team changes also now appear in the activity feed per member.
- **Authors can edit their own verified finding.** Any save was refused
  with 403 because the form resends the current status, which was treated
  as the author verifying their own work. Only a real status change is
  checked now.
- **Editing a finding's content withdraws its peer approvals.** Approvals
  used to survive later edits, so a finding could be verified on content
  no reviewer saw. Requested-changes reviews are kept.
- **The edit-engagement page no longer loses unsaved work.** Opening the
  Team dialog or generating phases reloaded the engagement and wiped unsaved
  Details and Timeline edits, switching tabs dropped Skills edits, and Save &
  Close left the page even when the save failed. Failed parts are now
  reported and the page stays open.
- **Engagement export and import keep everything.** Imports used to drop
  classification markings, scoring inputs, custom fields, ATT&CK links, note
  nesting, engagement tags, phases and skills, chain links and peer
  reviews, and broke attack-graph attacker links, saved graph layouts and
  links to specific ports. A tag name used for both findings and
  engagements made the import fail. Peer reviews only carry over for
  reviewers you map to a local user, and a failed import no longer leaves
  uploaded files behind.
- **Importing an engagement credits work to the right people.** The import
  preview showed users as "matched" but credited everything to the person
  importing. Matching users (same account, or same username) are now
  pre-selected in the mapping step, where they can be changed.
- **Exports that couldn't be imported back are refused** with a message
  naming the size setting, instead of producing an archive over the import
  limit.
- **The person importing an engagement is added to its team,** so they can
  open it without admin or view-all access.
- **Exports include inline images, password-spray results, scan import
  history and automation rules.** Imported automation rules start switched
  off so an archive can't set up live webhooks; spray data marks the
  archive as containing plaintext secrets.
- **Deleting no longer leaves half-deleted data or false audit entries.**
  Deleting a test case with sub-cases, or a finding, asset, engagement,
  vault item, cleanup artifact, thread or spray campaign, wrote its audit
  entry first, and writing the entry saved whatever was pending. If the rest
  of the delete then failed, sub-cases were already gone and the log said
  the item was deleted. Audit entries are now written after the change is
  saved, and a failed audit entry can no longer undo the change it records.
- **Blocking work no longer stalls the event loop.** bcrypt (password login, password changes, user creation, recovery-code generation and checks), the *Test LDAP connection* button, SAML response verification and the HTTP log ingester's read-and-parse pass now run in a worker thread. Each bcrypt call held the whole worker for ~100–250 ms; a recovery-code miss for over a second. A test now fails if an async handler calls one of these helpers directly.
- **"One of these" rows are now unique in the database.** The default group, default report theme, default marking profile, an engagement's default layout, intel items per feed link, engagement names (ignoring case and surrounding spaces) and attacker-node edges all get unique indexes (migration `e7a3c1f9b2d4`, which first resolves existing duplicates: the default group with members wins, a user theme beats the seeded one, intel duplicates merge their links into the oldest, and later duplicate engagement names get " (2)", " (3)"…). Before, a duplicate made the code that expects one row fail with a 500: after the default group was renamed, startup re-seeded a second default and user creation broke; a duplicated intel item stopped its feed refreshing for good. Seeders no longer plant a second default, tag and template seeding tolerates same-named rows, intel refresh (now one shared implementation) inserts with `ON CONFLICT DO NOTHING` and clips over-long fields, system widgets seed without racing, re-importing an archive numbers the name ("X (imported) (2)"), and a race past any pre-check answers 409 instead of 500.
- **Emptied fields now actually clear.** Edit forms sent an emptied optional field as `undefined`, which the API reads as "leave unchanged", so clearing it silently kept the old value. They now send `null` (or `""` where the endpoint ignores null): finding text fields, category and CVSS vector; engagement client and end date; phase dates; asset port service/version; infrastructure item fields and vault entries; clients (including unlinking the parent); finding, test-case and layout templates; report theme and runbook descriptions; runbook type; automation rule descriptions; custom-field help text and placeholder. Deselecting all of an asset's ports on a finding (edit page and the engagement page's asset dialog) now clears them; before, the empty selection was never sent. Phase dates and runbook type now treat an explicit null as "clear". A null for a required field (e.g. a finding's title) is a 422 naming the field instead of a 500.
- **Lists no longer stop silently at a page size.** Hooks that feed pickers, charts and per-engagement tabs made one request and got the endpoint's default or cap: the Planning chart 25 engagements, asset/template/runbook pickers 100, users 100, findings and test cases 500. They now page through everything (`lib/fetch-all.ts`). The intel and infrastructure pickers in the link dialogs search on the server instead of filtering their first 200 rows. The asset CSV export requested `limit=10000` (over the 500 cap) and always failed with a 422; it now pages too. List endpoints order with an id tiebreaker so pages don't overlap or skip rows.
- **Planning page: `GET /engagements?include_proposed=true` always returned 500.** A function-local import of `has_global_permission` later in the handler made the name local to the whole function, so the earlier proposed-engagements check raised `UnboundLocalError`.
- **Object storage follows the database transaction.** Uploads (finding / test-case / engagement evidence, vault and infra vault files, intel attachments, inline images, saved reports, scan-import attachments) are tied to the request's transaction: if it doesn't commit, the stored object is deleted instead of staying in the bucket with no row. Single-object deletes (evidence, vault and infra vault files, intel attachments, infra items' files) now remove the object only after the row's delete commits; before, the object went first and a failed delete left a row pointing at nothing. Savepoints (e.g. the activity log's) don't count as commits or rollbacks. Implemented in `utils/storage_tx.py`; `get_db` settles it when the request's session closes.
- **VIEW_ALL_ENGAGEMENTS reads engagements consistently.** A holder (e.g. the Team Leads group) without an assignment could list an engagement's findings, assets and test cases but got 403 opening the engagement itself, its notes, report layouts and cleanup items. The per-engagement check now grants the read permissions in `VIEW_ALL_ENGAGEMENT_GRANTS` (engagement, finding, asset, test case, evidence, discussion, report, note, cleanup). The vault is deliberately excluded and still needs an engagement role with `vault_view`; `/engagements/{id}/my-permissions` used to report `vault_view` for view-all holders, so the UI offered a vault tab the API refused. The unused duplicate checks in `auth/permissions.py` (`has_engagement_permission`, `require_engagement_permission`, `can_modify_resource`) are removed.
- **UI gates match the API's permissions.** The templates page (each tab: finding / test-case templates, runbooks, report layouts, themes, marking profiles), the template edit pages, the marking profile manager and the engagements list's "show proposed" toggle checked for the admin or team-lead role. They now check the permission their endpoints enforce, so a group grant shows the controls and a team lead without one no longer sees buttons that 403. The Planning page's manager view now includes read-only admins, as the focus-fit endpoint does.
- **Refetches no longer wipe in-progress edits.** The evidence description, the profile form, the finding and test-case template editors and the report theme editor copied their record into the form on every refetch (window focus, another save's invalidation, any change to the signed-in user), replacing whatever was being typed. A shared `useFormFromQuery` hook now seeds the form when the record loads and on later refetches only while nothing has been edited (the theme editor seeds once per theme). After a password or email change the profile page signs out through the auth store's `logout`, which also clears the selected engagement and stops the token refresh timer.

## [1.9.0] — 2026-11-11

### Added
- **Hide pages from groups.** Every main-nav page now has a view
  permission, so a page can be hidden from a group by removing that
  permission in Admin → Permissions; without it the tab disappears and a
  direct link is refused. The new permissions are `stats_view`,
  `remediation_view`, `template_view`, `tag_view`, `client_view` and
  `planning_view`, and the sidebar now also honours the existing
  `calendar_view`, `intel_view` and `infra_view`. Upgrading keeps
  everyone's current tabs: the first four are granted to every existing
  group, and Clients and Planning (until now shown to team leads by role)
  to the Team Leads group and any group with a team lead in it. A user in
  no group at all won't see these pages until they're added to one.
  Automations is now in everyone's sidebar, since anyone can make personal
  rules; its Org Rules view needs `automation_view`. The admin guide
  (Help → Admin) lists each page's permission.
- **Backups.** `backup.sh` (in the install directory) backs up the
  database, the MinIO evidence store, `backend/uploads` and `.env`, which
  holds the vault and 2FA encryption keys, into `backups/<timestamp>/`
  (owner-only permissions), keeping the newest 7. The deploy script installs
  it as a daily 03:30 cron job, and now also snapshots the database before
  every upgrade, aborting the deploy if the snapshot fails or the disk is
  too full (`SKIP_BACKUP=1` skips it). Backups on the server's own disk
  don't survive losing the server: set `BACKUP_REMOTE` to an rsync target
  to copy each one off-box.
- **Live editing from the view pages.** Double-clicking a text field on a
  finding, test case or asset page (or its side sheet on the engagement
  page) now opens the same live editor as the full edit page. Everyone
  editing that field sees each other's text and cursors as they type,
  whether they're on the edit page or the view page, and changes save
  automatically, so Save/Cancel becomes Done. Pages showing a record also
  update as others edit it live, instead of only after the first change.
- **Security Center** (Admin → Security) — one place to watch the
  instance's own security. Sign-ins: every successful and failed sign-in
  (with the reason), failed 2FA codes, sign-outs, password and 2FA changes,
  API-token changes, rate-limit hits and SSO errors, with IP and browser,
  plus top failing IPs and most-targeted usernames. Web traffic: every
  request nginx served — the web app as well as the API — with status mix,
  top client IPs, scanner probes (`/wp-login.php`, `/.env`, `/.git/…`),
  scanner and tool user agents, and a searchable request log. Accounts &
  tokens: who lacks 2FA, dormant accounts, risky API tokens, with sign-out-
  everywhere, disable and revoke actions. Posture: a configuration
  checklist (keys, admin 2FA, default passwords, LDAP/SMTP TLS, CORS, TLS
  certificate expiry, …) with fixes. Admin audit: every admin
  configuration change and sensitive action such as vault secret reveals.
  New `view_security_center` / `manage_security_center` permissions
  (read-only admins can view). Retention is configurable (raw web requests
  14 days by default).
- **Upgrading:** redeploy with the new `docker-compose.yml` and
  `nginx/nginx.conf` — nginx now also writes a JSON access log to a new
  `nginx_logs` volume shared with the backend.

### Security
- **Delegated user managers can no longer escalate.** Anyone holding
  `manage_users` without being an admin (Team Leads have it by default)
  could make themselves or anyone else an admin, add themselves to any
  group, or reset an admin's password and sign in as them. They can now
  only assign Operator, Read-Only or their own role, only act on accounts
  that hold no permissions they lack, and only add users to groups whose
  permissions they already have. The duplicate `PUT/DELETE /users/{id}`
  and `POST /users` routes, which skipped these checks, are removed; use
  `/admin/users`.
- **View-only users can no longer change live-edited text.** On the
  live-editing connection for notes and record fields, a user with view
  access only could send a crafted sync message that an editor's browser
  merged and then auto-saved. Those messages are now dropped for
  view-only users.
- **Cleanup artifacts can only be linked within their own engagement.**
  Linking one to a finding, test case or asset from a different
  engagement was accepted and then showed that record's name and
  identifier on the artifact. It now returns 400, like the other link
  endpoints.
- **Restoring a finding version follows the same rules as editing it.**
  It needed only basic edit permission, so a member could rewrite a
  colleague's finding without `finding_edit_any`, or an author could
  restore their own finding to an earlier VERIFIED or CLOSED snapshot and
  skip the separate-reviewer and peer-review rules. Both now apply.
- **Infrastructure vault secrets are no longer sent in the item list.**
  Listing an infrastructure item's vault returned every decrypted
  password and note at once, with no record of who looked. The list now
  shows only whether a secret is set; the value comes from a separate
  reveal request (used by the Show, Copy and Edit buttons), and each
  reveal or file download is recorded in the Security Center.
- **Lists, search and the activity feed respect per-resource view
  permissions.** Engagement roles can withhold e.g. `finding_view` or
  `note_view`, and opening a single finding or note honoured that, but the
  findings, test cases, assets and threads lists, global search, the
  engagement activity feed (which includes note text, finding descriptions
  and comments), the engagement evidence list, and the AI assistant's
  `search` and `get_field_examples` tools only checked membership. They
  now apply the same view permission as the single-item page. The built-in
  roles hold all view permissions, so they see no change.
- **Intel items only show linked records you can see.** An intel item's
  detail listed every linked finding, test case and note by title across
  all engagements, and anyone with `intel_edit` could unlink them. Both
  now require view access to the linked record's engagement.
- **Password changes end API tokens, and reset and 2FA links are single
  use.** Changing or resetting a password (yourself, forced, by an admin,
  or by email link) now deactivates the account's API tokens as well as
  its sessions, as email and 2FA changes already did. A used
  password-reset link, and the short-lived token between password and 2FA
  code at sign-in, can no longer be replayed.
- **Attack-graph edges can only be changed within your own engagement.**
  Edit access on one engagement's attack graph was enough to add or
  delete attacker edges on another engagement's graph, given its attacker
  node id.
- **The backend refuses to start with a weak `JWT_SECRET`.** It used to
  fall back to the default published in the repo with only a log warning,
  so anyone could sign their own admin token. It now stops at startup if
  `JWT_SECRET` is unset, the default, or shorter than 32 characters. The
  production compose file also requires `POSTGRES_PASSWORD`,
  `REDIS_PASSWORD`, `MINIO_ROOT_PASSWORD`, `JWT_SECRET` and
  `ADMIN_PASSWORD` to be set instead of defaulting to `changeme` /
  `minioadmin`. `deploy_server.sh` already generates all of them.
- **Removed unguarded duplicate group and engagement-role routes.**
  `/admin/groups*` and `/admin/engagement-roles*` repeated the
  `/admin/permissions/...` routes the UI uses, but without the
  permission-grant ceiling or the system/default-group protection, so a
  group manager could, for example, delete the Default group. Use
  `/admin/permissions/groups*` and `/admin/permissions/engagement-roles*`.
- **Removed members can no longer add evidence to findings they created.**
  The test-case upload path was fixed in GHSA-7x2f-ff7r-h388, but the
  finding upload path still let a finding's creator upload after being
  removed from the engagement.
- **A required password change is now enforced by the server.** After an
  admin password reset (or on the first admin login), the "change your
  password" prompt was only a screen overlay: the temporary password
  still worked for every API call and live-edit connection. Until the
  password is changed, the account can now only load its profile, change
  the password, or sign out.
- **Permission ceilings now cover removals and engagement roles.** A group
  manager could only grant permissions they held, but could remove any
  permission from a group or delete any non-system group. Now adding or
  removing a group permission, or deleting a group, requires holding the
  permissions involved. Engagement roles had no ceiling at all: anyone
  with `manage_engagement_roles` could put any permission on any role.
  Editing or deleting a role now requires holding the permissions
  involved in at least one of your engagements. Admins and team leads
  hold every engagement permission.
- **Live editing now follows access changes immediately.** A live-edit
  session (notes, finding / test case / asset text fields, report
  sections) checked permissions only when it connected, so someone
  removed from an engagement, demoted, or deactivated could keep editing
  and saving until they closed the page. Open sessions now re-check
  access every 15 seconds and before every save. Losing edit rights
  turns the editor read-only, and losing view access closes it.
- **Vault file downloads are never rendered.** Downloading a vault file
  also opened it in a new tab on RedWire's own origin, where an HTML or SVG
  file could run script. It is now only saved, as a generic binary, and the
  temporary URL is released.
- **Low-severity permission gaps closed.** Dashboard widgets on spray
  results and comments are now scoped to the viewer's engagements; the
  automation "notify role" action skips members who can't see the event's
  engagement; plugin CMDB / Shodan free-text lookups need asset-create
  permission in some engagement and are rate-limited; activity entries with
  no engagement (2FA recovery-code use, admin settings) are no longer pushed
  live to every logged-in user; and uploading a markdown image into an
  engagement needs a write permission there, not just view.
- **Evidence uploads follow one set of rules.** Replacing an evidence file
  is size-capped and its type comes from the file extension, not the
  client (as on the original upload); engagement-archive import does the
  same and cleans the stored filename; saving a report to an engagement
  needs evidence-create permission, is size-capped and cleans the filename.
  New evidence can no longer be uploaded to, or re-linked into, a VERIFIED
  finding.
- **The backend and MCP server no longer run as root.** Both containers
  run as an unprivileged user (UID 10001) that can write only
  `backend/uploads`. The deploy script hands that directory to the new
  user, and nginx hands it the access log that the Security Center reads.
- **Plugin settings are encrypted at rest.** Plugin secrets such as the
  ServiceNow password and the Shodan API key were masked in the admin UI
  but stored unencrypted in the database. Every plugin setting value is
  now encrypted with the vault key, and existing values are encrypted
  automatically on the first start after upgrading. The Security Center's
  posture check reports any that couldn't be.

### Fixed
- **Saving an asset no longer waits on plugins.** Plugin event handlers
  (such as Shodan auto-enrichment, up to 10 s per lookup) used to run inside
  the save request; they now run in the background, each limited to 30 s
  (`PLUGIN_HANDLER_TIMEOUT_S`). The Shodan enricher's lookup cache now
  expires after 24 hours, so new ports and vulnerabilities show up, and
  holds at most 1,000 hosts.
- **Deleting an engagement that had spray campaigns failed** with a server
  error. The campaigns (and their results) are now removed with it.
- Operations: a backend worker that starts while Redis is down now keeps
  retrying and turns live updates on once Redis is back (it used to stay
  single-worker until restarted); container logs rotate (5 × 10 MB);
  activity pings older than a year and read notifications older than 90
  days are pruned daily (the audit log is kept unless
  ACTIVITY_LOG_RETENTION_DAYS is set); the unused 640 MB wordlist password
  index is dropped and wordlist deletes are indexed; the backend image no
  longer includes uploads, tests or env files.
- Small fixes from the 11/8 review: editing or removing an attack-chain
  link is now in the activity log; restoring a finding version restores its
  scoring model and inputs too (older versions clear inputs that no longer
  match); the engagement picker no longer gets stuck on "new" and is
  cleared at sign-out; the sign-in screen no longer keeps the password in
  memory during the 2FA step; posting in a thread no longer refetches every
  cached finding / asset / test-case list; a SAML sign-in whose username is
  taken or contains odd characters gets a cleaned, unique username instead
  of a server error.
- Read-only admins can download evidence (the download-token step refused
  them) and see an engagement's scan import history.
- Read-only admins and team leads no longer see write buttons the server
  refuses: the permission lists the UI reads now match what the API
  enforces (read-only admins hold view permissions plus explicit grants;
  team leads hold only group-granted global permissions).
- The finding and test-case edit pages no longer discard unsaved changes
  (and silently disarm the leave-page warning) when the record reloads,
  e.g. after a comment or a teammate's edit.
- Live editing keeps working past the 30-minute login-token lifetime: a
  reconnect now refreshes the token first instead of reusing the one the
  page started with, which the server refused, losing pending auto-saves.
- Saving an engagement team with an unknown user or role, or with the same
  user listed twice, now gives a clear error instead of a server error.
- Engagement pages, lists, feeds and deletes are faster on large
  databases: the most-used foreign key columns are now indexed. The
  indexes are built without locking tables, so the upgrade doesn't block
  normal use.
- Large file uploads and downloads no longer freeze the app for everyone
  else on the same server worker while they transfer. Evidence downloads
  now stream instead of loading the whole file into memory first.
- Saving plugin settings twice at the same moment could store a setting
  twice, after which that setting and the plugin's settings page errored.
  Settings are now unique per plugin and key (migration removes any
  existing duplicates, keeping the newest).
- A test case or note can no longer be moved under one of its own sub-items.
  For test cases this made a loop that hung "delete with sub-cases"
  forever; that delete now also stops safely if such a loop already exists.
- Deleting an engagement or a finding now also deletes its stored files
  (evidence, vault files, embedded images). They used to stay in object
  storage indefinitely after the records were gone.
- Deleting a user who had any history (activity, notes, comments, threads,
  templates, registration codes) failed with a server error. Their records
  are now kept with the author shown as a deleted user. Includes a
  database migration.
- After a forced password change, the new session was sometimes signed
  out on its next request. The sign-out-everywhere cutoff and token issue
  times are now compared in whole seconds.
- **A sign-in completed with a 2FA code now fires the `auth.login.success`
  plugin event** — previously only password-only sign-ins did.
- **Plugin events for creates, updates and deletes now fire** — plugins
  subscribed to the documented `<resource>.created` / `.updated` /
  `.deleted` events (e.g. `asset.created`) never received them; they were
  sent under the internal activity names (`asset.created_asset`). Login,
  status-change and report events were unaffected.
- **Sample plugins work** — the Shodan and ServiceNow samples now react to
  new assets, use the asset's identifier (IP / hostname) rather than its
  display name, and their routes work for anyone who can view the asset
  instead of admins only. Shodan's manual enrich no longer errors.
  ServiceNow keeps TLS verification on and can't have its search widened by
  query syntax in the search text. Plugin authors get a startup warning if
  a plugin requires an engagement-level permission for all its routes.

## [1.8.1] — 2026-11-08

### Security
- **Read-only admins can no longer make changes** in a few places that
  still let them: saving or creating report layouts, importing scans,
  linking and unlinking findings / test cases / assets / notes / vault
  items / cleanup artifacts, editing cleanup-artifact links, and managing
  infrastructure vault items. The role can still view all of these, and
  can still edit where an engagement role explicitly grants it.

## [1.8.0] — 2026-11-07

### Added
- **Edit together, live** — the text fields on the finding, test case and
  asset edit pages, and text sections in the report builder, now update for
  everyone on the page as they type, with each person's cursor shown by name.
  Review-comment highlights stay in place while others edit. Fields open
  instantly with their saved text while the live connection starts.
- **Text fields save themselves** — those live fields save a moment after
  you stop typing (and when you leave the page), shown as *Saving…* /
  *Saved* above the field, so text edits alone no longer need Save. Each
  editing session adds one entry to the record's version history and
  activity feed, not one per save. Severity, status and other fields still
  need Save, which keeps review checks, notifications and automations tied
  to it; the "also editing" banner says those are saved by whoever saves
  last. Restoring an old version is refused while someone else has the
  record open for live editing, since their editor would save the old text
  back.
- **Asset version history** — assets now keep versions like findings and
  test cases: see what changed (name, type, identifier, description,
  notes, pwned, in scope) and restore an earlier version from the asset
  page or its edit page. Asset updates in the activity feed show the change.
- **Who's editing an asset** — the asset edit page shows who else is viewing
  or editing it, like findings and test cases.

### Changed
- **Who's here avatars** — your own avatar is always the rightmost; others
  stack to its left, newest furthest left and on top.

### Fixed
- **Blank asset Type on edit** — assets saved with older type spellings
  (`IP_ADDRESS`, `host`, `web_application`…) showed an empty Type dropdown
  when edited. Existing assets are converted to the matching configured type
  (unknown ones become *Other*), and new or edited assets, imports,
  engagement transfers and spray-created hosts always use a configured type.
  The API now rejects a type that matches none, listing the valid ones.

## [1.7.1] — 2026-11-05

### Security
- **Live activity feed identity** — a browser could change the user identity
  on its live-update connection after signing in, and the dashboard's live
  activity feed then delivered events meant for the user it claimed to be.
  Since 1.7.0 gave admins the feed for every engagement, claiming an admin's
  identity exposed activity across all engagements. The connection now keeps
  the signed-in identity; the browser can only say whether it is viewing or
  editing. Upgrade from 1.7.0 promptly.

### Fixed
- **Who's here avatars** — people viewing or editing a page show their name
  and photo again instead of "??", and the "also editing" warning on edit
  pages appears again (both broke with 1.7.0's multi-worker presence).

## [1.7.0] — 2026-11-05

### Added
- **Live updates work across backend workers** — WebSocket events (activity
  feed, notes, discussions, presence avatars, cursors and live note editing)
  now go through Redis, so they reach every user even when the backend runs
  more than one worker or replica. Single-worker installs behave as before,
  and if Redis is unreachable the backend falls back to single-process
  delivery. Set `WS_FANOUT=false` to turn it off.
- **Ready for multiple backend workers** — login and other rate limits are
  now counted in Redis, so adding workers doesn't multiply them. The
  background intel feed refresh runs on one worker at a time. The password
  wordlist filter is kept as one shared copy in Redis, built once instead of
  by every worker. Wordlist imports and deletions apply everywhere
  immediately, and backend restarts no longer rebuild the filter from the
  database.

- **Paste images into templates and intel** — finding, test-case and
  report-layout templates and intel items now accept pasted or dropped
  images. They're stored as shared library images that anyone signed in can
  view, the same people who can see the templates, and they carry into
  findings and reports created from those templates. The new-engagement form
  explains that images can be added once the engagement exists, instead of
  showing an error.
- **"Model not allowed" on the findings list** — findings scored with a model
  their engagement no longer allows are flagged in the engagement's findings
  table and on the Findings page, as they already were on the finding itself.

### Fixed
- **Pasting images into discussion comments** — images pasted or dropped into
  a comment reply now upload instead of failing.
- **Live activity feed for admins** — admins, read-only admins, team leads and
  anyone with *view all engagements* now get live dashboard updates for every
  engagement they can view, not only the ones they're assigned to.

### Changed
- **The backend runs two workers by default** — the production compose file
  now starts two backend worker processes, so one slow request no longer
  holds up everyone else. Set `BACKEND_WORKERS` in `.env` to change the
  number; each worker uses about 200 MB. Enabling or disabling a plugin now
  takes effect on every worker, and startup setup runs one worker at a time.

## [1.6.2] — 2026-11-04

### Fixed
- **Report sections keep their identity on save** — saving a report layout
  used to delete and recreate every section. Sections are now updated in
  place, so their review threads stay attached; removing a section deletes
  its threads. Engagement import keeps report-section threads attached too.
- **Threads left behind by deleted items** — deleting a finding, test case,
  asset, cleanup artifact, evidence file, note or vault item now deletes its
  discussion threads too. They used to stay in the engagement's discussions
  list, linking to nothing.
- **Highlight comments survive engagement export/import** — exported threads
  now include their highlight position, so after an import they still show as
  highlighted comments instead of plain threads.
- **Pasting images into report sections** — pasting or dropping an image into
  a report builder text section failed with "Image upload requires an
  engagement context". The same fix applies to the engagement, asset and test
  case description editors.
- **Scoring policy on the engagement page** — the engagement's allowed and
  default scoring models now offer only the models enabled site-wide, and the
  section is read-only while the site allows a single model. Saving a model
  the site doesn't enable is rejected.
- **Editing findings scored under a dropped model** — a finding scored with a
  model its engagement no longer allows could not be saved at all (any edit
  returned a "not permitted" error). It now saves and keeps its score until it
  is rescored.

### Security
- **Engagement status rules** — non-admins can now move an engagement forward
  any number of stages or back one, put it on hold from any open stage and
  resume to any open stage; Completed is reachable only from Reporting.
  Admins and team leads can still make any change. The edit page greys out
  statuses you can't move to.
- **Approved runbooks are frozen** — approving a runbook snapshots its
  test-case templates, and applying a published runbook uses that snapshot,
  so editing or unpublishing a template later can't change what an approved
  runbook creates. Runbooks already published are frozen at their current
  content on upgrade; editing a published runbook's items refreezes them.
- **New default permissions reach existing installs** — permissions a release
  adds to the default groups and roles are now granted once to existing
  deployments (tracked by a seed revision), instead of reaching only fresh
  installs. A grant an admin later removes stays removed. This release grants
  Team Leads *manage marking profiles*, Engagement Lead *evidence edit* /
  *evidence edit any*, and Operator *evidence edit*.
- **Deleted-engagement audit logs** — a new Admin → Audit tab lists deleted
  engagements with their surviving activity history (who did what, when),
  previously reachable only from the database. Visible to admins, read-only
  admins and anyone with *view all engagements*. Engagements deleted before
  this release show only their deletion record.

### Added
- **httpx and NetExec (nxc) scanner imports** — the scanner import now accepts
  httpx JSON/JSONL output (hosts, web ports, server, page titles and
  technologies) and NetExec console or `--log` output (hosts and services
  from nxc's host banners). NetExec flags become findings: SMB signing not
  required, SMBv1 enabled, SMB null sessions and RDP without NLA. Credential
  results are left to the Spray import, and passwords in a logged command line
  are masked.
- **Classification banner on engagements** — engagements with a marking
  profile show a banner across the top of the engagement page with their
  default level in its colors, plus the profile and ceiling.
- **Review threads on report sections** — report builder sections now support
  the same peer-review comments as findings. In a saved text section, select
  text to leave a highlighted comment. Every section also has a "Review
  threads" list, collapsed by default, for general discussion; the
  all-sections view shows each section's open-thread count. Mention
  notifications link straight to the section.
- **Marking column on the engagements list** — shows each engagement's
  marking profile; hover it to see the profile's levels.
- **"Model not allowed" indicator** — findings scored with a model their
  engagement no longer allows show a warning on the finding page, the finding
  side panel and the edit page, which explains how to rescore with an allowed
  model.

## [1.6.1] — 2026-10-29

### Security
- **Interactive HTML report: stored XSS** — finding titles, asset names, CVSS
  vectors, cleanup-artifact fields and attack-graph labels were inserted into
  the interactive HTML report without escaping, so markup in any of them (typed
  by a user or carried in from imported scanner output) ran as script when the
  report was opened. Every such field is now escaped. Affects HTML reports
  generated since the interactive report was introduced; regenerate any HTML
  reports you have shared.
- **Request size caps** — the scoring-policy settings, attack-chain link and
  AI-chat mode fields now enforce maximum lengths like every other request
  field.

### Changed
- **Severity colors** — the remediation tracker, report-builder pickers and
  threat-intel severities now use the shared severity palette too.

### Fixed
- **Burp and Nessus imports** — on public installs the Burp and Nessus parsers
  failed to load, so uploading either scan format errored; a finding whose
  creator had been deleted could also fail to display. Both fixes were in the
  development tree but had not reached the public release.

## [1.6.0] — 2026-10-29

### Added
- **Pluggable finding scoring** — findings can be scored with rating models
  beyond CVSS 3.1. A **Scoring Model** picker on the new and edit finding pages —
  and inside the double-click score editor on the finding view page and the side
  sheet — lets you choose a model; the calculator renders that model's metrics
  (selects and 0–N button scales) and computes the score and severity live.
  Built-in models:
  - **CVSS 3.1** — the existing base-score calculator.
  - **DREAD** — mean of the five 0–10 factors.
  - **OWASP Risk Rating** — Likelihood × Impact from their factor groups, via the
    OWASP severity matrix.
  - **USAF Risk Assessment Matrix** — MIL-STD-882 hazard Severity (I–IV) ×
    Probability (A–E) → Extremely High / High / Medium / Low.
  Every model maps onto the existing Critical/High/Medium/Low/Info scale, so
  dashboards, reports, analytics and automation are unaffected. The rating is
  recomputed on the server when a finding is saved, so it is always authoritative,
  and each finding remembers which model and inputs produced it.
- **CVSS 4.0 scoring (plugin)** — a bundled **CVSS 4.0 Scoring** plugin adds
  CVSS 4.0 (CVSS-B) as a scoring model. It appears in the Scoring Model picker
  like the built-ins; its engine is a faithful port of FIRST.org's reference
  calculator (validated to match exactly across 25,000 vectors). Plugins can now
  contribute scoring models — a declarative model definition plus, for complex
  math, a scoring engine — through the plugin system.
- **Scoring-model policy** — admins choose which scoring models are enabled
  site-wide, the default model, and optionally lock every finding to a single
  model (**Admin → Policies → Scoring models**). Each engagement can narrow that
  further with its own allowed models and default (**Edit engagement → Scoring
  policy**). The model pickers only offer permitted models and lock when just one
  is allowed, and the server rejects a finding scored with a disallowed model.
- **Admin Policies tab** — site-wide policy settings (stats scope, peer review,
  scoring models) now live together on a new **Policies** tab in the admin area.
- **Model-aware score display** — reports (PDF, HTML, Markdown) and the finding
  view, side sheet and remediation tracker label each finding's score with the
  model that produced it instead of a fixed "CVSS 3.1". Categorical models show
  their outcome (e.g. USAF "Extremely High") rather than a number, the HTML
  report's metadata lists the scoring models used, and JSON exports include
  each finding's `score_model` and `score_inputs`.
- **MCP: scoring models** — `create_finding` and `update_finding` accept
  `score_model` + `score_inputs` (the server computes the rating), and new
  `list_scoring_models` / `get_scoring_model` tools let MCP clients discover the
  models an engagement permits and their metrics.

### Fixed
- **MCP `create_finding` always failed** — the tool sent `engagement_id` only
  as a query parameter, but the API requires it in the body, so every call was
  rejected; its schema also omitted the required `description`. Both fixed.
- **Let's Encrypt renewals not taking effect** — the certbot container renewed
  certificates on schedule, but nginx kept serving the old certificate from
  memory until it was restarted, so the site's certificate expired despite a
  valid renewal on disk. The production nginx container now reloads every 6
  hours to pick up renewed certificates.

### Changed
- **Consistent severity colors** — severity badges, accents and charts across
  findings, test cases, assets, imports, the attack graph, analytics and client
  stats now share one palette (Critical red, High orange, Medium yellow, Low
  light blue, Info slate). Previously some views showed Medium as amber and Low
  as a darker blue.
- **New finding page: Custom Fields tab** — custom fields moved from the sidebar
  into a **Custom Fields** tab in the main editor, matching the edit page. The
  tab only appears when finding custom fields are defined.

## [1.5.7] — 2026-09-21

### Added
- **Anchored peer-review comments** — highlight a span of text inside a finding or
  test-case field and attach a review thread to it, Google-Docs style. Double-click
  a field (or its comment-count chip) to open annotation mode: an editor with the
  review highlights beside a comments panel. Select text → **Add comment** anchors a
  thread to that span; highlights track edits live and re-anchor on save, and a
  comment whose text is later deleted is flagged **Outdated** rather than lost.
  Works on every text field of findings and test cases, on the detail pages, the
  side sheets, and the full edit pages. Reviewers who can view a finding can comment
  even without edit rights. Available across the app since it's built into the
  shared editor.
- **Peer review ties into comments** — leaving an anchored comment on a finding
  automatically records your peer review as *changes requested* (the author is
  skipped). Anchored review threads are titled `<Field> Review #N`.
- **Attack graph on finding & test-case pages** — a collapsible **Attack Graph**
  section on the finding and test-case view pages shows that item's attack path:
  the chain that led to it (upstream) and what it produced downstream, with the
  same interactive controls as the reporting page (drag to connect, edit/delete
  edges) so chains can be built and edited right from the view page.
- **Tags column on the findings & test-case tabs** — an optional **Tags** column
  (hidden by default; enable it from the column toggle) shows each row's tags.

### Improved
- **Reports draw the attack path from your authored chains** — the PDF and
  interactive HTML reports now build each finding's attack path from the causal
  chains you author in the app (falling back to the test-case→finding→asset
  associations when a finding has no chain), so what you edit in the attack graph
  is what the report shows. The reporting page's attack-graph selector now picks a
  **finding** to view its chain (instead of an auto-detected cluster).
- **Result counts by the search bar** — the finding, test-case, asset, attachment,
  vault, cleanup and notes tabs (and the clients, tags, template and test-case
  list pages) now show a live "N results" count next to the search box, in a
  fixed slot so the controls don't shift as you type.
- **Clickable attachments in tab tables** — linked evidence in the Links column of
  the finding/test-case tables now opens the attachment view page, like linked
  findings and test cases already did.

### Improved
- **Annotation editor UX** — the comments panel is resizable (drag its edge) and
  collapsible; the editor keeps its own vertical resize grip; the "Add comment"
  button and composer now sit over the editor near your selection instead of
  drifting off-screen. Comments render Markdown, show the author's avatar (hover for
  the name), and a header toggle hides resolved threads (resolved threads also drop
  their highlight). Thread/comment delete controls were added to the panel.
- **Cleaner discussion section** — the resource's discussion area is now titled
  **Peer-review comments**, collapses from its title, keeps the anchored ("highlight")
  threads hidden behind a toggle to stay focused on general discussion, and shows the
  anchored field + quote for context. Thread/comment counts moved onto the title row.
- **Two-row editor toolbar** — the formatting toolbar no longer wraps: everyday
  controls stay on the primary row and the lesser-used ones (underline, highlight,
  colour, sub/superscript, alignment, task list, blockquote, Mermaid, table) move
  behind a **More** toggle (remembered per user). Applies everywhere the editor is used.
- **Collapsible right pane** on the finding and test-case detail pages — collapse the
  Risk Assessment / Test Details sidebar to give the main content full width (a slim
  "Details" tab brings it back; remembered per view). The Execution Result section on
  the test-case page is now collapsible too.
- **Tighter, more consistent detail pages** — reduced the heavy section padding and
  normalized section-title sizing on the finding/test-case view pages, and gave the
  finding's Executive Summary the same boxed style as Technical Analysis.

### Fixed
- **Edit pages: sticky tabs & sidebar** — on the finding/test-case edit pages the tab
  bar now stays pinned below the header while the sections scroll, and the right
  sidebar pins at the correct offset instead of sliding under the header.

## [1.5.6] — 2026-09-09

### Security
- **New users no longer get platform-wide engagement visibility by default** —
  `VIEW_ALL_ENGAGEMENTS` was removed from the built-in **Default** group (it
  grants view of *every* engagement's findings/assets/vault/etc. and proposed
  engagements). New users now see only the engagements they're assigned to;
  grant `VIEW_ALL_ENGAGEMENTS` via the Team Leads group or explicitly for a
  cross-engagement viewer. (Existing installs: remove it from the Default group
  in Admin → Permissions to apply.)
- **Closed several endpoints that skipped their permission check** — a permission
  audit found endpoints that returned or changed engagement data for any signed-in
  user, regardless of assignment: the finding remediation summary, per-asset
  remediation toggle, reading/resolving discussion comments, linking test cases to
  findings/assets, reading engagement phases, and the ATT&CK coverage/Navigator
  exports. They now enforce the matching finding / test-case / discussion /
  engagement permission, and the dashboard "computed metrics" are scoped to the
  caller's engagements like the rest of the stats.

### Changed
- **Permission consistency (assignable, not role-hardcoded)** — user, group,
  engagement-role, and registration-code management; finding/test-case templates,
  runbooks, report themes/layouts; and engagement creation now enforce their
  assignable permissions (grantable via a group) instead of a hardcoded admin/lead
  role. The **Team Lead** role remains a blanket bypass for *engagement* work;
  platform-wide management now comes from **group permissions** (the admin
  edit-user dialog now explains this). Read-only admins keep read access to RBAC
  config but can no longer perform these writes.
- **Removed the unused "Customize Dashboard" permission** — it was defined and
  grantable but never enforced (personal dashboard layout is available to every
  user regardless), so it's gone from the permission list.
- **More admin surfaces are now delegatable** — configurable types, marking
  profiles, and custom-field definitions gained assignable permissions
  (`manage_configurable_types`, `manage_marking_profiles`, `manage_custom_fields`)
  instead of being hardcoded admin-only; engagement **import** now uses the
  `create_engagement` permission and the **proposed-engagements** views use
  `view_all_engagements`. Wordlist hash lookup/check stays open to any operator by
  design (it's a core capability, like the password-change bloom check).
- **Admin console is permission-gated per tab** — a user with a delegated
  management permission (e.g. custom fields, taxonomy, skills, widgets) now sees
  the **Admin** link in the sidebar, can open the Admin area, and sees only the
  tabs they can manage, instead of the whole console being restricted to the
  admin roles. Within the Operators tab, the create/edit/delete controls only
  appear for users with `manage_users`. Admins/read-only admins still see
  everything.

### Added
- **Peer review for findings** — operators can now review a finding and record an
  **Approve** or **Request changes** verdict from the finding's sidebar
  (discussion stays in the finding's comment threads). A new admin policy
  (**Admin → Permissions → Finding peer
  review**) can require a configurable number of independent approvals before a
  finding may be marked **Verified**. When required, the verify action is blocked
  (for everyone, including team leads and admins) until the threshold is met; a
  finding's author can never approve their own work. The sidebar shows approval
  progress, who reviewed, and how many more approvals are needed.
- **Effort / time-on-task metrics** — the Analytics page now shows estimated
  active time per work type (findings, test cases, assets, notes), derived from real
  editing activity (the visibility+interaction-gated heartbeat now records which
  record you're working on) and bucketed into sessions. Aggregated and
  anonymised — totals and contributor counts only, never per-person.
- **Edit text attachments in-app** — text files (`.txt`, `.md`, `.log`, …) now
  have an "Edit Text" action that turns the preview area into the editor in place
  (no popup) and saves back over the attachment, alongside an inline text preview.
- **Edit CSV attachments as a table** — CSV attachments render as a
  spreadsheet-style grid (row numbers, column letters, add/delete rows &
  columns) for both preview and edit-in-place.
- **Editor line numbers + active-line highlight** — a toolbar toggle adds a
  numbered gutter to the editors (finding/test-case/note fields and the notes
  tab) and highlights the line the cursor is on.

### Improved
- **Half-view side sheets now show (and edit) almost everything the full page does** —
  the quick-look side panels for findings, test cases, and assets were missing a lot
  of detail; they've been brought close to parity with their full pages. Findings
  gained peer review (and the same gate blocking Verified until approvals are met —
  previously the sheet could bypass it), discussion + remediation threads, affected
  targets with per-asset remediation/progress/ports, evidence, steps to reproduce,
  references, and a full CVSS vector with copy. Test cases gained execution recording
  (pass/fail/actual result), their own notes field, discussion, and an evidence
  gallery. Assets gained discussion, port service versions, and clickable
  cleanup/vault links. All three now support inline quick-edit (title, status,
  severity/type, category, tags, and the markdown fields) right from the sheet, plus
  reviewer presence and live refresh — no need to open the full page for routine edits.
  Each section in these sheets is collapsible (defaults matching the full page), so
  the narrow panel stays manageable.
- **Condensed the "Linked Resources" panel** — on the finding and test-case detail
  pages and their side-sheet ("half") views, the linked items (test cases,
  findings, assets, vault items, cleanup artifacts, notes, intel, infrastructure)
  now flow in one tight list under a single header instead of a titled sub-section
  per type. Each item's colored icon identifies its type, saving a lot of vertical
  space.
- **More pages update live** — finding/test-case/asset/attachment **detail**
  pages now refresh in place when a teammate edits the record (previously they
  showed the teammate's presence but stale content), the Operations Analytics /
  stats page refreshes on tracked changes instead of only on load, and the
  Infrastructure page updates live when items change. Redundant fallback polling
  was trimmed (admin user list 15s→30s, notifications 60s→300s) now that these
  are WebSocket-driven.
- **Accurate online/active indicators** — a user's "active" status is now driven
  by real activity (a heartbeat sent only while the tab is visible and the user
  has interacted recently) instead of any authenticated request. An idle tab left
  open — or a backgrounded tab — no longer shows the user as online; they age out
  once they stop interacting.
- **Search & filters on the admin user list** — the Operators tab gained a search
  box (username / email / name) and a filter popover (role, status, online-now,
  group), with an active-filter count and clear-all.
- **Notes open without the load pause** — the collaborative notes editor shows
  the note's content immediately (an instant preview while it connects, and no
  peer-sync wait when you're the only one on the note) and syncs in the
  background, instead of a ~1s "Loading note…" pause on every open.
- **Activity feed shows what changed in a note edit** — an edited note now
  renders a diff of just the changed lines (with a little context) instead of a
  bare "edited note content" line or the whole note.
- **Warn before editing a locked attachment** — opening the image/text/CSV
  editor on an attachment whose parent finding is VERIFIED now warns up front
  (the chain-of-custody lock would reject the save) so you can back out early.
- **Vault table view keeps the crack / wordlist actions** — the row action menu
  in the vault table now offers "Check Wordlist" and "Crack Hash" (for
  hash-shaped credentials), matching the card view.
- **Import source files are kept on record** — scanner imports and asset imports
  now auto-save the uploaded file to the engagement as an attachment (excluded
  from the report), and password-spray logs are auto-saved to the engagement
  vault (encrypted at rest, since they contain credentials). The upload screens
  note this.

### Fixed
- **Disabled plugins stay disabled after a restart** — the plugin loader now
  reads the saved enable/disable state at boot, so a plugin an admin disabled no
  longer re-enables itself when the containers restart or rebuild.
- **Tree view: drag a sub-test-case back to the top level** — in the Test Cases
  tab tree view you could drag an entry *onto* another to nest it, but there was
  no way to un-nest a child. Dragging now reveals a "Drop here to move to the top
  level" zone, so a child can be pulled back out to the root.
- **PDF report crash on some markdown content** — a field containing an
  identifier with an underscore or asterisk that appeared both in an emphasis
  span and in inline code (e.g. a service account like `svc_backup2` shown both
  in italics and in a `code` sample) could produce overlapping tags that crashed
  PDF generation with a 500. Inline markdown now renders such content safely.

## [1.5.5] — 2026-08-30

### Added
- **Interactive HTML report** — the HTML report format is now a portable,
  offline, self-contained interactive report: an Overview dashboard (risk
  posture, severity mix, key metrics, exposure-by-asset), filter/search/sort
  findings, a hierarchical test-case view, a **live attack graph** (with a
  per-finding "attack path"), an evidence gallery, and cleanup triage — all in
  three audience lenses (Executive / Security / Developer). It's a single
  `.html` file with everything embedded (data, images, fonts), so it opens by
  double-click and renders fully offline. Design spec + clickable prototype
  under `docs/report-redesign/`.
- **AI writing assistant in the editor** — an "Ask AI" panel on finding,
  test-case, asset, engagement, and note fields helps draft or edit the field
  you're on. It's grounded in the record (title, severity, CVSS, status), can
  look up how the same field reads in your other findings to match their style,
  and stays scoped to that one field rather than producing a whole write-up.
  Highlight text first and it rewrites just the selection (with a one-click
  "Replace selection"); otherwise it inserts at the cursor.
- **Readability review** — a **Review** button checks the current field for
  AI-slop and readability and returns concrete, field-scoped fixes (it never
  rewrites the field for you), using a bundled writing-review skill.
- **AI assistant on notes** — the collaborative notes editor gains the same
  Ask AI + Review assistant (hidden for read-only viewers).

### Improved
- **PDF report front-page dashboard + attack graphs** — the PDF now opens with a
  Risk Overview page mirroring the interactive report: the overall risk rating,
  a severity donut, key-metric tiles (findings / assets / test cases / fixed), a
  severity legend, and an exposure-by-asset chart. Each finding also carries an
  **attack path** diagram (test cases → finding → assets → cleanup), and small
  engagements get a full-engagement **attack graph** section. All rendered
  natively — no new dependencies.
- **Richer test cases in the PDF report** — the flat 4-column test-case table is
  replaced by a hierarchical detail view: the parent → child test tree, a
  pass/fail status chip, and markdown-rendered steps / expected result / actual
  result / notes, plus the findings each test discovered.
- **Resizable editors** — drag the bottom corner to resize the whole editor,
  and an inner handle to rebalance the editor against the AI panel without
  changing the overall size. AI replies now render as formatted markdown, and
  the assistant shows live "thinking" and data-lookup indicators.
- Editor toolbar icons now all have hover tooltips.
- **Paste a link onto selected text** — pasting an `http`/`https`/`mailto` URL
  while text is selected now turns the selection into a hyperlink instead of
  replacing it.

### Security
- **Template usage-counter endpoints now enforce the template visibility gate** —
  `POST /{template_id}/use` (finding + test-case templates) previously bumped the
  counter keyed only on the id with no visibility check, letting any authenticated
  user increment (and existence-probe via 200-vs-404) another user's non-published
  draft. It now 404s a template the caller can't see, like every other read.

## [1.5.4] — 2026-08-26

### Added
- **Record a test-case result without a pass/fail verdict** — the execution flow
  gains a "No Verdict" option that marks the case executed while leaving the
  pass/fail result unset, for logging an actual result without asserting an
  outcome. Shown as "Executed / No verdict" throughout. A separate **Save**
  action logs the actual result without changing the execution status at all,
  for recording incremental work before deciding an outcome.
- **Search assets by port version** — the asset search now supports a `version:`
  token (e.g. `version:8.2`) and free-text over ports, so typing a service name
  or version string (`OpenSSH 8.2`, `Apache`) finds the asset by its port.
- **Filter by tags** on the findings and test-case tabs and the engagements
  list — a searchable, colour-coded tag multi-select in the advanced-filters
  panel (the filter icon). Engagement tag filtering is server-side so it works
  with pagination.
- **Category filter** on the findings and test-case tabs is now a searchable,
  colour-coded dropdown built from the categories actually in use (replacing the
  test-case checkbox grid; findings had no category filter before).
- **Asset filters** — the Type filter is now a searchable colour-coded dropdown
  (type badge + icon), and Created By is a searchable dropdown of the assets'
  creators with profile-photo avatars (replacing the checkbox grid and the
  free-text box). The asset search bar is also wider.
- **Filter the activity feed by specific items** — a new searchable multi-select
  on the activity feed lets you scope the stream to one or more specific
  findings, test cases, assets, or notes (in addition to the existing filter by
  resource type).
- **Activity feed filters are now searchable multi-selects** — the Type, Action,
  and User filters use a consistent searchable dropdown; Action and User (which
  were single-select) can now scope to several actions or several users at once.
  The Type filter is colour-coded per type and the User filter shows profile
  photos.
- **Activity feed date range** collapsed into a single calendar button with
  quick presets (Last 7 / 30 / 90 days, Last year) plus a custom from/to range.
- **Inline field editing on the test case and asset view pages** — extends the
  double-click-to-edit behaviour introduced for findings in 1.5.3 to test cases
  and assets. Test cases: title, description, execution steps, expected result,
  notes, category (searchable, colour-coded), and tags (multi-select dropdown).
  Assets: name, identifier (with a copy button), asset type (searchable, colour-
  coded), description, and notes. Each saves a single-field patch; editor-only,
  with an "add" affordance on empty optional fields.

### Improved
- **Test-case execution result** section restyled to match the app's theme (soft
  tinted Pass / Fail / No-Verdict buttons, a state-coloured result card), with
  tooltips explaining that pass/fail means the actual result matched — or didn't
  match — the expected result.

### Fixed
- **Dashboard chart tooltips** no longer run off the bottom of the page for
  widgets low on the dashboard — the hover tooltip is clamped to the chart so it
  stays on-screen.
- **Test case Notes section** now starts collapsed on the view page (expand to
  read/edit), so it no longer pushes the rest of the page down by default.
- **Long titles no longer force a horizontal scrollbar** on the findings, test
  cases, and assets tab tables — the title column now truncates with an ellipsis
  (full text on hover), scaling up on wider/higher-res screens before it
  truncates.

## [1.5.3] — 2026-08-26

### Added
- **Inline field editing on the finding view page** — double-click a field to
  edit it in place and save, without opening the full edit page. Works for the
  title, the markdown fields (description, impact, steps, technical details,
  mitigations, references), severity, category (searchable, colour-coded), tags
  (multi-select dropdown), and CVSS (opens the calculator, auto-syncs severity).
  Editor-only; empty optional fields surface an "add" affordance. (Test case +
  asset pages to follow.)
- **Link attachments to a finding or test case** from the Attachments tab — a
  new "Link to…" row action opens a searchable single-target picker (with a
  "Not linked" option to clear). The backend enforces the single-target rule
  (a finding *or* a test case, not both), same-engagement scoping, and the
  chain-of-custody guard (attachments on a VERIFIED finding can't be moved).
- **Team Lead role** can now be assigned from Admin → Users (create and edit),
  alongside Operator / Read-Only Admin / Admin — the edit dialog now uses a
  single **Platform Role** dropdown.

### Improved
- **Attack graph now shows the test-case hierarchy** — parent → child
  (`subtest`) edges from the test-case tree are drawn (dashed, distinct from
  causal chain edges), so a hierarchical chain like "Test web app → Test auth
  → Test JWT sig → finding" reads as one connected path even when the
  intermediate parent test cases produced no findings of their own.
- **Collaborative notes editor** now shows a loading spinner ("Loading note…")
  while it connects and syncs, instead of a blank content area, and paints the
  note faster: the DB-content fallback debounce dropped from 800ms to 300ms, so
  a single user opening a note no longer waits on a fixed peer-sync window that
  will never fire.
- **ATT&CK AI auto-suggest** now works on the **test cases** sub-tab too (not
  just findings), and both sub-tabs gained an **"Include already-tagged"**
  toggle to re-suggest techniques for items that already have ATT&CK mappings.
  The suggest controls only appear when AI is configured on the instance.
- **Intel & Infrastructure linked-entities lists** now scale cleanly — because
  these are global items that can accumulate many links, the detail panels cap
  the list height with an internal scroll, add a filter box past a threshold,
  and collapse to the first few rows with a "Show all N" expander instead of
  rendering an unbounded list that overflowed the dialog.

### Fixed
- **Notification email in Outlook** — switched the email accent from the
  off-brand indigo-purple to the RedWire brand red, and render the CTA as an
  Outlook VML button so its red fill + white label survive Outlook's dark-mode
  colour transform (which previously repainted the button blue with a darkened,
  hard-to-read label). Other clients keep the CSS rounded button.
- **Cleanup actions menu** — the cleanup artifacts table now always shows the
  row actions (⋮) menu, instead of hiding it until hover, matching the
  findings / test cases / assets tables.
- **Editor hyperlinks** — typing (or a space) after a link no longer extends
  the hyperlink onto the new text, and clicking the link toolbar button while a
  link is selected now removes it (toggle off).
- **Report/download filenames with non-ASCII characters** no longer error when
  generating a report (or exporting an engagement) whose name has accented or
  non-Latin characters. Downloads now use an RFC 6266/5987 dual filename
  (ASCII fallback + UTF-8 `filename*`), so the real name renders and the header
  never fails to encode.
- **Admin users table** now shows each user's real platform role (Operator /
  Team Lead / Read-Only Admin / Admin / Read-Only) instead of labeling everyone
  who isn't an admin as "User".
- **Analytics 403 for Team Leads** — the stats/analytics scope check now honors
  a group-granted `view_all_engagements` permission (the standard 3-tier gate),
  so a user in a group with platform-wide view access can see any engagement's
  stats instead of getting a spurious 403.
- **Entity linking gaps** — the link-items action now offers every supported
  relationship consistently: the **Findings tab** can link **test cases**; the
  **Assets tab** can link **findings** and **test cases**; the finding detail
  view now actually links **assets** (the tab showed but did nothing); and the
  asset detail page now actually links **vault items** (same silent no-op).

## [1.5.2] — 2026-08-25

### Improved
- **Test-case Notes** — a test case's notes now render in a dedicated collapsible
  **Notes** section (above Evidence) through the Markdown viewer, instead of as
  plain text tucked in the sidebar.
- **Collapsible sections** on the finding and test-case view pages — every
  main content section (Executive Summary / Technical Analysis / Mitigation /
  References on findings; Description / Steps / Expected Result / Notes on test
  cases) now has a collapse toggle, and the **Evidence** section starts
  collapsed.

### Fixed
- **Cleanup tab badge** now shows the **total** number of cleanup artifacts,
  matching the other engagement tab badges, instead of only the count still
  pending.
- **ATT&CK AI suggestion** now honors the admin **AI TLS-verify** toggle, so
  technique auto-suggest works against a self-hosted AI endpoint with a
  self-signed certificate (it previously always verified).
- **Test-case category dropdown** now populates from the admin-configured
  dynamic test-case types (like findings/assets do) instead of a hardcoded
  list, on both the new- and edit-test-case pages.
- **Tags are now scoped per entity type** — a tag belongs to findings, test
  cases, OR engagements, so the Tags page tabs (and each picker) only show the
  relevant tags instead of one shared pool leaking across all tabs. Existing
  tags are kept and assigned to the type they were used with most.
- **Notes editor styling** — the collaborative notes editor (engagement Notes
  tab) now shares the standard editor's rendering styles, fixing **code blocks**
  (syntax highlighting / dark code theme) and **task-list checkboxes** (the
  themed indigo checkboxes) that had drifted out of sync and rendered unstyled.
- **PDF report generation** no longer crashes when a finding field contains a
  large markdown block (e.g. a code block taller than a page). Finding content
  now flows and paginates across pages instead of being forced onto one page,
  and long fields are no longer silently truncated.

## [1.5.1] — 2026-08-23

### Fixed
- **Notes** — the "Updated" timestamp on the notes tab no longer always reads
  "just now"; the time is now parsed as UTC (viewing a note never changes it).
- **Notification emails** — the call-to-action button now renders correctly in
  **Outlook** (padding/background moved onto the button cell), and the dark
  template now **stays dark** in dark-mode clients instead of being auto-inverted
  into an unreadable light-on-light state (declares `color-scheme: dark` and
  locks its surfaces with `bgcolor`; Apple Mail / iOS / Outlook honour this —
  Gmail still applies minor shifts but stays readable). The admin **Send test
  email** now uses this same template so you can preview it in your own client.
- **Activity feed — note edits** now show a **field-level diff** (what changed
  in the title/content) instead of dumping the entire note on every update,
  matching how finding and test-case edits already render. New notes still show
  their full content.

### Added
- **Template usage analytics** — finding and test-case templates now track how
  many times they've been applied. Each apply from the "Select a template"
  picker increments a usage counter; the picker and the Template Library both
  show the count and can **sort by most used** (a "Popular" toggle in the
  picker, a sortable **Used** column on the Templates page) — so you can see
  which templates actually get used.
- **Runbook usage analytics** — runbooks now track how many times they've been
  **applied to an engagement**, shown as a sortable **Used** column on the
  Templates page. Applying a runbook also counts a use for each test-case
  template it materializes, so template popularity reflects runbook applies too.

## [1.5.0] — 2026-08-20

### Improved
- **Notification emails redesigned** — per-user notification and automation
  emails now use a professional, branded template: the RedWire logo (embedded
  inline so it renders in every client), the dark theme with the indigo accent,
  a category badge, a details table, and a clear call-to-action button.
- **Friendly names everywhere** — the UI now shows a user's full name (falling
  back to their username) instead of the raw username, with the `@username`
  shown on hover. Applied across creator labels (findings, test cases, assets,
  cleanup, evidence, scan imports), the activity feed & logs, comments,
  notifications, and user pickers; avatar initials now use the full name too.
- **Planning inspector** — the selected engagement's team is now grouped by
  **engagement role** (Leads first, then other roles, unassigned last) instead
  of one flat list.
- **Command palette discoverability** — the global search dropped the misleading
  "Ctrl+K" hint (that shortcut opens the command palette, not the search). A VS
  Code-style **">" button** to the right of the search now opens the palette;
  Ctrl/⌘ K still opens it too.
- **Apply-template picker** — the "Select a template" modal now searches and
  pages the **whole** library on the server (debounced live search), replaces
  the crowded category chips with a funnel filter icon that reveals a
  **multi-select searchable category filter**, colors each result's category
  badge by its type (click a badge to toggle that category), and is wider.
- **Template editing** — the finding- and test-case-template edit pages now use
  the sticky bottom **"Unsaved changes"** save bar (Discard / Save) that appears
  only when there are edits, matching the finding editor, plus a navigation
  guard that warns before you leave with unsaved changes.
- **Engagements search** is now debounced (300ms), firing one request after you
  pause instead of one per keystroke — matching the Template Library search.
- **Template Library** — finding, test-case, and runbook lists are now
  **server-paged** with page controls, and search / status / category /
  "mine only" filters query the **full** library on the server (live search)
  rather than only the first 100 rows the page had loaded.
- **Client picker** — assigning an engagement's client now uses a **searchable
  list of existing clients** everywhere: the engagement overview Client card
  (available even when no client is set yet — previously the card and its edit
  button were hidden), and the new-/edit-engagement forms (replacing the plain
  dropdown).
- **Notifications popup** — hover a notification (bell icon) to read its full
  title and message in a tooltip, instead of the truncated preview.

### Fixed
- **Infrastructure** — infrastructure items can now be **edited** from the
  Infrastructure page (an Edit button on each card opens the create/edit dialog
  pre-filled). The update API existed but had no UI.
- **Template preview** — the finding/test-case preview modal now shows all
  content fields: findings gained the missing **References** and **Attack
  Techniques** sections, test cases gained **Attack Techniques**. All text
  fields render through the Markdown viewer.
- **Automations** — a "finding status changed" rule (e.g. "when a critical
  finding is marked Verified") no longer fires when a finding is first
  **created**, or when a finding is edited without changing its status. The
  status-change triggers now fire only on a real status transition. (This also
  enables the engagement/cleanup status-change triggers, which previously never
  fired.)
- **Notifications popup** — relative timestamps no longer always render "just
  now"; the created-at time is now parsed as UTC.
- **What's New modal** no longer reopens on every page navigation. It now only
  surfaces released entries (newer than last-seen, up to the running version), so
  a version skew between the changelog file and the running build can't leave an
  entry permanently un-dismissable.

## [1.4.0] — 2026-08-19

### License
- **RedWire is now licensed under Apache 2.0** (previously SSPL v1), and ships a
  NOTICE file. RedWire may now be used, modified, and redistributed — including
  in closed-source and commercial deployments — under Apache-2.0's permissive
  terms.

### Added
- **In-app help** — a `/help` guide hub with **User**, **Admin**, and **Plugins**
  guides (deep-linkable sections, live Mermaid diagrams, real in-app icons), plus
  a page-aware **?** button in the header that explains the current page and links
  into the relevant guide.
- **What's New** — the changelog is now reachable from the user menu.
- **Calendar timeline** — the planning timeline gains a **Calendar / Gantt toggle**
  and a custom **date-range filter**, with month navigation and per-day
  engagement chips.

### Improved
- **Custom-field editing** — text fields now edit with the rich Markdown editor
  and render as Markdown; findings and test-case edit pages moved custom fields
  into their own tab; custom-field sections (and evidence EXIF) collapse by
  default on detail views.
- **Faster large lists** — the Findings and Test Cases tabs use infinite scroll
  (the first page renders immediately, more stream in as you scroll) and no
  longer fire redundant per-row requests.
- **Faster engagement pages** — detail tabs load lazily via count/link endpoints,
  and profile-photo fetches are deduped and cached.
- **MCP server** migrated to the MCP 2.0 SDK.

### Fixed
- Findings tab now shows linked **test cases** in the links column.
- The Classification Marking card no longer renders empty on the edit-test-case
  page when no marking profile applies.

## [1.3.0] — 2026-08-13

A large feature release.

### Added
- **Custom fields** — admin-defined fields on assets, test cases, findings,
  clients, and engagements; usable as sortable table columns, searchable, in
  generated reports, and in the query builder.
- **Dashboards & widgets** — a much bigger query builder (20+ tables, richer
  operators, multi-source), a multi-query wizard for composite widget types,
  per-user activity series, and **tabbed global stats pages** with shared layouts.
- **Plugin system** — drop-in plugins with backend routers, frontend pages and
  in-page **extension slots** baked into the app, per-plugin migrations,
  lifecycle events, and RBAC.
- **Activity Feed** — the engagement *Logs* tab is now **Activity**, with a new
  **Feed**: a chronological, single-pane-of-glass stream of everything operators
  posted (comments, notes, findings, test cases, assets, evidence), with
  field-level **diffs** for finding/test-case edits. Search, type/action/author/
  date filters, sort, and paging.
- **Mermaid diagrams** — author ` ```mermaid ` blocks in any editor or markdown
  field; they render as live diagrams.
- **Notifications** — a full **/notifications** page (search, filters, sort,
  paging, per-item read/unread/delete), opt-in **per-user email notifications**
  as a styled HTML card, and a **password-changed security email**.
- **Scan history** — Nmap imports capture the exact command line and scan
  metadata (scanner, timing, host counts), kept as a revisitable per-engagement
  history.
- **Command palette + keyboard shortcuts** — Cmd/Ctrl+K, plus vim-style hotkey
  sequences.
- **Personal automations** — user-scoped automation rules alongside org rules.
- **Calendar views** — Day / Week / Month / **Gantt** toggle.
- **Attack-graph causal chains** — link test cases, findings, and vault items
  into cause→effect chains.
- **Version history + restore** for findings and test cases.
- **Tags on engagements**; **clipboard-paste uploads** + one shared dropzone
  across attachment surfaces; uploads persist across rebuilds.
- **AI & LDAP tooling** — custom headers / TLS-verify toggle / larger key field
  for AI providers; LDAP test-login + connection debug tracing.
- **In-app changelog** — a `/changelog` page and a one-time **"What's New"**
  popup after each update.
- **Per-feed TLS toggle** for internal / self-signed intel feeds.
- Engagement **Specs** (phases + dates), edit client info from the overview, a
  **"My Engagements"** filter, imports pre-scoped to an engagement, and `/health`
  build metadata surfaced in an admin **About** tab.

### Improved
- Global search now covers notes and comments.
- Query-builder filters use searchable entity pickers instead of raw IDs.
- @mentions show hover cards; mention notifications deep-link to the comment;
  comments are editable in threads.
- Scheduling: assign people to an engagement with a role; OoO exclusion uses a
  configurable time-overlap threshold.
- Clients: search + filter chips, sub-client actions, searchable parent picker.
- JSON report export includes entity relationships.
- Timestamps are localized consistently across the app.
- **Faster engagement pages** — detail tabs load their data only when opened
  rather than all up front; tab badges and the overview read lightweight count
  endpoints, and the findings / test-case tables batch their linked-note and
  linked intel/infrastructure lookups into a single request each instead of one
  per row.
- **Consistent page-title icons** — every top-level page now uses the same
  themed title-icon treatment.
- Profile photos load once and are cached instead of being re-fetched for every
  table row that shows the same author.

### Fixed
- Engagement tab counts show true totals (Assets no longer capped; Test Cases &
  Findings load the full list).
- Notes editor toolbar stays pinned while scrolling; list markers render;
  debounced note-edit logging restored.
- Faster engagements list for admins (fewer redundant permission fetches).
- Calendar weekend default + self Out-of-Office creation; widget tooltip
  clipping/theming; client tree badge rollup; several broken activity-log links.
- Pinned the MCP SDK so fresh builds don't pull a breaking 2.0 API.

## [1.2.0] — 2026-06-11

### Security
- Coordinated-disclosure hardening release: vault field encryption at rest and
  on import; auth/session hardening (HttpOnly refresh cookie, one-time TOTP,
  token-revocation fixes, rate-limited password reset with off-request email);
  plugin route authentication + runtime disable gate; automation template
  escaping and field constraints; input size caps (uploads, imports,
  comments/notes); server-side CSPRNG registration codes; profile-photo and
  `/uploads` lockdown; and more.

### Added
- **Report classification & portion marking** plus deep report customization.

## [1.1.0] — 2026-05-20

### Security
- Coordinated-disclosure security release (credited to the Lockheed Martin Red
  Team) — hardening across authentication, uploads, and API input validation.

## [1.0.0] — 2026-05-11

- Initial public release of the RedWire red-team operations platform:
  engagements, findings (CVSS-scored), assets, evidence, credential vault,
  cleanup artifacts, runbooks, reporting, scheduling, discussions, and team
  collaboration.
