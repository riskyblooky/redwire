# RedWire — Developer Onboarding & Architecture Map

> Orientation guide for any human or agent picking up development on RedWire.
> Read this first, then `CLAUDE.md` for the hard conventions, then the relevant
> skill in `.claude/skills/` for the area you're working in.
>
> **Last mapped:** 2026-06-03 (against `main`). Treat counts as approximate —
> verify against the tree before relying on them.

---

## 1. What RedWire is

A **self-hosted red-team operations management platform** built and maintained by
a single developer for internal/production use. It manages the full lifecycle of
offensive-security engagements:

engagements → assets/infra → findings (CVSS-scored) → evidence → credential vault
→ cleanup artifacts → runbooks → test cases → reporting (PDF/HTML/Markdown/Word/JSON) → team
collaboration, with an MCP server and a plugin system layered on top.

Companion docs at repo root:
- `README.md` — public-facing overview & quick start
- `GETTING_STARTED.md` — first-run setup
- `FEATURES.md` / `feature_analysis.md` — feature inventory & deeper analysis
- `MIGRATION.md` — data/version migration notes
- `SECURITY.md` — security policy, GHSA acknowledgements
- `todo.md` — **the live backlog / current focus** (check this for what's in flight)
- `CLAUDE.md` — binding conventions (the source of truth for *how* to write code here)

---

## 2. Tech stack (one-liner)

| Layer | Stack |
|-------|-------|
| Backend | Python **FastAPI** (async), **SQLAlchemy 2.x**, PostgreSQL 15, Redis, SeaweedFS (S3), Alembic. Async driver `asyncpg`; migrations use sync `psycopg2`. |
| Frontend | **Next.js 15** (App Router), React 19, TypeScript, **Tailwind v4** (no config file — `@theme {}` in `globals.css`), shadcn/ui (slate; per-user **palettes + accents**), **TanStack Query**, Zustand, sonner, TipTap. |
| Infra | Docker Compose (dev + prod), Nginx reverse proxy, Certbot. |
| Extras | `mcp-server/` (Starlette + SSE) exposes RedWire as MCP tools; plugin system loads from `backend/plugins/`. |

Rough scale: ~45k LOC of backend Python, ~220 TS/TSX files, **47 routers**,
**49 models**, **~50 frontend query-hook files**, **93 Alembic migrations**.

---

## 3. Repo layout (the parts that matter)

```
backend/
  main.py            App entry — lifespan, CORS, middleware, router registration, OpenAPI tags
  database.py        Async engine, Base, AuditMixin, get_db dependency
  rate_limit.py      slowapi limiter
  plugin_loader.py   Plugin discovery/load/mount
  auth/              jwt, password, totp, crypto, ldap_auth, saml_auth, rbac, permissions, dependencies
  models/            SQLAlchemy models — UUID PKs, AuditMixin
  schemas/           Pydantic request/response (~31 files)
  routers/           FastAPI routers — prefix declared ON the router
  utils/             storage, vault_crypto, collaboration (activity logs), reports/ (one module per report format),
                     automation_engine, event_bus, email_service, ssrf, hash_utils, versioning,
                     yjs_server (collab), parsers/
  plugins/           servicenow_cmdb, shodan_enricher (each: plugin.yaml + __init__.py + router.py)
  alembic/versions/  Migrations — filename: YYYY-MM-DD_<revid>_<desc>.py
  seed_*.py          Seed scripts (defaults, rbac, permissions, templates, skills, demo, test data)
frontend/src/
  app/               App Router pages (engagements, findings, assets, reports, templates, admin, …)
  components/        UI (shadcn under components/ui)
  lib/
    api.ts           THE axios instance (JWT inject + refresh-race protection) — never make ad-hoc instances
    types.ts         Shared TS types
    hooks/           One use-<resource>.ts per resource (hook + exported TS interfaces)
  stores/            Zustand: auth-store, engagement-store
  middleware.ts      Route gating via has_session cookie
mcp-server/          server.py (forwards session JWT to backend)
nginx/               Nginx config + Certbot volumes
scripts/             deploy_server.sh, seed_*.sql, init-ssl.sh, generate_encryption_keys.py, sync_templates.sh
auth-test/           OpenLDAP + Keycloak fixtures for SSO/LDAP testing
```

---

## 4. How the backend boots (`main.py` lifespan)

The `lifespan` context manager (not the legacy `@app.on_event` hooks) does the real work, **in order**:

1. **Validate at-rest encryption keys, fail closed** — `vault_crypto.validate_key()` and
   `totp_crypto.validate_key()`. The app **refuses to start** unless `VAULT_ENCRYPTION_KEY`
   and `TOTP_ENCRYPTION_KEY` are set and are valid Fernet keys (GHSA-pg99-33rm-7wgq).
   Never silently derive them from `JWT_SECRET`.
2. **Discover + load + mount plugins** from `plugins/` (`plugin_registry`).
3. **Seed**: admin user (from env) → default groups/roles → `seed_all_defaults()`
   (tags, types, skills, templates…). Seed failures log a WARN and do **not** block startup.
4. **Background tasks**: Bloom filter load (`hash_utils.bloom_service`, millions of rows — async,
   non-blocking) and intel-feed refresh. Both cancelled cleanly on shutdown.

Other app wiring:
- **CORS**: origins from `CORS_ORIGINS` env (comma-separated); defaults to localhost if unset.
  `allow_credentials=True` (needed for the HttpOnly refresh cookie).
- **`update_last_active` middleware**: throttled (once/60s per user) write of `User.last_active`,
  skipping `/health`, `/docs`, `/uploads/`, `/ws`, etc.
- **`/uploads` static mount**, `/health`, `/docs`, `/redoc`.
- **Rate limiting** via slowapi (`app.state.limiter`).

---

## 5. Auth model (read before touching auth)

- **Access token**: short-lived JWT, stored in `localStorage`, sent as `Authorization: Bearer`.
- **Refresh token**: **HttpOnly cookie** set by `/auth/login`; JS calls `/auth/refresh` with
  `withCredentials: true` and reads the new access token from the JSON body (GHSA-gv65-p25x-qrqj).
  > ⚠️ `CLAUDE.md` says "JWT tokens are in localStorage" — that's true for the **access** token
  > only. The **refresh** token moved to an HttpOnly cookie. Don't "fix" the access-token-in-
  > localStorage unless explicitly hardening token storage; do respect the cookie flow.
- **Frontend refresh** (`lib/api.ts`): reactive 401 retry with race protection + a proactive
  refresh every 28 min. Auth endpoints (`/auth/login|register|verify-2fa`) are excluded from the
  retry loop.
- **API tokens**: long-lived tokens (`ro`/`rw` scopes) resolved in `auth/dependencies.py`
  (`_resolve_api_token`) — an alternative to JWT for scripting/automation.
- **SSO/Directory**: SAML (`saml_auth.py`) + LDAP (`ldap_auth.py`); TOTP 2FA (`totp.py`,
  secrets encrypted via `auth/crypto.py`).

### RBAC / permission checks (`auth/rbac.py`, `auth/dependencies.py`)
- Every endpoint: `current_user: User = Depends(get_current_user)` unless explicitly public.
- Engagement-scoped writes: `await check_engagement_permission(user_id, engagement_id, "<perm>", db)`.
- Helpers: `check_engagement_role`, `resolve_engagement_scope` / `scope_to_assignments`
  (for filtering list queries to a user's assigned engagements), `can_modify_resource`,
  `require_roles`, `require_write`.

---

## 6. Backend conventions (the short version — full rules in `CLAUDE.md`)

- Routers declare their **own** prefix: `APIRouter(prefix="/foo", tags=["foo"])`; `main.py`
  calls `app.include_router(foo.router)` with **no app-level prefix**.
- Models: `str(uuid.uuid4())` PKs, inherit `AuditMixin` (never redeclare `created_at`/`updated_at`).
- Significant create/update/delete → `create_activity_log` (`utils/collaboration.py`) for audit trail;
  versioned resources also snapshot via `utils/versioning.py`.
- **Never f-string raw SQL** — ORM or `sa.text(...)` with bound params only.
- Enum values are **UPPERCASE** to match the Postgres enum convention (`CRITICAL`, `OPEN`).
- Adding a new resource end-to-end? Follow the **`new-feature`** skill checklist.

### Migrations (see **`alembic`** skill)
- `docker compose -f docker-compose.dev.yml run --rm backend alembic revision --autogenerate -m "..."`, then **rename** the
  file to `YYYY-MM-DD_<revid>_<desc>.py`, review, apply.
- New column on a populated table → `nullable=True` or `server_default`.
- Renaming an enum value → `ALTER TYPE ... RENAME VALUE` guarded by an existence check
  (pattern: `2026-04-28_..._fix_enum_casing_and_missing_cols.py`).

---

## 7. Frontend conventions (short version — full rules in `frontend-conventions` skill)

- Default-import `api` from `lib/api` (axios). **Never** build ad-hoc axios instances — they bypass auth.
- One TanStack Query hook file per resource: `lib/hooks/use-<resource>.ts`; export the resource's
  TS interfaces from the same file.
- List queries: `staleTime: 30_000`. QueryClient default (`providers.tsx`): `staleTime: 60_000`,
  `refetchOnWindowFocus: false`.
- Mutations invalidate by **broad** query key (`['findings']`) — TanStack matches partials.
- Toasts: `sonner` (dark theme already wired).
- **Themes:** always `.dark`, plus a per-user palette (`aurora`/`operator`/`half-dark`/`light`) and accent
  set as `data-palette`/`data-accent` on `<html>`. Palettes redefine the `slate-*` scale and the semantic
  tokens, so use those (`bg-card`, `text-muted-foreground`, `hover:bg-accent` preferred in new shared
  components) — never raw hex or `gray-*`/`zinc-*`, which don't follow the palette. Severity colours come from
  `src/lib/severity.ts` (Critical=red-500, High=orange-500, Medium=yellow-500, Low=blue-400, Info=slate-400).
- Route gating is via `has_session` cookie in `middleware.ts` + the `use-navigation-guard` hook.

### Page building blocks (use these; Vitest guards check several of them)

- **App shell.** `AppShellHost` (`components/layout/dashboard-layout.tsx`) is mounted once in
  `providers.tsx` and stays up across navigations (sidebar state, reminders, nav permissions).
  Pages still wrap themselves in `<DashboardLayout>`, which is a pass-through under the host — keep
  doing that, and don't add per-page shell state.
- **Loading and failure.** A screen that reads a query's `isLoading` must also handle `isError`:
  `if (q.isLoading) return <Skeleton…/>; if (q.isError) return <QueryError error={q.error}
  onRetry={() => q.refetch()} />;` (`components/ui/query-error.tsx`; `compact` inside cards/widgets;
  no Retry on 403/404). Never let a failed load render as an empty list or a blank form that can be
  saved back. Guard: `lib/__tests__/query-error-guard.test.ts` (justified exceptions in its `ALLOWED`).
- **Skeletons, not spinners.** While a list or record loads, draw placeholders the size of the real
  content so nothing jumps: `TableRowsSkeleton`, `CardGridSkeleton`, `DetailHeaderSkeleton`, `DetailPageSkeleton` (a whole record page) in
  `components/ui/skeletons.tsx` (built on `components/ui/skeleton.tsx`). Draw as many rows as will
  arrive: `useExpectedRows` (`lib/hooks/use-expected-rows.ts`, rule in `lib/expected-rows.ts`) takes a
  known count (engagement tabs read the tab badges, `useEngagementCounts`; 0 → no rows, just the empty
  state's `emptyHeight`) or, for lists with no count before their first load, remembers the last
  rendered count, total and average row height per user in a `redwire_rows_*` pref; capped at the page
  size. Size the pieces in px to the measured real ones (`rowHeight` / `headerHeight` / `gap`,
  `cardHeight`, container borders) so the skeleton block is as tall as the loaded list, and keep the
  pager's place with `<ListPagination … total={expected.total ?? 0} placeholder />` while loading.
  Wrap the skeleton/content switch in `<LoadSwap loading={…}>` (`components/ui/load-swap.tsx`): when the
  guess is still off it slides the height (200ms, content fades in) on the loading → loaded swap only,
  never under reduced motion. Reserve height for other late-arriving bars and counts too.
- **Server-paged lists.** `useListParams` keeps filters / sort / page in the URL; `useListPaging`
  (`lib/hooks/use-list-paging.ts`) turns them into the request window (`paging.request` →
  `{skip, limit}`) and the pager props (`{...paging.pager}` → `<ListPagination>`), in the user's
  pages / infinite-scroll mode. Always pass `maxRows: LIST_ROW_CAPS.<list>.max`
  (`lib/list-row-caps.ts`, one entry per list naming its routes): it must not exceed the endpoint's
  `limit` cap. Guards: `lib/__tests__/list-row-caps.test.ts` and `backend/tests/test_list_row_caps.py`.
  Where a list is capped some other way (a picker, a "first N"), say so in the UI — no silent cut-offs.
- **Saved views.** Global lists (findings, test cases, assets, engagements) render
  `<SavedViewsBar resource="…" explicit={{ sort, dir }} />` (`components/lists/saved-views-bar.tsx`,
  hooks in `lib/hooks/use-saved-views.ts`). A view is the list's URL query; pass in `explicit` any
  state the URL omits because it equals the browser default, or the view won't keep it.
- **Truncated record names.** A record name that can be cut off gets its full text on hover, the
  sidebar pinned-item way (`components/ui/record-label.tsx`). `<TruncatedText text="…" detail="Finding ·
  Meridian" />` is one truncated line whose tooltip opens only when the text is actually cut off
  (measured on hover / focus; `as="p"`, children for highlighted text). `<RecordLabel title sub kind
  context href icon alwaysTooltip />` is the two-line form (title + muted engagement / context line,
  tooltip "<full title>" over "<kind> · <context>") for rows that show a record and its engagement;
  `RecordLines` / `RecordTooltipBody` are its pieces for rows that own their trigger (the sidebar's
  `NavRow`). Build the detail line with `recordDetail(kind, context)`. Neither changes a row's height.
- **Page reminders.** `<PageReminder slot="page.findings" />` (`components/page-reminder.tsx`) draws
  the admin-set banner for that slot, or nothing. Slots are declared in `backend/utils/page_reminders.py`
  (`SLOTS`: `page.*` and `engagement.<tab>`); the shell loads them all before showing the page.
- **Menus that open dialogs.** A `DropdownMenuItem` / `ContextMenuItem` whose handler opens a Dialog,
  AlertDialog or confirm must defer it until the menu has closed:
  `onSelect={() => afterMenuClose(() => setOpen(true))}` (`lib/after-menu-close.ts`). Opened
  synchronously, Radix leaves `pointer-events: none` on `<body>` after the dialog closes and the page
  stops taking clicks. `RowActionsMenu` already defers its actions. Guarded by a Vitest test.
- **Sidebar pins.** `RowActionsMenu pin={{ kind, id, label, engagementId, engagementName }}` adds
  "Pin to sidebar" to a row menu; a hand-built menu uses `<PinMenuItem …>` and a record header
  `<PinButton …>` (`components/layout/pin-button.tsx`). Kinds are `RECORD_KINDS` in `lib/sidebar.ts`
  (the server's `PinKind` must match). A mounted `PinButton` also names the page's record for the
  palette's "Pin this page" and Alt+Shift+P (`lib/current-record.ts`); one on a list row passes
  `register={false}`.
- **Esc out of a full-screen view.** `useEscToExit(active, onExit)` (`lib/hooks/use-esc-to-exit.ts`,
  logic in `lib/esc-stack.ts`): the innermost active view exits first; Radix layers, open
  listboxes / menus / dialogs and text fields keep their own Esc. Used by the attack graph.
- **"Also editing" warning.** An editor that doesn't co-edit live calls `useEditPresence(type, id)`
  (`lib/hooks/use-collaboration.ts`) and renders `<EditLockBanner otherEditors={…} />`. Library types
  (templates, runbooks, report layouts / themes) are presence-only channels in `routers/websocket.py`
  (`_LIBRARY_PRESENCE_MODELS`, joined only by users who can read the item).

---

## 8. Feature areas → where the code lives

Each row is roughly: **router** (`backend/routers/`) ↔ **model(s)** (`backend/models/`) ↔
**hook** (`frontend/src/lib/hooks/use-*.ts`) ↔ **page** (`frontend/src/app/`).

| Area | Backend router(s) | Notes |
|------|-------------------|-------|
| Auth / users / admin | `auth`, `users`, `admin`, `permissions`, `auth_settings`, `api_tokens` | JWT, TOTP, LDAP/SAML, RBAC, registration codes |
| Engagements | `engagements`, `engagements_transfer` | core scope; transfer = reassign ownership |
| Findings | `findings`, `tags`, `discussions` | CVSS-scored; evidence + threaded discussion |
| Assets / infra | `assets`, `infra` | hosts, ports, infra items + per-infra vault |
| Vault | `vault` | Fernet-encrypted secrets, engagement-scoped |
| Evidence | `evidence`, `markdown_images` | Object-store-backed uploads |
| Cleanup | `cleanup_artifacts` | post-engagement teardown tracking |
| Test cases / runbooks | `testcases`, `testcase_templates`, `runbooks`, `skills` | repeatable procedures |
| Reporting | `reports`, `report_layouts`, `report_layout_templates`, `report_themes` | PDF, Markdown, HTML — `utils/reports/` (`content.py` + one module per format; PDF split by report part under `pdf/`) |
| Templates | `templates` (findings), `testcase_templates`, `configurable_types`, `clients` | reusable definitions & custom types |
| Intel | `intel`, `attack_graph`, `attack_techniques` | feeds, ATT&CK mapping, graph layout |
| Offensive tooling | `spray`, `wordlist`, `imports` | password spray tracking, wordlists, scan imports (`utils/parsers/`) |
| Collaboration | `notes`, `notifications`, `calendar`, `discussions`, `websocket` | real-time via `utils/yjs_server.py` |
| Automation | `automations` | `utils/automation_engine.py` + `event_bus` |
| AI | `ai` | in-app chatbot, `models/ai_settings.py` |
| Dashboards / analytics | `dashboard_widgets`, `analytics`, `stats`, `search` | |
| Plugins | `plugins` | drives `plugin_loader.py` registry |

---

## 9. Plugins & MCP

- **Plugins** (`backend/plugins/`): each = `plugin.yaml` manifest + `__init__.py` + optional
  `router.py`. Discovered/loaded/mounted at startup; can subscribe to the `event_bus` and define
  settings. Examples: `servicenow_cmdb`, `shodan_enricher`. See the **`plugins`** skill.
- **MCP server** (`mcp-server/server.py`): Starlette + SSE; forwards the session JWT to the backend
  so the in-app chatbot (and, if an admin routes it, external LLM clients such as Claude Desktop)
  can call RedWire as tools. Production nginx doesn't route it by default.
  See the **`mcp-server`** skill.

---

## 10. Running it locally (see **`dev-workflow`** skill for full detail)

```bash
docker compose -f docker-compose.dev.yml up -d   # full dev stack (plain `docker compose` is the prod file)
```

Dev ports (all bound to `127.0.0.1` except Nginx):

| Service | Port |
|---------|------|
| Frontend (Next.js) | 3000 |
| Backend (FastAPI) | 8000 (`/docs` for Swagger) |
| Postgres | 5432 |
| Redis | 6379 |
| SeaweedFS | 8333 (S3 API) |
| MCP server | not published (reached through nginx) |
| Nginx | 8080 (http) / 8443 (https) |

**SSO/LDAP testing overlay** (adds OpenLDAP + Keycloak):
```bash
docker compose -f docker-compose.yml -f docker-compose.auth-test.yml up -d
```
Fixtures live in `auth-test/`.

> Env: copy `.env.example` → `.env`. `VAULT_ENCRYPTION_KEY` + `TOTP_ENCRYPTION_KEY` **must** be set
> (app fails closed without them). Generate with `scripts/generate_encryption_keys.py`.

---

## 11. Production & deploy (see **`prod-build`** skill)

- `docker-compose.yml` (the default file is prod) + Nginx + Certbot (Let's Encrypt). Deploy via `scripts/deploy_server.sh`.
- **Deploy target is a 4GB VPS.** Frontend prod build heap capped at 2GB
  (`NODE_OPTIONS=--max-old-space-size=2048` in the Dockerfile) — don't raise it.
- Internal services (postgres/redis/seaweedfs/mcp) have **no public port bindings** in prod. Don't add them.
- The deploy script **wipes** `frontend/src`, `frontend/public`, `backend/app`, `backend/alembic`
  before extracting `redwire_migration_package.zip`. Don't keep anything in those dirs that isn't in
  the zip. (Package build steps are in the **`git-workflow`** skill.)
- **`VAULT_ENCRYPTION_KEY` must be backed up separately from the DB.** Losing it = losing all vault data.
  Key rotation: `backend/rotate_encryption_keys.py` (accepts `OLD_*_ENCRYPTION_KEY`).

---

## 12. Security workflow (this is a security product — it has its own GHSA process)

- `SECURITY.md` holds the policy + acknowledgements; `.claude/security-advisories/` holds triage queues.
- Inbound vuln reports follow the **`vulnerability-response`** skill (triage → fix in a private
  advisory fork → publish GHSA → request CVE → land fix → update acknowledgements). The
  **`vulnerability-fix-loop`** skill is the per-advisory execution loop.
- **Advisory fix landing**: patches land in the GitHub-generated **temporary private fork**, never
  directly in `redwire-public`; the maintainer owns all remote ops on the public repo. (The temp fork
  has API quirks: `gh pr create` 500s and `gh pr comment` is forbidden — create/comment via web UI,
  then `gh pr edit` to overlay title/body.)
- Auditing/fixing: **`find-and-fix-vulnerabilities`** (grep recipes) + **`security-patterns`**
  (correct-by-construction patterns). Notable hardening already in place: SSRF guard (`utils/ssrf.py`),
  fail-closed key validation, HttpOnly refresh cookie, rate limiting.

---

## 13. Skills index (`.claude/skills/`)

Auto-loaded by topic; also invocable explicitly. Start here for any task:

| Skill | Use when |
|-------|----------|
| `dev-workflow` | starting/rebuilding the stack, ports, env, resetting the DB |
| `new-feature` | adding a resource end-to-end (model→schema→router→migration→hooks) |
| `alembic` | migrations, enum/column safety, merging heads |
| `frontend-conventions` | hooks, stores, forms, tables, axios refresh, toasts |
| `theme` | colors, shadcn, Tailwind v4, dark-mode tokens, severity colors |
| `security-patterns` | auth, RBAC, vault crypto, validation, file upload, audit logging |
| `find-and-fix-vulnerabilities` | security audits + fix patterns |
| `vulnerability-response` / `vulnerability-fix-loop` | the GHSA/CVE lifecycle |
| `mcp-server` | MCP server + chatbot auth |
| `plugins` | plugin manifest, lifecycle, event bus, settings |
| `git-workflow` | commits, branching, deploy zip |
| `prod-build` | prod compose, deploy script, SSL, backup/restore |
| `troubleshooting` | runtime errors, build/startup failures, object-store/vault/Nginx symptoms |
| `testing` | the backend pytest suite (~2,800 tests), the frontend Vitest suite (~700) and how to add to them |

---

## 14. Gotchas & things that look like bugs but aren't

- **Access token in `localStorage`** is intentional (refresh token is the HttpOnly cookie). Don't flag.
- **Frontend `node_modules` and `.next` are named Docker volumes**, not bind mounts — for WSL FS perf.
  Don't switch to bind mounts.
- **Tailwind v4 has no config file** — theme tokens live in `@theme {}` in `globals.css`.
- **Seed failures don't block startup** (logged WARN) — a missing seed is not necessarily an error.
- **`.claude/` is gitignored** — skills and this repo's agent config are *not* shared via git
  (this file, `ONBOARDING.md`, lives at root precisely so it is).
- **The backend suite lives in `backend/tests/`** and runs against the dev stack's Postgres
  (see the `testing` skill). The frontend has a Vitest suite (~700 tests in
  `frontend/src/**/__tests__/`), many of them static guards that scan the source (QueryError
  handling, list row caps, menu → dialog deferral); CI typechecks, lints and runs it.
```
