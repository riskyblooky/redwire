import type { ReportSection, ReportLayoutTemplateSection } from '@/lib/types';
import type { ReportSectionCreate } from '@/lib/hooks/use-report-layouts';
import type { ReportLayoutTemplateSectionCreate } from '@/lib/hooks/use-report-layout-templates';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';

/** A layout block as the layout and template editors hold it in memory. */
export interface LocalSection {
    localId: string; // for dnd-kit key and selection; never sent
    id?: string;     // server id once saved — keeps review threads attached
    /** A block kind from GET /report-blocks. */
    block_type: string;
    title: string;
    content: string;
    /** Only the options that differ from the kind's defaults (null: none). */
    options: Record<string, unknown> | null;
    /** A text block printing a content library item instead of `content`. */
    content_ref_id?: string | null;
    classification_level?: string | null;
    classification_suffix?: string | null;
    page_break_before?: boolean;
}

export function newLocalId() {
    return 'local_' + Math.random().toString(36).slice(2, 10);
}

/** A saved section (layout or template) as the editor holds it. Sections are
 *  sorted by the caller. */
export function sectionFromServer(s: ReportSection | ReportLayoutTemplateSection): LocalSection {
    return {
        localId: newLocalId(),
        id: s.id,
        block_type: s.block_type || 'text',
        title: s.title,
        content: s.content ?? '',
        options: s.options && Object.keys(s.options).length ? s.options : null,
        content_ref_id: s.content_ref_id ?? null,
        classification_level: s.classification_level ?? null,
        classification_suffix: s.classification_suffix ?? null,
        page_break_before: s.page_break_before ?? false,
    };
}

/** The sections a layout save sends: list order becomes sort_order, and
 *  existing sections keep their id so their review threads stay attached.
 *  section_type is left to the server (it follows the block type). */
export function toSectionPayload(sections: LocalSection[]): ReportSectionCreate[] {
    return sections.map((s, i) => ({
        id: s.id,
        block_type: s.block_type,
        title: s.title,
        content: s.content,
        sort_order: i,
        options: s.options,
        content_ref_id: s.content_ref_id || null,
        classification_level: s.classification_level || null,
        classification_suffix: s.classification_suffix || null,
        page_break_before: !!s.page_break_before,
    }));
}

/** The sections a template save sends: as a layout's, without ids. */
export function toTemplateSectionPayload(sections: LocalSection[]): ReportLayoutTemplateSectionCreate[] {
    return toSectionPayload(sections).map(({ id: _id, ...rest }) => { void _id; return rest; });
}

/** Adopt the server ids from a save response (new sections get one; existing
 *  ones keep theirs), matching by position in sort_order. */
export function adoptSavedSectionIds(
    sections: LocalSection[],
    saved: { id: string; sort_order: number }[],
): LocalSection[] {
    const savedIds = [...saved].sort((a, b) => a.sort_order - b.sort_order).map(s => s.id);
    return sections.map((s, i) => ({ ...s, id: savedIds[i] ?? s.id }));
}

// ── List operations (pure; the block list editor calls them) ──

/** A new block of a kind, titled after it, with default options. */
export function newBlock(kind: string, registry: Pick<ReportBlockKind, 'kind' | 'label'>[]): LocalSection {
    const label = registry.find(b => b.kind === kind)?.label;
    return {
        localId: newLocalId(),
        block_type: kind,
        title: kind === 'text' ? 'New section' : (label ?? kind),
        content: '',
        options: null,
        content_ref_id: null,
        classification_level: null,
        classification_suffix: null,
        page_break_before: false,
    };
}

/** Inserts at `at` (end when omitted or past it). */
export function insertBlock(list: LocalSection[], block: LocalSection, at?: number | null): LocalSection[] {
    if (at == null || at >= list.length) return [...list, block];
    const next = [...list];
    next.splice(Math.max(0, at), 0, block);
    return next;
}

export function removeBlock(list: LocalSection[], localId: string): LocalSection[] {
    return list.filter(s => s.localId !== localId);
}

/** A copy right after the original: same settings and text, no server id
 *  (it is a new section, with no review threads). */
export function duplicateBlock(list: LocalSection[], localId: string): { list: LocalSection[]; copy?: LocalSection } {
    const i = list.findIndex(s => s.localId === localId);
    if (i < 0) return { list };
    const src = list[i];
    const copy: LocalSection = {
        ...src,
        id: undefined,
        localId: newLocalId(),
        options: src.options ? structuredClone(src.options) : null,
    };
    return { list: insertBlock(list, copy, i + 1), copy };
}

/** Drag end: the dragged block takes the place of the one it was dropped on. */
export function moveBlock(list: LocalSection[], activeId: string, overId: string): LocalSection[] {
    const from = list.findIndex(s => s.localId === activeId);
    const to = list.findIndex(s => s.localId === overId);
    if (from < 0 || to < 0 || from === to) return list;
    const next = [...list];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    return next;
}

/** What the block preview of a saved section depends on: when a section
 *  still equals its saved copy, the preview asks for it by id. */
export function sectionSnapshot(s: LocalSection): string {
    return JSON.stringify([s.block_type, s.title, s.content, s.options ?? null, s.content_ref_id ?? null,
        s.classification_level ?? null, s.classification_suffix ?? null, !!s.page_break_before]);
}

// ── Content library links (docs/report-engine-weasyprint.md 9.5) ──

/** Link a text block to a library item: it prints the item's current text,
 *  and its own text is dropped (the editor says so before linking). */
export function linkToLibrary(s: LocalSection, itemId: string): LocalSection {
    return { ...s, content_ref_id: itemId, content: '' };
}

/** "Detach and edit here": the block keeps a copy of the item's text as its
 *  own and no longer follows the library. */
export function detachFromLibrary(s: LocalSection, itemContent: string): LocalSection {
    return { ...s, content_ref_id: null, content: itemContent };
}
