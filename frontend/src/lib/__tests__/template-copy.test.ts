import { describe, expect, it } from 'vitest';
import {
    contentFields, copyName, copyReportLayout, copyReportTheme, copyRunbook, copyTitledTemplate, NAME_MAX, TITLE_MAX,
} from '../template-copy';

describe('copyName', () => {
    it('prefixes and trims to the field limit', () => {
        expect(copyName('SQLi')).toBe('Copy of SQLi');
        expect(copyName('x'.repeat(600))).toHaveLength(TITLE_MAX);
        expect(copyName('x'.repeat(600), NAME_MAX)).toHaveLength(NAME_MAX);
    });
});

describe('contentFields', () => {
    it('drops server-managed fields, user refs and nulls', () => {
        expect(contentFields({
            id: '1', title: 'T', status: 'PUBLISHED', review_note: 'n', usage_count: 3,
            created_by: 'u', created_by_full_name: 'Alice', published_by_username: 'bob',
            created_at: 'x', updated_at: 'y', submitted_at: null, published_at: 'z', published_by: 'b',
            impact: null, default_severity: 'HIGH', attack_technique_ids: ['T1190'],
        })).toEqual({ title: 'T', default_severity: 'HIGH', attack_technique_ids: ['T1190'] });
    });
});

describe('copyTitledTemplate', () => {
    it('carries the content and retitles', () => {
        const body = copyTitledTemplate({ id: '1', title: 'XSS', description: 'd', category: 'Web', status: 'ARCHIVED' });
        expect(body).toEqual({ title: 'Copy of XSS', description: 'd', category: 'Web' });
    });
});

describe('copyRunbook', () => {
    it('lists parents before children and keeps the tree', () => {
        const body = copyRunbook({
            name: 'RB', description: null, runbook_type: 'Web',
            items: [
                { id: 'c', template_id: 'tc', parent_id: 'a', sort_order: 0 },
                { id: 'b', template_id: 'tb', parent_id: null, sort_order: 1 },
                { id: 'a', template_id: 'ta', parent_id: null, sort_order: 0 },
                { id: 'o', template_id: 'to', parent_id: 'gone', sort_order: 2 },
            ],
        });
        expect(body.name).toBe('Copy of RB');
        expect(body.description).toBeUndefined();
        expect(body.items.map(i => i.temp_key)).toEqual(['a', 'c', 'b', 'o']);
        expect(body.items.find(i => i.temp_key === 'c')?.parent_temp_key).toBe('a');
        // A dangling parent becomes a root rather than a 400.
        expect(body.items.find(i => i.temp_key === 'o')?.parent_temp_key).toBeNull();
    });
});

describe('copyReportLayout', () => {
    it('keeps each block with its options, marking and page break, in order; settings and types too', () => {
        const body = copyReportLayout({
            name: 'Layout', description: 'd', settings: { number_headings: true }, engagement_types: ['Red Team'],
            sections: [
                { block_type: 'finding_details', title: 'F', content: null, sort_order: 5, options: { layout: 'flow' },
                    classification_level: 'S', classification_suffix: null, page_break_before: true },
                { block_type: 'text', title: 'Intro', content: 'hi', sort_order: 1, options: {}, content_ref_id: 'lib-1' },
            ].map(s => ({ ...s, id: 'x', section_type: null })),
        });
        expect(body).toEqual({
            name: 'Copy of Layout', description: 'd', settings: { number_headings: true }, engagement_types: ['Red Team'],
            sections: [
                { block_type: 'text', title: 'Intro', content: 'hi', sort_order: 0, options: null, content_ref_id: 'lib-1',
                    classification_level: null, classification_suffix: null, page_break_before: false },
                { block_type: 'finding_details', title: 'F', content: '', sort_order: 1, options: { layout: 'flow' }, content_ref_id: null,
                    classification_level: 'S', classification_suffix: null, page_break_before: true },
            ],
        });
    });

    it('never copies the system slug or flag; a section from before blocks keeps its old kind', () => {
        const body = copyReportLayout({
            name: 'Sys', sections: [{ section_type: 'findings', title: 'F', sort_order: 0 }],
            ...({ slug: 'external', is_system: true } as object),
        });
        expect(body).not.toHaveProperty('slug');
        expect(body).not.toHaveProperty('is_system');
        expect(body.sections[0]).toMatchObject({ section_type: 'findings', title: 'F' });
        expect(body.sections[0]).not.toHaveProperty('block_type');
    });
});

describe('copyReportTheme', () => {
    it('never copies the default flag', () => {
        const body = copyReportTheme({ id: 't', name: 'Blue', primary_color: '#000', is_default: true, logo_base64: null });
        expect(body).toEqual({ name: 'Copy of Blue', primary_color: '#000', is_default: false });
    });
});
