import { describe, expect, it } from 'vitest';
import { matchesEngagementType, startingTemplateFor, templatesForEngagement } from '../starting-layouts';
import { itemKindForBlock } from '@/components/reports/report-item-picker';

const T = (id: string, name: string, types: string[] | null, is_system = true) =>
    ({ id, name, engagement_types: types, is_system });

describe('starting layouts', () => {
    const templates = [
        T('ext', 'External penetration test', ['External Penetration Test', 'External Pentest']),
        T('red', 'Red team', ['Red Team', 'Purple Team']),
        T('att', 'Attestation letter', []),
        T('std', 'Standard Pentest Report', null, false),
    ];

    it('matches the engagement type without case or outer spaces', () => {
        expect(matchesEngagementType(templates[0], 'external pentest ')).toBe(true);
        expect(matchesEngagementType(templates[0], 'Internal Pentest')).toBe(false);
        expect(matchesEngagementType(templates[0], '')).toBe(false);
        expect(matchesEngagementType(templates[3], 'External Pentest')).toBe(false);
    });

    it('preselects the template for the type, an administrator’s own first', () => {
        expect(startingTemplateFor(templates, 'Purple Team')?.id).toBe('red');
        expect(startingTemplateFor(templates, 'Wireless Assessment')).toBeNull();
        expect(startingTemplateFor(templates, undefined)).toBeNull();
        const own = T('own', 'Our red team report', ['Red Team'], false);
        expect(startingTemplateFor([...templates, own], 'Red Team')?.id).toBe('own');
    });

    it('lists the templates for the type first, then the rest by name', () => {
        expect(templatesForEngagement(templates, 'Red Team').map(t => t.id)).toEqual(['red', 'att', 'ext', 'std']);
    });

    it('gives key facts and the overview the findings picker only in a layout without findings blocks', () => {
        expect(itemKindForBlock('key_facts')).toBeNull();
        expect(itemKindForBlock('key_facts', true)).toBe('findings');
        expect(itemKindForBlock('risk_overview', true)).toBe('findings');
        expect(itemKindForBlock('text', true)).toBeNull();
        expect(itemKindForBlock('finding_details')).toBe('findings');
    });
});
