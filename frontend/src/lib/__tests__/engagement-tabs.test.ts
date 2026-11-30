import { describe, expect, it } from 'vitest';

import { canSeeEngagementTab, ENGAGEMENT_TAB_PERMISSIONS, resolveEngagementTab } from '../engagement-tabs';

const holding = (...perms: string[]) => (p: string) => perms.includes(p);

describe('engagement tabs', () => {
    it('shows the always-open tabs with no view permissions', () => {
        for (const tab of ['overview', 'team', 'logs']) expect(canSeeEngagementTab(tab, holding())).toBe(true);
        expect(canSeeEngagementTab('vault', holding())).toBe(false);
    });

    it('needs any one of the listed permissions', () => {
        expect(canSeeEngagementTab('vault', holding('vault_view'))).toBe(true);
        expect(canSeeEngagementTab('reporting', holding('report_generate'))).toBe(true);
        expect(canSeeEngagementTab('attack', holding('testcase_view'))).toBe(false);
    });

    it('hides an unknown tab', () => {
        expect(canSeeEngagementTab('nope', holding(...Object.values(ENGAGEMENT_TAB_PERMISSIONS).flat()))).toBe(false);
    });

    it('leaves plugin tabs to the plugin', () => {
        expect(resolveEngagementTab('plugin:jira:Issues', holding(), true)).toBe('plugin:jira:Issues');
    });

    it('falls back to overview only once permissions are known', () => {
        expect(resolveEngagementTab('vault', holding(), false)).toBe('');
        expect(resolveEngagementTab('team', holding(), false)).toBe('team');
        expect(resolveEngagementTab('vault', holding(), true)).toBe('overview');
        expect(resolveEngagementTab('vault', holding('vault_view'), true)).toBe('vault');
    });
});
