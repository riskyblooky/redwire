/**
 * Page-aware help content, keyed by pathname. Powers the "?" help button in the
 * app header (see PageHelpButton) — a short explainer of what the current page
 * is for, with an optional deep-link into the full /help guide.
 *
 * Matching is first-hit over an ordered list, so put more specific paths first.
 * Keep `body` short (a few sentences / bullets of Markdown) — it renders in a
 * modal, not a manual. The manual is /help.
 */
import { helpHref } from '@/lib/help';

export interface PageHelp {
    title: string;
    body: string;
    doc?: string; // help-guide slug for the "Open the full guide" link
    /** Section of `doc` to land on (an anchor the backend returns in
     *  HelpDoc.sections; tests/test_help_search.py checks each one exists). */
    anchor?: string;
    /** Per-`?tab=` anchors, for pages whose tabs have their own section. */
    tabAnchors?: Record<string, string>;
}

const ENTRIES: { match: (p: string) => boolean; help: PageHelp }[] = [
    {
        match: p => p === '/dashboard' || p === '/',
        help: {
            title: 'Dashboard',
            body: 'Your at-a-glance view across engagements — open work, recent activity, and quick stats. Use the engagement switcher (top-left) to scope the app to a single engagement, or jump into the **Engagements** list.',
            doc: 'user',
            anchor: 'the-big-picture',
        },
    },
    {
        match: p => /^\/engagements\/[^/]+/.test(p),
        help: {
            title: 'Engagement workspace',
            body: 'Everything for this engagement lives in the tabs: **Findings**, **Test Cases**, **Assets**, **Evidence** (files and screenshots), **Vault** (credentials), **Cleanup**, **Notes**, **ATT&CK**, **Activity**, and **Reporting**. Each tab loads on demand, and the count badges show totals. The **Overview** summarises status, team, and recent activity.',
            doc: 'user',
            anchor: 'working-an-engagement',
        },
    },
    {
        match: p => p === '/engagements',
        help: {
            title: 'Engagements',
            body: 'All engagements you can see. Create or propose a new one, filter to **My Engagements**, and open one to work it. Engagement lifecycle runs Proposed → Planning → Scoping → In Progress → Reporting → Completed.',
            doc: 'user',
            anchor: 'working-an-engagement',
        },
    },
    {
        match: p => p.startsWith('/findings'),
        help: {
            title: 'Findings',
            body: 'CVSS-scored vulnerabilities. Each finding carries a severity, description, remediation, evidence, and links to the assets / test cases / vault items it relates to (shown as chips in the **Links** column). Findings have full **version history** with restore.',
            doc: 'user',
            anchor: 'findings',
        },
    },
    {
        match: p => p.startsWith('/testcases'),
        help: {
            title: 'Test Cases',
            body: 'The things you tried, pass/fail, organised as a tree. Link a test case to the findings it produced and the assets it touched. Import a set from a **runbook** to standardise coverage.',
            doc: 'user',
            anchor: 'lists-across-engagements-filters-and-saved-views',
        },
    },
    {
        match: p => p.startsWith('/assets'),
        help: {
            title: 'Assets',
            body: 'Hosts, services, URLs, and other in-scope targets. Add them by hand or bring them in from a scan via **Imports**. Smart search supports port/service dorks; linked findings and test cases show per row.',
            doc: 'user',
            anchor: 'lists-across-engagements-filters-and-saved-views',
        },
    },
    {
        match: p => p.startsWith('/calendar'),
        help: {
            title: 'Calendar',
            body: 'Your personal **Day / Week / Month / Gantt** view of assignments and out-of-office. Set your own OoO here — it feeds the scheduling and planning views so leads can see real availability.',
            doc: 'user',
            anchor: 'planning-scheduling-calendar',
        },
    },
    {
        match: p => p.startsWith('/planning'),
        help: {
            title: 'Planning',
            body: 'Org-wide scheduling of all engagements. The **Timeline** tab has a **Gantt** and a **Calendar** view with a date-range filter and a *jump to engagement* picker; the **Scheduling** tab finds team availability for an engagement or window. Growth-fit highlights engagements matching an operator\'s skills.',
            doc: 'user',
            anchor: 'planning-scheduling-calendar',
        },
    },
    {
        match: p => p.startsWith('/stats'),
        help: {
            title: 'Operations Analytics',
            body: 'Composable dashboards over your data. Build widgets with the query builder (tables, filters, aggregations), arrange them on tabbed stats pages, and share layouts.',
            doc: 'user',
            anchor: 'clients-analytics',
        },
    },
    {
        match: p => p.startsWith('/remediation'),
        help: {
            title: 'Remediation',
            body: 'Track findings through their fix lifecycle across the engagement. Pick an engagement to see its remediation state.',
            doc: 'user',
            anchor: 'clients-analytics',
        },
    },
    {
        match: p => p.startsWith('/imports'),
        help: {
            title: 'Import Scanner Output',
            body: 'Ingest Nmap / Nessus / Burp / Nuclei output into assets and findings. Start from an engagement so the import is pre-scoped, upload the file, review the **preview**, then commit. Nmap imports keep the exact command line and scan metadata as revisitable history.',
            doc: 'user',
            anchor: 'imports',
        },
    },
    {
        match: p => p.startsWith('/infrastructure'),
        help: {
            title: 'Infrastructure',
            body: 'Track your offensive kit — redirectors, C2, phishing infra — and link items to the findings and test cases they supported so the report shows the infrastructure behind the test.',
            doc: 'user',
            anchor: 'intelligence-infrastructure',
        },
    },
    {
        match: p => p.startsWith('/intelligence'),
        help: {
            title: 'Intelligence',
            body: 'OSINT and threat-intel items, plus admin-configurable RSS feeds. New items wait in a team-wide queue: mark them reviewed or dismissed (one by one or in bulk), link them to findings, test cases and notes, or create a finding from one. The Feed Sources tab shows each feed\'s health: last success, last error and item count.',
            doc: 'user',
            anchor: 'intelligence-infrastructure',
        },
    },
    {
        match: p => p.startsWith('/tags'),
        help: {
            title: 'Tags',
            body: 'Manage the tags on findings, test cases and engagements. Used by counts the records you can see carrying each tag (click a number to open them); Merge into… folds a duplicate into another tag.',
            doc: 'user',
            anchor: 'tags',
        },
    },
    {
        match: p => p.startsWith('/templates'),
        help: {
            title: 'Templates',
            body: 'Reusable building blocks — finding templates, test-case templates, runbooks, report layouts, and report themes — so you don\'t start every engagement from scratch.',
            doc: 'user',
            anchor: 'templates',
        },
    },
    {
        match: p => p.startsWith('/clients'),
        help: {
            title: 'Client Registry',
            body: 'Your clients and their sub-clients, with engagement history. Client info can also be edited from an engagement\'s overview.',
            doc: 'user',
            anchor: 'clients-analytics',
        },
    },
    {
        match: p => p.startsWith('/automations'),
        help: {
            title: 'Automations',
            body: 'Rules that react to events (e.g. a critical finding) and fire actions like notify or email. **Org Rules** apply team-wide; **My Rules** are personal and only act on events you cause.',
            doc: 'user',
            anchor: 'automations',
        },
    },
    {
        match: p => p.startsWith('/notifications'),
        help: {
            title: 'Notifications',
            body: 'Mentions, assignments, and automation actions. Search, filter, sort, and mark read/unread. Opt into email notifications and mute categories from your **Profile**.',
            doc: 'user',
            anchor: 'notifications-email',
        },
    },
    {
        match: p => p.startsWith('/profile'),
        help: {
            title: 'Profile',
            body: 'Your name, photo, and password; enrol **TOTP** two-factor; notification (in-app + email) preferences; and your **skills**, which drive growth-fit matching on the planning page.',
            doc: 'user',
            anchor: 'your-profile',
        },
    },
    {
        match: p => p.startsWith('/search'),
        help: {
            title: 'Advanced Search',
            body: 'Boolean operators, field dorks, and quoted phrases across engagements, findings, test cases, assets, notes, and comments.',
            doc: 'user',
            anchor: 'search-the-command-palette',
        },
    },
    {
        match: p => p.startsWith('/admin'),
        help: {
            title: 'Admin Console',
            body: 'Site administration, one tab per area: operators, the Security Center, usage analytics, groups and roles, site policies (statuses, peer review, scoring), invite codes, taxonomy, sign-in (LDAP/SAML), API tokens, wordlists, the AI assistant, skills, dashboard widgets, custom fields, plugins, email, deleted-engagement audit and system status. You see only the tabs your permissions allow. The **?** link opens the Admin Guide at the current tab.',
            doc: 'admin',
            tabAnchors: {
                users: 'operators-user-management',
                security: 'security-center',
                usage: 'usage-analytics',
                permissions: 'hiding-pages-from-groups',
                policies: 'policies',
                'registration-codes': 'invite-codes',
                types: 'taxonomy-configurable-types',
                authentication: 'auth-sessions',
                'api-tokens': 'api-tokens',
                wordlists: 'wordlists',
                ai: 'ai-assistant',
                skills: 'skills',
                widgets: 'dashboard-widgets',
                'custom-fields': 'custom-fields',
                plugins: 'plugins',
                email: 'smtp-password-reset-emails-notification-digests',
                audit: 'audit-deleted-engagement-logs',
                about: 'system-status-admin-about',
            },
        },
    },
];

/** The /help link for a page's help: its guide at the section for the
 *  current `?tab=` when it has one, else the page's own section. */
export function pageHelpHref(help: PageHelp, search = ''): string | null {
    if (!help.doc) return null;
    const tab = new URLSearchParams(search).get('tab');
    return helpHref(help.doc, (tab && help.tabAnchors?.[tab]) || help.anchor);
}

export function getPageHelp(pathname: string): PageHelp | null {
    for (const e of ENTRIES) {
        if (e.match(pathname)) return e.help;
    }
    return null;
}
