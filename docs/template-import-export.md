# Template & Runbook Import / Export — Design

Status: **IMPLEMENTED 2026-12-14** (Unreleased). Captured 2026-08-19; the
design below is kept as written, with the decisions and deviations listed here.

## As built

Code: `backend/routers/template_transfer.py`, `backend/schemas/template_transfer.py`,
`backend/tests/test_template_transfer.py`; frontend
`frontend/src/lib/hooks/use-template-transfer.ts`,
`frontend/src/components/templates/template-transfer.tsx` (wired into
`library-tab.tsx`).

Open questions, resolved:
1. **Status:** imported rows are **DRAFTs owned by the importer** and go through
   the normal review. *Publish on import* (created rows PUBLISHED, with a
   revision written as on publish) is offered and allowed only when the caller
   may publish directly to every library the import writes: the library's
   manage permission (`manage_finding_templates` / `manage_testcase_templates` /
   `runbook_edit`), or review switched off for it. A runbook import writes
   runbooks *and* test case templates, so it needs both.
2. **Conflicts:** per item, keep existing / replace. No per-field merge.
3. **Export scope:** the ticked rows (`ids`), or the tab's current filtered list.
4. **Filters:** the filtered-list export takes the tab's `q`, category /
   `runbook_type`, `status` and `mine`.

Deviations from the design:
- **Permissions are permissions, not roles.** Every route needs
  `template_view` (the Templates page). Export holds only rows the caller can
  read in the library (published / archived, own drafts and submissions,
  submissions for the library's reviewers); a runbook step whose test case the
  caller can't read is exported from the runbook's approved (frozen) copy, or
  left out with its children moved up. Import creates rows like the create
  endpoints (any `template_view` holder). **Replace** follows the row's edit
  rules: own draft, or a published row with the library's manage permission;
  submitted and archived rows are never replaced (a replace decision on one is
  a 403 for the whole import).
- **Matching** is case-insensitive and trimmed, against the rows the caller can
  read only (so a name never reveals someone else's draft). Several matches:
  published, then draft, submitted, archived, oldest first.
- **Export is `POST /template-transfer/export`** (JSON body), not a GET: a
  selection of up to 1000 ids doesn't fit a query string.
- **Preview** returns `can_replace` per conflict, `existing_status`,
  `can_publish` and `warnings`; runbook rows list `missing_templates`, test
  cases list `used_by`. The runbook `items` field diffs as an indented outline.
- **Runbook test cases** are reuse-or-create only (no replace from a runbook
  import). Existing ones are reused only when the caller may link them (as the
  runbook editor allows: published, own, or `runbook_edit`). New ones are
  created only for the runbooks actually written; a test case in the file that
  no runbook uses is skipped with a warning. Test cases are keyed by template
  (not title) on export, so two templates sharing a title both travel.
- **Export always imports:** rows sharing a name are exported as `name (2)`,
  `(3)`... (the one an import would match first keeps the plain name), an empty
  test case category as `General`, and steps nested deeper than 16 levels
  move up to level 16. Each change is listed in `export_warnings` (left out
  when empty; the UI shows them as toasts and doesn't save them in the file).
- **One bad entry doesn't refuse the file:** an entry failing its own
  validation (missing / over-long field, unknown key, runbook too wide or too
  deep) or repeating an earlier entry's name is left out and named in the
  preview's and the result's `warnings`. The envelope (kind, version, type,
  array sizes, total steps) is still all-or-nothing (422).
- **Dangling steps** are skipped and their children move up to the skipped
  step's parent (rather than dropping the subtree).
- **Published runbooks** (published on import, or a replaced published one)
  pass approve's gate (every step's template published) and are frozen, as
  approve / edit-published do; a failure there is a 409 and rolls the whole
  import back.
- **Finding template defaults** (from the defaults work landing alongside):
  `default_severity`, `default_cvss_score`, `default_cvss_vector`,
  `default_score_model`, `default_score_inputs` and `default_tags` (tag
  **names**; mapped to existing finding tags on import, unknown ones dropped
  with a warning). Score inputs are re-evaluated server-side on import.
- **Untrusted input:** the body is read with a byte cap
  (`TEMPLATE_IMPORT_MAX_BYTES`, 16 MB) and a raw nesting-depth check before
  validation; unknown keys are refused (`extra="forbid"`, so no ids or
  statuses can be smuggled in; on an entry, that entry is skipped); every string is capped; 1000 templates per
  array, 500 runbooks, 500 steps and 16 levels per runbook, 5000 steps in all.
- **Audit:** one `imported_templates` activity-log entry (resource type
  `template`) per import, after the commit, with the counts.


## Goal

Add **Import** and **Export** to the Template Library (`/templates`) for the three
shareable template types:

- **Finding templates**
- **Test-case templates**
- **Runbooks** — exporting a runbook must also carry the **test-case templates**
  it references; importing one must **reuse test-case templates that already
  exist** (matched by name) rather than duplicating them.

On import: **dupe-check by name**, show a **diff** for conflicts, and let the
user choose **which to keep** (existing vs. imported) per item.

## Data model (today)

| Type | Name key | Content fields | Relationships |
|---|---|---|---|
| `FindingTemplate` | `title` | `category`, `description`, `impact`, `mitigations`, `references`, `internal_notes`, `attack_technique_ids[]`, `status` | — |
| `TestCaseTemplate` | `title` | `category`, `description`, `steps`, `expected_result`, `internal_notes`, `attack_technique_ids[]`, `status` | — |
| `Runbook` | `name` | `description`, `runbook_type`, `status` | `RunbookItem[]` |
| `RunbookItem` | — | `sort_order` | `template_id → testcase_templates`, `parent_id → runbook_items` (tree) |

Notes:
- `status ∈ {DRAFT, SUBMITTED, PUBLISHED}`; visibility = PUBLISHED to all, own
  DRAFTs to the creator, SUBMITTED to managers.
- `RunbookItem` forms a **tree** via `parent_id` + `sort_order`. Creation uses
  `temp_key` / `parent_temp_key` to rebuild the tree in one POST
  (`RunbookItemCreate`).
- Manage roles: `ADMIN`, `READ_ONLY_ADMIN`, `TEAM_LEAD` (`_can_manage`).
- List endpoints already support `q`/`category`/`status`/`skip`/`limit` and
  answer `{items, total}` (the paged Template Library uses the total).

## Export format (portable JSON)

Single self-describing document. `type` drives which arrays are populated.
Runbook exports embed the referenced test-case templates so an import on a
fresh instance can recreate anything missing.

```json
{
  "kind": "redwire-template-export",
  "version": 1,
  "type": "finding | testcase | runbook",
  "exported_at": "2026-08-19T00:00:00Z",

  "finding_templates": [
    { "title": "...", "category": "...", "description": "...",
      "impact": "...", "mitigations": "...", "references": "...",
      "internal_notes": "...",
      "attack_technique_ids": ["T1059"] }
  ],

  "testcase_templates": [
    { "title": "...", "category": "...", "description": "...",
      "steps": "...", "expected_result": "...",
      "internal_notes": "...",
      "attack_technique_ids": ["T1595"] }
  ],

  "runbooks": [
    { "name": "...", "description": "...", "runbook_type": "...",
      "items": [
        { "template_title": "Port scan", "sort_order": 0, "children": [
          { "template_title": "Service enum", "sort_order": 0, "children": [] }
        ] }
      ] }
  ]
}
```

Rules:
- Runbook `items` are a **nested tree**; each node references its test-case
  template **by `template_title`** (not id — ids aren't portable across
  instances). The full defs of every referenced test case go in
  `testcase_templates` so the importer can create any that are missing.
- `internal_notes` (the templates' operator-only notes, added 2026-12) is
  optional and still version 1: the file is for the team, not a client. Export
  leaves the key out when the notes are empty, so a library without notes
  still imports into an instance that predates the key (documents refuse
  unknown keys); a file that carries notes needs an instance that knows it.
- Export omits per-instance/workflow fields: `id`, `status`, `submitted_at`,
  `published_*`, `review_note`, `created_by`, timestamps. Imported rows get a
  fresh identity.
- Export scope: everything the caller can **see** (PUBLISHED + own). Reasonable
  default; a future "selected only" mode can pass ids.

## Backend — unified transfer router

New `routers/template_transfer.py`, `prefix="/template-transfer"`, registered in
`main.py`. Three endpoints, `type`-driven.

### `GET /template-transfer/export?type=finding|testcase|runbook`
- Auth: any authenticated user (exports what they can see).
- Builds the JSON above. For `runbook`: flat `RunbookItem`s → nested tree
  (`parent_id` + `sort_order`), collect referenced test cases into
  `testcase_templates`.
- Returns JSON; frontend downloads it as a `.json` blob.

### `POST /template-transfer/import/preview`
- Body: the exported document.
- Auth: **manage roles only** (import writes shared templates).
- Match **by name** (`title` / `name`), case-insensitive/trimmed.
- Returns a preview the UI renders:

```json
{
  "type": "finding",
  "items": [
    { "name": "SQLi", "action": "new",       "incoming": { ...fields } },
    { "name": "XSS",  "action": "identical",  "existing_id": "..." },
    { "name": "IDOR", "action": "conflict",   "existing_id": "...",
      "diff": { "description": { "old": "...", "new": "..." },
                "impact":      { "old": "...", "new": "..." } },
      "incoming": { ...fields } }
  ]
}
```

For `type=runbook` the preview has two sections:

```json
{
  "type": "runbook",
  "testcases": [
    { "title": "Port scan",    "action": "exists" },
    { "title": "New enum step", "action": "new" }
  ],
  "runbooks": [
    { "name": "External Recon", "action": "new" },
    { "name": "Web App",        "action": "conflict", "existing_id": "..." }
  ]
}
```

`action` values: `new` (create), `identical` (all fields equal — skip silently),
`conflict` (same name, ≥1 field differs — user decides), `exists` (runbook
test-case already present — reuse).

### `POST /template-transfer/import`
- Body: the exported document **+ decisions**:
  `{ "decisions": { "<name>": "keep_existing" | "replace" }, ... }`
  (default for unspecified conflicts: `keep_existing`).
- Auth: manage roles.
- Apply, all in one transaction:
  - **new** → create (status `PUBLISHED`, `created_by = importer`).
  - **conflict + replace** → overwrite the existing row's content fields.
  - **conflict + keep_existing** / **identical** → skip.
  - **Runbook**:
    1. For each referenced test-case (`testcase_templates`): match existing by
       `title` → **reuse its id**; else create it (respecting its own decision).
    2. Resolve every `items[].template_title` → a real `template_id` from step 1.
    3. Runbook by name: `new` → create with the item tree (mirror
       `create_runbook`'s `temp_key`/`parent_temp_key` build); `conflict +
       replace` → replace items; `keep_existing` → skip.
- Returns counts: `{ created, updated, skipped, testcases_created, testcases_reused }`.

### Field-diff helper
Reuse the shape of `compute_changes_dict` (`{field: {old, new}}`) but comparing
**existing vs. incoming** content fields only (ignore workflow/identity fields).
`identical` when the diff is empty.

## Frontend — Template Library UI

### Buttons
Per tab (Findings / Test Cases / Runbooks) header, next to "New Template":
- **Export** (`Download` icon) → `GET export?type=…` → save `redwire-<type>-templates.json`.
- **Import** (`Upload` icon) → hidden `<input type=file accept=.json>` → read →
  `POST import/preview` → open the **Import Review** modal.

### Import Review modal
- **Summary chips**: `N new · M conflicts · K identical` (+ for runbooks:
  `X test cases new · Y reused`).
- **Conflicts list**: each row = name + a compact **field diff** (old → new,
  reuse `computeLineDiff` used in the Activity feed) + a **toggle**:
  `Keep existing` ⟷ `Replace with imported` (default *Keep existing*).
- **New list**: collapsed count (all created; no decision needed).
- **Runbook mode**: also show the test-case section (new vs. reused) so the user
  sees that existing test cases are reused, not duplicated.
- Footer: `Import N items` → `POST import` with decisions → toast summary →
  invalidate the relevant query keys (`finding-templates-paged`,
  `testcase-templates-paged`, `runbooks-paged`, and the grand-total queries).

### Reuse
- Diff rendering: `computeLineDiff` (already used by the Activity feed).
- File download: Blob + object URL (same pattern as other JSON exports).

## Permissions
- **Export**: any authenticated user.
- **Import (preview + apply)**: manage roles only (`ADMIN`, `TEAM_LEAD`; not
  `READ_ONLY_ADMIN` for apply since it writes). Preview may allow
  `READ_ONLY_ADMIN`.

## Edge cases / decisions
- **Name match** is case-insensitive + trimmed; exact-name only (no fuzzy).
- **Test-case category** is required on the model — importing a test case (incl.
  via runbook) must carry a `category`; reject/skip with a clear error if absent.
- **attack_technique_ids** copied as-is (plain MITRE ids; portable).
- **Dangling runbook item**: an item whose `template_title` isn't in the
  document's `testcase_templates` **and** doesn't exist → skip that node, warn.
- **Import status**: created rows are `PUBLISHED` (they're being shared as
  ready-to-use). Alternative: import as `DRAFT` owned by importer — decide before
  building.
- **Large imports**: cap items (reuse `MAX_RUNBOOK_ITEMS` / a list cap) and wrap
  apply in a single transaction so a partial failure rolls back.

## Open questions (resolve before building)
1. Imported template **status**: `PUBLISHED` vs `DRAFT`-owned-by-importer?
2. Conflict granularity: **per-item** keep/replace (this design) vs. per-field
   merge (more work — probably not worth it).
3. Export scope: all-visible (this design) vs. "export selected/filtered set".
4. Should Export respect the current tab's active search/filters?
