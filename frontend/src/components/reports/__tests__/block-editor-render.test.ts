// The options form and the block list rendered to static markup (no DOM:
// vitest runs in node), to check each schema type gets its control and the
// list shows what a row should.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';
import registryJson from '@/lib/__tests__/fixtures/report-blocks.json';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import type { LocalSection } from '@/lib/report-sections';
import { BlockOptionsForm } from '../block-options-form';
import { BlockListEditor } from '../block-list-editor';
import { previewRequestFor } from '../block-preview-panel';

const registry = registryJson as unknown as ReportBlockKind[];
const kind = (k: string) => registry.find(b => b.kind === k)!;

const form = (k: string, options: Record<string, unknown> | null = null, ctx = {}) =>
    renderToStaticMarkup(createElement(BlockOptionsForm, { block: kind(k), options, onChange: () => {}, ctx }));

/** The markup of one field's row. */
function fieldHtml(html: string, key: string): string {
    const start = html.indexOf(`data-field="${key}"`);
    expect(start, `field ${key}`).toBeGreaterThan(-1);
    const next = html.indexOf('data-field="', start + 1);
    return html.slice(start, next < 0 ? undefined : next);
}

describe('BlockOptionsForm', () => {
    const html = form('finding_details');

    it('renders a control for each schema type', () => {
        expect(fieldHtml(html, 'show_vector')).toContain('role="switch"');
        expect(fieldHtml(html, 'show_vector')).toContain('data-kind="boolean"');
        expect(fieldHtml(html, 'layout')).toContain('role="combobox"');
        expect(fieldHtml(html, 'compact_from')).toContain('data-kind="enum"');
        expect(fieldHtml(html, 'severities')).toContain('aria-pressed="true"');
        expect(fieldHtml(html, 'fields')).toContain('aria-label="Fields, in order"');
        expect(fieldHtml(html, 'field_labels')).toContain('data-kind="map"');
        // The narrative's mode was a one-value const until M10; now a select.
        expect(fieldHtml(form('attack_narrative'), 'mode')).toContain('data-kind="enum"');
        expect(fieldHtml(form('attack_coverage'), 'sources')).toContain('aria-pressed="true"');
        expect(fieldHtml(form('key_facts'), 'facts')).toContain('data-list-item="3"');
    });

    it('shows pretty labels, not keys', () => {
        expect(fieldHtml(html, 'severities')).toContain('Critical');
        expect(fieldHtml(html, 'status_groups')).toContain('In progress');
        expect(fieldHtml(html, 'fields')).toContain('Steps to reproduce');
        expect(html).toContain('Heading and pages');
    });

    it('offers report-visible custom fields as fields', () => {
        const withCf = form('finding_details', null, { customFields: { cwe_id: 'CWE' } });
        expect(fieldHtml(withCf, 'fields')).toContain('CWE (custom)');
        expect(fieldHtml(html, 'fields')).not.toContain('(custom)');
    });

    it('reflects stored values and marks changed fields with a reset', () => {
        const changed = form('finding_details', { severities: ['CRITICAL'], field_labels: { impact: 'Business impact' } });
        const sev = fieldHtml(changed, 'severities');
        expect(sev.match(/aria-pressed="true"/g)).toHaveLength(1);
        expect(sev).toContain('Reset Severities to its default');
        expect(fieldHtml(changed, 'field_labels')).toContain('value="Business impact"');
        expect(fieldHtml(changed, 'field_labels')).toContain('maxLength="80"');
        expect(fieldHtml(changed, 'layout')).not.toContain('to its default');
    });

    it('enables "Reset to defaults" only when something differs', () => {
        const btn = (h: string) => h.slice(h.lastIndexOf('<button', h.indexOf('Reset to defaults')), h.indexOf('Reset to defaults'));
        expect(btn(html)).toContain('disabled=""');
        expect(btn(form('finding_details', { layout: 'flow' }))).not.toContain('disabled=""');
    });

    it('string fields carry their maxLength', () => {
        expect(fieldHtml(form('key_facts', { facts: [{ figure: 'custom', label: 'Hosts', value: '12' }] }), 'facts'))
            .toMatch(/value="Hosts"[^>]*maxLength="40"|maxLength="40"[^>]*value="Hosts"/);
    });
});

describe('BlockListEditor', () => {
    const sec = (over: Partial<LocalSection>): LocalSection => ({
        localId: over.block_type ?? 'x', block_type: 'text', title: 'T', content: '', options: null, ...over,
    });
    const sections = [
        sec({ block_type: 'cover', title: 'Cover' }),
        sec({ block_type: 'key_facts', title: 'At a glance', page_break_before: true }),
        sec({ block_type: 'finding_details', title: 'Findings', options: { severities: ['CRITICAL', 'HIGH'] }, classification_level: 'S', classification_suffix: 'NF' }),
    ];
    // The text block's toolbar and library panel read queries (not fetched in a static render).
    const render = (props: Partial<Parameters<typeof BlockListEditor>[0]> = {}) => renderToStaticMarkup(
        createElement(QueryClientProvider, { client: new QueryClient() }, createElement(BlockListEditor, {
            sections, registry, onChange: () => {}, selectedId: null, onSelect: () => {}, canEdit: true,
            renderText: () => null, ...props,
        })));

    it('lists each block with its label, title, option summary and indicators, in order', () => {
        const html = render();
        const order = [...html.matchAll(/data-block-row="([a-z_]+)"/g)].map(m => m[1]);
        expect(order).toEqual(['cover', 'key_facts', 'finding_details']);
        expect(html).toContain('Finding details');
        expect(html).toContain('Severities: Critical, High');
        expect(html).toContain('S//NF');
        expect(html).toContain('Starts on a new page');
        expect(html).toContain('PDF only');
    });

    it('shows a save error on its block, and the editor for the selected one', () => {
        const html = render({ selectedId: 'finding_details', errors: { finding_details: "unknown option 'x'" } });
        expect(html).toContain("unknown option &#x27;x&#x27;");
        expect(html).toContain('data-testid="block-editor"');
        expect(html).toContain('data-testid="block-options-form"');
    });

    it('a text block linked to a library item is read-only, with edit-in-library and detach', () => {
        const html = render({ sections: [sec({ localId: 't', content_ref_id: 'lib-123' })], selectedId: 't', renderText: () => 'EDITOR' });
        expect(html).toContain('Uses library item');
        expect(html).toContain('lib-123');
        expect(html).toContain('Edit in library');
        expect(html).toContain('href="/templates?tab=report-content&amp;item=lib-123"');
        expect(html).toContain('Detach and edit here');
        expect(html).not.toContain('EDITOR');
        expect(html).not.toContain('data-testid="text-block-toolbar"');
    });

    it('a text block of its own has the toolbar; mentions only with an engagement', () => {
        const props = { sections: [sec({ localId: 't', content: 'Hello' })], selectedId: 't', renderText: () => 'EDITOR' };
        const inLayout = render({ ...props, mentions: { engagementId: 'e1', layoutId: 'L' } });
        expect(inLayout).toContain('data-testid="text-block-toolbar"');
        expect(inLayout).toContain('Insert variable');
        expect(inLayout).toContain('Mention finding');
        expect(inLayout).toContain('Mention figure');
        expect(inLayout).toContain('Insert from library');
        expect(inLayout).toContain('EDITOR');
        const inTemplate = render(props);
        expect(inTemplate).toContain('Insert variable');
        expect(inTemplate).not.toContain('Mention finding');
        expect(inTemplate).toContain('mentions: in an engagement');
        expect(render({ ...props, canEdit: false })).not.toContain('data-testid="text-block-toolbar"');
    });

    it('hides duplicate / remove without edit rights, and has an empty state', () => {
        expect(render()).toContain('aria-label="Remove block"');
        expect(render({ canEdit: false })).not.toContain('aria-label="Remove block"');
        expect(render({ sections: [] })).toContain('No blocks yet');
    });
});

describe('previewRequestFor', () => {
    const s: LocalSection = { localId: 'l', id: 'srv', block_type: 'finding_details', title: 'F', content: '', options: { layout: 'flow' } };
    const base = { engagementId: 'e', layoutId: 'L' };
    it('asks for a saved, unchanged block by id', () => {
        expect(previewRequestFor({ ...base, section: s, saved: true, themeId: 't' }))
            .toEqual({ engagement_id: 'e', layout_id: 'L', section_id: 'srv', theme_id: 't' });
    });
    it('sends the block itself when it has unsaved edits or no id', () => {
        const r = previewRequestFor({ ...base, section: s, saved: false });
        expect(r).toMatchObject({ block: { block_type: 'finding_details', title: 'F', options: { layout: 'flow' }, page_break_before: false } });
        expect(r).not.toHaveProperty('section_id');
        expect(previewRequestFor({ ...base, section: { ...s, id: undefined }, saved: true })).toHaveProperty('block');
    });
    it('nothing to preview without a layout or a block', () => {
        expect(previewRequestFor({ ...base, section: null, saved: false })).toBeNull();
        expect(previewRequestFor({ ...base, layoutId: null, section: s, saved: true })).toBeNull();
    });
});
