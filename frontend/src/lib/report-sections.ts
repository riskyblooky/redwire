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

/** Where "Add block" puts the new block: at an insert line's index when one
 *  was clicked (0 = above the first, list.length = below the last), else
 *  right after the selected block, else at the end (null). */
export function insertIndexFor(list: LocalSection[], { at, selectedId }: { at?: number | null; selectedId?: string | null }): number | null {
    if (at != null) return Math.min(Math.max(0, at), list.length);
    const i = selectedId ? list.findIndex(s => s.localId === selectedId) : -1;
    return i >= 0 ? i + 1 : null;
}

/** Block kinds the expanded view opens folded: the cover, contents, risk
 *  overview and attack narrative, whose editors are options only. */
export const FOLDED_AT_OPEN: ReadonlySet<string> = new Set(['cover', 'contents', 'risk_overview', 'attack_narrative']);

/** The cards folded when the expanded view opens: blocks of those kinds,
 *  wherever they are, except the selected one (a deep link lands on an
 *  open card). */
export function initiallyFolded(list: LocalSection[], selectedId?: string | null): Set<string> {
    return new Set(list.filter(s => FOLDED_AT_OPEN.has(s.block_type) && s.localId !== selectedId).map(s => s.localId));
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

// ── Title markings against the marking profile in force ──

/** The levels a block's mark is checked against: the profile's levels, null
 *  when there is no profile (marks aren't printed), undefined while that
 *  isn't known yet (nothing is flagged). */
export type MarkingLevels = { abbreviation: string; full_name: string }[] | null | undefined;

export type BlockMarkState =
    | { kind: 'none' }
    /** A level of the profile (label: its full name), or not known yet (no label). */
    | { kind: 'valid'; text: string; label?: string }
    /** Kept from a profile no longer in force: no profile at all, or a level
     *  the profile doesn't define. */
    | { kind: 'unused'; text: string; level: string; reason: 'no-profile' | 'not-in-profile' };

/** How a block's stored title mark stands against `levels`. */
export function blockMarkState(s: Pick<LocalSection, 'classification_level' | 'classification_suffix'>, levels: MarkingLevels): BlockMarkState {
    const level = s.classification_level;
    if (!level) return { kind: 'none' };
    const text = s.classification_suffix ? `${level}//${s.classification_suffix}` : level;
    if (levels === undefined) return { kind: 'valid', text };
    if (levels === null || levels.length === 0) return { kind: 'unused', text, level, reason: 'no-profile' };
    const match = levels.find(l => l.abbreviation === level);
    return match ? { kind: 'valid', text, label: match.full_name } : { kind: 'unused', text, level, reason: 'not-in-profile' };
}

/** "Clear marking": no level, no suffix. */
export function clearMarking(s: LocalSection): LocalSection {
    return { ...s, classification_level: null, classification_suffix: null };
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
