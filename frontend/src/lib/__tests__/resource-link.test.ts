import { describe, expect, it } from 'vitest';
import { resourceLink } from '@/lib/resource-link';

// Same table as backend/tests/test_finding_notification_link.py
// (test_comment_and_automation_links_agree): keep the two in step.
describe('lib/resource-link', () => {
    it('matches the backend resource_link', () => {
        const cases: Record<string, [string, string]> = {
            finding: ['f1', '/findings/f1?engagementId=e1'],
            testcase: ['t1', '/testcases/t1?engagementId=e1'],
            asset: ['a1', '/assets/a1?engagementId=e1'],
            note: ['n1', '/engagements/e1?tab=notes&noteId=n1'],
            vault_item: ['v1', '/engagements/e1?tab=vault'],
            vault: ['v1', '/engagements/e1?tab=vault'],
            cleanup_artifact: ['c1', '/engagements/e1?tab=cleanup'],
            report_section: ['s1', '/engagements/e1?tab=reporting&sectionId=s1'],
            evidence: ['x1', '/engagements/e1/evidence/x1'],
            report_layout: ['l1', '/engagements/e1?tab=reporting'],
            engagement_report: ['r1', '/engagements/e1?tab=reporting'],
        };
        for (const [rt, [rid, want]] of Object.entries(cases)) {
            expect(resourceLink(rt, rid, 'e1'), rt).toBe(want);
        }
    });

    it('opens the evidence tab when the item is unknown', () => {
        expect(resourceLink('evidence', null, 'e1')).toBe('/engagements/e1?tab=evidence');
    });

    it('links an engagement, and nothing without an engagement', () => {
        expect(resourceLink('engagement', 'e1', null)).toBe('/engagements/e1');
        expect(resourceLink('evidence', 'x1', null)).toBeNull();
        expect(resourceLink('user', 'u1', null)).toBeNull();
    });
});
