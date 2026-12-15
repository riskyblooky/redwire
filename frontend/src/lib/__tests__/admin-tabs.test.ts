import { describe, expect, it } from 'vitest';
import { ADMIN_TAB_LABELS, ADMIN_TAB_ORDER, ADMIN_TAB_PERMISSIONS, adminTabHref, canSeeAdminTab } from '@/lib/admin-tabs';

describe('admin tabs', () => {
    it('labels every tab, and every gated tab is in the order', () => {
        for (const t of ADMIN_TAB_ORDER) expect(ADMIN_TAB_LABELS[t]).toBeTruthy();
        for (const t of Object.keys(ADMIN_TAB_PERMISSIONS)) expect(ADMIN_TAB_ORDER).toContain(t);
    });

    it('links a tab and a sub-tab', () => {
        expect(adminTabHref('types')).toBe('/admin?tab=types');
        expect(adminTabHref('types', 'findings')).toBe('/admin?tab=types&sub=findings');
        expect(adminTabHref('registration-codes')).toBe('/admin?tab=registration-codes');
    });

    it('gates tabs on permissions, not roles', () => {
        expect(canSeeAdminTab('security', false, ['view_security_center'])).toBe(true);
        expect(canSeeAdminTab('security', false, ['manage_users'])).toBe(false);
        expect(canSeeAdminTab('authentication', false, ['manage_site_settings'])).toBe(false); // admin-only
        expect(canSeeAdminTab('authentication', true, [])).toBe(true);
        expect(canSeeAdminTab('about', false, [])).toBe(true);
    });
});
