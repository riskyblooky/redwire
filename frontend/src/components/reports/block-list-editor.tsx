'use client';

/**
 * The block list editor shared by the Reporting tab's layout builder and the
 * layout template editor: an ordered list of blocks (drag to reorder, add
 * from the picker or at an insert line between blocks, duplicate, remove)
 * beside the selected block's editor (BlockFields: title, marking, page
 * break, text, options form generated from the kind's schema), and an
 * "Expand all" view with every block's editor stacked (ExpandedBlockView).
 * Callers supply what differs: the marking control and the levels marks are
 * checked against, the text editor, extras under a block (item pickers,
 * review threads), an optional preview column and the expanded view's actions.
 */
import { Fragment, useState, type ReactNode } from 'react';
import type { Editor } from '@tiptap/core';
import {
    DndContext, closestCenter, KeyboardSensor, PointerSensor, useSensor, useSensors, type DragEndEvent,
} from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { AlertCircle, Copy, GripVertical, LayoutTemplate, Library, Maximize2, Plus, SeparatorHorizontal, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { ReportBlockKind } from '@/lib/hooks/use-report-blocks';
import { summariseOptions, type OptionsContext } from '@/lib/report-blocks';
import {
    blockMarkState, duplicateBlock, initiallyFolded, insertBlock, insertIndexFor, moveBlock, newBlock, removeBlock,
    type BlockMarkState, type LocalSection, type MarkingLevels,
} from '@/lib/report-sections';
import type { MentionScope } from './text-block-tools';
import { BlockFormatBadges } from './block-format-badges';
import { BlockFields, MarkBadge, type MarkingOwner } from './block-fields';
import { BlockPicker } from './block-picker';
import { InsertZone } from './block-insert-zone';
import { ExpandedBlockView } from './block-expanded-view';

export type SectionsUpdater = (fn: (prev: LocalSection[]) => LocalSection[], meta?: { silent?: boolean }) => void;

export interface BlockListEditorProps {
    sections: LocalSection[];
    /** Functional update; `silent` = not an unsaved change (a live text
     *  section that saved itself). */
    onChange: SectionsUpdater;
    registry: ReportBlockKind[];
    selectedId: string | null;
    onSelect: (localId: string | null) => void;
    canEdit: boolean;
    /** Errors from the last save, by localId (422 messages). */
    errors?: Record<string, string>;
    ctx?: OptionsContext;
    /** Asked before a block is removed; resolve false to keep it. */
    confirmRemove?: (s: LocalSection) => Promise<boolean>;
    renderMarking?: (s: LocalSection, set: (level: string | null, suffix: string | null) => void) => ReactNode;
    /** The levels block marks are checked against: the profile's, null for
     *  no profile (a stored mark shows as not in use, with Clear), undefined
     *  while not known (nothing flagged). */
    markingLevels?: MarkingLevels;
    /** Whose profile that is (the wording of the not-in-use hints). */
    markingOwner?: MarkingOwner;
    /** The text block's editor; pass `onEditorReady` to it so the toolbar
     *  (variables, mentions, library) can insert at the cursor. Called for
     *  every open card in the expanded view, so keep it keyed by block. */
    renderText: (s: LocalSection, setContent: (content: string, meta?: { silent?: boolean }) => void,
        onEditorReady: (editor: Editor) => void) => ReactNode;
    /** Finding / figure mentions: the engagement (and saved layout) they
     *  point into. Absent in the template editor. */
    mentions?: MentionScope;
    /** Below the block's fields: item pickers, review threads. */
    renderExtras?: (s: LocalSection, block?: ReportBlockKind) => ReactNode;
    /** Extra badges on a row (open review threads). */
    rowBadges?: (s: LocalSection) => ReactNode;
    /** Buttons beside "Add block". */
    headerActions?: ReactNode;
    /** A third column (the block preview, or its collapsed rail). */
    preview?: ReactNode;
    /** `preview` is the collapsed rail: a narrow column, the editor gets the width. */
    previewCollapsed?: boolean;
    /** The expanded view: open (controlled; uncontrolled when omitted). */
    expanded?: boolean;
    onExpandedChange?: (expanded: boolean) => void;
    /** The expanded view's title and header actions (Save). */
    expandedTitle?: string;
    expandedActions?: ReactNode;
}

function BlockRow({ section, block, selected, summary, error, canEdit, badges, markState, markingOwner, onSelect, onDuplicate, onRemove }: {
    section: LocalSection;
    block?: ReportBlockKind;
    selected: boolean;
    summary: string;
    error?: string;
    canEdit: boolean;
    badges?: ReactNode;
    markState: BlockMarkState;
    markingOwner?: MarkingOwner;
    onSelect: () => void;
    onDuplicate: () => void;
    onRemove: () => void;
}) {
    const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: section.localId });
    const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.5 : 1 };
    return (
        <div ref={setNodeRef} style={style} data-block-row={section.block_type}
            className={cn(
                'group flex items-start gap-1.5 rounded-lg border p-2 transition-colors cursor-pointer',
                selected ? 'border-primary/50 bg-primary/10' : 'border-border bg-card/60 hover:bg-accent/50',
                error && 'border-destructive/60',
            )}
            onClick={onSelect}>
            <button type="button" aria-label="Drag to reorder" {...attributes} {...listeners} disabled={!canEdit}
                onClick={e => e.stopPropagation()}
                className="mt-0.5 p-1 rounded text-muted-foreground hover:text-foreground hover:bg-accent cursor-grab active:cursor-grabbing touch-none disabled:cursor-default disabled:opacity-40">
                <GripVertical className="h-4 w-4" />
            </button>
            <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 min-w-0">
                    <span className="shrink-0 text-[10px] font-semibold uppercase tracking-wide text-primary">{block?.label ?? section.block_type}</span>
                    {block && <BlockFormatBadges block={block} compact />}
                </div>
                <p className={cn('text-sm font-medium truncate', section.title ? 'text-foreground' : 'text-muted-foreground italic')}>
                    {section.title || 'Untitled'}
                </p>
                {summary && <p className="text-[11px] text-muted-foreground truncate" title={summary}>{summary}</p>}
                {error && <p className="text-[11px] text-destructive line-clamp-2">{error}</p>}
            </div>
            <div className="flex shrink-0 flex-col items-end gap-1">
                <div className="flex items-center gap-1">
                    {error && <AlertCircle className="h-3.5 w-3.5 text-destructive" aria-label="Has an error" />}
                    {badges}
                    <MarkBadge state={markState} owner={markingOwner} />
                    {section.page_break_before && (
                        <span title="Starts on a new page" aria-label="Starts on a new page" className="text-muted-foreground">
                            <SeparatorHorizontal className="h-3.5 w-3.5" />
                        </span>
                    )}
                    {section.content_ref_id && (
                        <span title="Prints a library item" aria-label="Prints a library item" className="text-muted-foreground">
                            <Library className="h-3.5 w-3.5" />
                        </span>
                    )}
                </div>
                {canEdit && (
                    <div className={cn('flex items-center transition-opacity', selected ? 'opacity-100' : 'opacity-0 group-hover:opacity-100 group-focus-within:opacity-100')}>
                        <Button type="button" variant="ghost" size="icon" aria-label="Duplicate block" title="Duplicate"
                            className="h-6 w-6 text-muted-foreground hover:text-foreground"
                            onClick={e => { e.stopPropagation(); onDuplicate(); }}>
                            <Copy className="h-3 w-3" />
                        </Button>
                        <Button type="button" variant="ghost" size="icon" aria-label="Remove block" title="Remove"
                            className="h-6 w-6 text-muted-foreground hover:text-destructive"
                            onClick={e => { e.stopPropagation(); onRemove(); }}>
                            <Trash2 className="h-3 w-3" />
                        </Button>
                    </div>
                )}
            </div>
        </div>
    );
}

export function BlockListEditor({
    sections, onChange, registry, selectedId, onSelect, canEdit, errors = {}, ctx = {}, confirmRemove,
    renderMarking, markingLevels, markingOwner = 'engagement', renderText, renderExtras, rowBadges, headerActions,
    preview, previewCollapsed, mentions, expanded: expandedProp, onExpandedChange, expandedTitle, expandedActions,
}: BlockListEditorProps) {
    // The picker, and the insert line it was opened from (null: "Add block").
    const [picker, setPicker] = useState<{ at: number | null } | null>(null);
    const [expandedState, setExpandedState] = useState(false);
    const expanded = expandedProp ?? expandedState;
    const setExpanded = (on: boolean) => { setExpandedState(on); onExpandedChange?.(on); };
    // Expanded view: the cards folded shut. Each time it opens, the cover,
    // contents, risk overview and attack narrative start folded (initiallyFolded).
    const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
    const [wasExpanded, setWasExpanded] = useState(expanded);
    if (expanded !== wasExpanded) {
        setWasExpanded(expanded);
        if (expanded) setCollapsed(initiallyFolded(sections, selectedId));
    }
    // Each text block's editor (for its toolbar), by block.
    const [textEditors, setTextEditors] = useState<Record<string, Editor>>({});
    const sensors = useSensors(
        useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
        useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
    );
    const byKind = new Map(registry.map(b => [b.kind, b]));
    const selected = sections.find(s => s.localId === selectedId) ?? null;
    const canAdd = canEdit && registry.length > 0;
    const markStateOf = (s: LocalSection) => blockMarkState(s, markingLevels);

    const update = (localId: string, fn: (s: LocalSection) => LocalSection, meta?: { silent?: boolean }) =>
        onChange(prev => prev.map(s => (s.localId === localId ? fn(s) : s)), meta);

    const handleDragEnd = (e: DragEndEvent) => {
        if (e.over && e.active.id !== e.over.id) onChange(prev => moveBlock(prev, String(e.active.id), String(e.over!.id)));
    };
    const add = (kind: string) => {
        const at = insertIndexFor(sections, { at: picker?.at, selectedId });
        const block = newBlock(kind, registry);
        onChange(prev => insertBlock(prev, block, at));
        onSelect(block.localId);
    };
    const duplicate = (localId: string) => {
        const { list, copy } = duplicateBlock(sections, localId);
        if (!copy) return;
        onChange(() => list);
        onSelect(copy.localId);
    };
    const remove = async (s: LocalSection) => {
        if (confirmRemove && !(await confirmRemove(s))) return;
        onChange(prev => removeBlock(prev, s.localId));
        if (selectedId === s.localId) onSelect(null);
    };

    const renderFields = (s: LocalSection, single: boolean, part: 'all' | 'content' | 'settings' = 'all') => (
        <BlockFields section={s} part={part} block={byKind.get(s.block_type)} registryLoaded={registry.length > 0}
            canEdit={canEdit} error={errors[s.localId]} ctx={ctx} mentions={mentions}
            markState={markStateOf(s)} markingOwner={markingOwner} showHeader={single}
            patch={(p, meta) => update(s.localId, x => ({ ...x, ...p }), meta)}
            update={fn => update(s.localId, fn)}
            renderMarking={renderMarking} renderText={renderText} renderExtras={renderExtras}
            textEditor={textEditors[s.localId] ?? null}
            onEditorReady={editor => setTextEditors(cur => (cur[s.localId] === editor ? cur : { ...cur, [s.localId]: editor }))} />
    );

    const picker_ = (
        <BlockPicker open={!!picker} onOpenChange={o => { if (!o) setPicker(null); }} registry={registry} onPick={add} />
    );

    // The expanded view replaces the list (so no block's editor, and no text
    // block's live room, is mounted twice).
    if (expanded) {
        return (
            <div className="rounded-lg border border-dashed border-border p-6 text-center" data-testid="block-list-editor">
                <p className="text-sm text-muted-foreground">The blocks are open in the expanded view.</p>
                <Button type="button" size="sm" variant="outline" className="mt-3 h-8 border-border" onClick={() => setExpanded(false)}>
                    Back to the block list
                </Button>
                <ExpandedBlockView
                    sections={sections} byKind={byKind} selectedId={selectedId} onSelect={onSelect}
                    canEdit={canEdit} canAdd={canAdd} errors={errors} markStateOf={markStateOf} markingOwner={markingOwner}
                    rowBadges={rowBadges} collapsed={collapsed} onCollapsedChange={setCollapsed}
                    sensors={sensors} onDragEnd={handleDragEnd}
                    onInsertAt={at => setPicker({ at })}
                    onDuplicate={duplicate} onRemove={s => { void remove(s); }}
                    renderFields={(s, part) => renderFields(s, false, part)}
                    onClose={() => setExpanded(false)}
                    title={expandedTitle} actions={expandedActions}
                    preview={preview} previewCollapsed={previewCollapsed}
                />
                {picker_}
            </div>
        );
    }

    const gridCols = !preview ? 'lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]'
        : previewCollapsed ? 'lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)_2.5rem] xl:grid-cols-[minmax(0,3fr)_minmax(0,9fr)_2.5rem]'
            : 'lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] xl:grid-cols-[minmax(0,3fr)_minmax(0,5fr)_minmax(0,4fr)]';

    return (
        <div className={cn('grid grid-cols-1 gap-4', gridCols)} data-testid="block-list-editor">
            {/* Block list */}
            <div className="space-y-3 min-w-0">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-muted-foreground uppercase tracking-wider">Blocks</h3>
                    <div className="flex flex-wrap items-center gap-2">
                        {headerActions}
                        <Button type="button" size="sm" variant="outline" className="h-8 gap-1.5 border-border"
                            onClick={() => setExpanded(true)} title="Every block's editor, stacked in print order, full screen">
                            <Maximize2 className="h-3.5 w-3.5" /> Expand all
                        </Button>
                        <Button type="button" size="sm" variant="outline" className="h-8 gap-1.5 border-border" disabled={!canAdd}
                            onClick={() => setPicker({ at: null })}>
                            <Plus className="h-3.5 w-3.5" /> Add block
                        </Button>
                    </div>
                </div>
                {sections.length === 0 ? (
                    <div className="text-center py-12 border border-dashed border-border rounded-lg">
                        <LayoutTemplate className="h-10 w-10 mx-auto text-muted-foreground/50 mb-3" />
                        <p className="text-sm text-muted-foreground">No blocks yet</p>
                        <p className="text-xs text-muted-foreground mt-1">Use &ldquo;Add block&rdquo; to build the report.</p>
                    </div>
                ) : (
                    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
                        <SortableContext items={sections.map(s => s.localId)} strategy={verticalListSortingStrategy}>
                            <div>
                                {sections.map((s, i) => {
                                    const b = byKind.get(s.block_type);
                                    return (
                                        <Fragment key={s.localId}>
                                            <InsertZone at={i} count={sections.length} onInsert={at => setPicker({ at })} canEdit={canAdd} />
                                            <BlockRow section={s} block={b} canEdit={canEdit}
                                                selected={s.localId === selectedId}
                                                summary={b ? summariseOptions(b, s.options, ctx) : ''}
                                                error={errors[s.localId]}
                                                badges={rowBadges?.(s)}
                                                markState={markStateOf(s)} markingOwner={markingOwner}
                                                onSelect={() => onSelect(s.localId)}
                                                onDuplicate={() => duplicate(s.localId)}
                                                onRemove={() => { void remove(s); }} />
                                        </Fragment>
                                    );
                                })}
                                <InsertZone at={sections.length} count={sections.length} onInsert={at => setPicker({ at })} canEdit={canAdd} />
                            </div>
                        </SortableContext>
                    </DndContext>
                )}
            </div>

            {/* Selected block */}
            <div className="min-w-0">
                {selected ? (
                    <div className="p-4 rounded-lg border border-border bg-card/40" data-testid="block-editor">
                        {renderFields(selected, true)}
                    </div>
                ) : (
                    <div className="flex items-center justify-center h-full min-h-[300px] rounded-lg border border-dashed border-border">
                        <div className="text-center px-4">
                            <LayoutTemplate className="h-10 w-10 mx-auto text-muted-foreground/50 mb-3" />
                            <p className="text-sm text-muted-foreground">Select a block to edit it</p>
                        </div>
                    </div>
                )}
            </div>

            {preview && <div className={cn('min-w-0', !previewCollapsed && 'lg:col-span-2 xl:col-span-1')}>{preview}</div>}

            {picker_}
        </div>
    );
}
