/**
 * Which engagement permission(s) show each engagement-page tab: any one of
 * them is enough. An empty list means engagement_view, which opening the
 * page already requires. Each entry is the gate on the API the tab reads,
 * so a tab is shown exactly when its data would load:
 * the ATT&CK coverage endpoint is gated on finding_view, report layouts on
 * report_view (generating on report_generate), the activity log filters its
 * rows by what you can view.
 */
export const ENGAGEMENT_TAB_PERMISSIONS: Record<string, string[]> = {
    overview: [],
    team: [],
    logs: [],
    assets: ['asset_view'],
    testcases: ['testcase_view'],
    findings: ['finding_view'],
    attack: ['finding_view'],
    notes: ['note_view'],
    attachments: ['evidence_view'],
    vault: ['vault_view'],
    cleanup: ['cleanup_view'],
    reporting: ['report_view', 'report_generate'],
};

/** Plugin-registered tabs (`plugin:<slug>:<component>`) are the plugin's
 *  to gate: its own routes check the permissions its data needs. */
export const PLUGIN_TAB_PREFIX = 'plugin:';

export function canSeeEngagementTab(tab: string, can: (permission: string) => boolean): boolean {
    if (tab.startsWith(PLUGIN_TAB_PREFIX)) return true;
    const required = ENGAGEMENT_TAB_PERMISSIONS[tab];
    if (!required) return false;
    return required.length === 0 || required.some(can);
}

/** The tab to show for a requested one: itself when visible, else Overview.
 *  Until the permissions have loaded the request stands, so a shared
 *  `?tab=vault` link doesn't bounce to Overview and back. */
export function resolveEngagementTab(requested: string, can: (permission: string) => boolean, ready: boolean): string {
    if (!ready) return requested;
    return canSeeEngagementTab(requested, can) ? requested : 'overview';
}
