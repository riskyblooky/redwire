/**
 * Which global permission(s) grant access to each admin tab. Empty array = the
 * tab is ADMIN/READ_ONLY_ADMIN-only (no delegatable permission). Keeps the admin
 * page and AdminGuard in agreement so a delegated permission-holder can enter
 * the admin area and see only the tabs they can actually manage.
 *
 * Permission strings are the enum values from backend models/permission.py.
 */
export const ADMIN_TAB_PERMISSIONS: Record<string, string[]> = {
    users: ['view_all_users', 'manage_users'],
    security: ['view_security_center', 'manage_security_center'],
    usage: ['view_usage_analytics', 'manage_site_settings'], // settings section checks manage_site_settings
    permissions: ['manage_groups', 'manage_engagement_roles'],
    policies: ['manage_site_settings', 'manage_stats_pages'], // each section checks its own
    'registration-codes': ['manage_registration_codes'],
    types: ['manage_configurable_types'],
    authentication: [],            // LDAP/SAML/SMTP config — admin-only
    'api-tokens': ['api_token_manage'],
    wordlists: ['wordlist_manage'],
    ai: ['manage_site_settings'],
    skills: ['skill_create', 'skill_edit', 'skill_delete', 'skill_manage_categories'],
    widgets: ['manage_dashboard_widgets'],
    'custom-fields': ['manage_custom_fields'],
    plugins: ['manage_plugins'],
    email: [],                     // admin-only
    audit: ['view_all_engagements'], // deleted-engagement audit logs
};

/** Tab render order — matches the TabsList in the admin page. */
export const ADMIN_TAB_ORDER = [
    'users', 'security', 'usage', 'permissions', 'policies', 'registration-codes', 'types', 'authentication',
    'api-tokens', 'wordlists', 'ai', 'skills', 'widgets', 'custom-fields',
    'plugins', 'email', 'audit', 'about',
];

/** Tab names as the admin page's tab bar shows them (command palette entries). */
export const ADMIN_TAB_LABELS: Record<string, string> = {
    users: 'Operators', security: 'Security', usage: 'Usage', permissions: 'Permissions',
    policies: 'Policies', 'registration-codes': 'Invite Codes', types: 'Taxonomy',
    authentication: 'Auth & Sessions', 'api-tokens': 'API Tokens', wordlists: 'Wordlists',
    ai: 'AI Assistant', skills: 'Skills', widgets: 'Widgets', 'custom-fields': 'Custom Fields',
    plugins: 'Plugins', email: 'Email', audit: 'Audit', about: 'About & System Status',
};

/** Link to an admin tab (and optionally a sub-tab inside it). */
export function adminTabHref(tab: string, sub?: string): string {
    return `/admin?tab=${encodeURIComponent(tab)}${sub ? `&sub=${encodeURIComponent(sub)}` : ''}`;
}

/** Tabs anyone who can enter the admin area sees (version and build info). */
const OPEN_ADMIN_TABS = new Set(['about']);

/** The union of delegatable admin-surface permissions — holding ANY of these
 *  grants entry to the admin area (in addition to the admin roles). */
export const ADMIN_SURFACE_PERMISSIONS: string[] = Array.from(
    new Set(Object.values(ADMIN_TAB_PERMISSIONS).flat())
);

/** Can this user see a given admin tab? Admin roles see everything; otherwise
 *  the user must hold one of the tab's permissions. */
export function canSeeAdminTab(tab: string, isAdminView: boolean, perms: string[]): boolean {
    if (isAdminView || OPEN_ADMIN_TABS.has(tab)) return true;
    const required = ADMIN_TAB_PERMISSIONS[tab] || [];
    return required.length > 0 && required.some((p) => perms.includes(p));
}
