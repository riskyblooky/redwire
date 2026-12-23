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
import { BlockPreviewPanel, PREVIEW_PREF, PreviewRail, previewRequestFor, readPreviewPref, readZoomPref, stepZoom, writePreviewPref, ZOOM_PREF } from '../block-preview-panel';
import { clampSplit, readSplitPref, SPLIT_DEFAULT, SPLIT_MAX, SPLIT_MIN, SPLIT_PREF, splitAt } from '../block-expanded-view';
import { BlockFields, markTooltip } from '../block-fields';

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
        expect(html).toContain('No Markdown');       // key facts: every format but Markdown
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

describe('BlockListEditor: insert lines', () => {
    const sec = (localId: string, over: Partial<LocalSection> = {}): LocalSection => ({
        localId, block_type: 'text', title: localId, content: '', options: null, ...over,
    });
    const sections = [sec('a'), sec('b', { block_type: 'cover' }), sec('c', { block_type: 'key_facts' })];
    const render = (props: Partial<Parameters<typeof BlockListEditor>[0]> = {}) => renderToStaticMarkup(
        createElement(QueryClientProvider, { client: new QueryClient() }, createElement(BlockListEditor, {
            sections, registry, onChange: () => {}, selectedId: null, onSelect: () => {}, canEdit: true,
            renderText: (s) => `EDITOR:${s.localId}`, ...props,
        })));
    const zones = (html: string) => [...html.matchAll(/data-insert-at="(\d+)"/g)].map(m => Number(m[1]));

    it('one above the first, one between each pair, one below the last; each a labelled button', () => {
        const html = render();
        expect(zones(html)).toEqual([0, 1, 2, 3]);
        expect(html).toContain('aria-label="Add a block at the top"');
        expect(html).toContain('aria-label="Add a block after block 1"');
        expect(html).toContain('aria-label="Add a block at the end"');
        // In order: zone, row, zone, row, zone, row, zone.
        const seq = [...html.matchAll(/data-(insert-at|block-row)="/g)].map(m => m[1]);
        expect(seq).toEqual(['insert-at', 'block-row', 'insert-at', 'block-row', 'insert-at', 'block-row', 'insert-at']);
    });

    it('none without edit rights', () => {
        const html = render({ canEdit: false });
        expect(zones(html)).toEqual([]);
        expect(html).not.toContain('Add a block');
    });

    it('has an Expand all button', () => {
        expect(render()).toContain('Expand all');
    });
});

describe('BlockListEditor: expanded view', () => {
    const sec = (localId: string, over: Partial<LocalSection> = {}): LocalSection => ({
        localId, block_type: 'text', title: `Title ${localId}`, content: '', options: null, ...over,
    });
    const sections = [
        sec('t1', { id: 'srv-1' }),
        sec('fd', { block_type: 'finding_details', title: 'Findings' }),
        sec('t2', { classification_level: 'U' }),
    ];
    const render = (props: Partial<Parameters<typeof BlockListEditor>[0]> = {}) => renderToStaticMarkup(
        createElement(QueryClientProvider, { client: new QueryClient() }, createElement(BlockListEditor, {
            sections, registry, onChange: () => {}, selectedId: 'fd', onSelect: () => {}, canEdit: true,
            renderText: (s) => `EDITOR:${s.localId}`, expanded: true, ...props,
        })));

    it('every block in a card, in order, each with its full editor', () => {
        const html = render();
        expect(html).toContain('data-testid="block-expanded-view"');
        expect([...html.matchAll(/data-expanded-block="([a-z0-9]+)"/g)].map(m => m[1])).toEqual(['t1', 'fd', 't2']);
        // Every text block's editor is mounted at once (each joins its own live room).
        expect(html).toContain('EDITOR:t1');
        expect(html).toContain('EDITOR:t2');
        // The options, new page and marking are behind each card's cog, not in its body.
        expect(html).not.toContain('data-testid="block-options-form"');
        expect(html).not.toContain('Start on a new page');
        expect(html.match(/aria-label="Block settings"/g)).toHaveLength(3);
        expect(html.match(/data-testid="text-block-toolbar"/g)).toHaveLength(2);
        // Ids stay unique with several editors open.
        expect(html).toContain('id="block-title-t1"');
        expect(html).toContain('id="block-title-t2"');
        // The list is not rendered beside it.
        expect(html).not.toContain('data-block-row=');
        expect(html).toContain('Back to the block list');
    });

    // The cards only, without the left block list (which has its own rows, + lines and handles).
    const cards = (html: string) => html.replace(/<nav aria-label="Blocks"[\s\S]*?<\/nav>/, '');
    const nav = (html: string) => html.match(/<nav aria-label="Blocks"[\s\S]*?<\/nav>/)?.[0] ?? '';

    it('insert lines between the cards, above the first and below the last', () => {
        const html = cards(render());
        expect([...html.matchAll(/data-insert-at="(\d+)"/g)].map(m => Number(m[1]))).toEqual([0, 1, 2, 3]);
        expect(render({ canEdit: false })).not.toContain('data-insert-at=');
    });

    it('card headers: duplicate / remove only with edit rights, drag handle, collapse toggle', () => {
        const html = cards(render());
        expect(html.match(/aria-label="Remove block"/g)).toHaveLength(3);
        expect(html.match(/aria-label="Drag to reorder"/g)).toHaveLength(3);
        expect(html).toContain('aria-label="Collapse block"');
        expect(html).toContain('Collapse blocks');
        expect(render({ canEdit: false })).not.toContain('aria-label="Remove block"');
    });

    it('a block list on the left: every block in order, with drag handles, + lines and Add', () => {
        const html = nav(render());
        expect([...html.matchAll(/data-nav-block="([a-z0-9]+)"/g)].map(m => m[1])).toEqual(['t1', 'fd', 't2']);
        expect(html.match(/aria-label="Drag to reorder"/g)).toHaveLength(3);
        expect([...html.matchAll(/data-insert-at="(\d+)"/g)].map(m => Number(m[1]))).toEqual([0, 1, 2, 3]);
        expect(html).toContain('aria-label="Add block"');
        const readOnly = nav(render({ canEdit: false }));
        expect(readOnly).toContain('data-nav-block="t1"');
        expect(readOnly).not.toContain('data-insert-at=');
    });

    it('a divider between the cards and the preview, only when the preview is open', () => {
        expect(render({ preview: 'PREVIEW-PANEL' })).toContain('data-testid="preview-split"');
        expect(render({ preview: 'PREVIEW-PANEL', previewCollapsed: true })).not.toContain('data-testid="preview-split"');
        expect(render()).not.toContain('data-testid="preview-split"');
    });

    it('shows the caller actions and the preview', () => {
        const html = render({ expandedActions: 'SAVE-BUTTON', expandedTitle: 'Report Builder · Final', preview: 'PREVIEW-PANEL' });
        expect(html).toContain('SAVE-BUTTON');
        expect(html).toContain('Report Builder · Final');
        expect(html).toContain('PREVIEW-PANEL');
    });

    it('marks a stale mark in the card header; Clear is in its settings', () => {
        const html = render({ markingLevels: null });
        expect(html).toContain('U<span>· not in use</span>');
        expect(html).not.toContain('data-testid="unused-mark-note"');
    });

    describe('a card body and its settings panel split the fields', () => {
        const fields = (part: 'all' | 'content' | 'settings', section: LocalSection) => renderToStaticMarkup(
            createElement(QueryClientProvider, { client: new QueryClient() }, createElement(BlockFields, {
                section, block: registry.find(b => b.kind === section.block_type), registryLoaded: true, canEdit: true,
                ctx: {}, markState: { kind: 'unused', text: 'U', level: 'U', reason: 'no-profile' },
                patch: () => {}, update: () => {}, renderText: () => 'EDITOR', textEditor: null, onEditorReady: () => {},
                renderMarking: () => 'MARKING-FIELD', renderExtras: () => 'THREADS', part,
            })));
        const text = sec('x', { classification_level: 'U' });
        const fd = sec('y', { block_type: 'finding_details' });

        it('the body: title, content and extras; no settings', () => {
            const html = fields('content', text);
            expect(html).toContain('id="block-title-x"');
            expect(html).toContain('EDITOR');
            expect(html).toContain('THREADS');
            for (const no of ['MARKING-FIELD', 'Start on a new page', 'data-testid="unused-mark-note"', 'data-testid="block-options-form"']) {
                expect(html).not.toContain(no);
            }
        });

        it('the settings: marking (with Clear), new page and options; no title or content', () => {
            const html = fields('settings', fd);
            for (const yes of ['MARKING-FIELD', 'Start on a new page', 'data-testid="unused-mark-note"', 'Clear marking', 'data-testid="block-options-form"']) {
                expect(html).toContain(yes);
            }
            expect(html).not.toContain('id="block-title-y"');
            expect(html).not.toContain('THREADS');
        });

        it('all (the single-block pane) has everything', () => {
            const html = fields('all', fd);
            for (const yes of ['id="block-title-y"', 'THREADS', 'Start on a new page', 'data-testid="block-options-form"']) {
                expect(html).toContain(yes);
            }
        });
    });
});

describe('stale block marks', () => {
    const sec = (over: Partial<LocalSection>): LocalSection => ({
        localId: 'b', block_type: 'text', title: 'T', content: '', options: null, ...over,
    });
    const render = (props: Partial<Parameters<typeof BlockListEditor>[0]>) => renderToStaticMarkup(
        createElement(QueryClientProvider, { client: new QueryClient() }, createElement(BlockListEditor, {
            sections: [sec({ classification_level: 'U' })], registry, onChange: () => {}, selectedId: 'b', onSelect: () => {},
            canEdit: true, renderText: () => null, ...props,
        })));
    const levels = [{ abbreviation: 'U', full_name: 'Unclassified' }, { abbreviation: 'S', full_name: 'Secret' }] as never;

    it('no marking profile: greyed badge, the reason, and Clear marking in the editor', () => {
        const html = render({ markingLevels: null });
        expect(html).toContain('data-mark-state="unused"');
        expect(html).toContain('· not in use');
        expect(html).toContain('title="Marked U, but this engagement has no marking profile, so the mark isn&#x27;t printed"');
        expect(html).toContain('data-testid="unused-mark-note"');
        expect(html).toContain('Clear marking');
    });

    it('no Clear button without edit rights (the note still says why)', () => {
        const html = render({ markingLevels: null, canEdit: false });
        expect(html).toContain('data-testid="unused-mark-note"');
        expect(html).not.toContain('Clear marking');
    });

    it('a level of the profile: the level label in the tooltip, no note', () => {
        const html = render({ markingLevels: levels });
        expect(html).toContain('data-mark-state="valid"');
        expect(html).toContain('title="Block marked U (Unclassified)"');
        expect(html).not.toContain('unused-mark-note');
    });

    it('a level the profile lacks: not in profile', () => {
        const html = render({ markingLevels: levels, sections: [sec({ classification_level: 'TS' })] });
        expect(html).toContain('· not in profile');
        expect(html).toContain('Clear marking');
    });

    it('not flagged while the profile is unknown', () => {
        const html = render({ markingLevels: undefined });
        expect(html).toContain('data-mark-state="valid"');
        expect(html).not.toContain('unused-mark-note');
    });

    it('template wording', () => {
        expect(markTooltip({ kind: 'unused', text: 'U', level: 'U', reason: 'no-profile' }, 'template'))
            .toContain('there is no default marking profile');
        expect(markTooltip({ kind: 'unused', text: 'U', level: 'U', reason: 'not-in-profile' }, 'template'))
            .toBe("Marked U, but U isn't a level of the default marking profile");
        expect(markTooltip({ kind: 'unused', text: 'U', level: 'U', reason: 'not-in-profile' }, 'engagement'))
            .toContain("isn't a level of this engagement's profile");
    });
});

describe('preview zoom', () => {
    it('steps through the zoom levels and stops at either end', () => {
        expect(stepZoom(1, 1)).toBe(1.25);
        expect(stepZoom(1, -1)).toBe(0.75);
        expect(stepZoom(2, 1)).toBe(2);
        expect(stepZoom(0.5, -1)).toBe(0.5);
        expect(stepZoom(0.9, 1)).toBe(1.25);      // an unknown value counts as fit
    });

    it('remembers a zoom level and ignores anything else', () => {
        const m = new Map<string, string>();
        const st = { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); } };
        expect(readZoomPref(st)).toBe(1);
        m.set(ZOOM_PREF, '1.5');
        expect(readZoomPref(st)).toBe(1.5);
        m.set(ZOOM_PREF, '9');
        expect(readZoomPref(st)).toBe(1);
        expect(readZoomPref({ getItem: () => { throw new Error('denied'); }, setItem: () => {} })).toBe(1);
    });
});

describe('preview minimise', () => {
    const memory = () => {
        const m = new Map<string, string>();
        return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, m };
    };

    it('shown by default, remembered when hidden and shown again', () => {
        const st = memory();
        expect(readPreviewPref(st)).toBe(true);
        writePreviewPref(st, false);
        expect(st.m.get(PREVIEW_PREF)).toBe('off');
        expect(readPreviewPref(st)).toBe(false);
        writePreviewPref(st, true);
        expect(readPreviewPref(st)).toBe(true);
    });

    it('survives blocked storage', () => {
        const blocked = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
        expect(readPreviewPref(blocked)).toBe(true);
        expect(() => writePreviewPref(blocked, false)).not.toThrow();
        expect(readPreviewPref(null)).toBe(true);
    });

    it('the panel has a hide control; the rail brings it back', () => {
        const panel = renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() },
            createElement(BlockPreviewPanel, { request: null, onClose: () => {} })));
        expect(panel).toContain('aria-label="Hide the preview"');
        const rail = renderToStaticMarkup(createElement(PreviewRail, { onShow: () => {} }));
        expect(rail).toContain('data-testid="block-preview-rail"');
        expect(rail).toContain('Show preview');
    });

    it('collapsed: the rail takes a narrow column and the editor the rest', () => {
        const html = renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() },
            createElement(BlockListEditor, {
                sections: [], registry, onChange: () => {}, selectedId: null, onSelect: () => {}, canEdit: true,
                renderText: () => null, preview: 'RAIL', previewCollapsed: true,
            })));
        expect(html).toContain('xl:grid-cols-[minmax(0,3fr)_minmax(0,9fr)_2.5rem]');
        expect(html).toContain('RAIL');
    });
});

describe('preview divider', () => {
    it('measures the preview share from the divider position, within limits', () => {
        expect(splitAt(600, 200, 1000)).toBe(0.5);
        expect(splitAt(400, 200, 1000)).toBe(0.75);
        expect(splitAt(100, 200, 1000)).toBe(SPLIT_MAX);
        expect(splitAt(990, 200, 1000)).toBe(SPLIT_MIN);
        expect(splitAt(500, 300, 300)).toBe(SPLIT_DEFAULT);
        expect(clampSplit(Number.NaN)).toBe(SPLIT_DEFAULT);
    });

    it('remembers a width and ignores junk or blocked storage', () => {
        const m = new Map<string, string>();
        const st = { getItem: (k: string) => m.get(k) ?? null };
        expect(readSplitPref(st)).toBe(SPLIT_DEFAULT);
        m.set(SPLIT_PREF, '0.35');
        expect(readSplitPref(st)).toBe(0.35);
        m.set(SPLIT_PREF, '5');
        expect(readSplitPref(st)).toBe(SPLIT_MAX);
        expect(readSplitPref({ getItem: () => { throw new Error('denied'); } })).toBe(SPLIT_DEFAULT);
    });
});
