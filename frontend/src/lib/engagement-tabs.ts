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
    evidence: ['evidence_view'],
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

/** Shown while a gated tab waits for the permissions: no tab has this
 *  value, so nothing mounts (and fetches) before we know it's allowed. */
export const PENDING_TAB = '';

/** The tab to show for a requested one: itself when visible, else Overview.
 *  Until the permissions have loaded, an always-open tab shows and a gated
 *  one waits (PENDING_TAB) rather than bouncing a shared `?tab=vault` link to
 *  Overview, or mounting a tab whose requests would be refused. */
/** Old `?tab=` values still opened by saved links and notifications. */
const RENAMED_TABS: Record<string, string> = { attachments: 'evidence' };

/** The current name of a `?tab=` value (renamed tabs map to their new name). */
export function canonicalEngagementTab(tab: string): string {
    return RENAMED_TABS[tab] ?? tab;
}

export function resolveEngagementTab(requested: string, can: (permission: string) => boolean, ready: boolean): string {
    if (!ready) return canSeeEngagementTab(requested, () => false) ? requested : PENDING_TAB;
    return canSeeEngagementTab(requested, can) ? requested : 'overview';
}
