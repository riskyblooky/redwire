import { describe, expect, it } from 'vitest';
import { DEFAULT_TEMPLATE_WORKFLOW, TEMPLATE_STATUS_ORDER, templateStatusStyle } from '@/lib/template-status';

describe('template statuses', () => {
    it('mirror backend TemplateStatus + TEMPLATE_STATUS_DEFAULTS', () => {
        expect(TEMPLATE_STATUS_ORDER).toEqual(['DRAFT', 'SUBMITTED', 'PUBLISHED', 'ARCHIVED']);
        expect(Object.keys(DEFAULT_TEMPLATE_WORKFLOW.statuses).sort()).toEqual([...TEMPLATE_STATUS_ORDER].sort());
        expect(DEFAULT_TEMPLATE_WORKFLOW.require_review).toEqual({ finding: true, testcase: true, runbook: true });
    });

    it('builds a badge style from a colour', () => {
        expect(templateStatusStyle('#22c55e')).toEqual({ color: '#22c55e', backgroundColor: '#22c55e1a', borderColor: '#22c55e4d' });
    });
});
