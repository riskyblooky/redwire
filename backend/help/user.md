# RedWire user guide

Everything an operator needs to run an engagement in RedWire — from scoping a
test through delivering the report. If you administer the platform (installs,
backups, integrations), see the **Admin guide** instead.

## The big picture

RedWire organizes work around **engagements**. An engagement is a single
assessment (a client, a scope, a timeframe, a team) and it owns everything you
produce during it:

```mermaid
flowchart TD
    E["Engagement"] --> F["Findings"]
    E --> T["Test Cases"]
    E --> A["Assets"]
    E --> EV["Evidence"]
    E --> V["Vault"]
    E --> CL["Cleanup"]
    E --> N["Notes"]
    classDef eng fill:#6366f1,color:#0b1020,stroke:#4f46e5
    classDef find fill:#ef4444,color:#2a0606,stroke:#b91c1c
    classDef test fill:#10b981,color:#04231a,stroke:#047857
    classDef asset fill:#06b6d4,color:#042a33,stroke:#0e7490
    classDef eviden fill:#ec4899,color:#3a0824,stroke:#be185d
    classDef vault fill:#f59e0b,color:#3a2600,stroke:#b45309
    classDef clean fill:#84cc16,color:#1a2e05,stroke:#4d7c0f
    classDef note fill:#14b8a6,color:#04231f,stroke:#0f766e
    class E eng
    class F find
    class T test
    class A asset
    class EV eviden
    class V vault
    class CL clean
    class N note
```

Almost every screen is scoped to the engagement you're currently in. Use the
engagement switcher in the top-left of the header to change context, or open an
engagement from the **Engagements** list.

> <span class="rw-icon rw-icon-Lightbulb text-amber-400"></span> New here? Every
> page has a matching **?** button in the app header — click it for a quick
> explainer of what you're looking at.

### The sidebar

Pages are grouped under **Ops**, **Intel**, **Arsenal** and **Command**; you
only see the pages your permissions open. Click a section's title to fold it
away (click again to open it); which sections you folded is saved to your
account. Collapse the whole sidebar with the arrow at the top; collapsed, every
icon shows and hovering one gives its name.

- **Pinned.** Hover a page and click its pin, or click the pin next to a
  record's title (engagement, finding, test case, asset, evidence, a cleanup
  artifact's details, a note in the Notes tab or the note list), or use **Pin
  to sidebar** in a row's ⋮ menu (the Engagements, Findings, Test Cases and
  Assets lists, and the engagement Findings, Test Cases, Assets, Evidence,
  Vault and Cleanup tabs), to keep it at the top of the sidebar (up to 20). A
  pinned record shows its engagement on a second line; hover it for the full
  title. Pins are saved to your account, so they follow you to other browsers.
  - **From the keyboard:** **Alt+Shift+P** pins the page you're on (the record
    it shows, or else the sidebar page), and pressing it again unpins it. It
    does nothing while you're typing, or while a dialog is open over the page
    (a record's own detail panel is fine). The Ctrl / Cmd-K palette has the
    same command, and **Alt+Enter** there pins a search result or an
    engagement without opening it.
  - **Reorder** by dragging a pin, or from its grip menu (**Move up** /
    **Move down**), or press **Alt+↑** / **Alt+↓** on a focused pin.
  - **Unpin** with the unpin icon on hover, from the grip menu, or by clicking
    the pin on the record again.
  - A pinned vault item opens the engagement's Vault tab with that item shown
    on top; a pinned cleanup artifact opens the Cleanup tab with its details
    open.
- **Recent.** The last records you opened in this browser. It's kept in the
  browser only and cleared when you sign out; the × removes an entry.

## Working an engagement

Open an engagement to land on its **Overview**, then move through the tabs — the
icons and colours are the same ones you'll see in the app:

| Tab | What lives there |
|---|---|
| <span class="rw-icon rw-icon-LayoutDashboard text-slate-300"></span> **Overview** | Status, dates, the team, quick counts, and a recent-activity feed. |
| <span class="rw-icon rw-icon-Bug text-red-400"></span> **Findings** | Your vulnerabilities — CVSS-scored, with evidence and links. |
| <span class="rw-icon rw-icon-CheckSquare text-emerald-400"></span> **Test Cases** | What you tried, pass/fail, as a tree; linked to the findings they produced. |
| <span class="rw-icon rw-icon-Server text-cyan-400"></span> **Assets** | Hosts, services, URLs, and other in-scope targets. |
| <span class="rw-icon rw-icon-Paperclip text-pink-400"></span> **Evidence** | Files that back up findings and test cases: screenshots, PCAPs, tool output. |
| <span class="rw-icon rw-icon-Lock text-amber-400"></span> **Vault** | Recovered credentials, keys, and tokens — encrypted at rest. |
| <span class="rw-icon rw-icon-Sparkles text-lime-400"></span> **Cleanup** | Artifacts you dropped (accounts, keys, shells), tracked to *Cleaned*. |
| <span class="rw-icon rw-icon-StickyNote text-teal-400"></span> **Notes** | Free-form working notes with Markdown + Mermaid + links. |
| <span class="rw-icon rw-icon-Shield text-violet-400"></span> **ATT&CK** | MITRE ATT&CK coverage mapped from findings and test cases. |
| <span class="rw-icon rw-icon-Activity text-slate-300"></span> **Activity** | Audit stream of everything the team posted, with content diffs. |
| <span class="rw-icon rw-icon-FileText text-green-400"></span> **Reporting** | Generate the deliverable. |

Each tab loads its data on demand, and the count badges show live totals.

An asset's page has a **Seen Before** card: the other engagements where the same
host appeared, with the client, dates, whether it was
pwned there and its finding count there. It compares hosts, not exact text:
case, a scheme, a path and a port are ignored, so `10.0.0.5`, `10.0.0.5:443`
and `https://10.0.0.5/login` are the same host, and a short name matches its
full name (`web01` and `web01.corp.local`). Full names in different domains
(`web01.corp.local`, `web01.other.com`) don't match. Only engagements you can
view are listed.

## <span class="rw-icon rw-icon-Bug text-red-400"></span> Findings

The core of the work. To raise one, open **Findings → New Finding**:

1. **Title + description** — what it is and how to reproduce it. The editor
   supports Markdown, code blocks, inline images (paste a screenshot straight
   in), and Mermaid diagrams.
2. **Severity / CVSS** — set the CVSS vector; severity is derived from the score.
3. **Remediation** — how the client fixes it, and **How to confirm the fix**:
   the check that shows it is gone ("rerun the request; expect a 403"). Reports
   print it after the recommendations.
4. **Link related work** — attach evidence, and link the assets, test cases,
   vault items, and cleanup artifacts involved. These show as chips in the
   Findings table's **Links** column.
5. **Status** — move it through your workflow (Open → … → Verified / Closed).

Findings keep full **version history** — every edit is snapshotted, and you can
view or **restore** a previous version.

### Seen before: findings from earlier engagements

When the engagement has a client, a finding can be linked to the same finding
in one of that client's **earlier** engagements (one that started before this
one). Reports then say it was reported before. The **Seen before** panel on
the finding page lists its links and how each relates:

| Relation | Meaning |
|---|---|
| Still open | Never fixed; found again as it was |
| Re-found | Fixed (or reported fixed) and back again |
| Partially fixed | Fixed in part; some instances or paths remain |
| Related | The same weakness or root cause, not the same issue |

Below the links, **Possible matches** suggests earlier findings of the client
that look like this one (made from the same template first, then a similar
title, then on the same assets); pick the relation and click **Link**.
**Find another** searches the earlier findings by title or number (F04).
Linking needs `finding_edit` here and permission to view the findings of the
earlier engagement. An earlier finding in an engagement you can't open shows
only as *a finding in an earlier engagement you can't open*. While you write
a new finding, a hint above the form lists earlier findings of the client
that look like it.

Whether a sub-client counts as the same client as its parent is an admin
setting (**Admin › Policies › Finding history**); by default it does.

**Review previous findings** on the engagement's **Findings** tab walks
through every finding the client's earlier engagements left open (closed,
risk-accepted and withdrawn ones are left out), newest engagement first. For
each, record what this engagement found:

- **Still open**, **Re-found** or **Partially fixed**: link it to a finding
  here, or **copy it into a new finding** (title, write-up, severity and
  marking; not evidence or assets).
- **Fixed**: kept on this engagement, and printed in the report.
  **Also mark it fixed** there changes the earlier finding's status too: it
  is off by default and needs permission to edit that finding in its
  engagement.
- **Not tested**: you didn't get to it this time.

The badge on the button counts what is left; **Undo** takes a decision back.

**Severity at a glance** — the same colours the app uses everywhere:

| Severity | Rough meaning |
|---|---|
| <span class="text-red-500 font-bold">Critical</span> | Immediate, high-impact compromise. |
| <span class="text-orange-500 font-bold">High</span> | Serious issue, exploit likely. |
| <span class="text-yellow-500 font-bold">Medium</span> | Real risk, needs the right conditions. |
| <span class="text-blue-400 font-bold">Low</span> | Minor / limited impact. |
| <span class="text-slate-400 font-bold">Info</span> | Informational, no direct risk. |

### Lists across engagements: filters and saved views

The **Findings**, **Test Cases** and **Assets** pages in the main menu list
records from every engagement you can view, with **Engagement** and **Client**
columns. Filter them by:

- **Findings**: severity, status, category, created date, tag, engagement,
  client.
- **Test Cases**: result (passed, failed, executed with no result, not run),
  detection result, category, tag, engagement, client. While filtering, the
  list is flat rather than a tree.
- **Assets**: type, compromised, engagement, client.
- **Engagements**: status, type, tag, start date, created date, client.
  **Show proposed** (for those who can see proposed engagements) and **My
  Engagements** sit in the same row.

Picking a client includes its sub-clients unless you turn **Include
sub-clients** off. **Clear filters** resets them. Filters live in the address
bar, so the back button, a reload and a copied link all keep them. Numbers on
the dashboard, Stats and client pages that a list can show exactly link to
that list with the matching filters.

**Save view** keeps the current filters, search and sort under a name. Views
are personal: only you see them. **Pinned** views show as chips above the
filters and in the command palette; the **Views** menu opens, pins, renames,
updates or deletes them. If a saved filter points at something that no longer
exists, such as a deleted tag, that filter is ignored.

**Pages or infinite scroll.** Long lists (these pages, Engagements, the
engagement tabs, Intelligence, Infrastructure, Notifications, the template
libraries) show numbered pages by default. Under **Profile › Lists** you can
switch to **Infinite scroll**: more rows load as you reach the bottom (or with
**Load more**), up to 500 at a time; narrow the filters to see past that. In
that mode the page number isn't in the address, but filters and sort still
are, and ticked rows stay ticked as more load.

### Tags

The **Tags** page (main menu) keeps three separate lists: finding, test case
and engagement tags. Its **Used by** column counts the findings, test cases and
engagements carrying each tag; click a number to open that list filtered to
the tag. The counts only include records in engagements you can view, so
someone with access to fewer engagements sees smaller numbers. **Unused only**
shows the tags nothing (that you can see) carries.

Tag names are compared ignoring case and separators: "SQLi" and "sqli", or
"SQL Injection" and "sql-injection", are the same name. Creating one, or
renaming a tag onto another, is refused and the dialog names the existing tag.
Older duplicates are listed in a **Possible duplicates** box at the top of the
tab.

With `manage_tags` you can create, edit and delete tags, and **Merge into…**
another tag of the same kind: every record carrying the first tag carries the
second instead (once, if it already had both) and the first tag is deleted.
Automation rules that add the first tag or test for it switch to the second.
Deleting or merging a tag affects every record that carries it, including ones
in engagements you can't view; the confirmation says how many you can see.
Tag changes are recorded in the activity log.

## <span class="rw-icon rw-icon-Paperclip text-pink-400"></span> Evidence

Attach files to an engagement, a finding, or a test case. Drag-and-drop, use the
shared dropzone, or **paste an image straight from your clipboard**. Evidence can
be flagged **include-in-report**, captioned, and (for images) you can inspect or
**strip EXIF** metadata before it ships.

## <span class="rw-icon rw-icon-Link2 text-teal-400"></span> Links & chains

Two ways to connect things — they answer different questions.

**Links** are broad associations. From a finding, test case, asset, note, or
vault item you can link the things it relates to — the assets a finding affects,
the test cases that produced it, the evidence, notes, intel, and infrastructure
involved. They show as the icon chips in the **Links** column of each table and
keep the engagement joined-up. Links are symmetric: link a test case to a
finding and the finding shows the test case too.

**Chains** answer *"what led to what?"* — a directed **cause → effect** graph over
the three things that carry an attack narrative: **findings**, **test cases**,
and **vault items**. Each chain link is one arrow, "source **led to** target":

```mermaid
flowchart LR
    TC["Test Case: SMB relay"] -->|led to| F1["Finding: coerced NTLM auth"]
    F1 -->|led to| V["Vault: captured DA hash"]
    V -->|led to| F2["Finding: full domain compromise"]
    classDef tc fill:#6366f1,color:#0b1020,stroke:#4f46e5
    classDef fnd fill:#ef4444,color:#2a0606,stroke:#b91c1c
    classDef vlt fill:#eab308,color:#241d02,stroke:#a16207
    class TC tc
    class F1,F2 fnd
    class V vlt
```

Open the **chain editor** on a finding, test case, or vault item and you'll see
two lists: **Caused by** (what led to this) and what **this led to**. Add a step
in either direction, or **promote** something you've already *linked* straight
into the chain. Each directed pair links once; the reverse is its own link, so a
loop is always explicit.

These chains — together with your links — are what the engagement's **attack
graph** is built from (see *Reports*).

Notes, by the way, are fully linkable too: connect a note to any finding, test
case, asset, or vault item so your working thoughts stay attached to the work.

## Intelligence & Infrastructure

- <span class="rw-icon rw-icon-Radar text-violet-400"></span> **Intel** items
  (OSINT, threat intel) link to the findings, test cases and notes they inform.
  Admin-configurable RSS feeds can pull in external sources.
- **Intel is a working queue.** Every item is **New**, **Reviewed** or
  **Dismissed**, one state for the whole team, with who changed it and when.
  New feed items arrive as New and the Intelligence page shows New by default;
  switch the state filter to see the rest, or filter by feed. Tick items (or
  the page) to mark them reviewed, dismissed or back to new in one go
  (`intel_edit`). After ticking the page, **Select all N matching** acts on
  every item the current filters match, after you confirm the count: the
  quick way to clear a backlog.
- Open an item to **Mark reviewed** / **Dismiss**, **Edit** its details,
  **Link to…** a finding, test case or note in an engagement, or **Create
  finding**: a new finding pre-filled with the item's title, content and
  references, in the engagement you choose. The finding needs `finding_create`
  there; with `intel_edit` the item is also linked to it and marked reviewed.
- **Feed health.** The Feed Sources tab shows each feed's last successful
  fetch, its item count, and its last error (for example `HTTP 403`) with when
  it happened. A feed is **Failing** while that error is newer than its last
  success. Feeds can be edited, and switched off without deleting them:
  disabled feeds aren't fetched.
- **Retention** (off by default, `manage_site_settings`): feed items that are
  reviewed or dismissed, linked to nothing and without attachments are deleted
  that many days after review, at the next feed refresh. Items the feed still
  lists are kept so they don't come back as New.
- <span class="rw-icon rw-icon-Network text-teal-400"></span> **Infrastructure**
  items (redirectors, C2, phishing infra) can be tracked and linked, so the
  report shows the kit behind the test.
- **Domains** have their own tab on the Infrastructure page: registrar,
  purchase and expiry dates, auto-renew, status (Available, In use, Burned,
  Expired, Retired), categorisation and health notes you type in, and the
  servers the domain points at. Cards count down to expiry (amber under 30
  days, red under 14). Holders of `infra_edit` are notified 30, 14 and 3 days
  before a domain expires and when it lapses.
- **Usage history.** Open a server or domain and use **Assign to engagement**
  to record which engagement uses it, for what, and from when; **End** closes
  the assignment. The engagement overview's **Infrastructure** card lists
  what's assigned and can assign more. Assigning a burned domain, or one
  already used against the same client, shows a warning you confirm first.
- If an admin has enabled it, **Check now** on a domain looks up its A, AAAA
  and CNAME records and compares them with the linked servers' IP addresses.
- **Who is using what.** Every server and domain shows the engagement and
  client using it now, or **Idle N days**: since the day after its last
  assignment ended, or since it was added if it was never assigned. One in use
  by an engagement you can't view shows **Assigned (restricted)**, without
  the engagement's name. A server's details list the domains that point at it.
- **Summary strip.** Above the tabs: servers and domains in use, idle,
  expiring within 30 days and burned, the **monthly spend** and the part of it
  on idle items. Click a number to filter the page to it (again to clear).
  "Idle" means not in use and still held: decommissioned, retired and expired
  items don't count. Spend is the monthly run rate of items still held:
  monthly costs as they are, yearly costs divided by 12, one-time costs left
  out.
- **Server lifecycle and cost.** Servers have an expiry or renewal date with
  auto-renew, and can be marked **Burned** (with the date, today by default,
  and a reason) or **Expired**. As for domains, `infra_edit` holders are
  notified 30, 14 and 3 days before a server expires and when it lapses; a
  lapsed server without auto-renew is marked Expired. Servers and domains both
  take a **cost**, monthly, yearly or one-time, in the currency an admin sets.
- **Filters, sort and views.** Filter by one or more statuses, by usage (in
  use / idle) and by "expiring within 30 days"; sort by name, expiry, monthly
  cost or status; switch between cards and a dense table.
- **Bulk actions** (`infra_edit`): tick servers or domains (or a whole page
  in the table) to set their status, mark them burned, or end their current
  engagement assignments, up to 200 at a time. Assignments on engagements you
  can't view are left alone and reported. **Bulk add** on the Domains tab
  (`infra_create`) takes a pasted list, one domain per line, with a shared
  registrar, expiry, status and cost; names already registered are skipped.

## <span class="rw-icon rw-icon-Upload text-primary"></span> Imports

**Imports** ingests scanner output into assets/findings — **Nmap, Nessus, Burp,
Nuclei**. Nmap imports also capture the exact command line and scan metadata as
revisitable **scan history**. Start from the engagement overview so it's
pre-scoped, upload the file, review the **preview**, then commit.

- **Preview** — each row says what importing it does: *New*, or for a host or
  finding the engagement already has, what changes (*Merges into existing
  asset: adds 3 ports, updates 1 known port*, *Existing finding: links 2 new
  hosts*). **Deselect duplicates** unticks all of them; the severity chips
  filter the findings; the arrow on a row expands it (description, impact,
  hosts, ports).
- **View what this created** — on the results step and on every scan-history
  row: the assets, ports and findings that import created and that still
  exist, with links to each. *Findings list* / *Assets list* open those lists
  filtered to the import (`?import_id=`).
- **Undo import** — removes what the import created that nobody has touched
  since, and lists what it kept and why. Kept: anything edited after the
  import (or with activity or version history), anything linked to something
  (evidence, tags, test cases, vault items, cleanup artifacts, notes, intel,
  infrastructure, reviews, ATT&CK techniques, comments, the attack chain or
  graph, spray results, a host marked remediated), a finding linked to a host
  added later, and an asset that still has a kept finding, or ports a later
  import or a user added. An asset that existed before the import is never
  deleted: the undo only takes back the ports the import added to it, if
  untouched. Each record needs the permission its own delete needs
  (`finding_delete`, `asset_delete`, or `asset_edit` for a port on an
  existing asset; the `_any` variant for someone else's); without it the
  record is kept. An import can be undone once it has removed something; an
  undo that kept everything leaves it available, e.g. for someone allowed to
  delete what was kept. Findings are listed only if you can view findings.
  The undo is recorded in the activity log. Imports from before this release recorded nothing, so there
  is nothing to undo for them.

## <span class="rw-icon rw-icon-CalendarDays text-primary"></span> Planning, scheduling & calendar

- **Planning** — an org-wide view of every engagement as a **Gantt** timeline or
  a **Calendar** month grid, with a date-range filter and a *jump to engagement*
  picker. Colour-coded by status:

```mermaid
flowchart LR
    P["Proposed"] --> S["Scoping"] --> PL["Planning"] --> IP["In Progress"] --> R["Reporting"] --> C["Completed"]
    classDef proposed fill:#14b8a6,color:#04231f,stroke:#0f766e
    classDef planning fill:#f59e0b,color:#3a2600,stroke:#b45309
    classDef scoping fill:#06b6d4,color:#042a33,stroke:#0e7490
    classDef inprogress fill:#a855f7,color:#26073f,stroke:#7e22ce
    classDef reporting fill:#3b82f6,color:#0a1e4a,stroke:#1d4ed8
    classDef completed fill:#22c55e,color:#052e14,stroke:#15803d
    class P proposed
    class PL planning
    class S scoping
    class IP inprogress
    class R reporting
    class C completed
```

- **Staffing conflicts** — on the Gantt and Calendar, a row marked with an
  amber person icon has an assignee who is out of office during it or is
  booked on another engagement on the same days. Hover the icon for who, what
  and which days (only the overlapping days count; end dates are inclusive, so
  ending and starting on the same day is a one-day overlap). The *conflicts*
  button in the toolbar counts them for the range in view and shows only those
  rows. Completed engagements are ignored. Out-of-office needs the calendar
  view permission.
- **Rescheduling** — on the Gantt, drag a bar to move an engagement, or drag
  its left or right edge to change the start or end. Dates snap to whole days
  and show while you drag; the save happens on drop, with *Undo* in the
  notification. Keyboard: focus a bar, press Shift+←/→ to move it a day
  (Ctrl+Shift+←/→ moves the end), then Enter to save or Escape to cancel. Or
  select it and use *Reschedule…* in the side panel. You can only reschedule
  engagements you can edit, and completed ones stay locked. Moving an
  engagement moves its phases too, in the same save. *Undo* only puts the old
  dates back while the engagement still has the ones you set; if someone
  changed them since, it says so and leaves their change.
- **Moving one phase** — a Gantt row with phases has a chevron next to its
  name; click it to show each phase on its own line. Drag a phase bar to move
  that phase, or drag its edges to change its start or end; the same snapping,
  keyboard keys, *Undo* and permissions apply as for the engagement bar. A
  phase stays inside its engagement's dates: dragging it past the start or
  end stops it there (to change the engagement's dates, drag the engagement's
  own bar first). The collapsed row still moves the whole engagement.
- **Long timelines** — the Gantt shows the first 20 engagements in the range;
  *Show more* or *Show all* at the bottom adds the rest. Changing the range or
  a filter starts again from 20.
- **Scheduling** — find availability across the team for an engagement or date
  range, factoring in out-of-office.
- **Calendar** — your personal Day / Week / Month / Gantt view of assignments and
  out-of-office. Set your own OoO here.
  - **Add an event** with *New Event*, or click empty space on a Month day, a
    Week column or a Day-view hour to open the form with that date filled in.
    An event can be **all day** (it shows as a bar across the days it covers,
    or in the Day view's all-day strip) or timed, and can have a **location**.
  - **Edit or delete** from the side panel. Shared events need
    `calendar_edit` / `calendar_delete` and anyone holding them can change any
    shared event. An out-of-office block can be changed by the person it
    belongs to, or by someone with `calendar_manage_ooo`. An event's type
    (event or OoO) can't be changed after it's created.
  - **Subscribe** gives you a private link for Outlook, Google or Apple
    Calendar. It contains your engagements (name, client and dates, with a
    link back to RedWire), shared events and the team's out-of-office.
    Engagement scope, targets and descriptions are never included. You can
    hide client names. The link is shown once; *Regenerate* replaces it (the
    old one stops working) and *Revoke* turns it off. Anyone with the link can
    read the calendar, so treat it like a password. It stops working if your
    account is disabled or you lose `calendar_view`, and it is revoked (like
    API tokens) when you change your password or turn 2FA on or off: subscribe
    again afterwards. Creating and revoking it is on the security log. Subscribed calendars
    refresh on their own schedule: hours for Outlook, up to a day for Google.

## <span class="rw-icon rw-icon-FileText text-green-400"></span> Reports

Open **Reporting** on an engagement to generate the deliverable:

| Format | Best for |
|---|---|
| <span class="rw-icon rw-icon-FileText text-green-400"></span> **PDF** | The polished client report. |
| <span class="rw-icon rw-icon-Globe text-blue-400"></span> **HTML** | A self-contained interactive report you can email or open offline. |
| <span class="rw-icon rw-icon-FileText text-sky-400"></span> **Word** | An editable .docx built from your own Word template (see [Word report templates](#word-report-templates)). |
| <span class="rw-icon rw-icon-FileText text-lime-400"></span> **Findings spreadsheet** | An .xlsx with one row per finding, for remediation teams. |
| <span class="rw-icon rw-icon-Braces text-amber-400"></span> **JSON** | A structured export (with entity relationships) for tooling. |

Output honours the evidence you flagged include-in-report, classification /
portion marking, and the report **theme** + **layout** you pick — all of which
come from **Templates** (below).

**Reference and version.** Each report has its own **Reference**
("RT-2026-014") and **Version** ("1.0"), set in the generator: they print on
the cover and in the PDF's page header, in the HTML title block, in Word
(`report.ref`, `report.version`) and at the top of a Markdown file, and they
name the file: `Acme_RT-2026-014_v1.0_Internal-Pentest.pdf` (client,
reference, version, engagement). The fields start from the engagement's last
report, with its version raised once that report was issued (1.0 → 1.1), or
from the engagement's **Report reference** (on its edit page). Left blank, a
theme's old reference and version still apply; set them per report instead,
so clients sharing a theme don't share a reference. With neither, the file
keeps the old `Report_<engagement>` name.

**Draft copies.** **Draft (watermark)** in the generator is on by default: a
draft PDF has a light diagonal DRAFT watermark behind every page, and draft
HTML and Word reports a DRAFT banner at the top (Word also in the page header).
Turn it off for the version you'll issue. The saved report remembers it. A
draft says so in the report too: *Status: Draft* on the PDF cover and in
document control, and `{{ report.status }}` prints *Draft* (a final copy
prints *Final*). A draft copy is issued as a draft, a final copy as final.

**PDF password.** For a PDF you can set an optional **PDF Password** (up to 32
letters, digits, punctuation or spaces; the eye button shows what you typed).
The file then needs that password to open; once open it can be printed and
copied, and screen readers can read it. RedWire never stores the password, only that the report is
protected, so send it to the client separately (not in the same email). The
preview shows the protected file, so your browser asks for the password too.

**Accessible PDFs.** PDF reports are tagged PDFs: screen readers
follow their headings, tables and links, and every image has a text
alternative. Give evidence a description: it is the caption and what a screen
reader says for the picture (without one it says "Screenshot" and the file's
name). A pasted image is described by its alt text, the text in `![...](...)`
in Markdown; the editor fills in the file's name when you paste one, so
replace it with a short description of what the image shows.

**One PDF engine.** RedWire 2.9 removed the Classic PDF engine: every PDF is
built with the look set by the report theme (see *Report themes* under
[Templates](#templates)). Regenerating a report saved with Classic builds it
with the same engine as every other PDF.

**Findings spreadsheet.** The *Findings Spreadsheet (.xlsx)* format writes one
row per finding the report includes, with the same selection, order and
numbers as the PDF: reference, title, severity, score and vector, status (as
the client reads it), affected assets, description, impact, remediation,
references (as plain text), the date found and, with marking on, each
finding's classification under a banner row. The header row stays in place
and has filters. It needs a layout with a findings summary or finding details block. Text that a
spreadsheet would run as a formula (starting with `=`, `+`, `-` or `@`) is
kept as text.

**The layout: a list of blocks.** A report layout is an ordered list of
**blocks**, each one part of the report: cover, contents, text, key facts,
risk overview, findings summary, finding details, retest results, attack
narrative, detection results, ATT&CK coverage, test cases, cleanup, scope and
assets, severity definitions, team and document control. Edit it in the **Report Builder** on the Reporting tab (or, for a
reusable layout, under Templates › Report Layouts):

- **Add block** opens a picker grouped by kind, saying what each block
  prints, and adds the block after the selected one. To add one at a set
  place, hover between two blocks (or above the first, below the last): a
  line with a **+** appears; click it (or Tab to it) and the block goes
  there. Drag a block by its handle to move it; the buttons on its row
  duplicate or remove it. Each row shows the block's type and title, a short
  summary of the options you changed, its classification marking, a mark if
  it starts on a new page, and the formats that leave it out ("PDF only",
  "No Word, Markdown").
- **Select a block** to edit it: its title, classification marking (the title
  only; text paragraphs are marked by hand) and *Start on a new page*, the
  text of a text block, and its **options**: for finding blocks which
  severities and statuses they list, which fields print and in what order
  (your custom finding fields shown in reports included) and different
  headings for them, the summary table's columns and grouping, which
  severities print compact, and where evidence goes; for key facts the
  figures; for severity definitions your own wording; and so on. A changed
  option shows a reset button, and **Reset to defaults** puts the block back.
  If the server refuses an option when you save, the block is marked in the
  list with the reason. A text block that prints a library item shows the
  item's text, with **Edit in library** and **Detach and edit here** (see
  *The content library* below).
- A block marked under a marking profile the engagement no longer has (or
  with a level its profile doesn't define) shows the mark greyed, "U · not in
  use" or "· not in profile", with the reason on hover; its editor has
  **Clear marking**, saved with the layout. In the template editor the check
  is against the default marking profile.
- **Expand all** opens every block's editor stacked in print order, full
  screen, as one card each: the card's header has its type, title, badges,
  duplicate, remove and drag handle, and its arrow folds the card
  (**Collapse blocks** folds them all). The **+** line between cards adds a
  block there, and **Save Layout** is in the header. Several text blocks can
  be edited live with others at once. **Close** or Esc goes back to the list.
- **Preview** (with `report_generate`) shows the selected block beside the
  editor as the PDF prints it, with this engagement's data and the
  theme and marking chosen in the generator, about a second after you stop
  editing, unsaved changes included. A long block shows its first pages and
  first few findings, test cases or cleanup items. If someone else's preview
  is being built, yours follows a moment later. The button at the preview's
  top right hides it to a slim **Show preview** rail, giving the editor the
  width; the choice is remembered. In the expanded view the preview follows
  the card you last clicked.
- Under a finding, test case or cleanup block you can also pick which
  findings, test cases or cleanup items this report includes. That choice
  isn't saved with the layout and applies to the whole report.
- **Save Layout** saves it; reports are built from the saved layout, so
  generating with unsaved changes asks to save first. **Save as Template**
  (with `manage_report_layout_templates`) copies the saved layout, options,
  markings and page breaks included.

**Variables in report text.** Text blocks, library items, the cover title and
subtitle (on the theme) and the page header and footer can hold variables,
written `{{ name }}`. **Insert variable** above a text block lists them with an
example of each; every format fills them in when the report is generated.

| Group | Variables |
|-------|-----------|
| Report | `report.title`, `report.subtitle`, `report.date`, `report.date_iso`, `report.version`, `report.ref`, `report.status` |
| Engagement | `engagement.name`, `engagement.client`, `engagement.type`, `engagement.start_date`, `engagement.end_date` |
| Client | `client.name`, `client.contact_name` |
| Marking | `marking.banner`, `marking.distribution_statement` |
| Counts | `counts.findings`, `counts.critical`, `counts.high`, `counts.medium`, `counts.low`, `counts.info`, `counts.open`, `counts.remediated` |
| Test cases | `counts.testcases.total`, `counts.testcases.passed`, `counts.testcases.failed`, `counts.testcases.detected`, `counts.testcases.missed` |

Counts are of what the report holds: a finding no block lets in isn't
counted, and test case counts are zero without a test cases block. A value is
printed as text, never as formatting. A variable that RedWire doesn't know,
or that has no value (no client contact, no reference set), prints as
nothing in the report; the block preview shows it as typed so you can spot
it, and the pre-flight check lists it.

**Mentioning findings and figures.** In an engagement's layout, **Mention
finding** above a text block lists the engagement's findings with the number
each has in this layout ("—" for one the layout leaves out); picking one
inserts a link such as *F03*. The report always prints the finding's current
number, or its permanent number once a report holding it was issued, so
renumbering never leaves a stale reference. In the PDF it is a link
to the finding's page; the HTML report opens the finding; Word and Markdown
print the number. **Mention figure** links to an evidence
image the report prints: the new PDF prints *Figure N* (numbered as the
figures are) linked to it; the other formats print its caption and finding,
e.g. “Login page” (F03). A mention of a finding or figure the report leaves
out prints *[finding not in this report]* and the pre-flight check warns about
it. Mentions also work in a finding's own text fields (description,
remediation…). The layout template editor has no engagement, so it offers
variables and the library but not mentions.

**The content library.** Templates › **Report Content** holds reusable report
text: methodology, severity definitions, limitations, a confidentiality notice
and anything you add. Anyone can browse and search it; with
`manage_report_layout_templates` you can add, edit and delete items. In a text
block, **Insert from library** links the block to an item (its own text is
replaced): the report prints the item's current text, variables filled in, so
changing the item changes every report that uses it. A linked block shows the
item's text with **Edit in library** (opens the item) and **Detach and edit
here**, which copies the text into the block and stops following the library.
Deleting an item copies its text into every layout and template block that
used it, so no report loses it. Items that come with RedWire carry a
**System** badge: you can change them but not delete them. An exported
engagement carries the text of the library items it uses, so it imports
complete on another server.

**Attack and detection blocks.** Five blocks tell the story of an attack
and what the defenders saw:

- **Attack narrative.** Its **Style** is the attack graph, a timeline, or
  both. The timeline lists the test cases that were run in the order they ran
  (times are UTC), grouped by day: each one's result, whether it was detected,
  its ATT&CK techniques, the findings it led to (linked test case findings and
  chain links) and the test cases it led on to. Test cases with a result but
  no recorded run time come last, under *Time not recorded*; turn on *Test
  cases not run yet* to list those too. The PDF and Word print the graph
  and the timeline; the HTML report prints the timeline as a page of its own
  and keeps its interactive attack graph for the graph.

  **Graph** picks what the PDF graph shows. **Attack path** (the default)
  draws only the path the attack took: the attack chain (Links & chains), and
  beside each test case on it the findings it led to. Each separate part of
  the chain is one numbered figure. The box where it started is marked
  *Start* (where the attacker node points in, else the step nothing leads
  to) and the box where it stopped *Objective*. Each test case shows the time
  it ran and whether it was detected (your detection results' names), each
  finding its severity and the asset it is on, and the finding whose fix
  breaks the path (the one *Fixes that break the attack paths* picks) is
  marked *FIX*. The caption under the figure is worked out from the data:
  where it started and ended, how long it took from the first to the last
  timed step, how many steps were not detected and which fix breaks it. One
  line under the figures says how many other findings are not on a path,
  with a link to the findings summary (or finding details) block that lists
  them all, when there is one. Text is never shrunk: titles wrap over up to
  three lines, a path more than three boxes wide gets a landscape page of
  its own, and one wider than five continues on a second row. A path too big
  for a page is split into one figure per objective; at most six paths are
  drawn and the rest are counted in that line. With no attack chain, each
  test case and the findings it led to is a path. With nothing to draw the
  block is left out of the report, as the old graph was (with the timeline,
  one line above it says why; the block's preview says why too). A finding
  the report leaves out never appears: the path joins over it. Test cases
  appear as steps only when the report includes test cases (a test cases
  block, the timeline, detection results); without them the path runs
  through its findings alone. **Everything** is the whole engagement's
  attack graph: every finding, test case and asset.

  **Unlinked findings** (the *Everything* graph only) decides what the graph
  does with findings linked only
  to their assets (no test case led to them and they aren't in the attack
  chain), typically a scanner import. **Group by asset** (the default) draws
  more than three of them on one asset as a single *N findings* box, as the
  HTML report does; **Show each one** gives every finding its own box;
  **Leave out** draws only what is linked. A printed page fits at most 12
  boxes in one column; with *Group by asset* or *Leave out*, a graph taller
  than that also drops boxes nothing links to (a test case that found
  nothing, a vault item off the chain) before giving up. When the graph is
  still taller than that it is left out of
  the PDF: the block's preview says so and why, and generating the report
  shows the same warning. Nothing about it is printed for the client.
- **Fixes that break the attack paths.** The smallest set of findings whose
  fix cuts every attack path in the engagement's attack chain (Links &
  chains): a path runs from where the attacker came in (the attacker node's
  links; in a part of the chain without one, from the nodes nothing leads
  to) to a node that leads nowhere further. It prints a headline such as
  "Fixing these 2 findings breaks every attack path used (5 attack paths
  from 1 starting point to 3 objectives)", each fix with its
  severity and the paths it breaks (*Paths each fix breaks*, up to *Paths
  listed per fix*), and the attack graph with those findings marked *FIX*
  (*Attack graph with the fixes*). When two sets are as small, the one with
  more severe findings wins, then the one with fewer affected assets. A path
  with no finding on it (only test steps and credentials) can't be broken by
  a fix, and the headline says so. Findings with an excluded status don't
  count as a fix. With no attack chain it prints "No attack paths recorded";
  *Hide when empty* leaves it out instead.
- **Detection results.** The test cases grouped by detection result (your own
  results, labels and order from Administration), with a headline such as
  "4 of 9 assessed test cases were detected, 2 partially and 3 not at all", a
  figure per result, and a table of test case, techniques, when it ran and
  the result. *Results listed* picks which results get a table (by default
  detected, partially detected and not detected); *Group by* can list them in
  the order they ran instead; *Notes* adds each test case's notes.
- **ATT&CK coverage.** Every technique on the report's findings and test
  cases, under its tactic (in kill-chain order), with how many findings and
  test cases carry it and whether it was detected: *Detected* if every
  assessed test case of it was, *Not detected* if none was, *Partially*
  otherwise, *Not assessed* without a result. **Style** prints a table or a
  heat map (one column per tactic, coloured by detection). *Techniques from*
  can limit it to findings or test cases; *Findings and test cases* lists
  their numbers in the table. Names come from the ATT&CK list built into
  RedWire (an unknown id prints under *Other*); nothing is fetched online.
- **Retest results.** Compares the findings with an earlier issued report of
  this engagement: *Compare with* is the latest issued report (that has
  finding numbers, so not an uploaded one, and isn't itself a retest, so a
  retest letter never compares with an earlier retest letter) or the id of
  one. For each
  finding that report printed: its number, its status when that report was
  issued and now, and an outcome:

  | Outcome | When |
  |---------|------|
  | Fixed | Its status is one of the remediated statuses |
  | Risk accepted | Its status is risk accepted |
  | Partially fixed | Still open, but fixed on some of its assets ("1 of 2 assets") |
  | Still open | Anything else |
  | No longer reported | Withdrawn, or deleted since |
  | New since the baseline | In this report but not in that one |

  Figures for each outcome head the table; the table lists each asset's
  state (*Affected assets*). The status *then* is worked out from the finding's history, and
  shows "—" when it can't be. With no issued report to compare with, the
  pre-flight check warns and the document leaves the block out (with its
  heading shown and *Hide when empty* off, it prints the heading and "There
  is no earlier report to compare with"). Issue the first report before
  generating the retest letter.

- **Previous findings.** What this engagement recorded about the client's
  earlier findings (see *Seen before* under Findings): counts of still open,
  re-found, partially fixed, fixed and not retested, and a table of the
  earlier findings with their severity, outcome and the finding that holds
  them now. *Engagement* is the latest earlier engagement with something
  recorded (the default) or all of them. A row prints only when the finding
  that holds it now is in the report (fixed and not retested rows always
  print); each row carries the earlier finding's marking. In a layout
  without a finding block it prints the counts only.

Under each linked finding, the finding details block prints a line such as
*Previously reported as F04 in Q2 External Test (June 2026): still open.*,
marked like the finding; it never prints the earlier finding's title. Turn it
off with the block's *Show history* option. The line and the block use what
was recorded when the link was made, so editing or deleting the earlier
finding doesn't change a report. Key facts can show a **Repeat findings**
figure, and the risk overview a *Repeat findings* tile (*Show repeat
findings*).

The disclosure rule holds in all five: a finding the layout leaves out is
never named; in the fixes block a path through one shows "…", and a fix that
is such a finding is not listed: a note says the smallest set also holds
findings the report does not cover. The timeline and coverage don't show or count it; the retest
table shows only its number and statuses, *Not in this report* in place of
its title (*Only findings in this report* drops those rows). In a layout
without a finding block, the retest block prints the figures only. Each
table carries the classification marking of what it holds.

**Document control** gives this document's reference, version, date and
status (*Draft* or *Final*) and lists the issue history: version, date,
status, who issued it, its label and reference, and the first 16 characters
of the SHA-256 of the issued file, so a reader can check their copy is the
one issued (*File hash* turns it off). A **Reviews** table lists who reviewed
each version, their verdict and the date; for a final, the approvals of the
draft it followed. A final generated after a reviewed draft also prints
*Approved by* with the draft's approvers. *Status* and *Reviews* turn these
off.

**Formats.** Every block prints in the PDF, Word and the HTML report, with
the same content, disclosure rule and classification marks as the PDF (the
look follows each format). Markdown prints the cover, text, findings, test
cases and cleanup blocks only. In Word, figures (the attack path, the fixes'
attack graph, the risk overview's charts) are pictures with alt text, and
tables are Word tables; *Landscape* and *Numbered* apply to the PDF only. In
the HTML report each of these blocks is a page of its own in the contents;
the risk overview and the attack graph are the viewer's own interactive
overview and graph. When you pick a format in the generator, the blocks it
leaves out are listed under it (click one to open it); nothing is dropped
silently.

**The layout decides what the client gets.** Findings, test cases and cleanup
items are in a report only when its layout has a block for them, and a
finding only when a findings summary or finding details block lets it in
(its severity and status filters). A finding no block admits is in no count,
chart or attack graph either. A test case lists only the findings that are in
the report.

**Layouts without a finding block count, but never list.** A layout with no
findings summary and no finding details block (an attestation letter, say)
still has numbers: its key facts, risk overview and `counts.*` variables count
every finding picked for the report (all of them unless you picked some; never
Withdrawn ones). Only numbers are printed: no finding title, asset, evidence or
attack graph appears in any format, a mention of a finding prints *[finding
not in this report]*, and issuing such a report gives no finding a permanent
number. The pre-flight check says how many findings will be counted. Once a
layout has a finding block, counts follow that block's filters instead.

**Starting layouts.** Templates › Report Layouts comes with seven layouts
(**System** badge) to start from:

| Layout | For | What it holds |
|--------|-----|---------------|
| External penetration test | External pentests | Cover, contents, executive summary, key facts, risk overview, findings summary, scope and method (library methodology), systems in scope, finding details (low and info compact), severity definitions, document control |
| Internal penetration test | Internal pentests | The external layout plus the attack narrative and the fixes that break the attack paths after the findings summary, and a test case appendix |
| Web application test | Web application tests | Cover, contents, summary, risk overview, findings summary, scope, method, finding details (description, impact, steps, "How to fix", references), severity definitions |
| Red team | Red team and purple team | Cover, contents, executive summary, key facts on attacks, attack narrative (graph and timeline), fixes that break the attack paths, detection results, ATT&CK coverage, findings, test cases, cleanup, document control |
| Retest letter | — | A letter: opening, retest results against the last issued report, a table of findings with their status after the retest, sign-off |
| Executive brief | — | A two-page letter (titled "Executive brief"): the answer in one paragraph, key facts, risk overview, Critical and High findings only, next steps |
| Attestation letter | — | A letter that confirms testing took place: counts by severity and fixed, no finding detail |

Each has its own cover title (*External Penetration Test Report*, *Retest
Letter* and so on). Their text uses variables and `[PLACEHOLDER: …]` guidance
to replace. Edit them as you like: RedWire never deletes or rewrites a block
you changed; after an upgrade it only adds a new block it ships that the
layout doesn't have yet, updates the wording of a block you left as shipped,
and sets a cover title you left empty. Layouts already made from a template
are yours and are not changed. Key facts and the risk overview show test case
figures only when the layout has a test cases block.

**A new engagement's layout.** When an engagement has no report layout, the
Report Builder offers the template whose *Starting layout for* names the
engagement's type, preselected (your own before a built-in one); **Create
layout** makes the layout from it. A template can name a **Theme**: a layout
made from it picks that theme in the generator.

**Letters.** A layout's **Kind** (beside its name, and in the template
editor) is *Report* or *Letter*. In the new PDF a letter has no cover and no
contents; its first page carries a letterhead with your logo, the date, the
reference and version, and who it is to (the client) and about (the
engagement). Other formats print a letter's blocks as for a report.

**Cover title.** Beside **Kind**, a report layout's **Cover title** and
**Cover subtitle** print on the cover instead of the theme's, in every
format; they can use variables such as `{{ client.name }}`. Leave them empty
to use the theme's.

**Test case evidence.** Evidence attached to a test case and marked *include
in report* prints with the test case, with its own classification marking or
the test case's. The test cases block's **Evidence** option puts it under
each test case (the default), in an appendix after the block, or leaves it
out. In the PDF screenshots are numbered figures that **Mention figure**
can link to; Word, HTML and Markdown print it too.

**What the client reads:**

- Findings are listed most severe first, then by score (highest first,
  unscored last), then oldest first. Until a report is issued they are
  numbered in that order, so F03 is the same finding every time you generate
  the report; once one is issued its numbers are permanent (see
  [Issuing a report](#issuing-a-report-and-permanent-finding-numbers)).
- A finding the team is still working on (**Draft**, **In Review**, or any
  status an admin gives the *initial* or *outstanding* role) shows as
  **Open**; any other status shows its own name (Confirmed, Fix Pending
  Retest, Risk Accepted…). Withdrawn findings are never in a report.
- A test case's result reads **Attack succeeded** (red: the client's control
  didn't stop it), **Attack blocked** (green), **Executed · no verdict** or
  **Not executed**. In the app the same results are still *Passed* and
  *Failed*.

**Pre-flight Check.** Beside *Generate Report*, it shows how many findings the
report will include, by status, and what's left out (Withdrawn, not selected,
or no finding block in the layout). Once a report has been issued it also
says how many included findings have permanent numbers and which numbers new
ones will get ("3 findings have permanent numbers; 1 new finding will get
F04"). It warns about template placeholder
text left in a text section, Critical and High findings with no evidence in the
report, findings with no description or remediation, images that won't load
(an inline image whose upload is gone, an image linked from outside RedWire,
which reports don't embed, or a report evidence file missing from storage),
text that mentions a finding or figure the report leaves out (its permanent
number such as F07, or a link to it), variables in a text block that are
unknown or have no value, and possible unredacted secrets (private keys, AWS
access keys, JWTs, `password=…`) in the included findings, text sections and
evidence captions. Secrets are shown masked, never in full. Each warning names
the field; click it to open the finding or the section. It checks the saved
layout. Generating a
report with placeholder text still in it also shows a warning. Placeholder text
is anything written as `[PLACEHOLDER: …]`, which the built-in layout template
uses for its guidance.

### Reports build in the background

**Generate & Preview** queues the report and builds it on the server, one
report at a time across the whole server, so a large report never slows the
others down. Under the button the tab shows where it is: *Queued: 1 job
ahead*, then what it is building. You can keep working anywhere in the app:
when it is ready a notice appears with **Download** (or says why it failed),
and if you are still on the Reporting tab a one-file report opens in the
preview as before. **Cancel** stops a queued report at once, or a running one
before its next file. Finished files stay downloadable from the tab for an
hour, then they are deleted; **Clear** deletes them sooner. Only you see your
report jobs. The JSON exports are still made straight away.

**Several files at once.** Turn on **Several files** to build, in one go, the
full report (the open layout, in the format you chose), an **Executive
brief** (PDF), the **Findings spreadsheet** and an **Attestation letter**
(PDF). They share the theme, marking, finding selection, reference, version,
draft setting and PDF password (which protects the PDF files). Tick the ones
you want and pick each one's layout; if the engagement has no executive
brief or attestation letter layout yet, **Create from the starting layout**
makes one from the template that comes with RedWire. Files are named as
usual; when two would have the same name, the layout's name is added
(`…_Attestation-letter.pdf`). **Also a zip of all files** adds one download
holding them all. **Save each file to the engagement** (needs
`evidence_create`) saves every file to the engagement's reports, each with
its own finding numbers and SHA-256, and **Pin the full report as current**
makes the full report the current one. If one file fails (a Word template
error, a spreadsheet from a layout with no findings block) it is listed with
the reason and the others are still built.

### The current report

**Save to Engagement** in the report preview keeps the file with the engagement
(in Evidence) and records how it was made: format, layout, theme, Word template,
who generated it and when. The newest saved report is the engagement's
**current report**; to keep one current while you save newer drafts, **Pin** it
(only one is pinned at a time; pinning another unpins it). Tick **Pin as current**
in the preview to pin while saving. What is saved is the server's own copy of
the file you previewed, kept for an hour after it is built; after that, generate
it again. A JSON export is a copy of the data, not a report, so it is only
downloaded.

The current report is shown in a card at the top of the Reporting tab, with
**Preview**, **Download**, **Pin / Unpin**, a short **label** ("Draft v2",
"Final delivered"), **Regenerate with same settings** (fills the generator with
that report's format, layout, theme, Word template and picked items; press
*Generate & Preview* to build it) and **Open in Evidence**. Older reports are
under **Previous reports**, with the same actions. The engagement header shows a
small *Report: name · date* chip (a pin when pinned) that opens the card.

The file of a report RedWire generated can't be replaced or edited: generate a
new one, or add your edited copy with **Upload report**.

A report made elsewhere (another tool, or the delivered copy) can be added with
**Upload report**, with an optional label and where it was produced, or by
**Mark as report** on an engagement file in the Evidence tab. Report files carry
a **Report** badge in Evidence, and the **Reports** button there lists only them.
Deleting a report's file in Evidence removes it from the reports; if it was the
pinned one, the newest report becomes current.

Saved and uploaded reports are left out of later reports (they are saved with
*include in report* off), so a JSON export doesn't bundle the previous report.
Seeing reports needs `evidence_view`; pinning, labelling, uploading, marking and
issuing need `report_generate` (uploading and saving also `evidence_create`); reviewing a draft needs both `report_generate` and `evidence_view`.

### Issuing a report and permanent finding numbers

When a report goes to the client, press **Issue** on it (on the current-report
card, or *Issue…* in a previous report's menu). You can set its label
("Final v1.0") and, by default, it is pinned as the current report (untick
**Pin as the current report** to leave the pin where it is), and correct the
**Reference** and **Version** it went out as, and choose **Draft** (for review
or comment) or **Final** (the document as delivered). The file decides when
it can: a draft copy (watermarked) can only be issued as a draft and a
generated final copy only as final; an uploaded report can be either.
Issuing **Final** needs the `report_finalize` permission (team leads, admins and
the *Engagement Lead* role have it; an admin can grant it to other roles); without it the dialog
starts on Draft and says why Final isn't available. An
issued report carries an **Issued draft** or **Issued final** badge with who
issued it and when. Issuing can't be undone.

Every saved or uploaded report shows the file's **SHA-256** (copy it with the
button beside it), and issuing records it in the activity log, so a copy the
client holds can be checked against what was sent. A report saved before
RedWire recorded hashes gets one when it is issued. A report generated as a
**Draft** (watermarked) carries a Draft badge until it is issued.

**Reviewing a draft.** The engagement's latest issued draft shows a **Draft
review** panel: its approvals, who reviewed it and when, and **Approve** /
**Request changes** for members who can issue and open the engagement's
reports (`report_generate` and `evidence_view`). Whoever generated or issued the draft can't review it.
You can change or withdraw your verdict until another version is issued;
after that the draft's reviews are the record. The issuer is notified of
each review. When an admin has made **report review** required (Admin ›
Policies), reviewers are notified when a draft is issued, and a final can
only be issued once the latest issued draft has enough approvals and nobody
asking for changes: the Issue dialog and the pre-flight check say what is
missing. A final records the draft it followed and that draft's approvals
(*Approved by* on the report card, and in document control).

Issuing a **generated** report makes the finding numbers it printed
**permanent**: F03 in the issued copy stays F03 in every later report, retest
and email, whatever is added, rescored or removed. On the finding page, its
side panel and the engagement's Findings list, a numbered finding shows a small
**F03** badge; hover it to see which issued report fixed it and when.

- A finding added later (or not in the issued report) gets a provisional number
  after the highest one ever given out, F09, F10…, in severity order. The next
  issued report that holds it makes that number permanent too.
- Findings are still **listed** most severe first, so numbers can read out of
  order: a new Critical can appear as F09 above F01.
- Numbers are never reused. Deleting or withdrawing a finding leaves a gap.
- If another report was issued after this one was saved and gave out the same
  new number, the finding gets the next free number instead.

An **uploaded** report wasn't made by RedWire, so issuing it only records that
it went out; finding numbers don't change. A report saved before this feature
didn't record its numbers: issuing it works them out from its saved settings
and today's findings.

Engagement export and import keep the permanent numbers and issued reports.

The engagement also has a visual <span class="rw-icon rw-icon-Share2 text-primary"></span>
**attack graph** — a node-and-edge map of its assets, test cases, findings,
cleanup, and infrastructure, wired together by your links and the cause → effect
chains above. It's the picture that tells the "how we got in" story alongside the
written findings:

```mermaid
flowchart LR
    A["Asset: DC01"] -->|discovered| TC["Test Case: SMB relay"]
    TC -->|led to| F1["Finding: coerced NTLM auth"]
    F1 -->|led to| V["Vault: DA hash"]
    V -->|led to| F2["Finding: domain compromise"]
    F2 -->|affected| A
    classDef ast fill:#06b6d4,color:#042a33,stroke:#0e7490
    classDef tc fill:#6366f1,color:#0b1020,stroke:#4f46e5
    classDef fnd fill:#ef4444,color:#2a0606,stroke:#b91c1c
    classDef vlt fill:#eab308,color:#241d02,stroke:#a16207
    class A ast
    class TC tc
    class F1,F2 fnd
    class V vlt
```

Use the graph's fullscreen button to give it the whole screen; **Esc** (or the
button again) brings it back.

## <span class="rw-icon rw-icon-BarChart3 text-primary"></span> Clients & analytics

The **Clients** page shows each client's track record across its engagements.
Pick a client in the hierarchy; **Include descendants** rolls its sub-clients in
(every tab follows it).

- **Overview** — engagement and finding counts, open findings, average **MTTR**,
  the **remediation rate** (findings closed as fixed ÷ all findings, Withdrawn
  left out), MTTR per severity, and how long the open findings have been open
  (< 30, 30–90, 90–180, > 180 days).
- **Engagements** — one row per engagement; tick two to compare them.
- **Trends** — *By engagement* charts each engagement in start order; *By month*
  shows findings opened and closed per calendar month with the open backlog at
  each month end, over the range you pick (6 / 12 / 24 months or your own
  dates). Below them, **detection coverage**: per engagement, test cases by
  detection outcome (detected, partial, missed, not assessed) and the detection
  rate (detected ÷ assessed).
- **Recurring** — findings that came up in two or more engagements: made from
  the same finding template, or with the same title once case, punctuation and
  numbering such as "(#24)" are ignored. Each shows its highest severity, the
  engagements it appeared in with its status there, and **Still open** when it
  is open in the latest one. Only engagements whose findings you can view are
  listed here.
  Above them, **repeat findings**: what the client's engagements recorded
  about earlier findings (*Seen before* and *Review previous findings*):
  repeat findings, re-found, partially fixed, verified fixed and not
  retested, a row per engagement, and each finding's history across
  engagements with how it was linked each time. Engagements you can't open
  are left out of the history and counted.

**MTTR** is the time from when a finding was raised to when it was closed as
fixed. RedWire records when a finding enters a resolved status (Closed – Fixed,
Risk Accepted) and clears that time if it is reopened. Starting a finding from
a template (**Use Template…**) records the template, which is what groups it
under **Recurring**.

On **Stats**, the client picker narrows the findings, engagements, test case and
cleanup numbers to one client and its sub-clients. The **Clients** tab there has
one row per client.

Click a Stats bar, slice or count to open the list behind it, filtered the same
way: the page's date range (whole days, today included), its engagement and
client. Severity, status and category charts, a client's or an operator's
finding counts and an engagement's bar open **Findings**; test case coverage
and blue-team detection open **Test Cases**; the engagement pipeline, types
and clients open **Engagements**. Averages, durations, rates and cleanup
aren't linked. If you don't see every engagement, numbers across all your
engagements don't link (pick one engagement first), because Stats and the
lists can count a different set for you.

**Remediation** opens on a queue of every engagement you can view that has
findings: its remediation % (as above), open criticals and highs, pending
cleanup items and the age of its oldest open finding. Sort by any column or
search; click a row to work that engagement's findings and cleanup.

## <span class="rw-icon rw-icon-BookOpen text-primary"></span> Templates

Templates let you standardise work so you're not rebuilding it every engagement.
The **Templates** hub has a tab per kind:

- <span class="rw-icon rw-icon-Bug text-red-400"></span> **Finding templates** —
  reusable finding content (title, category, description, impact, mitigations).
  When you raise a finding you can start from one to pre-fill it, then tailor.
- <span class="rw-icon rw-icon-CheckSquare text-emerald-400"></span> **Test-case
  templates** — reusable test cases to drop into an engagement.
- <span class="rw-icon rw-icon-GitBranch text-primary"></span> **Runbooks** — a
  curated set of test cases with a lifecycle (draft → published). **Apply** a
  runbook to an engagement to materialise its whole set of test cases at once, so
  every engagement of a given type starts with consistent coverage. Only
  published content applies.
- <span class="rw-icon rw-icon-FileText text-green-400"></span> **Report layouts**
  — the blocks a report is made of, in order, with their options (see
  [Reports](#reports)). **Starting layout for** names the engagement types a
  template suits; *Import Template* lists those first on such engagements.
  Templates that come with RedWire carry a **System** badge and can't be
  deleted.
- <span class="rw-icon rw-icon-Sparkles text-lime-400"></span> **Report themes** —
  the look of a PDF report, made of five choices: **logo**, **brand colour**,
  **font pair** (Modern: IBM Plex; Classic: Liberation Sans, Arial-like;
  Formal: serif body text), **cover style** (Dark, Light, Band, or Image with a
  picture of your own, darkened so the title stays readable) and **density**
  (Compact, Normal, Spacious). Link colours, text on the brand colour and the
  rest are worked out from these so they stay readable. **Advanced** overrides
  one design token at a time (a client's exact severity colours, say); a
  choice with too little contrast is saved with a warning, not refused. The
  **Preview** beside the form shows real pages of a short fictional report,
  rendered with your unsaved settings about a second after you stop changing
  them; pick a marking profile above it to see the banners too. The theme also
  sets the cover title, page size, header and footer zones, page numbers, and
  whether the PDF has its **Risk overview** charts page and **Attack graph**
  (switch either off; they only ever appear with a finding block).
  The fields under **Legacy (old engine)** (collapsed) belonged to the
  Classic PDF engine, removed in 2.9: PDFs ignore them, and the HTML and Word
  reports still take their brand and severity colours from them.
- <span class="rw-icon rw-icon-FileText text-sky-400"></span> **Word templates**
  — your own .docx report designs for the Word format (below).
- <span class="rw-icon rw-icon-Shield text-violet-400"></span> **Marking profiles**
  — classification / portion-marking sets applied to an engagement and carried
  into its reports.
- <span class="rw-icon rw-icon-Radar text-primary"></span> **ATT&CK coverage**
  — which ATT&CK techniques have a test case or finding template and which have
  none, by tactic (a technique counts when it or a sub-technique is mapped).
  Switch between all templates, test case or finding templates, and show only
  the covered techniques or only the gaps; click a technique to list the
  templates covering it. Only templates you can see count; archived ones don't.

**The flow:** build a template once → reuse it. Findings and test cases pull from
a template at create time; runbooks are *applied* to an engagement to materialise
test cases; layouts, themes, and marking profiles are chosen when you generate the
report.

**Review.** Finding templates, test case templates and runbooks you create start
as drafts. Submit one for review from the list, from its editor (**Submit for
review**), or as you save (**Save and submit**); when an admin has turned review
off for that library the same buttons publish it straight away. Reviewers (the
library's manage permission) see a **to review** count on the tab, and can
**Approve & publish** or **Reject** with feedback right in the preview. A rejected
draft shows the **Reviewer feedback** in its editor. The preview shows who wrote
a template and who published it.

**Editing at the same time.** Template, runbook, report layout and report theme
editors don't merge changes: if someone else has the same one open for editing,
a banner names them ("… is also editing this — changes may overwrite each
other") and whoever saves last wins, so agree who goes first. A test case's
**Execution Result** warns the same way while you record it.

**Building a runbook.** In the runbook editor, click a template in the palette
to add it. Click a node's title in the tree to select it: the palette then adds
under that node (the palette header says where, with an × to go back to the top
level). The palette filters by category, shows each template's status, and
previews its description, steps and expected result when you hover or tab to it.

**Applying a runbook.** On an engagement's **Test Cases** tab, **Import
Runbook** (needs `testcase_create` there) previews the runbook's tree with a
checkbox per item. Ticking or unticking an item does the same to everything
under it; you can still tick a child alone. An item you leave out is skipped,
and the ticked items under it move up to the nearest ticked item above them (or
to the top). **Add under** nests the whole apply under an existing test case of
the same engagement; **Apply Runbook Here…** in a test case's row menu opens the
dialog with that test case picked. Each created test case shows **From runbook
…** and the Test Cases filters take **From Runbook**. Deleting the runbook clears
that link; the test cases stay.

**Internal notes.** Finding and test case templates have an **Internal notes
(never in reports)** field: reminders for operators, such as gotchas, what
evidence to capture and how to verify. They show in the template picker's
preview (a notebook icon marks templates that have them), under the form after
you pick a template on a new finding or test case, and as a collapsible
**Template notes** panel on every finding or test case made from the template,
for as long as you can see the template. The record reads them from the
template, so editing the notes reaches records made earlier; they are never
copied onto the record. They never appear in a report (any format), a client
export, template variables or Draft with AI. Template import / export carries
them, and revision history tracks their changes.

**Defaults for new findings.** A finding template can carry a default severity,
score (typed in, or from a scoring model's calculator, which then sets the
severity, score and vector together) and tags, in the **Defaults for new
findings** card of its editor. **Use Template…** on a new finding fills them in
along with the text; a template without them leaves the form's own Medium / 5.0
and no tags. The calculator's inputs come along only when the engagement allows
that scoring model; otherwise just the severity, score and vector do. On an
existing finding's edit page, **Use Template** replaces the text as before but
asks about the defaults, since the finding has its own: it lists only those that
would change (for example *Severity High (currently Medium)*, the score, *Add
tags …*) as checkboxes. Severity and score start unticked, tags (which only add)
ticked. Saving links the finding to the template, as making it from the
template would: it then counts under **Where used** and shows when the template
changes.

**Where used.** The number in a finding or test case template's **Used** column
is how many times it has been applied. Click it to list the findings or test
cases made from it, with their engagement and client: only records in
engagements you can view are listed, and the count shown is of those. Rows made
from an older version of the template are marked. Test cases record their
template when made with **Use Template…** or by applying a runbook; ones made
before this release don't. A runbook's **Used** number (times applied) opens
the test cases its applications created, grouped by engagement, again only in
engagements where you can view test cases; a test case created before the
runbook's latest revision is marked as from an older revision. The **Filters**
panel has **Never used** (never applied and nothing made from it) and **Not
updated in 12 months**.

**Revision history.** Each time a finding template, test case template or
runbook is published, and each time a published one is edited, its content is
saved as a numbered revision (an edit that changes nothing, archiving and
re-publishing an unchanged template add none). **Revision history** (the clock
icon on a published or archived row) lists the revisions with who and when and
shows what changed between any two, field by field. Revisions are kept for the
life of the template and deleted with it. Templates published before this
release start with a *baseline* revision of their content at the time. A
finding or test case made from a template that has since changed shows
**The template has changed since this was created**, with the changed fields
and **View changes** for the diff. Drafts aren't revisions, so editing a draft
doesn't flag anything.

**Duplicate.** Every finding, test case and runbook preview and editor, and every
report layout and theme, has **Duplicate**: it makes "Copy of …" (a draft owned
by you, for the reviewed libraries) and opens it in the editor. It copies the
last saved version.

**Import and export.** The Finding templates, Test case templates and Runbooks
tabs have **Export** and **Import**. Export saves a JSON file of the rows you
ticked (**Export selected**) or of the list as currently searched and filtered
(**Export filtered list**); it holds only what you can see in the library, and
no ids, statuses or owners. A runbook export also carries the test case
templates its steps use, and finding templates carry their default severity,
CVSS and tags (by name). **Import** reads such a file and shows a review first:
each item is *new*, *identical* (skipped) or a *conflict* (same name, different
content), with the differing fields. For each conflict choose **Keep existing**
or **Replace with imported**; you can replace your own drafts, and published
items when you hold the library's manage permission. Names match without regard
to case, and only against items you can see. Imported items arrive as **your
drafts** for the normal review; **Publish on import** is offered when you may
publish to that library (its manage permission, or review turned off). A
runbook's steps reuse test case templates already in your library by title,
create the ones the file carries, and skip any that are in neither. The import
is all or nothing, and it is recorded in the activity log. Needs `template_view`.

**Variables in templates.** The title and text of a finding or test case
template (description, impact, mitigations, references, steps, expected
result) can hold variables that fill in when the template is used:
**Use Template…** on a new finding or test case (once you've picked the
engagement) and **Apply** of a runbook. Write them like the Word template
variables, with the same names where both have one:

| Variable | Becomes |
|---|---|
| `{{ engagement.name }}` | The engagement's name |
| `{{ engagement.client }}` | The client name recorded on the engagement |
| `{{ engagement.type }}`, `{{ engagement.status }}` | Its type and status ("Red Team", "In Progress") |
| `{{ engagement.start_date }}`, `{{ engagement.end_date }}` | Its dates, long form ("3 November 2026") |
| `{{ client.name }}`, `{{ client.contact_name }}` | The linked client's name (else the engagement's client name) and contact |
| `{{ asset.name }}`, `{{ asset.identifier }}` | The finding's assets' names / identifiers, comma-separated (picked on the finding; none on a runbook apply) |
| `{{ operator.name }}`, `{{ operator.username }}` | You: your full name (else username), your username |
| `{{ today }}`, `{{ today_iso }}` | Today's date, long form and `2026-12-15` |

Spaces inside the braces don't matter (`{{client.name}}` works too). The
values are plain text: they never become formatting, links or HTML, and only
values you can already see in that engagement are used (asset values need
`asset_view` there). Anything else in `{{ … }}`, a misspelt name or an
expression like `{{ 7*7 }}`, is **left as written** and listed in a warning,
as is a variable with no value (no asset picked yet, no end date): you see
`{{ typo }}` in the result, never a silent blank. A new finding fills in the
asset variables when you create it, from the assets you picked. Runbook
apply notes what it left as written in the activity log.

In the template editors, **Insert variable** lists them with a description
and puts the one you pick where your cursor was; unknown variables in the
text are flagged in red under it. **Preview with engagement…** shows the
title and text filled in from an engagement you choose, with anything left
as written highlighted. Export and import carry the variables as written.
Word report templates have their own, larger set (below); the shared names
mean the same thing in both.

## <span class="rw-icon rw-icon-FileText text-sky-400"></span> Word report templates

A Word template is an ordinary .docx with **Jinja** tags in it. RedWire fills
the tags with the engagement's data when you generate a **Word** report, so the
deliverable comes out in your own (or your client's) house style. Fonts,
headers, footers, logos, page layout and styles all come from the template.

**Getting started:** on **Templates → Word Templates**, click **Starter
template** to download a working example (cover, table of contents,
classification header, then the layout's sections in the layout's order: text
sections, a severity summary with the findings and their evidence, the test
case and cleanup tables, and every other block of the layout). Change it in
Word, then **Upload Template**. A template you made from an older starter
doesn't print key facts, the attack narrative and the other blocks: add the
`BLOCK` branch (below) or download the starter again.
Every upload is checked and test-rendered with sample data: a template whose
tags don't parse is refused with the line it failed on; one that parses but
trips on the sample data (a misspelt variable, say) is kept with a **Warnings**
badge, which you can click to read. **Make default** picks the template used
when nobody chooses one; with no default the starter is used. Link a template
to a **client** and it's listed (and preselected) first when you generate for
that client's engagements. Everyone signed in can see and download the
library, like report themes and layouts; a client you can't see isn't named.

The **Template reference** panel under the list has every variable, with a
description, an example, and a snippet you can click to copy.

### The tags

| Write | For |
|---|---|
| `{{ f.title }}` | A value, inside a sentence. Values are escaped: data can't change the document's structure. |
| `{% if f.category %}…{% endif %}` | A condition inside one paragraph. |
| `{%p if findings %}` … `{%p endif %}` | A condition around whole paragraphs or tables. Each `{%p … %}` tag sits in a paragraph of its own, which is removed. |
| `{%p for f in findings %}` … `{%p endfor %}` | Repeat paragraphs (and tables) per item. |
| `{%tr for f in findings %}` … `{%tr endfor %}` | Repeat a table row. Put each tag in the first cell of its own row; those rows are removed. |
| `{% cellbg f.severity_color %}` | At the start of a cell: shade the cell (hex colour, no `#`). |
| `{{p f.description }}` | A rich field (below), on a paragraph of its own. |
| `{{ e.image }}` | An evidence image, inside a paragraph. |

Write each tag in one go: Word sometimes splits text you edit afterwards into
several pieces, and a split tag won't be recognised. If a tag misbehaves, delete
it and type it again.

### The main variables

The engagement and client names below are also the variables of finding /
test case templates (see *Variables in templates* under Templates).

- `report` — `title`, `subtitle`, `date`, `version`, `ref` (from the report
  theme), `layout`.
- `engagement` — `name`, `client`, `type`, `status`, `start_date`, `end_date`,
  and the rich fields `description`, `scope`, `objectives`. `client.name`,
  `client.contact_name`.
- `sections` — the report layout's sections in order: `kind` (`TEXT`,
  `FINDINGS`, `TESTCASES`, `CLEANUP_ARTIFACTS`, `BLOCK`), `title`, `content` (rich),
  `mark`, `heading_mark`, `page_break_before`. Loop over them with
  `{%p for s in sections %}` and `{%p if s.kind == 'TEXT' %}` … `{%p elif
  s.kind == 'FINDINGS' %}` … to follow the layout's order, as the starter does.
  Every other block (key facts, risk overview, attack narrative, fixes,
  detection results, ATT&CK coverage, retest results, scope, severity
  definitions, team, document control) is a `BLOCK` section: `s.block` is its
  kind (`key_facts`…), `s.title` its heading (empty when the block's heading
  is off), and `{{p s.body }}`, on a paragraph of its own, prints the whole
  block as the PDF does: its tables, figures (pictures with alt text) and
  marks. A template without `s.body` leaves those blocks out, and generating
  the report warns you. The cover and contents are the template's own.
- `findings` — most severe first, then highest score, then oldest: `ref` (F01),
  `title`, `severity`, `severity_label`, `severity_color`, `status_label` (as
  the client reads it: *Open* while in work), `internal_status_label` (*Draft*…),
  `score.text`, `category`,
  `asset_names`, `custom_fields` (`label`, `value`), `evidence`, `mark`, and the
  rich fields `description`, `impact`, `steps_to_reproduce`,
  `technical_details`, `mitigations`, `fix_verification` (how to confirm the
  fix), `references`. `previously` lists its *Previously reported as …*
  lines (loop with `{%p for line in f.previously %}`).
- `history` — `previous_engagement`, `previous_date`, `still_open`,
  `refound`, `partially_fixed`, `fixed`, `not_retested`, `repeat`,
  `reviewed` (see *Previous findings*; `repeat` counts the report's findings reported in any earlier engagement, the others the latest one). Also variables in text blocks:
  `{{ history.repeat }}`.
- `testcases` — as a tree: `number` (1.2), `depth`, `title`, `status_label`
  (*Attack succeeded*, *Attack blocked*…),
  `detection`, `finding_refs`, `evidence` (as a finding's), rich
  `description`, `steps`, … `cleanup` —
  `title`, `type`, `status`, `location`, `finding_refs`.
- `counts` — for summary tables: `findings`, `severity` (`counts.severity['HIGH']`),
  `severity_rows` (one row per severity with `label`, `count`, `color`),
  `status_rows`, `testcases.passed` (attacks that succeeded), `testcases.failed`
  (blocked) …, `cleanup`.

What's in the lists follows the report builder: the findings, test cases and
cleanup items you selected, and only the kinds the layout has a section for (a
layout without a Test Cases section gives an empty `testcases`).

### Rich fields

Finding, test case, cleanup and section text is markdown. Put it on a paragraph
of its own as `{{p f.description }}` and it becomes real Word content:
headings, paragraphs, bold / italic / strikethrough / code, links, nested
numbered and bulleted lists, code blocks (monospace, shaded), tables,
blockquotes and pasted images (scaled to the page width). A remote image is
never downloaded; its alt text is shown, linked to the address.

- `{% if f.impact %}` is false when the field is empty.
- `f.impact.text` is the raw markdown and `f.impact.label` its label.
- `f.fields` lists the non-empty fields in report order, so one loop prints them
  all:

```
{%p for fld in f.fields %}
{{ fld.label }}            ← style this paragraph as Heading 3
{{p fld }}
{%p endfor %}
```

To restyle the converted content, add paragraph styles named **Markdown Body**,
**Markdown Heading 1** … **6**, **Markdown Code** and **Markdown Quote**, and a
table style named **Markdown Table**, to your template; whichever exist are
used instead of the built-in formatting.

### Evidence

Each finding's (and test case's) `evidence` holds the items marked *include in report*:
`caption`, `filename`, `mark`, `is_image` and `image`. `{{ e.image }}` places
the image at the page width (never enlarged); `{{ image(e, 3) }}` places it 3
inches wide. Non-image evidence has `image` set to nothing, so guard it:

```
{%p for e in f.evidence %}
{%p if e.image %}
{{ e.image }}
{%p endif %}
Figure {{ loop.index }}: {{ e.caption }} {{ e.mark }}
{%p endfor %}
```

### Classification marks

With a marking profile, every finding, test case, cleanup item, evidence item
and section has a `mark` (the portion mark, such as `(S//NF)`, or empty), and
`marking.banner` is the overall banner (the highest classification in the
report). Put `{{ marking.banner }}` in the header and footer, and the marks
where they belong: `{% if f.mark %}{{ f.mark }} {% endif %}{{ f.title }}`.
Images aren't stamped in Word reports; put `e.mark` in the caption.

### Limits

Templates run in a sandbox: they can read the report data and nothing else
(no Python attribute tricks, no `|safe`), `range()` stops at 10,000, and a
render that runs too long or uses too much memory is stopped. Word asks to
update fields when the report is opened; say yes to fill in the table of
contents and page numbers.

## Automations

**Automations** runs rules of the form *when* (a trigger) *if* (conditions,
all must match) *then* (actions: notify users, notify a role, webhook,
email, add tags). **Org Rules** need `automation_view` to see and
`automation_create` / `automation_edit` / `automation_delete` to manage;
**My Rules** are personal rules that only notify you about your own actions.

- **Time-based triggers.** *Engagement Ending Soon* fires when an
  engagement's end date is today or within the rule's **days** (set in the
  editor, default 7). *Phase Overdue* fires when a phase's planned end date
  on the Planning tab has passed and the engagement hasn't moved past that
  phase (an engagement without dated phases uses its own end date; on-hold
  and completed ones are skipped). *Cleanup Pending at Reporting* fires
  when an engagement is in Reporting with cleanup items still Pending or
  Partially Cleaned. They're checked about hourly, fire once per engagement
  (and phase), and fire again if the date changes or the situation clears
  and comes back. They have no actor, so they're org rules only.
- **Run history.** Each rule card shows its last run's status, with a
  warning when it failed. **Runs** opens the rule's history: when it fired,
  on what, and per action whether it succeeded, failed or was skipped, with
  a short reason (the webhook's HTTP status or connection error, how many
  people were notified). Webhook URLs are shown masked and their headers
  and bodies aren't kept. The newest 200 runs per rule are kept.
- **History tab.** Every rule's runs in one list, newest first: org rules
  if you have `automation_view`, plus your own personal rules. Filter by
  status, org or personal, or search by rule name or the record it fired
  on. A run on a record you can't open (another engagement, or a type you
  can't view there) shows no record name, and search doesn't match it; pick a rule (or click its name in the table) to see only its runs.
  The tab shows how many runs are recorded.
- **Test (dry run).** **Test** (needs `automation_edit`) evaluates the rule
  against a recent matching event you can see, or, for a time-based
  trigger, an engagement it's due on today. It shows which conditions
  matched and what each action would do: the recipients, the rendered
  message, subject and body, and the masked webhook URL. Nothing is sent,
  no tags change, and the test isn't added to the run history. Event fields
  such as severity or status are read from the record as it is now.

## <span class="rw-icon rw-icon-Bell text-primary"></span> Notifications & email

The bell in the header shows in-app notifications (mentions, assignments,
automation actions). The full **Notifications** page lets you search, filter,
sort, and mark read/unread. Under **Profile › Notifications** you can opt in to
**email** notifications and mute categories you don't care about; **Notification
Settings** in the account menu and **Preferences** on the Notifications page
open the same place. A change to your password or two-factor authentication is
always emailed to you (while email is set up), so you notice one you didn't
make. Emails may leave the details out and only link to RedWire: an
administrator can choose that, and engagements with classification markings
always do.

The **My queue** dashboard widget lists what's waiting on you: findings in a
review status on your engagements (not your own, not yet reviewed by you),
unread mentions, your engagements ending within seven days and, if you curate a
template library, submissions waiting for review.

## <span class="rw-icon rw-icon-Bot text-primary"></span> AI assistant

The in-app AI chat answers questions about your engagements and runs read-only
lookups for you — it operates under **your** permissions, so it can only see what
you can see.

## <span class="rw-icon rw-icon-Search text-primary"></span> Search & the command palette

- **Global search** (top of the app) spans engagements, findings, test cases,
  assets, clients, vault items, notes, comments, cleanup artifacts, evidence,
  threat intel, infrastructure, runbooks and finding / test case templates —
  each only where you could open it anyway. Scope to one kind with a prefix
  such as `intel:`, `infra:`, `cleanup:`, `evidence:`, `runbook:` or
  `template:`.
- **Command palette** — press **Ctrl / Cmd-K** for quick navigation and create
  actions, plus vim-style key sequences (e.g. `g e` → engagements, `n f` → new
  finding).
  Your pinned saved views are listed under **Saved views**.
  **This page** pins or unpins the page you're on to the sidebar (its record,
  or else the sidebar page); **Alt+Shift+P** does the same without opening the
  palette. On a search result or a **Jump to engagement** row, **Alt+Enter**
  pins or unpins that record (engagement, finding, test case, asset, note,
  vault item, evidence or cleanup artifact) and keeps the palette open; a
  filled pin marks the ones already pinned.
- **Help** — search box on the Help page searches every guide you can read and
  jumps to the matching section; each guide has a table of contents, and the
  **?** button in the top bar opens the section about the page you're on.

## <span class="rw-icon rw-icon-UserCircle text-primary"></span> Your profile

Set your display name, photo, and password; enrol **TOTP** two-factor; manage
notification preferences; and record your **skills** (used by the growth-fit
matching on the planning page).

**Lists** chooses how long lists show more rows: numbered **Pages** or
**Infinite scroll** (see *Lists across engagements* above).

**Dashboard quick actions.** The buttons beside *Quick Actions* in the
dashboard header are yours to choose: the sliders button next to them picks up
to three from Finding, Asset, Test Case, Engagement, Note, Vault Item,
Evidence and Cleanup (Finding and Asset until you change it). You only see
the ones you're allowed to create. When the dashboard is scoped to an
engagement where you can create that record, the action uses it; otherwise
Finding, Asset and Test Case ask on their form, and Note, Vault Item,
Evidence and Cleanup ask which engagement first, then open that tab's
create dialog.

**Security** also lists **your sign-in history**: each recent sign-in to your
account, successful or failed, with when, how (password, SSO, 2FA), the IP
address and the browser. If you see one you don't recognise, change your
password and use **Sign out everywhere**, which ends every session you have on
every browser and device, the one you're using included, so you sign in again.
API tokens aren't affected; revoke those on the same tab. The profile's tabs
are in the address (`/profile?tab=security`), so you can link straight to one.

If your admin has switched on **usage analytics**, the app counts which pages
and features are used so the team can see what's worth keeping. Only feature
names and daily totals are recorded; nothing about you, the records you open
or what you type.

## Tips

- **@mention** teammates in comments and notes — they get a notification that
  deep-links back to the exact thread.
- Timestamps are shown in your **local** time throughout the app.
- The **What's New** entry in the user menu (bottom-left) shows recent release
  notes; the changelog also lives at **/changelog**.
