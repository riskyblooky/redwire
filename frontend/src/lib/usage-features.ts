/**
 * The fixed list of feature names that anonymous usage analytics counts
 * (Admin → Usage). This file is the only source of names: pages map a
 * pathname (+ a known `?tab=`) to a name, and clicks count only on elements
 * tagged with `track('<name>')`. Nothing on screen (titles, ids, URLs) is
 * ever turned into a name.
 *
 * Names: `area.feature[.variant]`, lowercase letters, digits and `_`.
 * The backend (utils/usage_analytics.py) checks the shape again and a test
 * checks every name here against it. Names are permanent: renaming one
 * starts a new count, and the old one shows up under "Unknown names".
 *
 * Adding a tracked click: add it to ACTIONS, then put `{...track('x.y')}` on
 * the button. Don't write `data-track="..."` by hand (a test rejects it).
 */
import { ADMIN_TAB_ORDER } from './admin-tabs';

export interface FeatureInfo {
    label: string;
    area: string;
}

// ── Clicks ─────────────────────────────────────────────────────────────────

export const ACTIONS = {
    // Findings
    'finding.create': { label: 'Create finding', area: 'Findings' },
    'finding.template.apply': { label: 'Apply finding template', area: 'Findings' },
    'finding.cvss.calculator': { label: 'Open CVSS calculator', area: 'Findings' },
    // Test cases & assets
    'testcase.create': { label: 'Create test case', area: 'Test cases' },
    'testcase.template.apply': { label: 'Apply test case template', area: 'Test cases' },
    'asset.create': { label: 'Create asset', area: 'Assets' },
    'asset.import': { label: 'Import assets', area: 'Assets' },
    // Engagements
    'engagement.create': { label: 'Create engagement', area: 'Engagements' },
    'engagement.export': { label: 'Export engagement', area: 'Engagements' },
    'engagement.import': { label: 'Import engagement', area: 'Engagements' },
    'engagement.compare': { label: 'Compare engagements', area: 'Engagements' },
    // Scanner imports
    'import.upload': { label: 'Upload scanner output', area: 'Imports' },
    // Reports
    'report.generate.pdf': { label: 'Generate PDF report', area: 'Reports' },
    'report.generate.html': { label: 'Generate HTML report', area: 'Reports' },
    'report.generate.markdown': { label: 'Generate Markdown report', area: 'Reports' },
    'report.generate.docx': { label: 'Generate Word report', area: 'Reports' },
    'report.generate.xlsx': { label: 'Generate findings spreadsheet', area: 'Reports' },
    'report.generate.json': { label: 'Export report data (JSON)', area: 'Reports' },
    // Vault
    'vault.create': { label: 'Add vault entry', area: 'Vault' },
    'vault.reveal': { label: 'Reveal vault secret', area: 'Vault' },
    'vault.copy': { label: 'Copy vault secret', area: 'Vault' },
    // Attack graph
    'attack.chain.create': { label: 'Create attack chain', area: 'Attack graph' },
    'attack.layout.change': { label: 'Change attack graph layout', area: 'Attack graph' },
    // Notes & collaboration
    'note.create': { label: 'Create note', area: 'Notes' },
    'discussion.comment': { label: 'Post a comment', area: 'Collaboration' },
    'notification.mark_all_read': { label: 'Mark all notifications read', area: 'Collaboration' },
    // Cleanup
    'cleanup.create': { label: 'Log cleanup artifact', area: 'Cleanup' },
    'cleanup.mark_removed': { label: 'Mark cleanup artifact removed', area: 'Cleanup' },
    // Calendar & planning
    'calendar.event.create': { label: 'Create calendar event', area: 'Calendar' },
    'planning.view.switch': { label: 'Switch planning view', area: 'Planning' },
    // Automation
    'automation.create': { label: 'Create automation rule', area: 'Automation' },
    // Templates
    'template.tab.switch': { label: 'Switch template type tab', area: 'Templates' },
    // AI
    'ai.chat.open': { label: 'Open AI chat', area: 'AI' },
    'ai.chat.send': { label: 'Send AI chat message', area: 'AI' },
    // App chrome
    'ui.command_palette.open': { label: 'Open command palette', area: 'Navigation' },
    'ui.global_search': { label: 'Click into global search', area: 'Navigation' },
    'ui.engagement_switcher': { label: 'Switch active engagement', area: 'Navigation' },
    'ui.page_help.open': { label: 'Open page help', area: 'Help' },
    'ui.sidebar.collapse': { label: 'Collapse / expand sidebar', area: 'Navigation' },
    'ui.theme.change': { label: 'Change palette or accent', area: 'Preferences' },
} as const satisfies Record<string, FeatureInfo>;

export type ActionKey = keyof typeof ACTIONS;

/** Tag a clickable element: `<Button {...track('finding.create')}>`. */
export function track(key: ActionKey): { 'data-track': ActionKey } {
    return { 'data-track': key };
}

export function isActionKey(k: string): k is ActionKey {
    return Object.prototype.hasOwnProperty.call(ACTIONS, k);
}

// ── Page and tab views ─────────────────────────────────────────────────────

const ENGAGEMENT_TABS = [
    'overview', 'team', 'logs', 'assets', 'testcases', 'findings', 'attack',
    'notes', 'vault', 'attachments', 'cleanup', 'reporting',
] as const;

const slug = (s: string) => s.replace(/-/g, '_');

/** Simple pages: [name, label, area, matcher]. First hit wins, so specific
 *  paths come before their parents. */
const PAGE_RULES: [string, string, string, (p: string) => boolean][] = [
    ['page.dashboard', 'Dashboard', 'Home', p => p === '/' || p === '/dashboard'],
    ['page.engagement.evidence', 'Evidence detail', 'Engagements', p => /^\/engagements\/[^/]+\/evidence\//.test(p)],
    ['page.engagement.edit', 'Edit engagement', 'Engagements', p => /^\/engagements\/[^/]+\/edit$/.test(p)],
    ['page.engagement.new', 'New engagement', 'Engagements', p => p === '/engagements/new'],
    ['page.engagements', 'Engagements list', 'Engagements', p => p === '/engagements'],
    ['page.finding.new', 'New finding', 'Findings', p => p === '/findings/new'],
    ['page.finding.edit', 'Edit finding', 'Findings', p => /^\/findings\/[^/]+\/edit$/.test(p)],
    ['page.finding.detail', 'Finding detail', 'Findings', p => /^\/findings\/[^/]+$/.test(p)],
    ['page.findings', 'Findings list', 'Findings', p => p === '/findings'],
    ['page.testcase.new', 'New test case', 'Test cases', p => p === '/testcases/new'],
    ['page.testcase.edit', 'Edit test case', 'Test cases', p => /^\/testcases\/[^/]+\/edit$/.test(p)],
    ['page.testcase.detail', 'Test case detail', 'Test cases', p => /^\/testcases\/[^/]+$/.test(p)],
    ['page.testcases', 'Test cases list', 'Test cases', p => p === '/testcases'],
    ['page.asset.new', 'New asset', 'Assets', p => p === '/assets/new'],
    ['page.asset.edit', 'Edit asset', 'Assets', p => /^\/assets\/[^/]+\/edit$/.test(p)],
    ['page.asset.detail', 'Asset detail', 'Assets', p => /^\/assets\/[^/]+$/.test(p)],
    ['page.assets', 'Assets list', 'Assets', p => p === '/assets'],
    ['page.template.edit', 'Template editor', 'Templates', p => /^\/templates\/[^/]+\/[^/]+\/edit$/.test(p)],
    ['page.templates', 'Templates', 'Templates', p => p === '/templates'],
    ['page.admin.permissions', 'Admin: permission matrix', 'Admin', p => p === '/admin/permissions'],
    ['page.automations', 'Automations', 'Automation', p => p.startsWith('/automations')],
    ['page.calendar', 'Calendar', 'Calendar', p => p.startsWith('/calendar')],
    ['page.changelog', 'Changelog', 'Help', p => p.startsWith('/changelog')],
    ['page.clients', 'Clients', 'Clients', p => p.startsWith('/clients')],
    ['page.help', 'Help guide', 'Help', p => p.startsWith('/help')],
    ['page.imports', 'Scanner imports', 'Imports', p => p.startsWith('/imports')],
    ['page.infrastructure', 'Infrastructure', 'Infrastructure', p => p.startsWith('/infrastructure')],
    ['page.intelligence', 'Threat intelligence', 'Intelligence', p => p.startsWith('/intelligence')],
    ['page.notifications', 'Notifications', 'Collaboration', p => p.startsWith('/notifications')],
    ['page.planning', 'Planning', 'Planning', p => p.startsWith('/planning')],
    ['page.profile', 'Profile', 'Preferences', p => p.startsWith('/profile')],
    ['page.remediation', 'Remediation', 'Remediation', p => p.startsWith('/remediation')],
    ['page.search', 'Search results', 'Navigation', p => p.startsWith('/search')],
    ['page.stats', 'Stats', 'Stats', p => p.startsWith('/stats')],
    ['page.tags', 'Tags', 'Tags', p => p.startsWith('/tags')],
];

const ENGAGEMENT_TAB_LABELS: Record<string, string> = {
    overview: 'Overview', team: 'Team', logs: 'Activity log', assets: 'Assets', testcases: 'Test cases',
    findings: 'Findings', attack: 'Attack graph', notes: 'Notes', vault: 'Vault', attachments: 'Evidence list',
    cleanup: 'Cleanup', reporting: 'Reporting',
};

/** Every page name with its label, for the admin page's "never used" list. */
export const PAGES: Record<string, FeatureInfo> = {
    ...Object.fromEntries(PAGE_RULES.map(([k, label, area]) => [k, { label, area }])),
    ...Object.fromEntries(ENGAGEMENT_TABS.map(t => [
        `page.engagement.${t}`, { label: `Engagement: ${ENGAGEMENT_TAB_LABELS[t]}`, area: 'Engagements' }])),
    'page.engagement.plugin_tab': { label: 'Engagement: a plugin tab', area: 'Plugins' },
    ...Object.fromEntries(ADMIN_TAB_ORDER.map(t => [
        `page.admin.${slug(t)}`, { label: `Admin: ${t.replace(/-/g, ' ')}`, area: 'Admin' }])),
};

/**
 * The page name for a location, or null (sign-in pages and anything not
 * listed aren't counted). Only known tab values are used; anything else in
 * `?tab=` falls back to the page's default, never into the name.
 */
export function pageKey(pathname: string | null, tab: string | null): string | null {
    const p = (pathname || '').replace(/\/+$/, '') || '/';
    const plugin = /^\/plugins\/([a-z0-9-]+)(\/|$)/.exec(p);
    if (plugin) return `page.plugin.${slug(plugin[1])}`;
    if (/^\/engagements\/[^/]+$/.test(p) && p !== '/engagements/new') {
        if (!tab) return 'page.engagement.overview';
        // The Evidence tab was "attachments": it keeps that name here, so its
        // history carries over and it stays apart from the evidence detail page.
        const t = tab === 'evidence' ? 'attachments' : tab;
        if ((ENGAGEMENT_TABS as readonly string[]).includes(t)) return `page.engagement.${t}`;
        return 'page.engagement.plugin_tab';
    }
    if (p === '/admin') {
        const t = tab && ADMIN_TAB_ORDER.includes(tab) ? tab : 'users';
        return `page.admin.${slug(t)}`;
    }
    for (const [key, , , match] of PAGE_RULES) if (match(p)) return key;
    return null;
}

/** Label and area for any name this build knows (pages, plugin pages, clicks). */
export function featureInfo(key: string): FeatureInfo | null {
    if (isActionKey(key)) return ACTIONS[key];
    if (PAGES[key]) return PAGES[key];
    const plugin = /^page\.plugin\.([a-z0-9_]+)$/.exec(key);
    if (plugin) return { label: `Plugin page: ${plugin[1].replace(/_/g, ' ')}`, area: 'Plugins' };
    return null;
}
