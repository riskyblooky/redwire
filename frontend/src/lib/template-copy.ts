/**
 * Duplicate / "save as copy" payloads for the five template types (finding,
 * test case, runbook, report layout, report theme). Each builds the create
 * body for a copy of a saved record; the create endpoints do the rest (a
 * finding / test case template or runbook starts as a DRAFT owned by the
 * caller). Pure, so the payload shapes are unit-tested.
 */

import type { LayoutSettings, SectionType } from './types';

/** Longest titles the backend takes (schemas/_field_limits.py TITLE / NAME). */
export const TITLE_MAX = 500;
export const NAME_MAX = 255;

/** "Copy of X", trimmed to the field's limit. */
export function copyName(name: string, max: number = TITLE_MAX): string {
    return `Copy of ${name}`.slice(0, max);
}

/** Fields the server sets on every record; never part of a create body. */
const SERVER_FIELDS = new Set([
    'id', 'usage_count', 'created_at', 'updated_at', 'created_by', 'updated_by',
    'status', 'submitted_at', 'published_at', 'published_by', 'review_note',
    'is_default', 'is_system',
]);
/** created_by_username, published_by_full_name, ... (utils.user_refs). */
const USER_REF = /_by_(username|full_name|profile_photo)$/;

/** A record's own content: server-managed fields and nulls dropped (a
 *  missing field takes the create default; a null could fail a non-null one).
 *  Content fields added to a template later are carried along unchanged. */
export function contentFields(record: object): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(record)) {
        if (v === null || v === undefined || SERVER_FIELDS.has(k) || USER_REF.test(k)) continue;
        out[k] = v;
    }
    return out;
}

/** Finding / test case template: every content field, retitled. */
export function copyTitledTemplate<T extends { title: string }>(t: T): Record<string, unknown> & { title: string } {
    return { ...contentFields(t), title: copyName(t.title) };
}

interface RunbookLike {
    name: string;
    description?: string | null;
    runbook_type?: string | null;
    items: { id: string; template_id: string; parent_id?: string | null; sort_order: number }[];
}

/** Runbook: the same tree, items listed parents first (the create endpoint
 *  resolves parent_temp_key against items it has already seen). */
export function copyRunbook(r: RunbookLike) {
    const byParent = new Map<string | null, RunbookLike['items']>();
    const ids = new Set(r.items.map(i => i.id));
    for (const item of r.items) {
        const parent = item.parent_id && ids.has(item.parent_id) ? item.parent_id : null;
        byParent.set(parent, [...(byParent.get(parent) ?? []), item]);
    }
    const ordered: RunbookLike['items'] = [];
    const visit = (parent: string | null) => {
        for (const item of [...(byParent.get(parent) ?? [])].sort((a, b) => a.sort_order - b.sort_order)) {
            ordered.push(item);
            visit(item.id);
        }
    };
    visit(null);
    return {
        name: copyName(r.name),
        description: r.description ?? undefined,
        runbook_type: r.runbook_type ?? undefined,
        items: ordered.map(i => ({
            template_id: i.template_id,
            temp_key: i.id,
            parent_temp_key: i.parent_id && ids.has(i.parent_id) ? i.parent_id : null,
            sort_order: i.sort_order,
        })),
    };
}

interface LayoutSectionLike {
    block_type?: string | null;
    section_type?: string | null;
    title: string;
    content?: string | null;
    sort_order: number;
    options?: Record<string, unknown> | null;
    content_ref_id?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    page_break_before?: boolean | null;
}

interface LayoutLike {
    name: string;
    description?: string | null;
    settings?: LayoutSettings | null;
    engagement_types?: string[] | null;
    sections: LayoutSectionLike[];
}

/** Report layout template: blocks by value (the section schema refuses
 *  unknown fields, so only the block's own), with its settings and engagement
 *  types; never the system slug (a copy is the user's). */
export function copyReportLayout(t: LayoutLike) {
    return {
        name: copyName(t.name, NAME_MAX),
        description: t.description ?? undefined,
        ...(t.settings ? { settings: t.settings } : {}),
        ...(t.engagement_types?.length ? { engagement_types: t.engagement_types } : {}),
        sections: [...t.sections].sort((a, b) => a.sort_order - b.sort_order).map((s, i) => ({
            // A section from before blocks names only its old kind: the
            // server expands it as it expands stored layouts.
            ...(s.block_type ? { block_type: s.block_type } : { section_type: (s.section_type ?? 'text') as SectionType }),
            title: s.title,
            content: s.content ?? '',
            sort_order: i,
            options: s.options && Object.keys(s.options).length ? s.options : null,
            content_ref_id: s.content_ref_id ?? null,
            classification_level: s.classification_level ?? null,
            classification_suffix: s.classification_suffix ?? null,
            page_break_before: !!s.page_break_before,
        })),
    };
}

/** Report theme: every setting, never the default flag (setting it is
 *  admin-only, and a copy shouldn't take over the default). */
export function copyReportTheme<T extends { name: string }>(t: T): Record<string, unknown> & { name: string; is_default: false } {
    return { ...contentFields(t), name: copyName(t.name, NAME_MAX), is_default: false };
}
