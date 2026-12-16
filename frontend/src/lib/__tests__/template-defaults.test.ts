import { describe, expect, it } from 'vitest';
import type { PickerTemplate } from '@/lib/hooks/use-template-picker';
import { hasTemplateDefaultChanges, templateDefaultChanges, type FindingDefaultsState } from '@/lib/template-defaults';

const tmpl = (over: Partial<PickerTemplate> = {}): PickerTemplate => ({
    id: 't1', title: 'SMB signing', category: null, description: 'd', usage_count: 0, attack_technique_ids: [], ...over,
});
const cur = (over: Partial<FindingDefaultsState> = {}): FindingDefaultsState => ({
    severity: 'MEDIUM', cvss_score: 5, cvss_vector: '', score_model: '', score_inputs: null, tag_ids: [], ...over,
});
const CVSS = { AV: 'N', AC: 'L' };

describe('templateDefaultChanges', () => {
    it('reports nothing for a template without defaults', () => {
        expect(hasTemplateDefaultChanges(templateDefaultChanges(tmpl(), cur(), ['cvss31'], []))).toBe(false);
    });

    it('offers a differing severity only', () => {
        expect(templateDefaultChanges(tmpl({ default_severity: 'HIGH' }), cur(), [], []).severity)
            .toEqual({ from: 'MEDIUM', to: 'HIGH' });
        expect(templateDefaultChanges(tmpl({ default_severity: 'MEDIUM' }), cur(), [], []).severity).toBeNull();
    });

    it('brings the scoring inputs when the engagement allows the model', () => {
        const t = tmpl({ default_cvss_score: 9.8, default_cvss_vector: 'CVSS:3.1/AV:N', default_score_model: 'cvss31',
            default_score_inputs: CVSS });
        const allowed = templateDefaultChanges(t, cur(), ['cvss31'], []).score!;
        expect(allowed.modelId).toBe('cvss31');
        expect(allowed.patch).toEqual({ cvss_score: 9.8, cvss_vector: 'CVSS:3.1/AV:N', score_model: 'cvss31', score_inputs: CVSS });
        expect(allowed.from).toEqual({ score: 5, vector: '' });

        const refused = templateDefaultChanges(t, cur(), ['usaf-rac'], []).score!;
        expect(refused.modelId).toBeNull();
        expect(refused.patch).toEqual({ cvss_score: 9.8, cvss_vector: 'CVSS:3.1/AV:N', score_model: '', score_inputs: null });
    });

    it('skips a score the finding already has', () => {
        const t = tmpl({ default_cvss_score: 5, default_cvss_vector: 'V' });
        expect(templateDefaultChanges(t, cur({ cvss_score: '5', cvss_vector: 'V' }), [], []).score).toBeNull();
        const scored = tmpl({ default_cvss_score: 5, default_cvss_vector: 'V', default_score_model: 'cvss31', default_score_inputs: CVSS });
        expect(templateDefaultChanges(scored, cur({ cvss_score: 5, cvss_vector: 'V', score_model: 'cvss31', score_inputs: CVSS }),
            ['cvss31'], []).score).toBeNull();
        // Same numbers but hand-scored: applying brings the inputs.
        expect(templateDefaultChanges(scored, cur({ cvss_score: 5, cvss_vector: 'V' }), ['cvss31'], []).score).not.toBeNull();
    });

    it('adds only existing tags the finding lacks', () => {
        const t = tmpl({ default_tag_ids: ['a', 'b', 'gone', 'b'] });
        expect(templateDefaultChanges(t, cur({ tag_ids: ['a'] }), [], ['a', 'b']).addTagIds).toEqual(['b']);
    });
});
